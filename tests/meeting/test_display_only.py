from unittest.mock import MagicMock

import facilitator.app as module
from facilitator.app import FacilitatorAI
from facilitator.meeting.agenda import AgendaManager
from facilitator.meeting.analysis import MeetingAnalysis, SUMMARY_SYSTEM_PROMPT


def test_analysis_skips_llm_without_summary_or_personas():
    llm = MagicMock()
    agenda = MagicMock()
    analysis = MeetingAnalysis(llm, agenda, auto_summary=False, personas_enabled=False)
    data = analysis.update('来週の予定を相談します')
    llm.complete.assert_not_called()
    assert data == {'summary': '', 'action_items': [], 'facilitation_moves': []}
    agenda.format_for_prompt.assert_not_called()


def test_background_summary_reaches_persona_context_with_agenda():
    llm = MagicMock()
    agenda = AgendaManager(['発売時期'])
    analysis = MeetingAnalysis(llm, agenda, auto_summary=False, personas_enabled=True)
    llm.complete.side_effect = [
        '{"summary":"前回の要点"}',
        '{"summary":"発売時期は未決定"}',
        '{"opinions":[{"id":"neutral","text":"期限を確認しましょう"}]}',
    ]
    analysis.update('発売時期を相談中')
    data = analysis.update('今週中に決めたい')
    call = llm.complete.call_args.kwargs
    assert call['system_prompt'] == SUMMARY_SYSTEM_PROMPT
    assert call['json_mode'] is True
    assert '前回の要点' in call['prompt']
    assert '1. 発売時期' in call['prompt']
    assert data['summary'] == ''
    opinions = analysis.update_personas('[12:00] user: 今週中に決めたい')
    prompt = llm.complete.call_args.kwargs['prompt']
    assert '発売時期は未決定' in prompt
    assert '1. 発売時期' in prompt
    assert '今週中に決めたい' in prompt
    assert opinions[0]['text'] == '期限を確認しましょう'


def test_shutdown_does_not_save_summary(monkeypatch):
    app = FacilitatorAI.__new__(FacilitatorAI)
    for name in ('_speech_input', 'trigger', '_tts_player', '_save_summary'):
        setattr(app, name, MagicMock())
    monkeypatch.setattr(module, 'AUTO_SUMMARY_ENABLED', False)
    app.stop()
    app._save_summary.assert_not_called()
    app._speech_input.close.assert_called_once()
