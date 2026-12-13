from threading import Event, Thread
from unittest.mock import MagicMock

import pytest

import facilitator.app as module
from facilitator.app import FacilitatorAI
from facilitator.meeting.prompts import build_question_prompt
from facilitator.clients.qwen_client import QwenClient


@pytest.fixture
def app(tmp_path, monkeypatch):
    path = tmp_path / "session.txt"
    path.write_text("[10:00:00] user: 水曜に公開を判断します\n")
    for dependency in ("AudioCapture", "QwenClient", "VoiceVoxClient", "TtsPlayer", "KeyTrigger"):
        monkeypatch.setattr(module, dependency, MagicMock())
    monkeypatch.setattr(module, "create_session", lambda: (str(path), "session_test"))
    monkeypatch.setattr(module, "AGENDA_FILE", "")
    app = FacilitatorAI(events=MagicMock())
    app._speech_input = MagicMock(question_busy=False)
    app._tts_enabled = False
    app._is_running = True
    return app


def finish(app):
    app._response_thread.join(timeout=2)
    assert not app._response_thread.is_alive()


def test_followup_uses_consultation_history_and_meeting_context(app):
    app.llm.complete_stream.side_effect = [iter(["テストを確認しましょう。"]), iter(["残り2割を確認します。"])]
    app.start_question_recording()
    app._on_question("何を確認する？")
    finish(app)
    app.start_question_recording()
    app._on_question("それを詳しく")
    finish(app)

    prompt = app.llm.complete_stream.call_args.kwargs["prompt"]
    assert prompt.startswith("[質問]\nそれを詳しく")
    assert "user: 何を確認する？" in prompt
    assert "assistant: テストを確認しましょう。" in prompt
    assert "水曜に公開を判断" in prompt
    assert app.session.read().count("AI: テストを確認しましょう。") == 1
    assert app.events.on_conversation.call_args.args[0]["state"] == "done"
    assert not app.is_speaking
    app._tts_player.enqueue.assert_not_called()


def test_interruption_records_immediately_but_serializes_generation_and_tts(app):
    emitted = Event()
    release = Event()

    def old_response():
        yield "表示済みの回答です。"
        emitted.set()
        assert release.wait(2)
        yield "遅れて届いた回答です。"

    app._tts_enabled = True
    app.llm.complete_stream.side_effect = [old_response(), iter(["次の回答です。"])]
    app.start_question_recording()
    app._on_question("最初の質問")
    assert emitted.wait(2)
    app.start_question_recording()
    assert app._stop_requested.is_set()
    assert app._speech_input.start_question_recording.call_count == 2
    assert app._tts_player.reset.call_count == 1
    assert app.events.on_conversation.call_args.args[0]["state"] == "interrupted"

    next_question = Thread(target=app._on_question, args=("続けて教えて",))
    next_question.start()
    try:
        assert app.llm.complete_stream.call_count == 1
        assert app._tts_player.reset.call_count == 1
    finally:
        release.set()
        next_question.join(timeout=2)
    assert not next_question.is_alive()
    finish(app)

    prompt = app.llm.complete_stream.call_args.kwargs["prompt"]
    assert "表示済みの回答です。 [中断]" in prompt
    assert "遅れて届いた回答" not in prompt
    assert "遅れて届いた回答" not in app.session.read()
    assert app._tts_player.enqueue.call_count == 2
    assert app._tts_player.reset.call_count == 2
    assert all("遅れて届いた回答" not in str(call) for call in app.events.on_conversation.call_args_list)


@pytest.mark.parametrize("partial", [False, True])
def test_generation_failure_keeps_partial_text_and_allows_retry(app, partial):
    def broken_response():
        if partial:
            yield "ここまでは回答できました。"
        raise RuntimeError("offline")

    app.llm.complete_stream.side_effect = [broken_response(), iter(["再試行できました。"])]
    app.start_question_recording()
    app._on_question("質問")
    finish(app)
    assert app.events.on_conversation.call_args.args[0]["state"] == "error"
    assert not app.is_speaking
    if partial:
        assert app.session.read().count("AI: ここまでは回答できました。") == 1
    app.start_question_recording()
    app._on_question("もう一度")
    finish(app)
    assert app.events.on_conversation.call_args.args[0]["state"] == "done"


