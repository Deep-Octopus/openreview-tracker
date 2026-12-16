"""Universal, conference-agnostic OpenReview score parsing engine.

Architecture:
1. Layer 1 — OpenReview API v2 Invitation Schema metadata (primary engine, cached safely).
2. Layer 2 — Enhanced scale value parser & cross-review heuristic self-discovery (fallback).
3. Layer 3 — Semantic role classification (primary / confidence / subscores) + venue overrides.
4. Layer 4 — Generalized note_kind() classifier and redacted diagnostics (never logs review text).
"""
from __future__ import annotations

import logging
import math
import re
from typing import Any

log = logging.getLogger("monitor")

# Friendly display labels only; field discovery never depends on this table.
DIMENSION_LABELS: dict[str, str] = {
    "rating": "评分",
    "score": "评分",
    "overall_evaluation": "综合评价",
    "overall_rating": "综合评分",
    "overall_score": "综合评分",
    "overall_assessment": "综合评估",
    "overall_recommendation": "综合建议",
    "recommendation": "推荐评分",
    "final_rating": "最终评分",
    "final_score": "最终评分",
    "final_assessment": "最终评估",
    "confidence": "置信度",
    "reviewer_confidence": "审稿人置信度",
    "confidence_score": "置信度",
    "expertise": "专业相关度",
    "reviewer_expertise": "专业相关度",
    "familiarity": "熟悉度",
    "soundness": "可靠性",
    "excitement": "趣味性",
    "presentation": "表达质量",
    "contribution": "贡献",
    "quality": "质量",
    "clarity": "清晰度",
    "significance": "重要性",
    "originality": "原创性",
    "technical_quality": "技术质量",
    "novelty": "新颖性",
    "impact": "影响力",
    "reproducibility": "可复现性",
    "empirical_rigor": "实证严谨性",
    "correctness": "正确性",
}

# Preferred semantic display order for subscores when no schema `order` is available.
_SUBSCORE_SEMANTIC_ORDER: dict[str, int] = {
    "soundness": 10,
    "excitement": 15,
    "presentation": 20,
    "contribution": 30,
    "quality": 40,
    "clarity": 50,
    "significance": 60,
    "originality": 70,
    "novelty": 80,
    "technical_quality": 90,
    "impact": 100,
    "correctness": 110,
    "empirical_rigor": 120,
    "reproducibility": 130,
}

# Negative exclusion: administrative, compliance, ethics, boolean flags, and prose fields.
_EXCLUDED_EXACT: frozenset[str] = frozenset({
    "title", "summary", "paper_summary", "summary_of_contributions", "abstract",
    "strengths", "weaknesses", "strengths_and_weaknesses", "questions",
    "questions_for_the_authors", "questions_for_authors", "comments", "comment",
    "review", "rebuttal", "response", "author_response", "feedback",
    "justification", "explanation", "metareview", "meta_review", "decision",
    "limitations", "limitations_and_societal_impact", "broader_impact",
    "ethical_concerns", "ethical_considerations", "ethics_review_area",
    "reasons_to_accept", "reasons_to_reject", "summary_of_reasons",
    "typos", "minor_comments", "missing_references", "suggestions",
    "presentation_improvements", "comments_suggestions_and_typos",
    "confidential_comments", "confidential_comments_to_area_chair",
    "confidential_comments_to_program_chairs", "comment_to_editor",
    "reproducibility_checklist", "responsible_nlp_checklist",
    "code_of_conduct", "acknowledgement", "acknowledgment", "authors",
    "keywords", "pdf", "tldr", "venue", "venueid", "paper_number",
    "best_paper", "best_paper_nomination", "award", "award_nomination",
    "needs_ethics_review", "flag_for_ethics_review",
})

_EXCLUDED_SUBSTRINGS: tuple[str, ...] = (
    "ethics", "ethical", "checklist", "code_of_conduct", "acknowledg",
    "conflict", "confidential", "nomination", "flag_for_", "reproducibility_checklist",
    "responsible_nlp", "consent", "certif", "plagiarism", "anonymity",
    "double_blind", "disclosure", "llm_usage", "ai_generated", "license",
    "word_count", "page_count", "review_length", "time_spent", "hours_spent",
    "strengths", "weaknesses", "questions_for", "limitations", "typos",
    "justification", "explanation", "missing_reference", "broader_impact",
    "software_artifact", "data_availability", "copyright", "award",
)

_EXCLUDED_PREFIXES: tuple[str, ...] = (
    "flag_", "has_", "is_", "no_", "needs_", "did_", "does_", "confirm_",
    "agree_", "i_agree", "i_confirm", "self_declared",
)

_CONFIDENCE_TOKENS: tuple[str, ...] = ("confidence", "expertise", "familiarity")

_OVERALL_QUALIFIERS: frozenset[str] = frozenset({
    "overall", "final", "summary", "global", "general", "holistic",
})

_PRIMARY_NOUNS: frozenset[str] = frozenset({
    "rating", "score", "assessment", "evaluation", "recommendation",
    "merit", "grade", "decision",
})

_PRIMARY_QUALIFIED_NOUNS: frozenset[str] = _PRIMARY_NOUNS | {"quality"}

