import pytest
from unittest.mock import patch, MagicMock
from threading import Event


@pytest.fixture
def client():
    from facilitator.clients.qwen_client import QwenClient
    llm = QwenClient()
    llm.model = "test-model"
    return llm


def test_add_and_clear_history(client):
    client.add_message("user", "hello")
    client.add_message("assistant", "hi")
    assert len(client.conversation_history) == 2

    client.clear_history()
    assert client.conversation_history == []


def test_get_context_messages_limit(client):
    for i in range(30):
        client.add_message("user", f"msg{i}")
    assert len(client.conversation_history) == 20
    assert client.conversation_history[0]["content"] == "msg10"
    result = client.get_context_messages(max_history=10)
    assert len(result) == 10
    assert result[-1]["content"] == "msg29"


def test_build_client_uses_ssl_context_for_httpx_verify():
    import ssl
    from facilitator.clients.qwen_client import QwenClient

    with patch("facilitator.clients.qwen_client.QWEN_TLS_INSECURE", False), \
         patch("facilitator.clients.qwen_client.QWEN_CA_CERT", ""), \
         patch("facilitator.clients.qwen_client.httpx.Client") as http_client, \
         patch("facilitator.clients.qwen_client.OpenAI"):
        QwenClient._build_client("https://example.test/v1", "key")

    verify = http_client.call_args.kwargs["verify"]
    assert isinstance(verify, ssl.SSLContext)
    assert verify.verify_mode == ssl.CERT_REQUIRED


def _make_stream_chunk(text):
    chunk = MagicMock()
    chunk.choices = [MagicMock()]
    chunk.choices[0].delta.content = text
    return chunk


def test_complete_streams_response(client):
    chunks = [_make_stream_chunk("こんにちは"), _make_stream_chunk("！")]
    mock_stream = MagicMock()
    mock_stream.__iter__ = lambda s: iter(chunks)

    with patch.object(client.client.chat.completions, "create", return_value=mock_stream):
        result = client.complete("テスト")

    assert result == "こんにちは！"
    assert client.conversation_history[-1] == {"role": "assistant", "content": "こんにちは！"}


def test_complete_json_mode_requests_json_and_disables_thinking(client, caplog):
    client.model = "Qwen/Qwen4-35B-A3B"
    chunk = _make_stream_chunk('{"opinions":[]}')
    chunk.choices[0].finish_reason = "stop"
    with patch.object(client.client.chat.completions, "create", return_value=iter([chunk])) as create:
        result = client.complete("コメントして", system_prompt="JSONで返す", json_mode=True)

    assert result == '{"opinions":[]}'
    request = create.call_args.kwargs
    assert request["response_format"] == {"type": "json_object"}
    assert request["presence_penalty"] == 0.0
    assert request["messages"][-1]["content"] == "コメントして\n/no_think"
    assert request["extra_body"]["chat_template_kwargs"] == {"enable_thinking": False}
    assert "正常終了しませんでした" not in caplog.text


@pytest.mark.parametrize("json_mode", [False, True])
def test_standard_request_excludes_qwen_options(client, json_mode):
    client.set_api_config("http://localhost:8080/v1", "test-key", "models/other-model")
    chunk = _make_stream_chunk("応答")
    chunk.choices[0].finish_reason = "stop"
    with patch.object(client.client.chat.completions, "create", return_value=iter([chunk])) as create:
        assert client.complete("質問", json_mode=json_mode) == "応答"

    request = create.call_args.kwargs
    assert request["model"] == "models/other-model"
    assert request["messages"][-1]["content"] == "質問"
    assert "extra_body" not in request
    assert ("response_format" in request) == json_mode


def test_missing_model_reports_configuration_error_without_request(client):
    client.model = ""
    with patch.object(client.client.chat.completions, "create") as create:
        assert "LLM_MODEL" in client.complete("質問")
        assert list(client.complete_stream("質問")) == []
    create.assert_not_called()


