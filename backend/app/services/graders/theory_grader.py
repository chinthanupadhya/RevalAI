# backend/app/services/graders/theory_grader.py
"""
Layer 3A: Blind Two-Step Theory & Hybrid Grader (`eval_mode == "hybrid"`)
=========================================================================
Step A (Blind Read — ZERO benchmark/rubric in prompt):
  Reads upright page image(s) via `extract_blind_evidence("hybrid", ...)` and
  captures verbatim student text + physical inline UML diagram elements.
Step B (Text-Only Rubric Comparison + Keyword Gate):
  Evaluates ONLY the blind extracted evidence against `oom.json` predicates,
  enforcing `compute_keyword_coverage` + `semantic_match` caps + `synonyms.py`.
  Triggers Text-Only Pass 2 only inside the 40%..80% gray zone.
"""

import os
import json
from pathlib import Path
from typing import Dict, Any, List, Optional

from backend.app.config import MODEL_TIERS, MAX_SECOND_CHANCE_CROPS_PER_SCRIPT
from backend.app.schemas.submission import QuestionResult
from backend.app.services.llm_client import (
    metered_chat_completion,
    BudgetExceededError,
    try_reserve_second_chance_crop,
)
from backend.app.services.synonyms import (
    apply_theory_synonym_rules,
    compute_keyword_coverage,
    classify_coffee_scenarios_2d,
)
from backend.app.services.graders.blind_extractor import (
    extract_blind_evidence,
    format_hybrid_transcript,
)
from backend.app.services.graders.common import (
    parse_json_safely,
    needs_second_pass,
    extract_fraction,
    round_half_mark,
    verify_item_evidence,
    build_blank_question_result,
    assemble_question_result,
)


def _apply_semantic_caps(item: Dict[str, Any], frac: float) -> float:
    """Caps score_fraction deterministically using semantic_match & missing_elements.

    Semantic caps are a SOFT signal: they only discount an LLM judge score, never
    promote or zero a partially-correct paraphrase. A judge-confirmed
    ``semantic_match`` of ``full`` or ``partial`` is respected; only an explicit
    ``wrong_or_missing`` resets to zero.
    """
    sem = str(item.get("semantic_match", "")).strip().lower()
    missing = [str(x).strip() for x in item.get("missing_elements", []) if str(x).strip()]
    if sem == "wrong_or_missing":
        return 0.0
    if sem == "partial_superficial":
        # A correct-in-spirit but informally-worded answer deserves proportional
        # credit (>=0.5); only drop further when multiple elements are truly absent.
        return min(frac, 0.5 if len(missing) >= 2 else 0.75)
    if len(missing) >= 2:
        return min(frac, 0.85)
    return frac


def _build_grade_prompt(
    question_no: str,
    topic: str,
    max_marks: float,
    benchmark: str,
    predicates: List[Dict[str, Any]],
    blind_evidence_text: str,
    examiner_role: str,
    subject_id: str = "oom",
) -> str:
    from backend.app.services.subjects import get_subject_adapter
    domain_examples = get_subject_adapter(subject_id).get_prompt_examples("theory")
    return f"""You are {examiner_role} grading Question {question_no} ({topic}, Max Marks: {max_marks}).
You are evaluating a BLIND transcript extracted from the student's script.

BENCHMARK MODEL ANSWER:
{benchmark}

BLIND EXTRACTED STUDENT ANSWER (text + drawn elements ONLY):
{blind_evidence_text}

RUBRIC PREDICATES:
{json.dumps(predicates, indent=2)}

STRICT GRADING RULES:
1. Grade ONLY from the BLIND EXTRACTED STUDENT ANSWER above — NEVER assume or infer concepts/terms not explicitly present in the student's text or drawn diagrams!
2. Evaluate BOTH keyword presence AND semantic meaning:
{domain_examples}

Return ONLY STRICT JSON:
{{
  "predicates": [
    {{
      "predicate_id": "...",
      "semantic_match": "full | partial_superficial | wrong_or_missing",
      "missing_elements": ["<absent benchmark concepts/notations, or []>"],
      "score_fraction": 0.5,
      "passed": false,
      "confidence": 0.9,
      "evidence_line": "<COPY an exact verbatim substring from the BLIND EXTRACTED STUDENT ANSWER above — do NOT paraphrase>"
    }}
  ],
  "reasoning": "<1-2 sentence grading summary comparing blind student response vs benchmark>"
}}"""


