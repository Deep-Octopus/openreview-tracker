<div align="center">

<img src="assets/logo.svg" alt="OpenReview Tracker Logo" width="88" height="88" />

# OpenReview Tracker

**A local-first & self-hosted OpenReview monitor and review-tracking workbench.**<br/>
Track paper reviews, multi-dimensional score trajectories, decisions, and conference deadlines across ICLR, NeurIPS, ICML, ACL ARR, AAAI, and any OpenReview venue—right from your macOS Menu Bar, Windows System Tray, or a one-click cloud container.

<p>
  <strong>English</strong> ·
  <a href="README_zh.md">简体中文</a> ·
  <a href="docs/deployment.md">Cloud &amp; Self-Hosting Guide</a> ·
  <a href="https://github.com/yudaleng/openreview-tracker/releases">Releases</a>
</p>

<p>
  <a href="https://github.com/yudaleng/openreview-tracker/releases"><img src="https://img.shields.io/badge/release-v0.1.0-356750?style=flat-square" alt="Release v0.1.0" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-2563eb?style=flat-square" alt="MIT License" /></a>
  <img src="https://img.shields.io/badge/platforms-macOS%20%C2%B7%20Windows%20%C2%B7%20Docker-475569?style=flat-square" alt="Platforms: macOS, Windows, Docker" />
  <img src="https://img.shields.io/badge/stack-Tauri%20v2%20%C2%B7%20React%2019%20%C2%B7%20FastAPI-0f766e?style=flat-square" alt="Stack: Tauri v2, React 19, FastAPI" />
</p>

</div>

---

## Visual Showcase

<p align="center">
  <img src="assets/screenshot-dashboard.png" alt="OpenReview Tracker Workbench — Multi-Dimensional Scores & Conference Progress" width="94%" />
</p>

<table>
  <tr>
    <td width="35%" align="center" valign="top">
      <img src="assets/screenshot-tray-popover.png" alt="macOS Menu Bar Live Status Popover" width="100%" />
      <br />
      <sub><strong>Native Menu Bar Popover</strong><br/>Live scores, unread badges &amp; one-click sync</sub>
    </td>
    <td width="65%" align="center" valign="top">
      <img src="assets/screenshot-settings.png" alt="9 Notification Channels & Desktop Autostart Settings" width="100%" />
      <br />
      <sub><strong>9 Push Channels &amp; Desktop Preferences</strong><br/>Isolated retry queue, Launch at Login &amp; quiet hours</sub>
    </td>
  </tr>
</table>

<p align="center">
  <img src="assets/screenshot-paper-detail.png" alt="ARR Paper Detail — Multi-Dimensional Score Matrix, Score Timeline, Rebuttal Markdown Export & KaTeX" width="94%" />
  <br />
  <sub><strong>Paper Detail Workbench</strong> — Zero-hardcoding ARR multi-dimensional score matrix, reviewer score evolution (<code>4 → 6 → 7</code>), KaTeX rendering &amp; one-click Rebuttal Markdown export</sub>
</p>

---

## Why OpenReview Tracker?

Most OpenReview monitor scripts break as soon as a conference changes its review schema, enforces 2FA, or rate-limits `/login`. OpenReview Tracker is engineered from the ground up for real submission cycles:

| Capability | Traditional OpenReview Scripts | OpenReview Tracker |
|---|---|---|
| **New Venues (ACL ARR, NeurIPS, ICML, ICLR, AAAI)** | Hardcoded `rating` / `soundness` keys break every cycle | **Zero-hardcoding schema discovery** auto-detects numeric scales & lets you pin custom primary scores per venue |
| **2FA / MFA & `429` Rate Limits** | Repeated login retries trigger OpenReview `429` lockouts | **Cross-process MFA circuit breaker**, split endpoint cooldowns, optional **encrypted TOTP auto-renewal**, and **anti-downgrade multi-account failover** |
| **Daily Desktop Workflow** | Requires VPS, SSH, or Docker running 24/7 | **Native macOS Menu Bar / Windows System Tray app** (~0.37s instant open, zero Docker, Launch at Login, sleep/wake catch-up) |
| **Post-Decision Noise Control** | Polls decided papers forever unless manually deleted | **One-click Paper Archiving** pauses polling while keeping full review history and score snapshots searchable |
| **Rebuttal Preparation** | Manually copying scores & comments from browser tabs | **Automatic score trajectories (`4 → 6 → 7`)**, KaTeX math rendering & **one-click Rebuttal Markdown packet** export |
| **Multi-Channel Alert Delivery** | Single webhook; dropped alerts when a provider blips | **9 built-in channels** backed by a durable SQLite outbox with per-channel exponential backoff |

