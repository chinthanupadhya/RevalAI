# backend/app/services/dev/dev_mapper.py
"""
DEV Global Question-to-Page Mapper (23CS5PCDEV)
===============================================
Isolated to Data Exploration & Visualization (`dev`) so OOM & AAM stay untouched.
"""

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from backend.app.config import DEV_MODEL_TIERS
from backend.app.services.llm_client import BudgetExceededError, metered_chat_completion
from backend.app.services.routing.global_mapper import (
    _make_numbered_thumbnail_b64,
    _parse_json_obj,
)


def _normalize_qno(raw_q: Any, canon_lookup: Dict[str, str]) -> Optional[str]:
    clean_q = re.sub(r"[^a-z0-9]", "", str(raw_q or "").lower())
    if clean_q.startswith("q") and len(clean_q) >= 3:
        clean_q = clean_q[1:]
    return canon_lookup.get(clean_q)


def _valid_page_list(raw_pages: Any, max_page: int) -> List[int]:
    if not isinstance(raw_pages, list):
        return []
    seen: Set[int] = set()
    out: List[int] = []
    for p in raw_pages:
        try:
            pn = int(p)
        except (TypeError, ValueError):
            continue
        if 2 <= pn <= max_page and pn not in seen:
            seen.add(pn)
            out.append(pn)
    out.sort()
    return out


def _semantic_rescue_sweep(
    active_pages: List[Path],
    candidate_pages: List[int],
    missing_questions: List[Dict[str, Any]],
    subject_name: str,
) -> Dict[str, Dict[str, Any]]:
    """Secondary whole-script sweep when answer pages or teacher-scored DEV questions remain unmapped."""
    if not candidate_pages or not missing_questions:
        return {}

    q_desc = "\n".join(
        f"- {q['question_no']}: {q.get('topic', '')} | Key hints: {(q.get('correct_model_answer') or '')[:140]}"
        for q in missing_questions
    )
    prompt = (
        f"You are performing a WHOLE-SCRIPT SEMANTIC SWEEP on a {subject_name} (CIE-II) booklet.\n"
        "Search the attached upright pages visually using BOTH handwritten labels AND actual content "
        "(1a: Skewness/outliers, 1b: 5 Aesthetic properties Position/Colour/Size/Shape/LineWidth/Opacity, "
        "2a: Univariate/Bivariate/Multivariate 5 cases, 2b: Fitness centre energy drinks correlation vs causation, "
        "2c: Kurtosis Class A Leptokurtic vs Class B Platykurtic/Mesokurtic curves, "
        "2d: Retail Grouped Bar Chart vs Stacked Bar Chart regional sales [NOTE: QP misprinted this as '2c' after OR], "
        "3a: Crop Yield 2015-2020 time series Trend/Seasonality/Outlier/Abrupt changes, "
        "3b: Transport Vehicle groupby Type/Fuel +15% Distance & correlation, "
        "4a: Toll plaza 15-day Q1/Q3/IQR/Range/outlier 248 & df.agg, "
        "4b: Employee_Category/Work_Mode pd.crosstab vs pd.pivot_table).\n"
        "SHARED / SPLIT PAGE RULE: If a page contains the end/continuation of one question at the top/left "
        "AND the start of another question lower down or on the right half (e.g. 2c(b) Kurtosis curves at top/left "
        "followed by 4a. lower/right), assign that page to **BOTH** questions in `recovered`!\n\n"
        f"QUESTIONS TO CHECK / ASSIGN:\n{q_desc}\n\n"
        "Return ONLY STRICT JSON:\n"
        "{\n"
        "  \"recovered\": {\n"
        "    \"<question_no>\": {\n"
        "      \"pages\": [2, 3],\n"
        "      \"evidence\": \"<specific content/label seen on those pages>\",\n"
        "      \"confidence\": 0.82,\n"
        "      \"misnumbered_as\": null,\n"
        "      \"status\": \"mapped\" | \"requires_human_review\" | \"not_attempted\"\n"
        "    }\n"
        "  }\n"
        "}"
    )

    sweep_detail = "high" if len(candidate_pages) <= 3 else "low"
    blocks: List[Dict[str, Any]] = [{"type": "text", "text": prompt}]
    for pn in candidate_pages[:8]:
        pf = active_pages[pn - 1]
        b64 = _make_numbered_thumbnail_b64(pf, pn, max_side=768)
        blocks.append({"type": "text", "text": f"Page {pn}:"})
        blocks.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": sweep_detail}})

    try:
        resp = metered_chat_completion(
            model=DEV_MODEL_TIERS["routing"],
            messages=[{"role": "user", "content": blocks}],
            stage="dev_semantic_sweep",
            question="-",
            response_format={"type": "json_object"},
            max_tokens=750,
            temperature=0.0,
        )
        parsed = _parse_json_obj(resp.choices[0].message.content or "")
        rec = parsed.get("recovered")
        return rec if isinstance(rec, dict) else {}
    except BudgetExceededError:
        raise
    except Exception as e:
        print(f"[DEVMapper] Semantic sweep skipped: {e}")
        return {}


