# Security Policy

## Supported Versions

Security fixes are actively maintained for the latest `0.1.x` release line:

| Version | Supported |
| --- | --- |
| `0.1.x` | Yes |
| `< 0.1.0` | No |

---

## Reporting a Vulnerability

**Please do not open a public GitHub Issue** for suspected security vulnerabilities—especially issues involving:

- 2FA / TOTP secret handling, session caching, or OpenReview authentication
- Fernet at-rest encryption (`settings.key`, `settings.enc`, `openreview-sessions.enc`)
- Server authentication, PBKDF2 password hashing, CSRF protection, or cookie security
- SSRF in conference schedule probing or custom notification webhooks / Bark endpoints
- XSS, CSP bypasses, or HTML/KaTeX sanitization in rendered review content

Instead, report vulnerabilities privately via **GitHub Private Security Advisories**:

- **Private Advisory Form**: https://github.com/yudaleng/openreview-tracker/security/advisories/new

### What to Include

To help reproduce and resolve the issue quickly, please share:

- Affected version and runtime mode (Desktop macOS/Windows, Docker/PaaS, or Local CLI)
- Clear step-by-step reproduction instructions or proof of concept (with all personal credentials and real paper IDs redacted)
- Potential impact and any suggested remediation

We aim to acknowledge private security reports within **72 hours** and coordinate a fix before public disclosure.

---

## Security Architecture & Boundaries

OpenReview Tracker is designed as a **local-first & self-hosted** application:

- **Encrypted Local Storage**: OpenReview account passwords, optional TOTP secrets, cached OpenReview sessions, and all 9 notification channel secrets are encrypted at rest using a local Fernet key (`settings.key` created with `0600` permissions). Plaintext secrets are never returned in API responses or written to logs.
- **Zero External Telemetry or Paper Exfiltration**: Paper metadata, reviews, and scores stay on your local machine or self-hosted `/data` volume. Outbound requests go only to OpenReview APIs, conference websites when schedule probing is triggered, and the notification endpoints you explicitly configure.
- **Web Console & Reverse Proxy Hardening**: Server mode uses PBKDF2-HMAC-SHA256 (600,000 iterations), IP-bounded login rate limiting, `HttpOnly` + `SameSite=Strict` session cookies (`COOKIE_SECURE=auto` honors `X-Forwarded-Proto: https` from trusted `FORWARDED_ALLOW_IPS`), an `X-Monitor-Request: 1` CSRF guard, a strict Content-Security-Policy (CSP), and DOMPurify sanitization for rendered Markdown/KaTeX content.
- **SSRF Defenses**: Official conference schedule probing and custom Webhook/Bark targets validate resolved public IP addresses, redirect hops, and maximum response sizes.
- **Desktop Mode Isolation**: The Tauri v2 desktop app runs its local backend strictly on `127.0.0.1` with an ephemeral port and a per-launch cryptographic bootstrap token.
