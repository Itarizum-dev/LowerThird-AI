"""能動的な音声司会の「気配り」レイヤー（純粋ロジック・テスト可能）。

設計方針（ユーザー心理: 流れを切らない / いずれ無視されない）:
  1. 声より先に沈黙に入る（ターンテイキング）: 人が話している間は喋らず、
     一定の「間合い」が空いた瞬間だけ発話する。
  2. 声の予算（全体クールダウン）: タイムキーパーも沈黙トリガーも同じ
     「AIが声を出す」行為として1本の最短間隔を共有する。
  3. 越え目ベース＋積極度で回数を絞る: LEVEL_POLICY がどの種別を音声化するか決める。
  4. 適応的バックオフ: ユーザーがストップ/ミュートしたら以後クールダウンを広げる。
  5. 前向き・提案文・1文: build_phrase が会議の交通整理になる短い一言を作る。
"""

from __future__ import annotations

import math

from .timekeeper import (
    Milestone,
    _short_item,
    KIND_ITEM_WRAP,
    KIND_ITEM_OVER,
    KIND_MEETING_WRAP,
    KIND_MEETING_OVER,
)

# 積極度レベル
LEVEL_SILENT = "silent"      # 自動応答なし
LEVEL_QUIET = "quiet"        # 控えめ・視覚優先
LEVEL_BALANCED = "balanced"  # バランス（推奨・既定）
LEVEL_ACTIVE = "active"      # しっかり司会
LEVELS = (LEVEL_SILENT, LEVEL_QUIET, LEVEL_BALANCED, LEVEL_ACTIVE)
MOVE_PRIORITY_HIGH = "high"
MOVE_PRIORITY_MEDIUM = "medium"
MOVE_PRIORITY_LOW = "low"


def normalize_level(level: str | None) -> str:
    lv = (level or "").strip().lower()
    return lv if lv in LEVELS else LEVEL_BALANCED


def voice_allowed(level: str, m: Milestone) -> bool:
    """この積極度レベルで、このマイルストーンを音声化してよいか。

    視覚表示は全レベル常時。ここで False でも UI 上の色・カウントダウンは出る。
    """
    level = normalize_level(level)
    if level == LEVEL_SILENT:
        return False
    if m.kind in (KIND_MEETING_WRAP, KIND_MEETING_OVER):
        return True  # 会議全体の節目はどのレベルでも音声化（希少・高価値）
    if m.kind == KIND_ITEM_WRAP:
        return level in (LEVEL_BALANCED, LEVEL_ACTIVE)
    if m.kind == KIND_ITEM_OVER:
        if level == LEVEL_ACTIVE:
            return True                # 大幅超過なら残りアジェンダに関わらず一度促す
        return m.at_risk               # quiet/balanced は残りが危うい時だけ
    return False


def move_voice_allowed(level: str, priority: str | None) -> bool:
    """進行提案を、この積極度レベルで音声化してよいか。"""
    level = normalize_level(level)
    pr = (priority or "").strip().lower()
    if level == LEVEL_SILENT:
        return False
    if level == LEVEL_QUIET:
        return False
    if level == LEVEL_BALANCED:
        return pr == MOVE_PRIORITY_HIGH
    if level == LEVEL_ACTIVE:
        return pr in (MOVE_PRIORITY_HIGH, MOVE_PRIORITY_MEDIUM)
    return False


def _round_min(sec: float) -> int:
    return max(1, int(math.ceil(sec / 60.0)))


def build_phrase(m: Milestone) -> str:
    """越え目に対応する短い日本語の一言（前向き・提案文で交通整理する）。"""
    if m.kind == KIND_ITEM_WRAP:
        item = _short_item(m.item_text)
        if m.remaining_sec <= 60:
            return f"「{item}」はまもなく予定時間です。そろそろまとめましょう。"
        return f"「{item}」は残り約{_round_min(m.remaining_sec)}分です。そろそろまとめましょう。"
    if m.kind == KIND_ITEM_OVER:
        item = _short_item(m.item_text)
        return f"「{item}」は予定時間を過ぎました。次の議題に進みましょう。"
    if m.kind == KIND_MEETING_WRAP:
        return f"会議全体の残りは約{_round_min(m.remaining_sec)}分です。まとめに向かいましょう。"
    if m.kind == KIND_MEETING_OVER:
        return "予定の会議時間になりました。要点をまとめてクロージングに入りましょう。"
    return ""


class VoiceGate:
    """能動音声のターンテイキング＆予算管理（純粋ロジック）。

    can_speak() は状態を変えない純粋判定。実際に喋ったら note_spoken() を呼ぶ。
    緊急(critical)のマイルストーンは、間合いが取れないまま max_hold_sec 待たされたら
    間合い条件を緩めて割り込む（重要な一言を取りこぼさないため）。
    """

    def __init__(
        self,
        gap_sec: float = 3.0,
        cooldown_sec: float = 90.0,
        max_hold_sec: float = 25.0,
        backoff_mult: float = 2.5,
        backoff_window_sec: float = 300.0,
    ) -> None:
        self.gap_sec = gap_sec
        self.cooldown_sec = cooldown_sec
        self.max_hold_sec = max_hold_sec
        self.backoff_mult = backoff_mult
        self.backoff_window_sec = backoff_window_sec

        self._last_voice_at: float = -1e9
        self._backoff_until: float = 0.0
        self._pending_since: dict[str, float] = {}

    def register(self, key: str, now: float) -> None:
        """保留中マイルストーンの初出時刻を記録（max-hold 判定用）。冪等。"""
        self._pending_since.setdefault(key, now)

    def _effective_cooldown(self, now: float) -> float:
        if now < self._backoff_until:
            return self.cooldown_sec * self.backoff_mult
        return self.cooldown_sec

    def since_last(self, now: float) -> float:
        return now - self._last_voice_at

    def ready(self, now: float) -> bool:
        """クールダウンだけを見た簡易可否（沈黙トリガー等の共有予算チェック用）。"""
        return self.since_last(now) >= self._effective_cooldown(now)

    def can_speak(
        self,
        key: str,
        now: float,
        *,
        is_speaking: bool,
        silence_dur: float,
        urgency: str = "normal",
    ) -> bool:
        if is_speaking:
            return False
        if not self.ready(now):
            return False
        gap_ok = silence_dur >= self.gap_sec
        if not gap_ok:
            held = now - self._pending_since.get(key, now)
            if urgency == "critical" and held >= self.max_hold_sec:
                gap_ok = True  # 緊急かつ長く待たされた: 間合いを緩めて割り込む
            else:
                return False
        return True

    def note_spoken(self, now: float) -> None:
        self._last_voice_at = now

    def note_dismissed(self, now: float) -> None:
        """ユーザーがストップ/ミュート = 「今は要らない」の合図。以後しばらく控える。"""
        self._backoff_until = now + self.backoff_window_sec

    def clear(self, key: str) -> None:
        self._pending_since.pop(key, None)
