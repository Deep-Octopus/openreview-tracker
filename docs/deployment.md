# Self-Hosting & Cloud Deployment Guide

[README](../README.md) · [中文版](deployment_zh.md)

This guide covers one-click cloud hosting (Render, Railway, Fly.io, Zeabur, Coolify), Vercel static frontend hosting with API proxying, Docker Compose / GHCR, HTTPS reverse proxies, 9-channel notification parameters, 2FA/TOTP & failover best practices, building from source, backups, and security design for **OpenReview Tracker**.

---

## 1. One-Click Cloud Self-Hosting (24/7 Polling)

OpenReview Tracker runs a single lightweight container serving both the web console and a 24/7 background polling supervisor, storing encrypted credentials and SQLite snapshots in `/data`. The `Dockerfile` automatically honors the PaaS standard `PORT` environment variable (defaulting to `8000`) and exposes `GET /health`.

> **Important for all cloud platforms**: Keep **1 instance** (`numInstances = 1`) and attach a **persistent volume mounted at `/data`** so your admin password, encrypted OpenReview sessions, and SQLite score history survive redeploys.

### Render (`render.yaml`)

This repository ships a ready-to-use Render Blueprint in [`render.yaml`](../render.yaml) with Docker build, `/health` probe, `COOKIE_SECURE=true`, `FORWARDED_ALLOW_IPS=*`, and a 1 GB persistent disk at `/data`.

