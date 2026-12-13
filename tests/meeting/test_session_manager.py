import os
import tempfile
import pytest
from pathlib import Path
from unittest.mock import patch


def test_append_and_read(tmp_path):
    from facilitator.meeting.session_manager import append_to_session, read_session, read_last_n_lines

    p = str(tmp_path / "session.txt")
    append_to_session(p, "hello", speaker="user")
    append_to_session(p, "world", speaker="AI")

    content = read_session(p)
    assert "user: hello" in content
    assert "AI: world" in content


def test_read_last_n_lines(tmp_path):
    from facilitator.meeting.session_manager import append_to_session, read_last_n_lines

    p = str(tmp_path / "session.txt")
    for i in range(10):
        append_to_session(p, f"line{i}", speaker="user")

    result = read_last_n_lines(p, n=4)
    assert "line9" in result
    assert "line0" not in result


def test_generate_session_id(tmp_path):
    with patch("facilitator.meeting.session_manager.SESSIONS_DIR", tmp_path):
        from facilitator.meeting.session_manager import generate_session_id
        assert generate_session_id() == "session_0001"

        (tmp_path / "session_0003.txt").touch()
        assert generate_session_id() == "session_0004"


def test_read_nonexistent():
    from facilitator.meeting.session_manager import read_session, read_last_n_lines
    assert read_session("/nonexistent/path.txt") == ""
    assert read_last_n_lines("/nonexistent/path.txt") == ""


def test_session_store_owns_session_file_operations(tmp_path):
    from facilitator.meeting.session_manager import SessionStore

    store = SessionStore(tmp_path / "session.txt")
    store.append("最初の発話", speaker="user")
    store.append("応答", speaker="AI")

    assert "user: 最初の発話" in store.read()
    assert "AI: 応答" in store.read_last_lines(2)
    assert store.line_count() == 4
    assert "最初の発話" in store.read_before_line(2)
    assert "応答" not in store.read_before_line(2)


def test_extract_user_texts_is_available_with_session_storage():
    from facilitator.meeting.session_manager import extract_user_texts

    assert extract_user_texts([
        "[10:00:00] user: 発話",
        "[10:00:01] AI: 応答",
        "壊れた行",
    ]) == ["発話"]
