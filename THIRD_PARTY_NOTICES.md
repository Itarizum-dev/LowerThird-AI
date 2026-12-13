# 外部依存のライセンスと配布条件

LowerThird-AI本体はMITライセンスです。wheelとソース配布物にはアプリ本体と設定の雛形を含みます。Pythonの依存ライブラリは別途インストールし、モデルやサービス用コンテナは別途取得します。同梱や再配布を行う場合は、対象バージョンのライセンス、通知文、配布元の条件を確認してください。 [本体のMITライセンス](LICENSE)

## PySide6・Qt WebEngine

画面表示にPySide6とQt WebEngineを使用します。PySide6にはLGPL・GPLの配布と商用ライセンスがあります。Qt WebEngineを再配布する場合はQt部分と、組み込まれたChromiumおよび関連ライブラリの条件が適用されます。 [Qt for Pythonのライセンス](https://doc.qt.io/qtforpython-6/licenses.html) · [Qt WebEngineのライセンス](https://doc.qt.io/qt-6/qtwebengine-licensing.html)

## ReazonSpeechと音声認識サーバー

ReazonSpeech K2 v2のモデルカードにはApache License 2.0と記載されています。Composeが参照する別リポジトリのWhisperLive互換サーバー実装は、その実装に適用されるライセンスを確認できていません。サーバー実装やビルド済みイメージを再配布する前に、配布元に条件を確認してください。 [ReazonSpeech K2 v2のモデルカード](https://huggingface.co/reazon-research/reazonspeech-k2-v2) · [Composeで固定しているサーバーの参照先](https://github.com/Itarizum-dev/reazonspeech-live/tree/de4e5c7bdcbe5b964ab5e2f5e3756ab6956cec66)

## VOICEVOX・外部モデル

読み上げはオプションで、VOICEVOX Engineを別サービスとして使用します。エンジンのソースと配布イメージに適用される条件を確認し、生成音声を使用する際はVOICEVOXのクレジット表記と各音声ライブラリの規約に従ってください。キャラクター画像を用意する場合は画像の利用条件も確認してください。 [VOICEVOX Engineのライセンス](https://github.com/VOICEVOX/voicevox_engine/blob/master/LICENSE) · [VOICEVOXソフトウェア利用規約](https://voicevox.hiroshiba.jp/term/)

LLM・翻訳モデルは利用者が用意するAPIへ接続します。接続先サービスと選択したモデルの条件が適用されます。

## Silero VAD

This application downloads the official Silero VAD v5.1.2 ONNX model and uses
its streaming input/state convention through ONNX Runtime.
Source: https://github.com/snakers4/silero-vad/tree/v5.1.2

MIT License

Copyright (c) 2020-present Silero Team

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:
The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.
THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
