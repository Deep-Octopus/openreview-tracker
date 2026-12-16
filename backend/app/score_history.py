"""Persistent score history timeline and trajectory aggregation per review & field."""
from __future__ import annotations

import sqlite3
import time
from typing import Any

from .paper_details import note_kind, score_scale
from .score_parser import analyze_notes_scores, normalize_field_key


def initialize(db) -> None:
    db.execute(
        """CREATE TABLE IF NOT EXISTS score_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            paper TEXT NOT NULL,
            recorded_at REAL NOT NULL,
            review_id TEXT NOT NULL,
            reviewer TEXT NOT NULL,
            field TEXT NOT NULL,
            label TEXT NOT NULL,
            role TEXT NOT NULL,
            old_numeric REAL,
            new_numeric REAL,
            old_raw TEXT,
            new_raw TEXT,
            scale_max REAL,
            change_type TEXT NOT NULL
        )"""
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_score_history_paper_time "
        "ON score_history(paper, recorded_at DESC, id DESC)"
    )
    db.commit()


def _reviewer_label(note: dict[str, Any], fallback: str) -> str:
    signatures = note.get("signatures") or []
    return " · ".join(str(s).split("/")[-1].replace("_", " ") for s in signatures) or fallback


def _parse_review_pair(
    before: dict[str, Any] | None,
    after: dict[str, Any],
    *,
    schemas=None,
    venue_prefs=None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    schema_map = schemas or {}
    before_snap = before or {}
    old_parsed: dict[str, Any] = {}
    new_parsed: dict[str, Any] = {}
    for target_kind in ("review", "ai_review"):
        combined = []
        for prefix, snap in (("old:", before_snap), ("new:", after)):
            for nid, note in snap.items():
                if note_kind(note) == target_kind:
                    combined.append({**note, "id": prefix + nid})
        if not combined:
            continue
        analysis = analyze_notes_scores(
            combined,
            schema_fields=schema_map.get(target_kind),
            venue_prefs=venue_prefs,
            log_diagnostics=False,
        )
        for key, value in analysis["per_note"].items():
            if key.startswith("old:"):
                old_parsed[key[4:]] = value
            elif key.startswith("new:"):
                new_parsed[key[4:]] = value
    return old_parsed, new_parsed


def _extract_tracked_items(info: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """Return map of normalized field -> {field, label, role, numeric, raw, scale_max}."""
    if not info:
        return {}
    items: dict[str, dict[str, Any]] = {}
    primary = info.get("score")
    if primary and primary.get("numeric") is not None:
        norm = primary.get("normalized_field") or normalize_field_key(primary.get("field", ""))
        items[norm] = {
            "field": norm,
            "label": str(primary.get("label") or norm),
            "role": "primary",
            "numeric": float(primary["numeric"]),
            "raw": str(primary.get("raw") if primary.get("raw") is not None else primary["numeric"]),
            "scale_max": score_scale(primary),
        }
    for dim in info.get("dimensions") or []:
        if dim.get("numeric") is None:
            continue
        norm = dim.get("normalized_field") or normalize_field_key(dim.get("field", ""))
        if norm in items:
            continue
        items[norm] = {
            "field": norm,
            "label": str(dim.get("label") or norm),
            "role": "subscore",
            "numeric": float(dim["numeric"]),
            "raw": str(dim.get("raw") if dim.get("raw") is not None else dim["numeric"]),
            "scale_max": score_scale(dim),
        }
    return items


def record_snapshot_score_changes(
    db,
    pid: str,
    before: dict[str, Any] | None,
    after: dict[str, Any],
    *,
    schemas=None,
    venue_prefs=None,
    recorded_at: float | None = None,
) -> list[dict[str, Any]]:
    """Compare before/after snapshots and insert initial/updated rows into score_history.

    Caller owns transaction boundaries (does not call db.commit() itself).
    """
    ts = float(time.time() if recorded_at is None else recorded_at)
    old_parsed, new_parsed = _parse_review_pair(before, after, schemas=schemas, venue_prefs=venue_prefs)
    inserted: list[dict[str, Any]] = []

    for nid in sorted(after):
        note = after[nid]
        if note_kind(note) not in {"review", "ai_review"}:
            continue
        reviewer = _reviewer_label(note, nid)
        old_items = _extract_tracked_items(old_parsed.get(nid))
        new_items = _extract_tracked_items(new_parsed.get(nid))
        for field_key, new_item in new_items.items():
            old_item = old_items.get(field_key)
            if old_item is None:
                change_type = "initial"
                old_numeric = None
                old_raw = None
            elif old_item["numeric"] != new_item["numeric"]:
                change_type = "updated"
                old_numeric = old_item["numeric"]
                old_raw = old_item["raw"]
            else:
                continue

            row = {
                "paper": pid,
                "recorded_at": ts,
                "review_id": nid,
                "reviewer": reviewer,
                "field": field_key,
                "label": new_item["label"],
                "role": new_item["role"],
                "old_numeric": old_numeric,
                "new_numeric": new_item["numeric"],
                "old_raw": old_raw,
                "new_raw": new_item["raw"],
                "scale_max": new_item["scale_max"],
                "change_type": change_type,
            }
            db.execute(
                """INSERT INTO score_history (
                    paper, recorded_at, review_id, reviewer, field, label, role,
                    old_numeric, new_numeric, old_raw, new_raw, scale_max, change_type
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    row["paper"],
                    row["recorded_at"],
                    row["review_id"],
                    row["reviewer"],
                    row["field"],
                    row["label"],
                    row["role"],
                    row["old_numeric"],
                    row["new_numeric"],
                    row["old_raw"],
                    row["new_raw"],
                    row["scale_max"],
                    row["change_type"],
                ),
            )
            inserted.append(row)

    return inserted


def load_score_history(db, pid: str, *, limit: int = 200) -> list[dict[str, Any]]:
    if db is None:
        return []
    try:
        rows = db.execute(
            """SELECT id, paper, recorded_at, review_id, reviewer, field, label, role,
                      old_numeric, new_numeric, old_raw, new_raw, scale_max, change_type
               FROM score_history
               WHERE paper = ?
               ORDER BY recorded_at DESC, id DESC
               LIMIT ?""",
            (pid, max(1, min(int(limit), 1000))),
        ).fetchall()
    except sqlite3.OperationalError:
        return []

    result = []
    for r in rows:
        old_num, new_num = r[8], r[9]
        delta = round(new_num - old_num, 6) if (old_num is not None and new_num is not None) else None
        result.append({
            "id": int(r[0]),
            "paper": r[1],
            "recorded_at": float(r[2]),
            "review_id": r[3],
            "reviewer": r[4],
            "field": r[5],
            "label": r[6],
            "role": r[7],
            "old_numeric": float(old_num) if old_num is not None else None,
            "new_numeric": float(new_num) if new_num is not None else None,
            "old_raw": r[10],
            "new_raw": r[11],
            "scale_max": float(r[12]) if r[12] is not None else None,
            "change_type": r[13],
            "delta": delta,
        })
    return result


def build_score_trajectories(history_desc: list[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    """Aggregate chronological score trajectories grouped by review_id -> field.

    Returns:
      {
        review_id: {
          field: {
            "values": [3.5, 4.0, 4.5],
            "raw_values": ["3.5", "4.0", "4.5"],
            "label": "...",
            "role": "primary" | "subscore",
            "scale_max": 5.0 | None,
            "delta": 1.0,
            "changed": True,
            "last_recorded_at": ...,
          }
        }
      }
    """
    chronological = list(reversed(history_desc))
    trajectories: dict[str, dict[str, dict[str, Any]]] = {}

    for item in chronological:
        rid = item["review_id"]
        field = item["field"]
        by_field = trajectories.setdefault(rid, {})
        entry = by_field.get(field)
        if entry is None:
            values: list[float] = []
            raw_values: list[str] = []
            if item["old_numeric"] is not None:
                values.append(float(item["old_numeric"]))
                raw_values.append(str(item["old_raw"] or item["old_numeric"]))
            entry = {
                "values": values,
                "raw_values": raw_values,
                "label": item["label"],
                "role": item["role"],
                "scale_max": item["scale_max"],
                "delta": 0.0,
                "changed": False,
                "last_recorded_at": item["recorded_at"],
            }
            by_field[field] = entry

        if item["new_numeric"] is not None:
            new_val = float(item["new_numeric"])
            if not entry["values"] or entry["values"][-1] != new_val:
                entry["values"].append(new_val)
                entry["raw_values"].append(str(item["new_raw"] or new_val))
        entry["label"] = item["label"]
        entry["role"] = item["role"]
        if item["scale_max"] is not None:
            entry["scale_max"] = item["scale_max"]
        entry["last_recorded_at"] = item["recorded_at"]
        if len(entry["values"]) >= 2:
            entry["delta"] = round(entry["values"][-1] - entry["values"][0], 6)
            entry["changed"] = True
        else:
            entry["delta"] = 0.0
            entry["changed"] = False

    return trajectories


def recent_score_delta_map(db, paper_ids: list[str]) -> dict[str, dict[str, Any] | None]:
    """Return latest primary score delta per paper (or None if no primary score changed)."""
    deltas: dict[str, dict[str, Any] | None] = {pid: None for pid in paper_ids}
    if db is None or not paper_ids:
        return deltas
    try:
        placeholders = ",".join("?" for _ in paper_ids)
        rows = db.execute(
            f"""SELECT paper, recorded_at, review_id, reviewer, field, label, old_numeric, new_numeric, scale_max
                FROM score_history
                WHERE paper IN ({placeholders})
                  AND role = 'primary'
                  AND change_type = 'updated'
                  AND old_numeric IS NOT NULL
                  AND new_numeric IS NOT NULL
                  AND old_numeric != new_numeric
                ORDER BY recorded_at DESC, id DESC""",
            tuple(paper_ids),
        ).fetchall()
    except sqlite3.OperationalError:
        return deltas

    for r in rows:
        pid = r[0]
        if deltas.get(pid) is not None:
            continue
        old_num = float(r[6])
        new_num = float(r[7])
        deltas[pid] = {
            "delta": round(new_num - old_num, 6),
            "recorded_at": float(r[1]),
            "review_id": r[2],
            "reviewer": r[3],
            "field": r[4],
            "label": r[5],
            "old_numeric": old_num,
            "new_numeric": new_num,
            "scale_max": float(r[8]) if r[8] is not None else None,
        }
    return deltas
