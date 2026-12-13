"""会議の発話記録から「要点」を構造化抽出する補助モジュール。

下バーの「進行サマリー / アクションアイテム / 進行提案」を1回の
LLM呼び出し(JSON)にまとめて生成する。Qt等のUI依存を持たないので、
ヘッドレス実行(app.py)からも安全にimportできる。
"""

import json
import logging
import re
import time

from ..config import ANALYSIS_MAX_TOKENS, PERSONA_MAX_TOKENS, TOPIC_EXTRACT_INTERVAL
from .personas import PERSONA_SYSTEM_PROMPT, make_persona_prompt, parse_personas

logger = logging.getLogger(__name__)


# 初回（前回状態が空）でも使える。ステートフル更新が主目的。
ANALYSIS_SYSTEM_PROMPT = """あなたは会議のファシリテーション補助AIです。
【前回の分析結果】と【直近の発話記録】を参照して、現在の状態を更新し、JSONオブジェクトだけを出力してください。

更新ルール:
- summary: 会議全体の進行状況を常に最新の状態に更新する（2〜3文）
- action_items: 前回から引き継ぐ未解決の項目を保持し、新たに決まった項目を追加する。発話の中で明示的に「完了」「解決」「対応済み」とされた場合のみ除外する
- facilitation_moves: 会議を円滑に進めるための短い進行提案。質問ではなく「〜しましょう。」の提案文にする

facilitation_moves のルール:
- 会議が自然に進んでいる時は [] にする。毎回無理に出さない
- 最大2件。優先度が高い順に並べる
- type は focus / transition / close_topic / clarify_action / record_decision / timebox のいずれか
- priority は high / medium / low のいずれか
- high は、担当・期限・結論の欠落、決定候補の出現、議題逸脱、時間切迫、同じ論点の停滞など、会議を止めている進行上の問題に出す
- medium は、論点整理や次工程への軽い誘導に限る
- low は通常は出さず、表示メモ程度の弱い提案だけに使う
- phrase は1文、50字程度。疑問符「?」「？」や「〜ましょうか。」は禁止
- phrase は「質問」ではなく、「論点を絞りましょう」「担当と期限を確定しましょう」「次の議題に進みましょう」のような進行提案にする
- action_items に担当または期限が曖昧な項目がある場合は、clarify_action の high を優先して出す
- 方針や決定らしい発話が出た場合は、record_decision の medium 以上を出す

出力フォーマット（前後に文章・説明・コードフェンスを付けない）:
{"summary": "...", "action_items": ["...", ...], "facilitation_moves": [{"type": "focus", "priority": "high", "reason": "...", "phrase": "...しましょう。"}]}
該当が無い項目は空文字 "" または空配列 [] にしてください。憶測で埋めないこと。"""

SUMMARY_SYSTEM_PROMPT = """会議の直近の発話と前回の要約から、コメントの背景に使う要約を更新してください。
アジェンダがある場合は現在の話題を理解する参考にし、議論していない項目を決定済みとして扱わないでください。
summary は会議の進行と確定したこと・未決のことを2〜3文で簡潔にまとめてください。発話にない事実を補わないでください。
日本語のJSONオブジェクトだけを出力してください: {"summary":"..."}"""

AGENDA_TRACK_SYSTEM_PROMPT = """アジェンダと発話記録を見て、現在議論しているアジェンダ項目と、その項目に関して出た重要な論点を特定してください。
JSONオブジェクトだけを出力してください（前後に文章・コードフェンスを付けない）。

出力フォーマット:
{"current_item": "アジェンダ項目のテキスト（一字一句そのまま）", "notes": ["論点1", "論点2"]}

ルール:
- current_item はアジェンダに存在するテキストをそのまま使う
- アジェンダのどの項目にも該当しない内容（雑談・脱線・割り込み議題など）は current_item を "その他" とする
- 発話がほぼなく判断自体できない場合のみ空文字にする
- notes は直近の発話から読み取れる論点・決定事項・懸念点を簡潔な箇条書きで（最大5件）
- notes が無い場合は空配列 []"""

# ```json ... ``` のフェンスを剥がす
_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


def _empty() -> dict:
    return {"summary": "", "action_items": [], "facilitation_moves": []}


def _parse_json_object(text: str) -> dict | None:
    cleaned = _FENCE.sub("", text.strip())
    try:
        obj = json.loads(cleaned)
    except ValueError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start == -1 or end <= start:
            return None
        try:
            obj = json.loads(cleaned[start:end + 1])
        except ValueError:
            return None
    return obj if isinstance(obj, dict) else None


def _coerce_list(value) -> list[str]:
    """文字列/リスト/その他を、空でない文字列のリストに正規化する。"""
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


_MOVE_PRIORITIES = {"high", "medium", "low"}
_MOVE_TYPES = {
    "focus",
    "transition",
    "close_topic",
    "clarify_action",
    "record_decision",
    "timebox",
}


