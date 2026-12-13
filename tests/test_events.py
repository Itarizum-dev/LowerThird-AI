from facilitator.events import EventSink, NullEventSink


def test_null_event_sink_implements_all_notifications():
    sink = NullEventSink()

    sink.on_transcript("発話", "10:00:00")
    sink.on_state("idle")
    sink.on_ai_sentence("文")
    sink.on_ai_done("全文")
    sink.on_conversation({"state": "idle"})
    sink.on_manual_summary({})
    sink.on_analysis({})
    sink.on_personas([])
    sink.on_agenda_item("議題")
    sink.on_agenda_notes("議題", [])
    sink.on_topics_updated([])
    sink.on_timekeeper_announce("次へ進みましょう", "item_wrap")

    assert isinstance(sink, EventSink)