---

## Quick Start

### 1. Native Desktop App (Recommended — Zero Docker)

Download the latest installer from **[GitHub Releases](https://github.com/yudaleng/openreview-tracker/releases)**:

- **macOS (Apple Silicon M1–M4)**: `*_aarch64.dmg`
- **macOS (Intel)**: `*_x64.dmg`
- **Windows (64-bit)**: `*-setup.exe` (NSIS) or `*.msi`

> **macOS first launch (unsigned open-source build)**: After dragging **OpenReview Tracker.app** into `/Applications`, remove the Gatekeeper quarantine attribute once:
> ```bash
> xattr -cr "/Applications/OpenReview Tracker.app"
> ```
> Then launch normally—no admin password needed. Closing the window hides it to the Menu Bar while background monitoring keeps running.

---

### 2. One-Click Cloud Self-Hosting (24/7 Polling)

Deploy the full containerized backend + web UI with persistent `/data` storage on your favorite cloud host:

<p>
  <a href="https://render.com/deploy?repo=https://github.com/yudaleng/openreview-tracker"><img src="https://render.com/images/deploy-to-render-button.svg" alt="Deploy to Render" height="38" /></a>
  &nbsp;&nbsp;
  <a href="https://railway.com/new?template=https://github.com/yudaleng/openreview-tracker"><img src="https://railway.com/button.svg" alt="Deploy on Railway" height="38" /></a>
</p>

- **Render** ([`render.yaml`](render.yaml)): Blueprint with Dockerfile build, `/health` probe, `COOKIE_SECURE=true`, and a 1 GB `/data` persistent disk (requires a paid plan such as `starter`).
- **Railway** ([`railway.json`](railway.json)): Auto-detects `Dockerfile` and `/health`; attach a `/data` Volume and set `COOKIE_SECURE=true` & `FORWARDED_ALLOW_IPS=*`.
- **Fly.io** ([`fly.toml`](fly.toml)): Always-on machine (`auto_stop_machines = "off"`, `min_machines_running = 1`) with `/data` volume mount—run `fly launch --copy-config --no-deploy && fly volumes create openreview_tracker_data --size 1 && fly deploy`.
- **Zeabur / Coolify**: Import the repo or `ghcr.io/yudaleng/openreview-tracker:latest`, mount `/data`, and let the platform inject `PORT`.
- **Vercel Frontend Proxy** ([`monitor-ui/vercel.json`](monitor-ui/vercel.json)): Vercel Serverless cannot run persistent 24/7 polling workers or local SQLite disks, so use `monitor-ui/vercel.json` to host the React SPA on Vercel's global CDN and transparently proxy `/api/*` + `/health` to your Render / Railway / Fly.io / VPS backend container.

See **[docs/deployment.md](docs/deployment.md)** for step-by-step cloud setup, HTTPS reverse proxies, and backups.

---

### 3. Docker Compose / GHCR

Run the prebuilt multi-arch image (`linux/amd64`, `linux/arm64`) or build locally (works out of the box with sensible defaults—no `.env` file required):

```bash
git clone https://github.com/yudaleng/openreview-tracker.git
cd openreview-tracker
# Optional: switch `build: .` in compose.yaml to:
#   image: ghcr.io/yudaleng/openreview-tracker:latest
docker compose up -d --build
```

Open **`http://127.0.0.1:8766`** to create your admin password and add your first paper. If you need to override the bind address, port, timezone, or reverse-proxy flags (`BIND_ADDRESS`, `WEB_PORT`, `TZ`, `COOKIE_SECURE`, `FORWARDED_ALLOW_IPS`), create an optional `.env` file—see the [Environment Variables table](docs/deployment.md#environment-variables-optional-env).

---

### 4. Local Python CLI (`uv`)

```bash
git clone https://github.com/yudaleng/openreview-tracker.git
cd openreview-tracker
(cd monitor-ui && npm ci && npm run build)
uv run --project backend openreview-tracker --open-browser
```

---

## Architecture

```mermaid
flowchart LR
  subgraph Client["Desktop & Web Clients"]
    Tauri["Tauri v2 Shell<br/>(Menu Bar Popover &amp; OS Alerts)"]
    UI["React 19 + Vite SPA<br/>(Dashboard, Scores, Rebuttal Export)"]
  end

  subgraph Core["FastAPI + Polling Supervisor (Python 3.12)"]
    API["REST API &amp; Auth<br/>(Desktop Token / PBKDF2 Session)"]
    Worker["Background Monitor Worker<br/>(MFA Circuit Breaker &amp; Failover)"]
    Score["Dynamic Score Engine<br/>(Zero-Hardcoding Schema Parser)"]
    Outbox["SQLite Outbox Dispatcher<br/>(Per-Channel Exponential Retry)"]
  end

  subgraph Storage["Encrypted Local Storage (/data)"]
    Vault["Fernet Vault (0600)<br/>(Credentials, TOTP, Sessions)"]
    DB["SQLite State DB<br/>(Snapshots, Score History, Outbox)"]
  end

  OR["OpenReview API v1 &amp; v2"]
  Push["9 Notification Channels<br/>(Feishu, Email, Telegram, Discord,<br/>Slack, DingTalk, WeCom, Bark, Webhook)"]

  Tauri --> UI
  UI --> API
  API <--> Vault
  API <--> DB
  Worker --> OR
  Worker --> Score
  Score --> DB
  Worker <--> Vault
  Worker --> Outbox
  Outbox --> Push
```

---

## Core Features

- **Zero-Hardcoding Multi-Dimensional Scoring**: Dynamically inspects OpenReview review invitations and numeric fields across ICLR, NeurIPS, ICML, ACL ARR, AAAI, and workshop tracks; supports per-venue primary score selection and hidden field filtering.
- **Reviewer Score Trajectories & Paper Archiving**: Tracks every reviewer's score updates over time (`4 → 6 → 7`), highlights score deltas, renders Markdown + LaTeX via KaTeX + DOMPurify, and lets you archive finished papers to stop polling without losing history.
- **One-Click Rebuttal Markdown Export**: Copies or downloads a structured `.md` packet with metadata, score matrix, grouped reviews, discussion threads, and response checklists ready for Notion, Obsidian, or LLM workflows.
- **9 Isolated Notification Channels**: Feishu / Lark (Schema 2.0 cards), Email (SMTP), Telegram, Discord, Slack, DingTalk, WeCom, Bark (iOS), and Generic JSON Webhook (HMAC-SHA256) with independent SQLite outbox retries.
- **Production-Grade 2FA & Account Failover**: Interactive in-app TOTP / Email OTP verification, shared encrypted session cache (~7-day reuse), cross-process MFA circuit breaker against HTTP `429`, optional encrypted TOTP auto-renewal, and anti-downgrade co-author account failover.
- **Conference Timeline & Bilingual UI**: Auto-probes official conference schedules while preserving source timezones (`AoE`, `UTC±HH:MM`, IANA), with instant English / 简体中文 switching and security-hardened local encryption at rest (`0600` Fernet key).

---

## Local Development & Contributing

Contributions, bug reports, and venue compatibility feedback are welcome! Please read **[CONTRIBUTING.md](CONTRIBUTING.md)** for development workflow, project principles, and PR checks, and **[SECURITY.md](SECURITY.md)** for private vulnerability reporting.

```bash
# Backend tests (Python 3.12+ & uv)
(cd backend && uv sync --frozen)
PYTHONPATH=backend backend/.venv/bin/python -B -m unittest discover -s tests -v

# Frontend typecheck, unit tests & production build (Node.js 22+)
(cd monitor-ui && npm ci && npm run typecheck && npm test && npm run build)

# Desktop Rust checks & unit tests (optional, requires Rust toolchain)
cargo test --manifest-path desktop/src-tauri/Cargo.toml --lib
```

For hot-reload dev servers, `--onedir` sidecar builds, and desktop `.dmg`/`.exe` packaging instructions, see **[docs/deployment.md](docs/deployment.md#6-building-from-source--running-tests)**.

---

## License

Licensed under the [MIT License](LICENSE). Independent open-source project; not affiliated with OpenReview.
