# LowerThird-AI

![週休3日をテーマにした架空のパネル討論と画面下のAIコメント](docs/images/overlay.png)

LowerThird-AIは、会議やパネル討論を文字起こしするmacOSアプリです。テレビでおなじみの、画面下に短いテロップを出す手法を「ローワーサード」と呼びます。立場の異なるAIのコメントを一件ずつ表示するので、発言に割り込まず、聴き手が別の視点に気づけます。背景は透明で、操作部分以外は背後のアプリをそのままクリックできます。

AIは発話をもとにコメントを生成します。会話が進むとコメントが更新され、同じ発話でも生成結果が変わることがあります。掲載画像は、架空の討論を合成音声で再現し、音声認識とAI生成を通して撮影したものです。通常の会議ではMacのマイクを使い、`--demo` では別のサンプル会議が表示されます。

## まず画面を試す

macOSとPython 3.11〜3.13で、サンプルの議事録や「会話」「まとめ」を試せます。デモにはマイク、Docker、STT、LLM、VoiceVoxの準備は不要です。

### 配布されたwheelを使う

新しく作った作業フォルダーで、受け取ったwheelのパスを指定します。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install /path/to/facilitator_ai-0.1.0-py3-none-any.whl
lowerthird-ai --demo
```

### ソースから試す

リポジトリ直下で実行します。

```bash
./setup.sh
.venv/bin/python -m facilitator --demo
```

GUIで試すときは `OVERLAY_ENABLED=true` にしてください。

### デモで操作する

**画面下のオーバーレイ**に立場別のAIコメントが表示されます。**コメントを隠す**で表示を切り替えられます。

**議事録**を開くとサンプルの発話を読めます。見出しをドラッグして移動し、ハンドルでパネルの大きさを調整できます。

![週休3日についての発言を文字起こしした議事録パネル](docs/images/transcript.png)

**まとめ**を押すと要点3件が大きく表示されます。**×** または Esc で閉じられます。

![週休3日の試行に向けた論点3件を表示したまとめ画面](docs/images/summary.png)

**会話**を開くと、**押して話す**で質問を送る操作も試せます。保存済みの会議記録で「まとめ」を試す手順は [運用・復旧](docs/operations.md#直接起動と保存済み記録のデモ) にあります。

## 実際の会議で使う

Macでマイクへのアクセスを許可し、音声認識（STT）とOpenAI互換のChat Completions APIを用意します。OpenAI互換APIはアプリとは別に起動し、ストリーミングとJSON応答に対応する接続先を使います。ローカルのReazonSpeechを使う場合はMacでDocker Composeを利用できるようにします。

どちらの起動方法でも、用意した `.env` で `LLM_API_BASE`（通常は `/v1` まで）と `LLM_MODEL`（接続先が公開するモデルID）を設定します。認証が必要な場合はAPIキーも設定します。詳しくは [設定](docs/configuration.md) を参照してください。

### wheel版で会議を始める

上の手順でwheelをインストールした作業フォルダーで、仮想環境を有効にして実行します。

```bash
lowerthird-ai --init
```

`--init` は現在のフォルダーに `.env`、`docker-compose.yml`、`agenda-sample.txt` の雛形を用意し、既存のファイルを保持します。`.env` に利用するLLMのURLとモデルIDを設定してから、音声認識サービスとアプリを起動します。

```bash
docker compose up --wait --wait-timeout 1800 reazonspeech-server
lowerthird-ai
```

VoiceVoxをローカルで併用する場合は [運用・復旧](docs/operations.md#ローカルの音声サービス) を参照してください。

### ソース版で会議を始める

```bash
./setup.sh
```

`.env` に利用するLLMのURLとモデルIDを設定してから、アプリを起動します。

```bash
./start.sh
```

`start.sh` は既定でローカルのSTTを起動し、準備後にアプリを開きます。初回の音声認識モデル取得、既存STT・VoiceVoxへの接続、各サービスの起動条件は [運用・復旧](docs/operations.md#接続先と起動の関係) を参照してください。

### 会議中の操作

- **議事録**に確定した発話が表示されます。**一時停止**でマイクをミュートし、**画面切り替え**で別のディスプレイへ移動できます。
- **まとめ**は、長い記録では末尾80,000文字を使います。`AUTO_SUMMARY_ENABLED=false` でも手動で生成できます。依頼内容は `SUMMARY_PROMPT` で指定でき、`TRANSLATE_ENABLED=true` にすると英訳ボタンを使えます。
- **会話**では、**押して話す**を押したまま質問します。ボタンを離すと認識と回答が始まり、質問も議事録に記録されます。
- オーバーレイの **×** または起動ターミナルの `Ctrl+C` でアプリを終了します。

既定では回答は画面表示のみです。音声で回答する場合は `TTS_ENABLED=true` にして VoiceVox を用意してください。起動ターミナルの Enter からも手動のファシリテーション応答を呼び出せます。

### アジェンダと自動要約

```bash
./start.sh --agenda agenda-sample.txt  # ソース版
lowerthird-ai --agenda agenda-sample.txt  # wheel版（STT起動後）
```

アジェンダは番号付きリスト、Markdown ヘッダー、素のテキストに対応します。

```text
# 全体 60分
1. アイスブレイク (5分)
2. 課題の洗い出し (20分)
3. 優先度付けと担当決め
4. ネクストアクション確認
```

各議題の `(N分)` または先頭の `# 全体 N分` で予定時間を指定できます。全体時間がある場合、時間指定のない議題には残り時間を均等に配分します。全体時間は `.env` の `MEETING_TOTAL_MIN` よりアジェンダ内の指定を優先します。

`AUTO_SUMMARY_ENABLED=true` にすると自動要約・アクション整理・終了時サマリー保存を有効にします。GUI の議事録に **発話記録 / サマリー** タブが現れ、アジェンダがある場合は議題別の論点をサマリー側に表示します。

時間配分がある場合はバックエンドのタイムキーパーが動作します。能動音声の積極度は `.env` の `PROACTIVE_LEVEL` で `silent` / `quiet` / `balanced` / `active` を指定します。現在の GUI には残り時間表示や司会レベルの設定パネルはありません。

## 目的別ガイド

- [接続先を変える、翻訳や読み上げを有効にする](docs/configuration.md)
- [保存先を確認する、音声を復旧する、接続トラブルを調べる](docs/operations.md)
- [アプリの構成を図で見る](docs/development.md#構成図)
- [ソースを読む、テストする、配布用wheelを作る](docs/development.md)
- [用語集](GLOSSARY.md)

会議記録・音声の保存先は [運用・復旧](docs/operations.md#保存先) を参照してください。`.env`、個人のアジェンダ、会議データ、`assets/character/` の画像はコミットしないでください。

## ライセンス

LowerThird-AI本体はMITライセンスです。Qtなどの依存ライブラリ、別途取得するモデルやコンテナ、音声・画像には、それぞれの配布元の条件が適用されます。 [MITライセンス全文](LICENSE) · [外部依存のライセンスと配布条件](THIRD_PARTY_NOTICES.md)
