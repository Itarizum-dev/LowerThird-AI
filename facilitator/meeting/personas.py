"""複数の「立場の違うAI」が、同じ議論に多角的な一言をぶつけるモジュール。

性格・立場を固定した複数キャラの意見を1回のLLM呼び出しでまとめて生成する。
UI依存を持たないのでヘッドレス実行からも安全にimportできる。

名簿は .env の PERSONA_ROSTER で上書きできる（未設定なら _DEFAULT_PERSONAS を使う）。
"""

import json
import logging
import re

from .. import config

logger = logging.getLogger(__name__)

# id はLLM出力のキー、name/emoji は吹き出しの見た目、stance はプロンプトの人格指示。
_DEFAULT_PERSONAS: list[dict] = [
    {
        "id": "affirmative",
        "name": "推進派",
        "emoji": "🔥",
        "stance": "肯定派。案の良い所と勢いを見つけ、前に進める後押しをする。楽観的で熱い。",
    },
    {
        "id": "skeptic",
        "name": "慎重派",
        "emoji": "🧊",
        "stance": "否定派。リスク・抜け漏れ・コストを具体的に指摘する。冷静で辛口だが人格は攻撃しない。",
    },
    {
        "id": "neutral",
        "name": "中立派",
        "emoji": "⚖️",
        "stance": "中立派。両論を整理し、事実と論点の対立軸を1行で言い切る。淡々としている。",
    },
    {
        "id": "wild",
        "name": "奇抜派",
        "emoji": "🎲",
        "stance": "奇抜派。前提をひっくり返す突飛な代案を出す。多少ふざけてよいが議題には関係させる。",
    },
    {
        "id": "genius",
        "name": "天才肌",
        "emoji": "🧠",
        "stance": "天才肌。話を一段抽象化し、本当に効く論点や構造をずばり言い当てる。短く鋭い。",
    },
]


def parse_roster_env(raw: str, default: list[dict] | None = None) -> list[dict]:
    """PERSONA_ROSTER の生文字列を名簿にパースする。

    書式: "id|name|emoji|stance" をエントリ内の区切りに使い、エントリ同士は ";" で区切る。
    未設定/空、または有効なエントリが1件も無い場合は default（省略時 _DEFAULT_PERSONAS）を返す。
    """
    if default is None:
        default = _DEFAULT_PERSONAS
    if not raw or not raw.strip():
        return default

    personas: list[dict] = []
    seen_ids: set[str] = set()
    for chunk in raw.split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        fields = chunk.split("|", 3)
        if len(fields) < 4:
            logger.warning("[Personas] PERSONA_ROSTER のエントリを解釈できません: %s", chunk)
            continue
        pid, name, emoji, stance = (f.strip() for f in fields)
        if not pid or not name or not stance:
            logger.warning("[Personas] PERSONA_ROSTER のエントリに必須項目が欠けています: %s", chunk)
            continue
        pid = pid.lower()
        if pid in seen_ids:
            logger.warning("[Personas] PERSONA_ROSTER に重複したidがあります: %s", pid)
            continue
        seen_ids.add(pid)
        personas.append({"id": pid, "name": name, "emoji": emoji or "💬", "stance": stance})

    return personas or default


PERSONAS: list[dict] = parse_roster_env(config.PERSONA_ROSTER)

PERSONA_BY_ID = {p["id"]: p for p in PERSONAS}


