"""meeting.proactive の VoiceGate / 積極度ポリシー / フレーズ生成のテスト"""

from facilitator.meeting.proactive import (
    VoiceGate,
    normalize_level,
    voice_allowed,
    move_voice_allowed,
    build_phrase,
    LEVEL_SILENT,
    LEVEL_QUIET,
    LEVEL_BALANCED,
    LEVEL_ACTIVE,
)
from facilitator.meeting.timekeeper import (
    Milestone,
    KIND_ITEM_WRAP,
    KIND_ITEM_OVER,
    KIND_MEETING_WRAP,
    KIND_MEETING_OVER,
)


# ---- レベル正規化 ----

def test_normalize_level():
    assert normalize_level("SILENT") == LEVEL_SILENT
    assert normalize_level("ACTIVE") == LEVEL_ACTIVE
    assert normalize_level("balanced") == LEVEL_BALANCED
    assert normalize_level("") == LEVEL_BALANCED
    assert normalize_level(None) == LEVEL_BALANCED
    assert normalize_level("なんか変な値") == LEVEL_BALANCED


# ---- 積極度ポリシー: どの越え目を音声化するか ----

def test_silent_level_blocks_all_milestone_voice():
    for kind in (KIND_ITEM_WRAP, KIND_ITEM_OVER, KIND_MEETING_WRAP, KIND_MEETING_OVER):
        m = Milestone(key="m", kind=kind, at_risk=True)
        assert voice_allowed(LEVEL_SILENT, m) is False


def test_meeting_milestones_voiced_at_all_levels():
    for kind in (KIND_MEETING_WRAP, KIND_MEETING_OVER):
        m = Milestone(key="m", kind=kind)
        for lv in (LEVEL_QUIET, LEVEL_BALANCED, LEVEL_ACTIVE):
            assert voice_allowed(lv, m) is True


def test_item_wrap_only_balanced_and_active():
    m = Milestone(key="wrap:0", kind=KIND_ITEM_WRAP)
    assert voice_allowed(LEVEL_QUIET, m) is False
    assert voice_allowed(LEVEL_BALANCED, m) is True
    assert voice_allowed(LEVEL_ACTIVE, m) is True


def test_item_over_gated_by_at_risk_except_active():
    at_risk = Milestone(key="over:0", kind=KIND_ITEM_OVER, at_risk=True)
    not_risk = Milestone(key="over:1", kind=KIND_ITEM_OVER, at_risk=False)
    # quiet / balanced: 残りが危うい時だけ
    assert voice_allowed(LEVEL_QUIET, at_risk) is True
    assert voice_allowed(LEVEL_QUIET, not_risk) is False
    assert voice_allowed(LEVEL_BALANCED, not_risk) is False
    # active: 危うくなくても必ず一度促す
    assert voice_allowed(LEVEL_ACTIVE, not_risk) is True


# ---- フレーズ生成 ----

def test_build_phrase_contains_item_and_is_proposal_form():
    m = Milestone(key="wrap:0", kind=KIND_ITEM_WRAP, item_text="課題の洗い出し (20分)", remaining_sec=90)
    p = build_phrase(m)
    assert "課題の洗い出し" in p           # (20分) は除去され本文が入る
    assert p.endswith("ましょう。")         # 前向き・提案文で交通整理する
    assert "？" not in p and "か。" not in p


def test_build_phrase_all_kinds_nonempty():
    for kind in (KIND_ITEM_WRAP, KIND_ITEM_OVER, KIND_MEETING_WRAP, KIND_MEETING_OVER):
        assert build_phrase(Milestone(key="k", kind=kind, item_text="X", remaining_sec=120))


def test_move_voice_allowed_by_proactive_level():
    assert move_voice_allowed(LEVEL_SILENT, "high") is False
    assert move_voice_allowed(LEVEL_QUIET, "high") is False
    assert move_voice_allowed(LEVEL_BALANCED, "high") is True
    assert move_voice_allowed(LEVEL_BALANCED, "medium") is False
    assert move_voice_allowed(LEVEL_ACTIVE, "high") is True
    assert move_voice_allowed(LEVEL_ACTIVE, "medium") is True
    assert move_voice_allowed(LEVEL_ACTIVE, "low") is False


# ---- VoiceGate: 間合い・声の予算・バックオフ ----

def _gate():
    return VoiceGate(gap_sec=3, cooldown_sec=90, max_hold_sec=25,
                     backoff_mult=2.5, backoff_window_sec=300)


def test_gate_speaks_when_gap_and_budget_ok():
    g = _gate()
    assert g.can_speak("k", now=100, is_speaking=False, silence_dur=5, urgency="normal") is True


def test_gate_blocks_while_ai_speaking():
    g = _gate()
    assert g.can_speak("k", now=100, is_speaking=True, silence_dur=99, urgency="critical") is False


def test_gate_enforces_cooldown_budget():
    g = _gate()
    g.note_spoken(100)
    assert g.ready(150) is False                                    # 50 < 90
    assert g.can_speak("k", now=150, is_speaking=False, silence_dur=9, urgency="normal") is False
    assert g.ready(200) is True                                     # 100 >= 90
    assert g.can_speak("k", now=200, is_speaking=False, silence_dur=9, urgency="normal") is True


def test_gate_requires_gap_for_normal():
    g = _gate()
    g.note_spoken(0)
    # 予算は足りるが間合いが無い（人がまだ話している）
    assert g.can_speak("k", now=200, is_speaking=False, silence_dur=1, urgency="normal") is False


def test_gate_critical_relents_after_max_hold():
    g = _gate()
    g.note_spoken(0)
    g.register("k", now=300)
    # 間合いは無いが緊急。まだ待ち始めたばかりなら喋らない
    assert g.can_speak("k", now=300, is_speaking=False, silence_dur=1, urgency="critical") is False
    # max_hold(25秒)以上待たされたら間合いを緩めて割り込む
    assert g.can_speak("k", now=330, is_speaking=False, silence_dur=1, urgency="critical") is True


def test_gate_backoff_widens_cooldown_after_dismiss():
    g = _gate()
    g.note_spoken(0)
    g.note_dismissed(0)                     # backoff_until = 300
    assert g.ready(100) is False            # 実効クールダウン 90*2.5=225、経過100 < 225
    assert g.ready(400) is True             # バックオフ窓を過ぎ通常90に戻る
