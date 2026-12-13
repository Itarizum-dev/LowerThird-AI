"""Disk-backed utterance queue, independent of microphone capture and VAD."""

import logging
from pathlib import Path
import queue
import threading
import time
import uuid

import numpy as np

logger = logging.getLogger(__name__)


class SpeechPipeline:
    def __init__(self, segmenter, transcriber, spool_dir: Path, timeout=90):
        self.segmenter = segmenter
        self.transcriber = transcriber
        self.spool_dir = Path(spool_dir)
        self.timeout = timeout
        self._queue = queue.Queue()
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self.spool_dir.mkdir(parents=True, exist_ok=True)
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def feed(self, audio):
        for utterance in self.segmenter.feed(audio):
            self._enqueue(utterance)

    def flush(self):
        for utterance in self.segmenter.flush():
            self._enqueue(utterance)

    def _enqueue(self, audio):
        # Write before enqueue: shutdown/connection loss cannot erase queued audio.
        self.spool_dir.mkdir(parents=True, exist_ok=True)
        path = self.spool_dir / f"{time.time_ns()}-{uuid.uuid4().hex[:8]}.npy"
        temporary = path.with_suffix(".tmp")
        with temporary.open("wb") as stream:
            np.save(stream, audio, allow_pickle=False)
        temporary.replace(path)
        self._queue.put(path)
        logger.info("[VAD] 発話終了 %.2f秒 / 送信待ち%d件", len(audio) / 16000, self._queue.qsize())

    def _run(self):
        while not self._stop.is_set():
            try:
                path = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                # Keep disconnected audio on disk; watchdog owns reconnects.
                while not self.transcriber.is_running and not self._stop.wait(0.2):
                    pass
                if self._stop.is_set():
                    continue
                audio = np.load(path, allow_pickle=False)
                started = time.monotonic()
                if self.transcriber.send_utterance(audio, self._stop, self.timeout):
                    path.unlink()
                    logger.info("[STT] 発話確定 %.1f秒（音声%.1f秒）", time.monotonic() - started, len(audio) / 16000)
                else:
                    # A partially recognized utterance must not be blindly replayed:
                    # The WhisperLive-compatible protocol has no per-utterance acknowledgement.
                    logger.error("[STT] 未確定音声を保存しました: %s（再処理が必要）", path)
                    if not self._stop.is_set():
                        self.transcriber.reconnect()
            except Exception:
                logger.exception("[STT] 処理失敗。音声は保存済み: %s", path)
            finally:
                self._queue.task_done()

    def wait_idle(self, timeout):
        deadline = time.monotonic() + timeout
        with self._queue.all_tasks_done:
            while self._queue.unfinished_tasks:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._queue.all_tasks_done.wait(remaining)
        return True

    @property
    def pending_count(self):
        with self._queue.all_tasks_done:
            return self._queue.unfinished_tasks

    def close(self, timeout=5):
        self.wait_idle(timeout)
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1)
        pending = list(self.spool_dir.glob("*.npy"))
        if pending:
            logger.warning("[STT] 未確定音声%d件を保持: %s", len(pending), self.spool_dir)
