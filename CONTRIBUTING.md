# Contributing to OpenReview Tracker

> Issues and Pull Requests are welcome in both **English** and **简体中文**（欢迎使用英文或中文提交 Issue 与 PR）。

Thank you for helping improve **OpenReview Tracker**! This guide covers project principles, local setup, required checks, and PR expectations.

---

## Core Project Principles

Before writing code, please keep two non-negotiable rules in mind:

1. **Venue-Agnostic Dynamic Score Engine (No Per-Conference Hardcoding)**
   Score discovery and parsing (`backend/app/score_parser.py`) must remain conference-agnostic, relying on OpenReview Invitation schemas, structured option formats, and general heuristics. Pull requests that hardcode single-conference or single-year branches (for example, special-casing one specific venue ID) will not be accepted. If a new venue exposes an unseen field pattern, generalize the schema/heuristic logic and add anonymized regression tests in `tests/`.
2. **Strict Privacy & Secret Hygiene**
   Never commit real paper IDs, double-blind submission metadata, OpenReview credentials, TOTP secrets, session tokens, notification keys, `.env` files, SQLite databases, or build artifacts. Code must never echo plaintext passwords, secrets, or tokens in API responses, error payloads, or logs.

---

## Local Development Setup

### Prerequisites

- **Python 3.12+** with [`uv`](https://docs.astral.sh/uv/)
- **Node.js 22+** with `npm`
- **Rust toolchain** (`rustup` / `cargo`) — required only when working on the Tauri v2 desktop shell

### 1. Backend (`backend/` with `uv`)

```bash
cd backend
uv sync --frozen

# Run FastAPI + background worker in hot-reload mode with an isolated dev data dir
MONITOR_DATA_DIR=/tmp/openreview-tracker-dev \
  PYTHONPATH=. .venv/bin/python -m uvicorn app.monitor_web:app --reload --port 8000
```

### 2. Frontend (`monitor-ui/`)

```bash
cd monitor-ui
npm ci
npm run dev
```

Vite serves the UI at `http://127.0.0.1:5173` and proxies API requests to `http://127.0.0.1:8000`.

### 3. Desktop Shell (`desktop/` with Tauri v2)

```bash
# 1. Build production SPA assets into backend/app/static/monitor/
(cd monitor-ui && npm ci && npm run build)

# 2. Build the --onedir Python sidecar into desktop/src-tauri/resources/sidecar/
uv run --project backend --with pyinstaller python scripts/build_sidecar.py --mode onedir

# 3. Verify or package the Tauri v2 desktop app
cargo check --manifest-path desktop/src-tauri/Cargo.toml
cd desktop && npx @tauri-apps/cli@2 build
```

---

## Required Checks Before Opening a PR

Please run the relevant verification suites locally (CI runs all of these):

```bash
# Backend unit & runtime tests
PYTHONPATH=backend backend/.venv/bin/python -B -m unittest discover -s tests -v

# Frontend typecheck, Vitest unit tests & production build
cd monitor-ui && npm run typecheck && npm test && npm run build

# Desktop Rust check & unit tests (when touching desktop/ or sidecar wiring)
cd desktop/src-tauri && cargo check && cargo test
```

---

## Commit & Pull Request Guidelines

- **Conventional Commits**: Use clear, scoped prefixes such as:
  - `feat:` — new user-facing capability
  - `fix:` — bug fix
  - `docs:` — documentation or translation updates
  - `refactor:` — internal restructuring without behavior changes
  - `chore:` — tooling, CI, or dependency updates
  - `test:` — adding or strengthening tests
- **Small, Single-Purpose PRs**: Keep each PR focused on one logical change so reviews stay fast and thorough.
- **Tests & Edge Cases**: Include unit tests for bug fixes and new parsing, auth, notification, or UI behaviors.
- **Bilingual Consistency**: When modifying user-facing UI text or major docs, update both English and Simplified Chinese (`en` / `zh`) strings or documentation files (`README.md` / `README_zh.md`, `docs/deployment.md` / `docs/deployment_zh.md`).
- **UI Screenshots**: Attach before/after screenshots or a short recording for visual or layout changes.

---

## Security Vulnerabilities

Please **do not** disclose security issues in public Issues or PRs. Follow the private reporting process in [SECURITY.md](SECURITY.md).
