from threading import Event, Thread
from unittest.mock import MagicMock

import numpy as np
import pytest

import facilitator.audio.speech_input as module
from facilitator.meeting.session_manager import SessionStore, extract_user_texts
from facilitator.audio.speech_input import SpeechInput
from facilitator.audio.audio_capture import AudioCapture


class InlineThread:
    def __init__(self, target, **kwargs):
        self.target = target

    def start(self):
        self.target()


class DormantThread(InlineThread):
    def start(self):
        pass

    def join(self, timeout=None):
        pass


@pytest.fixture
def recorder(tmp_path, monkeypatch):
    monkeypatch.setattr(module, 'VAD_ENABLED', False)
    monkeypatch.setattr(module, 'PTT_STABLE_SECONDS', 0)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    monkeypatch.setattr(module.threading, 'Thread', DormantThread)
    path = tmp_path / 'session.txt'
    path.write_text('[10:00:00] user: 既存の議事録です\n')
    session = SessionStore(path)
    audio = MagicMock()
    audio.get_chunk.return_value = np.empty(0)
    normal = MagicMock(is_running=False)
    ptt = MagicMock(is_running=False)
    for client in (normal, ptt):
        client.set_transcript_callback.side_effect = lambda cb, c=client: setattr(c, 'emit', cb)
        client.initialize.side_effect = lambda c=client: setattr(c, 'is_running', True)
    recorder = SpeechInput(
        audio, normal, ptt, session, events=MagicMock(),
        on_transcript=lambda text: session.append(text, speaker='user'),
        on_question=MagicMock(), say=MagicMock(), is_speaking=lambda: False,
    )
    recorder.start('session_0001')
    monkeypatch.setattr(module.threading, 'Thread', InlineThread)
    return recorder


def test_extract_user_texts_ignores_ai_and_blank_lines():
    assert extract_user_texts(['', '[10:00:00] user: 質問', '[10:00:01] AI: 回答']) == ['質問']


def test_ptt_keeps_voice_onset_buffered_at_button_press(recorder):
    audio = AudioCapture(sample_rate=16000)
    # ボタン操作と同時に話し始め、録音コールバックには語頭が既に届いている。
    onset = np.ones(1600, dtype=np.float32)
    audio._chunks.append(onset)
    audio._buffer_len = len(onset)
    recorder.audio = audio

    recorder.start_question_recording()
    recorder.drain()

    sent = [call.args[0] for call in recorder.ptt_transcriber.send_audio.call_args_list]
    assert sent, 'PTT押下時の語頭が通常STTへ流れ、PTT専用STTには届いていない'
    assert np.array_equal(np.concatenate(sent), onset)


@pytest.mark.parametrize('vad', [False, True])
@pytest.mark.parametrize('muted', [False, True])
def test_ptt_pre_roll_keeps_onset_without_older_meeting_audio(recorder, monkeypatch, vad, muted):
    monkeypatch.setattr(module, 'PTT_PRE_ROLL_MS', 300)
    if muted:
        assert recorder.toggle_mute()
    audio = AudioCapture(sample_rate=16000)
    older = np.full(11200, 2, dtype=np.float32)
    onset = np.ones(4800, dtype=np.float32)
    audio._chunks.extend((older, onset))
    audio._buffer_len = len(older) + len(onset)
    recorder.audio = audio
    if vad:
        recorder._speech_pipeline = MagicMock()
        recorder._ptt_pipeline = MagicMock()
        recorder._ptt_pipeline.wait_idle.return_value = True

    recorder.start_question_recording()
    recorder.drain()

    calls = (recorder._ptt_pipeline.feed if vad else recorder.ptt_transcriber.send_audio).call_args_list
    assert np.array_equal(np.concatenate([call.args[0] for call in calls]), onset)
    assert not recorder.is_muted


def test_ptt_onset_is_kept_even_when_normal_stt_send_is_slow(recorder):
    audio = AudioCapture(sample_rate=16000)
    older = np.full(8000, 2, dtype=np.float32)
    onset = np.ones(4800, dtype=np.float32)
    continuation = np.full(8000, 3, dtype=np.float32)
    audio._chunks.extend((older, onset))
    audio._buffer_len = len(older) + len(onset)
    recorder.audio = audio
    calls = []

    def send_normal(chunk):
        calls.append(chunk)
        if len(calls) == 1:
            # 通常STTへの送信が遅い間にも、マイクには続きの音声が届く。
            with audio._lock:
                audio._chunks.append(continuation)
                audio._buffer_len += len(continuation)
        return True

    recorder.transcriber.send_audio.side_effect = send_normal
    recorder.start_question_recording()
    recorder.drain()

    sent = [call.args[0] for call in recorder.ptt_transcriber.send_audio.call_args_list]
    assert np.array_equal(np.concatenate(sent), np.concatenate((onset, continuation)))