# Axis roots that represent sub-dimensions rather than an overall primary rating.
_SUBSCORE_AXIS_ROOTS: frozenset[str] = frozenset({
    "soundness", "excitement", "presentation", "contribution", "quality",
    "clarity", "significance", "originality", "novelty", "impact",
    "correctness", "reproducibility", "empirical", "technical", "rigor",
    "writing", "methodology", "experiment", "experiments", "experimental",
    "evaluation_quality", "readability", "organization", "relevance",
    "appropriateness", "substance", "meaningful", "theoretical",
})

# Deterministic tie-break order inside the same tier.
_PRIMARY_TIEBREAK: dict[str, int] = {
    "overall_assessment": 1,
    "overall_evaluation": 2,
    "overall_rating": 3,
    "overall_score": 4,
    "overall_recommendation": 5,
    "final_rating": 6,
    "final_score": 7,
    "rating": 10,
    "recommendation": 11,
    "score": 12,
    "assessment": 13,
    "evaluation": 14,
    "grade": 15,
    "merit": 16,
}

_BOOLEAN_ENUM_VALUES: frozenset[str] = frozenset({
    "yes", "no", "true", "false", "n/a", "na", "not applicable", "none",
})

_CATEGORICAL_SCORE_TERMS: tuple[str, ...] = (
    "accept", "reject", "borderline", "findings", "oral", "spotlight",
    "poster", "revise", "revisions", "strong", "weak", "excellent",
    "good", "fair", "poor", "high", "medium", "low", "award",
)

# Date/time/version rejection patterns for parse_scale_value.
_ISO_DATE_RE = re.compile(r"^\d{4}[-/.]\d{1,2}[-/.]\d{1,2}(?:$|\b|T)", re.I)
_DMY_DATE_RE = re.compile(r"^\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}(?:$|\b)")
_CLOCK_TIME_RE = re.compile(r"^\d{1,2}:\d{2}(?::\d{2})?(?:\s*(?:AM|PM|UTC|GMT|AoE|CST|EST|PST))?$", re.I)
_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+")

_EXPLICIT_SCALE_RE = re.compile(
    r"^\s*[+-]?(?:\d+(?:\.\d+)?|\.\d+)\s*(?:/|out\s+of)\s*(\d+(?:\.\d+)?)(?=\s*(?:$|[:：=＝(（%–—,\.\s-]))",
    re.I,
)
_STRICT_PREFIX_RE = re.compile(
    r"^([+-]?(?:\d+(?:\.\d+)?|\.\d+))(?=\s*(?:$|[:：=＝/(（%–—]|out\s+of\b|\s+-\s+|-(?!\d)))",
    re.I,
)
_DOT_PREFIX_RE = re.compile(r"^([+-]?(?:\d+(?:\.\d+)?|\.\d+))\.\s+(\S.*)$")
_NONSTRICT_PREFIX_RE = re.compile(r"^([+-]?(?:\d+(?:\.\d+)?|\.\d+))(?=\s+\S)")
_SUFFIX_BRACKET_RE = re.compile(r"[（(\[]\s*([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*[）)\]]\s*$")

_REVIEW_LEAF_RE = re.compile(
    r"(?:^|_)(?:official_review|peer_review|blind_review|emergency_review|final_review|reviewer_evaluation|review)(?:_?\d+)?$"
)
_EXCLUDED_REVIEW_LEAF_RE = re.compile(
    r"(?:ethics|ethical|review_rating|review_revision|acknowledg|checklist|confidential_review)"
)


def normalize_field_key(key: str) -> str:
    return re.sub(r"[\s\-]+", "_", str(key or "").strip().lower()).strip("_")


def label_for_field(key: str) -> str:
    norm = normalize_field_key(key)
    if norm in DIMENSION_LABELS:
        return DIMENSION_LABELS[norm]
    return str(key or norm).replace("_", " ").strip() or norm


def content_value(content: dict[str, Any], key: str) -> Any:
    value = content.get(key)
    return value.get("value") if isinstance(value, dict) and "value" in value else value


def classify_note_kind(note: dict[str, Any]) -> str:
    """Conference-agnostic OpenReview note classification from leaf invitation names."""
    raw_invs = note.get("invitations") or [note.get("invitation", "")]
    leaves = [
        re.sub(r"-+", "_", str(inv).rstrip("/").rsplit("/", 1)[-1].lower())
        for inv in raw_invs
        if inv
    ]
    if not leaves:
        return "other"

    for leaf in leaves:
        if any(tok in leaf for tok in ("rebuttal", "author_response", "author_feedback")):
            return "response"
    for leaf in leaves:
        if any(tok in leaf for tok in ("meta_review", "metareview", "area_chair_review")):
            return "meta_review"
    for leaf in leaves:
        if "decision" in leaf:
            return "decision"
    for leaf in leaves:
        if "ai_review" in leaf:
            return "ai_review"
    for leaf in leaves:
        if _EXCLUDED_REVIEW_LEAF_RE.search(leaf):
            continue
        if _REVIEW_LEAF_RE.search(leaf):
            return "review"
    for leaf in leaves:
        if "comment" in leaf or "discussion" in leaf:
            return "comment"
    return "other"


