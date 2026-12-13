"""LLMに渡すシステムプロンプトと会議コンテキストの組み立て。"""

from __future__ import annotations

from collections.abc import Mapping


SYSTEM_PROMPT = """あなたはファシリテーターAIです。
会議の発話記録と現在の議事状況を受け取り、議論の整理・論点・次のアクションを述べます。
音声で読み上げることを前提に、自然な話し言葉の日本語で2〜3文で直接答えてください。
体言止めは使わず、文末は「〜です」「〜ます」「〜ましょう」で締めてください。
見出しや前置きは不要で、すぐに本題から話し始めてください。"""

SYSTEM_PROMPT_FOCUSED = """あなたはファシリテーターAIです。
会議の発話記録と現在の議事状況を受け取り、指定された「問い」に集中して会議を前進させます。
音声で読み上げることを前提に、自然な話し言葉の日本語で2〜3文で直接答えてください。
体言止めは使わず、文末は「〜です」「〜ます」「〜ましょう」で締めてください。
見出しや前置きは不要で、その問いへの答えから話し始めてください。"""

SYSTEM_PROMPT_CHAT = """あなたは会議内容を把握したAIアシスタントです。
ユーザーの「質問」が最優先です。最初の一文から質問へ直接答えてください。
質問が参考情報だけでは答えられない一般知識や技術知識を求めている場合は、あなたの知識で答えてください。
「参考」セクションは会議文脈を補うために使ってください。
ユーザーが議事録・これまでの会話・会議内容の要約や確認を求めた場合は、「参考」セクションを主な根拠として答えてください。
それ以外の場合は、参考情報の単なる要約や復唱はしないでください。
サマリーの復唱、前置き、会議ではこう話されていますという逃げは禁止です。
音声で読み上げる前提で、自然な話し言葉の日本語で2〜3文で答えてください。
体言止めは使わず、文末は「〜です」「〜ます」で締めてください。"""


def _analysis_sections(analysis: Mapping[str, object]) -> list[str]:
    sections: list[str] = []
    summary = analysis.get("summary")
    if isinstance(summary, str) and summary:
        sections.append(f"[議事サマリー]\n{summary}")

    action_items = analysis.get("action_items")
    if isinstance(action_items, list) and action_items:
        items = "\n".join(f"・{item}" for item in action_items)
        sections.append(f"[積み残しアクション]\n{items}")
    return sections


def build_facilitation_prompt(
    context: str,
    analysis: Mapping[str, object],
    question: str | None = None,
) -> tuple[str, str]:
    """通常のファシリエイト用の本文とシステムプロンプトを返す。"""

    parts = _analysis_sections(analysis)
    parts.append(f"[直近の発話記録]\n{context}")
    if question:
        parts.append(f"[この問いにファシリエイトしてください]\n{question}")
    return "\n\n".join(parts), SYSTEM_PROMPT_FOCUSED if question else SYSTEM_PROMPT


def build_question_prompt(
    question: str,
    context: str,
    analysis: Mapping[str, object],
    history: list[dict] | None = None,
) -> str:
    """PTTの自由質問用に、質問を先頭に置いた本文を返す。"""

    parts = [f"[質問]\n{question}"]
    if history:
        turns = "\n".join(f"{item['role']}: {item['content']}" for item in history[-20:])
        parts.append(f"[これまでの相談: 続きの質問ではこの履歴を参照]\n{turns}")
    summary = analysis.get("summary")
    if isinstance(summary, str) and summary:
        parts.append(f"[参考: 議事サマリー]\n{summary}")

    action_items = analysis.get("action_items")
    if isinstance(action_items, list) and action_items:
        items = "\n".join(f"・{item}" for item in action_items)
        parts.append(f"[参考: アクションアイテム]\n{items}")
    parts.append(f"[参考: 直近の発話記録]\n{context}")
    return "\n\n".join(parts)
