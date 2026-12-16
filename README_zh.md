<div align="center">

<img src="assets/logo.svg" alt="OpenReview Tracker Logo" width="88" height="88" />

# OpenReview Tracker

**本地优先 & 支持一键云托管的 OpenReview 论文监控与评审追踪工作台（OpenReview Monitor）。**<br/>
一站式追踪 ICLR、NeurIPS、ICML、ACL ARR、AAAI 等任意 OpenReview 会议的审稿动态、多维评分轨迹、录用决定与日程节点——支持 macOS 顶部状态栏、Windows 系统托盘、一键云部署与 Docker。

<p>
  <a href="README.md">English</a> ·
  <strong>简体中文</strong> ·
  <a href="docs/deployment_zh.md">云端部署与自托管指南</a> ·
  <a href="https://github.com/yudaleng/openreview-tracker/releases">下载安装包</a>
</p>

<p>
  <a href="https://github.com/yudaleng/openreview-tracker/releases"><img src="https://img.shields.io/badge/release-v0.1.0-356750?style=flat-square" alt="Release v0.1.0" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-2563eb?style=flat-square" alt="MIT License" /></a>
  <img src="https://img.shields.io/badge/platforms-macOS%20%C2%B7%20Windows%20%C2%B7%20Docker-475569?style=flat-square" alt="支持平台：macOS、Windows、Docker" />
  <img src="https://img.shields.io/badge/stack-Tauri%20v2%20%C2%B7%20React%2019%20%C2%B7%20FastAPI-0f766e?style=flat-square" alt="技术栈：Tauri v2、React 19、FastAPI" />
</p>

</div>

---

## 视觉预览

<p align="center">
  <img src="assets/screenshot-dashboard.png" alt="OpenReview Tracker 论文工作台 — 多维评分与会议进度总览" width="94%" />
</p>

<table>
  <tr>
    <td width="35%" align="center" valign="top">
      <img src="assets/screenshot-tray-popover.png" alt="macOS 顶部状态栏实时状态弹窗" width="100%" />
      <br />
      <sub><strong>原生顶部状态栏弹窗</strong><br/>实时分数卡片、未读角标与一键同步</sub>
    </td>
    <td width="65%" align="center" valign="top">
      <img src="assets/screenshot-settings.png" alt="9 种通知渠道与开机自启设置" width="100%" />
      <br />
      <sub><strong>9 种通知渠道与桌面偏好</strong><br/>单渠道独立重试队列、开机自启与静默时段</sub>
    </td>
  </tr>
</table>

<p align="center">
  <img src="assets/screenshot-paper-detail.png" alt="ARR 论文详情页 — 多维评分矩阵、评分轨迹、Rebuttal 导出与 KaTeX 公式渲染" width="94%" />
  <br />
  <sub><strong>论文详情工作台</strong> — 零硬编码 ARR 多维评分矩阵、审稿人改分历程（<code>4 → 6 → 7</code>）、KaTeX 数学公式渲染与一键 Rebuttal Markdown 导出</sub>
</p>

---

## 为什么选择 OpenReview Tracker？

传统 OpenReview 监控脚本往往一遇到新会议字段变更、账号强制 2FA 或接口限流就彻底失效。OpenReview Tracker 针对真实投稿与 Rebuttal 全流程从零打造：

| 核心维度 | 传统 OpenReview 监控脚本 | OpenReview Tracker |
|---|---|---|
| **新会议兼容（ACL ARR / NeurIPS / ICML / ICLR / AAAI）** | 硬编码 `rating` / `soundness` 字段，换届即失效 | **零硬编码 Schema 自动发现**，自动识别任意分制与维度，支持按会议自定义主评分 |
| **2FA 防限流与账号高可用** | 后台反复重试 `/login` 触发 OpenReview `429` 封禁 | **跨进程 MFA 熔断 + 分接口冷却**、可选**加密 TOTP 自动续签**与**防降级多账号故障切换** |
| **日常使用体验（免折腾）** | 必须维护 VPS / SSH / Docker 才能持续监控 | **原生 macOS 状态栏 / Windows 托盘应用**（约 0.37s 秒开、免 Docker、开机自启、休眠唤醒补检） |
| **出结果后的降噪管理** | 录用/撤稿论文继续无限轮询，只能手动删除 | **一键论文归档停轮询**，完整保留历史评审与改分快照随时回查 |
| **Rebuttal 写作效率** | 手动在浏览器多个标签页复制分数和审稿意见 | **自动记录评分演变（`4 → 6 → 7`）**、KaTeX 公式渲染与**一键导出 Rebuttal Markdown 包** |
| **通知送达可靠性** | 单 Webhook 推送，网络抖动直接丢消息 | **9 种推送渠道** + SQLite 持久化 Outbox 队列，单渠道故障互不阻塞 |

