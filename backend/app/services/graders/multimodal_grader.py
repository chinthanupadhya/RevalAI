# backend/app/services/graders/multimodal_grader.py
"""
Pass 2: General Subject-Agnostic Two-Step Multimodal Grader
============================================================
- Step A (Blind Read — ZERO rubric/key shown): Transcribes ONLY the student's
  verbatim prose and drawn diagrams/tables for the target question from upright
  1-based page images, or returns `"QUESTION_NOT_FOUND_ON_PAGES"` to short-circuit.
- Step B (Rubric Judge — Calibrated University Examiner Policy): Grades strictly
  against Step A's blind extract (visually verified against attached pages),
  applying calibrated partial credit (-25% to -50% for minor notation/step flaws)
  and flagging items with `confidence < 0.80` (`low_confidence_review`).
"""

import json
from pathlib import Path
from typing import Dict, Any, List, Optional

from backend.app.config import MODEL_TIERS
from backend.app.schemas.submission import (
    QuestionResult,
    HighlightedMatch,
    HighlightedGap,
)
from backend.app.services.llm_client import metered_chat_completion, BudgetExceededError
from backend.app.services.graders.common import (
    build_image_blocks,
    parse_json_safely,
    round_half_mark,
    build_blank_question_result,
    trim_transcript_to_question,
)


LOW_CONFIDENCE_THRESHOLD = 0.80


def _build_blind_read_prompt(
    question_no: str,
    subject: str,
    page_label_str: str,
) -> str:
    return f"""You are a faithful academic scribe examining upright exam answer booklet pages ({page_label_str}) for **{subject}**.
The Global Page-Mapper has already matched **Question {question_no}** to these pages. Your task is to literally transcribe all content corresponding to **Question {question_no}** — DO NOT grade, evaluate, or invent missing rubric points.

CRITICAL BLIND EXTRACTION RULES:
1. TRUST THE PAGE-MAPPER (NO LAZY ABORTS): Transcribe all text and diagrams on the provided pages that correspond to this section of the booklet, even if the handwritten question number is ambiguous (`4a` looking like `40`/`4A`, `4b` looking like `46`/`4B`, `1a` looking like `10`/`Ia`) or omitted on a continuation page (e.g., `I.`, `II.`, `a)`, `b)`, or a continuation diagram/table at the top of the next page).
   - **NEVER** return `"QUESTION_NOT_FOUND_ON_PAGES"` unless these mapped pages are **completely blank** or contain **100% unrelated** other main questions.
2. DISTINGUISH MAIN QUESTION IDs vs. NESTED SUB-PARTS: Keep nested inner labels (`a)`, `b)`, `i)`, `ii)`, `I.`, `II.`) inside a main question grouped with their parent main question ID!
   - Example: if main question `2a` contains sub-parts labeled `a)` and `b)`, keep both `a)` and `b)` under `2a` (stopping only at the next main question heading like `2b`); when extracting `2b`, look past any nested `b)` inside `2a` to find the separate main `2b` section and its diagram/prose.
3. SHARED-PAGE ANCHOR SPLITTING: When this question SHARES a page with a neighbouring main question (e.g. `1a)` at the top and `1b)` further down the SAME page), anchor on the handwritten header for **this** question (`{question_no}`):
   - Start transcribing at this question's header and transcribe CONTINUOUSLY until the NEXT main-question header (e.g. the sibling `1b`/`2a` header) — including ALL continuation lines, definitions, and examples below any diagram/table that still belong to this question. Do NOT stop early at a diagram or sub-part label.
   - Ignore any text ABOVE this question's header (it is the previous question's tail) and any text from the next main-question header onward (it is the next question's answer, even if it sits on the same page).
4. UML DIAGRAM SYMBOL FIDELITY: When the page contains a UML diagram, describe symbols EXACTLY — do NOT flatten to generic "boxes and arrows":
   - **Dashed line** connecting a class to a dashed association-class box = association class: record the association-class name (e.g. `Assigned`, `Enrolls`) and which two classes it connects.
   - **Hollow triangle** on a line = generalization/specialization: record the superclass at the triangle end and each subclass (e.g. `User` -> `Student`, `Professor`).
   - **Solid arrowhead** = directed association/dependency: record direction and any label.
   - Record EXACT class names, attribute names, and multiplicities (`1`, `0..*`, `1..*`, `0..1`, `*`) verbatim near each end — never invent or normalize them.
5. VISUAL INTEGRITY & SCOPING: Ignore other unrelated main questions on shared pages, red teacher ink/marks/ticks, crossed-out/struck-through work, and right-margin scratchwork outside the dotted cut line. Transcribe ONLY words, equations, code, tables, labels, arrows, and shapes actually visible on the page.

Return ONLY STRICT JSON:
{{
  "found": true,
  "status": "FOUND",
  "student_transcript": "<verbatim handwritten prose/math/code for Question {question_no}, or QUESTION_NOT_FOUND_ON_PAGES ONLY if pages are completely blank/unrelated>",
  "drawn_elements": "<literal visual description of any diagrams, boxes, diamonds, arrows, multiplicities, tables, or graphs drawn for Question {question_no}, or empty string>"
}}"""


