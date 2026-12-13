#!/bin/bash
# 初回セットアップ（依存インストール ＋ .env 用意）を1コマンドで行う。
# uv があれば uv.lock に従って厳密に再現、無ければ pip で requirements.txt を使う。
set -e

cd "$(dirname "$0")"
echo "=== facilitator-ai セットアップ ==="

# 1. 依存インストール
if command -v uv >/dev/null 2>&1; then
    echo "[1/2] uv sync（uv.lock に従って .venv を再現）..."
    uv sync
else
    echo "[1/2] uv が見つからないため pip で requirements.txt をインストール..."
    if [ ! -d .venv ]; then
        python3 -m venv .venv
    fi
    .venv/bin/python -m pip install --upgrade pip >/dev/null
    .venv/bin/python -m pip install -r requirements.txt
fi

# 2. .env を用意（無ければ雛形から複製）
if [ ! -f .env ]; then
    cp .env.example .env
    echo "[2/2] .env を作成しました → LLM_API_BASE / LLM_MODEL / STT_HOST などを環境に合わせて編集してください"
else
    echo "[2/2] .env は既に存在します（変更しません）"
fi

echo ""
echo "完了。起動: ./start.sh   （または .venv/bin/python -m facilitator）"
