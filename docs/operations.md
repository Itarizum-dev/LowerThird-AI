# 運用・音声の復旧

[README](../README.md) · [設定](configuration.md) · [開発](development.md)

クライアント側のコマンドは、ソース版ではリポジトリのルート、wheel版では `lowerthird-ai --init` を実行した作業フォルダーで実行します。サーバー側のコマンドは各節に記載しています。

## 接続先と起動の関係

`./setup.sh` はuvがあれば `uv sync`、なければpipで `requirements.txt` をインストールします。`.env` がない場合だけ `.env.example` から作成します。雛形のファイル名は `.env.example` です。`.env_example` は起動・セットアップ処理の対象外です。

`start.sh` は次の条件でサービスを起動・確認します。

| 対象 | ローカルDocker起動条件 | 起動前の確認 |
|---|---|---|
| STT（reazonspeech-server） | ホストが localhost / 127.0.0.1 / 0.0.0.0 で `STT_START_LOCAL` が文字列 `false` 以外 | 管理下のコンテナはモデル準備と `/health` を待機。既存STTはTCP接続を最大120秒待機 |
| VoiceVox（voicevox-engine） | TTS有効、ホストが localhost / 127.0.0.1 / 0.0.0.0、`VOICEVOX_START_LOCAL` が文字列 `false` 以外 | `/speakers` を最大60秒待機 |
| LLM | 別途起動が必要 | ランチャーでは確認しない |

`*_START_LOCAL` は `start.sh` 専用です。Docker起動を省くには小文字の `false` を指定してください。STTのTCP疎通確認だけではWebSocketパス・TLS・認証・モデルの動作までは確認できません。

### ローカルの音声サービス

Composeは固定したリビジョンからReazonSpeechサーバーをビルドします。初回は `model-download` がモデルを取得するため、ネットワーク接続が必要です。モデルは名前付きボリューム `reazonspeech-models` に残り、次回以降も再利用されます。隣にあるソースを使う場合は `.env` に `REAZONSPEECH_CONTEXT=../reazonspeech-live` を設定してください。精度は `REAZONSPEECH_MODEL_PRECISION`（既定 `int8`）で指定します。サーバーの応答は `curl http://127.0.0.1:9090/health` で確認できます。

wheel版でローカルのVoiceVoxも使う場合は `.env` に `TTS_ENABLED=true` を設定し、次のコマンドで音声サービスを起動します。

```bash
docker compose --profile tts up -d --wait --wait-timeout 1800
```

会議を終えたら、同じフォルダーで音声サービスを停止します。

```bash
docker compose --profile tts down
```

### 起動済みのサービスを使う

STTには16 kHz・mono・float32音声を受け取るWhisperLive互換WebSocketサーバーを指定します。音声応答を使う場合はVoiceVox Engineも指定します。以下は同じMacですでにサービスが動いている例です。

```dotenv
LLM_API_BASE=http://127.0.0.1:8080/v1
LLM_MODEL=your-llm-model
STT_HOST=localhost
STT_PORT=9090
STT_PATH=/ws
STT_MODEL=reazonspeech-k2-v2
STT_START_LOCAL=false
TTS_ENABLED=true
VOICEVOX_URL=http://localhost:50021
VOICEVOX_START_LOCAL=false
```

`/ws` とSTTモデル名はReazonSpeech接続の例です。パス・モデル名・ホストは実際の接続先に合わせて変更してください。wheel版では、接続先を設定してから `lowerthird-ai` を実行します。

### 直接起動と保存済み記録のデモ

直接起動ではDockerサービスの起動と疎通待機を省きます。`start.sh --demo` はサービスを起動・確認するため、画面だけ試す場合は直接デモを起動します。

```bash
.venv/bin/python -m facilitator
.venv/bin/python -m facilitator --headless
.venv/bin/python -m facilitator --demo
.venv/bin/python -m facilitator --demo --session data/sessions/session_XXXX.txt
lowerthird-ai --demo --session /path/to/session_XXXX.txt
```

