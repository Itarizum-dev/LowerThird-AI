"""配信枠オーバーレイのウィンドウ（PySide6）。

- 全画面・枠なし・常に最前面・背景透明
- 中央は透明な穴。`setMask` で .hit 要素の矩形だけを窓形状にし、
  それ以外（中央）はクリックが背面アプリへ透過する。
- qwebchannel.js は qrc から読んで DocumentCreation で注入する
  （file:// ページから <script> 参照しなくて済む）。
- QTimer でミュート状態などのステータスを定期送信する。
"""

import json
import logging
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import Qt, QUrl, QFile, QIODevice, QTimer
from PySide6.QtGui import QRegion, QGuiApplication
from PySide6.QtWidgets import QWidget, QVBoxLayout
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEngineScript, QWebEnginePage
from PySide6.QtWebChannel import QWebChannel  # noqa: F401  (import で qrc リソース登録)

from .bridge import OverlayBridge
from ..config import CHARACTER_DIR, OVERLAY_SCREEN

logger = logging.getLogger(__name__)

UI_DIR = Path(__file__).parent / "ui"


class _Page(QWebEnginePage):
    """JSのconsole出力をPython側のログへ流す（デバッグ用）。"""

    def javaScriptConsoleMessage(self, level, message, line, source):
        logger.info("[JS] %s (%s:%d)", message, Path(source).name if source else "?", line)


class OverlayWindow(QWidget):
    def __init__(self, bridge: OverlayBridge):
        super().__init__()
        self._bridge = bridge
        self._on_close: Optional[Callable[[], None]] = None
        self._status_provider: Optional[Callable[[], dict]] = None

        self._last_mask_bbox = None
        self.setWindowTitle("facilitator")
        # Qt.Tool は macOS でアプリ非アクティブ時に隠れてしまうため使わない
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)

        # 表示先ディスプレイ（既定は OVERLAY_SCREEN）。起動後はUIのボタンで切替可能。
        self._screen_index = 0
        self.move_to_screen(OVERLAY_SCREEN)

        bridge.set_screen_cb(self.cycle_screen)

        self.view = QWebEngineView(self)
        self.view.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.view)

        page = _Page(self.view)
        self.view.setPage(page)
        page.setBackgroundColor(Qt.transparent)
        page.loadFinished.connect(lambda ok: logger.info("[Overlay] page loadFinished=%s", ok))

        self._inject_qwebchannel(page)

        self.channel = QWebChannel(page)
        self.channel.registerObject("bridge", bridge)
        page.setWebChannel(self.channel)

        bridge.set_mask_cb(self._apply_mask)

        # 初期はマスクを設定しない（=全面表示）。JSが .hit の矩形を送ってきたら
        # その和集合へ絞り込み、中央をクリックスルーにする。
        self.view.setUrl(QUrl.fromLocalFile(str(UI_DIR / "overlay.html")))

    # ---- qwebchannel.js を注入 ----
    def _inject_qwebchannel(self, page):
        f = QFile(":/qtwebchannel/qwebchannel.js")
        if not f.open(QIODevice.ReadOnly):
            logger.error("qwebchannel.js を qrc から読めませんでした")
            return
        try:
            src = bytes(f.readAll()).decode("utf-8")
        finally:
            f.close()
        script = QWebEngineScript()
        script.setName("qwebchannel")
        script.setInjectionPoint(QWebEngineScript.DocumentCreation)
        script.setWorldId(QWebEngineScript.MainWorld)
        script.setRunsOnSubFrames(False)
        character_url = json.dumps(CHARACTER_DIR.as_uri() + "/")
        script.setSourceCode(f"window.lowerThirdCharacterDir = {character_url};\n{src}")
        page.scripts().insert(script)

    # ---- JS から届く .hit 矩形でマスクを更新 ----
    def _apply_mask(self, rects: list):
        region = QRegion()
        for r in rects:
            try:
                region = region.united(
                    QRegion(int(r["x"]), int(r["y"]), int(r["w"]), int(r["h"]))
                )
            except (KeyError, TypeError, ValueError):
                continue
        if region.isEmpty():
            self.clearMask()
            return
        br = region.boundingRect()
        bbox = (br.x(), br.y(), br.width(), br.height())
        if bbox != self._last_mask_bbox:  # 毎秒のログ抑制（変化時のみ）
            self._last_mask_bbox = bbox
            logger.info("[Overlay] mask %d rects, bbox=%s", len(rects), bbox)
        self.setMask(region)

    # ---- マルチディスプレイ ----
    def move_to_screen(self, index: int):
        """指定ディスプレイ（availableGeometry）へオーバーレイを移動する。"""
        screens = QGuiApplication.screens()
        if not screens:
            return
        index = max(0, min(int(index), len(screens) - 1))
        self._screen_index = index
        screen = screens[index]
        handle = self.windowHandle()
        if handle is not None:  # show 後はDPI整合のため screen も明示
            handle.setScreen(screen)
        self.setGeometry(screen.availableGeometry())
        # 旧座標のマスクで欠けないよう一旦解除（JSのresizeで再報告される）
        self.clearMask()
        self._last_mask_bbox = None
        logger.info("[Overlay] move to screen %d/%d (%s)", index + 1, len(screens), screen.name())

    def cycle_screen(self):
        total = len(QGuiApplication.screens())
        if total > 1:
            self.move_to_screen((self._screen_index + 1) % total)

    # ---- ステータス定期送信 ----
    def start_status_timer(self, status_provider: Callable[[], dict], interval_ms: int = 1000):
        self._status_provider = status_provider
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._push_status)
        self._timer.start(interval_ms)

    def _push_status(self):
        if not self._status_provider:
            return
        try:
            status = self._status_provider()
        except Exception as e:  # provider 側の一時的失敗で落とさない
            logger.debug("status provider error: %s", e)
            return
        # 画面情報を付与（UIが切替ボタンの表示/番号を更新する。毎回算出するのでホットプラグにも追従）
        screens = QGuiApplication.screens()
        if self._screen_index >= len(screens):  # ディスプレイ取り外し時は先頭へ
            self.move_to_screen(0)
        status["screen_index"] = self._screen_index
        status["screen_total"] = len(screens)
        self._bridge.push_status(status)

    # ---- 終了処理 ----
    def set_on_close(self, cb: Callable[[], None]):
        self._on_close = cb

    def closeEvent(self, event):
        if self._on_close:
            self._on_close()
        super().closeEvent(event)
