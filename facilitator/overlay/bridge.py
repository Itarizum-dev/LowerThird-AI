"""オーバーレイUIとPythonバックエンドをつなぐ QWebChannel ブリッジ。

`OverlayBridge` は QObject。Python→JS はシグナル、JS→Python はスロット。
FacilitatorAI から見ると NullEventSink と同じインターフェースを実装し、
現在の UI が使う通知だけをシグナルとしてフロントへ転送する。

別スレッド(解析/応答ワーカー)から emit してもよい。ブリッジはGUIスレッドに
属するため、Qt が自動でキュー接続にして安全にマーシャリングする。

JSON文字列を渡すシグナルがあるのは、QWebChannel越しに辞書/配列を素直に
受け渡すため(JS側で JSON.parse する)。
"""

import json
import logging
from typing import Callable, Optional

from PySide6.QtCore import QObject, QTimer, Signal, Slot

logger = logging.getLogger(__name__)

DEMO_KEYWORDS = ["AI", "チャット", "問い合わせ", "議事録", "ガイドライン", "研修", "社員", "活用", "セキュリティ", "共有"]
DEMO_SUMMARY = {
    "heading": "社内AI活用 3つの提案",
    "lead": "まず安全に使える土台を整え、効果の見えやすい業務から広げていく。",
    "points": [
        {
            "title": "利用ガイドラインを先に整える",
            "detail": "入力してよい情報の区分、使ってよいツール、出力の確認手順を1枚にまとめて全社に示す。迷いなく使える状態を作ることで、現場の利用の心理的ハードルと情報漏えいのリスクを同時に下げる。",
            "evidence": "何を入れてよいかわからず使い控えている、という声が複数出ていた",
            "next_step": "情報区分ごとの可否表を作り、法務・情シスに確認する",
        },
        {
            "title": "問い合わせ対応から試す",
            "detail": "社内の定型的な問い合わせにAIで回答案を作り、担当者が確認して返す運用を小さく始める。対応時間を記録して効果を数字で示し、次に広げる業務を選ぶ判断材料にする。",
            "evidence": "問い合わせ対応の工数が重く、回答の質もばらつくという課題が挙がっていた",
            "next_step": "対象にする問い合わせの種類を3つに絞って試行する",
        },
        {
            "title": "使い方を共有する場を作る",
            "detail": "部署ごとにうまくいったプロンプトや失敗例を持ち寄る場を月1回設け、社内チャットにも事例を蓄積する。詳しい人に知識が偏るのを防ぎ、活用の裾野を広げる。",
            "evidence": "使いこなしている人とそうでない人の差が大きい、という指摘があった",
            "next_step": "社内チャットに事例共有のチャンネルを作る",
        },
    ],
}


DEMO_SUMMARY_EN = {
    "heading": "3 Proposals for Internal AI Use",
    "lead": "Build a safe foundation first, then expand to tasks where the impact is easy to see.",
    "points": [
        {"title": "Set usage guidelines first", "detail": "Summarize what data may be entered, which tools are allowed, and how to check outputs on one page for the whole company.", "evidence": "Several people said they hold back because they don't know what they may enter.", "next_step": "Draft an allow/deny table by data category and check it with Legal and IT."},
        {"title": "Start with inquiry handling", "detail": "Start small: AI drafts replies to routine inquiries and staff review them before sending. Record handling time to show the effect.", "evidence": "Inquiry handling is heavy and answer quality varies.", "next_step": "Pilot with three inquiry types."},
        {"title": "Create a place to share usage", "detail": "Hold a monthly session to share prompts that worked and failures, and collect examples in the company chat.", "evidence": "The gap between heavy users and others is large.", "next_step": "Create a channel for sharing examples in the company chat."},
    ],
}


