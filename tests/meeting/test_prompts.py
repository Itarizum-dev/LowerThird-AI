from facilitator.meeting.prompts import (
    SYSTEM_PROMPT,
    SYSTEM_PROMPT_CHAT,
    SYSTEM_PROMPT_FOCUSED,
    build_facilitation_prompt,
    build_question_prompt,
)


def test_build_facilitation_prompt_keeps_context_order_and_mode():
    prompt, system = build_facilitation_prompt(
        context="直近の発話",
        analysis={"summary": "要約", "action_items": ["担当を決める"]},
        question="次に何を決めますか？",
    )

    assert system == SYSTEM_PROMPT_FOCUSED
    assert prompt.index("[議事サマリー]") < prompt.index("[直近の発話記録]")
    assert "[この問いにファシリエイトしてください]" in prompt
    assert "担当を決める" in prompt


def test_build_facilitation_prompt_uses_general_system_prompt_without_question():
    prompt, system = build_facilitation_prompt(
        context="直近の発話",
        analysis={"summary": "", "action_items": []},
    )

    assert system == SYSTEM_PROMPT
    assert "[直近の発話記録]\n直近の発話" in prompt
    assert "この問いにファシリエイト" not in prompt


def test_build_question_prompt_puts_question_before_reference_material():
    prompt = build_question_prompt(
        question="決定事項は何ですか？",
        context="会議の発話",
        analysis={"summary": "議事サマリー", "action_items": ["期限を決める"]},
    )

    assert prompt.startswith("[質問]\n決定事項は何ですか？")
    assert prompt.index("[質問]") < prompt.index("[参考: 議事サマリー]")
    assert "[参考: アクションアイテム]" in prompt
    assert SYSTEM_PROMPT_CHAT
