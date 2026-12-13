from facilitator.app import FacilitatorAI
from facilitator.meeting.analysis import MeetingAnalysis
from unittest.mock import MagicMock
import threading


def _app(level: str):
    app = FacilitatorAI.__new__(FacilitatorAI)
    app._meeting_analysis = MeetingAnalysis(None, None, auto_summary=True, personas_enabled=False)
    app._speech_input = MagicMock(last_voice_at=0, question_busy=False)
    app._proactive_level = level
    app._announced_move_keys = set()
    return app


def test_select_facilitation_move_none_when_no_moves():
    app = _app("active")
    app._meeting_analysis.analysis = {
        "summary": "",
        "action_items": [],
        "facilitation_moves": [],
    }

    key, move = app._select_facilitation_move()

    assert key == ""
    assert move is None


def test_select_facilitation_move_uses_proactive_level():
    app = _app("balanced")
    app._meeting_analysis.analysis = {
        "summary": "",
        "action_items": [],
        "facilitation_moves": [
            {
                "type": "focus",
                "priority": "medium",
                "reason": "",
                "phrase": "論点を整理しましょう。",
            },
            {
                "type": "clarify_action",
                "priority": "high",
                "reason": "",
                "phrase": "担当と期限を確定する流れに移りましょう。",
            },
        ],
    }

    key, move = app._select_facilitation_move()

    assert key.endswith("担当と期限を確定する流れに移りましょう。")
    assert move["priority"] == "high"


def test_select_facilitation_move_silent_level_selects_nothing():
    app = _app("silent")
    app._meeting_analysis.analysis = {
        "summary": "",
        "action_items": [],
        "facilitation_moves": [
            {
                "type": "clarify_action",
                "priority": "high",
                "reason": "",
                "phrase": "担当と期限を確定する流れに移りましょう。",
            },
        ],
    }

    key, move = app._select_facilitation_move()

    assert key == ""
    assert move is None


def test_select_facilitation_move_skips_already_announced():
    app = _app("active")
    move = {
        "type": "focus",
        "priority": "high",
        "reason": "",
        "phrase": "論点を整理しましょう。",
    }
    app._meeting_analysis.analysis = {
        "summary": "",
        "action_items": [],
        "facilitation_moves": [move],
    }
    app._announced_move_keys.add(app._move_key(move))

    key, selected = app._select_facilitation_move()

    assert key == ""
    assert selected is None


def test_prune_announced_moves_allows_reappeared_move_later():
    app = _app("active")
    old_move = {
        "type": "focus",
        "priority": "high",
        "reason": "",
        "phrase": "論点を整理しましょう。",
    }
    app._announced_move_keys.add(app._move_key(old_move))

    app._prune_announced_moves([])

    assert app._announced_move_keys == set()


def test_maybe_announce_does_nothing_without_facilitation_moves():
    app = _app("active")
    app._meeting_analysis.analysis = {
        "summary": "",
        "action_items": [],
        "facilitation_moves": [],
    }
    app._last_transcript_at = 0
    app._last_silence_trigger_at = -1000
    app._speaking = threading.Event()
    app._announcing = threading.Event()
    app._voice_gate = MagicMock()
    app._announce = MagicMock()

    assert app._maybe_announce_facilitation_move(now=1000) is False
    app._announce.assert_not_called()
    app._voice_gate.register.assert_not_called()


def test_maybe_announce_uses_facilitation_move():
    app = _app("active")
    app._meeting_analysis.analysis = {
        "summary": "",
        "action_items": [],
        "facilitation_moves": [
            {
                "type": "clarify_action",
                "priority": "high",
                "reason": "",
                "phrase": "担当と期限を確定する流れに移りましょう。",
            }
        ],
    }
    app._last_transcript_at = 0
    app._last_silence_trigger_at = -1000
    app._speaking = threading.Event()
    app._announcing = threading.Event()
    app._voice_gate = MagicMock()
    app._voice_gate.can_speak.return_value = True
    app._announce = MagicMock()

    assert app._maybe_announce_facilitation_move(now=1000) is True
    app._announce.assert_called_once_with(
        "担当と期限を確定する流れに移りましょう。",
        "move:clarify_action",
    )
    assert app._last_silence_trigger_at == 1000


def test_maybe_announce_can_run_without_long_idle_after_analysis():
    app = _app("active")
    app._meeting_analysis.analysis = {
        "summary": "",
        "action_items": [],
        "facilitation_moves": [
            {
                "type": "clarify_action",
                "priority": "high",
                "reason": "",
                "phrase": "担当と期限を確定する流れに移りましょう。",
            }
        ],
    }
    app._last_transcript_at = 995
    app._last_silence_trigger_at = -1000
    app._speaking = threading.Event()
    app._announcing = threading.Event()
    app._voice_gate = MagicMock()
    app._voice_gate.can_speak.return_value = True
    app._announce = MagicMock()

    assert app._maybe_announce_facilitation_move(now=1000, require_idle_timeout=False) is True
    app._announce.assert_called_once()


def test_maybe_announce_waits_for_long_idle_in_idle_mode():
    app = _app("active")
    app._meeting_analysis.analysis = {
        "summary": "",
        "action_items": [],
        "facilitation_moves": [
            {
                "type": "clarify_action",
                "priority": "high",
                "reason": "",
                "phrase": "担当と期限を確定する流れに移りましょう。",
            }
        ],
    }
    app._last_transcript_at = 995
    app._last_silence_trigger_at = -1000
    app._speaking = threading.Event()
    app._announcing = threading.Event()
    app._voice_gate = MagicMock()
    app._announce = MagicMock()

    assert app._maybe_announce_facilitation_move(now=1000, require_idle_timeout=True) is False
    app._announce.assert_not_called()
