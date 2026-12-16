# 自托管与云端部署指南

[返回 README](../README_zh.md) · [English Guide](deployment.md)

本指南面向 **OpenReview Tracker** 的云端自助部署与进阶配置，涵盖 Render / Railway / Fly.io / Zeabur / Coolify 一键托管、Vercel 静态前端代理、Docker Compose / GHCR、HTTPS 反向代理、9 种通知渠道参数、2FA/TOTP 与多账号故障切换最佳实践、源码构建及备份与安全架构。

---

## 1. 云端自助一键部署（推荐 — 支持 24 小时后台轮询）

OpenReview Tracker 使用单个轻量容器同时提供 Web 控制台与 24/7 后台轮询进程，并将加密凭据与 SQLite 历史快照保存在 `/data` 目录。项目根目录的 [`Dockerfile`](../Dockerfile) 原生适配主流 PaaS 平台的 `PORT` 环境变量（默认 `8000`），并提供 `GET /health` 健康检查接口。

> **云平台部署通用要点**：请保持**单实例运行**（`numInstances = 1`），并务必挂载持久化数据卷到 **`/data`**，确保管理员密码、OpenReview 加密会话与 SQLite 评分历史在重新部署后完整保留。

### Render（[`render.yaml`](../render.yaml)）

仓库已内置开箱即用的 Render Blueprint 配置 [`render.yaml`](../render.yaml)，包含 Docker 构建、`/health` 健康检查、`COOKIE_SECURE=true`、`FORWARDED_ALLOW_IPS=*` 与挂载在 `/data` 的 1 GB Persistent Disk。

1. 点击 [README_zh.md](../README_zh.md) 中的 **Deploy to Render** 按钮（或在 Render 控制台以 Blueprint 导入 `https://github.com/yudaleng/openreview-tracker`）。
2. 选择 `starter` 及以上套餐（Render 的 Persistent Disk 需要付费套餐，免费套餐不支持持久化磁盘且空闲时会休眠）。
3. 部署就绪后访问分配的 `*.onrender.com` 地址并设置管理员密码即可使用。

### Railway（[`railway.json`](../railway.json)）

[`railway.json`](../railway.json) 已配置为 Dockerfile 构建并启用 `GET /health` 健康检查。

1. 点击 [README_zh.md](../README_zh.md) 中的 **Deploy on Railway** 按钮（或在 Railway 中直接导入 `yudaleng/openreview-tracker`）。
2. 在服务设置中新增 **Volume** 并挂载到 **`/data`**。
3. 在 **Variables** 中配置推荐环境变量：
   - `MONITOR_DATA_DIR=/data`
   - `STATE_DB=/data/monitor.sqlite3`
   - `COOKIE_SECURE=true`
   - `FORWARDED_ALLOW_IPS=*`
   - `TZ=Asia/Shanghai`
4. 在 **Settings -> Networking** 生成公网域名；Railway 会自动注入 `PORT` 环境变量。

### Fly.io（[`fly.toml`](../fly.toml)）

[`fly.toml`](../fly.toml) 已显式关闭自动休眠（`auto_stop_machines = "off"`、`min_machines_running = 1`），确保后台监控轮询 24/7 持续运行。

```bash
git clone https://github.com/yudaleng/openreview-tracker.git
cd openreview-tracker

# 指定全局唯一的 app 名称并保留仓库中的 fly.toml 配置
fly launch --copy-config --no-deploy

# 在目标区域创建 1 GB 持久化卷并部署
fly volumes create openreview_tracker_data --size 1
fly deploy
```

### Zeabur 与 Coolify

- **Zeabur**：直接导入 GitHub 仓库（或拉取预构建镜像 `ghcr.io/yudaleng/openreview-tracker:latest`），挂载持久化磁盘到 `/data`，配置 `COOKIE_SECURE=true`、`FORWARDED_ALLOW_IPS=*` 并绑定域名，Zeabur 会自动注入 `PORT`。
- **Coolify**：直接以 **Docker Compose** 资源导入仓库 [`compose.yaml`](../compose.yaml)，或部署 `ghcr.io/yudaleng/openreview-tracker:latest` 并挂载 `/data` 卷与 `/health` 健康检查。

