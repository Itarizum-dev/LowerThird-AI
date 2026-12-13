import numpy as np
import pytest

from facilitator.audio.silero_vad import SpeechSegmenter


class FakeModel:
    def reset(self):
        pass

    def __call__(self, frame):
        return 0.9 if frame[0] > 0 else 0.01


def frames(n, voice=True):
    return np.full(n * 512, 0.2 if voice else 0, dtype=np.float32)


def segmenter(**kwargs):
    return SpeechSegmenter(FakeModel(), **kwargs)


def test_silence_is_not_sent():
    vad = segmenter()
    assert vad.feed(frames(100, False)) == []
    assert vad.flush() == []


def test_waits_for_end_and_preserves_onset_and_short_pause():
    vad = segmenter(silence_ms=96, pre_roll_ms=64)
    assert vad.feed(frames(10, False)) == []
    assert vad.feed(frames(3)) == []
    assert vad.feed(frames(2, False)) == []
    assert vad.feed(frames(4)) == []
    result = vad.feed(frames(3, False))
    assert len(result) == 1
    np.testing.assert_array_equal(result[0], np.concatenate([
        frames(2, False), frames(3), frames(2, False), frames(4), frames(3, False),
    ]))
    assert not vad.is_speaking


def test_arbitrary_chunk_boundaries_and_flush_keep_every_sample():
    vad = segmenter()
    audio = frames(5)[:2401]
    for chunk in np.array_split(audio, 13):
        assert vad.feed(chunk) == []
    np.testing.assert_array_equal(vad.flush()[0], audio)
    assert vad.flush() == []


def test_long_speech_is_bounded_without_loss():
    vad = segmenter(max_speech_seconds=1, silence_ms=96, pre_roll_ms=0)
    audio = frames(150)
    result = vad.feed(audio)
    assert all(len(part) <= 16000 + 512 for part in result)
    assert vad.is_speaking
    result.extend(vad.flush())
    np.testing.assert_array_equal(np.concatenate(result), audio)


def test_reset_prevents_muted_audio_leaking_into_next_utterance():
    vad = segmenter()
    vad.feed(frames(5))
    vad.reset()
    assert vad.feed(frames(30, False)) == []
    assert vad.flush() == []


def test_silence_after_maximum_split_does_not_create_an_empty_job():
    vad = segmenter(max_speech_seconds=1, silence_ms=96, pre_roll_ms=0)
    assert len(vad.feed(frames(32))) == 1
    assert vad.feed(frames(3, False)) == []
    assert vad.flush() == []


def test_release_just_after_forced_split_preserves_partial_frame():
    vad = segmenter(max_speech_seconds=1, silence_ms=96, pre_roll_ms=0)
    audio = frames(33)[:32 * 512 + 97]
    pieces = vad.feed(audio)
    pieces.extend(vad.flush())
    np.testing.assert_array_equal(np.concatenate(pieces), audio)


@pytest.mark.parametrize("kwargs", [{"threshold": 0}, {"silence_ms": 0}, {"max_speech_seconds": 60}])
def test_invalid_settings_fail_early(kwargs):
    with pytest.raises(ValueError):
        segmenter(**kwargs)
