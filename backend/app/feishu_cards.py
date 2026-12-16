"""Feishu schema 2.0 cards built from immutable before/after snapshots."""
import html
import json
import re
from urllib.parse import quote

from .paper_details import extract_score, note_kind, content_value, score_scale, summarize_snapshot_scores, TYPE_LABELS
from .paper_probe import metadata_from_note
from .score_parser import analyze_notes_scores, normalize_field_key


def markdown(value, limit=180):
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    text = str(value)
    if len(text) > limit:
        text = text[:limit] + "…"
    text = html.escape(text, quote=False)
    return re.sub(r"([\\`*_\[\]{}|~])", r"\\\1", text)


def md(content):
    return {"tag": "markdown", "content": content}


def card(title, color, elements):
    return {"schema": "2.0", "header": {"template": color, "title": {"tag": "plain_text", "content": title}},
            "body": {"elements": elements}}


def button(url, label="查看论文与讨论"):
    return {"tag": "button", "type": "primary", "text": {"tag": "plain_text", "content": label},
            "behaviors": [{"type": "open_url", "default_url": url, "pc_url": url, "ios_url": url, "android_url": url}]}


def average_text(summary):
    lines = []
    for g in summary.get("groups", [])[:8]:
        lines.append(
            f"{markdown(g['label'], 40)} **{g['average']:.2f}**"
            + (f" / {g['scale']:g}" if g.get("scale") is not None else "")
            + f"（{g['count']}人）"
        )
    subscores = summary.get("subscore_averages") or []
    for g in subscores[:6]:
        lines.append(
            f"{markdown(g['label'], 40)} **{g['average']:.2f}**"
            + (f" / {g['scale']:g}" if g.get("scale") is not None else "")
            + f"（{g['count']}人）"
        )
    if not lines:
        return "尚无数值评分"
    return "\n".join(lines)


def average_columns(before, after):
    return {"tag": "column_set", "columns": [
        {"tag": "column", "width": "weighted", "weight": 1, "elements": [md("**原正式评审均分**\n" + average_text(before))]},
        {"tag": "column", "width": "weighted", "weight": 1, "elements": [md("**最新正式评审均分**\n" + average_text(after))]},
    ]}


def reviewer_name(note, fallback):
    signatures = note.get("signatures") or []
    return " · ".join(str(s).split("/")[-1].replace("_", " ") for s in signatures) or fallback


def score_text(score):
    if not score:
        return "未提供"
    return str(score["numeric"]) if score["numeric"] is not None else str(score["raw"])


def _delta_suffix(old_item, new_item):
    if (old_item and new_item
            and old_item.get("numeric") is not None and new_item.get("numeric") is not None
            and normalize_field_key(old_item.get("field", "")) == normalize_field_key(new_item.get("field", ""))
            and score_scale(old_item) == score_scale(new_item)):
        delta = new_item["numeric"] - old_item["numeric"]
        if delta:
            return f"　{'↑' if delta > 0 else '↓'} {abs(delta):g}"
    return ""


def _parse_review_pair(before, after, schemas=None, venue_prefs=None):
    """Analyze before and after review notes together so heuristic field discovery stays consistent."""
    schema_map = schemas or {}
    old_parsed, new_parsed = {}, {}
    for target_kind in ("review", "ai_review"):
        combined = []
        for prefix, snap in (("old:", before), ("new:", after)):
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


def _comparable_score(item):
    if not item:
        return None
    return (
        normalize_field_key(item.get("field", "")),
        item.get("raw"),
        item.get("numeric"),
        score_scale(item),
    )


