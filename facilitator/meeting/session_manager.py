"""セッション管理 - ファイルベースの会話保存"""

import re
from pathlib import Path
from datetime import datetime
from ..config import SESSIONS_DIR


SESSION_LINE_RE = re.compile(r'^\[[^\]]+\]\s+([^:]+):\s+(.*)')


class SessionStore:
    """1セッションの読み書きをまとめる薄いストレージ境界。"""

    def __init__(self, filepath: str | Path):
        self.path = Path(filepath)

    def append(self, text: str, speaker: str = "user") -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(f"\n[{timestamp}] {speaker}: {text}\n")

    def read(self) -> str:
        if not self.path.exists():
            return ""
        return self.path.read_text(encoding="utf-8")

    def read_last_lines(self, n: int = 50) -> str:
        if not self.path.exists():
            return ""
        if n <= 0:
            return ""

        # Read backward in byte blocks so analysis only reads the context it
        # needs, even when a meeting session has grown large. Newline is an
        # ASCII byte and cannot occur inside a UTF-8 continuation sequence.
        block_size = 8192
        with self.path.open("rb") as stream:
            stream.seek(0, 2)
            remaining = stream.tell()
            blocks = []
            newline_count = 0
            while remaining > 0 and newline_count < n:
                size = min(block_size, remaining)
                remaining -= size
                stream.seek(remaining)
                block = stream.read(size)
                blocks.append(block)
                newline_count += block.count(b"\n")

        data = b"".join(reversed(blocks))
        # The session may be appended to by another thread while this tail is
        # being read. If the read lands between bytes of a multibyte UTF-8
        # character, keep the available context and replace that partial
        # character instead of terminating the analysis thread.
        return b"".join(data.splitlines(keepends=True)[-n:]).decode("utf-8", errors="replace")

    def line_count(self) -> int:
        if not self.path.exists():
            return 0
        with self.path.open(encoding="utf-8") as stream:
            return sum(1 for _ in stream)

    def read_before_line(self, line_offset: int, n: int = 50) -> str:
        if not self.path.exists():
            return ""
        with self.path.open(encoding="utf-8") as stream:
            lines = list(stream)[:line_offset]
        return "".join(lines[-n:])


def extract_user_texts(lines: list[str]) -> list[str]:
    """セッション行から user 発話本文だけを取り出す。"""
    texts: list[str] = []
    for line in lines:
        match = SESSION_LINE_RE.match(line.strip())
        if not match:
            continue
        speaker = match.group(1).strip().lower()
        text = match.group(2).strip()
        if speaker == "user" and text:
            texts.append(text)
    return texts


def generate_session_id() -> str:
    """新しいセッションIDを生成 (session_0001, session_0002, ...)"""
    existing = list(SESSIONS_DIR.glob("session_*.txt"))
    if not existing:
        return "session_0001"
    max_num = 0
    for f in existing:
        try:
            num = int(f.stem.split("_")[1])
            max_num = max(max_num, num)
        except (IndexError, ValueError):
            pass
    return f"session_{max_num + 1:04d}"


def create_session() -> tuple[str, str]:
    """新しいセッションを作成し、ファイルパスを返す"""
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    session_id = generate_session_id()
    filepath = SESSIONS_DIR / f"{session_id}.txt"
    filepath.touch()
    return str(filepath), session_id


def get_current_session_path() -> str:
    """最新のセッションファイルパスを返す。なければ新規作成"""
    existing = sorted(SESSIONS_DIR.glob("session_*.txt"))
    if existing:
        return str(existing[-1])
    return create_session()[0]


def get_latest_session_id() -> str | None:
    """最新のセッションIDを返す"""
    existing = sorted(SESSIONS_DIR.glob("session_*.txt"))
    if existing:
        return existing[-1].stem
    return None


def append_to_session(filepath: str, text: str, speaker: str = "user") -> None:
    """セッションファイルに追記"""
    SessionStore(filepath).append(text, speaker)


def read_session(filepath: str) -> str:
    """セッションファイルの内容を全文読む"""
    return SessionStore(filepath).read()


def read_last_n_lines(filepath: str, n: int = 50) -> str:
    """セッションファイルの最後のN行を読む（会話履歴として使用）"""
    return SessionStore(filepath).read_last_lines(n)
