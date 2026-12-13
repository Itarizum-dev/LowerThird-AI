# 開発

[README](../README.md) · [設定](configuration.md) · [運用・復旧](operations.md)

## 構成図

アプリは利用者のMacで動作します。実際の会議では音声認識、LLM、必要に応じて翻訳・読み上げのサービスに接続します。

```mermaid
flowchart LR
    subgraph Mac["利用者のMac"]
        mic["マイク"]
        app["Pythonアプリ<br/>音声入力・会議処理"]
        overlay["Qtオーバーレイ<br/>議事録・会話・まとめ"]
        data[("ローカル保存<br/>議事録・訳文・未確定音声")]
        mic --> app
        app <-->|"Qtブリッジ"| overlay
        app <-->|"記録の読み書き"| data
    end
    subgraph APIs["アプリが接続するサービス"]
        stt["WhisperLive互換STT<br/>ローカルComposeまたは既存サーバー"]
        llm["OpenAI互換LLM"]
        translation["翻訳API（任意）"]
        voice["VoiceVox（任意）"]
    end
    app -->|"音声を送信"| stt
    stt -->|"認識結果"| app
    app -->|"用途ごとの会議記録や指示"| llm
    llm -->|"コメント・回答・まとめなど"| app
    app -->|"確定発話または表示用テキスト"| translation
    translation -->|"訳文"| app
    app -->|"読み上げ用テキスト"| voice
    voice -->|"合成音声"| app
```

設定する接続先は [設定](configuration.md)、データの種類と保存場所は [運用・復旧](operations.md#保存先) にあります。

## 環境と検証

Python 3.11〜3.13 を使用します。コマンドはリポジトリのルートで実行してください。

```bash
uv sync
.venv/bin/python -m facilitator --demo
.venv/bin/pytest
```

`--demo` はバックエンド接続なしで画面と操作を確認するモードです。`OVERLAY_ENABLED=false` が設定されている場合はヘッドレスが優先されるため、GUIの確認時は `true` にしてください。

テストは `tests/audio/`、`tests/meeting/`、`tests/clients/`、`tests/overlay/` に機能ごとにまとめています。共通テストは `tests/` 直下に置きます。テストではSTT・LLM・VoiceVoxをfixtureとfakeで置き換えます。変更箇所のテストを実行し、提出前に全体を実行します。

保存済み記録でまとめを確認する場合は、OpenAI互換LLMを用意して次を実行します。STT・マイクは不要です。

```bash
.venv/bin/python -m facilitator --demo --session data/sessions/session_XXXX.txt
```

## コードの入口

| 場所 | 役割 |
|---|---|
| `facilitator/__main__.py` | GUI / ヘッドレス / デモの振り分け |
| `facilitator/app.py` | 音声入力・会議解析・AI回答の統合 |
| `facilitator/audio/` | 録音、VAD、発話ルーティング、STT |
| `facilitator/clients/` | OpenAI互換LLM、VoiceVox、翻訳サービスへの接続 |
| `facilitator/meeting/` | 議題、会議解析、立場別コメント、時間配分、記録と要約 |
| `facilitator/recover_audio.py` | 未確定音声の再処理CLI |
| `facilitator/overlay/` | PySide6のウィンドウ、Qtブリッジ、HTML/CSS/JS |

## 処理の流れ

### 通常の文字起こし

[`SpeechInput.start()` と `_drain_audio_input()`](../facilitator/audio/speech_input.py) がマイク入力を読み、通常のSTTへ送ります。VAD有効時は [`SpeechPipeline`](../facilitator/audio/speech_pipeline.py) が発話を区切り、一時保存した音声を順に送信します。STTの確定結果は [`FacilitatorAI._on_transcript_segment()`](../facilitator/app.py) が会議記録に追記し、Qtブリッジ経由で議事録へ表示します。

### 会話パネルの「押して話す」（PTT）

押下と解放を [Qtブリッジの `startConversation()` と `endConversation()`](../facilitator/overlay/bridge.py) が受け取り、[`FacilitatorAI.start_question_recording()` と `end_question_recording()`](../facilitator/app.py) から `SpeechInput` の専用STT接続へつなぎます。`FacilitatorAI._on_question()` が質問・会議の文脈・相談履歴をLLMに渡し、回答を会話パネルへストリーミング表示します。`TTS_ENABLED=true` の場合は音声も合成・再生します。

### 手動の「まとめ」

ボタンの操作は [Qtブリッジの `summarize()`](../facilitator/overlay/bridge.py) から [`FacilitatorAI.request_manual_summary()`](../facilitator/app.py) へ渡ります。[`manual_summary.generate()`](../facilitator/meeting/manual_summary.py) は会議記録から発話を抽出し、末尾80,000文字を上限にLLMへ送って3件の要点を生成します。

会議解析はバックグラウンドで行います。自動要約が無効でも背景要約は立場別コメントに使い、表示するコメントを別途生成します。

GUIに表示するイベントは [bridge.py](../facilitator/overlay/bridge.py) と [overlay.js](../facilitator/overlay/ui/overlay.js) を照合してください。バックエンドの機能がすべてGUIに表示されるわけではありません。

## 依存管理と変更時の注意

依存の宣言は [pyproject.toml](../pyproject.toml)、固定は `uv.lock` です。`requirements.txt` はpipフォールバック用に生成します。依存を変更したら両方を更新します。

```bash
uv lock
uv export --no-hashes --no-emit-project -o requirements.txt
```

Pythonは周辺の書式に合わせ、パッケージ内では相対インポートを使います。コア処理は可能な限りPySide6から独立させます。JavaScriptの対話要素は `.hit` によるクリック透過の規約を維持します。

リポジトリの作業規約は [AGENTS.md](../AGENTS.md)、用語は [GLOSSARY.md](../GLOSSARY.md)、モデルのライセンス表記は [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) にまとめています。

## 配布物をビルドする

リポジトリのルートで `uv build` を実行すると、`dist/` にwheel（利用者のインストール用）とソース配布物（sdist）が生成されます。配布用の設定は `.env.example` で管理します。モデルは配布物に含めず、音声認識サービスの初回起動時に取得します。

設定表と雛形の既定値は `tests/test_config_documentation.py` で照合します。
