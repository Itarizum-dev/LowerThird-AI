# 設定

[README](../README.md) · [運用・復旧](operations.md) · [開発](development.md)

## 翻訳する対象を選ぶ

| 機能 | 入力 | 出力 | 有効化 |
|---|---|---|---|
| 画面の英訳（`TRANSLATE_*`） | 立場別コメントと手動の「まとめ」 | コメントの英訳と「まとめ」の英訳を画面に表示 | `TRANSLATE_ENABLED=true`。既定のモデルは `google/translategemma-4b`。専用の接続先・キーが未指定ならLLMの設定を使用 |
| 確定発話の翻訳（`TRANSLATION_*`） | 確定した発話テキスト | `TRANSLATION_TARGET_LANGUAGE` の言語で同じセッションの `session_XXXX.translations.jsonl` に保存。原文も議事録に保存 | 翻訳用のOpenAI互換APIを用意し、`TRANSLATION_API_BASE` と `TRANSLATION_MODEL` の両方を指定 |

確定発話の翻訳を有効にする例です。URLとモデルIDを実際の接続先に合わせて変更してください。

```dotenv
TRANSLATION_API_BASE=https://translation.example.com/v1
TRANSLATION_MODEL=your-translation-model
TRANSLATION_TARGET_LANGUAGE=English
```

APIの失敗・待ち行列の上限・終了時のタイムアウトでは、対応する発話の訳文が省略されます。

## 設定一覧（.env）

以下は `facilitator/config.py` の未設定時の既定値です。`.env.example` も同じ値を使います。既存の `.env` の値やプロセス環境変数は別途設定されます。Pythonは現在の作業フォルダー、Macの `~/Library/Application Support/LowerThird-AI/`、ソース実行時のリポジトリ直下の順に最初の `.env` を読み込みます。プロセス環境変数が優先されます。`start.sh` のサービス起動判定には、プロセス環境変数とリポジトリ直下の `.env` を使用します。

LLMの設定名は `LLM_API_BASE`、`LLM_MODEL`、`LLM_API_KEY`、`LLM_READ_TIMEOUT` です。既存環境では対応する旧 `QWEN_*` も読み込めます。両方を指定した場合は新しい名前が優先されます。設定変更は再起動後に反映されます。通常の真偽値は `true/false` を使用してください。旧 `WHISPER_LIVE_*` と `WHISPER_MODEL` は互換用に読み込み、Pythonでは新しい `STT_*` が優先します。

`LLM_API_BASE` には Chat Completions API のベースURL（通常は `/v1` まで）を指定します。SDKが `/chat/completions` を付加します。