1. Click **Deploy to Render** in the [README](../README.md) (or import `https://github.com/yudaleng/openreview-tracker` as a Render Blueprint).
2. Confirm the `starter` plan (Render persistent disks require a paid plan; Render's free tier does not support persistent disks and spins down idle services).
3. Once healthy, open your `*.onrender.com` URL and set your administrator password.

### Railway (`railway.json`)

[`railway.json`](../railway.json) configures Railway to build from `Dockerfile` and probe `GET /health`.

1. Click **Deploy on Railway** in the [README](../README.md) (or create a new service from `yudaleng/openreview-tracker`).
2. Add a **Volume** mounted at **`/data`** in the service settings.
3. Add the recommended **Variables**:
   - `MONITOR_DATA_DIR=/data`
   - `STATE_DB=/data/monitor.sqlite3`
   - `COOKIE_SECURE=true`
   - `FORWARDED_ALLOW_IPS=*`
   - `TZ=Asia/Shanghai` (or your preferred IANA timezone)
4. Generate a public domain under **Settings -> Networking**; Railway injects `PORT` automatically.

### Fly.io (`fly.toml`)

[`fly.toml`](../fly.toml) pins `auto_stop_machines = "off"` and `min_machines_running = 1` so Fly Proxy never suspends the background monitoring loop.

```bash
git clone https://github.com/yudaleng/openreview-tracker.git
cd openreview-tracker

# Pick a globally unique app name and launch without overwriting fly.toml
fly launch --copy-config --no-deploy

# Create a 1 GB persistent volume in your target region and deploy
fly volumes create openreview_tracker_data --size 1
fly deploy
```

### Zeabur & Coolify

- **Zeabur**: Import the GitHub repository (or deploy the prebuilt image `ghcr.io/yudaleng/openreview-tracker:latest`), attach a persistent disk at `/data`, set `COOKIE_SECURE=true` and `FORWARDED_ALLOW_IPS=*`, and bind a domain. Zeabur injects `PORT` automatically.
- **Coolify**: Import the repository as a **Docker Compose** resource using [`compose.yaml`](../compose.yaml), or deploy `ghcr.io/yudaleng/openreview-tracker:latest` with a `/data` volume and health check on `/health`.

### Hosting the Frontend on Vercel (`monitor-ui/vercel.json`)

> **Honest limitation**: Vercel is a stateless Serverless / Edge platform—it **cannot** run the 24/7 Python background polling worker or persist local SQLite / Fernet key files. You still need a container host (Render, Railway, Fly.io, Zeabur, or a VPS) for the backend.

If you want the React web UI served from **Vercel's global CDN** in front of your backend container:

1. Deploy the backend container first (e.g., on Render, Railway, Fly.io, or your own VPS) and note its HTTPS URL (for example `https://your-tracker-backend.onrender.com`).
2. Fork this repository and update the two `destination` hosts in [`monitor-ui/vercel.json`](../monitor-ui/vercel.json) (`/api/:path*` and `/health`) to point to your backend URL.
3. Import your fork into Vercel with **Root Directory** set to **`monitor-ui`**. Vercel uses `monitor-ui/vercel.json` to run `npm run typecheck && npx vite build --outDir dist`, serve the static SPA, and proxy `/api/*` + `/health` transparently on the **same origin**—so `HttpOnly` + `SameSite=Strict` session cookies and `X-Monitor-Request: 1` CSRF protection work with zero CORS workarounds.
4. *(Optional advanced override)* If you host the UI behind a custom subpath or gateway, you can set the build-time environment variable `VITE_API_BASE` (empty by default, which resolves to same-origin `/api/...`).

---

## 2. Docker Compose & GHCR Deployment

### Pull Prebuilt Multi-Arch Image (`linux/amd64`, `linux/arm64`)

Edit [`compose.yaml`](../compose.yaml), comment out `build: .`, and uncomment the GHCR image line:

```yaml
services:
  monitor:
    image: ghcr.io/yudaleng/openreview-tracker:latest
```

Start or update the container:

```bash
docker compose pull
docker compose up -d
```

### Environment Variables (Optional `.env`)

All Docker Compose variables have safe defaults, so creating a `.env` file is completely optional. Only create a `.env` file in the repository root if you need to override any of the runtime settings below (OpenReview accounts, optional TOTP secrets, and notification keys are always configured and encrypted inside the web console—never place them in `.env`):

| Variable | Default | Description |
|---|---|---|
| `BIND_ADDRESS` | `127.0.0.1` | Host interface to bind. Keep `127.0.0.1` behind a reverse proxy or SSH tunnel until initial admin password setup is complete. |
| `WEB_PORT` | `8766` | Host port mapped to container port `8000`. |
| `PORT` | `8000` | Container listening port (automatically injected by Render, Railway, Zeabur, etc.). |
| `TZ` | `Asia/Shanghai` | Default log and formatting timezone. Conference source timezones (`AoE`, `UTC±HH:MM`, IANA) are always preserved independently. |
| `COOKIE_SECURE` | `auto` | Session cookie `Secure` flag (`auto` \| `true` \| `false`). `auto` enables `Secure` when served over HTTPS or `X-Forwarded-Proto: https`. |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | Proxy IP/CIDR list trusted by Uvicorn `--proxy-headers` (e.g., `127.0.0.1`, `172.16.0.0/12`, or `*` behind managed PaaS proxies). |

### Data Directory Locations

All credentials, encrypted sessions, and SQLite state live inside a single data directory:
- **Docker / Cloud PaaS**: `/data` (named volume `monitor-data` or platform persistent disk, controlled by `MONITOR_DATA_DIR` / `STATE_DB=/data/monitor.sqlite3`)
- **Desktop App**: `~/Library/Application Support/io.github.yudaleng.openreview-tracker` (macOS) / `%APPDATA%\io.github.yudaleng.openreview-tracker` (Windows)
- **Local Python CLI**: `~/Library/Application Support/OpenReviewTracker` (macOS) / `%APPDATA%\OpenReviewTracker` (Windows) / `~/.local/share/openreview-tracker` (Linux), overridable via `--data-dir`

---

## 3. Reverse Proxy with HTTPS

Uvicorn runs with `--proxy-headers` enabled. Forward `X-Forwarded-Proto` and `X-Forwarded-For`, and keep `COOKIE_SECURE=auto` (or `true`).

### Caddy

```caddyfile
tracker.example.com {
    reverse_proxy 127.0.0.1:8766
}
```

### Nginx

```nginx
server {
    listen 443 ssl http2;
    server_name tracker.example.com;

    location / {
        proxy_pass http://127.0.0.1:8766;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

---

## 4. Notification Channels & Webhook Signing

Configure channels under **Settings -> Notifications & Reminders** (`/settings?tab=notifications`):

| Channel | Key Parameters | Notes |
|---|---|---|
| **Feishu / Lark** | Webhook URL, optional HMAC Secret | Sends Schema 2.0 interactive cards with score deltas and links. |
| **Email (SMTP)** | Host, Port, Username/Password, From/To, SSL/STARTTLS | Delivers multipart plain-text + HTML digests. |
| **Telegram** | Bot Token, Chat ID | HTML-escaped messages with preview disabled. |
| **Discord** | Webhook URL | Rich Embeds colored by event severity. |
| **Slack** | Incoming Webhook URL | Block Kit layout with structured score fields. |
| **DingTalk** | Webhook URL, optional `SEC...` Secret | Markdown cards with HMAC-SHA256 query signing. |
| **WeCom** | Group Bot Webhook URL | Markdown messages with quoted score blocks. |
| **Bark (iOS)** | Server URL (default `https://api.day.app`), Device Key, Group | Instant iOS push notifications with forum deep links. |
| **Generic Webhook** | Target HTTPS URL, optional HMAC Secret | JSON payload (`source: "openreview-tracker"`) with headers `X-OpenReview-Tracker-Event`, `X-OpenReview-Tracker-Timestamp`, and optional `X-OpenReview-Tracker-Signature: sha256=<hex>`. |

Each enabled channel has its own retry queue inside SQLite `outbox` with exponential backoff, so an outage on one provider never delays delivery to others.

---

## 5. OpenReview Accounts, 2FA/TOTP & Failover Best Practices

Configure accounts under **Settings -> OpenReview Accounts & MFA** (`/settings?tab=accounts`):

1. **Interactive 2FA (recommended default)**: Click **Verify Login / MFA** to complete TOTP or Email OTP verification. Encrypted sessions (~7 days validity) are cached in `openreview-sessions.enc` and shared safely across the web UI, manual sync, schedule probe, and polling worker.
2. **429 Rate-Limit Protection**: When a session expires and requires 2FA during background polling, a cross-process MFA circuit breaker immediately pauses `/login` calls for that account until verified or renewed—eliminating OpenReview HTTP `429` lockouts.
3. **Optional TOTP Auto-Renewal**: Paste your Base32 secret or `otpauth://totp/...` URI to enable unattended renewal. The secret is Fernet-encrypted at rest and guarded by 30-second anti-replay tracking plus a 15-minute failure cooldown. Leave it blank if you prefer manual verification only.
4. **Multi-Account Failover**: Adding a backup co-author account allows the worker to switch automatically if the primary session hits 2FA expiry or permission errors. An anti-downgrade guard ensures failover only activates when the backup session sees at least as many reviews/decisions as the last snapshot.

---

## 6. Building from Source & Running Tests

### Prerequisites

- Python 3.12+ with [`uv`](https://docs.astral.sh/uv/)
- Node.js 22+ with `npm`
- Rust toolchain (`rustup` / `cargo`) — only required for building the Tauri v2 desktop app

### Local Development Servers

```bash
# Terminal 1: Backend API (http://127.0.0.1:8000)
cd backend && uv sync --frozen
MONITOR_DATA_DIR=/tmp/openreview-tracker-dev \
  PYTHONPATH=. .venv/bin/python -m uvicorn app.monitor_web:app --reload --port 8000

# Terminal 2: Frontend Vite dev server (http://127.0.0.1:5173)
cd monitor-ui && npm ci && npm run dev
```

### Build Standalone Desktop App (Sidecar + Tauri v2)

```bash
# 1. Build production SPA into backend/app/static/monitor/
(cd monitor-ui && npm ci && npm run build)

# 2. Build the zero-extract --onedir Python sidecar into desktop/src-tauri/resources/sidecar/
uv run --project backend --with pyinstaller python scripts/build_sidecar.py --mode onedir

# 3. Build macOS (.dmg) or Windows (.exe / .msi) installer
cd desktop && npx @tauri-apps/cli@2 build
```

### Test Suites

```bash
# Backend unit & runtime tests
(cd backend && uv sync --frozen)
PYTHONPATH=backend backend/.venv/bin/python -B -m unittest discover -s tests -v

# Frontend typecheck, Vitest (API, time, labels, UI controls, Markdown/KaTeX/XSS), and build
(cd monitor-ui && npm ci && npm run typecheck && npm test && npm run build)

# Desktop Rust tests
cargo test --manifest-path desktop/src-tauri/Cargo.toml --lib
```

---

## 7. Upgrades, Backups & Security

### Upgrading Without Data Loss

Never run `docker compose down -v` (which deletes the `monitor-data` volume). Use:

```bash
docker compose pull && docker compose up -d
# Or for local source builds:
git pull && docker compose up -d --build
```

### Backing Up `/data`

The `/data` volume stores `settings.enc`, `settings.key` (`0600`), `openreview-sessions.enc`, and `monitor.sqlite3`:

```bash
docker compose stop monitor
docker run --rm \
  -v openreview-tracker_monitor-data:/data:ro \
  -v "$(pwd)/backups:/backups" \
  alpine tar czf "/backups/tracker-data-$(date +%Y%m%d-%H%M%S).tar.gz" -C /data .
docker compose start monitor
```

> Keep backup archives strictly private—they contain `settings.key` and encrypted credentials.

### Security Architecture & Troubleshooting

- **Encryption at rest**: All OpenReview passwords, optional TOTP secrets, notification secrets, and session tokens are encrypted with a local `0600` Fernet key (`settings.key`) and never returned in API responses or logs.
- **Auth & CSRF**: Server mode uses PBKDF2-HMAC-SHA256 (600k iterations), bounded IP login rate limiting, `HttpOnly` + `SameSite=Strict` cookies, `X-Monitor-Request: 1` CSRF guard, strict CSP, and DOMPurify HTML sanitization. Desktop mode binds strictly to `127.0.0.1` on an ephemeral port using a per-launch cryptographic token.
- **SSRF guards**: Conference schedule probing and custom webhook/Bark endpoints validate resolved public IPs, redirects, and response sizes.
- **Health endpoint & logs**: Check `GET /health` (`{"status":"healthy"}`) or run `docker compose logs -f monitor`. To reset a forgotten Docker admin password, stop the container and remove `/data/settings.enc` (snapshots in `monitor.sqlite3` are preserved).
