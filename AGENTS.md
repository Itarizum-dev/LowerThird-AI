# Repository Guidelines

## Project Structure & Module Organization

- `facilitator/` contains the application package and orchestration logic.
- `facilitator/meeting/` contains agenda, analysis, facilitation, personas, and session records.
- `facilitator/audio/` handles capture, VAD, speech routing, and STT.
- `facilitator/clients/` connects to Qwen-compatible APIs, VoiceVox, and translation.
- `facilitator/overlay/` contains the PySide6 window, Qt bridge, and `ui/` HTML/CSS/JavaScript assets.
- `docs/` contains user configuration, operations, and development guides.
- `tests/` contains pytest tests grouped under `audio/`, `meeting/`, `clients/`, and `overlay/`; shared tests stay at the root.
- `deploy/voicevox/` contains the server-side VoiceVox deployment compose file; `docker-compose.yml` is the local service setup.
- `agenda-sample.txt` is the example meeting agenda.

Meeting data under `data/`, personal agendas, `.env`, and character images under `assets/character/` (only `.gitkeep` is tracked) are intentionally ignored. Never commit recordings, credentials, or licensed character assets.

## Build, Test, and Development Commands

Use Python 3.11–3.13. Initial setup is:

```bash
./setup.sh                 # create .venv, install dependencies, copy .env.example
uv sync                    # reproduce the locked environment
./start.sh                 # start Docker services and launch the overlay
```

For development without the full launcher:

```bash
.venv/bin/python -m facilitator --headless
.venv/bin/python -m facilitator --demo
.venv/bin/python -m facilitator --demo --session data/sessions/session_XXXX.txt
.venv/bin/pytest
```

Use `--demo` for UI work without backend services; add `--session FILE` to generate the real 「まとめ」 summary from a saved transcript (needs Qwen only). When dependencies change, update `uv.lock` and `requirements.txt` with `uv lock` and `uv export --no-hashes --no-emit-project -o requirements.txt`.

## Coding Style & Naming Conventions

Follow standard Python style: four-space indentation, `snake_case` functions and modules, `PascalCase` classes, and uppercase constants. Keep core modules independent of PySide6 where practical so they remain testable. Use relative imports within `facilitator/` subpackages. Front-end JavaScript uses `camelCase`; preserve the existing `.hit` click-through convention for interactive overlay elements.

No formatter or linter is configured; match surrounding code and comment only non-obvious threading, audio, or UI behavior.

## Testing Guidelines

Tests use pytest and are named `tests/<area>/test_<feature>.py` (shared tests may stay in `tests/`); functions use `test_<behavior>`. Run the full suite before submitting, then target affected tests during iteration, for example `.venv/bin/pytest tests/meeting/test_session_manager.py::test_name`. Avoid requiring live STT, VoiceVox, or Qwen services by using fixtures and fakes.

## Commit & Pull Request Guidelines

Recent commits use concise imperative summaries (for example, `Add ...`, `Optimize ...`, `Clarify ...`) without a required prefix. Keep commits focused and explain user-visible or architectural effects in the body when needed.

Pull requests should describe the behavior changed, list validation commands, call out `.env` or Docker changes, and include screenshots or a recording for overlay/UI changes. Mention platform or external-service assumptions and link related issues.

## Security & Configuration Tips

Store endpoints, credentials, and TLS settings in `.env`; use `.env.example` for shareable defaults. Treat transcripts, pending audio, and summaries as sensitive. Avoid insecure TLS options except for deliberate local or internal testing.
