import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_help_does_not_load_configuration(tmp_path):
    env = {**os.environ, "STT_PORT": "invalid", "PYTHONPATH": str(PROJECT_ROOT)}
    result = subprocess.run(
        [sys.executable, "-m", "facilitator", "--help"],
        cwd=tmp_path, env=env, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "--demo" in result.stdout
    assert "--headless" in result.stdout


def test_installed_runtime_uses_user_settings_and_writable_data(tmp_path):
    site_packages = tmp_path / "site-packages"
    shutil.copytree(PROJECT_ROOT / "facilitator", site_packages / "facilitator")
    work = tmp_path / "work"
    work.mkdir()
    home = tmp_path / "home"
    if sys.platform == "darwin":
        support = home / "Library" / "Application Support" / "LowerThird-AI"
        data = support / "data"
    else:
        support = home / ".config" / "lowerthird-ai"
        data = home / ".local" / "share" / "lowerthird-ai"
    support.mkdir(parents=True)
    (support / ".env").write_text("STT_HOST=user-settings\n", encoding="utf-8")
    env = {"HOME": str(home), "PYTHONPATH": str(site_packages)}
    read_paths = """
import json
from facilitator.config import CHARACTER_DIR, DATA_DIR, STT_HOST, SUMMARY_DIR
from facilitator.audio.silero_vad import MODEL_PATH
from facilitator.meeting.session_manager import create_session
print(json.dumps([STT_HOST, str(DATA_DIR), str(SUMMARY_DIR), str(MODEL_PATH), str(CHARACTER_DIR), create_session()[0]]))
"""

    def run(config):
        result = subprocess.run(
            [sys.executable, "-c", read_paths],
            cwd=work, env=config, capture_output=True, text=True,
        )
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    assert run(env)[0] == "user-settings"
    assert (data / "sessions" / "session_0001.txt").is_file()

    (work / ".env").write_text("STT_HOST=working-directory\n", encoding="utf-8")
    assert run(env)[0] == "working-directory"

    custom_data = tmp_path / "custom"
    assert run({**env, "STT_HOST": "process", "LOWERTHIRD_DATA_DIR": str(custom_data)}) == [
        "process",
        str(custom_data),
        str(custom_data / "summary"),
        str(custom_data / "models" / "silero-vad-v5.1.2.onnx"),
        str(custom_data / "assets" / "character"),
        str(custom_data / "sessions" / "session_0001.txt"),
    ]
    assert (custom_data / "sessions" / "session_0001.txt").is_file()
    assert not (site_packages / "data").exists()


def test_init_writes_starters_and_preserves_existing_settings(tmp_path):
    env = {**os.environ, "STT_PORT": "invalid", "PYTHONPATH": str(PROJECT_ROOT)}
    personal_settings = tmp_path / ".env"
    personal_settings.write_text("STT_HOST=example.invalid\n", encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "facilitator", "--init"],
        cwd=tmp_path, env=env, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert personal_settings.read_text(encoding="utf-8") == "STT_HOST=example.invalid\n"
    for name in ("docker-compose.yml", "agenda-sample.txt"):
        assert (tmp_path / name).read_bytes() == (PROJECT_ROOT / name).read_bytes()

    personal_settings.unlink()
    result = subprocess.run(
        [sys.executable, "-m", "facilitator", "--init"],
        cwd=tmp_path, env=env, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert personal_settings.read_bytes() == (PROJECT_ROOT / ".env.example").read_bytes()
