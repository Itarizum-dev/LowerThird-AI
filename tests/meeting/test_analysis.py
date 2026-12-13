"""meeting.analysis.parse_analysis のテスト"""

from facilitator.meeting.analysis import parse_analysis, parse_topics, infer_facilitation_moves


def test_valid_json():
    out = parse_analysis(
        '{"summary":"要約です","action_items":["A","B"]}'
    )
    assert out == {
        "summary": "要約です",
        "action_items": ["A", "B"],
        "facilitation_moves": [],
    }


def test_fenced_json():
    text = '```json\n{"summary":"S","action_items":[]}\n```'
    assert parse_analysis(text)["summary"] == "S"


def test_json_with_surrounding_prose():
    text = 'はい、まとめます。\n{"summary":"S","action_items":["x"]}\n以上です。'
    out = parse_analysis(text)
    assert out["summary"] == "S"
    assert out["action_items"] == ["x"]


def test_missing_keys_fall_back_to_empty():
    out = parse_analysis('{"summary":"のみ"}')
    assert out["summary"] == "のみ"
    assert out["action_items"] == []
    assert out["facilitation_moves"] == []


def test_string_coerced_to_list_and_empties_dropped():
    out = parse_analysis(
        '{"summary":"","action_items":"単一項目"}'
    )
    assert out["action_items"] == ["単一項目"]


def test_broken_json_returns_empty_structure():
    out = parse_analysis("これはJSONではありません")
    assert out == {"summary": "", "action_items": [], "facilitation_moves": []}


def test_empty_input():
    empty = {"summary": "", "action_items": [], "facilitation_moves": []}
    assert parse_analysis("") == empty
    assert parse_analysis("   ") == empty


def test_facilitation_moves_are_parsed():
    out = parse_analysis(
        '{"summary":"","action_items":[],'
        '"facilitation_moves":[{"type":"focus","priority":"high","reason":"広がっている",'
        '"phrase":"論点を担当と期限に絞りましょう。"}]}'
    )
    assert out["facilitation_moves"] == [
        {
            "type": "focus",
            "priority": "high",
            "reason": "広がっている",
            "phrase": "論点を担当と期限に絞りましょう。",
        }
    ]


def test_invalid_facilitation_moves_are_dropped():
    out = parse_analysis(
        '{"summary":"","action_items":[],"facilitation_moves":['
        '{"type":"focus","priority":"urgent","phrase":"進めましょう。"},'
        '{"type":"focus","priority":"high","phrase":""},'
        '{"type":"focus","priority":"high","phrase":"次に進みましょうか。"},'
        '{"type":"unknown","priority":"medium","phrase":"論点を整理しましょう。"}]}'
    )
    assert out["facilitation_moves"] == [
        {
            "type": "focus",
            "priority": "medium",
            "reason": "",
            "phrase": "論点を整理しましょう。",
        }
    ]


def test_action_items_infer_facilitation_move_when_owner_or_due_missing():
    moves = infer_facilitation_moves(
        {
            "action_items": ["LangfuseのPoCを実施する"],
        }
    )
    assert moves == [
        {
            "type": "clarify_action",
            "priority": "high",
            "reason": "アクション候補の担当または期限が未確定",
            "phrase": "アクション候補が出ています。担当と期限を確定する流れに移りましょう。",
        }
    ]


def test_action_items_do_not_infer_move_when_owner_and_due_present():
    moves = infer_facilitation_moves(
        {
            "action_items": ["担当: 自分。来週金曜までにLangfuseのPoCを実施する"],
        }
    )
    assert moves == []


# ---- parse_topics ----

def test_parse_topics_valid_json():
    out = parse_topics(
        '{"topics": [{"text": "リリース判定", "notes": ["QAが残り2割", "水曜完了"]}, '
        '{"text": "要員調整", "notes": ["Aさんが担当"]}]}'
    )
    assert len(out["topics"]) == 2
    assert out["topics"][0]["text"] == "リリース判定"
    assert out["topics"][0]["notes"] == ["QAが残り2割", "水曜完了"]
    assert out["topics"][1]["text"] == "要員調整"


def test_parse_topics_fenced_json():
    text = '```json\n{"topics": [{"text": "T", "notes": ["N"]}]}\n```'
    out = parse_topics(text)
    assert out["topics"][0]["text"] == "T"
    assert out["topics"][0]["notes"] == ["N"]


def test_parse_topics_with_surrounding_prose():
    text = 'はい、以下のとおりです。\n{"topics": [{"text": "X", "notes": []}]}\n以上です。'
    out = parse_topics(text)
    assert out["topics"][0]["text"] == "X"


def test_parse_topics_missing_notes_key():
    out = parse_topics('{"topics": [{"text": "ノートなし"}]}')
    assert out["topics"][0]["text"] == "ノートなし"
    assert out["topics"][0]["notes"] == []


def test_parse_topics_notes_string_coerced_to_list():
    out = parse_topics('{"topics": [{"text": "T", "notes": "単一論点"}]}')
    assert out["topics"][0]["notes"] == ["単一論点"]


def test_parse_topics_broken_json_returns_empty():
    assert parse_topics("これはJSONではありません") == {"topics": []}


def test_parse_topics_empty_input():
    assert parse_topics("") == {"topics": []}
    assert parse_topics("   ") == {"topics": []}
