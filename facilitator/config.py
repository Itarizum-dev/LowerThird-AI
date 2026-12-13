"""設定管理"""

import os
from pathlib import Path
import sys
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[1]
SOURCE_CHECKOUT = (BASE_DIR / "pyproject.toml").is_file()
if sys.platform == "darwin":
    config_home = Path.home() / "Library" / "Application Support" / "LowerThird-AI"
    data_home = config_home / "data"
else:
    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "lowerthird-ai"
    data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "lowerthird-ai"

def _secret(name: str, default: str = "") -> str:
    """${name}_FILE が設定されていればファイルから読む（docker secrets互換）。
    無ければ ${name} 環境変数、それも無ければ default を返す。
    """
    file_path = os.getenv(f"{name}_FILE")
    if file_path:
        try:
            return Path(file_path).read_text().strip()
        except OSError as e:
            # file_path は誤ってキー本体が入っていることがあるので、値は出さない
            raise RuntimeError(
                f"{name}_FILE のファイルを読み込めません（{type(e).__name__}）。"
                f"{name}_FILE にはキーを書いたファイルのパスを指定してください。"
                f"キーを直接書く場合は {name} を使います。"
            ) from None
    return os.getenv(name, default)


env_files = [Path.cwd() / ".env", config_home / ".env"]
if SOURCE_CHECKOUT:
    env_files.append(BASE_DIR / ".env")
for env_file in env_files:
    if env_file.is_file():
        load_dotenv(env_file)
        break

default_data_dir = BASE_DIR / "data" if SOURCE_CHECKOUT else data_home
DATA_DIR = Path(os.environ.get("LOWERTHIRD_DATA_DIR") or default_data_dir).expanduser().resolve()
CHARACTER_DIR = (BASE_DIR if SOURCE_CHECKOUT else DATA_DIR) / "assets" / "character"

def _setting(name: str, legacy_name: str, default: str) -> str:
    return os.getenv(name, os.getenv(legacy_name, default))


# OpenAI互換LLM API設定
LLM_API_BASE = _setting("LLM_API_BASE", "QWEN_API_BASE", "http://127.0.0.1:8080/v1")
LLM_API_KEY = (_secret("LLM_API_KEY") if "LLM_API_KEY" in os.environ or "LLM_API_KEY_FILE" in os.environ
               else _secret("QWEN_API_KEY"))
LLM_MODEL = _setting("LLM_MODEL", "QWEN_MODEL", "")
# 音声読み上げ用の応答は4〜5文で十分なので生成トークン数を絞る（旧2048→大幅短縮）
MAX_SPOKEN_TOKENS = int(os.getenv("MAX_SPOKEN_TOKENS", "300"))
# LLMリクエストのタイムアウト秒（ストリーミング中のストール検知）
LLM_READ_TIMEOUT = float(_setting("LLM_READ_TIMEOUT", "QWEN_READ_TIMEOUT", "60"))

# 確定発話の翻訳設定（OpenAI互換API）。ベースURLを設定した場合のみ有効。
TRANSLATION_API_BASE = os.getenv("TRANSLATION_API_BASE", "")
TRANSLATION_API_KEY = os.getenv("TRANSLATION_API_KEY", "")
TRANSLATION_MODEL = os.getenv("TRANSLATION_MODEL", "")
TRANSLATION_TARGET_LANGUAGE = os.getenv("TRANSLATION_TARGET_LANGUAGE", "English")

# TLS settings use generic names with backward-compatible Qwen aliases.
LLM_TLS_INSECURE = _setting("LLM_TLS_INSECURE", "QWEN_TLS_INSECURE", "false").strip().lower() in ("1", "true", "yes", "on")
LLM_CA_CERT = _setting("LLM_CA_CERT", "QWEN_CA_CERT", "")
QWEN_API_BASE = LLM_API_BASE
QWEN_API_KEY = LLM_API_KEY
QWEN_MODEL = LLM_MODEL
QWEN_READ_TIMEOUT = LLM_READ_TIMEOUT
QWEN_TLS_INSECURE = LLM_TLS_INSECURE
QWEN_CA_CERT = LLM_CA_CERT

