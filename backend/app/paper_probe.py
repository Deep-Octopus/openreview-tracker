"""Isolated, read-only paper access check used by the add-monitor flow."""
from contextlib import redirect_stdout
import json
import math
import os
import re
import sys
import time


def metadata_from_note(note):
    content = note.get("content") or {}
    def value(key):
        raw = content.get(key)
        return raw.get("value") if isinstance(raw, dict) else raw
    invitations = note.get("invitations") or [note.get("invitation", "")]
    domain = note.get("domain") or ""
    venue_id = str(value("venueid") or domain or "")
    if not venue_id:
        invitation = next((str(i) for i in invitations if i), "")
        venue_id = invitation.split("/-/")[0]
        venue_id = re.sub(r"/(?:Submission|Blind_Submission|Paper\d+)$", "", venue_id)
    raw_venue = str(value("venue") or "").strip()
    venue = re.sub(r"^Submitted to\s+", "", raw_venue, flags=re.I)
    venue = re.sub(r"\s*(?:Conference\s*)?Submission\s*$", "", venue, flags=re.I).strip()
    if not venue or "/" in venue:
        parts = venue_id.split("/")
        year = next((p for p in parts if re.fullmatch(r"20\d{2}", p)), "")
        org = re.sub(r"\.(?:cc|org|net|com)$", "", parts[0], flags=re.I) if parts else ""
        tracks = [p.replace("_", " ") for p in parts[2:]
                  if p.lower() not in {"conference", "submission", "blind_submission", "-", ""}
                  and not re.fullmatch(r"Paper\d+", p)]
        venue = " ".join(p for p in [org, year, *tracks] if p) if year else venue_id
    return {"id": note.get("id"), "title": str(value("title") or ""),
            "venue": venue or "未识别会议", "venue_id": venue_id,
            "submission_number": note.get("number") or value("paper_number")}


def probe(pid, username=None, password=None, totp_secret=None):
    from .openreview_sessions import ReadClient
    client = ReadClient(username=username, password=password, totp_secret=totp_secret)
    root = client.get_note(pid)
    if root.forum and root.forum != root.id:
        root = client.get_note(root.forum)
    notes = client.get_all_notes(forum=root.id)
    raw = root.to_json()
    # SDK 1.54.x does not include domain in Note.to_json().
    raw["domain"] = getattr(root, "domain", None)
    raw["number"] = getattr(root, "number", None)
    info = metadata_from_note(raw)
    if not info["title"]:
        raise ValueError("Submission title unavailable")
    info.update(visible_notes=len({root.id, *(n.id for n in notes)}),
                checked_at=time.time(), access="account" if username else "public")
    return info


def run():
    pid = sys.argv[1]
    try:
        # Some SDK paths print server responses. Keep them out of the protocol/logs.
        with open(os.devnull, "w") as quiet, redirect_stdout(quiet):
            info = probe(pid, os.getenv("OPENREVIEW_USERNAME") or None,
                         os.getenv("OPENREVIEW_PASSWORD") or None,
                         os.getenv("OPENREVIEW_TOTP_SECRET") or None)
        result = {"ok": True, "paper": info}
    except Exception as exc:
        from .openreview_sessions import RequestFailure
        # Paths such as endpoint=/login are diagnostics, not evidence of bad
        # credentials. Prefer structured failures over matching the word "login".
        if isinstance(exc, RequestFailure):
            category, error = exc.category, exc.as_dict()
        else:
            text = str(exc).lower()
            category = next((kind for status, kind in [
                (426, "client_version"), (429, "rate_limit"), (401, "authentication"), (403, "permission"), (404, "not_found")]
                if re.search(rf"\b{status}\b", text)), "invalid_response")
            error = None
        if category == "mfa_required":
            code, message = 428, ("OpenReview 要求完成双因素验证（动态验证码或邮箱验证码）。"
                                  "请先在账号管理中保存账号并点击“验证登录”，完成后重新检测论文。")
        elif category == "client_version":
            code, message = 426, "OpenReview 客户端版本过旧，服务端拒绝请求，请升级 openreview-py 后重试。"
        elif category == "rate_limit":
            wait = math.ceil(error["retry_after"]) if error and error.get("retry_after") else None
            is_local = error and error.get("error_type") in {"LoginCooldown", "LocalCooldown"}
            source = "本地冷却保护" if is_local else "OpenReview 服务端限流"
            code = 429
            if wait:
                message = f"OpenReview 暂时限流（{source}），请在 {wait} 秒后重新检测。"
            else:
                message = f"OpenReview 暂时限流（{source}），请稍后再检测。"
        elif category == "authentication":
            code, message = 401, "OpenReview 拒绝了登录或会话认证，请在账号管理检查登录信息。"
        elif category == "permission":
            code, message = 403, "OpenReview 拒绝了当前身份的读取请求，请确认选择了对应论文的账号。"
        elif category == "not_found":
            code, message = 404, "未找到论文，或当前身份无法查看。请检查链接及访问账号。"
        elif category == "timeout":
            code, message = 504, "连接 OpenReview 超时，请稍后重试；这不表示论文没有读取权限。"
        elif category == "network":
            code, message = 502, "无法连接 OpenReview（网络或 TLS 连接异常），请稍后重试。"
        elif category == "upstream":
            code, message = 502, "OpenReview 服务暂时异常，请稍后重试。"
        else:
            code, message = 502, "暂时无法解析 OpenReview 的返回内容，请稍后重试。"
        if error:
            message += f"（接口 {error['endpoint']}，HTTP {error['http_status'] or '未知'}）"
        result = {"ok": False, "status": code, "message": message}
        if error:
            result["error"] = error
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    run()
