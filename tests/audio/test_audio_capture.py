import numpy as np
import pytest
from unittest.mock import patch, MagicMock


@pytest.fixture
def capture():
    with patch("sounddevice.InputStream"):
        from facilitator.audio.audio_capture import AudioCapture
        return AudioCapture(sample_rate=16000)


def test_get_chunk_empty(capture):
    result = capture.get_chunk(seconds=1)
    assert len(result) == 0


def test_get_chunk_returns_data(capture):
    capture._chunks.append(np.ones(16000, dtype=np.float32))
    capture._buffer_len = 16000
    chunk = capture.get_chunk(seconds=0.5)
    assert len(chunk) == 8000
    assert capture._buffer_len == 8000


def test_get_chunk_partial(capture):
    capture._chunks.append(np.ones(4000, dtype=np.float32))
    capture._buffer_len = 4000
    chunk = capture.get_chunk(seconds=1)  # 要求より少ない
    assert len(chunk) == 4000
    assert capture._buffer_len == 0


def test_get_chunk_preserves_ptt_tail_without_losing_samples(capture):
    audio = np.arange(16000, dtype=np.float32)
    capture._chunks.extend((audio[:8000], audio[8000:]))
    capture._buffer_len = len(audio)

    preceding = capture.get_chunk(seconds=1, keep_seconds=0.3)
    assert len(preceding) == 11200
    assert capture._buffer_len == 4800
    assert len(capture.get_chunk(seconds=1, keep_seconds=0.3)) == 0
    tail = capture.get_chunk(seconds=1)
    assert np.array_equal(np.concatenate((preceding, tail)), audio)


def test_keep_longer_than_buffer_leaves_all_audio_for_ptt(capture):
    capture._chunks.append(np.ones(1600, dtype=np.float32))
    capture._buffer_len = 1600
    assert len(capture.get_chunk(seconds=1, keep_seconds=0.3)) == 0
    assert capture._buffer_len == 1600


def test_get_loudness_empty(capture):
    assert capture.get_loudness() == 0.0


def test_get_loudness_with_data(capture):
    capture._chunks.append(np.array([0.5, -0.8, 0.3], dtype=np.float32))
    capture._buffer_len = 3
    loudness = capture.get_loudness(window=1)
    assert abs(loudness - 0.8) < 1e-5


def test_get_current_buffer(capture):
    capture._chunks.append(np.array([1.0, 2.0], dtype=np.float32))
    capture._buffer_len = 2
    buf = capture.get_current_buffer()
    assert len(buf) == 2
    # コピーであることを確認
    buf[0] = 999
    assert capture.get_current_buffer()[0] == 1.0


def test_buffer_trims_old_samples():
    from facilitator.audio.audio_capture import AudioCapture

    capture = AudioCapture(sample_rate=10, max_buffer_seconds=1)
    with capture._lock:
        capture._chunks.append(np.arange(8, dtype=np.float32))
        capture._buffer_len = 8
        capture._chunks.append(np.arange(8, 13, dtype=np.float32))
        capture._buffer_len += 5
        capture._trim_old_locked()

    assert capture._buffer_len == 10
    assert capture.get_current_buffer().tolist() == list(range(3, 13))