| 変数 | 既定値 | 説明 |
|---|---|---|
| `LLM_API_BASE` | `http://127.0.0.1:8080/v1` | OpenAI互換APIのベースURL。通常は /v1 まで指定する |
| `LLM_API_KEY` | `` | APIキー。空ならクライアントは dummy を送信する |
| `LLM_MODEL` | `` | LLMを使う場合に指定。接続先が提供するモデルID |
| `LLM_TLS_INSECURE` | `false` | HTTPS接続の証明書検証を省略する（意図した内部テストのみ） |
| `LLM_CA_CERT` | `` | HTTPS接続時に信頼するCA証明書のパス |
| `TRANSLATE_ENABLED` | `false` | コメントとまとめの表示英訳を有効にする |
| `TRANSLATE_MODEL` | `google/translategemma-4b` | 表示英訳APIのモデルID |
| `MAX_SPOKEN_TOKENS` | `300` | 手動応答の最大生成トークン数 |
| `LLM_READ_TIMEOUT` | `60` | LLMの読み取りタイムアウト（秒） |
| `TRANSLATION_API_BASE` | `` | 翻訳サービスのOpenAI互換APIベースURL |
| `TRANSLATION_API_KEY` | `` | 翻訳サービスのAPIキー |
| `TRANSLATION_MODEL` | `` | 翻訳サービスが公開するモデルID |
| `TRANSLATION_TARGET_LANGUAGE` | `English` | 翻訳先の言語 |
| `VOICEVOX_URL` | `http://localhost:50021` | VoiceVox Engine エンドポイント。Traefik 経由なら `https://<サーバIP>/voicevox` |
| `VOICEVOX_SPEAKER` | `1` | 話者 ID（`curl http://localhost:50021/speakers` で確認） |
| `VOICEVOX_SPEED` | `1.0` | VoiceVoxに渡す speedScale |
| `VOICEVOX_TLS_INSECURE` | `false` | VoiceVox HTTPS 接続時に証明書検証を省略する |
| `VOICEVOX_CA_CERT` | `` | VoiceVox HTTPS 接続時に使う CA 証明書パス |
| `TRIGGER_KEY` | `enter` | ファシリエイトトリガーキー（`space` / `tab` / 任意の1文字も可） |
| `TTS_ENABLED` | `false` | `false` で音声なし運用（会話への回答はテキスト表示、VoiceVox の起動・待機もスキップ） |
| `STT_HOST` | `localhost` | STTサーバーのホスト |
| `STT_PORT` | `9090` | STTサーバーのポート。Traefik 経由なら `443` |
| `STT_PATH` | `` | WebSocket のパス。Traefik で `/whisperlive` に分ける場合に指定 |
| `STT_LANGUAGE` | `ja` | 認識言語 |
| `STT_MODEL` | `large-v3-turbo` | WhisperLive互換サーバーへ通知するモデル名。ReazonSpeechコンテナ側は固定モデル `reazonspeech-k2-v2` を使用 |
| `STT_TLS` | `false` | `true` で `wss://` 接続 |
| `STT_TLS_INSECURE` | `false` | HTTPS/WSS 接続時に証明書検証を省略する |
| `STT_CA_CERT` | `` | HTTPS/WSS 接続時に使う CA 証明書パス |
| `STT_BASIC_AUTH` | `` | 接続時の Basic 認証（`user:pass`） |
| `STT_PING_INTERVAL` | `20` | WebSocket ping 間隔（秒）。`0` で無効 |
| `STT_PING_TIMEOUT` | `10` | ping 応答待ちタイムアウト（秒） |
| `STT_RECONNECT_INTERVAL` | `5` | STT 切断検知後の再接続チェック間隔（秒） |
| `STT_RECONNECT_TIMEOUT` | `60` | 再接続時にサーバー準備完了を待つ秒数 |
| `SAMPLE_RATE` | `16000` | マイク入力のサンプルレート。STT・VADは16000 Hzを前提とする |
| `AUDIO_SEND_INTERVAL` | `0.5` | VAD無効時の送信間隔（秒） |
| `VAD_ENABLED` | `true` | 通常録音の発話終了検知。false なら連続送信 |
| `VAD_THRESHOLD` | `0.5` | 発話判定のしきい値（0.15より大きく1未満） |
| `VAD_SILENCE_MS` | `800` | この長さの無音で発話終了 |
| `VAD_PRE_ROLL_MS` | `300` | 語頭を残すための余白 |
| `VAD_MAX_SPEECH_SECONDS` | `15` | 長い発話は途中で分割（1〜25秒） |
| `STT_UTTERANCE_TIMEOUT` | `90` | 1発話の確定結果を待つ秒数 |
| `SESSION_CONTEXT_LINES` | `50` | 応答・解析に使う直近の記録行数 |
| `OVERLAY_ENABLED` | `true` | false なら既定起動がヘッドレスになる |
| `OVERLAY_SCREEN` | `0` | 起動ディスプレイ番号（0=プライマリ） |
| `OVERLAY_LIGHT_MODE` | `false` | ウィンドウの描画負荷を抑える設定 |
| `LOWER_THIRD_DISPLAY_SECONDS` | `20` | コメント1件の表示時間（秒、最小1秒） |
| `AUTO_SUMMARY_ENABLED` | `false` | 自動要約・アクション抽出・議題追跡・終了時まとめ保存。有効時はサマリータブを表示 |
| `ANALYSIS_ENABLED` | `true` | バックグラウンド解析の有効/無効 |
| `ANALYSIS_INTERVAL` | `30` | 解析の実行間隔（秒） |
| `ANALYSIS_MIN_NEW_LINES` | `3` | 前回からこの行数以上 新規発話があれば解析 |
| `ANALYSIS_MAX_TOKENS` | `512` | 解析応答の最大トークン |
| `TOPIC_EXTRACT_INTERVAL` | `60` | アジェンダ未設定・自動要約有効時のトピック抽出間隔（秒） |
| `SUMMARY_PROMPT` | `` | 「まとめ」ボタンの依頼文。空なら話題・決定・未解決の汎用まとめ |
| `PERSONA_ENABLED` | `true` | 複数の立場のAIコメントを定期生成する（表示専用） |
| `PERSONA_INTERVAL` | `90` | 新しい意見を生成する間隔（秒）。表示時間は LOWER_THIRD_DISPLAY_SECONDS |
| `PERSONA_FIRST_DELAY` | `15` | AIコメントの初回生成までの待ち時間（秒） |
| `PERSONA_MIN_NEW_LINES` | `4` | 前回からこの行数以上 新規発話があれば更新 |
| `PERSONA_MAX_TOKENS` | `1024` | 5人分のJSON応答の最大トークン |
| `PERSONA_ROSTER` | `` | id、名前、絵文字、人格指示を &#124; で区切り、人物同士は ; で区切る。空なら既定の5人 |
| `SILENCE_TRIGGER_ENABLED` | `true` | 沈黙時の進行提案を有効にする（提案の抽出には自動要約が必要） |
| `SILENCE_TRIGGER_SECONDS` | `60` | この秒数以上発話が無ければ進行提案の音声化を検討 |
| `TTS_BATCH_SIZE` | `1` | 1は1文ずつ、0は全文、NはN文ごとに合成 |
| `PTT_WAIT_SECONDS` | `15` | PTTボタンを離してからSTT確定テキストを待つ最大秒数 |
| `PTT_PRE_ROLL_MS` | `300` | ボタン押下直前の音声をPTTへ残す余白。語頭が欠ける場合は増やす |
| `PTT_STABLE_SECONDS` | `1.0` | 連続送信モードでPTTテキストの安定を待つ秒数 |
| `PTT_STT_IDLE_TIMEOUT` | `180` | PTT専用STTを未使用時に閉じるまでの秒数。`0` で常時接続 |
| `AGENDA_FILE` | `` | デフォルトで読み込むアジェンダファイルのパス |
| `TIMEKEEPER_ENABLED` | `true` | 時間配分付きアジェンダでタイムキーパーを有効にする。現在のGUIには残り時間・トースト表示はない |
| `PROACTIVE_LEVEL` | `balanced` | 自動音声の積極度（silent / quiet / balanced / active）。現在のGUIには変更パネルはない |
| `MEETING_TOTAL_MIN` | `0` | 会議全体の予定時間（分）。`0` は各議題 `(N分)` の合計。アジェンダの `# 全体 N分` 行があればそちらを優先 |
| `TIMEKEEPER_ITEM_WARN_SEC` | `120` | 議題の締め予告リード秒（残りこの秒数で予告） |
| `TIMEKEEPER_MEETING_WARN_SEC` | `300` | 会議全体の締め予告リード秒 |
| `TIMEKEEPER_OVERRUN_RATIO` | `0.25` | この比率を超えたら「大幅超過」 |
| `TIMEKEEPER_OVERRUN_MIN_SEC` | `120` | 大幅超過の最小秒 |
| `TIMEKEEPER_TICK_SEC` | `5` | タイムキーパー監視間隔（秒） |
| `PROACTIVE_GAP_SEC` | `3` | この秒数 人の発話が無ければ「間合い」とみなす |
| `PROACTIVE_COOLDOWN_SEC` | `90` | 能動音声の最短間隔（タイムキーパー/沈黙で共有する声の予算） |
| `PROACTIVE_MAX_HOLD_SEC` | `25` | 緊急時、間合いが無くても待つ上限秒 |
| `STT_START_LOCAL` | `true` | start.sh専用。false で既存STTを使用 |
| `VOICEVOX_START_LOCAL` | `true` | start.sh専用。false で既存VoiceVoxを使用 |

