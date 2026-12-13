"""配信枠オーバーレイUIのエントリポイント。

通常:  FacilitatorAI を起動し、OverlayBridge 経由で UI に配線して表示する。
--demo: バックエンド無しでモックのイベントを流す（デザイン確認/動作検証用）。

Qt の都合上 QApplication.exec() はメインスレッドで回す。STT接続などの起動は
バックグラウンドスレッドで行い、オーバーレイは即座に表示する。
"""

import sys
import time
import signal
import logging
import threading
from PySide6.QtWidgets import QApplication

from ..config import AUTO_SUMMARY_ENABLED, LOWER_THIRD_DISPLAY_SECONDS, TRANSLATE_ENABLED
from .bridge import OverlayBridge
from .window import OverlayWindow

logger = logging.getLogger(__name__)


def main(demo: bool = False, agenda_file: str = "", session_file: str = "") -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    qapp = QApplication(sys.argv)
    bridge = OverlayBridge()

    backend = None
    if not demo:
        from ..app import FacilitatorAI
        backend = FacilitatorAI(events=bridge, agenda_file=agenda_file)
        bridge.set_summary_cb(backend.request_manual_summary)
        bridge.set_translate_cb(backend.request_summary_translation)
        bridge.set_mute_cb(backend.toggle_mute)
        bridge.set_conversation_callbacks(backend.start_question_recording, backend.end_question_recording)
        if not backend._agenda.is_empty():
            # タイムキーパーが有効なら実効配分（均等割り含む）を分表示に反映する
            meta = (
                backend._timekeeper.items_with_meta()
                if backend._timekeeper.active
                else backend._agenda.items_with_meta()
            )
            bridge.load_agenda(meta)

    window = OverlayWindow(bridge)

    def shutdown(*_):
        if getattr(shutdown, "_done", False):
            return
        shutdown._done = True
        logger.info("オーバーレイを終了します")
        if backend:
            try:
                backend.stop()
            except Exception as e:
                logger.debug("stop error: %s", e)
        qapp.quit()

    bridge.set_quit_cb(shutdown)
    window.set_on_close(shutdown)
    signal.signal(signal.SIGINT, shutdown)  # Ctrl+C（status QTimer がPythonに制御を渡す）

    if demo:
        _start_demo(bridge, window, agenda_file=agenda_file, session_file=session_file)
        print("[demo] オーバーレイ デモ起動。Ctrl+C で終了。")
    else:
        # STT接続などはブロックしうるのでバックグラウンドで起動し、UIは即表示
        threading.Thread(target=_safe_start, args=(backend,), daemon=True).start()
        window.start_status_timer(lambda: {
            "muted": backend.is_muted,
            "conversation_ready": backend._is_running,
            "auto_summary_enabled": AUTO_SUMMARY_ENABLED,
            "lower_third_display_seconds": LOWER_THIRD_DISPLAY_SECONDS,
            "translate_enabled": TRANSLATE_ENABLED,
        })
        print("オーバーレイ起動。Enter でAI応答。Ctrl+C で終了。")

    window.show()
    window.raise_()
    return qapp.exec()


def _safe_start(backend):
    try:
        backend.start()
    except Exception as e:
        logger.error("バックエンド起動に失敗しました: %s", e)


