"""アプリケーションイベントの契約。

コアのオーケストレーターはUI実装を直接参照せず、このイベント契約だけを
呼び出す。Qtのないヘッドレス実行やテストでは ``NullEventSink`` を使う。
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class EventSink(Protocol):
    """FacilitatorAIが発行する通知を受け取る実装の契約。"""

    def on_transcript(self, text: str, ts: str) -> None: ...
    def on_state(self, state: str) -> None: ...
    def on_ai_sentence(self, text: str) -> None: ...
    def on_ai_done(self, full_text: str) -> None: ...
    def on_conversation(self, data: dict) -> None: ...
    def on_manual_summary(self, data: dict) -> None: ...
    def on_analysis(self, data: dict) -> None: ...
    def on_personas(self, opinions: list) -> None: ...
    def on_translation(self, persona_id: str, text: str, en: str) -> None: ...
    def on_summary_translation(self, data: dict) -> None: ...
    def on_agenda_item(self, text: str) -> None: ...
    def on_agenda_notes(self, item: str, notes: list) -> None: ...
    def on_topics_updated(self, topics: list) -> None: ...
    def on_timekeeper_announce(self, text: str, kind: str) -> None: ...


class NullEventSink:
    """通知を捨てるイベントシンク。

    メソッドを明示的に持つことで、実装側がイベント名を変更したときに
    ヘッドレス実行でも早く気付けるようにする。
    """

    def on_transcript(self, text: str, ts: str) -> None:
        pass

    def on_state(self, state: str) -> None:
        pass

    def on_ai_sentence(self, text: str) -> None:
        pass

    def on_ai_done(self, full_text: str) -> None:
        pass

    def on_conversation(self, data: dict) -> None:
        pass

    def on_manual_summary(self, data: dict) -> None:
        pass

    def on_analysis(self, data: dict) -> None:
        pass

    def on_personas(self, opinions: list) -> None:
        pass

    def on_translation(self, persona_id: str, text: str, en: str) -> None:
        pass

    def on_summary_translation(self, data: dict) -> None:
        pass

    def on_agenda_item(self, text: str) -> None:
        pass

    def on_agenda_notes(self, item: str, notes: list) -> None:
        pass

    def on_topics_updated(self, topics: list) -> None:
        pass

    def on_timekeeper_announce(self, text: str, kind: str) -> None:
        pass
