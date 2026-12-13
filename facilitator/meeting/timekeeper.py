"""会議のタイムキーパー（純粋ロジック・PySide6非依存・テスト可能）。

役割:
  - アジェンダの時間配分を「両対応」で解決する。
      * 各項目に (N分) があればそれを使う。
      * (N分) の無い項目は「会議全体の予定時間 − 明示分」を均等割りで配分する。
      * 全体時間が未指定なら、明示された (N分) の合計を全体時間とみなす。
  - 「内容ベースの現在議題」に入ってからの実経過時間を（再入室も跨いで）累積計測する。
  - 残り時間/超過を計算し、UIの視覚表示に使う status を返す。
  - 「越え目（境界の跨ぎ）」を1回だけ検出してマイルストーンとして返す。
    実際に音声で読み上げるか（間合い・声の予算）は VoiceGate 側の判断で、
    ここは「今どのマイルストーンが立っているか」だけを純粋に扱う。

このモジュールは I/O・スレッド・TTS を一切持たない。時刻 now は呼び出し側が渡す
（テスト容易性のため）。省略時のみ time.time() を使う。
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

# マイルストーン種別
KIND_ITEM_WRAP = "item_wrap"        # 議題の締め予告（残りわずか）
KIND_ITEM_OVER = "item_over"        # 議題が大幅超過（次へ促す）
KIND_MEETING_WRAP = "meeting_wrap"  # 会議全体の締め予告
KIND_MEETING_OVER = "meeting_over"  # 会議全体が予定時間到達

_MINUTES = re.compile(r"\s*\(\s*\d+\s*分\s*\)")


def _short_item(text: str, limit: int = 16) -> str:
    """議題名を音声・トースト向けに短くする（(N分) 表記を除き、長すぎれば省略）。"""
    base = _MINUTES.sub("", text).strip()
    return base if len(base) <= limit else base[: limit - 1] + "…"


@dataclass
class Milestone:
    """越え目の1件。urgency='critical' は間合いが取れない時に max-hold で緩和されうる。"""

    key: str                 # ack 用の一意キー（例 "wrap:2" / "meeting_over"）
    kind: str                # KIND_*
    item_index: int = -1
    item_text: str = ""
    remaining_sec: float = 0.0
    over_sec: float = 0.0
    urgency: str = "normal"  # "normal" | "critical"
    at_risk: bool = False    # 残りアジェンダが時間内に収まらない見込み


class TimeKeeper:
    def __init__(
        self,
        items: list[str],
        minutes: list[int] | None = None,
        total_minutes: float = 0.0,
        item_warn_sec: float = 120.0,
        meeting_warn_sec: float = 300.0,
        overrun_ratio: float = 0.25,
        overrun_min_sec: float = 120.0,
    ) -> None:
        self.items = list(items)
        raw_minutes = list(minutes) if minutes is not None else [0] * len(self.items)
        self.item_warn_sec = item_warn_sec
        self.meeting_warn_sec = meeting_warn_sec
        self.overrun_ratio = overrun_ratio
        self.overrun_min_sec = overrun_min_sec

        self.budgets_sec, self.meeting_total_sec = self._resolve_budgets(
            raw_minutes, total_minutes
        )

        # 計測状態
        self._meeting_start: float | None = None
        self._current_index: int | None = None
        self._current_since: float = 0.0
        self._accum: list[float] = [0.0] * len(self.items)  # 議題ごとの確定累積秒

        # 越え目の消化済みキー（1回だけ立てるためのフラグ集合）
        self._acked: set[str] = set()

    # ---- 時間配分（両対応） ----
    @staticmethod
    def _resolve_budgets(
        raw_minutes: list[int], total_minutes: float
    ) -> tuple[list[float], float]:
        explicit = [(m * 60.0 if m and m > 0 else None) for m in raw_minutes]
        total_sec = total_minutes * 60.0 if total_minutes and total_minutes > 0 else 0.0
        untimed = [i for i, x in enumerate(explicit) if x is None]
        sum_explicit = sum(x for x in explicit if x is not None)

        if total_sec > 0 and untimed:
            per = max(0.0, total_sec - sum_explicit) / len(untimed)
            budgets = [x if x is not None else per for x in explicit]
        else:
            budgets = [x if x is not None else 0.0 for x in explicit]

        meeting_total = total_sec if total_sec > 0 else sum(budgets)
        return budgets, meeting_total

    @property
    def active(self) -> bool:
        """タイムキーパーが意味を持つ（アジェンダがあり、全体予定時間が正）。"""
        return bool(self.items) and self.meeting_total_sec > 0

    def budgets_minutes(self) -> list[int]:
        """UI表示用に実効配分（分・四捨五入）を返す。0 は未配分（カウントダウン対象外）。"""
        return [int(round(b / 60.0)) for b in self.budgets_sec]

    def items_with_meta(self) -> list[dict]:
        """agendaLoaded 用: 実効配分分を含めた項目メタ。"""
        mins = self.budgets_minutes()
        return [
            {"text": t, "index": i, "minutes": mins[i]}
            for i, t in enumerate(self.items)
        ]

    # ---- 計測 ----
    def begin(self, now: float | None = None) -> None:
        """会議計測を開始する。既定で先頭議題を現在議題として時間を積み始める。"""
        now = time.time() if now is None else now
        self._meeting_start = now
        if self.items:
            self._current_index = 0
            self._current_since = now

    def _index_of(self, item_text: str) -> int:
        try:
            return self.items.index(item_text)
        except ValueError:
            return -1

    def set_current_item(self, item_text: str, now: float | None = None) -> None:
        """内容ベースの現在議題が変わったときに呼ぶ。実経過を累積し直す。"""
        now = time.time() if now is None else now
        idx = self._index_of(item_text)
        if idx < 0 or idx == self._current_index:
            return
        # 直前議題の経過を確定
        if self._current_index is not None:
            self._accum[self._current_index] += max(0.0, now - self._current_since)
        self._current_index = idx
        self._current_since = now

    def item_elapsed(self, index: int, now: float) -> float:
        if index < 0 or index >= len(self.items):
            return 0.0
        e = self._accum[index]
        if index == self._current_index:
            e += max(0.0, now - self._current_since)
        return e

    def meeting_elapsed(self, now: float) -> float:
        if self._meeting_start is None:
            return 0.0
        return max(0.0, now - self._meeting_start)

    # ---- 状態（視覚表示用） ----
    def status(self, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        if not self.active:
            return {"active": False}

        ci = self._current_index
        m_elapsed = self.meeting_elapsed(now)
        m_remaining = self.meeting_total_sec - m_elapsed
        m_over = m_elapsed > self.meeting_total_sec

        item_budget = self.budgets_sec[ci] if ci is not None else 0.0
        item_elapsed = self.item_elapsed(ci, now) if ci is not None else 0.0
        has_item_budget = item_budget > 0
        item_remaining = (item_budget - item_elapsed) if has_item_budget else None
        item_over = has_item_budget and item_elapsed > item_budget
        item_soon = (
            item_remaining is not None
            and not item_over
            and 0 <= item_remaining <= self.item_warn_sec
        )
        meeting_soon = not m_over and 0 <= m_remaining <= self.meeting_warn_sec

        phase = "normal"
        if item_over or m_over:
            phase = "over"
        elif item_soon or meeting_soon:
            phase = "soon"

        return {
            "active": True,
            "item_index": ci if ci is not None else -1,
            "item_text": self.items[ci] if ci is not None else "",
            "item_budget_sec": item_budget,
            "item_elapsed_sec": item_elapsed,
            "item_remaining_sec": item_remaining if item_remaining is not None else 0.0,
            "item_has_budget": has_item_budget,
            "item_over": item_over,
            "item_soon": item_soon,
            "meeting_total_sec": self.meeting_total_sec,
            "meeting_elapsed_sec": m_elapsed,
            "meeting_remaining_sec": m_remaining,
            "meeting_over": m_over,
            "meeting_soon": meeting_soon,
            "phase": phase,
        }

    # ---- 越え目（マイルストーン）検出 ----
    def _at_risk(self, ci: int, now: float) -> bool:
        """現在議題以降の残り配分が、会議の残り時間に収まらない見込みか。"""
        remaining_items = sum(self.budgets_sec[ci + 1:])
        m_remaining = self.meeting_total_sec - self.meeting_elapsed(now)
        return ci < len(self.items) - 1 and m_remaining <= remaining_items

    def poll(self, now: float | None = None) -> list[Milestone]:
        """今まさに立っている（未消化・非陳腐化の）マイルストーンを優先度順で返す。

        「1回だけ」の性質は acknowledge() 済みキーの除外と陳腐化の自動 ack で担保する。
        音声化の可否（間合い・予算・積極度）は呼び出し側の責務。
        """
        now = time.time() if now is None else now
        out: list[Milestone] = []
        if not self.active:
            return out

        m_elapsed = self.meeting_elapsed(now)
        m_remaining = self.meeting_total_sec - m_elapsed
        m_over = m_elapsed > self.meeting_total_sec

        # 陳腐化: 会議超過に達したら締め予告は無効化
        if m_over:
            self._acked.add("meeting_wrap")

        # 優先度: 会議超過 > 議題大幅超過 > 会議締め予告 > 議題締め予告
        if m_over and "meeting_over" not in self._acked:
            out.append(
                Milestone(
                    key="meeting_over",
                    kind=KIND_MEETING_OVER,
                    remaining_sec=m_remaining,
                    over_sec=m_elapsed - self.meeting_total_sec,
                    urgency="critical",
                )
            )

        ci = self._current_index
        if ci is not None and self.budgets_sec[ci] > 0:
            budget = self.budgets_sec[ci]
            elapsed = self.item_elapsed(ci, now)
            remaining = budget - elapsed
            over = elapsed > budget
            severe = elapsed >= budget + max(self.overrun_min_sec, budget * self.overrun_ratio)
            wrap_key = f"wrap:{ci}"
            over_key = f"over:{ci}"

            # 陳腐化: 超過に入ったら締め予告は無効化
            if over:
                self._acked.add(wrap_key)

            if severe and over_key not in self._acked:
                out.append(
                    Milestone(
                        key=over_key,
                        kind=KIND_ITEM_OVER,
                        item_index=ci,
                        item_text=self.items[ci],
                        remaining_sec=remaining,
                        over_sec=elapsed - budget,
                        urgency="critical",
                        at_risk=self._at_risk(ci, now),
                    )
                )

            if not m_over and "meeting_wrap" not in self._acked and 0 <= m_remaining <= self.meeting_warn_sec:
                out.append(
                    Milestone(
                        key="meeting_wrap",
                        kind=KIND_MEETING_WRAP,
                        remaining_sec=m_remaining,
                        urgency="normal",
                    )
                )

            if not over and wrap_key not in self._acked and 0 <= remaining <= self.item_warn_sec:
                out.append(
                    Milestone(
                        key=wrap_key,
                        kind=KIND_ITEM_WRAP,
                        item_index=ci,
                        item_text=self.items[ci],
                        remaining_sec=remaining,
                        urgency="normal",
                    )
                )
        elif not m_over and "meeting_wrap" not in self._acked and 0 <= m_remaining <= self.meeting_warn_sec:
            # 現在議題に配分が無くても会議締め予告は出す
            out.append(
                Milestone(
                    key="meeting_wrap",
                    kind=KIND_MEETING_WRAP,
                    remaining_sec=m_remaining,
                    urgency="normal",
                )
            )

        return out

    def acknowledge(self, key: str) -> None:
        """当該マイルストーンを消化済みにする（二度と返さない）。"""
        self._acked.add(key)