def score_change_blocks(before, after, *, schemas=None, venue_prefs=None):
    blocks = []
    old_parsed, new_parsed = _parse_review_pair(before, after, schemas=schemas, venue_prefs=venue_prefs)
    for nid in sorted(set(before) | set(after)):
        old, new = before.get(nid), after.get(nid)
        if not any(note_kind(n) in {"review", "ai_review"} for n in (old, new) if n):
            continue
        old_info = old_parsed.get(nid) or {"score": None, "dimensions": []}
        new_info = new_parsed.get(nid) or {"score": None, "dimensions": []}
        old_score = old_info["score"]
        new_score = new_info["score"]
        primary_changed = _comparable_score(old_score) != _comparable_score(new_score)

        old_dims = {d["normalized_field"]: d for d in old_info.get("dimensions", [])}
        new_dims = {d["normalized_field"]: d for d in new_info.get("dimensions", [])}
        dim_order = list(dict.fromkeys([*(d["normalized_field"] for d in new_info.get("dimensions", [])),
                                        *(d["normalized_field"] for d in old_info.get("dimensions", []))]))
        changed_dims = [
            (old_dims.get(k), new_dims.get(k))
            for k in dim_order
            if _comparable_score(old_dims.get(k)) != _comparable_score(new_dims.get(k))
        ]

        if not primary_changed and not changed_dims:
            continue

        note = new or old
        is_ai = note_kind(note) == "ai_review"
        reviewer = reviewer_name(note, nid)
        heading = markdown(reviewer, 70) + (" · AI Review" if is_ai else "")
        lines = []
        if old is None:
            heading = "新增评审 · " + heading
            if new_score:
                lines.append("新增评分 **" + markdown(score_text(new_score), 90) + "**")
        elif new is None:
            heading = "评审不再可见 · " + heading
            if old_score:
                lines.append("上次评分 **" + markdown(score_text(old_score), 90) + "** → 当前不可见")
        elif primary_changed:
            change = "**" + markdown(score_text(old_score), 90) + " → " + markdown(score_text(new_score), 90) + "**"
            change += _delta_suffix(old_score, new_score)
            lines.append(change)

        if primary_changed:
            if old_score:
                lines.append("原始分值：" + markdown(old_score["raw"], 90))
            if new_score:
                lines.append("最新分值：" + markdown(new_score["raw"], 90))

        for od, nd in changed_dims:
            label = markdown((nd or od)["label"], 40)
            if old is None and nd:
                lines.append(f"{label}：**{markdown(score_text(nd), 60)}**")
            elif new is None and od:
                lines.append(f"{label}：**{markdown(score_text(od), 60)}** → 当前不可见")
            else:
                delta = _delta_suffix(od, nd)
                lines.append(f"{label}：**{markdown(score_text(od), 60)} → {markdown(score_text(nd), 60)}**{delta}")

        blocks.append(md("**" + heading + "**\n" + "\n".join(lines)))
    return blocks


def content_change_blocks(pid, before, after, *, schemas=None, venue_prefs=None):
    blocks = []
    old_parsed, new_parsed = _parse_review_pair(before, after, schemas=schemas, venue_prefs=venue_prefs)
    changed = [(nid, before.get(nid), after[nid]) for nid in sorted(after) if before.get(nid) != after[nid]]
    for nid, old, note in changed:
        kind = "论文信息" if nid == pid else TYPE_LABELS[note_kind(note)]
        who = reviewer_name(note, "")
        heading = ("新增" if old is None else "修改") + kind + (" · " + who if who else "")
        fields, old_fields = note.get("content") or {}, (old or {}).get("content") or {}
        structured = any(note_kind(n) in {"review", "ai_review"} for n in (old, note) if n)
        skipped = set()
        if structured:
            for info in (old_parsed.get(nid), new_parsed.get(nid)):
                if not info:
                    continue
                if info.get("score"):
                    skipped.add(info["score"]["field"])
                for dim in info.get("dimensions", []):
                    skipped.add(dim["field"])
        lines = []
        for key in fields:
            if key in skipped or (old is not None and old_fields.get(key) == fields[key]):
                continue
            value = content_value(fields, key)
            previous = content_value(old_fields, key)
            if old is not None and previous is not None:
                line = markdown(key, 45) + "：" + markdown(previous, 100) + " → " + markdown(value, 100)
            else:
                line = markdown(key, 45) + "：" + markdown(value, 160)
            lines.append(line)
            if len(lines) >= 2:
                break
        removed = sorted(set(old_fields) - set(fields))
        if removed:
            lines.append("移除字段：" + markdown(", ".join(removed), 100))
        if lines:
            blocks.append(md("**" + markdown(heading, 100) + "**\n" + "\n".join(lines)))
        elif not skipped and old != note:
            blocks.append(md("**" + markdown(heading, 100) + "**\n记录或修改时间有更新。"))
    for nid in sorted(set(before) - set(after)):
        blocks.append(md("**记录不再可见**\n" + markdown(nid, 80) + " · 可能是删除或访问权限变化。"))
    # Review text can be long; score changes are never omitted by this cap.
    if len(blocks) > 6:
        remaining = len(blocks) - 6
        blocks = blocks[:6] + [md(f"另有 **{remaining}** 条内容更新，请打开论文查看。")]
    return blocks


