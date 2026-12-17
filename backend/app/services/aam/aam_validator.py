# backend/app/services/aam/aam_validator.py
"""
AAM Independent Consistency, 10-Point Validation & Human Review Builder (Sections 8, 9, 10)
===========================================================================================
Isolated to Advanced Algorithms (`aam`) so OOM stays untouched.
"""

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.app.config import AAM_MODEL_TIERS, MARK_GAP_THRESHOLD
from backend.app.schemas.submission import QuestionResult
from backend.app.services.graders.common import (
    build_image_blocks,
    parse_json_safely,
    round_half_mark,
)
from backend.app.services.llm_client import BudgetExceededError, get_active_meter, metered_chat_completion


def select_aam_questions_to_evaluate(
    rubric_data: Dict[str, Any],
    frontsheet: Any,
    routed: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """
    AAM OR-group selection rule:
      - Any OR branch with mapped answer pages (`routed_hits > 0`) MUST be evaluated
        (so if a student attempts BOTH `2c` and `2d`, or both `3a/3b` and `4a/4b`,
        both are graded before keeping the maximum-scoring branch).
      - If no branch in an OR group has mapped pages, keep only the highest
        front-sheet branch cleanly.
    """
    or_groups: Dict[str, List[List[str]]] = rubric_data.get("or_groups", {})
    excluded_qnos = set()

    for _, branches in or_groups.items():
        if len(branches) < 2:
            continue

        def routed_hits(q_list: List[str]) -> int:
            return sum(1 for q in q_list if routed.get(q, {}).get("page_images"))

        def fs_sum(q_list: List[str]) -> float:
            return sum(float(frontsheet.teacher_marks.get(q, 0.0)) for q in q_list)

        attempted_branches = [b for b in branches if routed_hits(b) > 0]
        if len(attempted_branches) >= 2:
            # Keep every attempted OR branch so the best/max marks can be chosen after grading;
            # exclude only truly unattempted branches (if >= 3 branches existed).
            for b in branches:
                if b not in attempted_branches:
                    excluded_qnos.update(b)
            continue

        chosen = max(branches, key=lambda b: (routed_hits(b), fs_sum(b)))
        for b in branches:
            if b != chosen:
                if fs_sum(chosen) == 0.0 and fs_sum(b) > 0.0 and len(b) == len(chosen):
                    for src_q, dst_q in zip(b, chosen):
                        src_val = float(frontsheet.teacher_marks.get(src_q, 0.0))
                        if src_val > 0.0:
                            frontsheet.teacher_marks[dst_q] = src_val
                            frontsheet.teacher_marks[src_q] = 0.0
                excluded_qnos.update(b)

    return [q for q in rubric_data.get("questions", []) if q.get("question_no") not in excluded_qnos]


def resolve_aam_or_best_of_attempted(
    question_results: List[QuestionResult],
    rubric_data: Dict[str, Any],
    frontsheet_total: float = 0.0,
) -> Tuple[List[QuestionResult], List[str]]:
    """
    When multiple OR branches (e.g., both 2c and 2d) were written and evaluated,
    retains the branch with the MAXIMUM evaluated marks toward the student's
    verified total and marks the lower-scoring extra branch as `EXTRA (0 counted toward total)`.
    """
    or_groups: Dict[str, List[List[str]]] = rubric_data.get("or_groups", {})
    by_q: Dict[str, QuestionResult] = {str(qr.question_no): qr for qr in question_results}
    or_notes: List[str] = []

    for group_name, branches in or_groups.items():
        if len(branches) < 2:
            continue
        present_branches = [b for b in branches if any(q in by_q for q in b)]
        if len(present_branches) < 2:
            continue

        def branch_score_key(b: List[str]) -> Tuple[int, float, float]:
            qrs = [by_q[q] for q in b if q in by_q]
            all_evaluated = all(qr.flag != "budget_exceeded" and qr.evaluation_stage != "budget_exceeded" for qr in qrs)
            sugg_sum = round(sum(float(qr.suggested_marks) for qr in qrs), 2)
            orig_sum = round(sum(float(qr.original_marks) for qr in qrs), 2)
            return (1 if all_evaluated else 0, sugg_sum, orig_sum)

        winning_branch = max(present_branches, key=branch_score_key)
        win_qrs = [by_q[q] for q in winning_branch if q in by_q]
        win_sum = round(sum(float(qr.suggested_marks) for qr in win_qrs), 1)
        win_orig_sum = round(sum(float(qr.original_marks) for qr in win_qrs), 1)

        branch_summaries = []
        for b in present_branches:
            b_qrs = [by_q[q] for q in b if q in by_q]
            b_sum = round(sum(float(qr.suggested_marks) for qr in b_qrs), 1)
            branch_summaries.append(f"{'+'.join(b)} ({b_sum}M)")

        note_text = (
            f"OR Best-of-Attempted ({group_name}): Evaluated {', '.join(branch_summaries)}; "
            f"counted max marks from {'+'.join(winning_branch)} ({win_sum}M)."
        )
        or_notes.append(note_text)

        other_non_group_orig = round(
            sum(
                float(qr.original_marks)
                for qno, qr in by_q.items()
                if all(qno not in b for b in branches)
            ),
            1,
        )

        losing_qrs: List[QuestionResult] = []
        for b in present_branches:
            if b != winning_branch:
                for q in b:
                    if q in by_q:
                        losing_qrs.append(by_q[q])

        lose_orig_sum = round(sum(float(qr.original_marks) for qr in losing_qrs), 1)
        if win_orig_sum == 0.0 and lose_orig_sum > 0.0:
            missing_from_total = round(float(frontsheet_total) - other_non_group_orig, 1)
            if len(win_qrs) == 1 and 0.0 < missing_from_total <= float(win_qrs[0].max_marks):
                win_qrs[0].original_marks = missing_from_total
            elif len(win_qrs) == len(losing_qrs):
                for w_qr, l_qr in zip(win_qrs, losing_qrs):
                    w_qr.original_marks = float(l_qr.original_marks)

        for w_qr in win_qrs:
            w_qr.is_extra = False
            w_qr.arbitration_note = note_text
            w_qr.justification = f"{w_qr.justification} [{note_text}]"
            if w_qr.reasoning:
                w_qr.reasoning = f"{w_qr.reasoning} {note_text}"
            else:
                w_qr.reasoning = note_text

        for l_qr in losing_qrs:
            raw_eval_m = float(l_qr.suggested_marks)
            extra_note = (
                f"EXTRA (0 counted toward total): evaluated at {raw_eval_m}/{l_qr.max_marks}M; "
                f"retained higher-scoring OR option {'+'.join(winning_branch)} ({win_sum}M)."
            )
            l_qr.is_extra = True
            l_qr.suggested_marks = 0.0
            l_qr.original_marks = 0.0
            l_qr.discrepancy_score = 0.0
            l_qr.evaluation_stage = "extra_not_counted"
            l_qr.flag = "no_recheck_needed"
            l_qr.needs_review = False
            l_qr.review_reasons = None
            l_qr.arbitration_note = extra_note
            l_qr.justification = extra_note

    return question_results, or_notes


def _recheck_inconsistent_question(
    qr: QuestionResult,
    q_def: Dict[str, Any],
    all_pages: List[Path],
    inconsistency_reason: str,
) -> QuestionResult:
    """
    Targeted single consistency re-evaluation for an inconsistent AAM question
    (runs only when programmatic checks detect an arithmetic/evidence/discrepancy anomaly).
    """
    p_imgs = [
        str(all_pages[pn - 1])
        for pn in (qr.page_numbers or [])
        if 1 <= pn <= len(all_pages) and all_pages[pn - 1].exists()
    ]
    if not p_imgs:
        return qr

    import json

    predicates = q_def.get("predicates", [])
    img_blocks = build_image_blocks(p_imgs, detail="high", max_images=3, max_side=1280)
    prompt = (
        f"INDEPENDENT CONSISTENCY VERIFICATION — {qr.subject} Q{qr.question_no} (Max {qr.max_marks}M)\n"
        f"Validation anomaly detected: {inconsistency_reason}\n\n"
        f"OFFICIAL MARKING SCHEME:\n{q_def.get('correct_model_answer', '')}\n\n"
        f"RUBRIC CRITERIA:\n{json.dumps(predicates, indent=2)}\n\n"
        f"PRIOR EXTRACTED EVIDENCE:\n{qr.transcribed_answer[:2200]}\n\n"
        "Inspect the original page images directly. Verify whether valid methodology, DP tables, diagrams, "
        "or equivalent answers were overlooked or mis-summed. Never fabricate missing answers.\n"
        "Return ONLY JSON:\n"
        "{\n"
        "  \"predicates\": [{\"predicate_id\": \"...\", \"score_fraction\": 0.5, \"confidence\": 0.8, \"evidence\": \"...\", \"deduction_explanation\": \"...\"}],\n"
        "  \"reasoning\": \"...\"\n"
        "}"
    )

    try:
        resp = metered_chat_completion(
            model=AAM_MODEL_TIERS["judge"],
            messages=[{"role": "user", "content": [{"type": "text", "text": prompt}] + img_blocks}],
            stage="aam_consistency_recheck",
            question=qr.question_no,
            response_format={"type": "json_object"},
            max_tokens=1100,
            temperature=0.0,
        )
        data = parse_json_safely(resp.choices[0].message.content or "") or {}
    except BudgetExceededError:
        return qr
    except Exception as e:
        print(f"[AAMValidator] Consistency recheck skipped on Q{qr.question_no}: {e}")
        return qr

    pred_map = {
        p.get("predicate_id"): p
        for p in data.get("predicates", [])
        if isinstance(p, dict) and p.get("predicate_id")
    }
    if not pred_map:
        return qr

    updated_breakdown: List[Dict[str, Any]] = []
    total_re = 0.0
    min_c = 1.0
    for item in (qr.atomic_breakdown or []):
        pid = item.get("predicate_id")
        w = float(item.get("weight", 1.0))
        new_item = pred_map.get(pid)
        if new_item:
            try:
                frac = max(0.0, min(1.0, float(new_item.get("score_fraction", item.get("score_fraction", 0.0)))))
            except (TypeError, ValueError):
                frac = float(item.get("score_fraction", 0.0))
            try:
                conf = max(0.0, min(1.0, float(new_item.get("confidence", 0.8))))
            except (TypeError, ValueError):
                conf = 0.8
            earned = min(w, round_half_mark(w * frac))
            ev = str(new_item.get("evidence") or item.get("evidence_text") or "").strip()
            ded = str(new_item.get("deduction_explanation") or "").strip()
            item = dict(item)
            item.update({
                "earned_marks": earned,
                "score_fraction": round(frac, 2),
                "passed": frac >= 0.55,
                "confidence": round(conf, 2),
                "evidence_text": ev,
                "deduction_explanation": ded,
                "arbitrated": True,
            })
        else:
            earned = float(item.get("earned_marks", 0.0))
            conf = float(item.get("confidence", 0.85))
        total_re += earned
        min_c = min(min_c, conf)
        updated_breakdown.append(item)

    new_score = round_half_mark(min(float(qr.max_marks), max(0.0, total_re)))
    qr.atomic_breakdown = updated_breakdown
    qr.suggested_marks = new_score
    qr.arbitration_note = f"Consistency re-evaluated ({inconsistency_reason})"
    qr.evaluation_stage = "aam_consistency_verified"
    qr.ocr_confidence = round(min(float(qr.ocr_confidence or 1.0), min_c), 2)
    if data.get("reasoning"):
        qr.reasoning = str(data["reasoning"]).strip()
    qr.justification = f"Q{qr.question_no}: {new_score}/{qr.max_marks}M (Verified). {qr.reasoning or ''}"
    return qr


def validate_aam_results(
    question_results: List[QuestionResult],
    rubric_data: Dict[str, Any],
    mapping_table: List[Dict[str, Any]],
    all_pages: List[Path],
    mark_gap_threshold: float = MARK_GAP_THRESHOLD,
    allow_recheck: bool = True,
) -> Tuple[List[QuestionResult], Dict[str, Any], List[Dict[str, Any]]]:
    """
    Runs the Section 8 10-point consistency & validation checks across all AAM
    question results, performs targeted re-evaluation on anomalies (within budget),
    and builds the Section 9/10 human review queue and audit validation summary.
    """
    q_defs = {str(q["question_no"]): q for q in rubric_data.get("questions", []) if q.get("question_no")}
    map_by_q = {str(m["question_no"]): m for m in mapping_table if m.get("question_no")}

    recheck_used = 0
    inconsistencies_found: List[str] = []

    validated_results: List[QuestionResult] = []
    for qr in question_results:
        qno = str(qr.question_no)
        q_def = q_defs.get(qno, {})
        m_row = map_by_q.get(qno, {})
        reasons = list(qr.review_reasons or [])

        # Check 4: Rubric weight consistency vs official max marks
        preds = q_def.get("predicates", [])
        if preds:
            w_sum = round(sum(float(p.get("weight", 0.0)) for p in preds), 2)
            if abs(w_sum - float(qr.max_marks)) > 0.05:
                inconsistencies_found.append(f"Q{qno}: predicate weights sum ({w_sum}) != max_marks ({qr.max_marks})")
                reasons.append(f"Official rubric weights ({w_sum}M) differ from max_marks ({qr.max_marks}M)")

        # Check 5 & 9: Reconcile criterion sum == suggested_marks and verify evidence presence
        if qr.atomic_breakdown and not qr.is_extra and qr.evaluation_stage not in ("not_attempted", "requires_human_review", "budget_exceeded", "extra_not_counted"):
            crit_sum = 0.0
            for item in qr.atomic_breakdown:
                w = float(item.get("weight", 0.0))
                earned = max(0.0, min(w, float(item.get("earned_marks", 0.0))))
                item["earned_marks"] = round_half_mark(earned)
                crit_sum += float(item["earned_marks"])
                ev_txt = str(item.get("evidence_text") or "").strip().lower()
                if earned > 0.0 and (not ev_txt or "no supporting student evidence" in ev_txt):
                    inconsistencies_found.append(f"Q{qno}/{item.get('predicate_id')}: awarded >0 without concrete evidence")
                    reasons.append(f"{item.get('predicate_id')}: positive marks lack explicit evidence quote")
                    qr.needs_review = True

            expected_q_total = round_half_mark(min(float(qr.max_marks), max(0.0, crit_sum)))
            if abs(expected_q_total - float(qr.suggested_marks)) > 0.05:
                inconsistencies_found.append(f"Q{qno}: total {qr.suggested_marks} != criterion sum {expected_q_total}")
                qr.suggested_marks = expected_q_total

        # Check 3: Diagram / table visual inspection verification
        eval_mode = str(q_def.get("eval_mode") or q_def.get("type") or "theory").lower()
        diag = qr.compiler_diagnostics or {}
        if qr.page_numbers and eval_mode in ("diagram", "graph_flow", "dp_table_algorithm"):
            if diag.get("diagram_visually_inspected") is False:
                inconsistencies_found.append(f"Q{qno}: visual diagram/table not marked visually inspected")
                reasons.append("Diagram/DP table visual inspection unconfirmed")
                qr.needs_review = True

        # Check 7 & 8: Targeted second look ONLY if mapped pages received 0 despite strong teacher marks
        unexplained_zero = (
            bool(qr.page_numbers)
            and float(qr.suggested_marks) == 0.0
            and float(qr.original_marks) >= 2.0
            and qr.evaluation_stage == "aam_multimodal_evaluated"
        )
        if allow_recheck and unexplained_zero and recheck_used < 2:
            m_meter = get_active_meter()
            headroom_ok = True
            if m_meter is not None:
                rem_run = m_meter.max_usd_per_run - m_meter.run_usd
                rem_script = m_meter.max_usd_per_script - max(m_meter.script_usd.values(), default=0.0)
                if min(rem_run, rem_script) < 0.02:
                    headroom_ok = False
            if headroom_ok:
                recheck_used += 1
                anom = f"Mapped pages yielded 0M vs Teacher {qr.original_marks}M"
                inconsistencies_found.append(f"Q{qno}: {anom}")
                qr = _recheck_inconsistent_question(qr, q_def, all_pages, anom)
            else:
                reasons.append("Skipped optional consistency recheck to preserve cost cap")
                qr.needs_review = True

        # Ensure uncertain mappings / disagreements / scheme gaps NEVER clear review flag
        if m_row.get("status") == "requires_human_review" or diag.get("ocr_visual_disagreements") or diag.get("scheme_ambiguous"):
            qr.needs_review = True

        # Deduplicate review reasons while keeping order
        dedup_reasons: List[str] = []
        seen_r = set()
        for r in (reasons + list(qr.review_reasons or [])):
            rc = str(r).strip()
            if rc and rc not in seen_r:
                seen_r.add(rc)
                dedup_reasons.append(rc)

        if dedup_reasons:
            qr.review_reasons = dedup_reasons
            if qr.needs_review:
                qr.flag = "low_confidence_review"

        qr.discrepancy_score = round(abs(float(qr.suggested_marks) - float(qr.original_marks)), 2)
        if not qr.is_extra and not qr.needs_review and qr.evaluation_stage not in ("not_attempted", "budget_exceeded", "extra_not_counted"):
            gap_th = 0.5 if qr.max_marks <= 1.0 else (1.0 if qr.max_marks <= 2.0 else mark_gap_threshold)
            qr.flag = "recheck_recommended" if qr.discrepancy_score >= gap_th else "no_recheck_needed"

        validated_results.append(qr)

    # Check 10: Total exam max marks vs official structure (excluding extra OR questions)
    rubric_max_total = float(rubric_data.get("total_marks") or 50.0)
    active_max_total = round(sum(float(q.max_marks) for q in validated_results if not q.is_extra), 1)
    if active_max_total > rubric_max_total + 0.1:
        inconsistencies_found.append(
            f"Active question max total ({active_max_total}) exceeds official exam max ({rubric_max_total})"
        )

    # Build Section 9/10 Human Review Queue
    human_review_questions: List[Dict[str, Any]] = []
    for qr in validated_results:
        if qr.needs_review or qr.flag in ("low_confidence_review", "recheck_recommended"):
            human_review_questions.append({
                "question_no": qr.question_no,
                "page_numbers": qr.page_numbers or [],
                "page_files": qr.page_files or [],
                "extracted_answer": (qr.transcribed_answer or "")[:400],
                "visual_evidence": [
                    f"{a.get('predicate_id')}: {a.get('evidence_text', '')[:120]}"
                    for a in (qr.atomic_breakdown or [])
                ],
                "rubric_criteria": [
                    {"id": a.get("predicate_id"), "description": a.get("description"), "weight": a.get("weight")}
                    for a in (qr.atomic_breakdown or [])
                ],
                "proposed_marks": qr.suggested_marks,
                "teacher_marks": qr.original_marks,
                "confidence": qr.ocr_confidence,
                "review_reasons": qr.review_reasons or ([qr.justification] if qr.discrepancy_score else []),
            })

    checks = {
        "full_script_searched": len(mapping_table) == len(q_defs),
        "all_mapped_pages_valid": all(
            all(2 <= pn <= len(all_pages) for pn in (m.get("detected_pages") or []))
            for m in mapping_table
        ),
        "diagrams_tables_visually_inspected": not any(
            "diagram/table not marked visually inspected" in inc for inc in inconsistencies_found
        ),
        "rubric_allocations_consistent": not any(
            "predicate weights sum" in inc for inc in inconsistencies_found
        ),
        "every_mark_has_evidence": not any(
            "lack explicit evidence" in inc or "without concrete evidence" in inc for inc in inconsistencies_found
        ),
        "question_totals_match_criteria_sums": not any(
            "criterion sum" in inc for inc in inconsistencies_found
        ),
        "exam_total_within_official_max": active_max_total <= rubric_max_total + 0.1,
        "targeted_rechecks_run": recheck_used,
        "inconsistencies_detected": inconsistencies_found,
        "active_max_total": active_max_total,
        "official_max_total": rubric_max_total,
    }
    return validated_results, checks, human_review_questions


def build_aam_strict_json_report(
    question_results: List[QuestionResult],
    mapping_table: List[Dict[str, Any]],
    final_total_marks: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Formats AAM evaluation output into the strict Phase 1-3 JSON audit contract:
      global_page_map, evaluations (with is_extra, verbatim_evidence, deduction_reason), final_total_marks.
    """
    global_page_map = {
        str(row["question_no"]): list(row.get("detected_pages") or [])
        for row in (mapping_table or [])
        if row.get("question_no")
    }
    evaluations = []
    counted_sum = 0.0
    for qr in question_results:
        is_extra = bool(qr.is_extra)
        if not is_extra:
            counted_sum += float(qr.suggested_marks or 0.0)
        breakdown = []
        for item in (qr.atomic_breakdown or []):
            w = float(item.get("weight", 0.0))
            awarded = float(item.get("earned_marks", 0.0))
            ev_raw = str(item.get("evidence_text") or "").strip()
            verbatim = ev_raw if (ev_raw and "no supporting student evidence" not in ev_raw.lower()) else "None"
            ded = str(item.get("deduction_explanation") or "").strip()
            breakdown.append({
                "criterion_id": str(item.get("predicate_id") or ""),
                "max_marks": w,
                "awarded_marks": awarded,
                "verbatim_evidence": verbatim,
                "deduction_reason": ded if (ded and awarded < w) else None,
            })
        evaluations.append({
            "question_id": str(qr.question_no),
            "mapped_pages": list(qr.page_numbers or global_page_map.get(str(qr.question_no), [])),
            "is_extra": is_extra,
            "extracted_transcript": str(qr.transcribed_answer or ""),
            "rubric_breakdown": breakdown,
            "total_question_marks": round(float(qr.suggested_marks or 0.0), 1),
            "confidence_score": round(float(qr.ocr_confidence or 0.0), 2),
        })

    final_total = round(counted_sum, 1) if final_total_marks is None else round(float(final_total_marks), 1)
    return {
        "global_page_map": global_page_map,
        "evaluations": evaluations,
        "final_total_marks": final_total,
    }