def map_dev_booklet_pages(
    all_pages: List[Path],
    rubric_data: Dict[str, Any],
    frontsheet_marks: Optional[Dict[str, float]] = None,
    cache_path: Optional[Path] = None,
    blank_pages: Optional[Set[int]] = None,
) -> Tuple[Dict[str, Dict[str, Any]], str, int, List[Dict[str, Any]]]:
    """
    Global page-mapper for DEV (`23CS5PCDEV`).

    Returns:
      `(routed_dict, route_summary_text, active_page_count, mapping_table)`
    """
    if len(all_pages) < 2:
        return {}, "No answer pages supplied.", len(all_pages), []

    questions = [q for q in rubric_data.get("questions", []) if q.get("question_no")]
    valid_qnos = [str(q["question_no"]) for q in questions]
    canon_lookup = {q.lower(): q for q in valid_qnos}
    q_by_no = {str(q["question_no"]): q for q in questions}
    subject_name = str(rubric_data.get("subject_name") or "Data Exploration and Visualization")
    frontsheet_marks = frontsheet_marks or {}
    blank_skip: Set[int] = set(int(p) for p in (blank_pages or set()) if int(p) >= 2)

    sig_h = hashlib.sha256()
    for pf in all_pages:
        sz = pf.stat().st_size if pf.exists() else 0
        sig_h.update(f"{pf.name}:{sz}|".encode("utf-8"))
    if blank_skip:
        sig_h.update(f"blank:{sorted(blank_skip)}".encode("utf-8"))
    cache_key = f"dev_global_map:v7_cie2_cont_fixed:{sig_h.hexdigest()[:16]}"

    raw_mapping: Optional[Dict[str, Any]] = None
    cache: Dict[str, Any] = {}
    if cache_path and cache_path.exists():
        try:
            cache = json.loads(cache_path.read_text())
            if isinstance(cache.get(cache_key), dict) and "mappings" in cache[cache_key]:
                raw_mapping = cache[cache_key]
        except Exception:
            cache = {}

    if raw_mapping is None:
        capped_pages = all_pages[:15]
        scheme_lines = [
            f"- {q['question_no']} ({q.get('part', '')}, {q.get('max_marks', '')}M): {q.get('topic', '')}"
            for q in questions
        ]
        prompt = (
            f"You are globally indexing an upright {subject_name} exam booklet ({len(capped_pages)} pages labeled Page 1..Page {len(capped_pages)}) against the official marking scheme.\n"
            "`Page 1` is the cover/front sheet — NEVER assign Page 1 as an answer page.\n\n"
            "EXAM STRUCTURE (CIE-II):\n"
            "- PART-A: 1a (5M) & 1b (5M) [Mandatory]\n"
            "- PART-B: 2a (5M) & 2b (5M) [Mandatory] + EITHER 2c (10M: Kurtosis) OR 2d (10M: Grouped vs Stacked Bar Charts)\n"
            "- PART-C: Answer ONE full pair: {3a & 3b} OR {4a & 4b} (each 10M)\n\n"
            "OFFICIAL MARKING SCHEME QUESTIONS & TOPICS:\n" + "\n".join(scheme_lines) + "\n\n"
            "MANDATORY GLOBAL MAPPING RULES:\n"
            "1. INSPECT EVERY PAGE (`Page 2..N`) FIRST: Students often answer out of order and span multi-part tables/code/outputs across consecutive pages. Include ALL pages containing any part of a question's code, output tables, diagrams, or analysis.\n"
            "2. DUAL MATCHING (LABEL + SEMANTIC CONTENT): Associate pages using BOTH left-margin labels (`1a`..`4b`) AND actual content (Skewness, Aesthetic properties, Univariate/Bivariate/Multivariate, Energy drinks causation, Kurtosis vs Grouped/Stacked Bar Charts, Crop Yield time series, Vehicle groupby, Toll plaza IQR/agg, crosstab/pivot_table).\n"
            "3. DISAMBIGUATE `2c` vs `2d` BY CONTENT: Because the printed question paper misprinted `2d` (Retail Sales Grouped/Stacked Bar Charts) as `2c.` after OR, ALWAYS map Kurtosis (Class A/B, Leptokurtic/Platykurtic) to `2c` and ALWAYS map Grouped/Stacked Bar Charts (Electronics/Clothing/Furniture, North/South/East/West) to `2d` even if handwritten as `2c`.\n"
            "4. SHARED / SPLIT PAGES, BOTTOM-OF-PAGE QUESTIONS & SPREADS: A single page frequently contains the end/continuation of one question AND the start of another main question below it or on the right (e.g., `4a(ii)` at top + `Q2 b)` at the bottom of the same page, or `2c(b)` followed by `4a.`). Check BOTH the top margin AND the bottom half of EVERY page, and map shared pages to **BOTH** questions! Ignore narrow slivers peeking past the right dotted cut line.\n"
            "5. DO NOT HALLUCINATE UNATTEMPTED OR-BRANCHES: NEVER copy another question's pages (such as `1a`'s pages or `4a`'s pages) into an unattempted optional OR option (`2d` or `3a/3b`). If a branch was not attempted, leave its `\"pages\": []` and `\"status\": \"not_attempted\"`.\n"
            "6. MISNUMBERED ANSWERS & MULTI-STUDENT BOUNDARY: If an answer is under an unrelated wrong label (excluding the `2c/2d` QP misprint above), map to the content-matching Question ID with `\"misnumbered_as\": \"<written_label>\"` and `\"status\": \"requires_human_review\"`. If any page >= 2 is a new student's printed CIE Cover Sheet, set `\"next_cover_page\"` to that 1-based page number and stop before it.\n\n"
            "Return ONLY STRICT JSON covering every Question ID:\n"
            "{\n"
            "  \"next_cover_page\": null,\n"
            "  \"mappings\": {\n"
            "    \"1a\": {\"pages\": [2], \"evidence\": \"Header '1a' + Skewness types & curves\", \"confidence\": 0.95, \"misnumbered_as\": null, \"status\": \"mapped\"},\n"
            "    \"4a\": {\"pages\": [], \"evidence\": \"Checked pages 2..N; Toll plaza Q1/Q3/IQR not attempted (3a/3b chosen)\", \"confidence\": 0.92, \"misnumbered_as\": null, \"status\": \"not_attempted\"}\n"
            "  },\n"
            "  \"page_notes\": {\"2\": \"1a, 1b\"}\n"
            "}"
        )

        blocks: List[Dict[str, Any]] = [{"type": "text", "text": prompt}]
        for page_num, pf in enumerate(capped_pages, start=1):
            if page_num in blank_skip:
                blocks.append({"type": "text", "text": f"Page {page_num}: [BLANK / CROSSED-OUT PAGE FILTERED LOCALLY — DO NOT MAP]"})
                continue
            b64 = _make_numbered_thumbnail_b64(pf, page_num, max_side=768)
            blocks.append({"type": "text", "text": f"Page {page_num}:"})
            blocks.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "low"}})

        try:
            resp = metered_chat_completion(
                model=DEV_MODEL_TIERS["routing"],
                messages=[{"role": "user", "content": blocks}],
                stage="dev_global_mapping",
                question="-",
                response_format={"type": "json_object"},
                max_tokens=1100,
                temperature=0.0,
            )
            raw_mapping = _parse_json_obj(resp.choices[0].message.content or "")
        except BudgetExceededError:
            raise
        except Exception as e:
            print(f"[DEVMapper] Pass 1 error: {e}")
            raw_mapping = {}

    next_cov = raw_mapping.get("next_cover_page") if isinstance(raw_mapping, dict) else None
    active_limit = len(all_pages)
    if isinstance(next_cov, (int, float)) and int(next_cov) >= 2:
        active_limit = min(active_limit, int(next_cov) - 1)
    active_pages = all_pages[:active_limit]

    raw_map_dict = (raw_mapping or {}).get("mappings")
    if not isinstance(raw_map_dict, dict):
        raw_map_dict = (raw_mapping or {}).get("question_pages") or {}

    parsed_entries: Dict[str, Dict[str, Any]] = {}
    claimed_pages: Set[int] = set()

    for raw_q, entry in (raw_map_dict or {}).items():
        q_no = _normalize_qno(raw_q, canon_lookup)
        if not q_no:
            continue
        if isinstance(entry, list):
            pages_list = _valid_page_list(entry, len(active_pages))
            ev = f"Detected on page(s) {pages_list}" if pages_list else "Not detected on pages 2..N"
            conf = 0.88 if pages_list else 0.90
            mis_as = None
            status = "mapped" if pages_list else "not_attempted"
        elif isinstance(entry, dict):
            pages_list = _valid_page_list(entry.get("pages") or entry.get("page_numbers"), len(active_pages))
            ev = str(entry.get("evidence") or "").strip() or (
                f"Detected on page(s) {pages_list}" if pages_list else "No matching content found"
            )
            try:
                conf = max(0.0, min(1.0, float(entry.get("confidence", 0.85 if pages_list else 0.90))))
            except (TypeError, ValueError):
                conf = 0.75
            mis_as = entry.get("misnumbered_as")
            raw_status = str(entry.get("status") or "").strip().lower()
            status = raw_status if raw_status in ("mapped", "not_attempted", "requires_human_review") else (
                "mapped" if pages_list else "not_attempted"
            )
            if pages_list and status == "not_attempted":
                status = "mapped"
            if mis_as and pages_list:
                status = "requires_human_review"
                conf = min(conf, 0.75)
        else:
            continue

        # If Stage 1 mapped a header (e.g., 2b) to a page, NEVER skip or overwrite that page locally
        claimed_pages.update(pages_list)
        parsed_entries[q_no] = {
            "pages": pages_list,
            "evidence": ev,
            "confidence": round(conf, 2),
            "misnumbered_as": mis_as,
            "status": status,
        }

    # First, if Cover Sheet already shows >= k_req chosen OR branches (Teacher Initial > 0),
    # block unchosen 0-mark OR branches (e.g., 2d, 3a, 3b) BEFORE continuation inheritance so
    # incomplete/hallucinated OR tags (like 3b on Page 7) cannot block 4a from inheriting Page 7!
    for rule in (rubric_data.get("selection_rules") or {}).values():
        k_req = int(rule.get("k", 1))
        branches = rule.get("branches") or []
        if len(branches) <= k_req:
            continue
        scored_branches = [
            b for b in branches
            if sum(float(frontsheet_marks.get(str(q), 0.0)) for q in b) > 0.0
        ]
        if len(scored_branches) >= k_req:
            for b in branches:
                b_fs_sum = sum(float(frontsheet_marks.get(str(q), 0.0)) for q in b)
                if b_fs_sum == 0.0:
                    other_claimed = {
                        p
                        for oq, oentry in parsed_entries.items()
                        if str(oq) not in {str(x) for x in b}
                        for p in (oentry.get("pages") or [])
                    }
                    whole_branch_mapped = all(bool((parsed_entries.get(str(oq)) or {}).get("pages")) for oq in b)
                    for q in b:
                        qs = str(q)
                        q_pages = list((parsed_entries.get(qs) or {}).get("pages") or [])
                        if not q_pages or set(q_pages).issubset(other_claimed) or not whole_branch_mapped:
                            parsed_entries[qs] = {
                                "pages": [],
                                "evidence": "Unchosen OR-branch with 0 Cover Sheet marks; marked Not Attempted.",
                                "confidence": 0.94,
                                "misnumbered_as": None,
                                "status": "not_attempted",
                            }
            claimed_pages = {
                p for entry in parsed_entries.values() for p in (entry.get("pages") or [])
            }

    pass1_claimed = set(claimed_pages)

    def _apply_continuation_inheritance() -> None:
        last_q: Optional[str] = None
        for pn in range(2, len(active_pages) + 1):
            if pn in blank_skip:
                last_q = None
                continue
            claimers = [q for q in valid_qnos if pn in (parsed_entries.get(q, {}).get("pages") or [])]
            if claimers:
                last_q = claimers[-1]
            elif last_q is not None:
                parsed_entries[last_q]["pages"] = sorted(set(parsed_entries[last_q]["pages"]) | {pn})
                prev_ev = str(parsed_entries[last_q].get("evidence") or "").strip()
                note = f"[Inherited continuation Page {pn}]"
                parsed_entries[last_q]["evidence"] = f"{prev_ev} + {note}".strip() if prev_ev else note
                claimed_pages.add(pn)

    # Run continuation inheritance AFTER stripping unchosen 0-mark OR branches so 4a cleanly inherits Page 7
    _apply_continuation_inheritance()

    # Pages omitted by Pass 1 that were inherited right before another explicit question starts
    # (prime candidates for shared mid-page/spread splits like Page 10 ending 2c and starting 4a).
    boundary_inherited = [
        pn for pn in range(2, len(active_pages))
        if pn not in blank_skip
        and pn not in pass1_claimed
        and (pn + 1) in pass1_claimed
    ]

    # Disable Semantic Rescue Sweep for unattempted optional OR-branch questions
    # (2c/2d and 3a/3b/4a/4b): if Stage 1 detected no header AND Cover Sheet marks == 0,
    # force "not_attempted" with pages=[] so other questions' pages are never assigned to them.
    optional_or_qnos: Set[str] = {"2c", "2d", "3a", "3b", "4a", "4b"}
    sel_rules = rubric_data.get("selection_rules") or {}
    for rule in sel_rules.values():
        k_req = int(rule.get("k", 1))
        branches = rule.get("branches") or []
        if len(branches) > k_req:
            for b in branches:
                optional_or_qnos.update(str(q) for q in b)

    skipped_optional: Set[str] = set()
    for qno in valid_qnos:
        if qno in optional_or_qnos and not parsed_entries.get(qno, {}).get("pages") and float(frontsheet_marks.get(qno, 0.0)) == 0.0:
            skipped_optional.add(qno)
            parsed_entries[qno] = {
                "pages": [],
                "evidence": "Header not detected in Stage 1 and 0 marks on Cover Sheet; optional OR-branch marked Not Attempted.",
                "confidence": 0.92,
                "misnumbered_as": None,
                "status": "not_attempted",
            }

    all_answer_pnums = [pn for pn in range(2, len(active_pages) + 1) if pn not in blank_skip]
    unclaimed_pages = [pn for pn in all_answer_pnums if pn not in claimed_pages]
    missing_or_suspect = [
        q_by_no[qno] for qno in valid_qnos
        if qno not in skipped_optional
        and (not parsed_entries.get(qno, {}).get("pages"))
        and (bool(unclaimed_pages) or float(frontsheet_marks.get(qno, 0.0)) > 0.0)
    ]
    missing_mandatory = [
        q_by_no[qno] for qno in valid_qnos
        if qno not in optional_or_qnos and not parsed_entries.get(qno, {}).get("pages")
    ]

    needs_full_sweep = any(float(frontsheet_marks.get(q["question_no"], 0.0)) > 0.0 for q in missing_or_suspect)
    # Also sweep unclaimed pages, Pass-1-omitted boundary pages, or mandatory missing questions
    # (e.g., Q2b written at the bottom of an earlier question's continuation page) against active non-skipped questions!
    targeted_pages = sorted(set(unclaimed_pages) | set(boundary_inherited[:3]))
    if missing_mandatory and not targeted_pages:
        targeted_pages = all_answer_pnums
    sweep_questions = (
        [q_by_no[qno] for qno in valid_qnos if qno not in skipped_optional]
        if targeted_pages and not needs_full_sweep
        else missing_or_suspect
    )
    rescue_pages = all_answer_pnums if needs_full_sweep else targeted_pages

    if not (raw_mapping or {}).get("_sweep_done") and rescue_pages and sweep_questions:
        recovered = _semantic_rescue_sweep(
            active_pages=active_pages,
            candidate_pages=rescue_pages,
            missing_questions=sweep_questions,
            subject_name=subject_name,
        )
        for raw_q, rec_entry in recovered.items():
            q_no = _normalize_qno(raw_q, canon_lookup)
            if not q_no or q_no in skipped_optional or not isinstance(rec_entry, dict):
                continue
            rec_pages = [p for p in _valid_page_list(rec_entry.get("pages"), len(active_pages)) if p not in blank_skip]
            if rec_pages:
                existing = parsed_entries.get(q_no) or {}
                existing_pages = list(existing.get("pages") or [])
                merged_pages = sorted(set(existing_pages) | set(rec_pages))
                ev = str(rec_entry.get("evidence") or "Recovered via semantic sweep").strip()
                prev_ev = str(existing.get("evidence") or "").strip()
                merged_ev = f"{prev_ev} + [Semantic Sweep] {ev}".strip(" +") if (existing_pages and prev_ev) else f"[Semantic Sweep] {ev}"
                try:
                    conf = max(0.0, min(1.0, float(rec_entry.get("confidence", 0.78))))
                except (TypeError, ValueError):
                    conf = 0.78
                mis_as = rec_entry.get("misnumbered_as") or existing.get("misnumbered_as")
                parsed_entries[q_no] = {
                    "pages": merged_pages,
                    "evidence": merged_ev,
                    "confidence": round(max(float(existing.get("confidence", 0.0)), conf) if existing_pages else conf, 2),
                    "misnumbered_as": mis_as,
                    "status": "requires_human_review" if ((conf < 0.78 and not existing_pages) or mis_as) else "mapped",
                }
                claimed_pages.update(rec_pages)
        if isinstance(raw_mapping, dict):
            raw_mapping["_sweep_done"] = True
            raw_mapping["mappings"] = parsed_entries
        # Second continuation pass in case sweep rescued a question just before an unclaimed continuation page
        _apply_continuation_inheritance()

    if cache_path and raw_mapping:
        try:
            cache[cache_key] = raw_mapping
            cache_path.write_text(json.dumps(cache, indent=2))
        except Exception:
            pass

    routed: Dict[str, Dict[str, Any]] = {}
    mapping_table: List[Dict[str, Any]] = []
    summary_lines: List[str] = []

    for q_def in questions:
        q_no = str(q_def["question_no"])
        topic = str(q_def.get("topic") or "")
        teacher_m = float(frontsheet_marks.get(q_no, 0.0))
        entry = parsed_entries.get(q_no, {
            "pages": [],
            "evidence": "Searched all pages 2..N; no matching label or semantic content found.",
            "confidence": 0.90,
            "misnumbered_as": None,
            "status": "not_attempted",
        })
        p_nums = entry["pages"]
        p_imgs = [str(active_pages[pn - 1]) for pn in p_nums]
        conf = float(entry["confidence"])
        status = entry["status"]
        ev = entry["evidence"]
        mis_as = entry.get("misnumbered_as")

        if not p_nums and (teacher_m > 0.0 or status == "requires_human_review"):
            status = "requires_human_review"
            conf = min(conf, 0.55)
            ev = f"{ev} (Teacher awarded {teacher_m}M on front sheet; requires human verification across pages 2..{len(active_pages)}.)".strip()
        elif p_nums and conf < 0.75:
            status = "requires_human_review"

        mapping_table.append({
            "question_no": q_no,
            "expected_topic": topic,
            "detected_pages": p_nums,
            "evidence": ev,
            "mapping_confidence": round(conf, 2),
            "misnumbered_as": mis_as,
            "status": status,
        })

        if p_imgs:
            routed[q_no] = {
                "page_images": p_imgs,
                "page_numbers": p_nums,
                "evidence": ev,
                "mapping_confidence": round(conf, 2),
                "misnumbered_as": mis_as,
                "status": status,
                "has_diagram": True,
                "confidence": round(conf, 2),
            }
            mis_note = f" [written under {mis_as}]" if mis_as else ""
            summary_lines.append(f"Q{q_no} -> Pages {p_nums} (conf={conf:.2f}{mis_note}): {ev[:90]}")
        else:
            summary_lines.append(f"Q{q_no} -> {status.upper()} (conf={conf:.2f})")

    if isinstance(next_cov, (int, float)) and int(next_cov) >= 2:
        summary_lines.append(f"[Boundary Guard] Stopped before next CIE cover sheet at Page {int(next_cov)}.")

    return routed, "\n".join(summary_lines), len(active_pages), mapping_table