### Vercel 前端托管与 API 反向代理（[`monitor-ui/vercel.json`](../monitor-ui/vercel.json)）

> **诚实说明**：Vercel 属于无状态 Serverless / Edge 平台，**不支持常驻后台轮询进程，也不提供本地 SQLite 持久化磁盘**。因此后台监控引擎仍需运行在 Render、Railway、Fly.io、Zeabur 或自有 VPS 容器中。

若你希望利用 **Vercel 全球 CDN** 托管前端控制台并无缝代理到后端容器：

1. 先按上方步骤部署后端容器（Render / Railway / Fly.io / VPS），获取后端 HTTPS 地址（如 `https://your-tracker-backend.onrender.com`）。
2. Fork 本仓库，修改 [`monitor-ui/vercel.json`](../monitor-ui/vercel.json) 中 `/api/:path*` 与 `/health` 的 `destination` 域名为你的实际后端地址。
3. 在 Vercel 导入你的仓库，将 **Root Directory** 设为 **`monitor-ui`**。Vercel 会自动执行 `npm run typecheck && npx vite build --outDir dist` 发布静态前端，并将 `/api/*` 与 `/health` **同源透明代理**到后端容器——因此 `HttpOnly` + `SameSite=Strict` 会话 Cookie 与 `X-Monitor-Request: 1` CSRF 校验无需任何跨域妥协即可完整生效。
4. *（可选进阶参数）* 若前端部署在自定义子路径或网关后，可配置构建环境变量 `VITE_API_BASE`（默认留空，走同源 `/api/...`）。

---

## 2. Docker Compose 与 GHCR 部署

### 使用预构建多架构镜像（`linux/amd64`、`linux/arm64`）

无需在树莓派、软路由或低配 VPS 上本地编译前端。编辑 [`compose.yaml`](../compose.yaml)，注释 `build: .` 并取消注释 GHCR 镜像行：

```yaml
services:
  monitor:
    image: ghcr.io/yudaleng/openreview-tracker:latest
```

拉取并启动：

```bash
docker compose pull
docker compose up -d
```

### 环境变量说明（可选 `.env`）

Docker Compose 所有参数均内置安全默认值，**无需预先创建 `.env` 文件**。仅当需要覆盖以下运行时参数时，在仓库根目录按需创建 `.env` 即可（OpenReview 账号、可选 TOTP 密钥与通知渠道密钥均在 Web 控制台内加密配置，切勿写入 `.env`）：

| 变量 | 默认值 | 说明 |
|---|---|---|
| `BIND_ADDRESS` | `127.0.0.1` | 宿主机监听地址。首次完成管理员密码初始化前建议保持 `127.0.0.1`，通过反代 HTTPS 或 SSH 隧道访问。 |
| `WEB_PORT` | `8766` | 宿主机映射端口（对应容器内 `8000`）。 |
| `PORT` | `8000` | 容器内监听端口（Render、Railway、Zeabur 等 PaaS 平台会自动注入该变量）。 |
| `TZ` | `Asia/Shanghai` | 容器日志与默认显示时区。会议源时区（`AoE`、`UTC±HH:MM`、IANA）始终独立保留。 |
| `COOKIE_SECURE` | `auto` | 会话 Cookie 的 `Secure` 标志（`auto` \| `true` \| `false`）；`auto` 在 HTTPS 或存在 `X-Forwarded-Proto: https` 时自动开启。 |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | Uvicorn `--proxy-headers` 信任的反代 IP/网段（如 `127.0.0.1`、`172.16.0.0/12`，托管 PaaS 平台反代后可设为 `*`）。 |

### 数据目录位置