## コメント・まとめ・音声の切り替え

- `PERSONA_ENABLED` は立場別コメントの生成、`PERSONA_INTERVAL` は更新間隔、`LOWER_THIRD_DISPLAY_SECONDS` はコメント1件の表示時間です。名簿の変更方法は `.env.example` の `PERSONA_ROSTER` を参照してください。
- `ANALYSIS_ENABLED` は背景の会議解析、`AUTO_SUMMARY_ENABLED` は自動要約・アクション整理・終了時保存を制御します。手動の「まとめ」は独立して使えます。会議記録全体を読みますが、長い記録は末尾80,000文字を使用します。
- `TTS_ENABLED` は読み上げを制御します。立場別コメントは表示専用です。
- `PROACTIVE_LEVEL` は自動音声の積極度です。`silent` は自動応答なし、`quiet` は控えめ、`balanced` は標準、`active` は積極的に進行を促します。GUIに切り替え用の設定パネルはありません。

VADの調整、リモートサービス、TLS設定と音声復旧は [運用・復旧](operations.md) を参照してください。

## APIキー・TLS・英訳

`LLM_API_KEY_FILE` に空でないパスを指定すると、そのファイルの内容が `LLM_API_KEY` より優先されます。読み込みに失敗すると起動時にエラーになります。`LLM_API_KEY` または `LLM_API_KEY_FILE` を指定している場合は、新しい名前の設定を使います（空のキー指定も優先）。両方とも未指定の場合だけ、旧 `QWEN_API_KEY_FILE`、`QWEN_API_KEY` の順に読みます。認証不要ならキーを空にします。キーや認証ファイルをコミットしないでください。

LLMのHTTPS接続に内部CAを使う場合は `LLM_CA_CERT` に証明書のパスを指定します。旧 `QWEN_CA_CERT` と `QWEN_TLS_INSECURE` も互換用に読みます。`LLM_TLS_INSECURE=true` は意図したローカル・内部テスト時だけ使用してください。

| 設定 | 既定値・動作 |
|---|---|
| `TRANSLATE_API_BASE` | 未指定または空なら有効な `LLM_API_BASE` |
| `TRANSLATE_API_KEY` / `TRANSLATE_API_KEY_FILE` | 空でないファイル指定を優先。キーが空なら有効なLLMのAPIキーを使用 |
| `LLM_API_KEY_FILE` | APIキーを記載したファイルのパス（任意） |
| `LOWERTHIRD_DATA_DIR` | 保存先の上書き（任意）。既定の保存先は [運用](operations.md#保存先) を参照 |

表示英訳に使うTranslateGemmaのOpenAI互換APIは別途用意します。`TRANSLATE_API_BASE` を省略する場合は、LLMの接続先で `TRANSLATE_MODEL` も提供してください。
