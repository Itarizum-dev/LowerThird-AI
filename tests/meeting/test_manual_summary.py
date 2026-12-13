import json
import threading
from unittest.mock import MagicMock

import pytest

from facilitator.app import FacilitatorAI
from facilitator.meeting.manual_summary import DEFAULT_REQUEST, build_system_prompt, extract_keywords, parse_summary
from facilitator.meeting.session_manager import SessionStore

POINTS = [{'title': f'提案{i}', 'detail': '発話に基づく説明', 'evidence': '議論の要旨', 'next_step': '最初の一歩'} for i in range(3)]
SUMMARY = {'heading': 'AI活用 3つの提案', 'lead': 'まとめの一文', 'points': POINTS}


def test_parse_summary_requires_three_complete_points():
    assert parse_summary('```json\n' + json.dumps(SUMMARY) + '\n```') == SUMMARY
    assert parse_summary(json.dumps({'points': POINTS}))['heading'] == '会議のまとめ'
    missing = [{**p, 'evidence': ''} for p in POINTS]
    too_long = [{**p, 'detail': 'あ' * 401} for p in POINTS]
    for data in ({'points': POINTS[:2]}, {'points': [{}, {}, {}]}, [], {'points': POINTS * 2},
                 {'points': missing}, {'points': too_long}):
        with pytest.raises(ValueError):
            parse_summary(json.dumps(data))


def test_system_prompt_uses_configured_request_or_default():
    assert '社内でAI活用を進める提案' in build_system_prompt('社内でAI活用を進める提案を3つ')
    assert DEFAULT_REQUEST in build_system_prompt('  ')


def test_extract_keywords_returns_repeated_terms_by_frequency():
    texts = ['AIで議事録を楽にしたい', '議事録はAIで作る', 'AIの研修も', '感じとしては感じ']
    assert extract_keywords(texts) == ['AI', '議事録']


def make_app(tmp_path, text):
    app = FacilitatorAI.__new__(FacilitatorAI)
    path = tmp_path / 'session.txt'
    path.write_text(text)
    app.session = SessionStore(path)
    app._manual_summary_lock = threading.Lock()
    app.events = MagicMock()
    app.llm = MagicMock()
    app.tts = MagicMock()
    app._tts_player = MagicMock()
    return app


def test_manual_summary_uses_transcript_without_speaking(tmp_path):
    app = make_app(tmp_path, '[12:00:00] user: 水曜に確認します\n[12:01:00] ai: 無関係な回答')
    app.llm.complete.return_value = json.dumps(SUMMARY)
    app._manual_summary_lock.acquire()
    app._manual_summary_worker()
    calls = [c.args[0] for c in app.events.on_manual_summary.call_args_list]
    assert calls == [{'state': 'loading', 'keywords': []}, {'state': 'done', **SUMMARY}]
    prompt = app.llm.complete.call_args.kwargs['prompt']
    assert '水曜に確認' in prompt and '無関係な回答' not in prompt
    assert app.llm.complete.call_args.kwargs['json_mode'] is True
    assert not app._manual_summary_lock.locked()
    assert not app.tts.mock_calls and not app._tts_player.mock_calls


@pytest.mark.parametrize('text, response', [('', ''), ('[12:00:00] user: 会話', 'invalid')])
def test_empty_or_invalid_summary_reports_error_and_allows_retry(tmp_path, text, response):
    app = make_app(tmp_path, text)
    app.llm.complete.return_value = response
    app._manual_summary_lock.acquire()
    app._manual_summary_worker()
    assert app.events.on_manual_summary.call_args.args[0]['state'] == 'error'
    assert not app._manual_summary_lock.locked()
    if not text:
        app.llm.complete.assert_not_called()


def test_repeated_click_does_not_start_another_request(tmp_path):
    app = make_app(tmp_path, '')
    app._manual_summary_lock.acquire()
    app.request_manual_summary()
    app.events.on_manual_summary.assert_not_called()
    app.llm.complete.assert_not_called()
