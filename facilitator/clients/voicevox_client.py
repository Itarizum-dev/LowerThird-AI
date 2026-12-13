"""VoiceVox音声合成クライアント

VoiceVox Engine の2ステップAPI (/audio_query -> /synthesis) を使用する。
"""

import io
import queue
import subprocess
import tempfile
import threading
import logging
import os
import requests

from ..config import (
    VOICEVOX_URL,
    VOICEVOX_SPEAKER,
    VOICEVOX_SPEED,
    VOICEVOX_TLS_INSECURE,
    VOICEVOX_CA_CERT,
)

logger = logging.getLogger(__name__)


class VoiceVoxClient:
    """VoiceVox HTTP API経由の音声合成・再生

    VoiceVox Engine API:
      1. POST /audio_query?text=...&speaker=...  → AudioQuery JSON
      2. POST /synthesis?speaker=...             → WAVバイト列
    """

    def __init__(
        self,
        url: str = VOICEVOX_URL,
        speaker: int = VOICEVOX_SPEAKER,
        speed: float = VOICEVOX_SPEED,
        tls_insecure: bool = VOICEVOX_TLS_INSECURE,
        ca_cert: str = VOICEVOX_CA_CERT,
    ):
        self.url = url.rstrip("/")
        self.speaker = speaker
        self.speed = speed
        self._verify = False if tls_insecure else (ca_cert or True)
        self._available = False
        # Sessionでコネクションを再利用し、audio_query→synthesisや
        # 文ごとの連続合成でTCPハンドシェイクを省く（keep-alive）。
        self._session = requests.Session()
        self._check_connection()

    def _check_connection(self):
        try:
            resp = self._session.get(f"{self.url}/speakers", timeout=5, verify=self._verify)
            if resp.status_code == 200:
                self._available = True
                speakers = resp.json()
                logger.info(f"[VoiceVox] 接続成功: {len(speakers)} 話者が利用可能")
            else:
                logger.warning(f"[VoiceVox] 接続エラー: {resp.status_code}")
        except Exception as e:
            logger.warning(f"[VoiceVox] 接続エラー: {e}")

    def fetch_speakers(self) -> list[dict]:
        """VoiceVox から利用可能な話者一覧を取得して返す。"""
        try:
            resp = self._session.get(f"{self.url}/speakers", timeout=5, verify=self._verify)
            if resp.status_code == 200:
                return resp.json()
        except Exception:
            pass
        return []

    def set_speaker(self, speaker_id: int):
        self.speaker = speaker_id

    def synthesize(self, text: str, speaker: int | None = None, speed: float | None = None) -> bytes:
        """テキストをWAVバイト列に合成する"""
        sid = speaker if speaker is not None else self.speaker
        spd = speed if speed is not None else self.speed

        try:
            # Step 1: AudioQuery作成
            query_resp = self._session.post(
                f"{self.url}/audio_query",
                params={"text": text, "speaker": sid},
                timeout=15,
                verify=self._verify,
            )
            query_resp.raise_for_status()
            audio_query = query_resp.json()

            # 速度スケール設定
            audio_query["speedScale"] = spd

            # Step 2: 音声合成
            synth_resp = self._session.post(
                f"{self.url}/synthesis",
                json=audio_query,
                params={"speaker": sid},
                headers={"Content-Type": "application/json", "Accept": "audio/wav"},
                timeout=30,
                verify=self._verify,
            )
            synth_resp.raise_for_status()
            return synth_resp.content

        except requests.HTTPError as e:
            logger.error(f"[VoiceVox] APIエラー: {e}")
            return b""
        except Exception as e:
            logger.error(f"[VoiceVox] 合成エラー: {e}")
            return b""

    def speak(self, text: str, speaker: int | None = None, speed: float | None = None) -> None:
        """テキストを音声合成してブロッキング再生する"""
        logger.info(f"[VoiceVox] 音声合成中: {text[:60]}...")
        wav_data = self.synthesize(text, speaker, speed)
        if not wav_data:
            logger.warning("[VoiceVox] 音声合成失敗")
            return
        self._play_wav(wav_data)

    def speak_async(self, text: str, speaker: int | None = None, speed: float | None = None) -> threading.Thread:
        """非同期で音声合成・再生する"""
        t = threading.Thread(target=self.speak, args=(text, speaker, speed), daemon=True)
        t.start()
        return t

    def _play_wav(self, wav_data: bytes) -> None:
        """WAVデータを一時ファイル経由で再生する"""
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            f.write(wav_data)
            tmp_path = f.name

        try:
            if os.uname().sysname == "Darwin":
                subprocess.run(["afplay", tmp_path], check=True)
            else:
                subprocess.run(["aplay", tmp_path], check=True)
            logger.info("[VoiceVox] 再生完了")
        except subprocess.CalledProcessError as e:
            logger.error(f"[VoiceVox] 再生エラー: {e}")
        finally:
            try:
                os.unlink(tmp_path)
            except OSError as e:
                logger.warning(f"[VoiceVox] 一時ファイル削除失敗: {e}")


