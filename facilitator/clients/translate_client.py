"""TranslateGemma による日本語→英語の翻訳クライアント（OpenAI互換API/LiteLLM経由）。"""

import logging
from typing import Optional

from ..config import TRANSLATE_API_BASE, TRANSLATE_API_KEY, TRANSLATE_MODEL
from .qwen_client import QwenClient

logger = logging.getLogger(__name__)


def build_prompt(text: str, source: str = "ja", target: str = "en") -> str:
    # TranslateGemma（LiteLLM経由）独自のプロンプト書式
    return f"<<<source>>>{source}<<<target>>>{target}<<<text>>>{text}"


class Translator:
    def __init__(self):
        self.client = QwenClient._build_client(TRANSLATE_API_BASE, TRANSLATE_API_KEY)
        self.model = TRANSLATE_MODEL

    def translate(self, text: str) -> Optional[str]:
        """英訳を返す。失敗・空のときは None（英訳が無いだけで本体動作は止めない）。"""
        if not text.strip():
            return None
        try:
            res = self.client.chat.completions.create(
                model=self.model,
                messages=[{"role": "user", "content": build_prompt(text)}],
                temperature=0,
                max_tokens=1024,
            )
            return (res.choices[0].message.content or "").strip() or None
        except Exception as e:
            logger.warning("[Translate] 失敗: %s", e)
            return None
