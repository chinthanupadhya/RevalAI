# backend/app/services/routing/keyword_router.py
"""
Layer 2B: Deterministic Python Keyword & Positional Page Router
================================================================
Maps plain-text page fingerprints deterministically to canonical rubric
question numbers (`1a`, `1b`, `2a`, `2b`, `2c`, `2d`, `3a`, `3b`, `4a`, `4b`).

Topic keywords ALWAYS take precedence over noisy student labels (e.g., if a
student labeled Guard Condition as "2b)", topic routing forces "1b").
"""

import re
from typing import Dict, Any, List, Tuple, Optional


# Ordered topic rules: (keyword_list, canonical_q_no, score_boost)
TOPIC_RULES: List[Tuple[List[str], str, int]] = [
    (["guard condition", "guard", "square bracket", "boolean transition", "traffic intersection", "traffic light", "importance of"], "1b", 10),
    (["association class", "qualified association", "qualifier box", "employee-company", "file-accessibleby"], "1a", 10),
    (["book", "author", "page", "library", "cascade deletion"], "2a", 9),
    (["security camera", "standby", "recording", "motiondetected", "motion detected", "monitormotion", "streamvideo", "battery < 5", "battery <5", "turnonlight", "turnofflight"], "2b", 10),
    (["multiple inheritance", "disjoint", "overlapping", "nested generalization", "delegation"], "2c", 9),
    (["signal event", "change event", "time event", "coffee machine", "coffee", "espresso", "brewing", "when(", "after("], "2d", 10),
    (["atm", "dispensing", "verify balance", "cash withdrawal", "open_shutter", "count_cash"], "3a", 10),
    (["vehicle", "icevehicle", "evvehicle", "hev", "phev", "bev", "gascar"], "3b", 10),
    (["telephone", "phonecall", "dial tone", "dialtone", "dialing", "off-hook", "offhook", "on-hook", "onhook", "busy tone", "recorded message", "ringing", "idle tone"], "4a", 10),
    (["university course", "course management", "department", "sections", "sectionteaching", "enrollment", "professor", "student", "<<abstract>> user", "courses", "semester"], "4b", 10),
]

VALID_QNOS = {"1a", "1b", "2a", "2b", "2c", "2d", "3a", "3b", "4a", "4b"}


def _clean_label(raw_label: str) -> Optional[str]:
    if not raw_label or raw_label.lower() in ("none", "na", "n/a", "unknown", "?"):
        return None
    s = re.sub(r"[^a-z0-9]", "", raw_label.lower())
    # Strip leading 'q' e.g. q4a -> 4a
    if s.startswith("q") and len(s) >= 3:
        s = s[1:]
    if s in VALID_QNOS:
        return s
    return None


def build_rubric_topic_rules(rubric_data: Optional[Dict[str, Any]]) -> List[Tuple[List[str], str, int]]:
    """Builds fallback topic rules from any rubric JSON's `aliases` and `topic`."""
    if not rubric_data:
        return []
    rules: List[Tuple[List[str], str, int]] = []
    for q in rubric_data.get("questions", []):
        qno = str(q.get("question_no", "")).strip()
        if not qno:
            continue
        kws = [str(a).lower() for a in q.get("aliases", []) if len(str(a).strip()) >= 4]
        topic = str(q.get("topic", "")).lower().strip()
        if len(topic) >= 4:
            kws.append(topic)
        if kws:
            rules.append((kws, qno, 6))
    return rules


