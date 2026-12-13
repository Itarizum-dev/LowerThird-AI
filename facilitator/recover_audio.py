"""Retry saved utterances into a separate transcript; originals are preserved.

Stop the meeting app first, then run:
python -m facilitator.recover_audio data/pending_audio/session_0001 --output recovered.txt
"""

import argparse
import logging
from pathlib import Path
import threading

import numpy as np

from .audio.stt_transcriber import STTTranscriber
from .config import STT_UTTERANCE_TIMEOUT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    files = sorted(args.directory.rglob("*.npy"), key=lambda p: p.name)
    if not files:
        parser.error("No saved .npy utterances found")
    logging.basicConfig(level=logging.INFO)
    # Exclusive create prevents accidentally overwriting earlier recovery.
    with args.output.open("x", encoding="utf-8") as output:
        transcriber = STTTranscriber(record_session=False, utterance_mode=True)

        def record(text):
            output.write(text + "\n")
            output.flush()

        transcriber.set_transcript_callback(record)
        try:
            transcriber.initialize()
            for path in files:
                audio = np.load(path, allow_pickle=False)
                if audio.ndim != 1 or audio.dtype != np.float32 or len(audio) > 26 * 16000:
                    raise ValueError(f"Invalid saved utterance: {path}")
                output.write(f"\n# 音声: {path}\n")
                if transcriber.send_utterance(audio, threading.Event(), STT_UTTERANCE_TIMEOUT):
                    output.write("# 確定完了\n")
                else:
                    output.write("# 未確定（上記は部分結果の可能性あり）\n")
                    transcriber.reconnect()
                output.flush()
        finally:
            transcriber.close()
    print(f"再処理結果: {args.output}（元の音声は保持。元の議事録との重複を確認してください）")


if __name__ == "__main__":
    main()