def test_history_retains_only_ten_turns(app):
    app.llm.complete_stream.side_effect = lambda **kwargs: iter(["回答です。"])
    for i in range(12):
        app.start_question_recording()
        app._on_question(f"質問{i}")
        finish(app)
    assert len(app._conversation_history) == 20
    assert app._conversation_history[0]["content"] == "質問2"
    assert app._conversation_history[-1]["role"] == "assistant"


def test_prompt_caps_history_and_keeps_current_question_first():
    history = [{"role": "user", "content": f"発言{i:02d}"} for i in range(25)]
    prompt = build_question_prompt("今の質問", "会議の発話", {}, history=history)
    assert prompt.startswith("[質問]\n今の質問")
    assert "発言04" not in prompt
    assert "発言05" in prompt and "発言24" in prompt


def test_recording_before_start_reports_error(app):
    app._is_running = False
    app.start_question_recording()
    app._speech_input.start_question_recording.assert_not_called()
    assert app.events.on_conversation.call_args.args[0]["state"] == "error"


def test_save_failure_keeps_answer_and_releases_response_guard(app):
    app.llm.complete_stream.return_value = iter(["保存できなかった回答です。"])
    app._append_session = MagicMock(side_effect=OSError("disk full"))
    app.start_question_recording()
    app._on_question("質問")
    finish(app)
    update = app.events.on_conversation.call_args.args[0]
    assert update["state"] == "error"
    assert "保存に失敗" in update["message"]
    assert update["text"] == "保存できなかった回答です。"
    assert "保存できなかった回答" in app._conversation_history[-1]["content"]
    assert not app.is_speaking


def test_interruption_starts_recording_without_waiting_for_http_close(app):
    closing = Event()
    release = Event()
    returned = Event()
    app.llm = QwenClient()
    stream = MagicMock()

    def slow_close():
        closing.set()
        assert release.wait(2)

    stream.close.side_effect = slow_close
    app.llm._speech_stream = stream
    app._speaking.set()

    def press_ptt():
        app.start_question_recording()
        returned.set()

    callback = Thread(target=press_ptt, daemon=True)
    callback.start()
    try:
        assert closing.wait(1)
        assert returned.wait(0.2), '割り込みのUIコールバックがHTTP接続のclose待ちで止まっている'
        app._speech_input.start_question_recording.assert_called_once_with(background=True)
    finally:
        release.set()
        callback.join(timeout=2)


def test_stuck_previous_response_reports_error_and_can_retry(app):
    release = Event()
    returned = Event()
    previous = Thread(target=release.wait, daemon=True)
    previous.start()
    app._response_thread = previous
    app._stop_requested.set()

    def ask():
        app._on_question("次の質問")
        returned.set()

    collector = Thread(target=ask, daemon=True)
    collector.start()
    try:
        assert returned.wait(6), '前の応答ワーカーを無期限に待ち、会話を再操作できない'
        assert app.events.on_conversation.call_args.args[0]["state"] == "error"
        app.llm.complete_stream.assert_not_called()
        assert app._stop_requested.is_set()
    finally:
        release.set()
        previous.join(timeout=2)
        collector.join(timeout=2)

    app.llm.complete_stream.return_value = iter(["再試行できました。"])
    app._on_question("もう一度")
    finish(app)
    assert app.events.on_conversation.call_args.args[0]["state"] == "done"


def test_followup_replies_while_interrupted_synthesis_is_still_running(app):
    from facilitator.clients.voicevox_client import TtsPlayer

    started, release, replied = Event(), Event(), Event()

    def synthesize(text):
        if text == "前の回答。":
            started.set()
            assert release.wait(3)
        return text.encode()

    player = TtsPlayer(MagicMock(synthesize=synthesize))
    played = []
    player._play_wav = lambda wav, interrupted: played.append(wav)
    app._tts_player = player
    app._tts_enabled = True
    app.llm.complete_stream.side_effect = [iter(["前の回答。"]), iter(["次の回答。"])]
    app.events.on_conversation.side_effect = lambda data: (
        replied.set() if data.get("text") == "次の回答。" else None
    )
    app.start_question_recording()
    app._on_question("最初")
    collector = None
    try:
        assert started.wait(1)
        app.start_question_recording()
        collector = Thread(target=app._on_question, args=("続き",), daemon=True)
        collector.start()
        assert replied.wait(1)
        assert not release.is_set()
        release.set()
        collector.join(1)
        finish(app)
        assert played == ["次の回答。".encode()]
    finally:
        release.set()
        if collector:
            collector.join(1)
        player.stop()
