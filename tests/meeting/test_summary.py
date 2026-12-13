from datetime import datetime

from facilitator.meeting.summary import SummaryWriter


def test_render_prefers_agenda_notes_over_topics():
    rendered = SummaryWriter.render(
        session_id="session_0007",
        analysis={
            "summary": "決めました。",
            "action_items": ["担当を決める"],
        },
        agenda_items=["リリース確認 (5分)"],
        agenda_notes={"リリース確認 (5分)": ["QAの確認が必要"]},
        topics=[{"text": "使われないトピック", "notes": []}],
        created_at=datetime(2026, 9, 16, 12, 34, 56),
    )

    assert "# 会議サマリー - session_0007" in rendered
    assert "日時: 2026-09-16 12:34:56" in rendered
    assert "- QAの確認が必要" in rendered
    assert "使われないトピック" not in rendered
    assert "- 担当を決める" in rendered


def test_save_uses_safe_title_and_session_number(tmp_path):
    writer = SummaryWriter(tmp_path)
    output = writer.save(
        session_id="session_0042",
        analysis={"summary": '次/回: 決めます。', "action_items": []},
        agenda_items=[],
        agenda_notes={},
        topics=[],
        created_at=datetime(2026, 9, 16, 12, 0, 0),
    )

    assert output.name == "0042_次_回_決めます.md"
    assert output.read_text(encoding="utf-8").startswith("# 会議サマリー - session_0042")