def _build_rubric_judge_prompt(
    question_no: str,
    subject: str,
    topic: str,
    max_marks: float,
    benchmark: str,
    predicates: List[Dict[str, Any]],
    page_label_str: str,
    blind_transcript: str,
    blind_diagrams: str,
) -> str:
    blind_block = blind_transcript.strip()
    if blind_diagrams.strip():
        blind_block += f"\n\n[VERIFIED DRAWN ELEMENTS]\n{blind_diagrams.strip()}"

    return f"""You are a fair, rigorous university professor grading **{subject} — Question {question_no}** ({topic}, Max Marks: {max_marks}).

Pages inspected: {page_label_str}.
Below is the **STEP A BLIND STUDENT EXTRACT** (transcribed independently without seeing the answer key), along with the attached page images for visual verification.
Note on structure: Keep nested inner sub-labels (`a)`, `b)`, `I.`, `II.`) grouped with their parent main question (e.g., `2a`), and scope `2b` strictly to the separate main `2b` section/diagram.

=== STEP A BLIND STUDENT EXTRACT (GROUND TRUTH OF WHAT STUDENT WROTE) ===
{blind_block}
=== END BLIND EXTRACT ===

BENCHMARK RUBRIC KEY:
{benchmark}

ATOMIC RUBRIC CRITERIA (Total = {max_marks} marks):
{json.dumps(predicates, indent=2)}

CALIBRATED UNIVERSITY EXAMINER GRADING POLICY:
1. ANTI-HALLUCINATION GROUNDING (CRITICAL): Award credit ONLY for concepts, definitions, formulas, code, labels, arrows, or steps EXPLICITLY present in the Step A Blind Student Extract above (and verified on the attached page images). Cite EXACT evidence from the Blind Extract for every criterion. NEVER hallucinate or credit missing rubric items! Completely ignore crossed-out/struck-through work.
2. SEMANTIC EQUIVALENCE (Fairness): Accept valid synonyms, plural/singular variations (e.g., `Users` = `User`), student-defined abbreviations explained elsewhere in the same answer (e.g., `ToL` = `turnOnLight`), valid alternative algorithm/DP formulations, and equivalent diagram layouts/arrow directions when conceptually right.
3. STRICT CALIBRATED RUBRIC SCALE (Prevent Inflation):
   - **Full Marks (`score_fraction: 1.0`)**: Award 100% ONLY when **both** the conceptual explanation AND formal notation/syntax/multiplicities/values/steps are completely accurate and include ALL required sub-elements in the criterion.
   - **Minor Deduction (`score_fraction: 0.50` to `0.75`, i.e., -25% to -50%)**: Whenever the core concept is understood, **but** the student uses non-standard or informal notation/syntax (e.g., informal prose instead of formal bracket/stereotype syntax, solid arrow instead of `<<abstract>>`/hollow triangle/filled diamond), imprecise cardinality/multiplicity/units, or omits a secondary intermediate step/state/attribute mentioned in the rubric, you MUST apply a proportional partial deduction (`0.50`–`0.75`) instead of awarding `1.0`.
   - **Zero Marks (`score_fraction: 0.0`)**: Award `0.0` when the required concept, diagram, table, or algorithm element is missing from the Blind Extract or fundamentally wrong.
4. CALIBRATED CONFIDENCE (`0.0` to `1.0`):
   - Whenever you apply a borderline partial deduction (`0.0 < score_fraction < 1.0`) due to imperfect notation/completeness, ambiguous diagram markers, illegible handwriting, or strike-throughs, set `confidence < 0.80` (e.g., `0.65–0.78`) and note why in `review_reason` so a human examiner can quickly verify.
   - Set `confidence >= 0.85` when evidence in the Blind Extract is crystal-clear and unambiguous (`1.0` or clear `0.0`).

Return ONLY STRICT JSON:
{{
  "predicates": [
    {{
      "predicate_id": "...",
      "score_fraction": 0.75,
      "passed": true,
      "confidence": 0.75,
      "evidence": "<exact quote from Step A Blind Extract or verified visual element>",
      "review_reason": "<short note if partial/ambiguous, else empty string>"
    }}
  ],
  "reasoning": "<concise 1-2 sentence examiner rationale explaining any full marks or deductions>"
}}"""