# Display translation is separate from the transcript translation sidecar.
TRANSLATE_ENABLED = os.getenv("TRANSLATE_ENABLED", "false").strip().lower() in ("1", "true", "yes", "on")
TRANSLATE_API_BASE = os.getenv("TRANSLATE_API_BASE") or LLM_API_BASE
TRANSLATE_API_KEY = _secret("TRANSLATE_API_KEY") or LLM_API_KEY
TRANSLATE_MODEL = os.getenv("TRANSLATE_MODEL", "google/translategemma-4b")


def _as_bool(val: str) -> bool:
    return val.strip().lower() in ("1", "true", "yes", "on")


# VoiceVox設定
VOICEVOX_URL = os.getenv("VOICEVOX_URL", "http://localhost:50021")
VOICEVOX_SPEAKER = int(os.getenv("VOICEVOX_SPEAKER", "1"))
VOICEVOX_SPEED = float(os.getenv("VOICEVOX_SPEED", "1.0"))
VOICEVOX_TLS_INSECURE = _as_bool(os.getenv("VOICEVOX_TLS_INSECURE", "false"))
VOICEVOX_CA_CERT = os.getenv("VOICEVOX_CA_CERT", "")

# トリガーキー設定（ターミナルで押すとAIが司会に割り込む）
# "enter" / "space" / "tab" もしくは任意の1文字（例: "f"）
TRIGGER_KEY = os.getenv("TRIGGER_KEY", "enter")


# TTS（VoiceVox読み上げ）の有効/無効。
# false なら音声なしで動作する（AI応答はUIにテキスト表示、タイムキーパーはトースト/残り時間のみ）。
# VoiceVoxをまだ用意していない、またはサーバ側へ移設中の期間はこれを false にする。
TTS_ENABLED = _as_bool(os.getenv("TTS_ENABLED", "false"))


# STTサーバー設定（WhisperLive互換WebSocket）
STT_HOST = _setting("STT_HOST", "WHISPER_LIVE_HOST", "localhost")
STT_PORT = int(_setting("STT_PORT", "WHISPER_LIVE_PORT", "9090"))
STT_PATH = _setting("STT_PATH", "WHISPER_LIVE_PATH", "")
STT_LANGUAGE = _setting("STT_LANGUAGE", "WHISPER_LIVE_LANGUAGE", "ja")
STT_MODEL = _setting("STT_MODEL", "WHISPER_MODEL", "large-v3-turbo")
STT_TLS = _as_bool(_setting("STT_TLS", "WHISPER_LIVE_TLS", "false"))
STT_TLS_INSECURE = _as_bool(_setting("STT_TLS_INSECURE", "WHISPER_LIVE_TLS_INSECURE", "false"))
STT_CA_CERT = _setting("STT_CA_CERT", "WHISPER_LIVE_CA_CERT", "")
STT_BASIC_AUTH = _setting("STT_BASIC_AUTH", "WHISPER_LIVE_BASIC_AUTH", "")
STT_PING_INTERVAL = float(_setting("STT_PING_INTERVAL", "WHISPER_LIVE_PING_INTERVAL", "20"))
STT_PING_TIMEOUT = float(_setting("STT_PING_TIMEOUT", "WHISPER_LIVE_PING_TIMEOUT", "10"))
STT_RECONNECT_INTERVAL = float(_setting("STT_RECONNECT_INTERVAL", "WHISPER_LIVE_RECONNECT_INTERVAL", "5"))
STT_RECONNECT_TIMEOUT = float(_setting("STT_RECONNECT_TIMEOUT", "WHISPER_LIVE_RECONNECT_TIMEOUT", "60"))

# 録音設定
SAMPLE_RATE = int(os.getenv("SAMPLE_RATE", "16000"))
AUDIO_SEND_INTERVAL = float(os.getenv("AUDIO_SEND_INTERVAL", "0.5"))  # 秒ごとに音声送信