def test_complete_json_mode_logs_token_limit(client, caplog):
    chunk = _make_stream_chunk('{"opinions":[')
    chunk.choices[0].finish_reason = "length"
    with patch.object(client.client.chat.completions, "create", return_value=iter([chunk])):
        client.complete("コメントして", json_mode=True, max_tokens=10)

    assert "finish_reason=length" in caplog.text


def test_complete_returns_error_string_on_exception(client):
    with patch.object(client.client.chat.completions, "create", side_effect=Exception("timeout")):
        result = client.complete("テスト")
    assert "エラー" in result


def test_complete_stream_yields_sentences(client):
    chunks = [
        _make_stream_chunk("こんにちは"),
        _make_stream_chunk("、本日は"),
        _make_stream_chunk("よろしくお願いします。"),
        _make_stream_chunk("では始めましょう。"),
    ]
    mock_stream = MagicMock()
    mock_stream.__iter__ = lambda s: iter(chunks)

    with patch.object(client.client.chat.completions, "create", return_value=mock_stream):
        sentences = list(client.complete_stream("テスト"))

    assert sentences == ["こんにちは、本日はよろしくお願いします。", "では始めましょう。"]
    # 全文が履歴に残る
    assert client.conversation_history[-1] == {
        "role": "assistant",
        "content": "こんにちは、本日はよろしくお願いします。では始めましょう。",
    }


def test_complete_stream_flushes_remainder_without_punctuation(client):
    chunks = [_make_stream_chunk("はい"), _make_stream_chunk("わかりました")]
    mock_stream = MagicMock()
    mock_stream.__iter__ = lambda s: iter(chunks)

    with patch.object(client.client.chat.completions, "create", return_value=mock_stream):
        sentences = list(client.complete_stream("テスト"))

    assert sentences == ["はいわかりました"]


def test_complete_stream_on_exception_yields_nothing(client):
    with patch.object(client.client.chat.completions, "create", side_effect=Exception("timeout")):
        sentences = list(client.complete_stream("テスト"))
    assert sentences == []


def test_conversation_stream_reports_failure_and_closes_connection(client):
    def broken_chunks():
        yield _make_stream_chunk("最初の文。")
        raise RuntimeError("disconnected")

    stream = MagicMock()
    stream.__iter__ = lambda _: broken_chunks()
    with patch.object(client, "_create_stream", return_value=stream):
        result = client.complete_stream("質問", raise_errors=True)
        assert next(result) == "最初の文。"
        with pytest.raises(RuntimeError, match="disconnected"):
            next(result)
    stream.close.assert_called_once()


def test_closing_interrupted_stream_closes_connection(client):
    stream = MagicMock()
    stream.__iter__ = lambda _: iter([_make_stream_chunk("一文目。"), _make_stream_chunk("二文目。")])
    with patch.object(client, "_create_stream", return_value=stream):
        result = client.complete_stream("質問")
        assert next(result) == "一文目。"
        result.close()
    stream.close.assert_called_once()


def test_cancel_stream_closes_active_connection_and_skips_remaining_text(client):
    stop = Event()
    closed = Event()
    stream = MagicMock()
    stream.close.side_effect = closed.set
    stream.__iter__ = lambda _: iter([_make_stream_chunk("一文目。"), _make_stream_chunk("二文目。")])
    with patch.object(client, "_create_stream", return_value=stream):
        result = client.complete_stream("質問", stop_event=stop)
        assert next(result) == "一文目。"
        stop.set()
        client.cancel_stream()
        assert closed.wait(1)
        assert stream.close.called
        assert list(result) == []
    assert client._speech_stream is None


def test_cancel_before_connection_finishes_does_not_read_stream(client):
    stop = Event()
    stream = MagicMock()

    def connect(*args, **kwargs):
        stop.set()
        return stream

    with patch.object(client, "_create_stream", side_effect=connect):
        assert list(client.complete_stream("質問", stop_event=stop)) == []
    stream.__iter__.assert_not_called()
    stream.close.assert_called_once()
