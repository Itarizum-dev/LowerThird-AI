import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("settings, expected", [
    ("", ["http://127.0.0.1:8080/v1/", "", 60, "dummy"]),
    (
        "QWEN_API_BASE=http://localhost:9999/v1\nQWEN_MODEL=qwen-test\n"
        "QWEN_READ_TIMEOUT=37\nQWEN_API_KEY=legacy-test-key\n",
        ["http://localhost:9999/v1/", "qwen-test", 37, "legacy-test-key"],
    ),
    (
        "QWEN_API_BASE=http://localhost:9999/v1\nQWEN_MODEL=qwen-test\n"
        "QWEN_READ_TIMEOUT=37\nQWEN_API_KEY=legacy-test-key\n"
        "LLM_API_BASE=http://localhost:8088/v1\nLLM_MODEL=other-test\n"
        "LLM_READ_TIMEOUT=21\nLLM_API_KEY=\n",
        ["http://localhost:8088/v1/", "other-test", 21, "dummy"],
    ),
])
def test_llm_settings_reach_the_openai_client(tmp_path, settings, expected):
    (tmp_path / ".env").write_text(settings)
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("LLM_", "QWEN_")) and key != "PYTHON_DOTENV_DISABLED"}
    env["PYTHONPATH"] = str(ROOT)
    result = subprocess.run(
        [sys.executable, "-c", """
import json
from facilitator.clients.qwen_client import QwenClient

llm = QwenClient()
print(json.dumps([str(llm.client.base_url), llm.model, llm.client.timeout.read, llm.client.api_key]))
"""],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(result.stdout) == expected


@pytest.mark.parametrize("settings, direct_env, expected", [
    (
        "LLM_API_BASE=http://localhost:8088/v1\nLLM_API_KEY=from-settings\n"
        "LLM_API_KEY_FILE=key.txt\nLLM_TLS_INSECURE=true\nLLM_CA_CERT=/tmp/llm-ca.pem\n",
        {},
        ["from-file", True, "/tmp/llm-ca.pem"],
    ),
    (
        "QWEN_API_KEY=legacy-key\nQWEN_TLS_INSECURE=yes\nQWEN_CA_CERT=/tmp/qwen-ca.pem\n",
        {},
        ["legacy-key", True, "/tmp/qwen-ca.pem"],
    ),
    (
        "QWEN_API_KEY=legacy-key\nQWEN_TLS_INSECURE=true\nQWEN_CA_CERT=/tmp/legacy.pem\n",
        {"LLM_TLS_INSECURE": "false", "LLM_CA_CERT": "/tmp/generic.pem"},
        ["legacy-key", False, "/tmp/generic.pem"],
    ),
])
def test_llm_secret_files_and_tls_aliases(tmp_path, settings, direct_env, expected):
    (tmp_path / ".env").write_text(settings, encoding="utf-8")
    (tmp_path / "key.txt").write_text("from-file\n", encoding="utf-8")
    env = {
        key: value for key, value in os.environ.items()
        if not key.startswith(("LLM_", "QWEN_"))
        and key != "PYTHON_DOTENV_DISABLED"
    }
    env.update(direct_env)
    env["PYTHONPATH"] = str(ROOT)
    result = subprocess.run(
        [sys.executable, "-c", """
import json
from facilitator.config import LLM_API_KEY, LLM_TLS_INSECURE, LLM_CA_CERT
print(json.dumps([LLM_API_KEY, LLM_TLS_INSECURE, LLM_CA_CERT]))
"""],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(result.stdout) == expected