# マイク側で発話の終了を検出してからSTTへ送信する。
VAD_ENABLED = _as_bool(os.getenv("VAD_ENABLED", "true"))
VAD_THRESHOLD = float(os.getenv("VAD_THRESHOLD", "0.5"))
VAD_SILENCE_MS = int(os.getenv("VAD_SILENCE_MS", "800"))
VAD_PRE_ROLL_MS = int(os.getenv("VAD_PRE_ROLL_MS", "300"))
VAD_MAX_SPEECH_SECONDS = float(os.getenv("VAD_MAX_SPEECH_SECONDS", "15"))
STT_UTTERANCE_TIMEOUT = float(os.getenv("STT_UTTERANCE_TIMEOUT", "90"))

# LLM応答用コンテキスト行数
SESSION_CONTEXT_LINES = int(os.getenv("SESSION_CONTEXT_LINES", "50"))

# 配信枠オーバーレイUI（GUI）設定
# OVERLAY_ENABLED=false で `python -m facilitator` をヘッドレス（ターミナルのみ）にする
OVERLAY_ENABLED = _as_bool(os.getenv("OVERLAY_ENABLED", "true"))
# オーバーレイを表示するディスプレイ番号（0=プライマリ）。起動後はUIのボタンで切替可能
OVERLAY_SCREEN = int(os.getenv("OVERLAY_SCREEN", "0"))
# true なら blur/影/常時アニメーションを抑え、QtWebEngine/WindowServer の負荷を下げる
OVERLAY_LIGHT_MODE = _as_bool(os.getenv("OVERLAY_LIGHT_MODE", "false"))
LOWER_THIRD_DISPLAY_SECONDS = max(1.0, float(os.getenv("LOWER_THIRD_DISPLAY_SECONDS", "20")))

# バックグラウンド解析（下バーのサマリー/アクション用）
# 一定間隔で発話記録をLLMに渡し JSON で要点を返させる。発話中はスキップ。
# 自動要約・論点整理・終了時サマリー保存。無効でもペルソナ用の背景要約は生成する。
AUTO_SUMMARY_ENABLED = _as_bool(os.getenv("AUTO_SUMMARY_ENABLED", "false"))
ANALYSIS_ENABLED = _as_bool(os.getenv("ANALYSIS_ENABLED", "true"))
ANALYSIS_INTERVAL = float(os.getenv("ANALYSIS_INTERVAL", "30"))      # 解析間隔（秒）
ANALYSIS_MIN_NEW_LINES = int(os.getenv("ANALYSIS_MIN_NEW_LINES", "3"))  # 前回からの新規発話がこの行数以上で解析
ANALYSIS_MAX_TOKENS = int(os.getenv("ANALYSIS_MAX_TOKENS", "512"))   # 解析応答の最大トークン
TOPIC_EXTRACT_INTERVAL = float(os.getenv("TOPIC_EXTRACT_INTERVAL", "60"))  # トピック抽出間隔（秒）

# 「まとめ」ボタンで会議全文から3件にまとめる依頼文。空なら話題・決定・未解決の汎用まとめ。
SUMMARY_PROMPT = os.getenv("SUMMARY_PROMPT", "")

# 立場の異なる5人のAI（推進/慎重/中立/奇抜/天才肌）の吹き出し
PERSONA_ENABLED = _as_bool(os.getenv("PERSONA_ENABLED", "true"))
PERSONA_INTERVAL = float(os.getenv("PERSONA_INTERVAL", "90"))        # 5人の意見の更新間隔（秒）
PERSONA_FIRST_DELAY = float(os.getenv("PERSONA_FIRST_DELAY", "15"))  # 初回だけ早く喋らせるまでの秒数
PERSONA_MIN_NEW_LINES = int(os.getenv("PERSONA_MIN_NEW_LINES", "4"))  # 前回からの新規発話行数のしきい値
PERSONA_MAX_TOKENS = int(os.getenv("PERSONA_MAX_TOKENS", "1024"))    # 5人分のJSON応答の最大トークン
# 立場の異なるAIの名簿を .env で上書きする場合に使う（未設定/空なら既定の5人）。
# 書式は personas.py の parse_roster_env() を参照。
PERSONA_ROSTER = os.getenv("PERSONA_ROSTER", "")

