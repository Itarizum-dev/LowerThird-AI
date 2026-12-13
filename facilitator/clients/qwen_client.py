"""OpenAI互換LLMクライアント"""

import logging
import re
import ssl
from threading import Event, Thread
from typing import Iterator

import httpx
from openai import OpenAI

from ..config import (
    LLM_API_BASE,
    LLM_API_KEY,
    LLM_MODEL,
    LLM_READ_TIMEOUT,
    MAX_SPOKEN_TOKENS,
    QWEN_TLS_INSECURE,
    QWEN_CA_CERT,
)

logger = logging.getLogger(__name__)

# 日本語の文末（。！？と改行）の直後で区切る。区切り文字は前の文に残す。
_SENTENCE_BOUNDARY = re.compile(r"(?<=[。！？\n])")
_QWEN_MODEL_ID = re.compile(r"(?:^|[/:-])qwen(?:\d|[-_]|$)", re.IGNORECASE)
_HISTORY_LIMIT = 20


def _split_sentences(buffer: str) -> tuple[list[str], str]:
    """buffer を文末で分割し (確定した文のリスト, 未確定の残り) を返す。

    末尾に文末記号が無い断片は remainder として残し、次のチャンクと結合する。
    """
    parts = _SENTENCE_BOUNDARY.split(buffer)
    if len(parts) == 1:
        return [], buffer
    return parts[:-1], parts[-1]


