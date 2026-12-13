import json
import threading
import time
import numpy as np
import pytest
from unittest.mock import patch, MagicMock


@pytest.fixture
def transcriber():
    from facilitator.audio.stt_transcriber import STTTranscriber
    t = STTTranscriber(host="localhost", port=9090, model="base", language="ja")
    return t


def test_initial_state(transcriber):
    assert not transcriber.is_running
    assert transcriber.model == "base"
    assert transcriber.language == "ja"


def test_build_url_with_path():
    from facilitator.audio.stt_transcriber import STTTranscriber

    t = STTTranscriber(
        host="10.0.0.1",
        port=443,
        path="/whisperlive",
        model="base",
        language="ja",
        tls=True,
    )

    assert t._build_url() == "wss://10.0.0.1:443/whisperlive"


def test_build_url_normalizes_path():
    from facilitator.audio.stt_transcriber import STTTranscriber

    t = STTTranscriber(
        host="example.internal",
        port=443,
        path="whisperlive/",
        model="base",
        language="ja",
        tls=True,
    )

    assert t.path == "/whisperlive"
    assert t._build_url() == "wss://example.internal:443/whisperlive"


def test_send_audio_noop_when_not_running(transcriber):
    """未接続時にsend_audioを呼んでもエラーにならないこと"""
    transcriber.send_audio(np.zeros(1600, dtype=np.float32))


def test_send_audio_failure_marks_not_running(transcriber):
    transcriber._is_running = True
    transcriber._ws = MagicMock()
    transcriber._ws.send.side_effect = RuntimeError("broken pipe")

    transcriber.send_audio(np.zeros(1600, dtype=np.float32))

    assert not transcriber.is_running


def test_reconnect_uses_short_timeout(transcriber):
    called = {}

    def fake_connect(timeout):
        called["timeout"] = timeout
        transcriber._is_running = True
        transcriber._is_ready = True

    transcriber.reconnect_timeout = 12
    transcriber._connect = fake_connect
    transcriber._close_ws = MagicMock()

    assert transcriber.reconnect() is True
    assert called["timeout"] == 12
    assert transcriber.is_running


def test_reconnect_skips_after_user_close(transcriber):
    transcriber._closed_by_user = True
    transcriber._connect = MagicMock()

    assert transcriber.reconnect() is False
    transcriber._connect.assert_not_called()


def test_handle_new_text_calls_callback(transcriber, tmp_path):
    received = []
    transcriber.set_transcript_callback(lambda t: received.append(t))

    session_file = str(tmp_path / "session.txt")
    with patch("facilitator.audio.stt_transcriber.get_current_session_path", return_value=session_file), \
         patch("facilitator.audio.stt_transcriber.append_to_session"):
        transcriber._handle_new_text("こんにちは")

    assert received == ["こんにちは"]


def test_handle_new_text_can_skip_session_recording():
    from facilitator.audio.stt_transcriber import STTTranscriber

    t = STTTranscriber(record_session=False, log_prefix="STT/PTT")
    received = []
    t.set_transcript_callback(lambda text: received.append(text))

    with patch("facilitator.audio.stt_transcriber.append_to_session") as append_mock:
        t._handle_new_text("PTT質問です")

    append_mock.assert_not_called()
    assert received == ["PTT質問です"]


def test_clear_completed_texts(transcriber):
    transcriber._completed_texts.add("同じ質問")

    transcriber.clear_completed_texts()

    assert transcriber._completed_texts == set()


def test_on_message_ignores_wrong_uid(transcriber):
    received = []
    transcriber.set_transcript_callback(lambda t: received.append(t))

    msg = json.dumps({"uid": "wrong-uid", "segments": [{"text": "hi", "completed": True}]})
    transcriber._on_message(None, msg)
    assert received == []


def test_on_message_server_ready(transcriber):
    msg = json.dumps({"uid": transcriber.uid, "message": "SERVER_READY", "backend": "reazonspeech"})
    transcriber._on_message(None, msg)
    assert transcriber._is_ready


def test_on_message_completed_segment(transcriber, tmp_path):
    received = []
    transcriber.set_transcript_callback(lambda t: received.append(t))

    session_file = str(tmp_path / "session.txt")
    with patch("facilitator.audio.stt_transcriber.get_current_session_path", return_value=session_file), \
         patch("facilitator.audio.stt_transcriber.append_to_session"):
        msg = json.dumps({
            "uid": transcriber.uid,
            "segments": [{"text": "テスト発話", "completed": True}],
        })
        transcriber._on_message(None, msg)

    assert "テスト発話" in received


