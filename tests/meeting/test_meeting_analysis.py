import json
import threading
from unittest.mock import MagicMock

import pytest

from facilitator.meeting.agenda import AgendaManager
from facilitator.meeting.analysis import MeetingAnalysis
import facilitator.meeting.analysis as module
import facilitator.app as app_module
from facilitator.app import FacilitatorAI
from facilitator.meeting.summary import SummaryWriter


def test_full_analysis_retains_previous_results_for_updates_and_personas():
    llm = MagicMock()
    analysis = MeetingAnalysis(llm, AgendaManager(['公開判定']), auto_summary=True, personas_enabled=True)
    result = {'summary': '水曜に判定', 'action_items': ['担当を確認']}
    llm.complete.side_effect = [json.dumps(result), json.dumps(result),
                               '{"opinions":[{"id":"neutral","text":"基準を決めましょう"}]}', 'invalid']
    assert analysis.update('水曜に判定します')['summary'] == '水曜に判定'
    analysis.update('担当を確認します')
    assert '水曜に判定' in llm.complete.call_args.kwargs['prompt']
    assert '担当を確認' in llm.complete.call_args.kwargs['prompt']
    opinions = analysis.update_personas('基準を相談中')
    assert '水曜に判定' in llm.complete.call_args.kwargs['prompt']
    assert analysis.update_personas('続けて相談') == []
    assert analysis.personas == opinions
    assert '基準を決めましょう' in llm.complete.call_args.kwargs['prompt']


def test_agenda_notes_preserve_empty_updates_and_merge_other_notes():
    llm = MagicMock()
    agenda = AgendaManager(['公開判定 (5分)'])
    analysis = MeetingAnalysis(llm, agenda, auto_summary=True, personas_enabled=False)
    responses = [
        {'current_item': '公開判定', 'notes': ['水曜に確認']},
        {'current_item': '公開判定', 'notes': []},
        {'current_item': 'その他', 'notes': ['脱線']},
        {'current_item': 'その他', 'notes': ['脱線', '追加']},
        {'current_item': '不明', 'notes': ['無関係']},
    ]
    llm.complete.side_effect = [json.dumps(r) for r in responses]
    def track():
        return analysis.track_agenda(agenda.format_for_prompt(), '会話')
    assert track() == ('公開判定 (5分)', ['水曜に確認'])
    assert track() == ('公開判定 (5分)', [])
    assert analysis.agenda_notes['公開判定 (5分)'] == ['水曜に確認']
    assert track() == ('その他', ['脱線'])
    assert track() == ('その他', ['脱線', '追加'])
    assert track() == ('', [])


def test_topic_interval_starts_after_completion_and_failures_allow_retry(monkeypatch):
    llm = MagicMock()
    analysis = MeetingAnalysis(llm, AgendaManager([]), auto_summary=True, personas_enabled=False)
    monkeypatch.setattr(module, 'TOPIC_EXTRACT_INTERVAL', 30)
    monkeypatch.setattr(module.time, 'time', lambda: 110)
    llm.complete.side_effect = [
        '{"topics":[{"text":"公開判定","notes":["水曜"]}]}',
        RuntimeError('offline'), '{"topics":[]}',
    ]
    topics = analysis.extract_topics('公開について相談', 100)
    assert topics == [{'text': '公開判定', 'notes': ['水曜']}]
    assert analysis.extract_topics('続き', 139) is None
    assert llm.complete.call_count == 1
    with pytest.raises(RuntimeError):
        analysis.extract_topics('続き', 140)
    assert analysis.topics == topics
    assert analysis.extract_topics('続き', 140) == []
    assert '公開判定' in llm.complete.call_args.kwargs['prompt']


@pytest.mark.parametrize('auto_summary', [False, True])
def test_analysis_loop_publishes_results_and_saves_same_state(tmp_path, monkeypatch, auto_summary):
    # 配線だけは実際のループを通し、解析の詳細は上の interface テストで検証する。
    app = FacilitatorAI.__new__(FacilitatorAI)
    app._agenda = AgendaManager(['公開判定'])
    llm = MagicMock()
    llm.complete.side_effect = [
        '{"summary":"水曜に判定"}',
        '{"current_item":"公開判定","notes":["水曜に確認"]}',
    ]
    app._meeting_analysis = MeetingAnalysis(llm, app._agenda, auto_summary=auto_summary, personas_enabled=True)
    app._is_running = True
    app._new_lines = app_module.ANALYSIS_MIN_NEW_LINES
    app._speaking = threading.Event()
    app._read_context = lambda: '水曜に公開判定します'
    app._maybe_announce_facilitation_move = MagicMock(return_value=False)
    app._prune_announced_moves = MagicMock()
    app._timekeeper = MagicMock()
    app.events = MagicMock()
    app.events.on_analysis.side_effect = lambda _: setattr(app, '_is_running', False)
    monkeypatch.setattr(app_module, 'AUTO_SUMMARY_ENABLED', auto_summary)
    monkeypatch.setattr(app_module.time, 'sleep', lambda _: None)

    app._analysis_loop()

    app.events.on_analysis.assert_called_once_with(app._meeting_analysis.analysis)
    if auto_summary:
        app._timekeeper.set_current_item.assert_called_once_with('公開判定')
        app.events.on_agenda_notes.assert_called_once_with('公開判定', ['水曜に確認'])
        app._session_id = 'session_0001'
        app._summary_writer = SummaryWriter(tmp_path)
        app._save_summary()
        content = next(tmp_path.glob('*.md')).read_text()
        assert '水曜に判定' in content and '水曜に確認' in content
    else:
        llm.complete.assert_called_once()
        app.events.on_agenda_notes.assert_not_called()
        assert app.events.on_analysis.call_args.args[0]['summary'] == ''