def _clean_number(value: float) -> int | float | None:
    if not math.isfinite(value):
        return None
    if value.is_integer():
        integer = int(value)
        if 1900 <= integer <= 2100:
            return None
        return integer
    return value


def parse_scale_value(raw: Any, *, strict: bool = True) -> dict[str, Any]:
    """Parse an explicit numeric score and optional explicit scale denominator.

    Excludes bools, NaN/Inf, ISO dates, clock times, pure years (1900..2100),
    and multi-line or long prose paragraphs.
    """
    empty = {"numeric": None, "explicit_scale": None, "matched": False}
    if raw is None or isinstance(raw, bool):
        return empty
    if isinstance(raw, (int, float)):
        num = _clean_number(float(raw))
        return {"numeric": num, "explicit_scale": None, "matched": num is not None}
    if not isinstance(raw, str):
        return empty
    if "\n" in raw or "\r" in raw:
        return empty
    text = raw.strip().replace("\u2212", "-").replace("\uff1d", "=")
    if not text or len(text) > 260:
        return empty
    if (_ISO_DATE_RE.match(text) or _DMY_DATE_RE.match(text)
            or _CLOCK_TIME_RE.match(text) or _VERSION_RE.match(text)):
        return empty

    explicit_scale: int | float | None = None
    scale_match = _EXPLICIT_SCALE_RE.match(text)
    if scale_match:
        scale_val = float(scale_match.group(1))
        if math.isfinite(scale_val) and 0 < scale_val <= 1000:
            explicit_scale = int(scale_val) if scale_val.is_integer() else scale_val

    match = _STRICT_PREFIX_RE.match(text)
    if not match:
        dot_match = _DOT_PREFIX_RE.match(text)
        if dot_match:
            remainder = dot_match.group(2).strip()
            words = remainder.split()
            # Guard against prose numbered list sentences like "1. The paper proposes..."
            if len(text) <= 100 and len(words) <= 10 and not re.search(r"[.!?]\s+\S", remainder):
                match = dot_match
    if not match and len(text) <= 200:
        match = _SUFFIX_BRACKET_RE.search(text)
    if not match and not strict:
        match = _NONSTRICT_PREFIX_RE.match(text)
    if not match:
        return empty

    num = _clean_number(float(match.group(1)))
    if num is None:
        return empty
    return {"numeric": num, "explicit_scale": explicit_scale, "matched": True}


def numeric_score(value: Any) -> int | float | None:
    """Backward-compatible helper returning only the parsed numeric score."""
    return parse_scale_value(value, strict=True)["numeric"]


def is_excluded_score_field(field_key: str) -> bool:
    norm = normalize_field_key(field_key)
    if not norm or norm in _EXCLUDED_EXACT:
        return True
    if any(norm.startswith(prefix) for prefix in _EXCLUDED_PREFIXES):
        return True
    if any(sub in norm for sub in _EXCLUDED_SUBSTRINGS):
        return True
    return False


def is_confidence_field(field_key: str) -> bool:
    norm = normalize_field_key(field_key)
    if not norm:
        return False
    return any(tok in norm for tok in _CONFIDENCE_TOKENS)


def _is_boolean_enum(items: list[Any]) -> bool:
    lowered = {str(item).strip().lower() for item in items if str(item).strip()}
    if not lowered:
        return True
    non_na = lowered - {"n/a", "na", "not applicable", "none"}
    return bool(non_na) and non_na.issubset({"yes", "no", "true", "false"})


def _is_categorical_recommendation_enum(field_key: str, items: list[Any]) -> bool:
    texts = [str(item).strip().lower() for item in items if str(item).strip()]
    if len(texts) < 2 or _is_boolean_enum(texts):
        return False
    term_hits = sum(any(term in text for term in _CATEGORICAL_SCORE_TERMS) for text in texts)
    if term_hits >= 2:
        return True
    if len(texts) >= 3 and any("maybe" in t or "borderline" in t for t in texts):
        norm = normalize_field_key(field_key)
        tokens = set(norm.split("_"))
        if tokens & (_PRIMARY_NOUNS | _OVERALL_QUALIFIERS):
            return True
    return False


