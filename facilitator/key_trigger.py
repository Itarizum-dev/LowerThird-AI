"""ターミナル標準入力によるトリガー

キー押下でAIファシリテーターの割り込みを発火させる。
macOSのグローバルホットキー(Cocoa)と違い Accessibility 権限が不要で、
アプリを起動したターミナルにフォーカスがある状態でキーを押すだけで動作する。
録音などの処理は別スレッドで継続する。
"""

import sys
import select
import termios
import tty
import threading
import logging

from .config import TRIGGER_KEY

logger = logging.getLogger(__name__)

# キー名 -> 受理する入力文字（複数可）
_KEY_ALIASES = {
    "enter": ("\r", "\n"),
    "return": ("\r", "\n"),
    "space": (" ",),
    "tab": ("\t",),
}


class KeyTrigger:
    """ターミナルのキー入力を監視し、指定キーでコールバックを呼ぶ。"""

    def __init__(self, trigger_key: str = TRIGGER_KEY):
        self.trigger_key = trigger_key.strip().lower()
        self._accept = _KEY_ALIASES.get(self.trigger_key, (self.trigger_key,))
        self._callback = None
        self._is_running = False
        self._thread = None

    def set_callback(self, callback):
        """キー検出時に引数なしで呼ばれるコールバックを設定"""
        self._callback = callback

    def start(self):
        """キー監視を別スレッドで開始"""
        self._is_running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        logger.info(f"[KeyTrigger] 監視開始: '{self.trigger_key}' キーでファシリテーション割り込み")

    def stop(self):
        """キー監視を停止"""
        self._is_running = False

    def _run(self):
        if not sys.stdin.isatty():
            logger.warning("[KeyTrigger] 標準入力がTTYではないため行入力モードで待機します")
            self._run_line_mode()
            return

        fd = sys.stdin.fileno()
        old_attrs = termios.tcgetattr(fd)
        try:
            # cbreak は ISIG を残すので Ctrl+C は通常どおり SIGINT として届く
            tty.setcbreak(fd)
            while self._is_running:
                # stop() を 0.2 秒ごとにポーリングしつつ入力を待機
                ready, _, _ = select.select([sys.stdin], [], [], 0.2)
                if not ready:
                    continue
                ch = sys.stdin.read(1)
                if ch in self._accept:
                    self._fire()
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old_attrs)

    def _run_line_mode(self):
        """TTY でない場合のフォールバック（1行 = 1トリガー）"""
        while self._is_running:
            ready, _, _ = select.select([sys.stdin], [], [], 0.2)
            if not ready:
                continue
            line = sys.stdin.readline()
            if not line:
                break
            self._fire()

    def _fire(self):
        if self._callback:
            self._callback()
