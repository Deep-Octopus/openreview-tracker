# Changelog

All notable changes to **OpenReview Tracker** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/).

---

## [v0.1.2] - Unreleased

### Highlights / 核心更新
- **Fixed Select dropdowns inside Modals / 修复弹窗内下拉框无法选择的问题**：Fixed a P0 issue where custom `<Select>` dropdowns inside native `<dialog>` modals (such as **Add Notification Channel → Channel Type** for Email SMTP, Telegram, Bark, etc.) were portaled to `document.body` outside the modal's inert boundary, preventing clicks. Listboxes now portal inside their enclosing `<dialog>` with full mouse, keyboard (`Arrow` / `Enter` / `Escape`), and viewport-flip support.
- **Refined Apple / Linear-style UI transitions / 细腻克制的界面动效**：Added lightweight, compositor-only CSS transitions (`150ms–220ms`, `prefers-reduced-motion` compliant) across route navigation, segmented/underline tabs, `<dialog>` modal & drawer enter/exit, popovers, collapsible timelines, toasts, and syncing cards.
- **End-to-end Multi-Platform Auto-Updater / 桌面端多平台一键自动更新闭环**：Replaced parallel-job `latest.json` uploads with a deterministic post-build merge pipeline (`scripts/build_updater_manifest.py`) producing a unified Tauri v2 `latest.json` covering `darwin-aarch64`, `darwin-x86_64`, and `windows-x86_64`, complete with changelog highlights, install-phase progress feedback, automatic re-check on retry, and inline fallback download links.
- **Automated Release Notes & Changelog / 自动发版更新说明**：Release workflows now extract per-version highlights from `CHANGELOG.md` directly into both GitHub Releases and in-app updater notes.
- **UX Polish / 体验细节打磨**：Preserved channel name and enabled state when switching channel type in the Add Channel modal; cleared stale cached update banners after upgrading; added `Escape` dismissal to the Menu Bar tray popover; refined README badges and Railway deployment guide.

---

## [v0.1.1] - 2026-12-16

### Fixed / 问题修复
- **macOS & Windows Desktop Launch Crashes / 修复桌面端启动闪退**：Fixed two v0.1.0 startup crashes — missing `plugins.updater` schema config during Tauri initialization and spawning the Python sidecar outside a Tokio runtime reactor.
- **Tauri v2 Loopback ACL & Tray Popover Interactions / 修复桌面端 ACL 与状态栏弹窗交互**：Added strict loopback remote-origin ACL permissions (`http://127.0.0.1:*`, `http://localhost:*`), enabled `acceptFirstMouse` and `macOSPrivateApi` for the transparent Menu Bar popover, and fixed tray popover quick actions (Open Main Window, Sync All, Pause/Resume, Quit).

### Changed / 视觉与体验优化
- **Swiss Minimal Brand & Desktop Icons / 瑞士极简风品牌与桌面图标**：Redesigned the application icon, macOS monochrome Menu Bar template icon, Windows tray icon, and web brand mark for crisp rendering at all DPIs.

---

## [v0.1.0] - 2026-12-16

### Added / 首次公开发布
- **OpenReview Paper Monitoring Workbench / 论文监控工作台**：Real-time tracking of OpenReview reviews, scores, score deltas, rebuttals, decisions, and full score history trajectories.
- **Multi-Channel Notification Center / 多渠道通知中心**：Out-of-the-box delivery to Feishu / Lark, Email (SMTP), Telegram, Discord, Slack, DingTalk, WeCom, Bark (iOS), Generic JSON Webhook, and native OS desktop alerts.
- **Account Management & 2FA / 账号与二次验证**：Encrypted multi-account session management with TOTP/Email 2FA verification and automatic account failover.
- **Conference Schedules & Milestone Reminders / 会议日程与倒计时提醒**：Built-in venue timelines with customizable advance reminders and rebuttal Markdown export.
- **Native Desktop App & Docker Image / 桌面端与 Docker 部署**：Cross-platform Tauri v2 desktop installers (macOS Apple Silicon, macOS Intel, Windows x64) with zero-extraction Python sidecar, plus multi-arch GHCR Docker images (`linux/amd64`, `linux/arm64`).
