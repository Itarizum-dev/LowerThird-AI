import logging

from facilitator.meeting.personas import (
    _DEFAULT_PERSONAS,
    build_system_prompt,
    make_persona_prompt,
    parse_personas,
    parse_roster_env,
    roster,
)


def test_roster_seats_all_with_empty_text():
    seats = roster()
    assert [s["id"] for s in seats] == [p["id"] for p in _DEFAULT_PERSONAS]
    assert all(s["text"] == "" and s["name"] and s["emoji"] for s in seats)


def test_parse_personas_strips_thinking_block():
    raw = (
        "<think>どう答えるか考える。5人分必要だ。</think>\n"
        '{"opinions": [{"id": "wild", "text": "逆に全部やめては"}]}'
    )
    assert [o["id"] for o in parse_personas(raw)] == ["wild"]


def test_parse_personas_orders_by_roster_and_attaches_display_fields():
    raw = '{"opinions": [{"id": "genius", "text": "本質はここ"}, {"id": "affirmative", "text": "いいね"}]}'
    got = parse_personas(raw)
    assert [o["id"] for o in got] == ["affirmative", "genius"]
    assert got[0]["name"] == "推進派"
    assert got[0]["emoji"]
    assert got[1]["text"] == "本質はここ"


def test_parse_personas_tolerates_fences_and_prose():
    raw = "はい、こちらです。\n```json\n{\"opinions\": [{\"id\": \"skeptic\", \"text\": \"リスクが残る\"}]}\n```"
    assert parse_personas(raw) == [
        {"id": "skeptic", "name": "慎重派", "emoji": "🧊", "text": "リスクが残る"}
    ]


def test_parse_personas_drops_unknown_ids_empty_text_and_duplicates():
    raw = (
        '{"opinions": [{"id": "boss", "text": "却下"}, {"id": "wild", "text": "  "},'
        ' {"id": "neutral", "text": "整理すると"}, {"id": "neutral", "text": "二度目"}]}'
    )
    assert [o["text"] for o in parse_personas(raw)] == ["整理すると"]


def test_parse_personas_falls_back_to_empty_on_garbage():
    assert parse_personas("") == []
    assert parse_personas("すみません、わかりません") == []
    assert parse_personas('{"opinions": "なし"}') == []


def test_make_persona_prompt_includes_previous_round_and_transcript():
    prev = [{"id": "wild", "name": "奇抜派", "emoji": "🎲", "text": "全部やめる"}]
    prompt = make_persona_prompt(prev, "user: テストの話")
    assert "全部やめる" in prompt
    assert "user: テストの話" in prompt
    assert make_persona_prompt([], "x").startswith("【前回の名簿の発言】:\n{}")


def test_make_persona_prompt_uses_summary_and_optional_agenda():
    prompt = make_persona_prompt([], "user: 発売時期は未決定", "発売時期を検討中", "【本日のアジェンダ】:\n1. 発売時期")
    assert "【これまでの要約】:\n発売時期を検討中" in prompt
    assert "【本日のアジェンダ】:\n1. 発売時期" in prompt
    assert prompt.index("【直近の発話記録】") > prompt.index("【これまでの要約】")
    assert "【これまでの要約】" not in make_persona_prompt([], "user: 発話")


def test_default_roster_has_five_distinct_personas():
    assert len(_DEFAULT_PERSONAS) == 5
    assert len({p["id"] for p in _DEFAULT_PERSONAS}) == 5


def test_parse_roster_env_blank_falls_back_to_default():
    assert parse_roster_env("") == _DEFAULT_PERSONAS
    assert parse_roster_env("   ") == _DEFAULT_PERSONAS
    assert parse_roster_env(None) == _DEFAULT_PERSONAS


def test_parse_roster_env_parses_custom_roster():
    raw = "a|Alpha|🅰️|stance one;b|Beta|🅱️|stance two"
    assert parse_roster_env(raw) == [
        {"id": "a", "name": "Alpha", "emoji": "🅰️", "stance": "stance one"},
        {"id": "b", "name": "Beta", "emoji": "🅱️", "stance": "stance two"},
    ]


def test_parse_roster_env_round_trips_default_personas():
    raw = ";".join(
        f'{p["id"]}|{p["name"]}|{p["emoji"]}|{p["stance"]}' for p in _DEFAULT_PERSONAS
    )
    assert parse_roster_env(raw) == _DEFAULT_PERSONAS


def test_parse_roster_env_drops_malformed_entries_but_keeps_valid_siblings(caplog):
    with caplog.at_level(logging.WARNING):
        got = parse_roster_env("a|Alpha||stance;b||🅱️|stance two;c|Gamma|🇨|stance three")
    assert [p["id"] for p in got] == ["a", "c"]
    assert "PERSONA_ROSTER" in caplog.text


def test_parse_roster_env_drops_duplicate_ids(caplog):
    with caplog.at_level(logging.WARNING):
        got = parse_roster_env("a|Alpha|🅰️|stance one;A|Second|🅱️|stance two")
    assert [p["id"] for p in got] == ["a"]
    assert got[0]["name"] == "Alpha"


def test_parse_roster_env_normalizes_id_case_and_whitespace():
    got = parse_roster_env(" Foo | Name | 🙂 | stance ")
    assert got == [{"id": "foo", "name": "Name", "emoji": "🙂", "stance": "stance"}]


def test_parse_roster_env_all_malformed_falls_back_to_default():
    assert parse_roster_env("nonsense;also-nonsense") == _DEFAULT_PERSONAS


def test_build_system_prompt_scales_with_custom_roster():
    custom = [
        {"id": "a", "name": "Alpha", "emoji": "🅰️", "stance": "stance one"},
        {"id": "b", "name": "Beta", "emoji": "🅱️", "stance": "stance two"},
    ]
    prompt = build_system_prompt(custom)
    assert "2人" in prompt
    assert "5人" not in prompt
    assert '"id": "a"' in prompt
    assert '"id": "b"' in prompt
    assert "affirmative" not in prompt
