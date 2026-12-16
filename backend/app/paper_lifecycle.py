"""Paper monitoring lifecycle state (active / archived) and terminal archive suggestions."""
from __future__ import annotations

import math
from typing import Any

ACTIVE_LIMIT = 50
TOTAL_LIMIT = 500
VALID_STATUSES = ("active", "archived")
VALID_OUTCOMES = ("accepted", "rejected", "withdrawn", "completed")
MAX_ARCHIVE_NOTE_LENGTH = 500


def validate_outcome(outcome: str | None) -> str | None:
    if outcome is None:
        return None
    text = str(outcome).strip().lower()
    if not text:
        return None
    if text not in VALID_OUTCOMES:
        raise ValueError(f"不支持的结项结果：{outcome}")
    return text


def validate_archive_note(note: str | None) -> str:
    if note is None:
        return ""
    text = str(note).strip()
    if len(text) > MAX_ARCHIVE_NOTE_LENGTH:
        raise ValueError(f"归档备注不能超过 {MAX_ARCHIVE_NOTE_LENGTH} 字")
    return text


def paper_state(config: dict[str, Any] | None, pid: str) -> dict[str, Any]:
    """Return a normalized lifecycle state dict for pid; missing entries default to active."""
    raw = ((config or {}).get("paper_states") or {}).get(pid)
    if not isinstance(raw, dict) or raw.get("status") != "archived":
        return {
            "status": "active",
            "archived_at": None,
            "outcome": None,
            "archive_note": "",
            "archived_by": None,
            "snapshot_summary": None,
            "account_removed": False,
        }
    archived_at = raw.get("archived_at")
    if isinstance(archived_at, bool) or not isinstance(archived_at, (int, float)) or not math.isfinite(archived_at):
        archived_at = None
    outcome = raw.get("outcome")
    if outcome not in VALID_OUTCOMES:
        outcome = None
    note = str(raw.get("archive_note") or "")[:MAX_ARCHIVE_NOTE_LENGTH]
    archived_by = raw.get("archived_by")
    if archived_by not in {"manual", "auto"}:
        archived_by = "manual"
    summary = raw.get("snapshot_summary") if isinstance(raw.get("snapshot_summary"), dict) else None
    return {
        "status": "archived",
        "archived_at": archived_at,
        "outcome": outcome,
        "archive_note": note,
        "archived_by": archived_by,
        "snapshot_summary": summary,
        "account_removed": bool(raw.get("account_removed")),
    }


def is_archived(config: dict[str, Any] | None, pid: str) -> bool:
    return paper_state(config, pid)["status"] == "archived"


def active_papers(config: dict[str, Any] | None) -> list[str]:
    cfg = config or {}
    return [pid for pid in cfg.get("papers", []) if not is_archived(cfg, pid)]


def archived_papers(config: dict[str, Any] | None) -> list[str]:
    cfg = config or {}
    return [pid for pid in cfg.get("papers", []) if is_archived(cfg, pid)]


def normalize_paper_states(config: dict[str, Any]) -> bool:
    """Ensure existing paper_states entries are well-formed without touching legacy configs."""
    if "paper_states" not in config:
        return False
    raw_states = config.get("paper_states")
    if not isinstance(raw_states, dict):
        config["paper_states"] = {}
        return True
    changed = False
    known = set(config.get("papers", []))
    cleaned: dict[str, dict[str, Any]] = {}
    for pid, entry in raw_states.items():
        if pid not in known:
            changed = True
            continue
        if not isinstance(entry, dict) or entry.get("status") != "archived":
            # Active is the default; only archived entries need explicit persistence.
            changed = True
            continue
        normalized = paper_state({"paper_states": {pid: entry}}, pid)
        if normalized != entry:
            changed = True
        cleaned[pid] = normalized
    if changed:
        config["paper_states"] = cleaned
    return changed


def build_snapshot_summary(score_summary: dict[str, Any] | None, visible_notes: int = 0) -> dict[str, Any]:
    summary = score_summary or {}
    return {
        "final_average": summary.get("average"),
        "scale": summary.get("scale"),
        "review_count": int(summary.get("review_count") or 0),
        "scored_count": int(summary.get("scored_count") or 0),
        "visible_notes": int(visible_notes or 0),
    }


def _infer_decision_outcome(detail: str) -> str:
    lower = str(detail or "").strip().lower()
    if not lower:
        return "completed"
    if "withdraw" in lower:
        return "withdrawn"
    if "reject" in lower and "not reject" not in lower:
        return "rejected"
    if any(tok in lower for tok in ("accept", "oral", "spotlight", "poster", "findings")):
        return "accepted"
    return "completed"


def archive_suggestion_for(progress: dict[str, Any] | None, status: str) -> dict[str, Any]:
    """Compute gentle archive suggestion for terminal active papers. Never auto-archives."""
    if status == "archived":
        return {
            "archive_suggested": False,
            "suggested_outcome": None,
            "archive_suggestion_reason": None,
        }
    state = (progress or {}).get("state")
    detail = str((progress or {}).get("detail") or "")
    if state == "withdrawn":
        return {
            "archive_suggested": True,
            "suggested_outcome": "withdrawn",
            "archive_suggestion_reason": "检测到论文已撤稿，是否完成监控并归档？",
        }
    if state == "desk_rejected":
        return {
            "archive_suggested": True,
            "suggested_outcome": "rejected",
            "archive_suggestion_reason": "检测到论文已被直接拒稿，是否完成监控并归档？",
        }
    if state == "decision_available":
        return {
            "archive_suggested": True,
            "suggested_outcome": _infer_decision_outcome(detail),
            "archive_suggestion_reason": "已检测到最终决定，是否完成监控并归档？",
        }
    return {
        "archive_suggested": False,
        "suggested_outcome": None,
        "archive_suggestion_reason": None,
    }
