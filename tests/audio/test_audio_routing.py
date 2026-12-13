from unittest.mock import MagicMock

import numpy as np

from facilitator.audio.speech_input import SpeechInput
import facilitator.audio.speech_input as module
from facilitator.audio.silero_vad import SpeechSegmenter


class VoiceModel:
    def reset(self):
        pass

    def __call__(self, frame):
        return 0.9 if frame[0] > 0 else 0.01


def make_app():
    app = SpeechInput(
        MagicMock(), MagicMock(is_running=False), MagicMock(is_running=False), MagicMock(),
        events=MagicMock(), on_transcript=MagicMock(), on_question=MagicMock(),
        say=MagicMock(), is_speaking=lambda: False,
    )
    app._speech_pipeline = MagicMock()
    app._ptt_pipeline = MagicMock()
    return app


def test_disconnected_stt_does_not_stop_vad_capture():
    app = make_app()
    app.audio.get_chunk.side_effect = [np.ones(1600), np.ones(1600), np.empty(0)]
    app.drain()
    assert app._speech_pipeline.feed.call_count == 2
    app.transcriber.send_audio.assert_not_called()
    assert app.last_voice_at > 0


def test_mute_flushes_preceding_voice_and_discards_muted_input():
    app = make_app()
    app.audio.get_chunk.side_effect = [np.ones(1600), np.empty(0)]
    assert app.toggle_mute()
    app._speech_pipeline.flush.assert_called_once()
    app._speech_pipeline.feed.reset_mock()
    app.audio.get_chunk.side_effect = [np.ones(1600), np.empty(0)]
    app.drain()
    app._speech_pipeline.feed.assert_not_called()


def test_ptt_release_flushes_audio_before_switching_back_and_restores_mute(monkeypatch):
    app = make_app()
    app.audio.get_chunk.return_value = np.empty(0)
    app._ptt_pipeline.wait_idle.return_value = True
    assert app.toggle_mute()
    app.start_question_recording()
    app.audio.get_chunk.side_effect = [np.ones(1600), np.empty(0)]
    monkeypatch.setattr(module, 'PTT_WAIT_SECONDS', 0)
    monkeypatch.setattr(module.threading, 'Thread', lambda target, **kw: MagicMock(start=target))
    app.end_question_recording()
    app._ptt_pipeline.feed.assert_called_once()
    app._ptt_pipeline.flush.assert_called_once()
    app._speech_pipeline.feed.assert_not_called()
    assert app.is_muted


def test_full_capture_to_spool_waits_until_speech_end(tmp_path):
    from facilitator.audio.speech_pipeline import SpeechPipeline

    app = make_app()
    app._speech_pipeline = SpeechPipeline(
        SpeechSegmenter(VoiceModel()), app.transcriber, tmp_path)
    app.audio.get_chunk.side_effect = [np.ones(16000, dtype=np.float32), np.empty(0)]
    app.drain()
    assert not list(tmp_path.glob("*.npy"))
    app.audio.get_chunk.side_effect = [np.zeros(16000, dtype=np.float32), np.empty(0)]
    app.drain()
    files = list(tmp_path.glob("*.npy"))
    assert len(files) == 1
    assert np.count_nonzero(np.load(files[0])) == 16000
    app.transcriber.send_audio.assert_not_called()