class TtsPlayer:
    """2段パイプライン TTS プレイヤー。

    [合成スレッド] テキストキューから文を取り出してVoiceVoxで合成 → WAVキューへ積む
    [再生スレッド] WAVキューから取り出してafplayで再生

    sentence N の再生中に sentence N+1 を合成するので、文間の空白がほぼゼロになる。
    WAVキューの maxsize=2 で先読み過剰を防ぐ（停止時の無駄な合成を抑制）。
    """

    _STOP = object()

    def __init__(self, tts_client: "VoiceVoxClient"):
        self._tts = tts_client
        self._text_q: queue.Queue = queue.Queue()
        self._wav_q: queue.Queue = queue.Queue(maxsize=2)
        self._playing = False
        self._proc: subprocess.Popen | None = None
        self._proc_lock = threading.Lock()
        self._interrupted = threading.Event()
        self._synth_worker = threading.Thread(target=self._synth_run, daemon=True)
        self._play_worker = threading.Thread(target=self._play_run, daemon=True)
        self._synth_worker.start()
        self._play_worker.start()

    @property
    def is_playing(self) -> bool:
        return self._playing or not self._text_q.empty() or not self._wav_q.empty()

    def enqueue(self, text: str) -> None:
        if text:
            self._text_q.put((text, self._interrupted))

    def drain(self) -> None:
        """全文の再生完了、または割り込みまで待つ。"""
        interrupted = self._interrupted
        for pending in (self._text_q, self._wav_q):
            with pending.all_tasks_done:
                while pending.unfinished_tasks:
                    if interrupted.is_set():
                        return
                    pending.all_tasks_done.wait(0.05)

    def interrupt(self) -> None:
        """現在の再生を即時中断し、残りキューをフラッシュする。"""
        self._interrupted.set()
        # 未処理のテキストを空読み（task_done を補完）
        _flush_queue(self._text_q)
        # 合成済みの未再生WAVも空読み
        _flush_queue(self._wav_q)
        # 再生中の afplay を強制終了
        with self._proc_lock:
            if self._proc and self._proc.poll() is None:
                try:
                    self._proc.kill()
                except OSError:
                    pass

    def reset(self) -> None:
        """次の再生サイクル用の中断フラグを作る。"""
        # 以前の合成がまだ動いていても、その中断状態は保持する。
        self._interrupted = threading.Event()

    # ---- 合成スレッド ----
    def _synth_run(self) -> None:
        while True:
            item = self._text_q.get()
            try:
                if item is self._STOP:
                    self._wav_q.put(self._STOP)  # 停止シグナルを再生側へ伝搬
                    break
                text, interrupted = item
                if interrupted.is_set():
                    continue
                try:
                    wav = self._tts.synthesize(text)
                    # 合成完了後も中断されていたらスキップ
                    if wav and not interrupted.is_set():
                        self._wav_q.put((wav, interrupted))
                except Exception as e:
                    logger.error("[TtsPlayer] 合成エラー: %s", e)
            finally:
                self._text_q.task_done()

    # ---- 再生スレッド ----
    def _play_run(self) -> None:
        while True:
            item = self._wav_q.get()
            try:
                if item is self._STOP:
                    break
                wav, interrupted = item
                if interrupted.is_set():
                    continue
                self._playing = True
                try:
                    self._play_wav(wav, interrupted)
                except Exception as e:
                    logger.error("[TtsPlayer] 再生エラー: %s", e)
                finally:
                    self._playing = False
            finally:
                self._wav_q.task_done()

    def _play_wav(self, wav_data: bytes, interrupted: threading.Event) -> None:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            f.write(wav_data)
            tmp_path = f.name
        cmd = ["afplay", tmp_path] if os.uname().sysname == "Darwin" else ["aplay", tmp_path]
        try:
            with self._proc_lock:
                if interrupted.is_set():
                    return
                self._proc = subprocess.Popen(cmd)
            self._proc.wait()
        except Exception as e:
            logger.error("[TtsPlayer] 再生エラー: %s", e)
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            with self._proc_lock:
                self._proc = None

    def stop(self) -> None:
        """ワーカースレッドを終了する（アプリ終了時）。"""
        self._text_q.put(self._STOP)


def _flush_queue(q: queue.Queue) -> None:
    """キューに残っている項目を全て空読みして task_done を補完する。"""
    while True:
        try:
            q.get_nowait()
            q.task_done()
        except queue.Empty:
            break