def extract_invitation_schema(invitation: Any) -> dict[str, Any] | None:
    """Extract sanitized, non-sensitive scale metadata from an OpenReview API v2 Invitation."""
    raw = invitation.to_json() if hasattr(invitation, "to_json") else invitation
    if not isinstance(raw, dict) or raw.get("ddate"):
        return None
    iid = str(raw.get("id") or "")
    if not iid:
        return None
    note_kind = classify_note_kind({"invitations": [iid]})
    if note_kind not in {"review", "meta_review", "decision", "ai_review"}:
        return None

    content = ((raw.get("edit") or {}).get("note") or {}).get("content")
    if not isinstance(content, dict):
        content = (raw.get("reply") or {}).get("content")
    if not isinstance(content, dict):
        return None

    fields: dict[str, dict[str, Any]] = {}
    for idx, (field_key, spec) in enumerate(content.items()):
        if not isinstance(spec, dict) or is_excluded_score_field(field_key):
            continue
        norm = normalize_field_key(field_key)
        order = spec.get("order")
        if isinstance(order, bool) or not isinstance(order, (int, float)):
            order = idx + 1
        else:
            order = int(order)

        val_spec = spec.get("value")
        param = val_spec.get("param") if isinstance(val_spec, dict) and isinstance(val_spec.get("param"), dict) else spec.get("param")
        if not isinstance(param, dict):
            param = val_spec if isinstance(val_spec, dict) else spec

        ftype = str(param.get("type") or "").lower()
        enum_raw = param.get("enum")
        if isinstance(enum_raw, list) and 2 <= len(enum_raw) <= 20:
            items = [item["value"] if isinstance(item, dict) and "value" in item else item for item in enum_raw]
            if _is_boolean_enum(items):
                continue
            parsed_nums = []
            for item in items:
                parsed = parse_scale_value(item, strict=False)
                if parsed["numeric"] is not None:
                    parsed_nums.append(parsed["numeric"])
            if (len(parsed_nums) / len(items) >= 0.7 and len(set(parsed_nums)) >= 2
                    and all(-10 <= n <= 100 for n in parsed_nums)):
                fields[norm] = {
                    "field": field_key,
                    "order": order,
                    "type": ftype or "string",
                    "kind": "numeric_enum",
                    "enum_count": len(items),
                    "scale_min": min(parsed_nums),
                    "scale_max": max(parsed_nums),
                }
            elif _is_categorical_recommendation_enum(field_key, items):
                fields[norm] = {
                    "field": field_key,
                    "order": order,
                    "type": ftype or "string",
                    "kind": "categorical_score",
                    "enum_count": len(items),
                    "scale_min": None,
                    "scale_max": None,
                }
        elif ftype in {"integer", "number"}:
            lo = param.get("minimum")
            hi = param.get("maximum")
            if (isinstance(lo, (int, float)) and not isinstance(lo, bool)
                    and isinstance(hi, (int, float)) and not isinstance(hi, bool)
                    and math.isfinite(lo) and math.isfinite(hi)
                    and -10 <= lo < hi <= 100
                    and ((hi - lo) <= 20 or (lo in (0, 1) and hi in (50, 100)))):
                fields[norm] = {
                    "field": field_key,
                    "order": order,
                    "type": ftype,
                    "kind": "numeric_range",
                    "enum_count": 0,
                    "scale_min": int(lo) if float(lo).is_integer() else lo,
                    "scale_max": int(hi) if float(hi).is_integer() else hi,
                }

    if not fields:
        return None
    return {"note_kind": note_kind, "invitation_id": iid, "fields": fields}


def extract_schemas_from_invitations(invitations: list[Any], venue_invitations: list[Any] | None = None) -> dict[str, dict[str, Any]]:
    """Merge extracted schemas grouped by note_kind (paper-specific overrides venue-wide)."""
    merged: dict[str, dict[str, Any]] = {}
    for source in (venue_invitations or [], invitations or []):
        for inv in source:
            extracted = extract_invitation_schema(inv)
            if not extracted:
                continue
            bucket = merged.setdefault(extracted["note_kind"], {})
            for norm_key, spec in extracted["fields"].items():
                bucket[norm_key] = spec
    return merged


def _primary_tier(norm_key: str) -> int | None:
    """Return Tier 1 (composite overall), Tier 2 (standard primary), or None."""
    if is_confidence_field(norm_key) or is_excluded_score_field(norm_key):
        return None
    tokens = [tok for tok in norm_key.split("_") if tok]
    token_set = set(tokens)
    if (token_set & _OVERALL_QUALIFIERS) and (token_set & _PRIMARY_QUALIFIED_NOUNS):
        return 1
    if norm_key in _PRIMARY_NOUNS:
        return 2
    # Suffix match like paper_rating, reviewer_score, overall_grade; exclude subscore axes like soundness_score.
    if len(tokens) >= 2 and tokens[-1] in _PRIMARY_NOUNS:
        if not (token_set & _SUBSCORE_AXIS_ROOTS):
            return 2
    return None


