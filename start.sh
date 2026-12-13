#!/bin/bash
set -e

cd "$(dirname "$0")"

# --agenda <file> を前後の引数から取り出し、残りをそのままアプリへ渡す
AGENDA_FILE=""
PASS_ARGS=()
while [[ $# -gt 0 ]]; do
    case "$1" in
        --agenda)
            AGENDA_FILE="$2"
            shift 2
            ;;
        *)
            PASS_ARGS+=("$1")
            shift
            ;;
    esac
done

echo "=== facilitator-ai 起動 ==="

# .env からSTTサーバーの接続先を取得（旧WHISPER_LIVE_*設定も読取）
read_env() {
    local val
    if [[ -n "${!1+x}" ]]; then
        printf '%s\n' "${!1}"
        return
    fi
    val=$(grep -E "^$1=" .env 2>/dev/null | head -n1 | cut -d= -f2-)
    val=${val%%#*}                          # インラインコメントを除去
    val=$(echo "$val" | tr -d '"' | xargs)  # 引用符と前後の空白を除去
    echo "$val"
}
read_env_compat() {
    local val
    val=$(read_env "$1")
    if [[ -z "$val" ]]; then val=$(read_env "$2"); fi
    echo "$val"
}
STT_HOST=$(read_env_compat STT_HOST WHISPER_LIVE_HOST); STT_HOST=${STT_HOST:-localhost}
STT_PORT=$(read_env_compat STT_PORT WHISPER_LIVE_PORT); STT_PORT=${STT_PORT:-9090}
STT_PATH=$(read_env_compat STT_PATH WHISPER_LIVE_PATH); STT_PATH=${STT_PATH:-}
STT_START_LOCAL=$(read_env STT_START_LOCAL); STT_START_LOCAL=${STT_START_LOCAL:-true}
VV_URL=$(read_env VOICEVOX_URL); VV_URL=${VV_URL:-http://localhost:50021}
VV_HEALTH_URL="${VV_URL%/}/speakers"
VV_START_LOCAL=$(read_env VOICEVOX_START_LOCAL); VV_START_LOCAL=${VV_START_LOCAL:-true}
VV_TLS_INSECURE=$(read_env VOICEVOX_TLS_INSECURE); VV_TLS_INSECURE=${VV_TLS_INSECURE:-false}
VV_CA_CERT=$(read_env VOICEVOX_CA_CERT); VV_CA_CERT=${VV_CA_CERT:-}

STT_IS_LOCAL=false
case "$STT_HOST" in
    localhost|127.0.0.1|0.0.0.0) STT_IS_LOCAL=true ;;
esac

VV_HOST=$(echo "$VV_URL" | sed -E 's#^[a-zA-Z][a-zA-Z0-9+.-]*://([^/:]+).*$#\1#')
VV_IS_LOCAL=false
case "$VV_HOST" in
    localhost|127.0.0.1|0.0.0.0) VV_IS_LOCAL=true ;;
esac

# TTS（VoiceVox）を使うか。false なら voicevox コンテナを起動せず待機もしない
TTS_ENABLED=$(read_env TTS_ENABLED); TTS_ENABLED=${TTS_ENABLED:-false}
TTS_ON=true
case "$(echo "$TTS_ENABLED" | tr '[:upper:]' '[:lower:]')" in
    0|false|no|off) TTS_ON=false ;;
esac

# 1. バックエンドサービスをDockerで起動
echo "[1/3] バックエンドサービスを起動中..."
SERVICES_TO_START=()
STT_MANAGED=false
if [ "$STT_IS_LOCAL" = true ] && [ "$STT_START_LOCAL" != false ]; then
    SERVICES_TO_START+=(reazonspeech-server)
    STT_MANAGED=true
else
    echo "  既存STT($STT_HOST:$STT_PORT$STT_PATH)を使用"
fi

if [ "$TTS_ON" = true ]; then
    if [ "$VV_IS_LOCAL" = true ]; then
        if [ "$VV_START_LOCAL" != false ]; then
            SERVICES_TO_START+=(voicevox-engine)
            VV_WAIT_LOCAL=true
        else
            echo "  既存VoiceVox($VV_URL)を使用"
            VV_WAIT_LOCAL=false
        fi
    else
        echo "  VoiceVoxはリモート($VV_URL)を使用"
        VV_WAIT_LOCAL=false
    fi
else
    echo "  TTS無効(TTS_ENABLED=false) → voicevoxは起動しない"
fi

if [ ${#SERVICES_TO_START[@]} -gt 0 ]; then
    docker compose up --wait --wait-timeout 1800 "${SERVICES_TO_START[@]}"
else
    echo "  ローカルDockerサービスなし"
fi

# 2. サービスのヘルスチェックを待機
echo "[2/3] サービスの準備を待機中..."

# HTTPエンドポイントの準備を待つ
wait_http() {
    local name=$1 url=$2 is_local=${3:-true} max=60 i=0
    local curl_args=(-sf)
    case "$(echo "$VV_TLS_INSECURE" | tr '[:upper:]' '[:lower:]')" in
        1|true|yes|on) curl_args+=(-k) ;;
    esac
    if [ -n "$VV_CA_CERT" ]; then
        curl_args+=(--cacert "$VV_CA_CERT")
    fi
    echo -n "  $name ..."
    while ! curl "${curl_args[@]}" "$url" > /dev/null 2>&1; do
        sleep 2
        i=$((i + 2))
        if [ $i -ge $max ]; then
            echo " タイムアウト"
            if [ "$is_local" = true ]; then
                echo "  ログ確認: docker compose logs $name"
            else
                echo "  TTSサーバでVoiceVoxが起動しているか確認してください: $url"
            fi
            exit 1
        fi
        echo -n "."
    done
    echo " 準備完了"
}

# TCPポートの疎通を待つ（STTのWebSocket接続先にはRESTを要求しない）
wait_tcp() {
    local name=$1 host=$2 port=$3 max=120 i=0
    echo -n "  $name ($host:$port) ..."
    while ! nc -z "$host" "$port" > /dev/null 2>&1; do
        sleep 2
        i=$((i + 2))
        if [ $i -ge $max ]; then
            echo " タイムアウト"
            echo "  STTサーバーとWebSocketポートの設定を確認してください"
            exit 1
        fi
        echo -n "."
    done
    echo " 準備完了"
}

if [ "$STT_MANAGED" = false ]; then
    wait_tcp "stt" "$STT_HOST" "$STT_PORT"
fi
if [ "$TTS_ON" = true ]; then
    wait_http "voicevox-engine" "$VV_HEALTH_URL" "$VV_WAIT_LOCAL"
else
    echo "  voicevox-engine ... スキップ (TTS_ENABLED=false)"
fi

# 3. メインアプリ起動（ネイティブ実行: マイク・キー入力・afplayが必要）
echo "[3/3] facilitator-ai を起動中..."
echo ""
echo "  このターミナルでトリガーキー（既定: Enter） : AIファシリテーション応答"
echo "  Ctrl+C                                      : 終了"
if [[ -n "$AGENDA_FILE" ]]; then
    echo "  アジェンダ: $AGENDA_FILE"
fi
echo ""

AGENDA_ARGS=()
if [[ -n "$AGENDA_FILE" ]]; then
    AGENDA_ARGS=(--agenda "$AGENDA_FILE")
fi
.venv/bin/python -m facilitator "${AGENDA_ARGS[@]}" "${PASS_ARGS[@]}"
