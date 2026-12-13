from unittest.mock import MagicMock

import pytest

import facilitator.app as module
import facilitator.audio.speech_input as input_module
from facilitator.app import FacilitatorAI
from facilitator.audio.stt_transcriber import STTTranscriber
from facilitator.meeting.session_manager import SessionStore


@pytest.mark.parametrize('source,collecting', [('normal', False), ('ptt', True), ('ptt', False)])
def test_both_stt_paths_record_and_notify_once(tmp_path, monkeypatch, source, collecting):
    path = tmp_path / 'session.txt'
    path.touch()
    for dependency in ('AudioCapture', 'QwenClient', 'VoiceVoxClient', 'TtsPlayer', 'KeyTrigger'):
        monkeypatch.setattr(module, dependency, MagicMock())
    monkeypatch.setattr(module, 'create_session', lambda: (str(path), 'session_0001'))
    monkeypatch.setattr(module, 'AGENDA_FILE', '')
    monkeypatch.setattr(input_module, 'VAD_ENABLED', False)
    monkeypatch.setattr(module.threading, 'Thread', MagicMock())
    events = MagicMock()
    app = FacilitatorAI(events=events)
    app.transcriber.initialize = MagicMock()
    app.start()
    if collecting:
        app.audio.get_chunk.return_value = []
        app.ptt_transcriber.initialize = MagicMock()
        app.start_question_recording()
    client = app.transcriber if source == 'normal' else app.ptt_transcriber
    client.set_session(str(tmp_path / 'unused.txt'))
    # 通知時点で保存済みであることも、実際のSTTコールバック経由で確認する。
    def verify_recorded(text, ts):
        assert text in app.session.read()
    events.on_transcript.side_effect = verify_recorded

    client._handle_new_text('確定した発話です')

    assert path.read_text().count('user: 確定した発話です') == 1
    assert not (tmp_path / 'unused.txt').exists()
    events.on_transcript.assert_called_once()
    assert app._new_lines == app._persona_new_lines == 1
    assert app._last_transcript_at > 0
    expected_questions = ['確定した発話です'] if source == 'ptt' and collecting else []
    assert app._speech_input._ptt_texts == expected_questions
    assert app._speech_input._ptt_text_event.is_set() == bool(expected_questions)


def test_standalone_stt_still_records_before_callback(tmp_path):
    path = tmp_path / 'standalone.txt'
    client = STTTranscriber()
    client.set_session(str(path))
    received = []
    client.set_transcript_callback(lambda text: received.append(SessionStore(path).read()))

    client._handle_new_text('単独利用の発話')

    assert path.read_text().count('user: 単独利用の発話') == 1
    assert received == [path.read_text()]