`--demo --session FILE` は「まとめ」を実際のLLMで生成します。STT・マイクは不要です。`OVERLAY_ENABLED=false` または `--headless` の指定はデモより優先します。ヘッドレスでも `--agenda FILE` または `.env` の `AGENDA_FILE` で議題を指定できます。

## 保存先

ソースから起動すると保存先はリポジトリの `data/`、wheelでMacにインストールすると `~/Library/Application Support/LowerThird-AI/data/` です。`LOWERTHIRD_DATA_DIR` で任意の保存先に変更できます。以下の `data/` はこの保存先を指します。

発話記録は `data/sessions/`、自動要約有効時の終了サマリーは `data/summary/` に保存します。`TTS_ENABLED=false` や `AUTO_SUMMARY_ENABLED=false` でも発話記録は保存されます。会議音声・記録・認証情報をGitに追加しないでください。

まとめの生成中・完了時には任意の `normal.png` と `reacting.png` を表示できます。wheel版ではデータ保存先の `assets/character/`、ソース版ではリポジトリ直下の `assets/character/` に配置します。画像はGit管理対象外です。


| パス | 内容 |
|---|---|
| `data/sessions/session_XXXX.txt` | 確定した会議発話とAIとの会話記録 |
| `data/sessions/session_XXXX.translations.jsonl` | `TRANSLATION_*` で翻訳を有効にした場合の確定発話の訳文 |
| `data/summary/` | `AUTO_SUMMARY_ENABLED=true` の場合の終了時サマリー |
| `data/pending_audio/` | VAD使用時の未確定音声 |
| `data/models/` | 初回取得したSilero VADモデル |

会議データ、個人用の `agenda.txt`、`.env`、キャラクター画像用の `assets/character/` はGit管理対象外です。復旧結果も `data/` 内に保存し、文字起こし・音声・認証情報をコミットしないでください。`secrets/` と `certs/` も `.gitkeep` 以外はGit管理対象外です。

## 発話終了を検知して文字起こし（Silero VAD）

`.env` の `VAD_ENABLED=true` で有効にします。コードと `.env.example` の既定値は `true` です。マイク音声をローカルのSilero VADで判定し、約800msの無音で
発話を区切ってからSTTに送ります。語頭約300msを保持し、長い発話は
最大約15秒ごとに分割します。議事録は発話中ではなく、区切り＋認識処理の後に表示されます。
STTサーバーとはWhisperLive互換のWebSocketで通信します。認識エンジンは接続先側で選択されます。

VADは無料のMITライセンスのモデルをONNX RuntimeのCPU 1スレッドで実行します。
PyTorchやGPUは不要です。初回のみ公式モデル（約2.3MB）をダウンロードし、
SHA256を検証して`data/models/`に保存します。以降のVAD処理はオフラインです。
ライセンスは[ライセンス表記](../THIRD_PARTY_NOTICES.md)を参照してください。

設定は`.env`に追加できます（追加しなくても以下の既定値で動きます）。

```dotenv
VAD_ENABLED=true
VAD_THRESHOLD=0.5
VAD_SILENCE_MS=800
VAD_PRE_ROLL_MS=300
VAD_MAX_SPEECH_SECONDS=15
STT_UTTERANCE_TIMEOUT=90
```

`SAMPLE_RATE=16000`が必要です。小声を拾いにくい場合は`VAD_THRESHOLD`を少し下げ、
息継ぎで分割されすぎる場合は`VAD_SILENCE_MS`を増やします。VADは話者識別や
文意による「話し終わり」の判定ではなく、背景の会話・読み上げ音も拾う場合があります。
`VAD_ENABLED=false`で従来の連続送信に戻せます。

録音/VADとネットワーク送信は別スレッドです。発話ごとに音声を一時保存し、
STTサーバーの最後のセグメントが確定してから次を送ることで、サーバーに音声を
一度に溜めすぎないようにします。同じ文章でも時刻が異なる発言は別に記録します。
接続先が直前と同じ文章の確定を省略する場合は、受信済みの仮結果が
確定履歴だけの応答に切り替わったことを確認し、その発話を記録します。
ログの`[VAD] 発話終了`、`送信待ち`、`[STT] 発話確定`で、検知と認識の遅延を区別できます。
処理能力が不足する場合、欠落の代わりに待ち時間とディスク使用量が増えます。