def build_system_prompt(personas: list[dict]) -> str:
    """名簿の人数に応じた吹き出し生成用システムプロンプトを組み立てる。"""
    n = len(personas)
    roster_text = "\n".join(f'- {p["id"]}（{p["name"]}）: {p["stance"]}' for p in personas)
    example_ids = [p["id"] for p in personas[:2]] or ["affirmative", "skeptic"]
    example = ", ".join(f'{{"id": "{pid}", "text": "..."}}' for pid in example_ids)
    return f"""あなたは、性格の異なる{n}人の会議参加者を同時に演じるAIです。
直近の発話記録を読み、{n}人それぞれの立場から一言ずつコメントし、JSONオブジェクトだけを出力してください。

{n}人の立場:
{roster_text}

ルール:
- {n}人全員分を必ず出す。id は上の英字idをそのまま使う
- text は1文、原則40字以内。やさしい日本語の話し言葉
- {n}人の意見は必ず互いに異なる角度にする。同じことを言い換えただけの重複は禁止
- 発話記録に根拠のある内容だけを扱う。事実・数値・決定を捏造しない
- 要約とアジェンダは背景情報とし、直近の発話を優先する。アジェンダの項目だけで議論や決定があったと推測しない
- 発話記録はSTTの聞き間違いや誤字脱字を含み得る。文字の正誤や聞き取れなかった語を話題にせず、会議の内容にコメントする
- 特定の人を攻撃しない。批判は案や前提に対して行う
- まだ議論の中身がほとんど無い場合は {{"opinions": []}} を返す

出力フォーマット（前後に文章・説明・コードフェンスを付けない）:
{{"opinions": [{example}]}}"""


PERSONA_SYSTEM_PROMPT = build_system_prompt(PERSONAS)

_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)
# thinking系モデル（Qwen3等）が本文の前に吐く思考ブロックを落とす
_THINK = re.compile(r"<think>.*?</think>\s*", re.DOTALL | re.IGNORECASE)


def roster() -> list[dict]:
    """まだ意見が無い段階でも名簿の全員が「居る」ことを示すための空の名簿。

    text が空の要素はUI側で「…考え中」として描画される。
    """
    return [
        {"id": p["id"], "name": p["name"], "emoji": p["emoji"], "text": ""}
        for p in PERSONAS
    ]


def make_persona_prompt(prev: list[dict], transcript: str, summary: str = "", agenda: str = "") -> str:
    """前回の名簿の発言と最新の発話記録からユーザープロンプトを組み立てる。"""
    if prev:
        prev_json = json.dumps(
            {"opinions": [{"id": p["id"], "text": p["text"]} for p in prev]},
            ensure_ascii=False,
        )
    else:
        prev_json = "{}"
    background = (f"【これまでの要約】:\n{summary}\n\n" if summary else "")
    background += f"{agenda}\n\n" if agenda else ""
    return (
        f"【前回の名簿の発言】:\n{prev_json}\n\n"
        f"{background}"
        f"【直近の発話記録】:\n{transcript}\n\n"
        "前回と同じ文言の繰り返しは避け、いまの議論に合わせて更新してください。"
    )


def parse_personas(text: str) -> list[dict]:
    """LLM応答から名簿のコメントを取り出す。

    壊れたJSON・キー欠損・フェンス付き・未知のidを許容し、
    PERSONAS の並び順で {id, name, emoji, text} のリストを返す。
    """
    if not text or not text.strip():
        return []

    cleaned = _FENCE.sub("", _THINK.sub("", text).strip())
    obj = None
    try:
        obj = json.loads(cleaned)
    except (json.JSONDecodeError, ValueError):
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start != -1 and end > start:
            try:
                obj = json.loads(cleaned[start : end + 1])
            except (json.JSONDecodeError, ValueError):
                obj = None

    if not isinstance(obj, dict):
        logger.warning("[Personas] JSONとして解釈できませんでした: %s", text[:120])
        return []

    raw = obj.get("opinions", [])
    if not isinstance(raw, list):
        return []

    by_id: dict[str, str] = {}
    for item in raw:
        if not isinstance(item, dict):
            continue
        pid = str(item.get("id", "")).strip().lower()
        body = item.get("text", "")
        body = body.strip() if isinstance(body, str) else str(body).strip()
        if pid not in PERSONA_BY_ID or not body or pid in by_id:
            continue
        by_id[pid] = body

    return [
        {
            "id": p["id"],
            "name": p["name"],
            "emoji": p["emoji"],
            "text": by_id[p["id"]],
        }
        for p in PERSONAS
        if p["id"] in by_id
    ]
