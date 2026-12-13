"""音声認識 - WhisperLive互換STT WebSocketクライアント"""

import json
import threading
import logging
import uuid
import time
import ssl
import base64
import numpy as np
import websocket

from ..config import (
    STT_HOST,
    STT_PORT,
    STT_PATH,
    STT_LANGUAGE,
    STT_MODEL,
    STT_TLS,
    STT_TLS_INSECURE,
    STT_CA_CERT,
    STT_BASIC_AUTH,
    STT_PING_INTERVAL,
    STT_PING_TIMEOUT,
    STT_RECONNECT_TIMEOUT,
)
from ..meeting.session_manager import append_to_session, get_current_session_path

logger = logging.getLogger(__name__)


class STTTranscriber:
    """WhisperLive互換WebSocketサーバー経由のリアルタイム音声認識

    ws://host:9090 に接続し、
    float32 PCM音声をストリーミング送信してトランスクリプトを受信する。
    """

    def __init__(
        self,
        host: str = STT_HOST,
        port: int = STT_PORT,
        path: str = STT_PATH,
        model: str = STT_MODEL,
        language: str = STT_LANGUAGE,
        tls: bool = STT_TLS,
        tls_insecure: bool = STT_TLS_INSECURE,
        ca_cert: str = STT_CA_CERT,
        basic_auth: str = STT_BASIC_AUTH,
        ping_interval: float = STT_PING_INTERVAL,
        ping_timeout: float = STT_PING_TIMEOUT,
        reconnect_timeout: float = STT_RECONNECT_TIMEOUT,
        record_session: bool = True,
        log_prefix: str = "STT",
        utterance_mode: bool = False,
    ):
        self.host = host
        self.port = port
        self.path = self._normalize_path(path)
        self.model = model
        self.language = language
        self.tls = tls
        self.tls_insecure = tls_insecure
        self.ca_cert = ca_cert
        self.basic_auth = basic_auth
        self.ping_interval = ping_interval
        self.ping_timeout = ping_timeout
        self.reconnect_timeout = reconnect_timeout
        self.record_session = record_session
        self.log_prefix = log_prefix
        self.utterance_mode = utterance_mode
        self.uid = str(uuid.uuid4())

        self._ws: websocket.WebSocketApp | None = None
        self._ws_thread: threading.Thread | None = None
        self._is_ready = False
        self._is_running = False
        self._server_error: str | None = None  # ERRORステータス受信時にセット
        self._connect_lock = threading.Lock()
        self._reconnect_lock = threading.Lock()
        self._closed_by_user = False
        self._session_path = None

        self._transcript_callback = None
        self._completed_texts: set[tuple] = set()
        self._utterance_done = threading.Event()
        self._sent_samples = 0
        self._utterance_start = None
        self._utterance_partial = None

    # モデルダウンロードが走ることがあるため最大30分待つ
    _INIT_TIMEOUT = 1800

    @staticmethod
    def _normalize_path(path: str) -> str:
        path = (path or "").strip()
        if not path or path == "/":
            return ""
        return "/" + path.strip("/")

    def _build_url(self) -> str:
        scheme = "wss" if self.tls else "ws"
        return f"{scheme}://{self.host}:{self.port}{self.path}"

    def _build_headers(self) -> list[str]:
        header = []
        if self.basic_auth:
            token = base64.b64encode(self.basic_auth.encode()).decode()
            header.append(f"Authorization: Basic {token}")
        return header

    def _build_sslopt(self) -> dict | None:
        if not self.tls:
            return None
        if self.tls_insecure:
            return {"cert_reqs": ssl.CERT_NONE, "check_hostname": False}
        if self.ca_cert:
            return {"ca_certs": self.ca_cert}
        return None

    def _connect(self, timeout: float) -> None:
        """WebSocket接続を確立してSERVER_READYを待つ。"""
        with self._connect_lock:
            if self._closed_by_user:
                raise RuntimeError("STT connection was closed")
            self._is_ready = False
            self._is_running = False
            self._server_error = None
            self.uid = str(uuid.uuid4())
            self._completed_texts.clear()
            self._sent_samples = 0
            self._utterance_start = None
            self._utterance_partial = None
            self._utterance_done.clear()
            url = self._build_url()
            logger.info("%sサーバーに接続中: %s", self.log_prefix, url)

            self._ws = websocket.WebSocketApp(
                url,
                header=self._build_headers(),
                on_open=self._on_open,
                on_message=self._on_message,
                on_error=self._on_error,
                on_close=self._on_close,
            )

            run_kwargs = {}
            sslopt = self._build_sslopt()
            if sslopt:
                run_kwargs["sslopt"] = sslopt
            if self.ping_interval > 0:
                run_kwargs["ping_interval"] = self.ping_interval
                run_kwargs["ping_timeout"] = self.ping_timeout

            ws = self._ws
            self._ws_thread = threading.Thread(target=lambda: ws.run_forever(**run_kwargs), daemon=True)
            self._ws_thread.start()

            deadline = time.time() + timeout
            while time.time() < deadline:
                if self._closed_by_user:
                    self._close_ws()
                    raise RuntimeError("STT connection was closed")
                if self._is_ready:
                    break
                if self._server_error:
                    raise RuntimeError(
                        f"STTサーバーがモデルの読み込みに失敗しました: {self._server_error}\n"
                        ".env の STT_MODEL とサーバーの対応モデルを確認してください。"
                    )
                time.sleep(0.5)

            if not self._is_ready:
                self._close_ws()
                raise RuntimeError(
                    f"STTサーバー ({url}) が {int(timeout)}秒以内に応答しませんでした。"
                    " 接続先とサーバーのログを確認してください。ローカルDocker利用時: docker compose logs reazonspeech-server"
                )

            self._is_running = True
            logger.info("%sサーバーへの接続完了", self.log_prefix)

    def initialize(self):
        """WebSocket接続を確立してSERVER_READYを待つ"""
        self._closed_by_user = False
        self._connect(timeout=self._INIT_TIMEOUT)

    def reconnect(self) -> bool:
        """切断・送信失敗後にWebSocketを張り直す。成功なら True。"""
        if self._closed_by_user:
            return False
        if not self._reconnect_lock.acquire(blocking=False):
            return False
        try:
            logger.warning("[%s] 再接続します", self.log_prefix)
            self._close_ws()
            self._connect(timeout=self.reconnect_timeout)
            return True
        except Exception as e:
            logger.warning("[%s] 再接続失敗: %s", self.log_prefix, e)
            return False
        finally:
            self._reconnect_lock.release()

    def _close_ws(self) -> None:
        ws = self._ws
        self._is_ready = False
        self._is_running = False
        if ws:
            try:
                ws.close()
            except Exception:
                pass

    def _on_open(self, ws):
        options = {
            "uid": self.uid,
            "language": self.language,
            "task": "transcribe",
            "model": self.model,
            "use_vad": True,
        }
        if self.utterance_mode:
            # Input already ended locally; don't repeatedly infer it ten times
            # WhisperLive-compatible servers can repeat inference while waiting
            # for a final segment. Keep one repeat so repeated speech can still
            # produce its provisional text before completion.
            options.update(same_output_threshold=1, send_last_n_segments=100)
        ws.send(json.dumps(options))
        logger.debug("[%s] 接続オープン、設定送信済み", self.log_prefix)

    def _on_message(self, ws, message):
        try:
            data = json.loads(message)
        except Exception:
            return

        if data.get("uid") != self.uid:
            return

        msg = data.get("message", "")
        if msg == "SERVER_READY":
            self._is_ready = True
            logger.info("[%s] サーバー準備完了 (backend: %s)", self.log_prefix, data.get("backend", "unknown"))
            return

        if msg == "DISCONNECT":
            logger.warning("[%s] サーバーから切断されました (接続時間超過)", self.log_prefix)
            self._is_running = False
            return

        status = data.get("status")
        if status == "WAIT":
            logger.warning("[%s] サーバー混雑中: 約 %s 分待機", self.log_prefix, round(data.get("message", 0)))
            return
        if status == "ERROR":
            self._server_error = data.get("message", "不明なエラー")
            logger.error("[%s] エラー: %s", self.log_prefix, self._server_error)
            return

        segments = data.get("segments", [])
        for seg in segments:
            if seg.get("completed", False):
                self._record_segment(seg)
        # The WhisperLive protocol streams segments, not one response per job.
        # Wait for the last segment to complete before sending the next utterance.
        if segments and self._utterance_start is not None:
            last = segments[-1]
            try:
                end = float(last.get("end", -1))
            except (TypeError, ValueError):
                end = -1
            if not last.get("completed", False):
                if end > self._utterance_start and last.get("text", "").strip():
                    self._utterance_partial = last.copy()
            else:
                if end > self._utterance_start:
                    self._utterance_done.set()
                elif self._utterance_partial is not None:
                    # Some compatible servers suppress a final segment when
                    # its text repeats history. Preserve its observed partial,
                    # scoped to this locally ended utterance.
                    self._record_segment(self._utterance_partial)
                    logger.info("[%s] 同文の再発言を保持しました", self.log_prefix)
                    self._utterance_done.set()

    def _record_segment(self, seg):
        text = seg.get("text", "").strip()
        # Time-scoped deduplication, with fallback for timestamp-less servers.
        key = (self.uid, str(seg.get("start")), str(seg.get("end")), text)
        if text and key not in self._completed_texts:
            self._handle_new_text(text)
            self._completed_texts.add(key)

    def _handle_new_text(self, text: str):
        if self.record_session:
            filepath = self._session_path or get_current_session_path()
            append_to_session(filepath, text, speaker="user")
            logger.info("[トランスクリプト] %s", text)
        else:
            logger.info("[%s] %s", self.log_prefix, text)
        if self._transcript_callback:
            self._transcript_callback(text)

    def _on_error(self, ws, error):
        if ws is not None and ws is not self._ws:
            return
        logger.error("[%s] WebSocketエラー: %s", self.log_prefix, error)
        if not self._closed_by_user:
            self._is_ready = False
            self._is_running = False

    def _on_close(self, ws, code, msg):
        if ws is not None and ws is not self._ws:
            return
        self._is_ready = False
        self._is_running = False
        logger.info("[%s] 接続クローズ (code=%s)", self.log_prefix, code)

    def send_audio(self, audio_data: np.ndarray) -> bool:
        """float32 PCM (16kHz, mono) をサーバーへ送信"""
        if not self._is_running or self._ws is None:
            return False
        if len(audio_data) == 0:
            return True
        try:
            self._ws.send(audio_data.astype(np.float32).tobytes(), websocket.ABNF.OPCODE_BINARY)
            self._sent_samples += len(audio_data)
            return True
        except Exception as e:
            logger.error("[%s] 音声送信エラー: %s", self.log_prefix, e)
            self._close_ws()
            return False

    def send_utterance(self, audio: np.ndarray, stop: threading.Event, timeout: float) -> bool:
        """Send a complete utterance in one binary frame and wait for final text.

        Trailing silence supports short acknowledgements and finalization.
        END_OF_AUDIO is deliberately not sent: it closes the server stream.
        """
        self._utterance_start = self._sent_samples / 16000
        self._utterance_partial = None
        self._utterance_done.clear()
        padded = np.concatenate((audio, np.zeros(16000, dtype=np.float32)))
        try:
            if not self.send_audio(padded):
                return False
            deadline = time.monotonic() + timeout
            while not stop.is_set() and self.is_running and time.monotonic() < deadline:
                if self._utterance_done.wait(0.1):
                    return True
            return False
        finally:
            self._utterance_start = None
            self._utterance_partial = None

    def close(self):
        """WebSocket接続を閉じる"""
        self._closed_by_user = True
        self._close_ws()

    def set_transcript_callback(self, callback):
        self._transcript_callback = callback

    def clear_completed_texts(self) -> None:
        """重複抑制用の確定テキスト履歴をクリアする。"""
        self._completed_texts.clear()

    def set_session(self, filepath: str):
        """Bind delayed recognition to the meeting that recorded it."""
        self._session_path = filepath

    @property
    def is_running(self) -> bool:
        return self._is_running
