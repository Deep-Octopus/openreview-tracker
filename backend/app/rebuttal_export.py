"""Generate structured Rebuttal Markdown packages from visible paper review details."""
from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Any

from .i18n import DEFAULT_LOCALE, normalize_locale


_COPY: dict[str, dict[str, Any]] = {
    "zh-CN": {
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
    "zh-TW": {
        "doc_subtitle": "OpenReview Rebuttal 整理包",
        "meta_heading": "論文元資訊",
        "venue": "會議 / Venue",
        "paper_id": "Paper ID",
        "link": "OpenReview 連結",
        "authors": "作者",
        "keywords": "關鍵字",
        "tldr": "TL;DR",
        "abstract": "摘要",
        "scores_heading": "多維評分總覽",
        "col_reviewer": "審稿人",
        "col_primary": "主評分",
        "col_confidence": "置信度",
        "col_replies": "作者回覆",
        "avg_heading": "官方評審均分彙總",
        "no_scores": "尚無正式數值評分。",
        "decision_heading": "錄用決定與元評審（Meta-Review / Decision）",
        "reviews_heading": "審稿意見與討論執行緒",
        "no_reviews": "尚無可見的審稿意見。",
        "general_heading": "全域討論 / 其他意見",
        "checklist_heading": "Rebuttal 核對清單範本",
        "checklist_common": "共性核心問題（所有審稿人共同關注）",
        "checklist_common_items": [
            "補充關鍵消融實驗 / 基線比較結果",
            "釐清核心方法動機與理論／實驗邊界",
            "修正正文與附錄中的公式、圖表與筆誤",
        ],
        "checklist_per_reviewer": "逐審稿人回應清單",
        "checklist_item_tpl": "**{reviewer}**（目前評分：{score}）：回應主要弱點與提問，確認是否需補充實驗",
        "checklist_revision": "正文修訂與提交前檢查",
        "checklist_revision_items": [
            "整理通用回應（Global Response）並凸顯核心新增實驗",
            "在修訂版 PDF 中以醒目顏色標註修改內容",
            "核對匿名性規定與字數／頁數限制",
        ],
        "author_reply": "作者回覆",
        "comment": "討論回覆",
        "ai_review_tag": "AI Review",
        "updated_at": "更新時間",
        "trajectory_note": "評分軌跡",
        "generated_by": "由 OpenReview Tracker 匯出",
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
    "ja": {
        "doc_subtitle": "OpenReview リバッタル整理パック",
        "meta_heading": "論文メタ情報",
        "venue": "会議 / Venue",
        "paper_id": "Paper ID",
        "link": "OpenReview リンク",
        "authors": "著者",
        "keywords": "キーワード",
        "tldr": "TL;DR",
        "abstract": "要旨",
        "scores_heading": "多次元スコア一覧",
        "col_reviewer": "査読者",
        "col_primary": "主要スコア",
        "col_confidence": "信頼度",
        "col_replies": "著者回答",
        "avg_heading": "公式査読の平均スコア",
        "no_scores": "数値の公式査読スコアはまだありません。",
        "decision_heading": "採択決定・メタレビュー概要",
        "reviews_heading": "査読コメントとディスカッション",
        "no_reviews": "閲覧可能な査読コメントはまだありません。",
        "general_heading": "全体ディスカッション・その他",
        "checklist_heading": "リバッタル・チェックリスト",
        "checklist_common": "共通の主要課題（複数査読者からの指摘）",
        "checklist_common_items": [
            "主要なアブレーション実験およびベースライン比較を追加する",
            "手法の動機・前提条件・理論および実験上の適用範囲を明確化する",
            "本文および付録の数式・図表・誤植を修正する",
        ],
        "checklist_per_reviewer": "査読者ごとの対応項目",
        "checklist_item_tpl": "**{reviewer}**（現在のスコア：{score}）：主な弱点と質問へ回答し、追加実験の要否を確認する",
        "checklist_revision": "原稿改訂・提出前チェック",
        "checklist_revision_items": [
            "全体回答（Global Response）を作成し主要な追加実験を強調する",
            "改訂版 PDF の変更箇所を分かりやすくハイライトする",
            "匿名化要件および文字数・ページ数制限を確認する",
        ],
        "author_reply": "著者回答",
        "comment": "コメント",
        "ai_review_tag": "AI Review",
        "updated_at": "更新日時",
        "trajectory_note": "スコア推移",
        "generated_by": "OpenReview Tracker によりエクスポート",
    },
    "ko": {
        "doc_subtitle": "OpenReview 리버털 정리 패키지",
        "meta_heading": "논문 메타정보",
        "venue": "학회 / Venue",
        "paper_id": "Paper ID",
        "link": "OpenReview 링크",
        "authors": "저자",
        "keywords": "키워드",
        "tldr": "TL;DR",
        "abstract": "초록",
        "scores_heading": "다차원 점수 요약",
        "col_reviewer": "리뷰어",
        "col_primary": "주요 점수",
        "col_confidence": "신뢰도",
        "col_replies": "저자 답변",
        "avg_heading": "공식 리뷰 평균 점수",
        "no_scores": "아직 숫자 공식 리뷰 점수가 없습니다.",
        "decision_heading": "채택 결정 및 메타 리뷰 요약",
        "reviews_heading": "리뷰 및 토론 스레드",
        "no_reviews": "아직 표시 가능한 리뷰가 없습니다.",
        "general_heading": "전체 토론 / 기타 의견",
        "checklist_heading": "리버털 체크리스트 템플릿",
        "checklist_common": "공통 핵심 쟁점 (여러 리뷰어의 공통 지적)",
        "checklist_common_items": [
            "핵심 절제 실험(Ablation) 및 누락된 베이스라인 비교 추가",
            "핵심 방법론의 동기, 가정 및 이론·실험적 경계 명확화",
            "본문 및 부록의 수식, 그림, 표 및 오탈자 수정",
        ],
        "checklist_per_reviewer": "리뷰어별 대응 항목",
        "checklist_item_tpl": "**{reviewer}** (현재 점수: {score}): 주요 약점 및 질문에 답변하고 추가 실험 필요 여부 확인",
        "checklist_revision": "원고 수정 및 제출 전 점검",
        "checklist_revision_items": [
            "핵심 신규 실험 결과를 강조한 공통 답변(Global Response) 작성",
            "개정판 PDF에서 수정된 내용을 눈에 띄게 표시",
            "익명성 규정 및 글자 수·페이지 제한 확인",
        ],
        "author_reply": "저자 답변",
        "comment": "댓글",
        "ai_review_tag": "AI Review",
        "updated_at": "업데이트",
        "trajectory_note": "점수 추이",
        "generated_by": "OpenReview Tracker에서 내보냄",
    },
    "de": {
        "doc_subtitle": "OpenReview Rebuttal-Paket",
        "meta_heading": "Metadaten der Einreichung",
        "venue": "Konferenz / Venue",
        "paper_id": "Paper ID",
        "link": "OpenReview-Link",
        "authors": "Autoren",
        "keywords": "Schlüsselwörter",
        "tldr": "TL;DR",
        "abstract": "Kurzfassung",
        "scores_heading": "Mehrdimensionale Bewertungsübersicht",
        "col_reviewer": "Gutachter",
        "col_primary": "Hauptbewertung",
        "col_confidence": "Konfidenz",
        "col_replies": "Autorenantworten",
        "avg_heading": "Durchschnitt offizieller Gutachten",
        "no_scores": "Noch keine numerischen offiziellen Bewertungen vorhanden.",
        "decision_heading": "Entscheidung & Meta-Review",
        "reviews_heading": "Gutachten & Diskussionsverläufe",
        "no_reviews": "Noch keine sichtbaren Gutachten vorhanden.",
        "general_heading": "Allgemeine Diskussion",
        "checklist_heading": "Rebuttal-Checkliste",
        "checklist_common": "Übergreifende Kernpunkte (mehrere Gutachter)",
        "checklist_common_items": [
            "Wichtige Ablationsstudien und fehlende Baseline-Vergleiche ergänzen",
            "Kernmotivation, Annahmen und theoretische/experimentelle Grenzen klären",
            "Notation, Abbildungen, Tabellen und Tippfehler in Haupttext & Anhang korrigieren",
        ],
        "checklist_per_reviewer": "Maßnahmen je Gutachter",
        "checklist_item_tpl": "**{reviewer}** (Aktuelle Bewertung: {score}): Wesentliche Schwächen und Fragen beantworten; Zusatzexperimente prüfen",
        "checklist_revision": "Überarbeitung & Einreichungsprüfung",
        "checklist_revision_items": [
            "Prägnante Global Response mit den wichtigsten neuen Ergebnissen verfassen",
            "Änderungen im aktualisierten PDF deutlich farblich markieren",
            "Anonymitätsvorgaben sowie Zeichen- und Seitenlimits prüfen",
        ],
        "author_reply": "Autorenantwort",
        "comment": "Kommentar",
        "ai_review_tag": "AI Review",
        "updated_at": "Aktualisiert",
        "trajectory_note": "Verlauf",
        "generated_by": "Exportiert mit OpenReview Tracker",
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
    if norm_lang == "zh-CN":
        return str(field.get("label") or field.get("key") or "")
    key = str(field.get("key") or "").strip()
    if key:
        return key.replace("_", " ").strip().title()
    return str(field.get("label") or "")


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
    suffix = normalize_locale(lang)
    return f"rebuttal-{pid_clean}-{slug}-{suffix}.md" if slug else f"rebuttal-{pid_clean}-{suffix}.md"


def build_rebuttal_markdown(details: dict[str, Any], *, lang: str | None = DEFAULT_LOCALE) -> dict[str, str]:
    """Render a complete, LLM-ready structured Rebuttal Markdown package in any of the 6 locales."""
    norm_lang = normalize_locale(lang)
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