def grade_theory_question(
    question_no: str,
    subject: str,
    max_marks: float,
    original_marks: float,
    rubric_def: Dict[str, Any],
    page_image_paths: Optional[List[str]] = None,
    pre_transcript: str = "",
    ocr_confidence: float = 0.96,
    subject_id: str = "oom",
) -> QuestionResult:
    predicates = rubric_def.get("predicates", [])
    topic = rubric_def.get("topic", "")
    benchmark = rubric_def.get("correct_model_answer", "")
    imgs = [p for p in (page_image_paths or []) if p and Path(p).exists()]

    clean_pre = (pre_transcript or "").strip()
    if not imgs and (not clean_pre or "blank response" in clean_pre.lower()):
        return build_blank_question_result(question_no, subject, max_marks, original_marks, rubric_def)

    # Step A: Blind Read (ZERO benchmark/rubric leakage)
    if imgs and not clean_pre:
        blind = extract_blind_evidence("hybrid", question_no, topic, imgs)
        extracted_transcript = format_hybrid_transcript(blind).strip()
        if not blind.get("found", True) and not extracted_transcript:
            return build_blank_question_result(question_no, subject, max_marks, original_marks, rubric_def)
    else:
        extracted_transcript = clean_pre

    if not extracted_transcript:
        return build_blank_question_result(question_no, subject, max_marks, original_marks, rubric_def)

    def _run_text_grade(role: str) -> Dict[str, Any]:
        prompt = _build_grade_prompt(
            question_no, topic, max_marks, benchmark, predicates, extracted_transcript, role,
            subject_id=subject_id,
        )
        resp = metered_chat_completion(
            model=MODEL_TIERS["judge"],
            messages=[{"role": "user", "content": prompt}],
            stage="judge",
            question=question_no,
            response_format={"type": "json_object"},
            max_tokens=1000,
            temperature=0.0,
        )
        return parse_json_safely(resp.choices[0].message.content) or {}

    # Step B Pass 1 (Text-only)
    p1_data: Dict[str, Any] = {}
    p1_map: Dict[str, Dict[str, Any]] = {}
    try:
        p1_data = _run_text_grade("the Primary Examiner")
        for item in p1_data.get("predicates", []):
            if item.get("predicate_id"):
                p1_map[item["predicate_id"]] = item
    except BudgetExceededError:
        raise
    except Exception as e:
        print(f"[TheoryGrader] Pass 1 error on Q{question_no}: {e}")

    p1_total = sum(
        float(pred.get("weight", 1.0)) * _apply_semantic_caps(p1_map.get(pred["id"], {}), extract_fraction(p1_map.get(pred["id"], {})))
        for pred in predicates
    )

    # Step B Pass 2 (Text-only, only in 40%-80% gray zone)
    p2_data: Dict[str, Any] = {}
    p2_map: Dict[str, Dict[str, Any]] = {}
    eval_stage = "blind_single_pass"
    if needs_second_pass(p1_total, max_marks):
        eval_stage = "blind_dual_pass"
        try:
            p2_data = _run_text_grade("an Independent Blind Secondary Examiner")
            for item in p2_data.get("predicates", []):
                if item.get("predicate_id"):
                    p2_map[item["predicate_id"]] = item
        except BudgetExceededError:
            raise
        except Exception as e:
            print(f"[TheoryGrader] Pass 2 error on Q{question_no}: {e}")
            eval_stage = "blind_primary_only"

    # Merge + apply objective code checks, explicit partial rules, keyword gate & evidence check
    from backend.app.services.subjects import get_subject_adapter
    adapter = get_subject_adapter(subject_id)
    code_checker_name = str(rubric_def.get("code_checker") or "")

    atomic_breakdown: List[Dict[str, Any]] = []
    total_suggested = 0.0
    discrepancy_score = 0.0
    second_chance_used = 0

    for pred in predicates:
        pid = pred["id"]
        w = float(pred.get("weight", 1.0))
        d1 = p1_map.get(pid, {})
        d2 = p2_map.get(pid, d1)

        f1 = _apply_semantic_caps(d1, extract_fraction(d1))
        f2 = _apply_semantic_caps(d2, extract_fraction(d2))
        disagree = bool(p2_map) and abs(f1 - f2) > 0.25
        if disagree:
            discrepancy_score += round(w * abs(f1 - f2), 2)

        final_frac = round((f1 + f2) / 2.0, 2) if p2_map else round(f1, 2)
        ev = str(d1.get("evidence_line") or d2.get("evidence_line") or "Verified against rubric")

        # Subject-specific objective Python check (e.g. OOM 2d a..f scenarios)
        if code_checker_name:
            checked = adapter.run_code_checker(code_checker_name, pid, extracted_transcript)
            if checked is not None:
                final_frac, ev = checked

        # Targeted second chance on lost-mark items (capped script-wide via RunMeter)
        sc_verified = False
        if (
            final_frac < 1.0
            and imgs
            and not clean_pre
            and second_chance_used < 2
            and try_reserve_second_chance_crop(MAX_SECOND_CHANCE_CROPS_PER_SCRIPT)
        ):
            from backend.app.services.graders.second_chance import run_second_chance_item
            try:
                sc = run_second_chance_item(imgs, question_no, pred)
                second_chance_used += 1
                if sc and sc.get("verified"):
                    extracted_transcript = f"{extracted_transcript}\n[SecondChance Crop ({pid})]: {sc['crop_text']}"
                    ev = f"{sc['quote']} [SecondChance Crop Verified]"
                    sc_verified = True
            except BudgetExceededError:
                second_chance_used = MAX_SECOND_CHANCE_CROPS_PER_SCRIPT

        kw_ratio, missing_kws = compute_keyword_coverage(pred, extracted_transcript)
        if sc_verified and kw_ratio > 0.0:
            final_frac = max(final_frac, min(0.75, kw_ratio))

        # LLM-as-a-Judge semantic entailment check: when the judge confirmed semantic_match=='full'
        # (and no missing benchmark elements), never hard-fail on literal missing substrings
        sem_d1 = str(d1.get("semantic_match") or "").strip().lower()
        sem_d2 = str(d2.get("semantic_match") or "").strip().lower()
        no_missing_elems = not d1.get("missing_elements") and not d2.get("missing_elements")
        sem_full = (sem_d1 == "full" or sem_d2 == "full") and no_missing_elems
        sem_wrong = (sem_d1 == "wrong_or_missing" and sem_d2 in ("", "wrong_or_missing")) or (
            sem_d1 == "wrong_or_missing" and sem_d2 == "wrong_or_missing"
        )

        # KEYWORD GATE IS A SOFT SIGNAL ONLY. The LLM judge's semantic judgment is
        # the primary signal. Literal keyword absence may discount but must never
        # hard-zero a paraphrase the judge validated as correct/full.
        if kw_ratio < 1.0:
            if sem_full:
                ev = f"{ev} [Semantic Entailment Verified]"
            elif sem_wrong:
                final_frac = min(final_frac, 0.0) if kw_ratio == 0.0 else min(final_frac, max(0.25, kw_ratio))
                ev = f"{ev} [Semantic/Keyword Check: off-topic — missing {', '.join(missing_kws)}]"
            elif final_frac <= 0.15:
                # Judge already gave ~zero; keep it low but still floor at a partial hint.
                final_frac = min(final_frac, 0.15)
                ev = f"{ev} [Keyword Check: {', '.join(missing_kws)}]"
            elif kw_ratio == 0.0:
                # Judge awarded credit but no literal scheme keywords matched:
                # discount modestly, never zero a semantically-present answer.
                final_frac = min(final_frac, max(0.5, final_frac * 0.85))
                ev = f"{ev} [Semantic/Keyword Check: {', '.join(missing_kws)}]"
            else:
                final_frac = min(final_frac, max(kw_ratio, 0.5) if final_frac >= 0.7 else kw_ratio)
                ev = f"{ev} [Partial Concept Match ({int(kw_ratio * 100)}%) — missing: {', '.join(missing_kws)}]"

        passed = final_frac >= 0.6
        final_frac, ev, boosted = adapter.run_theory_post_checks(
            pid, extracted_transcript, passed, final_frac, kw_ratio, ev
        )
        passed = final_frac >= 0.6

        # Explicit partial rules apply only to genuinely partial scores (<= 0.55)
        partial_rules = pred.get("partial") or []
        if 0.0 < final_frac <= 0.55 and partial_rules:
            earned = float(partial_rules[0].get("marks", round_half_mark(w * final_frac)))
        else:
            earned = round_half_mark(w * final_frac)

        item_dict = {
            "predicate_id": pid,
            "description": pred["description"],
            "weight": w,
            "earned_marks": earned,
            "score_fraction": final_frac,
            "passed": final_frac >= 0.6,
            "confidence": float(d1.get("confidence", 0.92)),
            "evidence_text": ev,
            "arbitrated": disagree or boosted,
        }
        verify_item_evidence(item_dict, blind_text=extracted_transcript, is_text_item=True)
        total_suggested += float(item_dict["earned_marks"])
        atomic_breakdown.append(item_dict)

    reasoning = p2_data.get("reasoning") or p1_data.get("reasoning") or f"Evaluated against {subject} theory rubric."
    page_names = ", ".join(Path(p).name for p in imgs)
    return assemble_question_result(
        question_no=question_no,
        subject=subject,
        max_marks=max_marks,
        original_marks=original_marks,
        transcribed_answer=extracted_transcript,
        ocr_confidence=ocr_confidence,
        rubric_def=rubric_def,
        atomic_breakdown=atomic_breakdown,
        total_suggested=total_suggested,
        evaluation_stage=eval_stage,
        discrepancy_score=discrepancy_score,
        reasoning=reasoning,
        summary_diag=f"v2 Blind TheoryGrader on {page_names or 'transcript'}.",
    )
