"""meeting.agenda のパース（特に「全体時間」行）のテスト"""

from facilitator.meeting.agenda import _parse_lines, AgendaManager
from facilitator.meeting.timekeeper import TimeKeeper


def test_no_total_line():
    items, minutes, total = _parse_lines("1. A (5分)\n2. B (10分)\n")
    assert items == ["A (5分)", "B (10分)"]
    assert minutes == [5, 10]
    assert total == 0


def test_total_line_header_hash():
    items, minutes, total = _parse_lines("# 全体 60分\n1. A\n2. B\n")
    assert items == ["A", "B"]          # 全体行は議題に含めない
    assert total == 60


def test_total_line_variants():
    for line in ["全体: 90分", "合計 90分", "会議全体（90分）", "トータル:90分", "total 90分"]:
        _, _, total = _parse_lines(line + "\n1. A\n")
        assert total == 90, line


def test_total_line_numbered_is_still_detected():
    # 番号付きで書かれても、番号除去後に全体行として判定される
    _, items_minutes, total = _parse_lines("1. 全体 60分\n2. A\n")
    assert total == 60


def test_item_starting_with_zentai_not_misparsed():
    # 「全体設計 (20分)」は全体時間ではなく通常の議題
    items, minutes, total = _parse_lines("全体設計のレビュー (20分)\nA (5分)\n")
    assert "全体設計のレビュー (20分)" in items
    assert total == 0
    assert 20 in minutes


def test_from_file_reads_total(tmp_path):
    p = tmp_path / "ag.txt"
    p.write_text("# 全体 60分\n1. A\n2. B\n3. C\n", encoding="utf-8")
    ag = AgendaManager.from_file(str(p))
    assert ag.total_minutes == 60
    assert ag.items == ["A", "B", "C"]


def test_file_total_drives_even_split_in_timekeeper(tmp_path):
    # 全体60分 / (N分)無し3項目 → 均等割り20分ずつ
    p = tmp_path / "ag.txt"
    p.write_text("合計 60分\n1. A\n2. B\n3. C\n", encoding="utf-8")
    ag = AgendaManager.from_file(str(p))
    tk = TimeKeeper(ag.items, ag.minutes, total_minutes=ag.total_minutes)
    assert tk.active is True
    assert tk.meeting_total_sec == 3600.0
    assert tk.budgets_minutes() == [20, 20, 20]
