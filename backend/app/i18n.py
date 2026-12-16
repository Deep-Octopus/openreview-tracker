"""Unified 6-locale internationalization helpers and backend message catalogs.

Canonical locales:
  - zh-CN (简体中文)
  - zh-TW (繁體中文)
  - en    (English)
  - ja    (日本語)
  - ko    (한국어)
  - de    (Deutsch)

Legacy "zh" maps transparently to "zh-CN". Any unsupported or unknown locale
strictly falls back to "en" (never Chinese).
"""
from __future__ import annotations

import locale as _py_locale
import os
from typing import Any, Iterable

SUPPORTED_LOCALES: tuple[str, ...] = ("zh-CN", "zh-TW", "en", "ja", "ko", "de")
DEFAULT_LOCALE: str = "en"

_TRADITIONAL_CHINESE_SUBTAGS = frozenset({"tw", "hk", "mo", "hant"})


def _clean_locale_tag(raw: str | None) -> str:
    if not raw:
        return ""
    text = str(raw).strip()
    if not text:
        return ""
    # Strip POSIX encoding / modifier suffixes like ".UTF-8" or "@euro"
    for sep in (".", "@", ";"):
        if sep in text:
            text = text.split(sep, 1)[0]
    return text.strip().replace("_", "-").lower()


def match_supported_locale(raw: str | None) -> str | None:
    """Map a single BCP-47 / POSIX locale tag to one of the 6 canonical locales, or None."""
    tag = _clean_locale_tag(raw)
    if not tag or tag in {"c", "posix", "auto", "default"}:
        return None
    parts = [p for p in tag.split("-") if p]
    if not parts:
        return None
    primary = parts[0]
    if primary == "zh":
        if any(sub in _TRADITIONAL_CHINESE_SUBTAGS for sub in parts[1:]):
            return "zh-TW"
        return "zh-CN"
    if primary == "en":
        return "en"
    if primary == "ja":
        return "ja"
    if primary == "ko":
        return "ko"
    if primary == "de":
        return "de"
    return None


def normalize_locale(raw: str | None, *, default: str = DEFAULT_LOCALE) -> str:
    """Normalize a locale string to one of SUPPORTED_LOCALES, falling back to `default` (en)."""
    matched = match_supported_locale(raw)
    if matched is not None:
        return matched
    return default if default in SUPPORTED_LOCALES else DEFAULT_LOCALE


def validate_locale(raw: str | None) -> str:
    """Strictly validate a user-supplied locale for settings persistence.

    Accepts the 6 canonical codes (case-insensitive) plus legacy "zh" -> "zh-CN".
    Raises ValueError for unsupported locales.
    """
    tag = _clean_locale_tag(raw)
    canonical_map = {
        "zh": "zh-CN",
        "zh-cn": "zh-CN",
        "zh-tw": "zh-TW",
        "en": "en",
        "ja": "ja",
        "ko": "ko",
        "de": "de",
    }
    if tag in canonical_map:
        return canonical_map[tag]
    raise ValueError(
        f"Unsupported language '{raw}'. Supported locales: {', '.join(SUPPORTED_LOCALES)}."
    )


def detect_system_locale(candidates: Iterable[str] | None = None) -> str:
    """Detect the best supported locale from candidate tags or OS environment; default to 'en'."""
    if candidates is not None:
        for item in candidates:
            matched = match_supported_locale(item)
            if matched is not None:
                return matched
        return DEFAULT_LOCALE

    env_candidates: list[str] = []
    for var in ("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG"):
        val = os.getenv(var, "").strip()
        if not val:
            continue
        if var == "LANGUAGE":
            env_candidates.extend(part for part in val.split(":") if part.strip())
        else:
            env_candidates.append(val)

    for item in env_candidates:
        matched = match_supported_locale(item)
        if matched is not None:
            return matched

    # If an explicit POSIX locale env var is set to an unsupported language (e.g. LANG=fr_FR.UTF-8),
    # honor it and fall back strictly to English rather than leaking process default locale.
    if any(_clean_locale_tag(item) not in {"", "c", "posix"} for item in env_candidates):
        return DEFAULT_LOCALE

    try:
        sys_loc = _py_locale.getlocale()[0]
    except Exception:
        sys_loc = None
    matched = match_supported_locale(sys_loc)
    return matched if matched is not None else DEFAULT_LOCALE


def get_configured_locale(cfg: dict[str, Any] | None = None) -> str:
    """Resolve effective locale from saved config, env override, or system locale (fallback: en)."""
    if isinstance(cfg, dict):
        saved = cfg.get("language")
        if isinstance(saved, str) and saved.strip():
            return normalize_locale(saved)
    env_lang = os.getenv("MONITOR_LANGUAGE", "").strip()
    if env_lang:
        return normalize_locale(env_lang)
    return detect_system_locale()


def normalize_config_language(cfg: dict[str, Any]) -> bool:
    """In-place migration of legacy language settings (e.g. 'zh' -> 'zh-CN'). Returns True if changed."""
    if not isinstance(cfg, dict) or "language" not in cfg:
        return False
    raw = cfg.get("language")
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        cfg.pop("language", None)
        return True
    normalized = normalize_locale(str(raw))
    if raw != normalized:
        cfg["language"] = normalized
        return True
    return False


