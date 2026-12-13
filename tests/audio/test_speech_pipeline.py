import threading
from unittest.mock import MagicMock

import numpy as np

from facilitator.audio.speech_pipeline import SpeechPipeline


def test_slow_stt_does_not_block_recording_and_sends_in_order(tmp_path):
    entered = threading.Event()
    release = threading.Event()
    received = []
    transcriber = MagicMock(is_running=True)

    def send(audio, stop, timeout):
        received.append(audio.copy())
        entered.set()
        assert release.wait(2)
        return True

    transcriber.send_utterance.side_effect = send
    vad = MagicMock()
    vad.feed.side_effect = lambda audio: [audio]
    pipeline = SpeechPipeline(vad, transcriber, tmp_path)
    pipeline.start()
    try:
        pipeline.feed(np.ones(512, dtype=np.float32))
        assert entered.wait(1)
        pipeline.feed(np.full(512, 2, dtype=np.float32))
        assert len(list(tmp_path.glob("*.npy"))) == 2
        assert len(received) == 1
        release.set()
        assert pipeline.wait_idle(2)
        assert [x[0] for x in received] == [1, 2]
        assert not list(tmp_path.glob("*.npy"))
    finally:
        release.set()
        pipeline.close(0)


def test_disconnected_shutdown_preserves_unsent_audio(tmp_path):
    transcriber = MagicMock(is_running=False)
    vad = MagicMock()
    vad.feed.return_value = [np.ones(512, dtype=np.float32)]
    pipeline = SpeechPipeline(vad, transcriber, tmp_path)
    pipeline.start()
    pipeline.feed(np.ones(512, dtype=np.float32))
    pipeline.close(0)
    transcriber.send_utterance.assert_not_called()
    files = list(tmp_path.glob("*.npy"))
    assert len(files) == 1
    np.testing.assert_array_equal(np.load(files[0]), np.ones(512))


def test_timeout_preserves_audio_for_recovery(tmp_path):
    transcriber = MagicMock(is_running=True)
    transcriber.send_utterance.return_value = False
    pipeline = SpeechPipeline(MagicMock(), transcriber, tmp_path)
    pipeline.start()
    try:
        pipeline._enqueue(np.ones(512, dtype=np.float32))
        assert pipeline.wait_idle(2)
        assert len(list(tmp_path.glob("*.npy"))) == 1
        transcriber.reconnect.assert_called_once()
    finally:
        pipeline.close(0)
