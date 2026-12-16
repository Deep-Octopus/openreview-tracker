"""Generate structured Rebuttal Markdown packages from visible paper review details."""
from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Any


_COPY = {
    "zh": {
        "doc_subtitle": "OpenReview Rebuttal 整理包",
        "meta_heading": "论文元信息",
        "venue": "会议 / Venue",
        "paper_id": "Paper ID",
        "link": "OpenReview 链接",
        "authors": "作者",
        "keywords": "关键词",
        "tldr": "TL;DR",
        "abstract": "摘要",
        "scores_heading": "多维评分总览",
        "col_reviewer": "审稿人",
        "col_primary": "主评分",
        "col_confidence": "置信度",
        "col_replies": "作者回复",
        "avg_heading": "官方评审均分汇总",
        "no_scores": "暂无正式数值评分。",
        "decision_heading": "录用决定与元评审（Meta-Review / Decision）",
        "reviews_heading": "审稿意见与讨论线程",
        "no_reviews": "暂无可见的审稿意见。",
        "general_heading": "全局讨论 / 其他意见",
        "checklist_heading": "Rebuttal Checklist 模板",
        "checklist_common": "共性核心问题（所有审稿人共同关注）",
        "checklist_common_items": [
            "补充关键消融实验 / 对比基线结果",
            "澄清核心方法动机与理论/实验边界",
            "修正正文与附录中的公式、图表与笔误",
        ],
        "checklist_per_reviewer": "逐审稿人回应清单",
        "checklist_item_tpl": "**{reviewer}**（当前评分：{score}）：回应主要弱点与提问，确认是否需要补充实验",
        "checklist_revision": "正文修改与提交前检查",
        "checklist_revision_items": [
            "整理通用回应（Global Response）并高亮核心新增实验",
            "在修订版 PDF 中用醒目颜色标注改动内容",
            "核对匿名性要求与字数/页数限制",
        ],
        "author_reply": "作者回复",
        "comment": "讨论回复",
        "ai_review_tag": "AI Review",
        "updated_at": "更新时间",
        "trajectory_note": "评分轨迹",
        "generated_by": "由 OpenReview Tracker 导出",
    },
    "en": {
        "doc_subtitle": "OpenReview Rebuttal Packet",
        "meta_heading": "Paper Metadata",
        "venue": "Venue",
        "paper_id": "Paper ID",
        "link": "OpenReview URL",
        "authors": "Authors",
        "keywords": "Keywords",
        "tldr": "TL;DR",
        "abstract": "Abstract",
        "scores_heading": "Multi-Dimensional Score Overview",
        "col_reviewer": "Reviewer",
        "col_primary": "Primary Score",
        "col_confidence": "Confidence",
        "col_replies": "Author Replies",
        "avg_heading": "Official Review Averages",
        "no_scores": "No numeric official review scores available yet.",
        "decision_heading": "Decision & Meta-Review Summary",
        "reviews_heading": "Reviews & Discussion Threads",
        "no_reviews": "No visible reviews yet.",
        "general_heading": "General Discussion",
        "checklist_heading": "Rebuttal Checklist Template",
        "checklist_common": "Shared / Cross-Reviewer Concerns",
        "checklist_common_items": [
            "Add key ablation studies and missing baseline comparisons",
            "Clarify core motivation, assumptions, and experimental boundaries",
            "Fix notation, figures, tables, and minor typos in main text & appendix",
        ],
        "checklist_per_reviewer": "Per-Reviewer Action Items",
        "checklist_item_tpl": "**{reviewer}** (Current Score: {score}): Address major weaknesses and questions; verify additional experiments",
        "checklist_revision": "Revision & Submission Checklist",
        "checklist_revision_items": [
            "Draft concise Global Response highlighting key new results",
            "Highlight manuscript revisions clearly in the updated PDF",
            "Verify anonymity rules and character/page limits",
        ],
        "author_reply": "Author Response",
        "comment": "Comment",
        "ai_review_tag": "AI Review",
        "updated_at": "Updated",
        "trajectory_note": "Trajectory",
        "generated_by": "Exported by OpenReview Tracker",
    },
}