class QwenClient:
    """OpenAI互換LLMとの通信"""

    def __init__(self):
        self.client = self._build_client(LLM_API_BASE, LLM_API_KEY)
        self.model = LLM_MODEL
        self.conversation_history = []
        self._speech_stream = None

    @staticmethod
    def _build_client(base_url: str, api_key: str) -> OpenAI:
        # 明示的なタイムアウトを設定しないと OpenAI SDK の既定は 600 秒で、
        # ネットワーク断やサーバ停止時にトリガースレッドが最大10分ハングする。
        # 自己署名証明書は LLM_CA_CERT / LLM_TLS_INSECURE（旧QWEN_*も対応）で調整する。
        verify = (
            False
            if QWEN_TLS_INSECURE
            else ssl.create_default_context(cafile=QWEN_CA_CERT or None)
        )
        return OpenAI(
            api_key=api_key or "dummy",
            base_url=base_url,
            timeout=httpx.Timeout(LLM_READ_TIMEOUT, connect=5.0, write=10.0, pool=5.0),
            max_retries=1,
            http_client=httpx.Client(verify=verify),
        )

    def set_api_config(self, base_url: str, api_key: str, model: str):
        """API設定を更新"""
        self.client = self._build_client(base_url, api_key)
        self.model = model

    def add_message(self, role: str, content: str):
        """会話履歴に追加"""
        self._remember(role, content)

    def _remember(self, role: str, content: str) -> None:
        self.conversation_history.append({"role": role, "content": content})
        del self.conversation_history[:-_HISTORY_LIMIT]

    def clear_history(self):
        """会話履歴をクリア"""
        self.conversation_history = []

    def _build_messages(self, prompt: str, system_prompt: str, json_mode: bool = False) -> list:
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        if json_mode and _QWEN_MODEL_ID.search(self.model):
            # Qwen のソフトスイッチは最後の user メッセージに置く。
            prompt += "\n/no_think"
        messages.append({"role": "user", "content": prompt})
        return messages

    def _create_stream(self, messages: list, max_tokens: int, temperature: float,
                       json_mode: bool = False):
        """ストリーミングのchat completionを開始する（complete系の共通処理）"""
        if not self.model.strip():
            raise ValueError("LLM_MODEL に接続先のモデルIDを設定してください")

        request = dict(
            model=self.model,
            messages=messages,
            max_tokens=max_tokens,
            temperature=temperature,
            top_p=0.8,
            presence_penalty=0.0 if json_mode else 1.5,
            stream=True,
        )
        if _QWEN_MODEL_ID.search(self.model):
            request["extra_body"] = {
                # QwenをvLLMで動かす場合、thinking制御はテンプレート引数で渡す。
                "chat_template_kwargs": {"enable_thinking": False},
                "top_k": 20,
                "min_p": 0.0,
                "repeat_penalty": 1.0,
            }
        if json_mode:
            request["response_format"] = {"type": "json_object"}
        return self.client.chat.completions.create(**request)

    def complete(
        self,
        prompt: str,
        system_prompt: str = "",
        max_tokens: int = 2048,
        temperature: float = 0.7,
        callback=None,
        json_mode: bool = False,
    ) -> str:
        """LLMにメッセージを送信して応答を一括取得する（全文を待つ）"""
        messages = self._build_messages(prompt, system_prompt, json_mode=json_mode)

        try:
            response = self._create_stream(messages, max_tokens, temperature, json_mode=json_mode)

            full_response = ""
            finish_reason = None
            for chunk in response:
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                if choice.finish_reason:
                    finish_reason = choice.finish_reason
                if choice.delta.content:
                    text = choice.delta.content
                    full_response += text
                    if callback:
                        callback(text)

            if json_mode and finish_reason != "stop":
                logger.warning(
                    "[LLM] JSON応答が正常終了しませんでした "
                    "(finish_reason=%s, max_tokens=%s, chars=%s)",
                    finish_reason, max_tokens, len(full_response),
                )

            # 履歴に追加
            self._remember("user", prompt)
            self._remember("assistant", full_response)

            logger.info(f"[LLM] 応答: {full_response[:100]}...")
            return full_response

        except Exception as e:
            logger.error(f"LLM APIエラー: {e}")
            return f"エラー: {str(e)}"

    def complete_stream(
        self,
        prompt: str,
        system_prompt: str = "",
        max_tokens: int = MAX_SPOKEN_TOKENS,
        temperature: float = 0.7,
        raise_errors: bool = False,
        stop_event: Event | None = None,
    ) -> Iterator[str]:
        """応答をストリーミングし、文が確定するたびに1文ずつ yield する。

        呼び出し側は全文の生成完了を待たずに、最初の文が確定した時点で
        TTS再生を開始できる（time-to-first-audio を大幅短縮）。
        反復が完了すると self.conversation_history に全文が追加される。
        """
        if stop_event is not None and stop_event.is_set():
            return
        messages = self._build_messages(prompt, system_prompt)

        try:
            response = self._create_stream(messages, max_tokens, temperature)
        except Exception as e:
            if stop_event is not None and stop_event.is_set():
                return
            logger.error(f"LLM APIエラー: {e}")
            if raise_errors:
                raise
            return

        buffer = ""
        self._speech_stream = response
        full_response = ""
        finish_reason = None
        saw_reasoning = False
        try:
            if stop_event is not None and stop_event.is_set():
                return
            for chunk in response:
                if stop_event is not None and stop_event.is_set():
                    return
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                delta = choice.delta
                # thinking系モデルが本文と別に出す思考トークンは読み上げ対象外。
                # 検出だけしておき、本文が空のとき原因究明に使う。
                if getattr(delta, "reasoning_content", None):
                    saw_reasoning = True
                if delta.content:
                    text = delta.content
                    buffer += text
                    full_response += text
                    sentences, buffer = _split_sentences(buffer)
                    for sentence in sentences:
                        s = sentence.strip()
                        if s:
                            yield s
                if choice.finish_reason:
                    finish_reason = choice.finish_reason
        except Exception as e:
            # ストリーミング途中の切断: それまでに確定した文は再生済みなので継続
            if stop_event is not None and stop_event.is_set():
                return
            logger.error(f"LLM ストリーミングエラー: {e}")
            if raise_errors:
                raise
        finally:
            if self._speech_stream is response:
                self._speech_stream = None
            close = getattr(response, "close", None)
            if close:
                close()

        remainder = buffer.strip()
        if remainder:
            yield remainder

        if full_response:
            self._remember("user", prompt)
            self._remember("assistant", full_response)
            logger.info(f"[LLM] 応答: {full_response[:100]}...")
        else:
            logger.warning(
                f"[LLM] 本文が空でした (finish_reason={finish_reason}, "
                f"thinking検出={saw_reasoning}, max_tokens={max_tokens})。"
                " finish_reason=length かつ thinking検出=True の場合、思考トークンで"
                " 枠を使い切っています。MAX_SPOKEN_TOKENS を増やすか thinking を無効化してください。"
            )

    def cancel_stream(self) -> None:
        """接続の終了を画面スレッドで待たず、次の録音をすぐ受け付ける。"""
        stream = self._speech_stream
        if stream is not None:
            # 終了対象を先に固定し、遅れたcloseが次の応答を閉じないようにする。
            def close_stream():
                try:
                    stream.close()
                except Exception:
                    logger.debug("[LLM] 中断時の接続終了に失敗しました", exc_info=True)

            Thread(target=close_stream, daemon=True).start()

    def get_context_messages(self, max_history: int = 20) -> list:
        """最新の会話履歴を取得（システムプロンプト生成用）"""
        return self.conversation_history[-max_history:]