def _coerce_moves(value) -> list[dict]:
    """LLM出力の進行提案を、音声化に使える最小構造へ正規化する。"""
    if not isinstance(value, list):
        return []
    moves = []
    for raw in value:
        if not isinstance(raw, dict):
            continue
        phrase = str(raw.get("phrase", "")).strip()
        priority = str(raw.get("priority", "")).strip().lower()
        if not phrase or _looks_like_question(phrase) or priority not in _MOVE_PRIORITIES:
            continue
        move_type = str(raw.get("type", "")).strip().lower()
        if move_type not in _MOVE_TYPES:
            move_type = "focus"
        reason = raw.get("reason", "")
        moves.append(
            {
                "type": move_type,
                "priority": priority,
                "reason": reason.strip() if isinstance(reason, str) else str(reason).strip(),
                "phrase": phrase,
            }
        )
    return moves


def _looks_like_question(text: str) -> bool:
    """自動音声介入に載せない疑問形の簡易判定。"""
    stripped = text.strip()
    return "?" in stripped or "？" in stripped or stripped.endswith("か。")


def make_analysis_prompt(prev: dict, transcript: str, agenda: str = "") -> str:
    """前回の状態と最新発話記録からLLMへ渡すユーザープロンプトを組み立てる。"""
    prev_json = json.dumps(prev, ensure_ascii=False, indent=2)
    agenda_section = f"\n\n{agenda}" if agenda else ""
    return f"【前回の分析結果】:\n{prev_json}{agenda_section}\n\n【直近の発話記録】:\n{transcript}"


def make_agenda_track_prompt(agenda_text: str, transcript: str) -> str:
    """アジェンダ現在地推定専用のユーザープロンプトを組み立てる。"""
    return f"{agenda_text}\n\n【直近の発話記録】:\n{transcript}"


def parse_agenda_track(text: str) -> dict:
    """アジェンダ追跡LLMの応答 {current_item, notes} をパースする。"""
    empty = {"current_item": "", "notes": []}
    if not text or not text.strip():
        return empty
    obj = _parse_json_object(text)
    if obj is None:
        # フォールバック: JSONでなければ1行テキストを current_item として扱う
        line = text.strip().splitlines()[0].strip()
        return {"current_item": line, "notes": []} if line else empty
    current = obj.get("current_item", "")
    notes = _coerce_list(obj.get("notes", []))
    return {"current_item": current.strip() if isinstance(current, str) else "", "notes": notes}


def parse_analysis(text: str) -> dict:
    """LLMの応答テキストから分析状態を取り出す。

    壊れたJSONやキー欠損、フェンス付き出力でも落ちずに既定の空構造へフォールバックする。
    """
    if not text or not text.strip():
        return _empty()

    obj = _parse_json_object(text)
    if obj is None:
        logger.warning("[Analysis] JSONとして解釈できませんでした: %s", text[:120])
        return _empty()

    result = _empty()
    summary = obj.get("summary", "")
    result["summary"] = summary.strip() if isinstance(summary, str) else str(summary)
    result["action_items"] = _coerce_list(obj.get("action_items"))
    result["facilitation_moves"] = _coerce_moves(obj.get("facilitation_moves"))
    if not result["facilitation_moves"]:
        result["facilitation_moves"] = infer_facilitation_moves(result)
    return result


def infer_facilitation_moves(data: dict) -> list[dict]:
    """LLMが進行提案を返さない場合の最小フォールバック。

    会議を止めないため、アクション候補が出ているのに担当/期限が構造化されて
    いない状況だけを補う。詳細な判断はLLMの facilitation_moves を優先する。
    """
    actions = _coerce_list(data.get("action_items"))
    actions = [a for a in actions if len(a) >= 6]
    if not actions:
        return []
    joined = " / ".join(actions)
    has_owner = any(token in joined for token in ("担当", "さん", "氏", "自分", "私", "僕"))
    has_due = any(token in joined for token in ("今日", "明日", "来週", "今週", "期限", "まで", "水曜", "木曜", "金曜"))
    if has_owner and has_due:
        return []
    return [
        {
            "type": "clarify_action",
            "priority": "high",
            "reason": "アクション候補の担当または期限が未確定",
            "phrase": "アクション候補が出ています。担当と期限を確定する流れに移りましょう。",
        }
    ]


TOPIC_EXTRACT_SYSTEM_PROMPT = """アジェンダが設定されていない会議の発話記録を受け取り、議論されたトピックとその論点をJSON形式で整理してください。
【前回の抽出結果】がある場合は、それを土台に更新してください。
JSONオブジェクトだけを出力してください（前後に文章・コードフェンスを付けない）。

出力フォーマット:
{"topics": [{"text": "トピック名（簡潔に10字以内）", "notes": ["論点1", "論点2"]}]}

ルール:
- topics は最大5件に収める。意味が近いトピックは積極的に統合して一つにまとめる
- 各 notes は直近の発話から読み取れる論点・決定事項・懸念点（最大4件）
- 発話が少なく判断できない場合は {"topics": []}"""


