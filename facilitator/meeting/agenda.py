"""アジェンダファイルの読み込みと LLM プロンプトへの注入を担うモジュール。

ファイル形式: 番号付きリスト、マークダウンヘッダー、または素の1行テキストを受け入れる。
  # 全体 60分                 ← 会議全体の予定時間（任意・タイムキーパー用）
  1. 前回議事録の確認 (5分)
  2. 課題の洗い出し (20分)
  ## ネクストアクション

「全体時間の行」は会議ごと・アジェンダごとに時間を管理できるようにするためのもの。
`全体` / `合計` / `会議全体` / `トータル` / `total` のいずれかで始まり、続けて
`<数字>分` を書くと会議全体の予定時間として解釈し、議題としては扱わない。
  例: 「# 全体 60分」「合計: 90分」「会議全体（120分）」
時間の無い議題は、この全体時間の残りを均等割りで配分する（TimeKeeper 側）。
"""

import re
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

_STRIP = re.compile(r"^(\d+[\.\)]\s*|#+\s*|-\s*|\*\s*)")
_MINUTES = re.compile(r"\((\d+)\s*分\)")
# 会議全体の予定時間の行（番号/記号を除いた後の本文に対して先頭一致で判定）
_TOTAL = re.compile(
    r"^(?:会議全体|全体|合計|トータル|total)\s*[:：]?\s*[（(]?\s*(\d+)\s*分[）)]?",
    re.IGNORECASE,
)


def _parse_lines(text: str) -> tuple[list[str], list[int], int]:
    items, minutes = [], []
    total = 0
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        cleaned = _STRIP.sub("", line).strip()
        if not cleaned:
            continue
        m_total = _TOTAL.match(cleaned)
        if m_total:
            total = int(m_total.group(1))  # 全体時間の行 → 議題にはしない
            continue
        m = _MINUTES.search(cleaned)
        items.append(cleaned)
        minutes.append(int(m.group(1)) if m else 0)
    return items, minutes, total


class AgendaManager:
    def __init__(
        self,
        items: list[str],
        minutes: list[int] | None = None,
        total_minutes: int = 0,
    ) -> None:
        self.items = items
        self.minutes: list[int] = minutes if minutes is not None else [0] * len(items)
        # アジェンダファイルに書かれた会議全体の予定時間（分）。0 は未指定。
        self.total_minutes = total_minutes

    @classmethod
    def from_file(cls, path: str) -> "AgendaManager":
        if not path:
            return cls([])
        p = Path(path)
        if not p.exists():
            logger.warning("[Agenda] ファイルが見つかりません: %s", path)
            return cls([])
        try:
            text = p.read_text(encoding="utf-8")
            items, minutes, total = _parse_lines(text)
            logger.info(
                "[Agenda] %d 項目を読み込みました%s: %s",
                len(items),
                f" (全体{total}分)" if total else "",
                path,
            )
            return cls(items, minutes, total)
        except Exception as e:
            logger.error("[Agenda] 読み込みエラー: %s", e)
            return cls([])

    def is_empty(self) -> bool:
        return len(self.items) == 0

    @property
    def has_durations(self) -> bool:
        """少なくとも1つの項目に時間が設定されている場合 True。"""
        return any(m > 0 for m in self.minutes)

    def time_index_at(self, elapsed_seconds: float) -> int:
        """経過時間から「予定上の現在項目」インデックスを返す。
        時間情報が無い場合は -1 を返す。
        """
        if not self.has_durations:
            return -1
        elapsed_min = elapsed_seconds / 60
        cumulative = 0.0
        for i, m in enumerate(self.minutes):
            cumulative += m
            if elapsed_min < cumulative:
                return i
        return len(self.items) - 1

    def items_with_meta(self) -> list[dict]:
        """bridge の agendaLoaded シグナル用ペイロードを返す。"""
        return [
            {"text": t, "index": i, "minutes": self.minutes[i]}
            for i, t in enumerate(self.items)
        ]

    def resolve_item(self, text: str) -> str:
        """LLMが返した文字列から実際のアジェンダ項目テキストを解決する。

        LLMは番号付き・時間省略など揺れた形で返すことがある。
        完全一致 → 番号除去後の完全一致 → 前方部分一致 の順で試みる。
        """
        if not text:
            return ""
        # 先頭の番号を除去
        stripped = _STRIP.sub("", text.strip()).strip()
        # 完全一致
        if stripped in self.items:
            return stripped
        if text.strip() in self.items:
            return text.strip()
        # 時間アノテーションを除いた本文で前方一致
        for item in self.items:
            item_base = _MINUTES.sub("", item).strip()
            text_base = _MINUTES.sub("", stripped).strip()
            if item_base and text_base and (item_base.startswith(text_base) or text_base.startswith(item_base)):
                return item
        return ""

    def format_for_prompt(self) -> str:
        if self.is_empty():
            return ""
        lines = "\n".join(f"{i + 1}. {item}" for i, item in enumerate(self.items))
        return f"【本日のアジェンダ】:\n{lines}"
