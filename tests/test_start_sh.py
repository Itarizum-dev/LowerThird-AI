import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


class StartShTests(unittest.TestCase):
    def test_existing_local_stt_skips_docker(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copy(Path(__file__).resolve().parents[1] / "start.sh", root / "start.sh")
            (root / ".env").write_text(
                "STT_HOST=localhost\nSTT_PORT=9090\nSTT_PATH=/ws\n"
                "STT_START_LOCAL=false\nTTS_ENABLED=false\n"
            )
            (root / ".venv/bin").mkdir(parents=True)
            (root / ".venv/bin/python").write_text("#!/bin/sh\necho APP_STARTED\n")
            (root / ".venv/bin/python").chmod(0o755)
            (root / "bin").mkdir()
            (root / "bin/nc").write_text("#!/bin/sh\nexit 0\n")
            (root / "bin/nc").chmod(0o755)
            (root / "bin/docker").write_text("#!/bin/sh\necho DOCKER_STARTED\n")
            (root / "bin/docker").chmod(0o755)

            result = subprocess.run(
                ["bash", str(root / "start.sh")],
                text=True,
                capture_output=True,
                timeout=5,
                env={"PATH": f"{root / 'bin'}:{os.defpath}"},
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("APP_STARTED", result.stdout)
            self.assertNotIn("DOCKER_STARTED", result.stdout)

    def test_existing_local_voicevox_skips_docker(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copy(Path(__file__).resolve().parents[1] / "start.sh", root / "start.sh")
            (root / ".env").write_text(
                "STT_HOST=remote.example\nSTT_PORT=9090\nSTT_START_LOCAL=false\n"
                "TTS_ENABLED=true\nVOICEVOX_URL=http://localhost:50021\n"
                "VOICEVOX_START_LOCAL=false\n"
            )
            (root / ".venv/bin").mkdir(parents=True)
            (root / ".venv/bin/python").write_text("#!/bin/sh\necho APP_STARTED\n")
            (root / ".venv/bin/python").chmod(0o755)
            (root / "bin").mkdir()
            (root / "bin/nc").write_text("#!/bin/sh\nexit 0\n")
            (root / "bin/nc").chmod(0o755)
            (root / "bin/curl").write_text("#!/bin/sh\nexit 0\n")
            (root / "bin/curl").chmod(0o755)
            (root / "bin/docker").write_text("#!/bin/sh\necho DOCKER_STARTED\n")
            (root / "bin/docker").chmod(0o755)

            result = subprocess.run(
                ["bash", str(root / "start.sh")],
                text=True,
                capture_output=True,
                timeout=5,
                env={"PATH": f"{root / 'bin'}:{os.defpath}"},
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("APP_STARTED", result.stdout)
            self.assertIn("既存VoiceVox", result.stdout)
            self.assertNotIn("DOCKER_STARTED", result.stdout)

    def test_managed_stt_waits_for_reazonspeech_before_starting_gui(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copy(Path(__file__).resolve().parents[1] / "start.sh", root / "start.sh")
            (root / ".env").write_text("STT_START_LOCAL=true\nTTS_ENABLED=false\n")
            for name, command in (
                (".venv/bin/python", 'echo "APP_STARTED $*"'),
                ("bin/docker", 'echo "DOCKER $*"'),
                ("bin/nc", "exit 1"),
            ):
                executable = root / name
                executable.parent.mkdir(parents=True, exist_ok=True)
                executable.write_text(f"#!/bin/sh\n{command}\n")
                executable.chmod(0o755)

            result = subprocess.run(
                ["bash", str(root / "start.sh"), "--headless"],
                text=True,
                capture_output=True,
                timeout=5,
                env={"PATH": f"{root / 'bin'}:{os.defpath}"},
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(
                "DOCKER compose up --wait --wait-timeout 1800 reazonspeech-server",
                result.stdout,
            )
            self.assertIn("APP_STARTED -m facilitator --headless", result.stdout)