def make_topic_extract_prompt(prev_topics: list[dict], transcript: str) -> str:
    """トピック抽出専用のユーザープロンプトを組み立てる。"""
    if prev_topics:
        prev_json = json.dumps({"topics": prev_topics}, ensure_ascii=False, indent=2)
    else:
        prev_json = "{}"
    return f"【前回の抽出結果】:\n{prev_json}\n\n【直近の発話記録】:\n{transcript}"


def parse_topics(text: str) -> dict:
    """トピック抽出LLMの応答 {"topics": [...]} をパースする。

    壊れたJSON・キー欠損・フェンス付き全て許容。
    フォールバック: {"topics": []}
    """
    empty = {"topics": []}
    if not text or not text.strip():
        return empty
    obj = _parse_json_object(text)
    if obj is None:
        return empty
    raw_topics = obj.get("topics", [])
    if not isinstance(raw_topics, list):
        return empty
    topics = []
    for t in raw_topics:
        if not isinstance(t, dict):
            continue
        text_val = t.get("text", "")
        if not isinstance(text_val, str):
            text_val = str(text_val)
        text_val = text_val.strip()
        if not text_val:
            continue
        notes = _coerce_list(t.get("notes", []))
        topics.append({"text": text_val, "notes": notes})
    return {"topics": topics}


class MeetingAnalysis:
    """会議解析の前回状態と、表示・コメントに使う更新結果を管理する。"""

    def __init__(self, llm, agenda, *, auto_summary: bool, personas_enabled: bool):
        self._llm = llm
        self._agenda = agenda
        self._auto_summary = auto_summary
        self._personas_enabled = personas_enabled
        self.analysis = _empty()
        self.personas: list[dict] = []
        self.agenda_notes: dict[str, list[str]] = {}
        self.topics: list[dict] = []
        self._background_summary = ""
        self._last_topic_extract_at = 0.0

    def update(self, context: str) -> dict:
        if self._auto_summary:
            previous = self.analysis
            system = ANALYSIS_SYSTEM_PROMPT
            agenda = ""
        elif self._personas_enabled:
            previous = {"summary": self._background_summary}
            system = SUMMARY_SYSTEM_PROMPT
            agenda = self._agenda.format_for_prompt()
        else:
            return self.analysis
        raw = self._llm.complete(
            prompt=make_analysis_prompt(previous, context, agenda=agenda),
            system_prompt=system, max_tokens=ANALYSIS_MAX_TOKENS,
            temperature=0.3, json_mode=True,
        )
        data = parse_analysis(raw)
        if not self._auto_summary:
            self._background_summary = data["summary"]
            data.update(summary="", action_items=[], facilitation_moves=[])
        self.analysis = data
        return data

    def update_personas(self, context: str) -> list[dict]:
        raw = self._llm.complete(
            prompt=make_persona_prompt(
                self.personas, context,
                summary=self.analysis.get("summary") or self._background_summary,
                agenda=self._agenda.format_for_prompt(),
            ),
            system_prompt=PERSONA_SYSTEM_PROMPT, max_tokens=PERSONA_MAX_TOKENS,
            temperature=0.5, json_mode=True,
        )
        opinions = parse_personas(raw)
        if opinions:
            self.personas = opinions
        else:
            logger.warning("[Personas] 意見を取り出せませんでした: %s", raw[:160])
        return opinions

    def track_agenda(self, agenda_text: str, context: str) -> tuple[str, list[str]]:
        raw = self._llm.complete(
            prompt=make_agenda_track_prompt(agenda_text, context),
            system_prompt=AGENDA_TRACK_SYSTEM_PROMPT,
            max_tokens=200, temperature=0.0,
        )
        track = parse_agenda_track(raw)
        resolved = self._agenda.resolve_item(track["current_item"])
        notes = track["notes"]
        if resolved:
            if notes:
                self.agenda_notes[resolved] = notes
            return resolved, notes
        if track["current_item"] == "その他" and notes:
            merged = list(dict.fromkeys(self.agenda_notes.get("その他", []) + notes))[:10]
            self.agenda_notes["その他"] = merged
            return "その他", merged
        return "", []

    def extract_topics(self, context: str, now: float) -> list[dict] | None:
        if now - self._last_topic_extract_at < TOPIC_EXTRACT_INTERVAL:
            return None
        raw = self._llm.complete(
            prompt=make_topic_extract_prompt(self.topics, context),
            system_prompt=TOPIC_EXTRACT_SYSTEM_PROMPT,
            max_tokens=400, temperature=0.3,
        )
        self.topics = parse_topics(raw)["topics"]
        self._last_topic_extract_at = time.time()
        return self.topics