所有加密凭据、会话与 SQLite 状态保存在同一数据目录中：
- **Docker / 云端 PaaS**：`/data`（命名卷 `monitor-data` 或云平台持久化磁盘，由 `MONITOR_DATA_DIR` / `STATE_DB=/data/monitor.sqlite3` 指定）
- **桌面端模式**：`~/Library/Application Support/io.github.yudaleng.openreview-tracker`（macOS）或 `%APPDATA%\io.github.yudaleng.openreview-tracker`（Windows）
- **本地 Python CLI**：`~/Library/Application Support/OpenReviewTracker`（macOS）、`%APPDATA%\OpenReviewTracker`（Windows）或 `~/.local/share/openreview-tracker`（Linux），可通过 `--data-dir` 覆盖

---

## 3. HTTPS 反向代理配置

容器内 Uvicorn 默认已启用 `--proxy-headers`，请透传 `X-Forwarded-Proto` 与 `X-Forwarded-For`，并保持 `COOKIE_SECURE=auto`（或设为 `true`）。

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

## 4. 9 种通知渠道与 Webhook 签名参数

前往控制台 **系统设置 -> 通知渠道与提醒**（`/settings?tab=notifications`）添加并测试：

| 渠道 | 核心参数 | 说明 |
|---|---|---|
| **飞书 / Lark** | Webhook URL、可选签名密钥 | 发送 Schema 2.0 交互卡片，内含分数变动与论文直达按钮。 |
| **Email (SMTP)** | 主机、端口、账号密码、发件人/收件人、SSL/STARTTLS | 发送纯文本 + HTML 邮件摘要。 |
| **Telegram** | Bot Token、Chat ID | HTML 转义推送，关闭网页预览干扰。 |
| **Discord** | Webhook URL | 按事件级别着色的 Rich Embed 卡片。 |
| **Slack** | Incoming Webhook URL | Block Kit 结构化评分通知。 |
| **钉钉** | Webhook URL、可选 `SEC...` 密钥 | Markdown 卡片，支持加签校验。 |
| **企业微信** | 群机器人 Webhook URL | Markdown 消息与引用评分块。 |
| **Bark (iOS)** | 服务器地址（默认 `https://api.day.app`）、Device Key、分组名 | iOS 实时推送，点击直达 OpenReview 论坛页。 |
| **通用 Webhook** | 目标 HTTPS URL、可选签名密钥 | 推送 JSON（`source: "openreview-tracker"`），携带请求头 `X-OpenReview-Tracker-Event`、`X-OpenReview-Tracker-Timestamp` 及可选 `X-OpenReview-Tracker-Signature: sha256=<hex>`。 |

所有渠道按渠道独立写入 SQLite `outbox` 表并执行指数退避重试，单渠道故障不会阻塞其他渠道送达。

---

## 5. OpenReview 账号、2FA/TOTP 与多账号故障切换最佳实践

前往 **系统设置 -> OpenReview 账号与 MFA**（`/settings?tab=accounts`）：

1. **交互式 2FA（默认推荐）**：点击 **验证登录 / MFA** 在页内完成验证器（TOTP）或邮箱验证码（Email OTP）校验；加密会话（通常约 7 天有效）保存在 `openreview-sessions.enc`，由网页探测、手动同步、日程抓取与后台轮询安全共享。
2. **防 429 限流风暴**：后台轮询遇到需要 2FA 的账号时，跨进程 MFA 熔断器立即暂停该账号的 `/login` 请求直至验证或自动续签完成，彻底避免 OpenReview `429 Too Many Requests` 封禁。
3. **可选 TOTP 自动续签**：可粘贴 Base32 密钥或 `otpauth://totp/...` 链接启用无感续签；密钥本地 Fernet 加密存储，并内置 30 秒防重放与单次失败 15 分钟冷却熔断。如偏好完全不存密钥，留空即可。
4. **多账号自动故障切换**：配置备用合作者账号后，当主账号触发 2FA 失效或权限异常时后台可自动切换；内置防降级校验确保切换后的账号可见评审/决定数不低于已有基线。