# ============================================================
# デモ駆動（バックエンド無し）
# ============================================================
def _start_demo(bridge: OverlayBridge, window: OverlayWindow, agenda_file: str = "", session_file: str = ""):
    from PySide6.QtCore import QTimer
    from ..meeting.agenda import AgendaManager
    from ..meeting.personas import roster as persona_roster

    # 名簿のAIは最初から席に着かせておく（意見が出るまでは「考え中」表示）
    bridge.on_personas(persona_roster())

    # アジェンダ読み込み
    agenda = AgendaManager.from_file(agenda_file)
    if not agenda.is_empty():
        bridge.load_agenda(agenda.items_with_meta())

    st = {"muted": False, "turn": 0, "recording": False, "answer": ""}
    answer_timer = QTimer(bridge)
    answer_timer.setInterval(650)
    answers = []

    def answer_next():
        if answers:
            st["answer"] += answers.pop(0)
            bridge.on_conversation({"turn": st["turn"], "state": "speaking", "text": st["answer"]})
        else:
            answer_timer.stop()
            bridge.on_conversation({"turn": st["turn"], "state": "done", "text": st["answer"]})

    answer_timer.timeout.connect(answer_next)

    def start_conversation():
        if st["recording"]:
            return
        if answer_timer.isActive():
            answer_timer.stop()
            bridge.on_conversation({"turn": st["turn"], "state": "interrupted", "text": st["answer"]})
        st["turn"] += 1
        st["recording"] = True
        st["answer"] = ""
        bridge.on_conversation({"state": "recording"})

    def end_conversation():
        if not st["recording"]:
            return
        st["recording"] = False
        bridge.on_conversation({"turn": st["turn"], "state": "thinking", "question": "それを詳しく教えて。" if st["turn"] > 1 else "公開前に何を確認すればいい？"})
        answers[:] = ["残りの回帰テストを確認しましょう。", "水曜の結果を見て、金曜公開の可否を判断できます。"]
        answer_timer.start()

    bridge.set_conversation_callbacks(start_conversation, end_conversation)

    window.start_status_timer(lambda: {
        "muted": st["muted"],
        "conversation_ready": True,
        "conversation_demo": True,
        "auto_summary_enabled": AUTO_SUMMARY_ENABLED,
        "lower_third_display_seconds": LOWER_THIRD_DISPLAY_SECONDS,
        "translate_enabled": True,
    })

    utterances = [
        "今日はリリース判定の定例です。まず前回のアクションから確認しましょう。",
        "前回のアクションは全て対応済みです。QAの回帰テストも完了しています。",
        "では本題に入ります。新機能のリリース可否を判断したいと思います。",
        "QAの観点だと、回帰テストが残り2割ほどあります。",
        "リリース日は来週金曜で確定にしたいのですが、間に合いますか。",
        "テスト要員をもう1名足せれば水曜には終わると思います。",
        "では水曜完了を目標に、明日アサインを調整しましょう。",
        "アサイン調整はAさんにお願いします。水曜の夕方に完了確認の場を設けましょう。",
    ]

    def feed():
        for i, text in enumerate(utterances):
            time.sleep(3.0)
            while st["muted"]:
                time.sleep(0.1)
            bridge.on_transcript(text, time.strftime("%H:%M:%S"))
            # 3発話後に分析結果を流す
            if i == 3:
                bridge.on_analysis({
                    "summary": "新機能リリースの可否を議論中。QAの回帰テストが残り2割で、要員追加により水曜完了を目指す方針です。",
                    "action_items": ["明日テスト要員のアサインを調整", "水曜までに回帰テスト完了"],
                    "facilitation_moves": [
                        {
                            "type": "clarify_action",
                            "priority": "high",
                            "reason": "アクション候補が出ているが担当と期限の整理が必要",
                            "phrase": "アクション候補が出ています。担当と期限を確定する流れに移りましょう。",
                        }
                    ],
                })
                bridge.on_personas([
                    {"id": "affirmative", "name": "推進派", "emoji": "🔥", "text": "水曜に間に合うなら、もう出しちゃいましょう！"},
                    {"id": "skeptic", "name": "慎重派", "emoji": "🧊", "text": "残り2割に一番重い不具合が隠れていませんか。"},
                    {"id": "neutral", "name": "中立派", "emoji": "⚖️", "text": "争点は公開日ではなくテスト完了の定義です。"},
                    {"id": "wild", "name": "奇抜派", "emoji": "🎲", "text": "いっそ社内だけ先に公開して人柱を集めては。"},
                    {"id": "genius", "name": "天才肌", "emoji": "🧠", "text": "判断基準を先に決めれば水曜に議論は要りません。"},
                ])
                for pid, text, en in (
                    ("affirmative", "水曜に間に合うなら、もう出しちゃいましょう！", "If we can make it by Wednesday, let's just ship it!"),
                    ("skeptic", "残り2割に一番重い不具合が隠れていませんか。", "Isn't the worst bug hiding in the remaining 20%?"),
                    ("neutral", "争点は公開日ではなくテスト完了の定義です。", "The issue isn't the release date but how we define test completion."),
                    ("wild", "いっそ社内だけ先に公開して人柱を集めては。", "Why not release internally first and let guinea pigs find the bugs?"),
                    ("genius", "判断基準を先に決めれば水曜に議論は要りません。", "Set the criteria first and Wednesday needs no debate."),
                ):
                    bridge.on_translation(pid, text, en)

    if session_file:
        _use_session_for_summary(bridge, session_file)
    else:
        threading.Thread(target=feed, daemon=True).start()

    def toggle_demo_mute():
        st["muted"] = not st["muted"]
        return st["muted"]
    bridge.set_mute_cb(toggle_demo_mute)


def _use_session_for_summary(bridge: OverlayBridge, session_file: str):
    """「まとめ」だけ、記録ファイルを使って本物のLLMで生成する（リハーサル用）。"""
    from pathlib import Path
    from ..clients.qwen_client import QwenClient
    from ..config import SUMMARY_PROMPT
    from ..meeting.manual_summary import generate

    lines = Path(session_file).read_text(encoding="utf-8").splitlines()
    llm = QwenClient()
    # UI側が生成中はボタンを無効化するので、二重実行の排他は持たない。
    bridge.set_summary_cb(lambda: threading.Thread(
        target=generate, args=(lines, llm, bridge.on_manual_summary, SUMMARY_PROMPT), daemon=True,
    ).start())


if __name__ == "__main__":
    _agenda = ""
    for _i, _a in enumerate(sys.argv):
        if _a == "--agenda" and _i + 1 < len(sys.argv):
            _agenda = sys.argv[_i + 1]
    sys.exit(main(demo="--demo" in sys.argv, agenda_file=_agenda))
