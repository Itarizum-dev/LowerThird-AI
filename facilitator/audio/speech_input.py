"""会議音声とPTT質問の入力・接続・確定待ちを管理する。"""

import logging
import threading
import time
from collections import deque

import numpy as np

from ..config import (
    SAMPLE_RATE, AUDIO_SEND_INTERVAL, VAD_ENABLED, VAD_THRESHOLD,
    VAD_SILENCE_MS, VAD_PRE_ROLL_MS, VAD_MAX_SPEECH_SECONDS,
    STT_UTTERANCE_TIMEOUT, SESSION_CONTEXT_LINES, PTT_WAIT_SECONDS,
    PTT_STABLE_SECONDS, PTT_STT_IDLE_TIMEOUT, PTT_PRE_ROLL_MS, STT_RECONNECT_INTERVAL, SESSIONS_DIR,
)
from .silero_vad import SileroModel, SpeechSegmenter
from .speech_pipeline import SpeechPipeline
from ..clients.translation_client import TranscriptTranslation

logger = logging.getLogger(__name__)


class SpeechInput:
    """PTTの状態と音声ルーティングを閉じ込め、確定発話と質問を通知する。"""

    def __init__(self, audio, transcriber, ptt_transcriber, session, *,
                 events, on_transcript, on_question, say, is_speaking):
        self.audio = audio
        self.transcriber = transcriber
        self.ptt_transcriber = ptt_transcriber
        self.session = session
        self.events = events
        self._on_transcript = on_transcript
        self._translation = None
        self._on_question = on_question
        self._say_async = say
        self._is_speaking = is_speaking
        self._audio_route_lock = threading.RLock()
        self._speech_pipeline = None
        self._ptt_pipeline = None
        self.last_voice_at = 0.0
        self._muted = False
        self._ptt_line_offset = 0
        self._ptt_active = False
        self._ptt_texts = []
        self._ptt_text_event = threading.Event()
        self._ptt_lock = threading.Lock()
        self._ptt_collecting = False
        self._ptt_restore_muted = False
        self._ptt_stt_started = False
        self._ptt_last_used_at = 0.0
        self._ptt_connecting = False
        self._ptt_connect_thread = None
        self._ptt_releasing = False
        self._ptt_connection_failed = False
        # ponytail: 接続待ちは録音バッファと同じ30秒上限。長い停止にはVADのディスクキューを使う。
        self._ptt_pending_audio = deque(maxlen=max(1, int(30 / AUDIO_SEND_INTERVAL)))
        self._running = False
        self._audio_send_thread = None
        self._watchdog_thread = None

    @property
    def question_busy(self) -> bool:
        with self._ptt_lock:
            return self._ptt_active or self._ptt_collecting

    @property
    def poll_interval(self) -> float:
        return 0.05 if self._speech_pipeline else AUDIO_SEND_INTERVAL

    def start(self, session_id: str) -> None:
        if VAD_ENABLED:
            if SAMPLE_RATE != 16000:
                raise ValueError("Silero VADを使うSTTには SAMPLE_RATE=16000 が必要です")
            shared_vad_model = SileroModel()
            for index, (attribute, transcriber, name) in enumerate((
                ("_speech_pipeline", self.transcriber, "meeting"),
                ("_ptt_pipeline", self.ptt_transcriber, "ptt"),
            )):
                # PTTと通常会話では推論状態を分けつつ、ONNXモデル本体は共有する。
                model = shared_vad_model if index == 0 else SileroModel(session=shared_vad_model.session)
                segmenter = SpeechSegmenter(
                    model, threshold=VAD_THRESHOLD, silence_ms=VAD_SILENCE_MS,
                    pre_roll_ms=VAD_PRE_ROLL_MS, max_speech_seconds=VAD_MAX_SPEECH_SECONDS,
                )
                pipeline = SpeechPipeline(segmenter, transcriber,
                    SESSIONS_DIR.parent / "pending_audio" / session_id / name,
                    timeout=STT_UTTERANCE_TIMEOUT)
                setattr(self, attribute, pipeline)
            logger.info("[VAD] Silero有効: 無音%dms / 語頭%dms / 最大%.1f秒", VAD_SILENCE_MS, VAD_PRE_ROLL_MS, VAD_MAX_SPEECH_SECONDS)

        # 1. STT接続（確定セグメントをUIへ流すコールバックを先に登録）
        self.transcriber.set_transcript_callback(self._on_transcript_segment)
        logger.info("STTサーバーに接続中...")
        self.transcriber.initialize()
        self.ptt_transcriber.set_transcript_callback(self._on_ptt_transcript_segment)
        logger.info("STT/PTTサーバーは質問録音時に接続します")

        for pipeline in (self._speech_pipeline, self._ptt_pipeline):
            if pipeline:
                pipeline.start()

        self._translation = TranscriptTranslation.from_config(self.session.path)

        # 2. 音声キャプチャ開始
        self.audio.start()
        self._running = True
        self._audio_send_thread = threading.Thread(target=self._audio_send_loop, daemon=True)
        self._audio_send_thread.start()
        self._watchdog_thread = threading.Thread(target=self._watchdog_loop, daemon=True)
        self._watchdog_thread.start()

    def close(self) -> None:
        self._running = False
        self.audio.stop()
        if self._audio_send_thread:
            self._audio_send_thread.join(timeout=2)
        if self._speech_pipeline:
            with self._audio_route_lock:
                self._drain_audio_input()
                self._speech_pipeline.flush()
                self._ptt_pipeline.flush()
            self._speech_pipeline.close()
            self._ptt_pipeline.close()
        self.transcriber.close()
        self.ptt_transcriber.close()
        if self._translation:
            self._translation.close()

    def _on_transcript_segment(self, text: str):
        if self._translation:
            self._translation.submit(text)
        self._on_transcript(text)

    def _audio_send_loop(self) -> None:
        # Capture/VAD never waits for the network or STT inference.
        while self._running:
            time.sleep(self.poll_interval)
            self.drain()

    def _watchdog_loop(self) -> None:
        while self._running:
            time.sleep(STT_RECONNECT_INTERVAL)
            if not self._running:
                break
            self.maintain_connections()

    def drain(self) -> None:
        with self._audio_route_lock:
            self._drain_audio_input()

    def _drain_audio_input(self, *, keep_seconds: float = 0):
        """Caller holds routing lock so PTT/mute transitions cannot mix audio."""
        with self._ptt_lock:
            ptt_active = self._ptt_active
        target = self.ptt_transcriber if ptt_active else self.transcriber
        pipeline = self._ptt_pipeline if ptt_active else self._speech_pipeline
        if not pipeline and not target.is_running and not self._muted and not ptt_active:
            return
        if ptt_active and not pipeline and target.is_running:
            while self._ptt_pending_audio:
                target.send_audio(self._ptt_pending_audio.popleft())
        # PTT切替時は押下時点の音声だけを一括で分ける。送信中に届いた声はPTTへ残す。
        seconds = (self.audio.max_buffer_samples / self.audio.sample_rate
                   if keep_seconds else 0.1 if pipeline else AUDIO_SEND_INTERVAL)
        # Drain all available input, including after a scheduler delay.
        while True:
            chunk = self.audio.get_chunk(
                seconds=seconds, keep_seconds=keep_seconds,
            )
            if len(chunk) == 0:
                break
            if self._muted:
                if keep_seconds:
                    return
                continue
            if pipeline:
                pipeline.feed(chunk)
                if pipeline.segmenter.is_speaking:
                    self.last_voice_at = time.time()
            else:
                if ptt_active and not target.is_running:
                    self._ptt_pending_audio.append(chunk)
                else:
                    target.send_audio(chunk)
            if keep_seconds:
                break

    def maintain_connections(self) -> None:
        if not self.transcriber.is_running:
            logger.warning("[STT] 接続が停止しています。再接続を試みます")
            self.transcriber.reconnect()
        with self._ptt_lock:
            ptt_active = self._ptt_active or self._ptt_collecting
            ptt_last_used_at = self._ptt_last_used_at
            ptt_started = self._ptt_stt_started
            ptt_connecting = self._ptt_connecting
        if self._ptt_pipeline and self._ptt_pipeline.pending_count:
            ptt_active = True
        if ptt_active and not ptt_connecting and not self.ptt_transcriber.is_running:
            logger.warning("[STT/PTT] 接続が停止しています。再接続を試みます")
            self.ptt_transcriber.reconnect()
        elif (
            PTT_STT_IDLE_TIMEOUT > 0
            and ptt_started
            and self.ptt_transcriber.is_running
            and not ptt_active
            and ptt_last_used_at > 0
            and time.time() - ptt_last_used_at >= PTT_STT_IDLE_TIMEOUT
        ):
            logger.info("[STT/PTT] 未使用のため接続を閉じます")
            self.ptt_transcriber.close()

    def toggle_mute(self) -> bool:
        """文字起こしへの送信を一時停止/再開する。新しいミュート状態を返す。"""
        with self._audio_route_lock:
            self._drain_audio_input()
            pipeline = self._ptt_pipeline if self._ptt_active else self._speech_pipeline
            if pipeline:
                pipeline.flush()
            self._muted = not self._muted
        logger.info("[Mute] %s", "ミュート" if self._muted else "解除")
        return self._muted

    @property
    def is_muted(self) -> bool:
        return self._muted

    def _on_ptt_transcript_segment(self, text: str):
        """PTT専用STTの確定セグメントを質問候補と議事録の両方へ反映する。"""
        with self._ptt_lock:
            if self._ptt_collecting:
                self._ptt_texts.append(text)
                self._ptt_text_event.set()
            else:
                logger.info("[PTT] 遅延結果を議事録に保存（質問には追加しません）")
        self._on_transcript_segment(text)
        logger.info("[PTT] 認識: %s", text)

    def _ensure_ptt_transcriber(self) -> bool:
        """PTT専用STTが閉じていれば再接続する。"""
        if self.ptt_transcriber.is_running:
            return True
        try:
            with self._ptt_lock:
                self._ptt_connecting = True
            logger.info("[PTT] 専用STTへ接続します")
            self.ptt_transcriber.initialize()
            with self._ptt_lock:
                self._ptt_stt_started = True
            return True
        except Exception as e:
            logger.error("[PTT] 専用STTへの接続に失敗: %s", e)
            return False
        finally:
            with self._ptt_lock:
                self._ptt_connecting = False

    def start_question_recording(self, *, background: bool = False) -> None:
        """PTTボタン押下: 現在のセッション行数をマーカーとして記録する。"""
        with self._audio_route_lock:
            if self._ptt_active or self._ptt_collecting or (self._ptt_pipeline and not self._ptt_pipeline.wait_idle(0)):
                logger.warning("[PTT] 前の質問を処理中です")
                self.events.on_conversation({"state": "error", "message": "前の音声を処理中です。少し待ってお試しください。"})
                return
            # 押下と同時の声を通常STTへ流さず、PTTへの切替後に送る。
            self._drain_audio_input(keep_seconds=max(0, PTT_PRE_ROLL_MS) / 1000)
            if self._speech_pipeline:
                self._speech_pipeline.flush()
            self._begin_question_recording()
        # Connecting may take time: never hold the capture/routing lock here.
        if background:
            self._ptt_connect_thread = threading.Thread(target=self._connect_question_recording, daemon=True)
            self._ptt_connect_thread.start()
        else:
            self._ptt_connect_thread = None
            self._connect_question_recording()

    def _begin_question_recording(self) -> None:
        self._ptt_line_offset = self.session.line_count()
        self._ptt_releasing = False
        self._ptt_connection_failed = False
        self._ptt_pending_audio.clear()
        self._ptt_restore_muted = self._muted
        if self._muted:
            self._muted = False
            logger.info("[PTT] ミュート中のため一時解除")
        with self._ptt_lock:
            self._ptt_texts = []
            self._ptt_text_event.clear()
            self._ptt_active = True
            self._ptt_collecting = True
        # Keep timestamp-scoped history: the server resends old segments on
        # this persistent connection, and clearing it replays prior questions.
        self.events.on_state("thinking")
        self.events.on_conversation({"state": "recording"})

    def _connect_question_recording(self) -> None:
        if not self._ensure_ptt_transcriber():
            with self._audio_route_lock:
                self._ptt_connection_failed = True
                if self._ptt_pipeline:
                    self._drain_audio_input()
                    self._ptt_pipeline.flush()
                if self._ptt_restore_muted:
                    self._muted = True
                    self._ptt_restore_muted = False
                with self._ptt_lock:
                    self._ptt_active = False
                    self._ptt_collecting = self._ptt_releasing
                    self._ptt_text_event.clear()
            self._say_async("音声認識に接続できませんでした。")
            self.events.on_conversation({"state": "error", "message": "音声認識に接続できませんでした。もう一度お試しください。"})
            self.events.on_state("idle")
            return
        logger.info("[PTT] 録音開始 (offset=%d)", self._ptt_line_offset)

    def end_question_recording(self) -> None:
        """PTTボタン離し: STT確定を待ってから質問として送信する。"""
        with self._ptt_lock:
            if not self._ptt_active or self._ptt_releasing:
                return
            self._ptt_releasing = True
        self.events.on_conversation({"state": "recognizing"})
        threading.Thread(target=self._collect_and_ask, daemon=True).start()

    def _flush_ptt_silence(self) -> None:
        """PTT専用STTへ短い無音を送り、VADの確定を促す。"""
        samples = int(SAMPLE_RATE * AUDIO_SEND_INTERVAL)
        silence = np.zeros(samples, dtype=np.float32)
        for _ in range(4):
            self.ptt_transcriber.send_audio(silence)
            time.sleep(AUDIO_SEND_INTERVAL)

    def _finish_ptt_audio_input(self) -> None:
        """PTTの末尾音声を回収し、接続・確定待ちの前に通常入力へ戻す。"""
        with self._audio_route_lock:
            self._drain_audio_input()
            if self._ptt_pipeline:
                self._ptt_pipeline.flush()
            with self._ptt_lock:
                self._ptt_active = False
            if self._ptt_restore_muted:
                self._muted = True
                self._ptt_restore_muted = False

    def _collect_and_ask(self) -> None:
        """PTT終了後、STTの確定を最大 PTT_WAIT_SECONDS 秒待ち質問を送る。"""
        try:
            self._finish_ptt_audio_input()
            if self._ptt_connect_thread:
                self._ptt_connect_thread.join()
            if self._ptt_connection_failed:
                return
            if self._ptt_pipeline:
                if not self._ptt_pipeline.wait_idle(STT_UTTERANCE_TIMEOUT):
                    logger.warning("[PTT] 未確定音声はローカルに保持します")
            else:
                while self._ptt_pending_audio:
                    self.ptt_transcriber.send_audio(self._ptt_pending_audio.popleft())
                self._flush_ptt_silence()
            deadline = time.time() + PTT_WAIT_SECONDS
            question_lines: list[str] = []
            last_seen_count = 0
            last_update_at: float | None = None
            while time.time() < deadline:
                self._ptt_text_event.wait(timeout=0.2)
                with self._ptt_lock:
                    current_question_lines = list(self._ptt_texts)
                    self._ptt_text_event.clear()
                if len(current_question_lines) != last_seen_count:
                    question_lines = current_question_lines
                    last_seen_count = len(current_question_lines)
                    last_update_at = time.time()
                if question_lines and last_update_at and time.time() - last_update_at >= PTT_STABLE_SECONDS:
                    break

            if not question_lines:
                logger.info("[PTT] 音声が認識されませんでした")
                self._say_async("音声を認識できませんでした。")
                self.events.on_conversation({"state": "error", "message": "音声を認識できませんでした。押している間に話してください。"})
                return

            question = " ".join(question_lines)
            logger.info("[PTT] 質問: %s", question)
            context = self.session.read_before_line(self._ptt_line_offset, n=SESSION_CONTEXT_LINES)
            self._on_question(question, context_override=context)
        except Exception:
            logger.exception("[PTT] 質問の処理に失敗しました")
            self.events.on_conversation({"state": "error", "message": "質問を処理できませんでした。もう一度お試しください。"})
            raise
        finally:
            if self._ptt_restore_muted:
                self._muted = True
                self._ptt_restore_muted = False
                logger.info("[PTT] ミュート状態に戻しました")
            with self._ptt_lock:
                self._ptt_collecting = False
                self._ptt_text_event.clear()
                self._ptt_last_used_at = time.time()
            if not self._is_speaking():
                self.events.on_state("idle")
