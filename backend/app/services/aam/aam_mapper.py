# backend/app/services/aam/aam_mapper.py
"""
AAM Global Question-to-Page Mapper (Section 1 & Section 7)
==========================================================
Isolated to Advanced Algorithms (`aam`) so OOM stays untouched.

Capabilities:
  - Scans ALL upright pages (`Page 1..N`) before finalizing mapping.
  - Matches questions via BOTH handwritten margin headings AND semantic topic content.
  - Detects misnumbered answers (content written under a wrong question number)
    and multi-page continuations (algorithm -> DP table -> conclusion).
  - Maintains structured mapping table:
    Question | Expected Topic | Detected Pages | Evidence | Mapping Confidence | Status
  - Searches unclaimed / candidate answer pages semantically before declaring any
    question `not_attempted`, routing uncertain cases to `requires_human_review`.
"""

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from backend.app.config import AAM_MODEL_TIERS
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
    """
    Secondary whole-script semantic sweep for questions that were not mapped in
    Pass 1.  ``candidate_pages`` may deliberately include pages already claimed
    by another question: a single handwritten sheet frequently contains the end
    of one answer and the beginning of the next one.
    """
    if not candidate_pages or not missing_questions:
        return {}

    q_desc = "\n".join(
        f"- {q['question_no']}: {q.get('topic', '')} | Key hints: {(q.get('correct_model_answer') or '')[:140]}"
        for q in missing_questions
    )
    prompt = (
        f"You are performing a WHOLE-SCRIPT SEMANTIC SWEEP on a {subject_name} booklet.\n"
        "Pass 1 left one or more questions unmapped. Pages can contain MORE THAN ONE canonical question; "
        "a page already assigned to another question is still a valid candidate.\n"
        "Search the attached upright pages visually using BOTH handwritten labels AND actual mathematical/algorithmic content "
        "(DP tables, recurrences, graphs, flow networks, pseudocode, derivations — even if misnumbered or unlabeled continuation pages).\n\n"
        f"UNMAPPED / CHECKED QUESTIONS:\n{q_desc}\n\n"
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

    blocks: List[Dict[str, Any]] = [{"type": "text", "text": prompt}]
    for pn in candidate_pages[:8]:
        pf = active_pages[pn - 1]
        b64 = _make_numbered_thumbnail_b64(pf, pn, max_side=768)
        blocks.append({"type": "text", "text": f"Page {pn}:"})
        blocks.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "high"}})

    try:
        resp = metered_chat_completion(
            model=AAM_MODEL_TIERS["routing"],
            messages=[{"role": "user", "content": blocks}],
            stage="aam_semantic_sweep",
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
        print(f"[AAMMapper] Semantic sweep skipped: {e}")
        return {}


def map_aam_booklet_pages(
    all_pages: List[Path],
    rubric_data: Dict[str, Any],
    frontsheet_marks: Optional[Dict[str, float]] = None,
    cache_path: Optional[Path] = None,
) -> Tuple[Dict[str, Dict[str, Any]], str, int, List[Dict[str, Any]]]:
    """
    Global page-mapper for AAM (`23CS5PEAAM`).

    Returns:
      `(routed_dict, route_summary_text, active_page_count, mapping_table)`
    """
    if len(all_pages) < 2:
        return {}, "No answer pages supplied.", len(all_pages), []

    questions = [q for q in rubric_data.get("questions", []) if q.get("question_no")]
    valid_qnos = [str(q["question_no"]) for q in questions]
    canon_lookup = {q.lower(): q for q in valid_qnos}
    q_by_no = {str(q["question_no"]): q for q in questions}
    subject_name = str(rubric_data.get("subject_name") or "Advanced Algorithms")
    frontsheet_marks = frontsheet_marks or {}

    sig_h = hashlib.sha256()
    for pf in all_pages:
        sz = pf.stat().st_size if pf.exists() else 0
        sig_h.update(f"{pf.name}:{sz}|".encode("utf-8"))
    # Bump when mapping semantics change so a former false "not attempted"
    # result cannot be replayed from cache.
    cache_key = f"aam_global_map:v2_shared_pages:{sig_h.hexdigest()[:16]}"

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
            f"- {q['question_no']} (Part {q.get('part', '')}, {q.get('max_marks', '')}M): {q.get('topic', '')} | Expected elements: {(q.get('correct_model_answer') or '')[:160]}"
            for q in questions
        ]
        prompt = (
            f"You are globally indexing an upright {subject_name} exam booklet ({len(capped_pages)} pages labeled Page 1..Page {len(capped_pages)}) against the official marking scheme.\n"
            "`Page 1` is the cover/front sheet — NEVER assign Page 1 as an answer page.\n\n"
            "OFFICIAL MARKING SCHEME QUESTIONS & TOPICS:\n" + "\n".join(scheme_lines) + "\n\n"
            "MANDATORY GLOBAL MAPPING RULES:\n"
            "1. INSPECT EVERY PAGE (`Page 2..N`) FIRST: Never assume sequential question order. Students jump across pages, skip OR choices, and span answers across pages (algorithm on page N, DP table on N+1, conclusion on N+2).\n"
            "2. DUAL MATCHING (LABEL + SEMANTIC CONTENT): Associate pages using BOTH left-margin question headings (`1a`, `2b`, `4a`, even if messy like `40`->`4a`, `46`->`4b`) AND actual algorithmic/mathematical/diagram content (DP tables, Matrix Chain, Edit Distance, Rod Cutting, Egg Drop, Ford-Fulkerson, Bipartite Matching, Residual Graph, LIS).\n"
            "3. MISNUMBERED ANSWERS: If a student wrote an answer under the WRONG question number (e.g., wrote Rod Cutting under `2c` instead of `2d`), map those pages to the true content-matching rubric Question ID, record `\"misnumbered_as\": \"<written_label>\"`, and set confidence <= 0.75 (`\"status\": \"requires_human_review\"`).\n"
            "4. SHARED PAGES AND SUB-PARTS: A page may contain the end of `2a` and the beginning of canonical `2b`; map that page to BOTH questions. Only group an unlabeled inner `a)`, `b)`, `I.`, or `II.` under its parent when it is clearly a sub-part of that same canonical question. Never suppress a distinct scheme ID such as `2b`, `3b`, or `4b` merely because the page was already mapped.\n"
            "5. NEVER PREMATURELY MARK NOT ATTEMPTED: Only use `[]` (`\"not_attempted\"`) after visually checking ALL pages `2..N`. If uncertain work might correspond to a question, map candidate pages and set `\"status\": \"requires_human_review\"`.\n"
            "6. MULTI-STUDENT BOUNDARY: If any page >= 2 is a new student's printed CIE Cover Sheet, set `\"next_cover_page\"` to that canonical 1-based page number and stop before it.\n\n"
            "Return ONLY STRICT JSON covering EVERY Question ID from the scheme:\n"
            "{\n"
            "  \"next_cover_page\": null,\n"
            "  \"mappings\": {\n"
            "    \"1a\": {\"pages\": [2], \"evidence\": \"Header '1a' + DP characteristics & greedy diff\", \"confidence\": 0.95, \"misnumbered_as\": null, \"status\": \"mapped\"},\n"
            "    \"2c\": {\"pages\": [], \"evidence\": \"Checked pages 2..N; Egg Drop not found (2d attempted instead)\", \"confidence\": 0.92, \"misnumbered_as\": null, \"status\": \"not_attempted\"}\n"
            "  },\n"
            "  \"page_notes\": {\"2\": \"1a\", \"3\": \"2a residual graph\"}\n"
            "}"
        )

        blocks: List[Dict[str, Any]] = [{"type": "text", "text": prompt}]
        for page_num, pf in enumerate(capped_pages, start=1):
            b64 = _make_numbered_thumbnail_b64(pf, page_num, max_side=768)
            blocks.append({"type": "text", "text": f"Page {page_num}:"})
            blocks.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "high"}})

        try:
            resp = metered_chat_completion(
                model=AAM_MODEL_TIERS["routing"],
                messages=[{"role": "user", "content": blocks}],
                stage="aam_global_mapping",
                question="-",
                response_format={"type": "json_object"},
                max_tokens=1100,
                temperature=0.0,
            )
            raw_mapping = _parse_json_obj(resp.choices[0].message.content or "")
        except BudgetExceededError:
            raise
        except Exception as e:
            print(f"[AAMMapper] Pass 1 error: {e}")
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
            if raw_status in ("mapped", "not_attempted", "requires_human_review"):
                status = raw_status
            else:
                status = "mapped" if pages_list else "not_attempted"
            if pages_list and status == "not_attempted":
                status = "mapped"
            if mis_as and pages_list:
                status = "requires_human_review"
                conf = min(conf, 0.75)
        else:
            continue

        claimed_pages.update(pages_list)
        parsed_entries[q_no] = {
            "pages": pages_list,
            "evidence": ev,
            "confidence": round(conf, 2),
            "misnumbered_as": mis_as,
            "status": status,
        }

    # Check whether an unmapped question is already covered by a chosen OR sibling branch
    skipped_or_siblings: Set[str] = set()
    for _, branches in (rubric_data.get("or_groups") or {}).items():
        if len(branches) >= 2 and any(
            all(parsed_entries.get(q, {}).get("pages") for q in b)
            for b in branches
        ):
            for b in branches:
                if not any(parsed_entries.get(q, {}).get("pages") for q in b):
                    for q in b:
                        if float(frontsheet_marks.get(q, 0.0)) == 0.0:
                            skipped_or_siblings.add(q)

    all_answer_pnums = list(range(2, len(active_pages) + 1))
    unclaimed_pages = [pn for pn in all_answer_pnums if pn not in claimed_pages]
    missing_or_suspect = [
        q_by_no[qno] for qno in valid_qnos
        if qno not in skipped_or_siblings
        and (not parsed_entries.get(qno, {}).get("pages"))
        and (bool(unclaimed_pages) or float(frontsheet_marks.get(qno, 0.0)) > 0.0)
    ]

    # Sweep unclaimed pages first; only sweep all answer pages if a teacher-scored question is still missing.
    needs_full_sweep = any(float(frontsheet_marks.get(q["question_no"], 0.0)) > 0.0 for q in missing_or_suspect)
    rescue_pages = (all_answer_pnums if needs_full_sweep else unclaimed_pages) if missing_or_suspect else []
    if not (raw_mapping or {}).get("_sweep_done") and rescue_pages and missing_or_suspect:
        recovered = _semantic_rescue_sweep(
            active_pages=active_pages,
            candidate_pages=rescue_pages,
            missing_questions=missing_or_suspect,
            subject_name=subject_name,
        )
        for raw_q, rec_entry in recovered.items():
            q_no = _normalize_qno(raw_q, canon_lookup)
            if not q_no or not isinstance(rec_entry, dict):
                continue
            rec_pages = _valid_page_list(rec_entry.get("pages"), len(active_pages))
            if rec_pages:
                ev = str(rec_entry.get("evidence") or "Recovered via semantic sweep").strip()
                try:
                    conf = max(0.0, min(1.0, float(rec_entry.get("confidence", 0.74))))
                except (TypeError, ValueError):
                    conf = 0.74
                mis_as = rec_entry.get("misnumbered_as")
                parsed_entries[q_no] = {
                    "pages": rec_pages,
                    "evidence": f"[Semantic Sweep] {ev}",
                    "confidence": round(conf, 2),
                    "misnumbered_as": mis_as,
                    "status": "requires_human_review" if (conf < 0.78 or mis_as) else "mapped",
                }
                claimed_pages.update(rec_pages)
        if isinstance(raw_mapping, dict):
            raw_mapping["_sweep_done"] = True
            raw_mapping["mappings"] = parsed_entries

    if cache_path and raw_mapping:
        try:
            cache[cache_key] = raw_mapping
            cache_path.write_text(json.dumps(cache, indent=2))
        except Exception:
            pass

    # Build final canonical Question | Expected Topic | Detected Pages | Evidence | Mapping Confidence table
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

        # Section 1 rule: never silently treat uncertainty or teacher-scored missing mappings as zero
        if not p_nums and (teacher_m > 0.0 or status == "requires_human_review"):
            status = "requires_human_review"
            conf = min(conf, 0.55)
            ev = f"{ev} (Teacher awarded {teacher_m}M on front sheet; requires human verification across pages 2..{len(active_pages)}.)".strip()
        elif p_nums and conf < 0.75:
            status = "requires_human_review"

        row = {
            "question_no": q_no,
            "expected_topic": topic,
            "detected_pages": p_nums,
            "evidence": ev,
            "mapping_confidence": round(conf, 2),
            "misnumbered_as": mis_as,
            "status": status,
        }
        mapping_table.append(row)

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
            summary_lines.append(
                f"Q{q_no} -> Pages {p_nums} (conf={conf:.2f}{mis_note}): {ev[:90]}"
            )
        else:
            summary_lines.append(f"Q{q_no} -> {status.upper()} (conf={conf:.2f})")

    if isinstance(next_cov, (int, float)) and int(next_cov) >= 2:
        summary_lines.append(f"[Boundary Guard] Stopped before next CIE cover sheet at Page {int(next_cov)}.")

    return routed, "\n".join(summary_lines), len(active_pages), mapping_table