---

## 快速上手（4 种零门槛启动方式）

### 1. 原生桌面端（推荐 — 免 Docker）

前往 **[GitHub Releases](https://github.com/yudaleng/openreview-tracker/releases)** 下载安装包：

- **macOS（Apple Silicon M1–M4）**：`*_aarch64.dmg`
- **macOS（Intel 芯片）**：`*_x64.dmg`
- **Windows（64 位）**：`*-setup.exe`（NSIS）或 `*.msi`

> **macOS 首次打开提示（未签名开源构建）**：将 **OpenReview Tracker.app** 拖入 `/Applications` 后，在终端执行一次解除隔离属性即可：
> ```bash
> xattr -cr "/Applications/OpenReview Tracker.app"
> ```
> 打开后免设管理员密码即用；关闭窗口自动隐藏到状态栏持续后台监控。

---

### 2. 云端自助一键部署（24 小时在线监控）

一行点选部署完整容器（含后台轮询与 `/data` 加密持久化）：

<p>
  <a href="https://render.com/deploy?repo=https://github.com/yudaleng/openreview-tracker"><img src="https://render.com/images/deploy-to-render-button.svg" alt="Deploy to Render" height="38" /></a>
  &nbsp;&nbsp;
  <a href="https://railway.com/new?template=https://github.com/yudaleng/openreview-tracker"><img src="https://railway.com/button.svg" alt="Deploy on Railway" height="38" /></a>
</p>

- **Render**（[`render.yaml`](render.yaml)）：内置 Blueprint 配置，自动构建 Docker、挂载 1 GB `/data` 持久化盘、配置 `/health` 健康检查与 `COOKIE_SECURE=true`（持久化盘需选择 `starter` 等付费套餐）。
- **Railway**（[`railway.json`](railway.json)）：自动识别 `Dockerfile` 与 `/health` 检查；在控制台挂载 `/data` Volume 并配置 `COOKIE_SECURE=true` 与 `FORWARDED_ALLOW_IPS=*` 即可。
- **Fly.io**（[`fly.toml`](fly.toml)）：默认关闭休眠（`auto_stop_machines = "off"`、`min_machines_running = 1`）并挂载 `/data` 卷，执行 `fly launch --copy-config --no-deploy && fly volumes create openreview_tracker_data --size 1 && fly deploy`。
- **Zeabur / Coolify**：导入仓库或预构建镜像 `ghcr.io/yudaleng/openreview-tracker:latest`，挂载 `/data` 卷，平台会自动注入 `PORT`。
- **Vercel 前端托管与反代**（[`monitor-ui/vercel.json`](monitor-ui/vercel.json)）：Vercel 为无状态 Serverless 平台，不支持常驻轮询进程与本地 SQLite 卷；可通过 `monitor-ui/vercel.json` 将前端托管在 Vercel 全球 CDN，并将 `/api/*` 与 `/health` 同源反代到 Render / Railway / Fly.io / VPS 后端容器。

完整云部署步骤、HTTPS 反向代理与数据备份请查阅 **[docs/deployment_zh.md](docs/deployment_zh.md)**。

---

### 3. Docker Compose / GHCR

支持直接拉取预构建多架构镜像（`linux/amd64`、`linux/arm64`）或本地构建（内置合理默认值，**无需提前创建 `.env` 文件**即可直接启动）：

```bash
git clone https://github.com/yudaleng/openreview-tracker.git
cd openreview-tracker
# 可选：将 compose.yaml 中的 `build: .` 替换为：
#   image: ghcr.io/yudaleng/openreview-tracker:latest
docker compose up -d --build
```

启动后访问 **`http://127.0.0.1:8766`** 初始化管理员密码即可开始追踪论文。如需自定义监听地址、端口、时区或反代参数（`BIND_ADDRESS`、`WEB_PORT`、`TZ`、`COOKIE_SECURE`、`FORWARDED_ALLOW_IPS`），可按需在根目录创建 `.env` 文件，完整说明见 **[环境变量说明表](docs/deployment_zh.md#环境变量说明可选-env)**。

---

### 4. 本地 Python CLI（`uv`）

```bash
git clone https://github.com/yudaleng/openreview-tracker.git
cd openreview-tracker
(cd monitor-ui && npm ci && npm run build)
uv run --project backend openreview-tracker --open-browser
```

---

## 系统架构

```mermaid
flowchart LR
  subgraph Client["桌面端与 Web 客户端"]
    Tauri["Tauri v2 原生壳<br/>(状态栏弹窗与系统通知)"]
    UI["React 19 + Vite 前端<br/>(工作台、多维评分、Rebuttal 导出)"]
  end

  subgraph Core["FastAPI + 后台轮询引擎 (Python 3.12)"]
    API["REST API 与鉴权<br/>(桌面启动令牌 / PBKDF2 会话)"]
    Worker["后台监控 Worker<br/>(MFA 熔断器与多账号切换)"]
    Score["动态评分引擎<br/>(零硬编码 Schema 解析)"]
    Outbox["SQLite Outbox 分发器<br/>(按渠道独立指数退避重试)"]
  end

  subgraph Storage["本地加密存储 (/data)"]
    Vault["Fernet 密钥库 (0600)<br/>(账号密码、TOTP、会话令牌)"]
    DB["SQLite 状态库<br/>(评审快照、评分历史、Outbox)"]
  end

  OR["OpenReview API v1 &amp; v2"]
  Push["9 种推送渠道<br/>(飞书、邮件、Telegram、Discord、<br/>Slack、钉钉、企微、Bark、Webhook)"]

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

## 核心特性

- **零硬编码多会议多维评分**：自动解析 ICLR、NeurIPS、ICML、ACL ARR、AAAI 及各 Workshop 表单 Schema 与分制，支持按会议自定义主评分维度与隐藏无关字段。
- **评分演变轨迹与一键归档**：完整记录每位审稿人的改分轨迹（`4 → 6 → 7`），内置 Markdown + KaTeX 公式渲染与 DOMPurify 安全清洗，支持对已结案论文一键归档停轮询并保留全部历史记录。
- **一键导出 Rebuttal Markdown 包**：在详情页一键复制或下载结构化 `.md` 文件，汇总论文信息、多维评分矩阵、分组审稿意见、讨论线程与待回复清单，无缝对接 Notion / Obsidian / LLM。
- **9 种通知渠道 + 故障隔离队列**：支持飞书 / Lark（Schema 2.0 交互卡片）、Email (SMTP)、Telegram、Discord、Slack、钉钉、企业微信、Bark (iOS) 与通用 JSON Webhook（HMAC-SHA256 签名），按渠道独立重试互不阻塞。
- **生产级 2FA 闭环与多账号故障切换**：支持页内 TOTP / 邮箱验证码登录、多进程共享加密会话缓存（约 7 天复用）、防 `429` 跨进程 MFA 熔断器、可选加密 TOTP 自动续签与带防降级校验的合作者账号故障切换。
- **会议日程自动探测与双语界面**：自动抓取会议关键里程碑并准确保留源时区（`AoE`、`UTC±HH:MM`、IANA），支持简体中文 / English 实时切换，全量敏感数据经本地 `0600` 权限 Fernet 密钥静态加密落盘。

---

## 本地开发与贡献

欢迎提交 Issue、PR 或反馈新会议的评分字段适配情况！贡献规范、测试命令与项目原则请查阅 **[CONTRIBUTING.md](CONTRIBUTING.md)**，安全漏洞私密上报请查阅 **[SECURITY.md](SECURITY.md)**。

```bash
# 后端全量测试（Python 3.12+ & uv）
(cd backend && uv sync --frozen)
PYTHONPATH=backend backend/.venv/bin/python -B -m unittest discover -s tests -v

# 前端类型检查、单测与生产构建（Node.js 22+）
(cd monitor-ui && npm ci && npm run typecheck && npm test && npm run build)

# 桌面端 Rust 单元测试（可选，需安装 Rust 工具链）
cargo test --manifest-path desktop/src-tauri/Cargo.toml --lib
```

本地热重载联调、`--onedir` Sidecar 编译及 `.dmg` / `.exe` 打包步骤请参见 **[docs/deployment_zh.md](docs/deployment_zh.md#6-从源码构建与运行测试)**。

---

## 许可证

基于 [MIT License](LICENSE) 开源。本项目为独立开源工具，与 OpenReview 官方无任何关联。