def resolve_block_question(
    raw_label: str,
    fingerprint: str,
    is_continuation: bool,
    last_q_no: Optional[str],
    extra_rules: Optional[List[Tuple[List[str], str, int]]] = None,
    valid_qnos: Optional[set] = None,
    adapter: Optional[Any] = None,
) -> Optional[str]:
    """
    Deterministically maps a single block fingerprint to a canonical question_no,
    using the active SubjectAdapter's topic rules & disambiguation logic.
    """
    low = (fingerprint or "").lower()
    scores: Dict[str, int] = {}

    if adapter is not None:
        rules_list = list(extra_rules or [])
    else:
        rules_list = list(TOPIC_RULES) + (extra_rules or [])

    for keywords, q_no, boost in rules_list:
        hits = sum(1 for kw in keywords if kw in low)
        if hits > 0:
            if adapter is not None:
                if not adapter.disambiguate_block(q_no, low):
                    continue
            else:
                if q_no == "1b" and any(k in low for k in ("security camera", "standby", "recording", "coffee", "low bean", "11 pm", "self clean", "brewing", "dispensing")):
                    continue
                if q_no == "2d" and any(cam in low for cam in ("security camera", "standby", "recording", "motion")):
                    continue
                if q_no == "2c" and any(veh in low for veh in ("vehicle", "icevehicle", "evvehicle", "hev", "phev")):
                    continue
                if q_no == "4b" and ("association class" in low or "qualified" in low or "college" in low):
                    continue
            scores[q_no] = scores.get(q_no, 0) + hits * boost

    if scores:
        # Pick highest-scoring topic
        best_q = max(scores.items(), key=lambda kv: kv[1])[0]
        return best_q

    # Fallback 1: explicit label written on page
    lbl_q = _clean_label(raw_label)
    if lbl_q and (not valid_qnos or lbl_q in valid_qnos):
        return lbl_q

    # Fallback 2: continuation of previous page
    if is_continuation and last_q_no:
        return last_q_no

    # Fallback 3: any last active question if page wasn't blank and couldn't match label
    if last_q_no and low:
        return last_q_no

    return None


def route_fingerprints_to_questions(
    page_fingerprints: List[Dict[str, Any]],
    rubric_data: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Dict[str, Any]], str]:
    """
    Converts ordered per-page fingerprints into canonical question routing map:
      `routed[q_no] = {"page_images": [...], "has_diagram": bool, "fingerprints": [...], "text": ""}`
    """
    from backend.app.services.subjects import get_subject_adapter

    subject_id = str((rubric_data or {}).get("subject_id") or "oom").lower()
    adapter = get_subject_adapter(subject_id) if rubric_data else None
    extra_rules = adapter.get_topic_rules(rubric_data) if adapter else build_rubric_topic_rules(rubric_data)
    valid_qnos = {str(q.get("question_no")) for q in rubric_data.get("questions", [])} if rubric_data else VALID_QNOS
    routed: Dict[str, Dict[str, Any]] = {}
    last_q_no: Optional[str] = None
    summary_lines: List[str] = []

    for pf in sorted(page_fingerprints, key=lambda x: x["page_idx"]):
        p_path = pf["page_path"]
        p_idx = pf["page_idx"]
        blocks = pf.get("blocks", [])
        if not blocks:
            summary_lines.append(f"Page {p_idx + 2}: [BLANK]")
            continue

        page_qs: List[str] = []
        unmapped: List[str] = []
        blocks_read = len(blocks)
        blocks_mapped = 0
        for blk in blocks:
            q_no = resolve_block_question(
                raw_label=str(blk.get("raw_label", "none")),
                fingerprint=str(blk.get("fingerprint", "")),
                is_continuation=bool(blk.get("is_continuation", False)),
                last_q_no=last_q_no,
                extra_rules=extra_rules,
                valid_qnos=valid_qnos,
                adapter=adapter,
            )
            fp_txt = str(blk.get("fingerprint", "")).strip()
            if not q_no:
                unmapped.append(fp_txt or str(blk.get("raw_label", "none")))
                continue
            blocks_mapped += 1
            last_q_no = q_no
            has_diag = bool(blk.get("has_diagram", False))

            if q_no not in routed:
                routed[q_no] = {
                    "text": "",
                    "confidence": 0.96,
                    "has_diagram": has_diag,
                    "diagram_crops": [p_path] if has_diag else [],
                    "page_images": [p_path],
                    "fingerprints": [fp_txt] if fp_txt else [],
                }
            else:
                if p_path not in routed[q_no]["page_images"]:
                    routed[q_no]["page_images"].append(p_path)
                if has_diag and p_path not in routed[q_no]["diagram_crops"]:
                    routed[q_no]["diagram_crops"].append(p_path)
                routed[q_no]["has_diagram"] = routed[q_no]["has_diagram"] or has_diag
                if fp_txt:
                    routed[q_no]["fingerprints"].append(fp_txt)

            page_qs.append(f"{q_no} ({fp_txt})")

        cov = f"blocks_read={blocks_read}, blocks_mapped={blocks_mapped}, unmapped={unmapped}"
        summary_lines.append(f"Page {p_idx + 2} [{cov}]: " + (" ; ".join(page_qs) if page_qs else "[NONE MAPPED]"))

    return routed, "\n".join(summary_lines)
