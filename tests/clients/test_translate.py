from unittest.mock import MagicMock, patch

from facilitator.app import FacilitatorAI
from facilitator.clients.translate_client import Translator, build_prompt


def _translator(content="Hello"):
    with patch("facilitator.clients.translate_client.QwenClient._build_client"):
        t = Translator()
    t.client.chat.completions.create.return_value.choices = [MagicMock(message=MagicMock(content=content))]
    return t


def test_prompt_uses_translategemma_format():
    assert build_prompt("こんにちは") == "<<<source>>>ja<<<target>>>en<<<text>>>こんにちは"


def test_translate_sends_prompt_and_strips():
    t = _translator("  Hello \n")
    assert t.translate("こんにちは") == "Hello"
    msgs = t.client.chat.completions.create.call_args.kwargs["messages"]
    assert msgs == [{"role": "user", "content": build_prompt("こんにちは")}]


def test_translate_returns_none_on_error_or_empty():
    t = _translator()
    t.client.chat.completions.create.side_effect = RuntimeError("boom")
    assert t.translate("あ") is None
    assert _translator("").translate("あ") is None


def test_summary_translation_covers_all_fields():
    app = FacilitatorAI.__new__(FacilitatorAI)
    app.events = MagicMock()
    app._translator = MagicMock()
    app._translator.translate.side_effect = lambda t: "en:" + t
    import threading
    app._translate_lock = threading.Lock()
    app._translate_lock.acquire()
    point = {"title": "t", "detail": "d", "evidence": "e", "next_step": "n"}
    app._summary_translation_worker({"heading": "h", "lead": "l", "points": [point] * 3})
    data = app.events.on_summary_translation.call_args.args[0]
    assert data["heading"] == "en:h" and data["lead"] == "en:l"
    assert data["points"][2] == {"title": "en:t", "detail": "en:d", "evidence": "en:e", "next_step": "en:n"}