def _esc_cell(value: Any) -> str:
    text = str(value if value is not None else "—").replace("\r", " ").replace("\n", " ").strip()
    return text.replace("|", "\\|") or "—"


def _fmt_num(val: float | int | None) -> str:
    if val is None:
        return "—"
    return f"{val:g}"


def _fmt_ts(ts: float | None) -> str:
    if not ts:
        return ""
    return datetime.fromtimestamp(float(ts), timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _field_label(field: dict[str, Any], norm_lang: str) -> str:
    if norm_lang == "en":
        key = str(field.get("key") or "").strip()
        if key:
            return key.replace("_", " ").strip().title()
    return str(field.get("label") or field.get("key") or "")


def _fmt_field_value(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    if isinstance(value, dict):
        return ", ".join(f"{k}: {v}" for k, v in value.items())
    return str(value).strip()


def _trajectory_text(trajectories: dict[str, Any], review_id: str, field: str) -> str:
    entry = (trajectories.get(review_id) or {}).get(field)
    if not entry or not entry.get("changed") or len(entry.get("values") or []) < 2:
        return ""
    vals = entry["values"]
    return " → ".join(_fmt_num(v) for v in vals)


def safe_export_filename(paper_id: str, title: str, lang: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", str(title or "").strip()).strip("-")[:48]
    pid_clean = re.sub(r"[^A-Za-z0-9_-]+", "", str(paper_id or "paper")) or "paper"
    suffix = "zh" if lang == "zh" else "en"
    return f"rebuttal-{pid_clean}-{slug}-{suffix}.md" if slug else f"rebuttal-{pid_clean}-{suffix}.md"


def build_rebuttal_markdown(details: dict[str, Any], *, lang: str = "zh") -> dict[str, str]:
    """Render a complete, LLM-ready structured Rebuttal Markdown package."""
    norm_lang = "en" if str(lang or "zh").strip().lower().startswith("en") else "zh"
    t = _COPY[norm_lang]

    paper = details.get("paper") or {}
    pid = paper.get("id") or ""
    title = paper.get("title") or pid or "Untitled Paper"
    venue = paper.get("venue") or "—"
    openreview_url = paper.get("openreview_url") or (f"https://openreview.net/forum?id={pid}" if pid else "")
    trajectories = details.get("score_trajectories") or {}

    lines: list[str] = [
        f"# {title}",
        "",
        f"> **{t['doc_subtitle']}** · {t['generated_by']} ({datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')})",
        "",
        f"## 1. {t['meta_heading']}",
        "",
        f"- **{t['venue']}**: {venue}",
        f"- **{t['paper_id']}**: `{pid}`",
    ]
    if openreview_url:
        lines.append(f"- **{t['link']}**: {openreview_url}")
    if paper.get("authors"):
        lines.append(f"- **{t['authors']}**: {', '.join(paper['authors'])}")
    if paper.get("keywords"):
        lines.append(f"- **{t['keywords']}**: {', '.join(paper['keywords'])}")
    if paper.get("tldr"):
        lines.extend(["", f"**{t['tldr']}**: {str(paper['tldr']).strip()}"])
    if paper.get("abstract"):
        lines.extend(["", f"**{t['abstract']}**:", "", str(paper["abstract"]).strip()])

    # Section 2: Multi-dimensional Score Overview Table + Averages
    lines.extend(["", f"## 2. {t['scores_heading']}", ""])
    score_rows = details.get("scores") or []
    score_summary = details.get("score_summary") or {}

    # Collect ordered subscore dimension keys across reviewers
    dim_columns: list[tuple[str, str]] = []
    seen_dims: set[str] = set()
    for row in score_rows:
        for dim in row.get("dimensions") or []:
            key = dim.get("normalized_field") or dim.get("field") or ""
            if key and key not in seen_dims:
                seen_dims.add(key)
                dim_columns.append((key, dim.get("label") or key))

    if score_rows:
        headers = [t["col_reviewer"], t["col_primary"], t["col_confidence"]]
        headers.extend(label for _, label in dim_columns)
        headers.append(t["col_replies"])
        lines.append("| " + " | ".join(_esc_cell(h) for h in headers) + " |")
        lines.append("| " + " | ".join("---" for _ in headers) + " |")

        for row in score_rows:
            rid = row["review_id"]
            sc = row.get("score")
            if sc:
                p_field = sc.get("normalized_field") or sc.get("field") or ""
                traj = _trajectory_text(trajectories, rid, p_field)
                p_val = f"**{_fmt_num(sc.get('numeric'))}**" if sc.get("numeric") is not None else str(sc.get("raw") or "—")
                if sc.get("scale_max"):
                    p_val += f" / {_fmt_num(sc['scale_max'])}"
                if traj:
                    p_val += f" ({traj})"
            else:
                p_val = "—"

            conf = _fmt_num(row.get("confidence_numeric")) if row.get("confidence_numeric") is not None else (row.get("confidence") or "—")
            dims_by_key = {(d.get("normalized_field") or d.get("field")): d for d in (row.get("dimensions") or [])}
            cells = [row["reviewer"], p_val, conf]
            for dkey, _ in dim_columns:
                dim = dims_by_key.get(dkey)
                if dim:
                    dtraj = _trajectory_text(trajectories, rid, dkey)
                    dtext = _fmt_num(dim.get("numeric")) if dim.get("numeric") is not None else str(dim.get("raw") or "—")
                    if dtraj:
                        dtext += f" ({dtraj})"
                    cells.append(dtext)
                else:
                    cells.append("—")
            cells.append(str(row.get("author_reply_count", 0)))
            lines.append("| " + " | ".join(_esc_cell(c) for c in cells) + " |")

        avg_items: list[str] = []
        for g in score_summary.get("groups") or []:
            scale_suffix = f" / {_fmt_num(g.get('scale'))}" if g.get("scale") is not None else ""
            avg_items.append(f"- **{g['label']}**: `{g['average']:.2f}`{scale_suffix} (n={g['count']})")
        for g in score_summary.get("subscore_averages") or []:
            scale_suffix = f" / {_fmt_num(g.get('scale'))}" if g.get("scale") is not None else ""
            avg_items.append(f"- **{g['label']}**: `{g['average']:.2f}`{scale_suffix} (n={g['count']})")
        if avg_items:
            lines.extend(["", f"### {t['avg_heading']}", "", *avg_items])
    else:
        lines.append(t["no_scores"])

    # Section 3: Decision & Meta-Review
    notes_by_id = {n["id"]: n for n in (details.get("notes") or [])}
    decision_notes = [n for n in (details.get("notes") or []) if n.get("kind") in {"decision", "meta_review"}]
    if decision_notes:
        lines.extend(["", f"## 3. {t['decision_heading']}", ""])
        for dn in decision_notes:
            sig = " · ".join(dn.get("signatures") or []) or dn.get("type_label", "")
            heading = f"### {dn.get('title') or dn.get('type_label')}"
            if sig:
                heading += f" ({sig})"
            lines.append(heading)
            if dn.get("rating"):
                lines.append(f"- **{t['col_primary']}**: {dn['rating']}")
            if dn.get("modified_at"):
                lines.append(f"- **{t['updated_at']}**: {_fmt_ts(dn['modified_at'])}")
            lines.append("")
            for f in dn.get("fields") or []:
                lines.extend([f"**{_field_label(f, norm_lang)}**:", "", _fmt_field_value(f["value"]), ""])

    # Section 4: Reviews & Nested Discussion Threads
    sec_num = 4 if decision_notes else 3
    lines.extend(["", f"## {sec_num}. {t['reviews_heading']}", ""])
    threads = details.get("threads") or []
    if not threads:
        lines.append(t["no_reviews"])
    else:
        for thread in threads:
            rid = thread["review_id"]
            root_note = notes_by_id.get(rid)
            if not root_note:
                continue
            tag = f" [{t['ai_review_tag']}]" if thread.get("kind") == "ai_review" else ""
            lines.append(f"### {thread['reviewer']}{tag}")
            meta_bits: list[str] = []
            sc = root_note.get("score")
            if sc:
                p_field = sc.get("normalized_field") or sc.get("field") or ""
                traj = _trajectory_text(trajectories, rid, p_field)
                score_bit = f"{t['col_primary']}: **{sc.get('raw') or _fmt_num(sc.get('numeric'))}**"
                if traj:
                    score_bit += f" ({t['trajectory_note']}: {traj})"
                meta_bits.append(score_bit)
            if root_note.get("confidence"):
                meta_bits.append(f"{t['col_confidence']}: {root_note['confidence']}")
            for dim in root_note.get("dimensions") or []:
                meta_bits.append(f"{dim.get('label') or dim.get('field')}: {dim.get('raw') or _fmt_num(dim.get('numeric'))}")
            if root_note.get("modified_at"):
                meta_bits.append(f"{t['updated_at']}: {_fmt_ts(root_note['modified_at'])}")
            if meta_bits:
                lines.extend(["", " | ".join(meta_bits)])
            lines.append("")
            dim_keys = {d.get("field") for d in (root_note.get("dimensions") or [])}
            for f in root_note.get("fields") or []:
                if f.get("key") in dim_keys:
                    continue
                lines.extend([f"#### {_field_label(f, norm_lang)}", "", _fmt_field_value(f["value"]), ""])

            # Nested replies in this review thread
            reply_nodes = [node for node in (thread.get("nodes") or []) if node["note_id"] != rid]
            for node in reply_nodes:
                rnote = notes_by_id.get(node["note_id"])
                if not rnote:
                    continue
                depth = max(1, min(int(node.get("depth", 1)), 4))
                indent = ">" * depth
                role_label = t["author_reply"] if rnote.get("kind") == "response" else t["comment"]
                who = " · ".join(rnote.get("signatures") or []) or role_label
                rtitle = str(rnote.get("title") or "").strip()
                title_part = f" — {rtitle}" if rtitle and rtitle != rnote.get("type_label") else ""
                ts_part = f" · {_fmt_ts(rnote['modified_at'])}" if rnote.get("modified_at") else ""
                lines.append(f"{indent} **{who}** ({role_label}{ts_part}){title_part}")
                lines.append(indent)
                for f in rnote.get("fields") or []:
                    val_lines = _fmt_field_value(f["value"]).splitlines() or [""]
                    lines.append(f"{indent} **{_field_label(f, norm_lang)}**: {val_lines[0]}")
                    for extra_line in val_lines[1:]:
                        lines.append(f"{indent} {extra_line}")
                    lines.append(indent)
                lines.append("")

    # General / Unlinked discussions
    general_ids = list(details.get("general_discussion_ids") or []) + list(details.get("unlinked_discussion_ids") or [])
    if general_ids:
        sec_num += 1
        lines.extend([f"## {sec_num}. {t['general_heading']}", ""])
        for gid in general_ids:
            gnote = notes_by_id.get(gid)
            if not gnote:
                continue
            who = " · ".join(gnote.get("signatures") or []) or gnote.get("type_label", "")
            ts_part = f" ({_fmt_ts(gnote['modified_at'])})" if gnote.get("modified_at") else ""
            lines.append(f"### {gnote.get('title') or who}{ts_part}")
            if who:
                lines.append(f"- {who}")
            lines.append("")
            for f in gnote.get("fields") or []:
                lines.extend([f"**{_field_label(f, norm_lang)}**:", "", _fmt_field_value(f["value"]), ""])

    # Final Section: Rebuttal Checklist Template
    sec_num += 1
    lines.extend([
        f"## {sec_num}. {t['checklist_heading']}",
        "",
        f"### {t['checklist_common']}",
        "",
        *[f"- [ ] {item}" for item in t["checklist_common_items"]],
        "",
    ])
    if score_rows:
        lines.extend([f"### {t['checklist_per_reviewer']}", ""])
        for row in score_rows:
            sc = row.get("score")
            sc_str = _fmt_num(sc.get("numeric")) if (sc and sc.get("numeric") is not None) else (sc.get("raw") if sc else "—")
            lines.append("- [ ] " + t["checklist_item_tpl"].format(reviewer=row["reviewer"], score=sc_str))
        lines.append("")

    lines.extend([
        f"### {t['checklist_revision']}",
        "",
        *[f"- [ ] {item}" for item in t["checklist_revision_items"]],
        "",
    ])

    markdown = "\n".join(lines).rstrip() + "\n"
    return {
        "filename": safe_export_filename(pid, title, norm_lang),
        "markdown": markdown,
        "paper_id": pid,
        "lang": norm_lang,
    }