---

## 6. 从源码构建与运行测试

### 环境要求

- Python 3.12+ 与 [`uv`](https://docs.astral.sh/uv/)
- Node.js 22+ 与 `npm`
- Rust 工具链（`rustup` / `cargo`）—— 仅本地打包 Tauri v2 桌面端时需要

### 本地开发联调

```bash
# 终端 1：后端 API（http://127.0.0.1:8000）
cd backend && uv sync --frozen
MONITOR_DATA_DIR=/tmp/openreview-tracker-dev \
  PYTHONPATH=. .venv/bin/python -m uvicorn app.monitor_web:app --reload --port 8000

# 终端 2：前端 Vite 开发服务（http://127.0.0.1:5173）
cd monitor-ui && npm ci && npm run dev
```

### 本地打包桌面安装包（`--onedir` Sidecar + Tauri v2）

```bash
# 1. 构建生产前端产物到 backend/app/static/monitor/
(cd monitor-ui && npm ci && npm run build)

# 2. 构建免解压 --onedir Python Sidecar 到 desktop/src-tauri/resources/sidecar/
uv run --project backend --with pyinstaller python scripts/build_sidecar.py --mode onedir

# 3. 打包 macOS（.dmg）或 Windows（.exe / .msi）
cd desktop && npx @tauri-apps/cli@2 build
```

### 运行全量测试

```bash
# 后端单元测试与运行时测试
(cd backend && uv sync --frozen)
PYTHONPATH=backend backend/.venv/bin/python -B -m unittest discover -s tests -v

# 前端类型检查、Vitest 单测（API/时间/标签/表单控件/Markdown+KaTeX XSS 防护）与生产构建
(cd monitor-ui && npm ci && npm run typecheck && npm test && npm run build)

# 桌面端 Rust 单元测试
cargo test --manifest-path desktop/src-tauri/Cargo.toml --lib
```

---

## 7. 升级、备份与安全架构

### 平滑升级（保留历史快照与配置）

切勿执行 `docker compose down -v`（`-v` 会删除 `monitor-data` 卷），正常升级命令：

```bash
docker compose pull && docker compose up -d
# 或本地源码构建方式：
git pull && docker compose up -d --build
```

### 备份 `/data` 数据卷

`/data` 目录保存 `settings.enc`、`settings.key`（`0600`）、`openreview-sessions.enc` 与 `monitor.sqlite3`：

```bash
docker compose stop monitor
docker run --rm \
  -v openreview-tracker_monitor-data:/data:ro \
  -v "$(pwd)/backups:/backups" \
  alpine tar czf "/backups/tracker-data-$(date +%Y%m%d-%H%M%S).tar.gz" -C /data .
docker compose start monitor
```

> 备份压缩包包含 `settings.key` 与加密凭据，请务必私密保存。

### 安全设计与常见问题

- **静态加密落盘**：OpenReview 密码、可选 TOTP 密钥、9 种通知密钥与会话令牌均经本地 `0600` 权限 Fernet 密钥（`settings.key`）加密保存，永不回显接口或写入日志。
- **鉴权与 CSRF 防护**：服务器模式采用 PBKDF2-HMAC-SHA256（60 万轮）、带上限 IP 防爆破限流、`HttpOnly` + `SameSite=Strict` 会话 Cookie、`X-Monitor-Request: 1` CSRF 校验、严格 CSP 与 DOMPurify 清洗；桌面模式仅监听 `127.0.0.1` 随机端口并使用一次性启动令牌换取会话。
- **SSRF 防护**：官网日程自动探测及自定义 Webhook / Bark 均执行公网 IP DNS 校验、重定向校验与响应体大小上限。
- **健康检查与排查**：`GET /health` 返回 `{"status":"healthy"}`；日志通过 `docker compose logs -f monitor` 查看；忘记 Docker 管理员密码时可停服删除 `/data/settings.enc` 重置（`monitor.sqlite3` 历史快照保留）。