def test_on_message_duplicate_segment_ignored(transcriber, tmp_path):
    received = []
    transcriber.set_transcript_callback(lambda t: received.append(t))

    session_file = str(tmp_path / "session.txt")
    msg = json.dumps({
        "uid": transcriber.uid,
        "segments": [{"text": "重複テスト", "completed": True}],
    })

    with patch("facilitator.audio.stt_transcriber.get_current_session_path", return_value=session_file), \
         patch("facilitator.audio.stt_transcriber.append_to_session"):
        transcriber._on_message(None, msg)
        transcriber._on_message(None, msg)  # 2回目は無視される

    assert received.count("重複テスト") == 1


def test_on_message_disconnect(transcriber):
    transcriber._is_running = True
    msg = json.dumps({"uid": transcriber.uid, "message": "DISCONNECT"})
    transcriber._on_message(None, msg)
    assert not transcriber._is_running


def test_on_message_error_sets_flag(transcriber):
    msg = json.dumps({"uid": transcriber.uid, "status": "ERROR", "message": "Failed to load model: foo"})
    transcriber._on_message(None, msg)
    assert transcriber._server_error == "Failed to load model: foo"


def test_identical_words_at_different_times_are_both_recorded(transcriber):
    transcriber._handle_new_text = MagicMock()
    for start in (0, 4, 4):
        transcriber._on_message(None, json.dumps({"uid": transcriber.uid, "segments": [
            {"text": "はい", "start": start, "end": start + 1, "completed": True},
        ]}))
    assert transcriber._handle_new_text.call_count == 2


def test_utterance_waits_for_final_segment_and_adds_tail(transcriber):
    transcriber._is_running = True
    transcriber._handle_new_text = MagicMock()
    transcriber._ws = MagicMock()

    def server_receive(payload, opcode):
        audio = np.frombuffer(payload, dtype=np.float32)
        assert len(audio) == 16000 + 3200
        assert not np.any(audio[-16000:])
        transcriber._on_message(None, json.dumps({"uid": transcriber.uid, "segments": [
            {"text": "前半", "start": 0, "end": 0.1, "completed": True},
            {"text": "後半", "start": 0.1, "end": 0.2, "completed": False},
        ]}))
        assert not transcriber._utterance_done.is_set()
        transcriber._on_message(None, json.dumps({"uid": transcriber.uid, "segments": [
            {"text": "前半", "start": 0, "end": 0.1, "completed": True},
            {"text": "後半", "start": 0.1, "end": 0.2, "completed": True},
        ]}))

    transcriber._ws.send.side_effect = server_receive
    assert transcriber.send_utterance(np.ones(3200, dtype=np.float32), threading.Event(), 1)
    assert transcriber._handle_new_text.call_count == 2


def test_old_completed_message_does_not_acknowledge_new_audio(transcriber):
    transcriber._utterance_start = 5
    transcriber._handle_new_text = MagicMock()
    transcriber._on_message(None, json.dumps({"uid": transcriber.uid, "segments": [
        {"text": "前の発言", "start": 0, "end": 3, "completed": True},
    ]}))
    assert not transcriber._utterance_done.is_set()


def test_server_suppressed_repeated_utterance_is_preserved(transcriber):
    transcriber._handle_new_text = MagicMock()
    old = {"text": "はい", "start": 0, "end": 1, "completed": True}
    transcriber._on_message(None, json.dumps({"uid": transcriber.uid, "segments": [old]}))
    transcriber._utterance_start = 2
    repeated = {"text": "はい", "start": 2.1, "end": 3, "completed": False}
    transcriber._on_message(None, json.dumps({"uid": transcriber.uid, "segments": [old, repeated]}))
    assert not transcriber._utterance_done.is_set()
    # A compatible server may omit a repeated final segment after provisional text.
    transcriber._on_message(None, json.dumps({"uid": transcriber.uid, "segments": [old]}))
    assert transcriber._utterance_done.is_set()
    transcriber._on_message(None, json.dumps({"uid": transcriber.uid, "segments": [old]}))
    assert transcriber._handle_new_text.call_count == 2


def test_timeout_returns_failure(transcriber):
    transcriber._is_running = True
    transcriber._ws = MagicMock()
    assert not transcriber.send_utterance(np.ones(512, dtype=np.float32), threading.Event(), 0.01)


def test_delayed_transcript_uses_bound_session(transcriber):
    transcriber.set_session("original-meeting.txt")
    with patch("facilitator.audio.stt_transcriber.append_to_session") as append:
        transcriber._handle_new_text("遅れて到着")
    append.assert_called_once_with("original-meeting.txt", "遅れて到着", speaker="user")


def test_utterance_handshake_requests_fewer_repeated_inferences(transcriber):
    transcriber.utterance_mode = True
    ws = MagicMock()
    transcriber._on_open(ws)
    options = json.loads(ws.send.call_args.args[0])
    assert options["same_output_threshold"] == 1
    assert options["use_vad"] is True
