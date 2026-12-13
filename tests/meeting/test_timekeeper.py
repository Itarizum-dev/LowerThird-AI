"""meeting.timekeeper.TimeKeeper のテスト（時刻 now を明示して決定的に検証）"""

from facilitator.meeting.timekeeper import (
    TimeKeeper,
    KIND_ITEM_WRAP,
    KIND_ITEM_OVER,
    KIND_MEETING_WRAP,
    KIND_MEETING_OVER,
)


def _kinds(milestones):
    return [m.kind for m in milestones]


# ---- 時間配分（両対応） ----

def test_budgets_all_explicit_sum_to_total():
    tk = TimeKeeper(["A", "B", "C"], [5, 20, 5])
    assert tk.budgets_sec == [300.0, 1200.0, 300.0]
    assert tk.meeting_total_sec == 1800.0
    assert tk.active is True


def test_budgets_even_split_when_no_explicit():
    tk = TimeKeeper(["A", "B", "C", "D"], [0, 0, 0, 0], total_minutes=60)
    assert tk.budgets_minutes() == [15, 15, 15, 15]
    assert tk.meeting_total_sec == 3600.0


def test_budgets_mixed_remainder_split_across_untimed():
    # 全体30分 − 明示10分 = 残20分を untimed 1件へ
    tk = TimeKeeper(["A", "B"], [10, 0], total_minutes=30)
    assert tk.budgets_minutes() == [10, 20]
    assert tk.meeting_total_sec == 1800.0


def test_inactive_when_empty_or_no_budget():
    assert TimeKeeper([], []).active is False
    assert TimeKeeper(["A", "B"], [0, 0]).active is False
    assert TimeKeeper(["A", "B"], [0, 0]).status() == {"active": False}


# ---- 実経過の累積計測（再入室を跨ぐ） ----

def test_item_elapsed_accumulates_across_reentry():
    tk = TimeKeeper(["A", "B"], [5, 5])
    tk.begin(now=0.0)
    assert tk.item_elapsed(0, now=30.0) == 30.0
    tk.set_current_item("B", now=40.0)        # A に 40 秒滞在確定
    assert tk.item_elapsed(0, now=100.0) == 40.0
    assert tk.item_elapsed(1, now=100.0) == 60.0
    tk.set_current_item("A", now=100.0)       # B に 60 秒滞在確定、A に戻る
    assert tk.item_elapsed(1, now=200.0) == 60.0
    assert tk.item_elapsed(0, now=110.0) == 50.0  # 40 + (110-100)


def test_set_current_item_ignores_unknown_and_same():
    tk = TimeKeeper(["A", "B"], [5, 5])
    tk.begin(now=0.0)
    tk.set_current_item("不明", now=10.0)      # 無視
    tk.set_current_item("A", now=10.0)        # 同一 → no-op
    assert tk.item_elapsed(0, now=20.0) == 20.0


# ---- status（視覚表示用） ----

def _tk3():
    return TimeKeeper(
        ["A", "B", "C"], [1, 1, 1],
        item_warn_sec=20, meeting_warn_sec=30,
        overrun_ratio=0.25, overrun_min_sec=20,
    )


def test_status_phases_normal_soon_over():
    tk = _tk3()
    tk.begin(now=0.0)
    s = tk.status(now=30.0)
    assert s["item_index"] == 0 and s["item_remaining_sec"] == 30.0
    assert s["item_over"] is False and s["item_soon"] is False and s["phase"] == "normal"

    s = tk.status(now=45.0)                    # 残り15 <= warn20
    assert s["item_soon"] is True and s["phase"] == "soon"

    s = tk.status(now=65.0)                    # 60秒予算を超過
    assert s["item_over"] is True and s["phase"] == "over"


# ---- マイルストーン検出 ----

def test_item_wrap_then_acknowledge():
    tk = _tk3()
    tk.begin(now=0.0)
    assert _kinds(tk.poll(now=30.0)) == []      # まだ残り30 > warn20
    ms = tk.poll(now=45.0)                       # 残り15 <= 20 → 締め予告
    assert _kinds(ms) == [KIND_ITEM_WRAP]
    tk.acknowledge(ms[0].key)
    assert tk.poll(now=46.0) == []               # 消化済み → 二度と出ない


def test_item_wrap_auto_stale_when_over():
    tk = _tk3()
    tk.begin(now=0.0)
    # wrap を消化しないまま超過に入る → wrap は自動的に無効化される
    kinds = _kinds(tk.poll(now=70.0))            # over だが severe(>=80) ではない
    assert KIND_ITEM_WRAP not in kinds
    assert KIND_ITEM_OVER not in kinds


def test_item_over_severe_and_at_risk():
    tk = _tk3()
    tk.begin(now=0.0)
    ms = tk.poll(now=85.0)                        # elapsed85 >= 60+max(20,15)=80 → severe
    kinds = _kinds(ms)
    assert KIND_ITEM_OVER in kinds
    over = next(m for m in ms if m.kind == KIND_ITEM_OVER)
    assert over.at_risk is True                   # 残り議題120 >= 会議残り95
    assert over.urgency == "critical"


def test_meeting_wrap_fires_before_meeting_over():
    tk = _tk3()                                   # 全体180秒, meeting_warn30
    tk.begin(now=0.0)
    kinds = _kinds(tk.poll(now=155.0))            # 会議残り25 <= 30、まだ超過前
    assert KIND_MEETING_WRAP in kinds
    assert KIND_MEETING_OVER not in kinds


def test_meeting_over_takes_priority():
    tk = _tk3()
    tk.begin(now=0.0)
    ms = tk.poll(now=200.0)                        # 全体180秒を超過
    assert ms[0].kind == KIND_MEETING_OVER         # 最優先
    tk.acknowledge("meeting_over")
    assert KIND_MEETING_OVER not in _kinds(tk.poll(now=205.0))