def load_runtime_locale() -> str:
    """Load effective locale for background worker processes from MONITOR_SETTINGS_DIR or env."""
    directory = os.getenv("MONITOR_SETTINGS_DIR")
    if directory:
        try:
            from .monitor_accounts import read_settings_payload
            data, _ = read_settings_payload(directory)
            cfg = data.get("config", {})
            if isinstance(cfg, dict) and isinstance(cfg.get("language"), str) and cfg["language"].strip():
                return normalize_locale(cfg["language"])
        except Exception:
            pass
    env_lang = os.getenv("MONITOR_LANGUAGE", "").strip()
    if env_lang:
        return normalize_locale(env_lang)
    return detect_system_locale()


# ---------------------------------------------------------------------------
# Backend 6-Locale Notification & Worker Catalog
# ---------------------------------------------------------------------------

NOTIFICATION_COPY: dict[str, dict[str, Any]] = {
    "zh-CN": {
        "title_score_update": "OpenReview Tracker · 评审评分更新",
        "title_paper_update": "OpenReview Tracker · 论文动态",
        "title_decision_update": "OpenReview Tracker · 录用决定更新",
        "title_baseline": "OpenReview Tracker · 监控已就绪",
        "title_check_error": "OpenReview Tracker · 检查异常",
        "title_notice": "OpenReview Tracker · 通知",
        "title_milestone": "OpenReview Tracker · 节点提醒",
        "title_test_card": "OpenReview Tracker · 卡片样式测试",
        "title_test_channel": "OpenReview Tracker · 通知渠道测试",
        "btn_view_paper": "查看论文与讨论",
        "btn_open_openreview": "打开 OpenReview",
        "link_view_openreview": "查看 OpenReview 原文",
        "no_numeric_score": "尚无数值评分",
        "not_provided": "未提供",
        "count_reviewers": "（{count}人）",
        "prev_avg_heading": "原正式评审均分",
        "curr_avg_heading": "最新正式评审均分",
        "official_avg_heading": "正式评审均分",
        "scored_progress": "已提供数值评分：{old_scored}/{old_total} → {new_scored}/{new_total} 位正式审稿人",
        "new_review_prefix": "新增评审 · ",
        "removed_review_prefix": "评审不再可见 · ",
        "new_score_label": "新增评分",
        "prev_score_removed": "上次评分 **{score}** → 当前不可见",
        "raw_score_old": "原始分值：",
        "raw_score_new": "最新分值：",
        "dim_removed": "{label}：**{score}** → 当前不可见",
        "paper_info": "论文信息",
        "action_added": "新增",
        "action_modified": "修改",
        "removed_fields": "移除字段：",
        "metadata_updated": "记录或修改时间有更新。",
        "record_removed_title": "记录不再可见",
        "record_removed_body": "{nid} · 可能是删除或访问权限变化。",
        "more_updates": "另有 **{remaining}** 条内容更新，请打开论文查看。",
        "generic_update": "可见记录有更新，请打开原文查看。",
        "footer_snapshot": "OpenReview Tracker · 基于当前账号可见内容的快照比较",
        "baseline_body": "已建立首次基线，包含 **{count}** 条可见记录。后续变动会自动通知。",
        "test_card_heading": "**飞书卡片已连接**\n这是一条样式测试，不代表真实论文发生变动。",
        "test_card_sample_reviewer": "**示例审稿人 A**\n评分 **4 → 6**　↑ 2\n原始分值：4: Borderline\n最新分值：6: Weak accept",
        "test_card_sample_avg": "**示例正式评审均分**\n4.00 → **4.50**（4 位审稿人）",
        "test_card_footer": "测试通知成功 · 后续论文动态将以此类卡片发送。",
        "test_channel_body_named": (
            "渠道「{name}」已连通。\n"
            "示例评审变化：Reviewer A 评分 4 → 6（↑ 2），正式评审均分 4.00 → 4.50。\n"
            "这是一条测试通知，不代表真实论文发生变动。"
        ),
        "test_channel_body_plain": (
            "通知渠道已连通。\n"
            "示例评审变化：Reviewer A 评分 4 → 6（↑ 2），正式评审均分 4.00 → 4.50。\n"
            "这是一条测试通知，不代表真实论文发生变动。"
        ),
        "test_field_reviewer": "示例审稿人",
        "test_field_avg": "示例均分",
        "test_field_avg_val": "4.00 → 4.50 (4 reviews)",
        "type_labels": {
            "review": "正式评审",
            "ai_review": "AI Review",
            "response": "作者回复",
            "comment": "讨论",
            "decision": "决定",
            "meta_review": "元评审",
            "other": "其他记录",
        },
        "milestone_venue_tba": "会议待确认",
        "milestone_stage": "当前阶段",
        "milestone_next": "下一节点",
        "milestone_lead": "提前提醒",
        "milestone_ref_time": "提醒参考时间",
        "milestone_planned_time": "节点计划时间",
        "milestone_tz_beijing": "（北京时间）",
        "milestone_date_only_note": (
            "会议仅公布日期 **{date}**，未公布具体时刻。以上时间是你设置的北京时间提醒参考，"
            "不是会议截止或公布时刻。"
        ),
        "milestone_source_tz": "\n来源时区：{tz}",
        "milestone_disclaimer": "日程为计划安排，请以会议实际公布和 OpenReview 操作窗口为准。",
        "lead_days": "{n} 天",
        "lead_hours": "{n} 小时",
        "lead_minutes": "{n} 分钟",
        "worker_alert_header": "OpenReview Tracker｜检查异常",
        "worker_alert_paper": "论文：{pid}",
        "worker_alert_detail": "连续 {failures} 次检查失败；原因：{summary}；接口 {endpoint}；HTTP {status}。",
        "worker_alert_unknown": "未知",
        "worker_alert_mfa_tail": "已暂停该账号的后台登录请求以避免限流，请在管理台完成 2FA 验证后自动恢复。",
        "worker_alert_retry_tail": "保留上次记录，持续重试。",
        "describe_header": "OpenReview Tracker｜论文有更新",
        "describe_more": "\n…更多内容请查看原文",
        "describe_removed": "不再可见：{nid}（可能是删除或权限变化）",
    },
    "zh-TW": {
        "title_score_update": "OpenReview Tracker · 評審評分更新",
        "title_paper_update": "OpenReview Tracker · 論文動態",
        "title_decision_update": "OpenReview Tracker · 錄用決定更新",
        "title_baseline": "OpenReview Tracker · 監控已就緒",
        "title_check_error": "OpenReview Tracker · 檢查異常",
        "title_notice": "OpenReview Tracker · 通知",
        "title_milestone": "OpenReview Tracker · 節點提醒",
        "title_test_card": "OpenReview Tracker · 卡片樣式測試",
        "title_test_channel": "OpenReview Tracker · 通知管道測試",
        "btn_view_paper": "檢視論文與討論",
        "btn_open_openreview": "開啟 OpenReview",
        "link_view_openreview": "檢視 OpenReview 原文",
        "no_numeric_score": "尚無數值評分",
        "not_provided": "未提供",
        "count_reviewers": "（{count}位）",
        "prev_avg_heading": "原正式評審均分",
        "curr_avg_heading": "最新正式評審均分",
        "official_avg_heading": "正式評審均分",
        "scored_progress": "已提供數值評分：{old_scored}/{old_total} → {new_scored}/{new_total} 位正式審稿人",
        "new_review_prefix": "新增評審 · ",
        "removed_review_prefix": "評審不再可見 · ",
        "new_score_label": "新增評分",
        "prev_score_removed": "上次評分 **{score}** → 目前不可見",
        "raw_score_old": "原始分值：",
        "raw_score_new": "最新分值：",
        "dim_removed": "{label}：**{score}** → 目前不可見",
        "paper_info": "論文資訊",
        "action_added": "新增",
        "action_modified": "修改",
        "removed_fields": "移除欄位：",
        "metadata_updated": "紀錄或修改時間已更新。",
        "record_removed_title": "紀錄不再可見",
        "record_removed_body": "{nid} · 可能是刪除或存取權限變更。",
        "more_updates": "另有 **{remaining}** 筆內容更新，請開啟論文檢視。",
        "generic_update": "可見紀錄有更新，請開啟原文檢視。",
        "footer_snapshot": "OpenReview Tracker · 依目前帳號可見內容之快照比對",
        "baseline_body": "已建立首次基線，包含 **{count}** 筆可見紀錄。後續變動將自動通知。",
        "test_card_heading": "**飛書卡片已連線**\n這是一則樣式測試，不代表真實論文發生變動。",
        "test_card_sample_reviewer": "**範例審稿人 A**\n評分 **4 → 6**　↑ 2\n原始分值：4: Borderline\n最新分值：6: Weak accept",
        "test_card_sample_avg": "**範例正式評審均分**\n4.00 → **4.50**（4 位審稿人）",
        "test_card_footer": "測試通知成功 · 後續論文動態將以此類卡片發送。",
        "test_channel_body_named": (
            "管道「{name}」已連通。\n"
            "範例評審變化：Reviewer A 評分 4 → 6（↑ 2），正式評審均分 4.00 → 4.50。\n"
            "這是一則測試通知，不代表真實論文發生變動。"
        ),
        "test_channel_body_plain": (
            "通知管道已連通。\n"
            "範例評審變化：Reviewer A 評分 4 → 6（↑ 2），正式評審均分 4.00 → 4.50。\n"
            "這是一則測試通知，不代表真實論文發生變動。"
        ),
        "test_field_reviewer": "範例審稿人",
        "test_field_avg": "範例均分",
        "test_field_avg_val": "4.00 → 4.50 (4 reviews)",
        "type_labels": {
            "review": "正式評審",
            "ai_review": "AI Review",
            "response": "作者回覆",
            "comment": "討論",
            "decision": "錄用決定",
            "meta_review": "元評審",
            "other": "其他紀錄",
        },
        "milestone_venue_tba": "會議待確認",
        "milestone_stage": "目前階段",
        "milestone_next": "下一節點",
        "milestone_lead": "提前提醒",
        "milestone_ref_time": "提醒參考時間",
        "milestone_planned_time": "節點計畫時間",
        "milestone_tz_beijing": "（台北／北京時間 UTC+8）",
        "milestone_date_only_note": (
            "會議僅公布日期 **{date}**，未公布具體時刻。以上時間為您設定的 UTC+8 提醒參考，"
            "並非會議截止或公布時刻。"
        ),
        "milestone_source_tz": "\n來源時區：{tz}",
        "milestone_disclaimer": "時程為計畫安排，請以會議實際公告與 OpenReview 操作視窗為準。",
        "lead_days": "{n} 天",
        "lead_hours": "{n} 小時",
        "lead_minutes": "{n} 分鐘",
        "worker_alert_header": "OpenReview Tracker｜檢查異常",
        "worker_alert_paper": "論文：{pid}",
        "worker_alert_detail": "連續 {failures} 次檢查失敗；原因：{summary}；介面 {endpoint}；HTTP {status}。",
        "worker_alert_unknown": "未知",
        "worker_alert_mfa_tail": "已暫停該帳號的背景登入請求以避免限流，請至管理台完成 2FA 驗證後自動恢復。",
        "worker_alert_retry_tail": "保留上次紀錄，持續重試。",
        "describe_header": "OpenReview Tracker｜論文有更新",
        "describe_more": "\n…更多內容請檢視原文",
        "describe_removed": "不再可見：{nid}（可能是刪除或權限變更）",
    },
    "en": {
        "title_score_update": "OpenReview Tracker · Score Update",
        "title_paper_update": "OpenReview Tracker · Paper Update",
        "title_decision_update": "OpenReview Tracker · Decision Update",
        "title_baseline": "OpenReview Tracker · Monitoring Ready",
        "title_check_error": "OpenReview Tracker · Check Error",
        "title_notice": "OpenReview Tracker · Notice",
        "title_milestone": "OpenReview Tracker · Milestone Reminder",
        "title_test_card": "OpenReview Tracker · Card Style Test",
        "title_test_channel": "OpenReview Tracker · Notification Channel Test",
        "btn_view_paper": "View Paper & Discussion",
        "btn_open_openreview": "Open OpenReview",
        "link_view_openreview": "View on OpenReview",
        "no_numeric_score": "No numeric scores yet",
        "not_provided": "Not provided",
        "count_reviewers": " ({count})",
        "prev_avg_heading": "Previous Official Average",
        "curr_avg_heading": "Latest Official Average",
        "official_avg_heading": "Official Review Average",
        "scored_progress": "Numeric scores: {old_scored}/{old_total} → {new_scored}/{new_total} official reviewers",
        "new_review_prefix": "New Review · ",
        "removed_review_prefix": "Review Hidden · ",
        "new_score_label": "New score",
        "prev_score_removed": "Previous score **{score}** → no longer visible",
        "raw_score_old": "Previous value: ",
        "raw_score_new": "Latest value: ",
        "dim_removed": "{label}: **{score}** → no longer visible",
        "paper_info": "Paper Metadata",
        "action_added": "Added ",
        "action_modified": "Updated ",
        "removed_fields": "Removed fields: ",
        "metadata_updated": "Record or modification timestamp updated.",
        "record_removed_title": "Record No Longer Visible",
        "record_removed_body": "{nid} · May have been deleted or permissions changed.",
        "more_updates": "**{remaining}** additional update(s); open the paper on OpenReview to view.",
        "generic_update": "Visible records updated; open OpenReview to view details.",
        "footer_snapshot": "OpenReview Tracker · Snapshot diff from visible notes",
        "baseline_body": "Initial baseline captured with **{count}** visible record(s). Future changes will trigger alerts automatically.",
        "test_card_heading": "**Feishu / Lark Card Connected**\nThis is a test notification and does not reflect an actual paper change.",
        "test_card_sample_reviewer": "**Sample Reviewer A**\nScore **4 → 6**  ↑ 2\nPrevious value: 4: Borderline\nLatest value: 6: Weak accept",
        "test_card_sample_avg": "**Sample Official Average**\n4.00 → **4.50** (4 reviewers)",
        "test_card_footer": "Test notification succeeded · Future paper updates will arrive in this format.",
        "test_channel_body_named": (
            'Channel "{name}" is connected.\n'
            "Sample review change: Reviewer A score 4 → 6 (↑ 2), official mean 4.00 → 4.50.\n"
            "This is a test notification and does not reflect an actual paper change."
        ),
        "test_channel_body_plain": (
            "Notification channel is connected.\n"
            "Sample review change: Reviewer A score 4 → 6 (↑ 2), official mean 4.00 → 4.50.\n"
            "This is a test notification and does not reflect an actual paper change."
        ),
        "test_field_reviewer": "Sample Reviewer",
        "test_field_avg": "Sample Mean",
        "test_field_avg_val": "4.00 → 4.50 (4 reviews)",
        "type_labels": {
            "review": "Official Review",
            "ai_review": "AI Review",
            "response": "Author Response",
            "comment": "Comment",
            "decision": "Decision",
            "meta_review": "Meta-Review",
            "other": "Other Note",
        },
        "milestone_venue_tba": "Venue TBA",
        "milestone_stage": "Current Stage",
        "milestone_next": "Next Milestone",
        "milestone_lead": "Lead Time",
        "milestone_ref_time": "Reminder Reference Time",
        "milestone_planned_time": "Scheduled Milestone Time",
        "milestone_tz_beijing": " (UTC+8)",
        "milestone_date_only_note": (
            "Only the date **{date}** was announced without a specific time. "
            "The time above is your configured UTC+8 reminder reference, not an official deadline."
        ),
        "milestone_source_tz": "\nSource timezone: {tz}",
        "milestone_disclaimer": "Schedules are tentative; please follow official conference announcements and OpenReview windows.",
        "lead_days": "{n}d",
        "lead_hours": "{n}h",
        "lead_minutes": "{n}m",
        "worker_alert_header": "OpenReview Tracker | Check Error",
        "worker_alert_paper": "Paper: {pid}",
        "worker_alert_detail": "{failures} consecutive check failures; reason: {summary}; endpoint {endpoint}; HTTP {status}.",
        "worker_alert_unknown": "unknown",
        "worker_alert_mfa_tail": "Background logins are paused to avoid rate limits; complete 2FA verification in the console to resume.",
        "worker_alert_retry_tail": "Previous snapshot retained; automatic retries will continue.",
        "describe_header": "OpenReview Tracker | Paper Updated",
        "describe_more": "\n…View full details on OpenReview",
        "describe_removed": "No longer visible: {nid} (deleted or permissions changed)",
    },
    "ja": {
        "title_score_update": "OpenReview Tracker · 査読スコア更新",
        "title_paper_update": "OpenReview Tracker · 論文の更新",
        "title_decision_update": "OpenReview Tracker · 採択決定の更新",
        "title_baseline": "OpenReview Tracker · 監視準備完了",
        "title_check_error": "OpenReview Tracker · チェックエラー",
        "title_notice": "OpenReview Tracker · 通知",
        "title_milestone": "OpenReview Tracker · マイルストーン通知",
        "title_test_card": "OpenReview Tracker · カード表示テスト",
        "title_test_channel": "OpenReview Tracker · 通知チャネルテスト",
        "btn_view_paper": "論文とディスカッションを見る",
        "btn_open_openreview": "OpenReview を開く",
        "link_view_openreview": "OpenReview で原文を見る",
        "no_numeric_score": "数値スコアなし",
        "not_provided": "未提供",
        "count_reviewers": "（{count}名）",
        "prev_avg_heading": "変更前の公式査読平均",
        "curr_avg_heading": "最新の公式査読平均",
        "official_avg_heading": "公式査読平均",
        "scored_progress": "数値スコア提供数：{old_scored}/{old_total} → {new_scored}/{new_total} 名の公式査読者",
        "new_review_prefix": "新規査読 · ",
        "removed_review_prefix": "査読が非表示 · ",
        "new_score_label": "新規スコア",
        "prev_score_removed": "前回のスコア **{score}** → 現在非表示",
        "raw_score_old": "変更前の値：",
        "raw_score_new": "最新の値：",
        "dim_removed": "{label}：**{score}** → 現在非表示",
        "paper_info": "論文情報",
        "action_added": "追加：",
        "action_modified": "更新：",
        "removed_fields": "削除された項目：",
        "metadata_updated": "記録または更新日時が変更されました。",
        "record_removed_title": "記録が非表示になりました",
        "record_removed_body": "{nid} · 削除または閲覧権限の変更の可能性があります。",
        "more_updates": "ほか **{remaining}** 件の更新があります。OpenReview でご確認ください。",
        "generic_update": "閲覧可能な記録が更新されました。OpenReview で詳細をご確認ください。",
        "footer_snapshot": "OpenReview Tracker · 現在のアカウントで閲覧可能なスナップショットの差分",
        "baseline_body": "初回ベースラインを作成しました（閲覧可能な記録 **{count}** 件）。今後の変更は自動で通知されます。",
        "test_card_heading": "**Feishu / Lark カード接続済み**\nこれは表示テストです。実際の論文変更ではありません。",
        "test_card_sample_reviewer": "**サンプル査読者 A**\nスコア **4 → 6**　↑ 2\n変更前の値：4: Borderline\n最新の値：6: Weak accept",
        "test_card_sample_avg": "**サンプル公式査読平均**\n4.00 → **4.50**（4 名の査読者）",
        "test_card_footer": "テスト通知に成功しました · 今後の論文更新はこの形式で届きます。",
        "test_channel_body_named": (
            "チャネル「{name}」に接続しました。\n"
            "サンプル変更：Reviewer A スコア 4 → 6（↑ 2）、公式平均 4.00 → 4.50。\n"
            "これはテスト通知であり、実際の論文変更ではありません。"
        ),
        "test_channel_body_plain": (
            "通知チャネルに接続しました。\n"
            "サンプル変更：Reviewer A スコア 4 → 6（↑ 2）、公式平均 4.00 → 4.50。\n"
            "これはテスト通知であり、実際の論文変更ではありません。"
        ),
        "test_field_reviewer": "サンプル査読者",
        "test_field_avg": "サンプル平均",
        "test_field_avg_val": "4.00 → 4.50 (4 reviews)",
        "type_labels": {
            "review": "公式査読",
            "ai_review": "AI Review",
            "response": "著者回答",
            "comment": "コメント",
            "decision": "採択決定",
            "meta_review": "メタレビュー",
            "other": "その他の記録",
        },
        "milestone_venue_tba": "会議未定",
        "milestone_stage": "現在のステージ",
        "milestone_next": "次のマイルストーン",
        "milestone_lead": "事前通知",
        "milestone_ref_time": "リマインダー基準時刻",
        "milestone_planned_time": "予定時刻",
        "milestone_tz_beijing": "（UTC+8）",
        "milestone_date_only_note": (
            "会議では日付 **{date}** のみが公開されており、時刻は未発表です。"
            "上記は設定された UTC+8 のリマインダー時刻であり、公式締切ではありません。"
        ),
        "milestone_source_tz": "\n元のタイムゾーン：{tz}",
        "milestone_disclaimer": "日程は予定です。正確な情報は会議公式発表および OpenReview をご確認ください。",
        "lead_days": "{n} 日前",
        "lead_hours": "{n} 時間前",
        "lead_minutes": "{n} 分前",
        "worker_alert_header": "OpenReview Tracker｜チェックエラー",
        "worker_alert_paper": "論文：{pid}",
        "worker_alert_detail": "{failures} 回連続でチェックに失敗しました。原因：{summary}、エンドポイント {endpoint}、HTTP {status}。",
        "worker_alert_unknown": "不明",
        "worker_alert_mfa_tail": "レート制限を防ぐためバックグラウンドログインを一時停止しました。管理画面で 2FA 認証を完了すると自動再開します。",
        "worker_alert_retry_tail": "前回のスナップショットを保持し、自動再試行を継続します。",
        "describe_header": "OpenReview Tracker｜論文が更新されました",
        "describe_more": "\n…詳細は OpenReview でご確認ください",
        "describe_removed": "非表示：{nid}（削除または権限変更の可能性）",
    },
    "ko": {
        "title_score_update": "OpenReview Tracker · 리뷰 점수 업데이트",
        "title_paper_update": "OpenReview Tracker · 논문 업데이트",
        "title_decision_update": "OpenReview Tracker · 채택 결정 업데이트",
        "title_baseline": "OpenReview Tracker · 모니터링 준비 완료",
        "title_check_error": "OpenReview Tracker · 확인 오류",
        "title_notice": "OpenReview Tracker · 알림",
        "title_milestone": "OpenReview Tracker · 일정 리마인더",
        "title_test_card": "OpenReview Tracker · 카드 스타일 테스트",
        "title_test_channel": "OpenReview Tracker · 알림 채널 테스트",
        "btn_view_paper": "논문 및 토론 보기",
        "btn_open_openreview": "OpenReview 열기",
        "link_view_openreview": "OpenReview에서 원문 보기",
        "no_numeric_score": "숫자 점수 없음",
        "not_provided": "미제공",
        "count_reviewers": " ({count}명)",
        "prev_avg_heading": "이전 공식 리뷰 평균",
        "curr_avg_heading": "최신 공식 리뷰 평균",
        "official_avg_heading": "공식 리뷰 평균",
        "scored_progress": "숫자 점수 제출: {old_scored}/{old_total} → {new_scored}/{new_total}명 공식 리뷰어",
        "new_review_prefix": "새 리뷰 · ",
        "removed_review_prefix": "리뷰 숨김 · ",
        "new_score_label": "새 점수",
        "prev_score_removed": "이전 점수 **{score}** → 현재 표시되지 않음",
        "raw_score_old": "이전 값: ",
        "raw_score_new": "최신 값: ",
        "dim_removed": "{label}: **{score}** → 현재 표시되지 않음",
        "paper_info": "논문 정보",
        "action_added": "추가: ",
        "action_modified": "수정: ",
        "removed_fields": "제거된 항목: ",
        "metadata_updated": "기록 또는 수정 시각이 업데이트되었습니다.",
        "record_removed_title": "기록이 더 이상 표시되지 않음",
        "record_removed_body": "{nid} · 삭제되었거나 접근 권한이 변경되었을 수 있습니다.",
        "more_updates": "추가 업데이트 **{remaining}**건이 있습니다. OpenReview에서 확인하세요.",
        "generic_update": "표시 가능한 기록이 업데이트되었습니다. OpenReview에서 확인하세요.",
        "footer_snapshot": "OpenReview Tracker · 현재 계정에서 확인 가능한 스냅샷 비교",
        "baseline_body": "초기 기준선을 생성했습니다(표시 가능한 기록 **{count}**건). 이후 변경 사항은 자동으로 알림을 보냅니다.",
        "test_card_heading": "**Feishu / Lark 카드 연결됨**\n이 메시지는 스타일 테스트이며 실제 논문 변경 사항이 아닙니다.",
        "test_card_sample_reviewer": "**샘플 리뷰어 A**\n점수 **4 → 6**  ↑ 2\n이전 값: 4: Borderline\n최신 값: 6: Weak accept",
        "test_card_sample_avg": "**샘플 공식 리뷰 평균**\n4.00 → **4.50** (리뷰어 4명)",
        "test_card_footer": "테스트 알림 성공 · 이후 논문 업데이트가 이 형식으로 전송됩니다.",
        "test_channel_body_named": (
            '"{name}" 채널이 연결되었습니다.\n'
            "샘플 변경: Reviewer A 점수 4 → 6 (↑ 2), 공식 평균 4.00 → 4.50.\n"
            "이 메시지는 테스트 알림이며 실제 논문 변경 사항이 아닙니다."
        ),
        "test_channel_body_plain": (
            "알림 채널이 연결되었습니다.\n"
            "샘플 변경: Reviewer A 점수 4 → 6 (↑ 2), 공식 평균 4.00 → 4.50.\n"
            "이 메시지는 테스트 알림이며 실제 논문 변경 사항이 아닙니다."
        ),
        "test_field_reviewer": "샘플 리뷰어",
        "test_field_avg": "샘플 평균",
        "test_field_avg_val": "4.00 → 4.50 (4 reviews)",
        "type_labels": {
            "review": "공식 리뷰",
            "ai_review": "AI Review",
            "response": "저자 답변",
            "comment": "댓글",
            "decision": "채택 결정",
            "meta_review": "메타 리뷰",
            "other": "기타 기록",
        },
        "milestone_venue_tba": "학회 미정",
        "milestone_stage": "현재 단계",
        "milestone_next": "다음 일정",
        "milestone_lead": "사전 알림",
        "milestone_ref_time": "알림 기준 시각",
        "milestone_planned_time": "예정 시각",
        "milestone_tz_beijing": " (UTC+8)",
        "milestone_date_only_note": (
            "학회에서 날짜 **{date}**만 공지하고 구체적인 시각은 발표하지 않았습니다. "
            "위 시각은 설정한 UTC+8 알림 기준 시각이며 공식 마감 시각이 아닙니다."
        ),
        "milestone_source_tz": "\n원본 시간대: {tz}",
        "milestone_disclaimer": "일정은 예정 사항이며 실제 학회 공지 및 OpenReview 일정을 기준으로 확인하세요.",
        "lead_days": "{n}일 전",
        "lead_hours": "{n}시간 전",
        "lead_minutes": "{n}분 전",
        "worker_alert_header": "OpenReview Tracker | 확인 오류",
        "worker_alert_paper": "논문: {pid}",
        "worker_alert_detail": "{failures}회 연속 확인 실패; 원인: {summary}; 엔드포인트 {endpoint}; HTTP {status}.",
        "worker_alert_unknown": "알 수 없음",
        "worker_alert_mfa_tail": "요청 제한 방지를 위해 백그라운드 로그인을 일시 중지했습니다. 콘솔에서 2FA 인증을 완료하면 자동 재개됩니다.",
        "worker_alert_retry_tail": "이전 스냅샷을 유지하며 자동으로 재시도합니다.",
        "describe_header": "OpenReview Tracker | 논문 업데이트",
        "describe_more": "\n…자세한 내용은 OpenReview에서 확인하세요",
        "describe_removed": "표시되지 않음: {nid} (삭제 또는 권한 변경)",
    },
    "de": {
        "title_score_update": "OpenReview Tracker · Bewertungsupdate",
        "title_paper_update": "OpenReview Tracker · Einreichungsupdate",
        "title_decision_update": "OpenReview Tracker · Entscheidungsupdate",
        "title_baseline": "OpenReview Tracker · Überwachung bereit",
        "title_check_error": "OpenReview Tracker · Prüffehler",
        "title_notice": "OpenReview Tracker · Hinweis",
        "title_milestone": "OpenReview Tracker · Meilenstein-Erinnerung",
        "title_test_card": "OpenReview Tracker · Kartentest",
        "title_test_channel": "OpenReview Tracker · Kanaltest",
        "btn_view_paper": "Beitrag & Diskussion öffnen",
        "btn_open_openreview": "OpenReview öffnen",
        "link_view_openreview": "Auf OpenReview ansehen",
        "no_numeric_score": "Noch keine numerischen Bewertungen",
        "not_provided": "Nicht angegeben",
        "count_reviewers": " ({count})",
        "prev_avg_heading": "Vorheriger Durchschnitt",
        "curr_avg_heading": "Aktueller Durchschnitt",
        "official_avg_heading": "Durchschnitt offizieller Gutachten",
        "scored_progress": "Numerische Bewertungen: {old_scored}/{old_total} → {new_scored}/{new_total} offizielle Gutachter",
        "new_review_prefix": "Neues Gutachten · ",
        "removed_review_prefix": "Gutachten ausgeblendet · ",
        "new_score_label": "Neue Bewertung",
        "prev_score_removed": "Vorherige Bewertung **{score}** → nicht mehr sichtbar",
        "raw_score_old": "Vorheriger Wert: ",
        "raw_score_new": "Aktueller Wert: ",
        "dim_removed": "{label}: **{score}** → nicht mehr sichtbar",
        "paper_info": "Metadaten",
        "action_added": "Neu: ",
        "action_modified": "Aktualisiert: ",
        "removed_fields": "Entfernte Felder: ",
        "metadata_updated": "Eintrag oder Zeitstempel aktualisiert.",
        "record_removed_title": "Eintrag nicht mehr sichtbar",
        "record_removed_body": "{nid} · Möglicherweise gelöscht oder Zugriffsrechte geändert.",
        "more_updates": "**{remaining}** weitere Änderung(en); öffnen Sie den Beitrag auf OpenReview.",
        "generic_update": "Sichtbare Einträge wurden aktualisiert; öffnen Sie OpenReview für Details.",
        "footer_snapshot": "OpenReview Tracker · Snapshot-Vergleich der sichtbaren Einträge",
        "baseline_body": "Erste Baseline mit **{count}** sichtbaren Einträgen erfasst. Künftige Änderungen werden automatisch gemeldet.",
        "test_card_heading": "**Feishu / Lark-Karte verbunden**\nDies ist eine Testbenachrichtigung und spiegelt keine echte Änderung wider.",
        "test_card_sample_reviewer": "**Beispiel-Gutachter A**\nBewertung **4 → 6**  ↑ 2\nVorheriger Wert: 4: Borderline\nAktueller Wert: 6: Weak accept",
        "test_card_sample_avg": "**Beispiel-Durchschnitt**\n4.00 → **4.50** (4 Gutachter)",
        "test_card_footer": "Test erfolgreich · Künftige Updates erscheinen in diesem Format.",
        "test_channel_body_named": (
            'Kanal „{name}“ ist verbunden.\n'
            "Beispieländerung: Reviewer A Bewertung 4 → 6 (↑ 2), Durchschnitt 4.00 → 4.50.\n"
            "Dies ist eine Testbenachrichtigung und keine echte Änderung."
        ),
        "test_channel_body_plain": (
            "Benachrichtigungskanal ist verbunden.\n"
            "Beispieländerung: Reviewer A Bewertung 4 → 6 (↑ 2), Durchschnitt 4.00 → 4.50.\n"
            "Dies ist eine Testbenachrichtigung und keine echte Änderung."
        ),
        "test_field_reviewer": "Beispiel-Gutachter",
        "test_field_avg": "Beispiel-Durchschnitt",
        "test_field_avg_val": "4.00 → 4.50 (4 reviews)",
        "type_labels": {
            "review": "Offizielles Gutachten",
            "ai_review": "AI Review",
            "response": "Autorenantwort",
            "comment": "Kommentar",
            "decision": "Entscheidung",
            "meta_review": "Meta-Review",
            "other": "Sonstiger Eintrag",
        },
        "milestone_venue_tba": "Konferenz offen",
        "milestone_stage": "Aktuelle Phase",
        "milestone_next": "Nächster Meilenstein",
        "milestone_lead": "Vorlaufzeit",
        "milestone_ref_time": "Referenzzeit der Erinnerung",
        "milestone_planned_time": "Geplanter Termin",
        "milestone_tz_beijing": " (UTC+8)",
        "milestone_date_only_note": (
            "Es wurde nur das Datum **{date}** ohne Uhrzeit veröffentlicht. "
            "Die obige Zeit ist Ihre UTC+8-Erinnerungsreferenz, keine offizielle Frist."
        ),
        "milestone_source_tz": "\nQuell-Zeitzone: {tz}",
        "milestone_disclaimer": "Termine sind vorläufig; maßgeblich sind offizielle Konferenzankündigungen und OpenReview.",
        "lead_days": "{n} T.",
        "lead_hours": "{n} Std.",
        "lead_minutes": "{n} Min.",
        "worker_alert_header": "OpenReview Tracker | Prüffehler",
        "worker_alert_paper": "Beitrag: {pid}",
        "worker_alert_detail": "{failures} fehlgeschlagene Prüfungen in Folge; Grund: {summary}; Endpunkt {endpoint}; HTTP {status}.",
        "worker_alert_unknown": "unbekannt",
        "worker_alert_mfa_tail": "Hintergrund-Logins wurden pausiert, um Rate-Limits zu vermeiden. Schließen Sie die 2FA-Verifizierung in der Konsole ab.",
        "worker_alert_retry_tail": "Letzter Snapshot bleibt erhalten; automatische Wiederholung läuft weiter.",
        "describe_header": "OpenReview Tracker | Einreichung aktualisiert",
        "describe_more": "\n…Vollständige Details auf OpenReview ansehen",
        "describe_removed": "Nicht mehr sichtbar: {nid} (gelöscht oder Rechte geändert)",
    },
}


def notification_copy(lang: str | None = None) -> dict[str, Any]:
    return NOTIFICATION_COPY[normalize_locale(lang)]


def all_localized_values(key: str) -> tuple[str, ...]:
    return tuple(str(catalog[key]) for catalog in NOTIFICATION_COPY.values() if key in catalog)