def test_ptt_records_question_uses_prior_context_and_restores_mute(recorder):
    assert recorder.toggle_mute()
    recorder.start_question_recording()
    assert not recorder.is_muted
    recorder.events.on_state.assert_called_once_with('thinking')
    recorder.ptt_transcriber.initialize.assert_called_once()
    recorder.ptt_transcriber.clear_completed_texts.assert_not_called()
    # 通常発話は質問に混ざらず、PTTの確定発話だけを質問として収集する。
    recorder.transcriber.emit('質問中の通常発話')
    recorder.ptt_transcriber.emit('PTTの質問')
    recorder.end_question_recording()

    recorder._on_question.assert_called_once_with(
        'PTTの質問', context_override='[10:00:00] user: 既存の議事録です\n',
    )
    assert recorder.is_muted
    recorder.ptt_transcriber.emit('遅延した発話')
    assert '遅延した発話' in recorder.session.read()
    recorder._on_question.assert_called_once()
    recorder.events.on_state.assert_any_call('idle')


def test_ptt_legacy_release_sends_tail_before_silence(recorder):
    recorder.start_question_recording()
    recorder.ptt_transcriber.emit('質問')
    recorder.audio.get_chunk.side_effect = [np.ones(3), np.empty(0)]
    recorder.end_question_recording()

    calls = recorder.ptt_transcriber.send_audio.call_args_list
    assert len(calls) == 5
    assert np.array_equal(calls[0].args[0], np.ones(3))
    assert all(not call.args[0].any() for call in calls[1:])
    recorder._on_question.assert_called_once()


def test_ptt_connection_failure_restores_mute_and_keeps_delayed_transcript(recorder):
    assert recorder.toggle_mute()
    recorder.ptt_transcriber.initialize.side_effect = RuntimeError('offline')
    recorder.start_question_recording()
    assert recorder.is_muted
    recorder._say_async.assert_called_once_with('音声認識に接続できませんでした。')
    recorder.events.on_state.assert_any_call('idle')
    recorder.ptt_transcriber.emit('失敗後の遅延結果')
    assert '失敗後の遅延結果' in recorder.session.read()
    # 失敗後に再試行でき、前の遅延結果を質問へ持ち越さない。
    recorder.ptt_transcriber.initialize.side_effect = lambda: setattr(recorder.ptt_transcriber, 'is_running', True)
    recorder.start_question_recording()
    recorder.ptt_transcriber.emit('再試行の質問')
    recorder.end_question_recording()
    assert recorder._on_question.call_args.args[0] == '再試行の質問'


def test_ptt_empty_question_and_question_error_restore_mute(recorder, monkeypatch):
    assert recorder.toggle_mute()
    recorder.start_question_recording()
    monkeypatch.setattr(module, 'PTT_WAIT_SECONDS', 0)
    recorder.end_question_recording()
    assert recorder.is_muted
    recorder._on_question.assert_not_called()
    recorder._say_async.assert_called_once_with('音声を認識できませんでした。')
    monkeypatch.setattr(module, 'PTT_WAIT_SECONDS', 1)
    recorder.start_question_recording()
    recorder.ptt_transcriber.emit('質問')
    recorder._on_question.side_effect = RuntimeError('generation failed')
    with pytest.raises(RuntimeError):
        recorder.end_question_recording()
    assert recorder.is_muted
    recorder.events.on_state.assert_any_call('idle')


def test_busy_ptt_does_not_restart_or_clear_question(recorder):
    recorder.start_question_recording()
    recorder.ptt_transcriber.emit('最初の質問')
    recorder.start_question_recording()
    recorder.end_question_recording()
    recorder._on_question.assert_called_once()
    assert recorder._on_question.call_args.args[0] == '最初の質問'


def test_repeated_release_starts_only_one_collector(recorder, monkeypatch):
    recorder.start_question_recording()
    thread = MagicMock()
    monkeypatch.setattr(module.threading, 'Thread', thread)
    recorder.end_question_recording()
    recorder.end_question_recording()
    thread.assert_called_once()


def test_release_during_connection_keeps_only_held_audio_and_restores_mute(recorder, monkeypatch):
    connecting = Event()
    connected = Event()
    restored = Event()
    asked = Event()
    recorder._on_question.side_effect = lambda *a, **kw: asked.set()
    original_finish = recorder._finish_ptt_audio_input

    def connect():
        connecting.set()
        assert connected.wait(2)
        recorder.ptt_transcriber.is_running = True

    def finish_input():
        original_finish()
        restored.set()

    monkeypatch.setattr(module.threading, 'Thread', Thread)
    monkeypatch.setattr(recorder, '_finish_ptt_audio_input', finish_input)
    recorder.ptt_transcriber.initialize.side_effect = connect
    assert recorder.toggle_mute()
    recorder.start_question_recording(background=True)
    assert connecting.wait(2)
    recorder.audio.get_chunk.side_effect = [np.ones(3), np.empty(0)]
    recorder.end_question_recording()
    try:
        assert restored.wait(2)
        assert recorder.is_muted
        assert not recorder._ptt_active
        recorder.audio.get_chunk.side_effect = [np.full(3, 2), np.empty(0)]
        recorder.drain()
    finally:
        connected.set()
        recorder._ptt_connect_thread.join(timeout=2)
    recorder._ptt_texts = ['質問']
    recorder._ptt_text_event.set()
    # 確定待ちワーカーが質問を通知するまで待つ。
    assert asked.wait(2)
    calls = recorder.ptt_transcriber.send_audio.call_args_list
    assert np.array_equal(calls[0].args[0], np.ones(3))
    assert all(not np.array_equal(call.args[0], np.full(3, 2)) for call in calls)