def update_cards(pid, before, after, *, schemas=None, venue_prefs=None):
    meta = metadata_from_note(after.get(pid) or before.get(pid) or {"id": pid})
    url = "https://openreview.net/forum?id=" + quote(pid, safe="")
    old_summary = summarize_snapshot_scores(before, schemas=schemas, venue_prefs=venue_prefs, pid=pid)
    new_summary = summarize_snapshot_scores(after, schemas=schemas, venue_prefs=venue_prefs, pid=pid)
    score_blocks = score_change_blocks(before, after, schemas=schemas, venue_prefs=venue_prefs)
    title = "OpenReview Tracker · 评审评分更新" if score_blocks else "OpenReview Tracker · 论文动态"
    color = "orange" if score_blocks else "blue"
    common = [md("**" + markdown(meta["title"] or pid, 260) + "**\n" + markdown(meta["venue"], 100)),
              {"tag": "hr"}]
    if old_summary["review_count"] or new_summary["review_count"]:
        common += [average_columns(old_summary, new_summary),
                   md(f"已提供数值评分：{old_summary['scored_count']}/{old_summary['review_count']} → "
                      f"{new_summary['scored_count']}/{new_summary['review_count']} 位正式审稿人"), {"tag": "hr"}]
    changes = score_blocks + content_change_blocks(pid, before, after, schemas=schemas, venue_prefs=venue_prefs)
    if not changes:
        changes = [md("可见记录有更新，请打开原文查看。")]
    footer = [{"tag": "hr"}, button(url), md("OpenReview Tracker · 基于当前账号可见内容的快照比较")]
    pages, current = [], []
    for block in changes:
        candidate = card(title, color, common + current + [block] + footer)
        if current and len(json.dumps(candidate, ensure_ascii=False).encode()) > 17000:
            pages.append(card(title, color, common + current + footer))
            current = []
        current.append(block)
    if current:
        pages.append(card(title, color, common + current + footer))
    if len(pages) > 1:
        for i, page in enumerate(pages, 1):
            page["header"]["title"]["content"] += f"（{i}/{len(pages)}）"
    return pages


def notice_card(text):
    alert = "检查异常" in text
    ready = "监控已就绪" in text
    title = "OpenReview Tracker · " + ("检查异常" if alert else "监控已就绪" if ready else "通知")
    urls = re.findall(r"https://openreview\.net/(?:forum\?id=|pdf\?id=)[A-Za-z0-9_-]+", text)
    body = re.sub(r"https://openreview\.net/\S+", "", text).strip()
    elements = [md(markdown(body, 1800))]
    if urls:
        elements += [{"tag": "hr"}, button(urls[-1])]
    return card(title, "red" if alert else "green" if ready else "blue", elements)


def baseline_card(pid, snapshot, *, schemas=None, venue_prefs=None):
    meta = metadata_from_note(snapshot.get(pid) or {"id": pid})
    summary = summarize_snapshot_scores(snapshot, schemas=schemas, venue_prefs=venue_prefs, pid=pid)
    url = "https://openreview.net/forum?id=" + quote(pid, safe="")
    return card("OpenReview Tracker · 监控已就绪", "green", [
        md("**" + markdown(meta["title"] or pid, 260) + "**\n" + markdown(meta["venue"], 100)),
        md(f"已建立首次基线，包含 **{len(snapshot)}** 条可见记录。后续变动会自动通知。"),
        {"tag": "hr"}, md("**正式评审均分**\n" + average_text(summary)), button(url)])


def test_card():
    return card("OpenReview Tracker · 卡片样式测试", "blue", [
        md("**飞书卡片已连接**\n这是一条样式测试，不代表真实论文发生变动。"), {"tag": "hr"},
        md("**示例审稿人 A**\n评分 **4 → 6**　↑ 2\n原始分值：4: Borderline\n最新分值：6: Weak accept"),
        md("**示例正式评审均分**\n4.00 → **4.50**（4 位审稿人）"),
        {"tag": "hr"}, button("https://openreview.net", "打开 OpenReview"),
        md("测试通知成功 · 后续论文动态将以此类卡片发送。")])


def encode_card(value):
    return json.dumps({"kind": "feishu_card_v2", "card": value}, ensure_ascii=False)


def decode_card(message):
    if isinstance(message, dict) and message.get("schema") == "2.0":
        return message
    if isinstance(message, str):
        try:
            envelope = json.loads(message)
        except (ValueError, TypeError):
            envelope = None
        if isinstance(envelope, dict) and envelope.get("kind") == "feishu_card_v2":
            return envelope["card"]
        return notice_card(message)
    raise ValueError("Invalid notification message")
