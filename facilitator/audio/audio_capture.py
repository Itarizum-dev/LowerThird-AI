"""音声録音 - マイクからのリアルタイム音声取得"""

import threading
import logging
from collections import deque
import numpy as np
import sounddevice as sd

from ..config import SAMPLE_RATE, AUDIO_SEND_INTERVAL as CHUNK_SECONDS

logger = logging.getLogger(__name__)


class AudioCapture:
    """マイクから音声を録音し、バッファに蓄積する"""

    def __init__(self, sample_rate: int = SAMPLE_RATE, channels: int = 1, max_buffer_seconds: float = 30.0):
        self.sample_rate = sample_rate
        self.channels = channels
        self.max_buffer_samples = int(sample_rate * max_buffer_seconds)
        self._is_running = False
        self._stream = None
        self._chunks: deque[np.ndarray] = deque()
        self._buffer_len = 0
        # _chunks は sounddevice のコールバックスレッドと送信ループの両方から
        # 触られるためロックで保護する（無いと read-modify-write 競合で音が欠ける）。
        self._lock = threading.Lock()

    def start(self):
        """録音開始"""
        self._is_running = True
        with self._lock:
            self._chunks.clear()
            self._buffer_len = 0

        # 使用デバイスをログに出す（macOSでは複数デバイスがあるため確認用）
        try:
            default_input = sd.query_devices(kind="input")
            logger.info("[Audio] 入力デバイス: %s (チャンネル数: %d)", default_input["name"], default_input["max_input_channels"])
        except Exception as e:
            logger.warning("[Audio] デバイス情報の取得に失敗: %s", e)

        def callback(indata, frames, time_info, status):
            if status:
                logger.warning("[Audio] PortAudioステータス: %s", status)
            if self._is_running:
                with self._lock:
                    self._chunks.append(indata[:, 0].copy())
                    self._buffer_len += frames
                    self._trim_old_locked()

        self._stream = sd.InputStream(
            samplerate=self.sample_rate,
            channels=self.channels,
            dtype="float32",
            callback=callback,
            blocksize=int(self.sample_rate * 0.1),  # 100ms blocks
        )
        self._stream.start()
        logger.info("[Audio] 録音開始しました (サンプルレート: %dHz)", self.sample_rate)

    def stop(self):
        """録音停止"""
        self._is_running = False
        if self._stream:
            self._stream.stop()
            self._stream.close()
        logger.info("[Audio] 録音停止しました")

    def get_chunk(self, seconds: float = CHUNK_SECONDS, *, keep_seconds: float = 0) -> np.ndarray:
        """古い音声から取得し、必要なら末尾をPTTの語頭用に残す。"""
        chunk_samples = int(self.sample_rate * seconds)
        keep_samples = max(0, int(self.sample_rate * keep_seconds))
        with self._lock:
            available = self._buffer_len - keep_samples
            if available > 0:
                return self._pop_samples_locked(min(chunk_samples, available))
        return np.array([], dtype=np.float32)

    def get_current_buffer(self) -> np.ndarray:
        """現在のバッファ全体を返す（直近の会話を取得用）"""
        with self._lock:
            if not self._chunks:
                return np.array([], dtype=np.float32)
            return np.concatenate(list(self._chunks)).copy()

    def get_loudness(self, window: float = 1.0) -> float:
        """現在の音声の音量を返す（0.0〜1.0）"""
        window_samples = int(self.sample_rate * window)
        with self._lock:
            recent = self._tail_samples_locked(window_samples)
        if len(recent) == 0:
            return 0.0
        return float(np.max(np.abs(recent)))

    def _pop_samples_locked(self, n: int) -> np.ndarray:
        out = np.empty(n, dtype=np.float32)
        filled = 0
        while filled < n and self._chunks:
            chunk = self._chunks[0]
            take = min(n - filled, len(chunk))
            out[filled:filled + take] = chunk[:take]
            filled += take
            if take == len(chunk):
                self._chunks.popleft()
            else:
                self._chunks[0] = chunk[take:]
            self._buffer_len -= take
        return out[:filled]

    def _tail_samples_locked(self, n: int) -> np.ndarray:
        if n <= 0 or self._buffer_len == 0:
            return np.array([], dtype=np.float32)
        need = min(n, self._buffer_len)
        parts = []
        remaining = need
        for chunk in reversed(self._chunks):
            if remaining <= 0:
                break
            take = min(remaining, len(chunk))
            parts.append(chunk[-take:])
            remaining -= take
        if not parts:
            return np.array([], dtype=np.float32)
        parts.reverse()
        return np.concatenate(parts)

    def _trim_old_locked(self) -> None:
        overflow = self._buffer_len - self.max_buffer_samples
        if overflow > 0:
            logger.warning("[Audio] 録音処理が追いつかず%.2f秒を破棄（バッファ上限）", overflow / self.sample_rate)
        while overflow > 0 and self._chunks:
            chunk = self._chunks[0]
            drop = min(overflow, len(chunk))
            if drop == len(chunk):
                self._chunks.popleft()
            else:
                self._chunks[0] = chunk[drop:]
            self._buffer_len -= drop
            overflow -= drop