# 沈黙検知による進行提案
# SILENCE_TRIGGER_SECONDS 秒間、新規発話が無い場合に facilitation_moves の提案を短く出す。
SILENCE_TRIGGER_ENABLED = _as_bool(os.getenv("SILENCE_TRIGGER_ENABLED", "true"))
SILENCE_TRIGGER_SECONDS = float(os.getenv("SILENCE_TRIGGER_SECONDS", "60"))

# TTS送信単位: 1=1文ずつ(低遅延), 0=全文まとめて(イントネーション重視), N=N文ごと
TTS_BATCH_SIZE = int(os.getenv("TTS_BATCH_SIZE", "1"))

# プッシュトーク質問: ボタンを離してからSTT確定テキストを待つ時間。
# リモートSTTや重いモデルでは確定まで数秒以上かかるため、短すぎると質問未認識になる。
PTT_WAIT_SECONDS = float(os.getenv("PTT_WAIT_SECONDS", "15"))
PTT_PRE_ROLL_MS = int(os.getenv("PTT_PRE_ROLL_MS", "300"))
PTT_STABLE_SECONDS = float(os.getenv("PTT_STABLE_SECONDS", "1.0"))
PTT_STT_IDLE_TIMEOUT = float(os.getenv("PTT_STT_IDLE_TIMEOUT", "180"))

# アジェンダファイル（--agenda フラグで上書き可）
AGENDA_FILE = os.getenv("AGENDA_FILE", "")

# ============================================================
# タイムキーパー / 能動的な音声司会
# 「気配りタイムキーパー」: 視覚表示は常時、音声は "間合い" を待って越え目だけ。
# ============================================================
TIMEKEEPER_ENABLED = _as_bool(os.getenv("TIMEKEEPER_ENABLED", "true"))
# 能動音声の積極度（実行時に⚙パネルからも切替可）
#   "silent"   = 自動応答なし（手動トリガーのみ）
#   "quiet"    = 控えめ・視覚優先（会議節目と大幅超過だけ音声）
#   "balanced" = バランス（推奨。議題の締め予告も間合いを待って音声）
#   "active"   = しっかり司会（超過が続けば必ず一度「次へ」と促す）
PROACTIVE_LEVEL = os.getenv("PROACTIVE_LEVEL", "balanced").strip().lower()
# 会議全体の予定時間（分）。0 なら各議題 (N分) の合計を全体時間とみなす。
# (N分) の無い議題は「全体 − 明示分」を均等割りで配分する（両対応）。
MEETING_TOTAL_MIN = float(os.getenv("MEETING_TOTAL_MIN", "0"))
# 議題の締め予告を出すリード秒（残りがこの秒数を切ったら）
TIMEKEEPER_ITEM_WARN_SEC = float(os.getenv("TIMEKEEPER_ITEM_WARN_SEC", "120"))
# 会議全体の締め予告を出すリード秒
TIMEKEEPER_MEETING_WARN_SEC = float(os.getenv("TIMEKEEPER_MEETING_WARN_SEC", "300"))
# 「大幅超過」とみなす比率と最小秒（超過ナッジの対象になる閾値）
TIMEKEEPER_OVERRUN_RATIO = float(os.getenv("TIMEKEEPER_OVERRUN_RATIO", "0.25"))
TIMEKEEPER_OVERRUN_MIN_SEC = float(os.getenv("TIMEKEEPER_OVERRUN_MIN_SEC", "120"))
# タイムキーパーの監視間隔（秒）
TIMEKEEPER_TICK_SEC = float(os.getenv("TIMEKEEPER_TICK_SEC", "5"))
# 能動音声の間合い・予算（ターンテイキング）
PROACTIVE_GAP_SEC = float(os.getenv("PROACTIVE_GAP_SEC", "3"))          # この秒数、人の発話が無ければ「間合い」
PROACTIVE_COOLDOWN_SEC = float(os.getenv("PROACTIVE_COOLDOWN_SEC", "90"))  # 能動音声の最短間隔（全体で共有）
PROACTIVE_MAX_HOLD_SEC = float(os.getenv("PROACTIVE_MAX_HOLD_SEC", "25"))  # 緊急時、間合いが無くても待つ上限

SESSIONS_DIR = DATA_DIR / "sessions"
SUMMARY_DIR = DATA_DIR / "summary"