def _discover_heuristic_fields(notes: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Cross-review heuristic discovery of numeric and categorical scale fields."""
    observed: dict[str, dict[str, Any]] = {}
    for note in notes:
        content = note.get("content") or {}
        if not isinstance(content, dict):
            continue
        for raw_key in content:
            if is_excluded_score_field(raw_key):
                continue
            val = content_value(content, raw_key)
            if val is None or val == "" or isinstance(val, (bool, dict, list)):
                continue
            norm = normalize_field_key(raw_key)
            entry = observed.setdefault(norm, {
                "field": raw_key,
                "values": [],
                "numerics": [],
                "explicit_scales": [],
                "has_prose": False,
            })
            entry["values"].append(val)
            if isinstance(val, str) and ("\n" in val or "\r" in val or len(val.strip()) > 260):
                entry["has_prose"] = True
                continue
            parsed = parse_scale_value(val, strict=True)
            if parsed["numeric"] is not None:
                if -10 <= parsed["numeric"] <= 100:
                    entry["numerics"].append(parsed["numeric"])
                    if parsed["explicit_scale"] is not None:
                        entry["explicit_scales"].append(parsed["explicit_scale"])
                else:
                    entry["has_prose"] = True

    discovered: dict[str, dict[str, Any]] = {}
    for idx, (norm, entry) in enumerate(observed.items()):
        if entry["has_prose"]:
            continue
        if entry["numerics"]:
            scales = entry["explicit_scales"]
            scale_max = scales[0] if scales and len(set(scales)) == 1 else None
            discovered[norm] = {
                "field": entry["field"],
                "order": 1000 + idx,
                "kind": "numeric_heuristic",
                "scale_min": None,
                "scale_max": scale_max,
                "source": "heuristic",
            }
        elif _primary_tier(norm) is not None and not _is_boolean_enum(entry["values"]):
            # Preserve non-numeric categorical primary scores such as "Accept" / "Reject".
            if all(isinstance(v, str) and len(v.strip()) <= 120 for v in entry["values"]):
                discovered[norm] = {
                    "field": entry["field"],
                    "order": 1000 + idx,
                    "kind": "categorical_score",
                    "scale_min": None,
                    "scale_max": None,
                    "source": "heuristic",
                }
    return discovered


def _merge_candidates(
    schema_fields: dict[str, dict[str, Any]] | None,
    heuristic_fields: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for norm, spec in (schema_fields or {}).items():
        if is_excluded_score_field(norm):
            continue
        merged[norm] = {**spec, "source": "schema"}
    for norm, spec in heuristic_fields.items():
        if norm not in merged:
            merged[norm] = spec
    return merged


def _field_sort_key(norm: str, spec: dict[str, Any]) -> tuple[int, int, str]:
    order = spec.get("order")
    if isinstance(order, int) and spec.get("source") == "schema":
        return (0, order, norm)
    semantic = _SUBSCORE_SEMANTIC_ORDER.get(norm, 500)
    return (1, semantic, norm)


def _select_primary_for_note(
    note_values: dict[str, tuple[str, Any, dict[str, Any], dict[str, Any]]],
    all_candidates: dict[str, dict[str, Any]],
    override_primary: str | None = None,
) -> tuple[str | None, str | None]:
    """Select the primary score field key for a note.

    Returns (normalized_field_key, source) or (None, None).
    """
    if override_primary:
        norm_override = normalize_field_key(override_primary)
        if norm_override in note_values:
            return norm_override, "override"
        return None, None

    non_conf_present = [norm for norm in note_values if not is_confidence_field(norm)]
    if not non_conf_present:
        return None, None

    tiered: list[tuple[int, int, int, int, str]] = []
    for norm in non_conf_present:
        tier = _primary_tier(norm)
        if tier is None:
            continue
        _, _, parsed, spec = note_values[norm]
        is_numeric = 0 if parsed["numeric"] is not None else 1
        tiebreak = _PRIMARY_TIEBREAK.get(norm, 50)
        order = spec.get("order", 999) if isinstance(spec.get("order"), int) else 999
        tiered.append((tier, is_numeric, tiebreak, order, norm))

    if tiered:
        tiered.sort()
        chosen = tiered[0][4]
        return chosen, note_values[chosen][3].get("source", "heuristic")

    # Tier 3: single non-confidence numeric scale field across the whole snapshot.
    all_non_conf_numeric = [
        norm for norm, spec in all_candidates.items()
        if not is_confidence_field(norm) and spec.get("kind") != "categorical_score"
    ]
    if len(all_non_conf_numeric) == 1 and all_non_conf_numeric[0] in note_values:
        chosen = all_non_conf_numeric[0]
        return chosen, note_values[chosen][3].get("source", "heuristic")

    # Tier 4: pure multi-axis venue without an overall score -> do not fabricate a primary score.
    return None, None


def _build_score_item(
    norm_key: str,
    raw_key: str,
    raw: Any,
    parsed: dict[str, Any],
    spec: dict[str, Any],
    source: str,
) -> dict[str, Any]:
    scale_max = parsed["explicit_scale"] if parsed["explicit_scale"] is not None else spec.get("scale_max")
    scale_min = spec.get("scale_min") if parsed["explicit_scale"] is None else None
    return {
        "field": raw_key,
        "normalized_field": norm_key,
        "label": label_for_field(norm_key),
        "raw": raw,
        "numeric": parsed["numeric"],
        "scale_min": scale_min,
        "scale_max": scale_max,
        "source": source,
    }


def _select_confidence_for_note(
    content: dict[str, Any],
    candidates: dict[str, dict[str, Any]],
) -> tuple[str | None, Any, int | float | None, int | float | None]:
    """Extract confidence raw value, numeric value, and scale_max across alias field names."""
    matches: list[tuple[int, int, str, str]] = []
    for raw_key in content:
        if not is_confidence_field(raw_key):
            continue
        val = content_value(content, raw_key)
        if val is None or val == "" or isinstance(val, (bool, dict, list)):
            continue
        norm = normalize_field_key(raw_key)
        priority = 0 if norm == "confidence" else 1 if "confidence" in norm else 2
        spec = candidates.get(norm, {})
        order = spec.get("order", 999) if isinstance(spec.get("order"), int) else 999
        matches.append((priority, order, norm, raw_key))

    if not matches:
        return None, None, None, None

    matches.sort()
    _, _, norm, raw_key = matches[0]
    raw = content_value(content, raw_key)
    spec = candidates.get(norm, {})
    strict = spec.get("source") != "schema"
    parsed = parse_scale_value(raw, strict=strict)
    scale_max = parsed["explicit_scale"] if parsed["explicit_scale"] is not None else spec.get("scale_max")
    return raw_key, raw, parsed["numeric"], scale_max


def extract_score(content: dict[str, Any]) -> dict[str, Any] | None:
    """Backward-compatible single-note primary score extractor.

    Returns {"field", "label", "raw", "numeric"} or None.
    """
    if not isinstance(content, dict) or not content:
        return None
    fake_note = {"id": "_", "content": content}
    candidates = _discover_heuristic_fields([fake_note])
    note_values: dict[str, tuple[str, Any, dict[str, Any], dict[str, Any]]] = {}
    for raw_key in content:
        norm = normalize_field_key(raw_key)
        if norm not in candidates:
            continue
        raw = content_value(content, raw_key)
        if raw is None or raw == "" or isinstance(raw, (bool, dict, list)):
            continue
        parsed = parse_scale_value(raw, strict=True)
        note_values[norm] = (raw_key, raw, parsed, candidates[norm])
    chosen, _ = _select_primary_for_note(note_values, candidates)
    if not chosen:
        return None
    raw_key, raw, parsed, _ = note_values[chosen]
    return {
        "field": raw_key,
        "label": label_for_field(chosen),
        "raw": raw,
        "numeric": parsed["numeric"],
    }


def score_scale(score: dict[str, Any] | None) -> int | float | None:
    """Return explicit scale denominator or schema scale_max for a score dict."""
    if not score:
        return None
    parsed = parse_scale_value(score.get("raw"), strict=True)
    if parsed["explicit_scale"] is not None:
        return parsed["explicit_scale"]
    scale_max = score.get("scale_max")
    if isinstance(scale_max, (int, float)) and not isinstance(scale_max, bool) and math.isfinite(scale_max) and scale_max > 0:
        return scale_max
    return None


def _reviewer_label(note: dict[str, Any], fallback: str = "") -> str:
    signatures = note.get("signatures") or []
    return " · ".join(str(s).split("/")[-1].replace("_", " ") for s in signatures) or fallback


def analyze_notes_scores(
    notes: list[dict[str, Any]],
    *,
    schema_fields: dict[str, dict[str, Any]] | None = None,
    venue_prefs: dict[str, Any] | None = None,
    pid: str | None = None,
    log_diagnostics: bool = False,
) -> dict[str, Any]:
    """Analyze a group of same-kind notes (e.g., all official reviews or all meta reviews)."""
    prefs = venue_prefs if isinstance(venue_prefs, dict) else {}
    override_primary = prefs.get("primary_field")
    if isinstance(override_primary, str):
        override_primary = override_primary.strip() or None
    else:
        override_primary = None
    hidden_fields = {normalize_field_key(f) for f in (prefs.get("hidden_fields") or []) if isinstance(f, str) and f.strip()}

    heuristic_fields = _discover_heuristic_fields(notes)
    candidates = _merge_candidates(schema_fields, heuristic_fields)

    # If user explicitly specified a primary field that wasn't auto-discovered, still allow reading it.
    norm_override = normalize_field_key(override_primary) if override_primary else None
    if norm_override and norm_override not in candidates:
        for note in notes:
            content = note.get("content") or {}
            for raw_key in content:
                if normalize_field_key(raw_key) == norm_override:
                    candidates[norm_override] = {
                        "field": raw_key,
                        "order": 0,
                        "kind": "override",
                        "scale_min": None,
                        "scale_max": None,
                        "source": "override",
                    }
                    break
            if norm_override in candidates:
                break

    per_note: dict[str, dict[str, Any]] = {}
    primary_counts: dict[str, int] = {}
    primary_sources: dict[str, str] = {}
    field_numeric_counts: dict[str, int] = {}
    field_raw_names: dict[str, str] = {}
    all_raw_field_types: dict[str, set[str]] = {}
    all_raw_field_keys: dict[str, str] = {}

    for note in notes:
        nid = note.get("id") or ""
        content = note.get("content") or {}
        if not isinstance(content, dict):
            content = {}

        for raw_key in content:
            norm_k = normalize_field_key(raw_key)
            raw_v = content_value(content, raw_key)
            all_raw_field_keys.setdefault(norm_k, raw_key)
            all_raw_field_types.setdefault(norm_k, set()).add(type(raw_v).__name__)

        conf_field, conf_raw, conf_num, conf_scale = _select_confidence_for_note(content, candidates)

        note_values: dict[str, tuple[str, Any, dict[str, Any], dict[str, Any]]] = {}
        for raw_key in content:
            norm = normalize_field_key(raw_key)
            if norm not in candidates:
                continue
            raw = content_value(content, raw_key)
            if raw is None or raw == "" or isinstance(raw, (bool, dict, list)):
                continue
            spec = candidates[norm]
            strict = spec.get("source") != "schema" and norm != norm_override
            parsed = parse_scale_value(raw, strict=strict)
            note_values[norm] = (raw_key, raw, parsed, spec)
            field_raw_names.setdefault(norm, raw_key)
            if parsed["numeric"] is not None:
                field_numeric_counts[norm] = field_numeric_counts.get(norm, 0) + 1

        chosen_norm, chosen_source = _select_primary_for_note(note_values, candidates, override_primary=override_primary)
        primary_score = None
        if chosen_norm:
            raw_key, raw, parsed, spec = note_values[chosen_norm]
            primary_score = _build_score_item(chosen_norm, raw_key, raw, parsed, spec, chosen_source or "heuristic")
            primary_counts[chosen_norm] = primary_counts.get(chosen_norm, 0) + 1
            primary_sources[chosen_norm] = chosen_source or "heuristic"

        dimensions: list[dict[str, Any]] = []
        sub_keys = [
            norm for norm in note_values
            if norm != chosen_norm and not is_confidence_field(norm) and norm not in hidden_fields
        ]
        sub_keys.sort(key=lambda norm: _field_sort_key(norm, note_values[norm][3]))
        for norm in sub_keys:
            raw_key, raw, parsed, spec = note_values[norm]
            # Keep subscores focused on discovered scale dimensions (numeric or schema-confirmed).
            if parsed["numeric"] is None and spec.get("source") != "schema":
                continue
            dim = _build_score_item(norm, raw_key, raw, parsed, spec, spec.get("source", "heuristic"))
            dim["role"] = "subscore"
            dimensions.append(dim)

        per_note[nid] = {
            "score": primary_score,
            "confidence": conf_raw,
            "confidence_field": conf_field,
            "confidence_numeric": conf_num,
            "confidence_scale_max": conf_scale,
            "dimensions": dimensions,
        }

    # Build available_score_fields metadata for UI override modal.
    dominant_primary = max(primary_counts, key=primary_counts.get) if primary_counts else None
    dominant_source = primary_sources.get(dominant_primary) if dominant_primary else None

    available_fields: list[dict[str, Any]] = []
    ordered_candidates = sorted(candidates.keys(), key=lambda k: _field_sort_key(k, candidates[k]))
    for norm in ordered_candidates:
        spec = candidates[norm]
        role = (
            "confidence" if is_confidence_field(norm)
            else "primary" if norm == dominant_primary
            else "subscore"
        )
        available_fields.append({
            "field": norm,
            "raw_field": field_raw_names.get(norm, spec.get("field", norm)),
            "label": label_for_field(norm),
            "role": role,
            "numeric_count": field_numeric_counts.get(norm, 0),
            "scale_min": spec.get("scale_min"),
            "scale_max": spec.get("scale_max"),
            "source": spec.get("source", "heuristic"),
            "hidden": norm in hidden_fields,
        })

    # Redacted diagnostics when reviews exist but no numeric score was recognized.
    any_numeric = any(
        (info["score"] and info["score"]["numeric"] is not None)
        or any(d["numeric"] is not None for d in info["dimensions"])
        for info in per_note.values()
    )
    unrecognized = bool(notes) and not any_numeric
    redacted_fields = [
        {
            "key": all_raw_field_keys[norm],
            "normalized_key": norm,
            "types": sorted(types),
        }
        for norm, types in sorted(all_raw_field_types.items())
    ]
    if unrecognized:
        # Expose short non-excluded candidate keys so the user can manually choose a primary field.
        existing_norms = {item["field"] for item in available_fields}
        for norm, raw_key in sorted(all_raw_field_keys.items()):
            if norm in existing_norms or is_excluded_score_field(raw_key):
                continue
            available_fields.append({
                "field": norm,
                "raw_field": raw_key,
                "label": label_for_field(norm),
                "role": "candidate",
                "numeric_count": 0,
                "scale_min": None,
                "scale_max": None,
                "source": "diagnostic",
                "hidden": norm in hidden_fields,
            })
        if log_diagnostics:
            key_summary = {item["key"]: item["types"] for item in redacted_fields}
            log.info(
                "Unrecognized numeric scores for paper %s (reviews=%d, fields=%s)",
                pid or "unknown",
                len(notes),
                key_summary,
            )

    diagnostics = {
        "unrecognized_numeric_scores": unrecognized,
        "review_count": len(notes),
        "fields": redacted_fields if unrecognized else [],
    }
    return {
        "per_note": per_note,
        "primary_field": dominant_primary,
        "primary_source": dominant_source,
        "available_score_fields": available_fields,
        "diagnostics": diagnostics,
        "candidates": candidates,
    }


def summarize_analyzed_scores(
    rows: list[dict[str, Any]],
    *,
    primary_field: str | None = None,
    primary_source: str | None = None,
    available_score_fields: list[dict[str, Any]] | None = None,
    candidates: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Summarize primary score averages and subscore averages across official reviewer rows."""
    reviewers = []
    groups: dict[tuple[str, Any], dict[str, Any]] = {}
    sub_groups: dict[tuple[str, Any], dict[str, Any]] = {}

    for row in rows:
        score = row.get("score")
        dims = row.get("dimensions") or []
        reviewers.append({
            "review_id": row["review_id"],
            "reviewer": row["reviewer"],
            "score": score,
            "confidence": row.get("confidence"),
            "confidence_numeric": row.get("confidence_numeric"),
            "dimensions": dims,
        })
        if score and score.get("numeric") is not None:
            field = score.get("normalized_field") or normalize_field_key(score["field"])
            scale = score_scale(score)
            key = (field, scale)
            if key not in groups:
                groups[key] = {
                    "field": field,
                    "label": score["label"],
                    "scale": scale,
                    "scale_min": score.get("scale_min"),
                    "values": [],
                }
            groups[key]["values"].append(score["numeric"])

        for dim in dims:
            if dim.get("numeric") is None:
                continue
            dfield = dim.get("normalized_field") or normalize_field_key(dim["field"])
            dscale = score_scale(dim)
            dkey = (dfield, dscale)
            if dkey not in sub_groups:
                sub_groups[dkey] = {
                    "field": dfield,
                    "raw_field": dim["field"],
                    "label": dim["label"],
                    "scale": dscale,
                    "scale_min": dim.get("scale_min"),
                    "values": [],
                }
            sub_groups[dkey]["values"].append(dim["numeric"])

    averages = []
    for group in groups.values():
        values = group.pop("values")
        averages.append({
            **group,
            "count": len(values),
            "average": math.fsum(v / len(values) for v in values),
        })

    subscore_averages = []
    cand_map = candidates or {}
    sorted_sub_items = sorted(
        sub_groups.values(),
        key=lambda g: _field_sort_key(g["field"], cand_map.get(g["field"], {})),
    )
    for group in sorted_sub_items:
        values = group.pop("values")
        subscore_averages.append({
            **group,
            "count": len(values),
            "average": math.fsum(v / len(values) for v in values),
        })

    return {
        "reviewers": reviewers,
        "groups": averages,
        "subscore_averages": subscore_averages,
        "average": averages[0]["average"] if len(averages) == 1 else None,
        "scale": averages[0]["scale"] if len(averages) == 1 else None,
        "scored_count": sum(g["count"] for g in averages),
        "review_count": len(reviewers),
        "primary_field": primary_field,
        "primary_source": primary_source,
        "available_score_fields": available_score_fields or [],
    }


def analyze_snapshot(
    snapshot: dict[str, dict[str, Any]],
    *,
    schemas: dict[str, dict[str, Any]] | None = None,
    venue_prefs: dict[str, Any] | None = None,
    pid: str | None = None,
    log_diagnostics: bool = False,
) -> dict[str, Any]:
    """Full snapshot score analysis separated by official reviews, AI reviews, and meta reviews."""
    schema_map = schemas or {}
    reviews, ai_reviews, meta_reviews = [], [], []
    for nid, note in snapshot.items():
        if pid is not None and nid == pid:
            continue
        kind = classify_note_kind(note)
        if kind == "review":
            reviews.append(note)
        elif kind == "ai_review":
            ai_reviews.append(note)
        elif kind == "meta_review":
            meta_reviews.append(note)

    review_analysis = analyze_notes_scores(
        reviews,
        schema_fields=schema_map.get("review"),
        venue_prefs=venue_prefs,
        pid=pid,
        log_diagnostics=log_diagnostics,
    )
    ai_analysis = analyze_notes_scores(
        ai_reviews,
        schema_fields=schema_map.get("ai_review"),
        venue_prefs=venue_prefs,
        pid=pid,
        log_diagnostics=False,
    )
    meta_analysis = analyze_notes_scores(
        meta_reviews,
        schema_fields=schema_map.get("meta_review"),
        venue_prefs=None,
        pid=pid,
        log_diagnostics=False,
    )

    per_note: dict[str, dict[str, Any]] = {}
    per_note.update(review_analysis["per_note"])
    per_note.update(ai_analysis["per_note"])
    per_note.update(meta_analysis["per_note"])

    rows = []
    for note in reviews:
        nid = note.get("id") or ""
        info = review_analysis["per_note"].get(nid, {})
        rows.append({
            "review_id": nid,
            "reviewer": _reviewer_label(note),
            "score": info.get("score"),
            "confidence": info.get("confidence"),
            "confidence_numeric": info.get("confidence_numeric"),
            "dimensions": info.get("dimensions") or [],
        })
    rows.sort(key=lambda row: (row["reviewer"], row["review_id"]))
    for index, row in enumerate(rows, 1):
        row["reviewer"] = row["reviewer"] or f"审稿人 {index}"

    score_summary = summarize_analyzed_scores(
        rows,
        primary_field=review_analysis["primary_field"],
        primary_source=review_analysis["primary_source"],
        available_score_fields=review_analysis["available_score_fields"],
        candidates=review_analysis["candidates"],
    )

    meta_scores = []
    for index, note in enumerate(sorted(meta_reviews, key=lambda n: (_reviewer_label(n), n.get("id") or "")), 1):
        nid = note.get("id") or ""
        info = meta_analysis["per_note"].get(nid, {})
        if info.get("score") or info.get("dimensions"):
            meta_scores.append({
                "note_id": nid,
                "reviewer": _reviewer_label(note) or f"元评审 {index}",
                "score": info.get("score"),
                "confidence": info.get("confidence"),
                "confidence_numeric": info.get("confidence_numeric"),
                "dimensions": info.get("dimensions") or [],
            })

    return {
        "per_note": per_note,
        "score_summary": score_summary,
        "meta_scores": meta_scores,
        "available_score_fields": review_analysis["available_score_fields"],
        "diagnostics": review_analysis["diagnostics"],
    }