class OverlayBridge(QObject):
    # ---- Python -> JS（シグナル） ----
    transcriptAppended = Signal(str, str)   # 本文, 時刻("HH:MM:SS")
    manualSummaryUpdated = Signal(str)
    conversationUpdated = Signal(str)      # JSON: {state, turn?, question?, text?, message?}
    analysisUpdated = Signal(str)           # JSON: {summary, action_items, facilitation_moves}
    personasUpdated = Signal(str)           # JSON: [{id, name, emoji, text}, ...] 立場の違う参加者の一言
    translationUpdated = Signal(str)        # JSON: {id, text, en} コメントの英訳
    summaryTranslated = Signal(str)         # JSON: {heading, lead, points:[{title, detail, evidence, next_step}]}
    statusUpdated = Signal(str)             # JSON: {muted, screen_index, screen_total, ...}
    agendaLoaded = Signal(str)              # JSON: [{"text": "...", "index": 0, "minutes": N}, ...]
    agendaNotesUpdated = Signal(str)        # JSON: {"item": "...", "notes": ["...", ...]}

    def __init__(
        self,
        mute_cb: Optional[Callable[[], bool]] = None,
        quit_cb: Optional[Callable[[], None]] = None,
        mask_cb: Optional[Callable[[list], None]] = None,
        parent: Optional[QObject] = None,
    ):
        super().__init__(parent)
        self._mute_cb = mute_cb
        self._quit_cb = quit_cb
        self._mask_cb = mask_cb
        self._summary_cb = None
        self._translate_cb = None
        self._conversation_start_cb = None
        self._conversation_end_cb = None
        self._screen_cb = None
        self._agenda_items: list[str] = []
        self._personas: list[dict] = []

    # 生成後に差し込むためのセッター（ウィンドウ生成がブリッジ生成より後になるため）
    def set_mute_cb(self, cb: Callable[[], bool]) -> None: self._mute_cb = cb
    def set_quit_cb(self, cb: Callable[[], None]) -> None: self._quit_cb = cb
    def set_mask_cb(self, cb: Callable[[list], None]) -> None: self._mask_cb = cb
    def set_screen_cb(self, cb: Callable[[], None]) -> None: self._screen_cb = cb
    def set_summary_cb(self, cb: Callable[[], None]) -> None:
        self._summary_cb = cb

    def set_translate_cb(self, cb: Callable[[], None]) -> None:
        self._translate_cb = cb

    def set_conversation_callbacks(self, start: Callable[[], None], end: Callable[[], None]) -> None:
        self._conversation_start_cb = start
        self._conversation_end_cb = end

    @Slot()
    def startConversation(self) -> None:
        if self._conversation_start_cb:
            self._conversation_start_cb()

    @Slot()
    def endConversation(self) -> None:
        if self._conversation_end_cb:
            self._conversation_end_cb()

    def on_conversation(self, data: dict) -> None:
        self.conversationUpdated.emit(json.dumps(data, ensure_ascii=False))

    @Slot()
    def summarize(self) -> None:
        if self._summary_cb:
            self._summary_cb()
        else:
            self.on_manual_summary({"state": "loading", "keywords": DEMO_KEYWORDS})
            QTimer.singleShot(6000, lambda: self.on_manual_summary({"state": "done", **DEMO_SUMMARY}))

    def on_manual_summary(self, data: dict) -> None:
        self.manualSummaryUpdated.emit(json.dumps(data, ensure_ascii=False))

    @Slot()
    def translateSummary(self) -> None:
        if self._translate_cb:
            self._translate_cb()
        else:
            QTimer.singleShot(1500, lambda: self.on_summary_translation(DEMO_SUMMARY_EN))

    def on_summary_translation(self, data: dict) -> None:
        self.summaryTranslated.emit(json.dumps(data, ensure_ascii=False))

    def on_translation(self, persona_id: str, text: str, en: str) -> None:
        self.translationUpdated.emit(json.dumps({"id": persona_id, "text": text, "en": en}, ensure_ascii=False))

    # ---- NullEventSink 互換: FacilitatorAI から呼ばれる ----
    def on_transcript(self, text: str, ts: str) -> None:
        self.transcriptAppended.emit(text, ts)

    def on_state(self, state: str) -> None:
        pass

    def on_ai_sentence(self, text: str) -> None:
        pass

    def on_ai_done(self, full_text: str) -> None:
        pass

    def on_analysis(self, data: dict) -> None:
        self.analysisUpdated.emit(json.dumps(data, ensure_ascii=False))

    def on_personas(self, opinions: list) -> None:
        # JS接続前に届いた分を取りこぼさないよう最新状態を保持する（requestPersonas で再送）
        self._personas = opinions
        self.personasUpdated.emit(json.dumps(opinions, ensure_ascii=False))

    def on_agenda_item(self, text: str) -> None:
        pass

    def on_agenda_notes(self, item: str, notes: list) -> None:
        payload = {"item": item, "notes": notes}
        self.agendaNotesUpdated.emit(json.dumps(payload, ensure_ascii=False))

    def on_topics_updated(self, topics: list) -> None:
        pass

    def on_timekeeper_announce(self, text: str, kind: str) -> None:
        pass

    def load_agenda(self, meta: list[dict]) -> None:
        """アジェンダのメタデータ（text/index/minutes）を保持し、要求があれば即送信する。"""
        self._agenda_items = meta
        self._emit_agenda()

    def _emit_agenda(self) -> None:
        if not self._agenda_items:
            return
        self.agendaLoaded.emit(json.dumps(self._agenda_items, ensure_ascii=False))

    def push_status(self, status: dict) -> None:
        """ウィンドウのタイマーから定期的に呼ぶ（mic/経過時間/録音状態など）。"""
        self.statusUpdated.emit(json.dumps(status, ensure_ascii=False))

    # ---- JS -> Python（スロット） ----
    @Slot(result=bool)
    def toggleMute(self) -> bool:
        """ミュート切替。新しいミュート状態を返す。"""
        if self._mute_cb:
            return bool(self._mute_cb())
        return False

    @Slot()
    def cycleScreen(self) -> None:
        """オーバーレイを次のディスプレイへ移動する。"""
        if self._screen_cb:
            self._screen_cb()

    @Slot()
    def requestPersonas(self) -> None:
        """各ペルソナの最新状態を要求する（JS接続時の初期化に使う）。

        バックエンドは接続前に名簿を送ることがあるため、ここで取り戻せるようにする。
        """
        if self._personas:
            self.personasUpdated.emit(json.dumps(self._personas, ensure_ascii=False))

    @Slot()
    def requestAgenda(self) -> None:
        """アジェンダ項目を要求する（JS接続時の初期化に使う）。"""
        self._emit_agenda()

    @Slot()
    def quit(self) -> None:
        if self._quit_cb:
            self._quit_cb()

    @Slot(str)
    def reportMaskRects(self, rects_json: str) -> None:
        """JSが送る各操作領域の矩形（CSS px）を受け取り、ウィンドウのマスク更新へ渡す。

        rects_json は [{"x":..,"y":..,"w":..,"h":..}, ...]。
        """
        if not self._mask_cb:
            return
        try:
            rects = json.loads(rects_json)
        except (json.JSONDecodeError, ValueError):
            logger.warning("[Bridge] reportMaskRects: JSON解析失敗")
            return
        if isinstance(rects, list):
            self._mask_cb(rects)