def test_pending_audio_prevents_restart_and_reconnects_instead_of_idle_close(recorder):
    pipeline = MagicMock(pending_count=1)
    pipeline.wait_idle.return_value = False
    recorder._ptt_pipeline = pipeline
    recorder.start_question_recording()
    recorder.ptt_transcriber.initialize.assert_not_called()
    recorder.ptt_transcriber.is_running = False
    recorder.maintain_connections()
    recorder.ptt_transcriber.reconnect.assert_called_once()
    recorder.ptt_transcriber.close.assert_not_called()


def test_ptt_idle_connection_closes_after_completed_question(recorder, monkeypatch):
    recorder.start_question_recording()
    recorder.ptt_transcriber.emit('質問')
    recorder.end_question_recording()
    monkeypatch.setattr(module, 'PTT_STT_IDLE_TIMEOUT', 1)
    monkeypatch.setattr(module.time, 'time', lambda: recorder._ptt_last_used_at + 2)
    recorder.maintain_connections()
    recorder.ptt_transcriber.close.assert_called_once()


def test_ptt_connection_does_not_hold_audio_routing_lock(recorder):
    def connect():
        # 実スレッドからの入力処理が、接続処理を待たずに完了する。
        worker = Thread(target=recorder.drain, daemon=True)
        worker.start()
        worker.join(timeout=1)
        assert not worker.is_alive()
        recorder.ptt_transcriber.is_running = True
    recorder.ptt_transcriber.initialize.side_effect = connect
    recorder.start_question_recording()
    recorder.ptt_transcriber.initialize.assert_called_once()
    recorder._say_async.assert_not_called()


def test_unfinished_vad_audio_is_flushed_and_routing_returns_to_normal(recorder):
    pipeline = MagicMock(pending_count=1)
    pipeline.wait_idle.return_value = True
    recorder._ptt_pipeline = pipeline
    recorder.start_question_recording()
    recorder.ptt_transcriber.emit('質問')
    pipeline.wait_idle.return_value = False
    recorder.audio.get_chunk.side_effect = [np.ones(3), np.empty(0)]
    recorder.end_question_recording()
    pipeline.feed.assert_called_once()
    pipeline.flush.assert_called_once()
    pipeline.close.assert_not_called()
    recorder._on_question.assert_called_once()
    recorder.audio.get_chunk.side_effect = [np.ones(3), np.empty(0)]
    recorder.drain()
    recorder.transcriber.send_audio.assert_called_once()
    recorder.ptt_transcriber.send_audio.assert_not_called()
    recorder._speech_pipeline = MagicMock()
    recorder.audio.get_chunk.side_effect = None
    recorder.audio.get_chunk.return_value = np.empty(0)
    recorder.close()
    pipeline.close.assert_called_once()
    recorder._speech_pipeline.close.assert_called_once()
    recorder.audio.stop.assert_called_once()
    recorder.transcriber.close.assert_called_once()
    recorder.ptt_transcriber.close.assert_called_once()


def test_vad_start_uses_separate_queues_and_shared_model_session(recorder, monkeypatch):
    recorder.close()
    monkeypatch.setattr(module, 'VAD_ENABLED', True)
    monkeypatch.setattr(module, 'SAMPLE_RATE', 16000)
    monkeypatch.setattr(module.threading, 'Thread', DormantThread)
    model = MagicMock()
    segmenter = MagicMock()
    pipeline_factory = MagicMock(side_effect=[MagicMock(), MagicMock()])
    monkeypatch.setattr(module, 'SileroModel', model)
    monkeypatch.setattr(module, 'SpeechSegmenter', segmenter)
    monkeypatch.setattr(module, 'SpeechPipeline', pipeline_factory)
    recorder.start('session_test')
    model.assert_any_call(session=model.return_value.session)
    calls = pipeline_factory.call_args_list
    assert calls[0].args[1] is recorder.transcriber
    assert calls[1].args[1] is recorder.ptt_transcriber
    assert calls[0].args[2].parts[-2:] == ('session_test', 'meeting')
    assert calls[1].args[2].parts[-2:] == ('session_test', 'ptt')
    recorder._speech_pipeline.start.assert_called_once()
    recorder._ptt_pipeline.start.assert_called_once()
