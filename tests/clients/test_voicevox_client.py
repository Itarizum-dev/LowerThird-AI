import pytest
from unittest.mock import patch, MagicMock


@pytest.fixture
def client():
    with patch("facilitator.clients.voicevox_client.requests.Session") as mock_session_cls:
        mock_session = MagicMock()
        mock_session_cls.return_value = mock_session
        mock_session.get.return_value = MagicMock(status_code=200, json=lambda: [])
        from facilitator.clients.voicevox_client import VoiceVoxClient
        return VoiceVoxClient(url="http://localhost:50021", speaker=1)


def test_synthesize_success(client):
    mock_resp_query = MagicMock(status_code=200)
    mock_resp_query.json.return_value = {"speedScale": 1.0}
    mock_resp_query.raise_for_status = lambda: None

    mock_resp_synth = MagicMock(status_code=200, content=b"RIFF....wavdata")
    mock_resp_synth.raise_for_status = lambda: None

    client._session.post.side_effect = [mock_resp_query, mock_resp_synth]
    result = client.synthesize("テスト", speaker=1, speed=1.0)
    assert result == b"RIFF....wavdata"


def test_synthesize_query_error(client):
    mock_resp = MagicMock()
    mock_resp.raise_for_status.side_effect = Exception("API error")

    client._session.post.return_value = mock_resp
    result = client.synthesize("テスト")
    assert result == b""


def test_set_speaker(client):
    client.set_speaker(3)
    assert client.speaker == 3


def test_speed_applied_to_query(client):
    """speedScale がaudio_queryに正しく設定されること"""
    query_data = {"speedScale": 1.0}
    mock_resp_query = MagicMock()
    mock_resp_query.json.return_value = query_data
    mock_resp_query.raise_for_status = lambda: None

    mock_resp_synth = MagicMock(content=b"wav")
    mock_resp_synth.raise_for_status = lambda: None

    posted_bodies = []

    def capture_post(url, **kwargs):
        posted_bodies.append(kwargs.get("json"))
        if "audio_query" in url:
            return mock_resp_query
        return mock_resp_synth

    client._session.post.side_effect = capture_post
    client.synthesize("テスト", speed=1.5)

    # 2回目のPOST (synthesis) のbodyにspeedScaleが入っているはず
    assert posted_bodies[1]["speedScale"] == 1.5


def test_tts_player_plays_in_order():
    """TtsPlayer がキューに入れた文をFIFO順に再生すること"""
    from facilitator.clients.voicevox_client import TtsPlayer

    tts_mock = MagicMock()
    order = []
    tts_mock.synthesize.side_effect = lambda t: t.encode()

    player = TtsPlayer(tts_mock)
    player._play_wav = lambda wav, interrupted: order.append(wav.decode())
    player.enqueue("first。")
    player.enqueue("second。")
    player.drain()

    assert order == ["first。", "second。"]
    assert tts_mock.synthesize.call_count == 2
    player.stop()


def test_tts_player_skips_empty():
    """空文字列はキューに積まれない"""
    from facilitator.clients.voicevox_client import TtsPlayer

    tts_mock = MagicMock()
    played = []
    tts_mock.synthesize.side_effect = lambda t: t.encode()
    player = TtsPlayer(tts_mock)
    player._play_wav = lambda wav, interrupted: played.append(wav.decode())
    player.enqueue("")
    player.enqueue("内容あり。")
    player.drain()

    tts_mock.synthesize.assert_called_once_with("内容あり。")
    assert played == ["内容あり。"]
    player.stop()


def test_interrupt_releases_drain_and_discards_late_synthesis():
    from threading import Event, Thread
    from facilitator.clients.voicevox_client import TtsPlayer

    started, release, drained = Event(), Event(), Event()
    played = []

    def synthesize(text):
        if text == "old":
            started.set()
            assert release.wait(3)
        return text.encode()

    player = TtsPlayer(MagicMock(synthesize=synthesize))
    player._play_wav = lambda wav, interrupted: played.append(wav)
    player.enqueue("old")
    waiter = Thread(target=lambda: (player.drain(), drained.set()), daemon=True)
    waiter.start()
    try:
        assert started.wait(1)
        player.interrupt()
        assert drained.wait(0.5)
        player.reset()
        player.enqueue("new")
        release.set()
        player.drain()
        assert played == [b"new"]
    finally:
        release.set()
        waiter.join(1)
        player.stop()