def grade_question_multimodal(
    question_no: str,
    subject: str,
    max_marks: float,
    original_marks: float,
    rubric_def: Dict[str, Any],
    page_image_paths: Optional[List[str]] = None,
    page_numbers: Optional[List[int]] = None,
    mark_gap_threshold: float = 1.5,
) -> QuestionResult:
    """
    Grades any question via Two-Step Blind Read -> Rubric Evaluation on
    canonical 1-based upright pages under the calibrated examiner policy.
    """
    predicates = rubric_def.get("predicates", [])
    topic = rubric_def.get("topic", "")
    benchmark = rubric_def.get("correct_model_answer", "")

    paired: List[tuple[int, str]] = []
    for idx, p in enumerate(page_image_paths or []):
        if p and Path(p).exists():
            pn = page_numbers[idx] if (page_numbers and idx < len(page_numbers)) else (idx + 2)
            paired.append((int(pn), p))

    if not paired:
        return build_blank_question_result(
            question_no, subject, max_marks, original_marks, rubric_def,
            evaluation_stage="not_attempted",
            transcribed_answer="Not Attempted (no pages mapped for this question).",
            justification=f"Not Attempted: Question {question_no} was not mapped to any page in this booklet (0.0 marks).",
            verification_status="not_attempted",
        )

    eval_mode = str(rubric_def.get("eval_mode") or rubric_def.get("type") or "theory").lower()
    is_diagram_heavy = eval_mode in ("diagram", "graph_flow", "dp_table_algorithm")
    reader_model = MODEL_TIERS["diagram_reader"] if is_diagram_heavy else MODEL_TIERS["text_reader"]
    judge_model = MODEL_TIERS["judge"]
    # Merge ALL routed pages for a multi-page answer (no silent truncation): a
    # question spanning pages 7-8 must have both pages graded, not just the first.
    used_page_nums = [pn for pn, _ in paired]
    raw_imgs = [p for _, p in paired]
    # Step 0 (global orientation) already normalized every page to upright, so
    # re-running a VLM orientation check per question is redundant and wastes
    # budget. Use the already-upright pages directly.
    upright_imgs = raw_imgs

    img_blocks = build_image_blocks(upright_imgs, detail="high", max_images=len(upright_imgs), max_side=1280)
    page_label_str = ", ".join(f"Page {pn} ({Path(p).name})" for pn, p in paired)
    page_file_names = [Path(p).name for p in raw_imgs]

    # ── Step A: Blind Visual Extraction (ZERO Rubric / Answer Key Exposure) ───
    blind_prompt = _build_blind_read_prompt(
        question_no=question_no,
        subject=subject,
        page_label_str=page_label_str,
    )
    blind_data: Dict[str, Any] = {}
    try:
        resp_a = metered_chat_completion(
            model=reader_model,
            messages=[{"role": "user", "content": [{"type": "text", "text": blind_prompt}] + img_blocks}],
            stage="blind_read",
            question=question_no,
            response_format={"type": "json_object"},
            max_tokens=2000,
            temperature=0.0,
        )
        blind_data = parse_json_safely(resp_a.choices[0].message.content or "") or {}
    except BudgetExceededError:
        raise
    except Exception as e:
        print(f"[MultimodalGrader] Step A Blind Read error on Q{question_no}: {e}")

    blind_transcript = str(blind_data.get("student_transcript") or "").strip()
    # Shared-page anchor split: drop previous-question bleed before this
    # question's header and next-question spillover after it, so e.g. Q1a's
    # second half (Qualified Association) is not lost into [1b].
    blind_transcript = trim_transcript_to_question(blind_transcript, question_no)
    blind_diagrams = str(blind_data.get("drawn_elements") or "").strip()

    has_real_extract = (
        (bool(blind_transcript) and "QUESTION_NOT_FOUND" not in blind_transcript.upper())
        or bool(blind_diagrams)
    )
    # Only abort when Step A extracted zero prose/diagram content (ban false aborts when mapped pages contain work).
    is_not_found = not has_real_extract

    if is_not_found:
        reason_msg = (
            f"Blind verification found no answer for Question {question_no} on mapped page(s) {page_label_str}."
        )
        return QuestionResult(
            question_no=question_no,
            subject=subject,
            max_marks=max_marks,
            original_marks=original_marks,
            suggested_marks=0.0,
            flag="low_confidence_review",
            transcribed_answer="QUESTION_NOT_FOUND_ON_PAGES",
            ocr_confidence=0.0,
            highlighted_matches=[],
            highlighted_gaps=[
                HighlightedGap(expected_concept=p.get("description", ""), status="missing_or_incorrect")
                for p in predicates
            ],
            justification=f"Q{question_no}: 0.0/{max_marks} marks (Teacher {original_marks}). {reason_msg}",
            atomic_breakdown=[{
                "predicate_id": p["id"],
                "description": p.get("description", ""),
                "weight": float(p.get("weight", 1.0)),
                "earned_marks": 0.0,
                "score_fraction": 0.0,
                "passed": False,
                "confidence": 0.0,
                "evidence_text": "QUESTION_NOT_FOUND_ON_PAGES",
                "review_reason": reason_msg,
                "arbitrated": False,
            } for p in predicates],
            compiler_diagnostics={"syntax_valid": False, "mode": "blind_not_found", "pages": page_label_str},
            evaluation_stage="blind_not_found",
            discrepancy_score=round(float(original_marks), 2),
            correct_model_answer=benchmark,
            verification_status="question_not_found_on_pages",
            reasoning=reason_msg,
            needs_review=True,
            review_reasons=[reason_msg],
            page_numbers=used_page_nums,
            page_files=page_file_names,
        )

    # ── Step B: Rubric-Conditioned Grading Anchored on Step A Blind Extract ───
    judge_prompt = _build_rubric_judge_prompt(
        question_no=question_no,
        subject=subject,
        topic=topic,
        max_marks=max_marks,
        benchmark=benchmark,
        predicates=predicates,
        page_label_str=page_label_str,
        blind_transcript=blind_transcript,
        blind_diagrams=blind_diagrams,
    )

    data: Dict[str, Any] = {}
    try:
        resp_b = metered_chat_completion(
            model=judge_model,
            messages=[{"role": "user", "content": [{"type": "text", "text": judge_prompt}] + img_blocks}],
            stage="multimodal_grade",
            question=question_no,
            response_format={"type": "json_object"},
            max_tokens=1100,
            temperature=0.0,
        )
        data = parse_json_safely(resp_b.choices[0].message.content or "") or {}
    except BudgetExceededError:
        raise
    except Exception as e:
        print(f"[MultimodalGrader] Step B Judge error on Q{question_no}: {e}")

    pred_map = {
        item.get("predicate_id"): item
        for item in data.get("predicates", [])
        if isinstance(item, dict) and item.get("predicate_id")
    }

    atomic_breakdown: List[Dict[str, Any]] = []
    matches: List[HighlightedMatch] = []
    gaps: List[HighlightedGap] = []
    review_reasons: List[str] = []
    total_suggested = 0.0
    min_conf = 1.0

    for pred in predicates:
        pid = pred["id"]
        w = float(pred.get("weight", 1.0))
        desc = str(pred.get("description", ""))
        item = pred_map.get(pid, {})

        raw_frac = item.get("score_fraction")
        if raw_frac is None:
            frac = 1.0 if item.get("passed") else 0.0
        else:
            try:
                frac = max(0.0, min(1.0, float(raw_frac)))
            except (TypeError, ValueError):
                frac = 0.0

        try:
            conf = max(0.0, min(1.0, float(item.get("confidence", 0.9))))
        except (TypeError, ValueError):
            conf = 0.9

        ev = str(item.get("evidence") or "Evaluated against page image and rubric.").strip()
        rev_reason = str(item.get("review_reason") or "").strip()
        earned = min(w, round_half_mark(w * frac))
        passed = frac >= 0.6 or earned >= (w * 0.6)
        min_conf = min(min_conf, conf)
        total_suggested += earned

        if conf < LOW_CONFIDENCE_THRESHOLD:
            reason_note = rev_reason or f"Low grading confidence ({int(conf * 100)}%)"
            review_reasons.append(f"{pid}: {reason_note}")

        if frac >= 0.85:
            matches.append(HighlightedMatch(text_span=ev[:90], rubric_point=desc, status="correct"))
        elif earned > 0.0:
            matches.append(HighlightedMatch(text_span=ev[:90], rubric_point=desc, status="partial"))
            gaps.append(HighlightedGap(expected_concept=f"{desc} (partial: {earned}/{w}M)", status="partial_credit"))
        else:
            gaps.append(HighlightedGap(expected_concept=desc, status="missing_or_incorrect"))

        atomic_breakdown.append({
            "predicate_id": pid,
            "description": desc,
            "weight": w,
            "earned_marks": earned,
            "score_fraction": round(frac, 2),
            "passed": passed,
            "confidence": round(conf, 2),
            "evidence_text": ev,
            "review_reason": rev_reason,
            "arbitrated": False,
        })

    suggested_m = round_half_mark(min(max_marks, max(0.0, total_suggested)))
    needs_review = min_conf < LOW_CONFIDENCE_THRESHOLD
    gap = abs(suggested_m - float(original_marks))
    gap_threshold = 0.5 if max_marks <= 1.0 else (1.0 if max_marks <= 2.0 else mark_gap_threshold)

    if needs_review:
        flag = "low_confidence_review"
    elif gap >= gap_threshold:
        flag = "recheck_recommended"
    else:
        flag = "no_recheck_needed"

    transcript_parts = [p for p in (blind_transcript, blind_diagrams) if p and "QUESTION_NOT_FOUND" not in p.upper()]
    transcript = "\n\n[Drawn Elements]\n".join(transcript_parts) if len(transcript_parts) == 2 else (transcript_parts[0] if transcript_parts else f"[Blind extraction on {page_label_str}]")

    reasoning = str(data.get("reasoning") or "").strip() or (
        f"Evaluated Q{question_no} against {subject} rubric on {page_label_str}."
    )

    return QuestionResult(
        question_no=question_no,
        subject=subject,
        max_marks=max_marks,
        original_marks=original_marks,
        suggested_marks=suggested_m,
        flag=flag,
        transcribed_answer=transcript,
        ocr_confidence=round(min_conf, 2),
        highlighted_matches=matches,
        highlighted_gaps=gaps,
        justification=f"Q{question_no}: {suggested_m}/{max_marks} marks (Teacher {original_marks}). {reasoning}",
        atomic_breakdown=atomic_breakdown,
        compiler_diagnostics={"syntax_valid": True, "mode": "multimodal_direct", "pages": page_label_str},
        evaluation_stage="multimodal_rubric_direct",
        discrepancy_score=round(gap, 2),
        correct_model_answer=benchmark,
        verification_status="multimodal_evaluated",
        reasoning=reasoning,
        needs_review=needs_review,
        review_reasons=review_reasons or None,
        page_numbers=used_page_nums,
        page_files=page_file_names,
    )
