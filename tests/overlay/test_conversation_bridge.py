import json
from unittest.mock import MagicMock

from facilitator.overlay.bridge import OverlayBridge


def test_bridge_routes_ptt_operations_and_conversation_updates():
    bridge = OverlayBridge()
    start, end = MagicMock(), MagicMock()
    bridge.set_conversation_callbacks(start, end)
    received = []
    bridge.conversationUpdated.connect(received.append)

    bridge.startConversation()
    bridge.endConversation()
    bridge.on_conversation({"turn": 1, "state": "speaking", "text": "回答です。"})

    start.assert_called_once_with()
    end.assert_called_once_with()
    assert json.loads(received[0]) == {"turn": 1, "state": "speaking", "text": "回答です。"}
