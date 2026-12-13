"""会議終了時に保存するMarkdownサマリーの生成。"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path


class SummaryWriter:
    """解析結果を会議サマリーへ変換して保存する。"""

    def __init__(self, output_dir: str | Path):
        self.output_dir = Path(output_dir)

    @staticmethod
    def make_title(analysis: Mapping[str, object], agenda_items: list[str]) -> str:
        summary = analysis.get("summary", "")
        if isinstance(summary, str) and summary:
            first = re.split(r"[。．.!！?？\n]", summary)[0].strip()
            title = first[:20].strip()
        elif agenda_items:
            title = re.sub(r"\(\d+分\)", "", agenda_items[0]).strip()[:20]
        else:
            title = "会議"
        title = re.sub(r'[/\\:*?"<>|\s]+', "_", title).strip("_")
        return title or "会議"

    @classmethod
    def render(
        cls,
        session_id: str,
        analysis: Mapping[str, object],
        agenda_items: list[str],
        agenda_notes: Mapping[str, list[str]],
        topics: list[dict],
        created_at: datetime | None = None,
    ) -> str:
        created_at = created_at or datetime.now()
        lines: list[str] = [
            f"# 会議サマリー - {session_id}",
            f"日時: {created_at.strftime('%Y-%m-%d %H:%M:%S')}",
            "",
        ]

        summary = analysis.get("summary")
        if isinstance(summary, str) and summary:
            lines += ["## サマリー", summary, ""]

        action_items = analysis.get("action_items")
        if isinstance(action_items, list) and action_items:
            lines.append("## アクションアイテム")
            lines.extend(f"- {item}" for item in action_items)
            lines.append("")

        if agenda_items:
            lines.append("## アジェンダと論点")
            for item in agenda_items:
                lines.append(f"### {item}")
                notes = agenda_notes.get(item, [])
                if notes:
                    lines.extend(f"- {note}" for note in notes)
                else:
                    lines.append("- (論点なし)")
                lines.append("")

            other_notes = agenda_notes.get("その他", [])
            if other_notes:
                lines.append("### その他")
                lines.extend(f"- {note}" for note in other_notes)
                lines.append("")
        elif topics:
            lines.append("## 討議されたトピック")
            for topic in topics:
                lines.append(f"### {topic['text']}")
                lines.extend(f"- {note}" for note in topic.get("notes", []))
                lines.append("")

        return "\n".join(lines)

    def save(
        self,
        session_id: str,
        analysis: Mapping[str, object],
        agenda_items: list[str],
        agenda_notes: Mapping[str, list[str]],
        topics: list[dict],
        created_at: datetime | None = None,
    ) -> Path:
        title = self.make_title(analysis, agenda_items)
        session_number = session_id.split("_")[-1]
        output_path = self.output_dir / f"{session_number}_{title}.md"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            self.render(
                session_id,
                analysis,
                agenda_items,
                agenda_notes,
                topics,
                created_at,
            ),
            encoding="utf-8",
        )
        return output_path