確定した音声の一時ファイルは削除します。タイムアウト・切断・終了時の未確定音声は
`data/pending_audio/<セッションID>/`に残します（float32 / 16kHz / monoの`.npy`）。
アプリを停止してから、次のコマンドで別のテキストファイルに再処理できます。

```bash
.venv/bin/python -m facilitator.recover_audio data/pending_audio/session_0001 --output data/recovered-session_0001.txt
```

WhisperLive互換WebSocketには発話単位の厳密な受領確認がないため、一部を認識済みの場合に備えて
失敗音声を自動再送・元の議事録への自動追記はしません。再処理結果との重複は確認してください。
再処理時も元の音声は保持します。これらの会議音声は`data/`内にありGit管理対象外です。

## VoiceVox をサーバー側で動かす

サーバー用の [Compose ファイル](../deploy/voicevox/docker-compose.yml) は `pull_policy: never` のため、事前にイメージを持ち込む構成です。イメージがあるマシンで次を実行し、生成したアーカイブと `deploy/voicevox/` をサーバーへコピーします。

```bash
docker save voicevox/voicevox_engine:cpu-ubuntu20.04-latest -o voicevox_engine.tar
```

サーバー側で次を実行します。

```bash
docker load -i voicevox_engine.tar
cd deploy/voicevox
docker compose up -d
curl http://<TTSサーバー>:50021/speakers
```

クライアント側の `.env` は `VOICEVOX_URL` をサーバー向けに変更します。

```bash
VOICEVOX_URL=http://<TTSサーバー>:50021
```

`TTS_ENABLED=true` かつ `VOICEVOX_START_LOCAL` が `false` でない場合、`start.sh` は `VOICEVOX_URL` が `localhost` / `127.0.0.1` / `0.0.0.0` の場合だけローカルの `voicevox-engine` を起動します。リモート URL の場合はローカル起動をスキップし、リモートの `/speakers` が応答するまで待機します。

### TLS・リバースプロキシ経由

Traefik の 443 で `/voicevox` と `/whisperlive` に分ける場合は、クライアント側 `.env` を次のようにします。

```bash
VOICEVOX_URL=https://<サーバIP>/voicevox
VOICEVOX_CA_CERT=/path/to/internal-ca.pem

STT_HOST=<サーバIP>
STT_PORT=443
STT_PATH=/whisperlive
STT_TLS=true
STT_CA_CERT=/path/to/internal-ca.pem
```

この場合、STTサーバーは `wss://<サーバIP>:443/whisperlive`、VoiceVox は `https://<サーバIP>/voicevox/speakers` へ接続します。Traefik 側は各サービスへ転送する前に `/voicevox` / `/whisperlive` を strip する構成にしてください。

内部CAや自己署名証明書を使う場合は、信頼するCAを上記のパスで指定します。証明書検証を省略する `STT_TLS_INSECURE` / `VOICEVOX_TLS_INSECURE` は、意図したローカル・内部テスト時だけ使用してください。

## トラブルシューティング

### STTサーバーに接続できない

```bash
docker compose logs model-download reazonspeech-server  # ローカルの既定サーバーを使う場合
# リモート接続の場合は STT_HOST / STT_PORT / STT_PATH と接続先のログを確認
```

### VoiceVox に接続できない

```bash
docker compose logs voicevox-engine
curl http://localhost:50021/speakers   # エンジンの起動確認
```

### VoiceVox の準備待ちで止まる

`.env` で `TTS_ENABLED=false` にすると VoiceVox 無しで起動できる（音声なし運用）。VoiceVox をサーバー側へ移す予定の場合もこれで先に動かせる。

### トリガーキーが反応しない

アプリを起動した**ターミナル自体にフォーカス**があるか確認する（他アプリにフォーカスがあるとキーは届かない）。
