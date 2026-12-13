import json
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

from facilitator.clients.translation_client import TranscriptTranslation


def test_worker_translates_confirmed_text_to_companion_without_changing_session(tmp_path):
    session = tmp_path / "session_0001.txt"
    session.write_text("[12:34:56] user: こんにちは\n", encoding="utf-8")
    api = MagicMock()
    api.chat.completions.create.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=" Hello! "))]
    )

    translator = TranscriptTranslation(session, api, "test-model", "English")
    translator.submit("こんにちは")
    translator.close()

    request = api.chat.completions.create.call_args.kwargs
    assert request["model"] == "test-model"
    assert "English" in request["messages"][0]["content"]
    assert request["messages"][1]["content"] == "こんにちは"
    assert session.read_text(encoding="utf-8") == "[12:34:56] user: こんにちは\n"
    result = json.loads(session.with_suffix(".translations.jsonl").read_text(encoding="utf-8"))
    assert result == {"source": "こんにちは", "translation": "Hello!"}


def test_failed_request_does_not_block_following_translation(tmp_path):
    session = tmp_path / "session_0001.txt"
    api = MagicMock()
    api.chat.completions.create.side_effect = [
        RuntimeError("fake endpoint failure"),
        SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="Success"))]),
    ]

    translator = TranscriptTranslation(session, api, "test-model", "English")
    translator.submit("最初")
    translator.submit("次")
    translator.close()

    assert api.chat.completions.create.call_count == 2
    assert "Success" in session.with_suffix(".translations.jsonl").read_text(encoding="utf-8")


def test_shutdown_discards_overdue_translation_and_does_not_start_queued_request(tmp_path):
    session = tmp_path / "session_0001.txt"
    request_started = threading.Event()
    release_request = threading.Event()
    api = MagicMock()

    def held_request(**kwargs):
        request_started.set()
        assert release_request.wait(2)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="Late"))])

    api.chat.completions.create.side_effect = held_request
    translator = TranscriptTranslation(session, api, "test-model", "English")
    try:
        translator.submit("最初")
        assert request_started.wait(2)
        translator.submit("次")
        translator.close(timeout=0)
    finally:
        release_request.set()
        translator._worker.join(timeout=2)

    assert not translator._worker.is_alive()
    api.chat.completions.create.assert_called_once()
    assert not session.with_suffix(".translations.jsonl").exists()
