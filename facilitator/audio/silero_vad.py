"""Local Silero VAD (MIT), using the official pinned ONNX model on CPU.

Model and inference contract:
https://github.com/snakers4/silero-vad/tree/v5.1.2
"""

from collections import deque
import hashlib
import logging
from pathlib import Path
import urllib.request

import numpy as np

from ..config import DATA_DIR

logger = logging.getLogger(__name__)
MODEL_URL = "https://raw.githubusercontent.com/snakers4/silero-vad/v5.1.2/src/silero_vad/data/silero_vad.onnx"
MODEL_SHA256 = "2623a2953f6ff3d2c1e61740c6cdb7168133479b267dfef114a4a3cc5bdd788f"
MODEL_PATH = DATA_DIR / "models" / "silero-vad-v5.1.2.onnx"


class SileroModel:
    """512 samples at 16kHz, with recurrent state and 64-sample context."""

    def __init__(self, path: Path = MODEL_PATH, session=None):
        if session is None:
            import onnxruntime as ort

            path = Path(path)
            if not path.exists():
                logger.info("[VAD] Silero公式モデルをダウンロードします（初回のみ）")
                with urllib.request.urlopen(MODEL_URL, timeout=60) as response:
                    data = response.read()
                if hashlib.sha256(data).hexdigest() != MODEL_SHA256:
                    raise RuntimeError("Silero VADモデルのSHA256が一致しません")
                path.parent.mkdir(parents=True, exist_ok=True)
                temporary = path.with_suffix(".download")
                temporary.write_bytes(data)
                temporary.replace(path)
            if hashlib.sha256(path.read_bytes()).hexdigest() != MODEL_SHA256:
                raise RuntimeError(f"Silero VADモデルが破損しています: {path}")
            options = ort.SessionOptions()
            options.inter_op_num_threads = 1
            options.intra_op_num_threads = 1
            session = ort.InferenceSession(
                str(path), sess_options=options, providers=["CPUExecutionProvider"]
            )
        # ONNXの重み・実行セッションは共有し、ストリームごとの再帰状態は
        # このインスタンスに分けて持つ（会議用とPTT用で状態が混ざらない）。
        self.session = session
        self._input = np.empty((1, 576), dtype=np.float32)
        self._sample_rate = np.array(16000, dtype=np.int64)
        self.reset()

    def reset(self):
        self.state = np.zeros((2, 1, 128), dtype=np.float32)
        self.context = np.zeros((1, 64), dtype=np.float32)

    def __call__(self, frame: np.ndarray) -> float:
        inputs = self._input
        inputs[:, :64] = self.context
        inputs[:, 64:] = frame.reshape(1, 512)
        probability, self.state = self.session.run(None, {
            "input": inputs, "state": self.state, "sr": self._sample_rate,
        })
        self.context = inputs[:, -64:].copy()
        return float(probability.item())


class SpeechSegmenter:
    """Keep word onsets, tolerate brief pauses, emit only ended/bounded speech.

    Caller serializes feed/flush/reset. No network I/O occurs during inference.
    Long speech is split without dropping samples or resetting model state.
    """

    RATE = 16000
    FRAME = 512

    def __init__(self, model, threshold=0.5, silence_ms=800, pre_roll_ms=300,
                 max_speech_seconds=15):
        if not 0.15 < threshold < 1 or silence_ms < 32 or pre_roll_ms < 0:
            raise ValueError("Invalid VAD threshold/silence/pre-roll")
        if not 1 <= max_speech_seconds <= 25:
            raise ValueError("VAD_MAX_SPEECH_SECONDS must be between 1 and 25")
        if (silence_ms + pre_roll_ms) / 1000 >= max_speech_seconds:
            raise ValueError("VAD silence + pre-roll must be shorter than max speech")
        self.model = model
        self.threshold = threshold
        self.silence_samples = int(silence_ms * self.RATE / 1000)
        self.max_samples = int(max_speech_seconds * self.RATE)
        self._pre_roll = deque(maxlen=int(np.ceil(pre_roll_ms / 32)))
        self.reset()

    def reset(self):
        self.model.reset()
        self._pending = np.empty(0, dtype=np.float32)
        self._pre_roll.clear()
        self._speech = []
        self._length = 0
        self._silence = 0
        self._has_voice = False
        self.is_speaking = False

    def feed(self, audio: np.ndarray) -> list[np.ndarray]:
        self._pending = np.concatenate((self._pending, np.asarray(audio, dtype=np.float32)))
        result = []
        offset = 0
        while len(self._pending) - offset >= self.FRAME:
            frame = self._pending[offset:offset + self.FRAME]
            offset += self.FRAME
            probability = self.model(frame)
            if not self.is_speaking:
                if probability < self.threshold:
                    self._pre_roll.append(frame)
                    continue
                self.is_speaking = True
                self._speech = list(self._pre_roll)
                self._pre_roll.clear()
                self._length = sum(map(len, self._speech))
            self._speech.append(frame)
            self._length += self.FRAME
            self._has_voice = self._has_voice or probability >= self.threshold - 0.15
            # Hysteresis avoids alternating speech/non-speech near the threshold.
            self._silence = self._silence + self.FRAME if probability < self.threshold - 0.15 else 0
            if self._silence >= self.silence_samples:
                if self._has_voice:
                    result.append(np.concatenate(self._speech))
                self._speech = []
                self._length = self._silence = 0
                self._has_voice = False
                self.is_speaking = False
            elif self._length >= self.max_samples:
                logger.info("[VAD] 長い発話を%.1f秒で分割", self._length / self.RATE)
                result.append(np.concatenate(self._speech))
                self._speech = []
                self._length = 0
                self._has_voice = False
                # Keep speaking=True so the next syllable cannot be lost.
        self._pending = self._pending[offset:].copy()
        return result

    def flush(self) -> list[np.ndarray]:
        """Explicit PTT release, mute or shutdown: preserve the unfinished tail."""
        result = []
        # After a forced split, a button release may arrive before the next
        # complete 32ms frame. Keep that unclassified continuation as well.
        if self.is_speaking and (self._has_voice or len(self._pending)) and (self._speech or len(self._pending)):
            result = [np.concatenate([*self._speech, self._pending])]
        self.reset()
        return result
