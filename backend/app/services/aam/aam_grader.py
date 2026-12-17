# backend/app/services/aam/aam_grader.py
"""
AAM Two-Step Blind Multimodal Grader (Sections 2, 3, 4, 5, 6, 7, 9)
==================================================================
Isolated to Advanced Algorithms (`aam`) so OOM stays untouched.
"""

import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.app.config import AAM_MODEL_TIERS
from backend.app.schemas.submission import (
    HighlightedGap,
    HighlightedMatch,
    QuestionResult,
)
from backend.app.services.graders.common import (
    build_blank_question_result,
    build_image_blocks,
    parse_json_safely,
    round_half_mark,
    trim_transcript_to_question,
)
from backend.app.services.llm_client import BudgetExceededError, metered_chat_completion


LOW_CONFIDENCE_THRESHOLD = 0.80


def _build_aam_blind_prompt(
    question_no: str,
    subject: str,
    page_label_str: str,
    misnumbered_as: Optional[str] = None,
) -> str:
    label_note = (
        f"Note: the Global Page-Mapper found this answer written under label `{misnumbered_as}` on the script."
        if misnumbered_as
        else f"Target Question ID: `{question_no}`."
    )
    return f"""You are inspecting upright exam script pages ({page_label_str}) for **{subject} — Question {question_no}**.
{label_note}

TASK: Perform a thorough **VISUAL + TEXTUAL** blind inspection across ALL attached pages BEFORE any marking key is shown.

WHAT YOU MUST EXTRACT & VERIFY VISUALLY (ANTI-HALLUCINATION PROTOCOL):
1. STRICT GROUNDING & CROSS-PAGE AGGREGATION: Transcribe ONLY what is physically written or drawn across the mapped pages as ONE logical answer. NEVER guess, autocomplete, or hallucinate textbook formulas, standard examples (e.g., Fibonacci), or missing nodes/edges/values not drawn on the page.
2. HANDWRITING & ORIENTATION: Read sideways/rotated regions carefully before transcribing matrices or graphs. Tolerate messy labels (`40`/`4A` for `4a`, `46`/`4B` for `4b`), nested sub-parts (`a)`, `b)`, `I.`, `II.`), and unnumbered continuations. Set `"found_relevant_work": false` ONLY if ALL attached pages are completely blank or 100% unrelated.
2b. SHARED-PAGE ANCHOR SPLITTING: When this question SHARES a page with a neighbouring main question (e.g. `1a)` at the top and `1b)` further down the SAME page), anchor on THIS question's handwritten header (`{question_no}`): start transcribing at its header and continue until the NEXT main-question header — including ALL continuation lines/tables BELOW diagrams that still belong to this question (do not stop at the first diagram or sub-part). Ignore text ABOVE this header (previous question's tail) and text from the next header onward (next question's answer).
3. EXPLICIT DIAGRAM & GRAPH VERIFICATION: When inspecting flow networks, bipartite graphs, or trees:
   - List EVERY physically visible node label in `visible_node_labels` (NEVER assume super-source `S` or super-sink `T` exist unless explicitly drawn and labeled on the script!).
   - Transcribe exact edge directions and numerical weights/capacities (`flow/capacity`).
4. TABULAR & MATRIX VERIFICATION: Read DP tables row-by-row and column-by-column, preserving exact handwritten numbers verbatim even if they contain student arithmetic mistakes.
5. IGNORE CROSSED-OUT WORK & ANNOTATIONS: Completely ignore text, tables, or diagrams struck through with lines or cross-marks (`X`). Ignore red teacher ink/marks and right-margin scratchwork outside the dotted cut line. Note any OCR/visual ambiguity or illegible strokes in `ocr_visual_disagreements` and set `readability_confidence` honestly (`0.0`–`1.0`).

Return ONLY STRICT JSON:
{{
  "found_relevant_work": true,
  "visible_node_labels": ["<exact node labels physically seen in any drawn graph, else []>"],
  "ocr_text_transcript": "<verbatim prose, math derivations, and complexity expressions for Q{question_no}>",
  "algorithms_and_recurrences": "<exact pseudocode, loop bounds, min/max operator, base cases, and recurrence equations written>",
  "visual_diagrams": "<exact vertices, directed edges, flow/capacity weights, and cuts visibly drawn — zero inferred nodes>",
  "visual_tables": "<row-by-row and column-by-column DP tables preserving exact handwritten entries verbatim>",
  "final_answers": "<final optimality result, max flow, min cost, parenthesization, operations, subsequence, time complexity>",
  "crossed_out_ignored": "<brief note of struck-through/X-marked sections ignored, or empty string>",
  "ocr_visual_disagreements": [],
  "readability_confidence": 0.90
}}"""


def _build_aam_judge_prompt(
    question_no: str,
    subject: str,
    topic: str,
    max_marks: float,
    benchmark: str,
    predicates: List[Dict[str, Any]],
    page_label_str: str,
    blind_extract: Dict[str, Any],
    mapping_entry: Dict[str, Any],
) -> str:
    import json

    nodes_list = blind_extract.get("visible_node_labels") or []
    transcript_sections = [
        f"PROSE/DERIVATIONS:\n{blind_extract.get('ocr_text_transcript') or '(none)'}",
        f"ALGORITHMS & RECURRENCES:\n{blind_extract.get('algorithms_and_recurrences') or '(none)'}",
        f"VISIBLE NODE LABELS DRAWN:\n{nodes_list if nodes_list else '(none reported)'}",
        f"VISUAL DIAGRAMS:\n{blind_extract.get('visual_diagrams') or '(none)'}",
        f"VISUAL TABLES:\n{blind_extract.get('visual_tables') or '(none)'}",
        f"FINAL ANSWERS:\n{blind_extract.get('final_answers') or '(none)'}",
    ]
    if blind_extract.get("ocr_visual_disagreements"):
        transcript_sections.append(f"OCR/VISUAL DISAGREEMENTS:\n{blind_extract['ocr_visual_disagreements']}")

    blind_text_block = "\n\n".join(transcript_sections)

    return f"""You are a strict, high-precision university algorithms examiner evaluating **{subject} — Question {question_no}** ({topic}, Max Marks: {max_marks}).
Mapped Pages: {page_label_str} | Mapping Confidence: {mapping_entry.get('mapping_confidence', 0.9)} | Mapping Evidence: {mapping_entry.get('evidence', '')}

SOURCE HIERARCHY & ANTI-HALLUCINATION RULES (STRICT):
1. **Official Marking Scheme (Single Source of Truth)**: Official rubric criteria & expected values below. NEVER derive expected answers/values from the student's work, and NEVER silently modify the marking scheme. If a rubric criterion itself appears incomplete or ambiguous, set `"scheme_ambiguous": true` and flag it.
2. **Exact Student Evidence Only — STRICT GROUNDING (Zero Autocomplete, Zero Rubric-Copying)**: Every predicate's `"evidence"` MUST be a verbatim quote (exact words/numbers/node labels) copied from the STEP A STUDENT EVIDENCE above or from what you can literally see in the attached page images. Copying phrasing, node names, steps, or values from the OFFICIAL MARKING SCHEME / benchmark into `"evidence"` is FORBIDDEN and scores `0.0`. NEVER credit `S`/`T` super-source/super-sink, backward edges, DP tables, or Fibonacci examples unless they PHYSICALLY appear in `VISIBLE NODE LABELS DRAWN` / `VISUAL DIAGRAMS` / `PROSE`. Before awarding any `score_fraction > 0`, silently verify: "Can I point to the exact student line/node/value that proves this?" If NOT, set `score_fraction = 0.0` and `evidence = "No supporting student evidence found"`. Credit absent work with `0.0` — never infer it was drawn/written.
3. **Algorithm, Operator & Method Compliance Check**: Verify loop bounds, base cases, and optimization direction (`min` vs `max`). Deduct marks proportionally when a critical operator is inverted (e.g., `max` instead of `min`), recurrence solves the wrong problem, required DP tables are missing, or a vague sentence replaces a required concrete traced example / static residual graph.
4. **Alternative Valid Solutions**: Award full credit for mathematically equivalent valid solutions (e.g., valid alternative bipartite matchings of size 4, `1 delete + 1 insert + 3 replace` vs `5 replace` in Edit Distance, equivalent LIS sequences `10->22->33->41` vs `50`, 1D vs 2D Rod-Cutting DP). Retain methodology marks on minor arithmetic slips without double-deducting.

=== STEP A BLIND STUDENT EVIDENCE (AGGREGATED ACROSS PAGES) ===
{blind_text_block}
=== END STUDENT EVIDENCE ===

OFFICIAL MARKING SCHEME REFERENCE:
{benchmark}

ATOMIC RUBRIC CRITERIA (Total Max Marks = {max_marks}):
{json.dumps(predicates, indent=2)}

MARKING RULES:
- Evaluate each criterion independently using `score_fraction` (`0.0` to `1.0`). Award `0.0` with `evidence = "No supporting student evidence found"` whenever the element is absent.
- Reflect true **evidence quality** in `evidence_confidence` (`0.0`–`1.0`); set `< 0.80` when handwriting, diagram clarity, or partial credit judgment is uncertain.

Return ONLY STRICT JSON:
{{
  "diagram_visually_inspected": true,  // Always true when you visually inspected the page images, even if student drew no diagram/table
  "scheme_ambiguous": false,
  "predicates": [
    {{
      "predicate_id": "...",
      "score_fraction": 0.75,
      "passed": true,
      "evidence_confidence": 0.78,
      "evidence": "<exact verbatim quote / table values from Step A extract, or 'No supporting student evidence found'>",
      "deduction_explanation": "<specific error or missing element explaining any < 1.0 score, else empty string>",
      "review_reason": "<short note if uncertain/ambiguous, else empty string>"
    }}
  ],
  "reasoning": "<concise evidence-backed examiner summary of marks awarded and any deductions>"
}}"""


def grade_aam_question(
    question_no: str,
    subject: str,
    max_marks: float,
    original_marks: float,
    rubric_def: Dict[str, Any],
    mapping_entry: Optional[Dict[str, Any]] = None,
    page_image_paths: Optional[List[str]] = None,
    page_numbers: Optional[List[int]] = None,
    mark_gap_threshold: float = 1.5,
) -> QuestionResult:
    """
    Evaluates one AAM question via Step A Blind Visual+Text Read -> Step B Scheme Judge.
    """
    predicates = rubric_def.get("predicates", [])
    topic = str(rubric_def.get("topic") or "")
    benchmark = str(rubric_def.get("correct_model_answer") or "")
    mapping_entry = mapping_entry or {}
    mapping_conf = float(mapping_entry.get("mapping_confidence", 0.9 if page_image_paths else 0.9))
    mapping_ev = str(mapping_entry.get("evidence") or "")
    mapping_status = str(mapping_entry.get("status") or ("mapped" if page_image_paths else "not_attempted"))
    misnumbered_as = mapping_entry.get("misnumbered_as")

    paired: List[tuple[int, str]] = []
    for idx, p in enumerate(page_image_paths or []):
        if p and Path(p).exists():
            pn = page_numbers[idx] if (page_numbers and idx < len(page_numbers)) else (idx + 2)
            paired.append((int(pn), p))

    # Whole-script unmapped question: either genuinely not_attempted OR requires_human_review
    if not paired:
        if mapping_status == "requires_human_review" or float(original_marks) > 0.0:
            reason = mapping_ev or (
                f"Question {question_no} could not be confidently mapped across the script "
                f"(Teacher awarded {original_marks}M) — requires human verification rather than automatic zero."
            )
            return QuestionResult(
                question_no=question_no,
                subject=subject,
                max_marks=max_marks,
                original_marks=original_marks,
                suggested_marks=0.0,
                flag="low_confidence_review",
                transcribed_answer="REQUIRES_HUMAN_REVIEW: Mapping uncertain after full-script search.",
                ocr_confidence=round(min(mapping_conf, 0.50), 2),
                highlighted_matches=[],
                highlighted_gaps=[
                    HighlightedGap(expected_concept=p.get("description", ""), status="missing_or_incorrect")
                    for p in predicates
                ],
                justification=f"Q{question_no} flagged for human review: {reason}",
                atomic_breakdown=[{
                    "predicate_id": p["id"],
                    "description": p.get("description", ""),
                    "weight": float(p.get("weight", 1.0)),
                    "earned_marks": 0.0,
                    "score_fraction": 0.0,
                    "passed": False,
                    "confidence": round(min(mapping_conf, 0.50), 2),
                    "evidence_text": "Mapping uncertain across script",
                    "deduction_explanation": "Unverified — pending human review",
                    "review_reason": reason,
                } for p in predicates],
                compiler_diagnostics={"syntax_valid": False, "mode": "aam_mapping_uncertain"},
                evaluation_stage="requires_human_review",
                discrepancy_score=round(float(original_marks), 2),
                correct_model_answer=benchmark,
                verification_status="requires_human_review",
                reasoning=reason,
                needs_review=True,
                review_reasons=[reason],
                page_numbers=[],
                page_files=[],
                mapping_confidence=round(mapping_conf, 2),
                mapping_evidence=mapping_ev,
                deductions_summary="Pending human review: uncertain mapping.",
            )

        return build_blank_question_result(
            question_no,
            subject,
            max_marks,
            original_marks,
            rubric_def,
            evaluation_stage="not_attempted",
            transcribed_answer="Not Attempted (verified absent after full-script search).",
            justification=f"Not Attempted: Question {question_no} was searched across the full script and not attempted (0.0 marks).",
            verification_status="not_attempted",
        )

    eval_mode = str(rubric_def.get("eval_mode") or rubric_def.get("type") or "theory").lower()
    is_visual_heavy = eval_mode in ("diagram", "graph_flow", "dp_table_algorithm")
    # AAM is constrained to a $0.15 all-in cap, so both visual reader modes
    # use the dedicated economical tier by default.
    reader_model = AAM_MODEL_TIERS["reader"]
    judge_model = AAM_MODEL_TIERS["judge"]

    # Merge ALL routed pages for a multi-page answer (no silent truncation).
    used_page_nums = [pn for pn, _ in paired]
    raw_imgs = [p for _, p in paired]
    # Step 0 already normalized all pages upright (4-way VLM), avoiding redundant diagram orientation calls.
    upright_imgs = raw_imgs

    # Blind-read images at sufficient resolution to read dense DP tables (768px
    # max_side made dense handwritten tables illegible -> empty extract -> 0%).
    img_blocks = build_image_blocks(upright_imgs, detail="high", max_images=len(upright_imgs), max_side=1280)
    # Judge cross-check images: high detail for visual/table-heavy questions so the
    # judge can actually verify DP tables/graphs; low detail (cheap) otherwise.
    judge_img_blocks = build_image_blocks(
        upright_imgs,
        detail="high" if is_visual_heavy else "low",
        max_images=len(upright_imgs) if is_visual_heavy else 2,
        max_side=1280 if is_visual_heavy else 768,
    )
    page_label_str = ", ".join(f"Page {pn} ({Path(p).name})" for pn, p in paired)
    page_file_names = [Path(p).name for p in raw_imgs]

    # ── Step A: Blind Multimodal Extraction ───────────────────────────────────
    blind_prompt = _build_aam_blind_prompt(
        question_no=question_no,
        subject=subject,
        page_label_str=page_label_str,
        misnumbered_as=misnumbered_as,
    )
    blind_data: Dict[str, Any] = {}
    try:
        resp_a = metered_chat_completion(
            model=reader_model,
            messages=[{"role": "user", "content": [{"type": "text", "text": blind_prompt}] + img_blocks}],
            stage="aam_blind_read",
            question=question_no,
            response_format={"type": "json_object"},
            max_tokens=1600,
            temperature=0.0,
        )
        blind_data = parse_json_safely(resp_a.choices[0].message.content or "") or {}
    except BudgetExceededError:
        raise
    except Exception as e:
        print(f"[AAMGrader] Step A error on Q{question_no}: {e}")

    def _extract_fields(d: Dict[str, Any]) -> Dict[str, str]:
        return {
            "ocr": str(d.get("ocr_text_transcript") or "").strip(),
            "algo": str(d.get("algorithms_and_recurrences") or "").strip(),
            "diag": str(d.get("visual_diagrams") or "").strip(),
            "table": str(d.get("visual_tables") or "").strip(),
            "final": str(d.get("final_answers") or "").strip(),
        }

    ocr_txt = str(blind_data.get("ocr_text_transcript") or "").strip()
    algo_txt = str(blind_data.get("algorithms_and_recurrences") or "").strip()
    diag_txt = str(blind_data.get("visual_diagrams") or "").strip()
    nodes_txt = ", ".join(str(x) for x in (blind_data.get("visible_node_labels") or []) if str(x).strip())
    table_txt = str(blind_data.get("visual_tables") or "").strip()
    final_txt = str(blind_data.get("final_answers") or "").strip()
    disagreements = blind_data.get("ocr_visual_disagreements") or []
    if not isinstance(disagreements, list):
        disagreements = [str(disagreements)]

    try:
        readability_conf = max(0.0, min(1.0, float(blind_data.get("readability_confidence", 0.88))))
    except (TypeError, ValueError):
        readability_conf = 0.75

    has_any_extract = any(bool(s) for s in (ocr_txt, algo_txt, diag_txt, table_txt, final_txt))

    # Dense DP-table dropout recovery: if the first blind read returned no usable
    # text (dense handwritten tables often OCR to empty at any resolution), retry
    # ONCE with a table-focused prompt on the SAME attached page images before
    # scoring ~0 / showing the "[Evaluated visually...]" placeholder.
    if not has_any_extract:
        table_retry_prompt = (
            f"TABLE-FOCUSED RE-READ — {subject} Question {question_no} ({page_label_str}).\n"
            "The previous pass returned no legible text, which usually means a dense handwritten "
            "DP / calculation TABLE that was not transcribed. Re-read ONLY the attached page image(s) "
            "expecting a hand-drawn table/matrix: transcribe it ROW-BY-ROW and COLUMN-BY-COLUMN into "
            "`visual_tables` preserving every handwritten number verbatim (even if the student's "
            "arithmetic is wrong or the handwriting is messy). Also capture any recurrence/algorithm "
            "text into `algorithms_and_recurrences` and prose into `ocr_text_transcript`. "
            "If a table is present you MUST populate visual_tables; only return empty fields if the "
            "attached pages are genuinely blank/unrelated.\n"
            "Return ONLY the same STRICT JSON schema as the blind read."
        )
        try:
            resp_retry = metered_chat_completion(
                model=reader_model,
                messages=[{"role": "user", "content": [{"type": "text", "text": table_retry_prompt}] + img_blocks}],
                stage="aam_table_retry",
                question=question_no,
                response_format={"type": "json_object"},
                max_tokens=1600,
                temperature=0.0,
            )
            retry_data = parse_json_safely(resp_retry.choices[0].message.content or "") or {}
            retry_fields = _extract_fields(retry_data)
            if any(retry_fields.values()):
                blind_data = retry_data
                ocr_txt = retry_fields["ocr"]
                algo_txt = retry_fields["algo"]
                diag_txt = retry_fields["diag"]
                table_txt = retry_fields["table"]
                final_txt = retry_fields["final"]
                nodes_txt = ", ".join(str(x) for x in (retry_data.get("visible_node_labels") or []) if str(x).strip())
                disagreements = retry_data.get("ocr_visual_disagreements") or []
                if not isinstance(disagreements, list):
                    disagreements = [str(disagreements)]
                has_any_extract = True
        except BudgetExceededError:
            raise
        except Exception as e_r:
            print(f"[AAMGrader] Table retry error on Q{question_no}: {e_r}")

    # Shared-page anchor split: trim previous-question bleed / next-question
    # spillover from the prose transcript at handwritten header anchors.
    ocr_txt = trim_transcript_to_question(ocr_txt, question_no)
    if not has_any_extract and blind_data.get("found_relevant_work") is False:
        reason_msg = (
            f"Mapped page(s) {page_label_str} yielded no readable work for Q{question_no}; "
            "requires human review instead of automatic zero."
        )
        return QuestionResult(
            question_no=question_no,
            subject=subject,
            max_marks=max_marks,
            original_marks=original_marks,
            suggested_marks=0.0,
            flag="low_confidence_review",
            transcribed_answer=f"REQUIRES_HUMAN_REVIEW: No readable answer found on {page_label_str}.",
            ocr_confidence=0.0,
            highlighted_matches=[],
            highlighted_gaps=[
                HighlightedGap(expected_concept=p.get("description", ""), status="missing_or_incorrect")
                for p in predicates
            ],
            justification=f"Q{question_no}: {reason_msg}",
            atomic_breakdown=[{
                "predicate_id": p["id"],
                "description": p.get("description", ""),
                "weight": float(p.get("weight", 1.0)),
                "earned_marks": 0.0,
                "score_fraction": 0.0,
                "passed": False,
                "confidence": 0.0,
                "evidence_text": "Requires human review on mapped page",
                "deduction_explanation": "Unreadable / absent extract on mapped page",
                "review_reason": reason_msg,
            } for p in predicates],
            compiler_diagnostics={"syntax_valid": False, "mode": "aam_requires_human_review", "pages": page_label_str},
            evaluation_stage="requires_human_review",
            discrepancy_score=round(float(original_marks), 2),
            correct_model_answer=benchmark,
            verification_status="requires_human_review",
            reasoning=reason_msg,
            needs_review=True,
            review_reasons=[reason_msg],
            page_numbers=used_page_nums,
            page_files=page_file_names,
            mapping_confidence=round(mapping_conf, 2),
            mapping_evidence=mapping_ev,
            deductions_summary=reason_msg,
        )

    # ── Step B: Official Marking Scheme Judge ─────────────────────────────────
    judge_prompt = _build_aam_judge_prompt(
        question_no=question_no,
        subject=subject,
        topic=topic,
        max_marks=max_marks,
        benchmark=benchmark,
        predicates=predicates,
        page_label_str=page_label_str,
        blind_extract=blind_data,
        mapping_entry=mapping_entry,
    )
    judge_data: Dict[str, Any] = {}
    try:
        resp_b = metered_chat_completion(
            model=judge_model,
            messages=[{"role": "user", "content": [{"type": "text", "text": judge_prompt}] + judge_img_blocks}],
            stage="aam_scheme_judge",
            question=question_no,
            response_format={"type": "json_object"},
            max_tokens=1000,
            temperature=0.0,
        )
        judge_data = parse_json_safely(resp_b.choices[0].message.content or "") or {}
    except BudgetExceededError:
        raise
    except Exception as e:
        print(f"[AAMGrader] Step B error on Q{question_no}: {e}")

    pred_map = {
        item.get("predicate_id"): item
        for item in judge_data.get("predicates", [])
        if isinstance(item, dict) and item.get("predicate_id")
    }

    # Student-evidence corpus for the deterministic grounding guard (below):
    # awarded evidence must substantively appear in the student's own extract.
    _student_corpus = " ".join(
        s for s in (ocr_txt, algo_txt, diag_txt, table_txt, final_txt, nodes_txt) if s
    ).lower()
    _benchmark_corpus = (benchmark or "").lower()

    atomic_breakdown: List[Dict[str, Any]] = []
    matches: List[HighlightedMatch] = []
    gaps: List[HighlightedGap] = []
    review_reasons: List[str] = []
    deductions_notes: List[str] = []
    total_suggested = 0.0
    min_pred_conf = 1.0

    if misnumbered_as:
        review_reasons.append(f"Student wrote answer under label '{misnumbered_as}' (matched to Q{question_no} by content)")
    if mapping_conf < LOW_CONFIDENCE_THRESHOLD:
        review_reasons.append(f"Low page-mapping confidence ({int(mapping_conf * 100)}%): {mapping_ev}")
    if disagreements:
        review_reasons.append(f"OCR vs visual discrepancy noted: {'; '.join(str(x) for x in disagreements[:2])}")
    if readability_conf < LOW_CONFIDENCE_THRESHOLD:
        review_reasons.append(f"Handwriting / visual legibility is uncertain ({int(readability_conf * 100)}%)")
    if judge_data.get("scheme_ambiguous"):
        review_reasons.append("Official marking scheme criterion reported as ambiguous for human check")

    for pred in predicates:
        pid = pred["id"]
        w = float(pred.get("weight", 1.0))
        desc = str(pred.get("description") or "")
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
            ev_conf = max(0.0, min(1.0, float(item.get("evidence_confidence", item.get("confidence", 0.85)))))
        except (TypeError, ValueError):
            ev_conf = 0.75

        ev = str(item.get("evidence") or "").strip()
        ded_expl = str(item.get("deduction_explanation") or "").strip()
        rev_reason = str(item.get("review_reason") or "").strip()

        # Safeguard: never silently award positive marks if evidence string is missing
        if frac > 0.0 and not ev:
            ev = "Extracted content present (verify exact span)."
            ev_conf = min(ev_conf, 0.70)

        # Deterministic grounding guard: awarded evidence must substantively
        # appear in the student's own extract. Evidence copied from the rubric /
        # benchmark (e.g. claiming super-source S / super-sink T were drawn when
        # absent) matches the benchmark wording far more than the student's own
        # words -> zero it and flag for review. Genuine quotes and paraphrases of
        # the student's work (which share topical words with the extract) pass.
        if frac > 0.0 and ev and _student_corpus:
            _ev_words = [w for w in re.findall(r"[a-z0-9]+", ev.lower()) if len(w) >= 4]
            if len(_ev_words) >= 4:
                _student_ov = sum(1 for w in _ev_words if w in _student_corpus) / len(_ev_words)
                _bench_ov = (
                    sum(1 for w in _ev_words if w in _benchmark_corpus) / len(_ev_words)
                    if _benchmark_corpus else 0.0
                )
                if _student_ov < 0.35 and _bench_ov > _student_ov + 0.2:
                    frac = 0.0
                    rev_reason = (
                        (rev_reason + " ") if rev_reason else ""
                    ) + "Evidence not found in student script (possible rubric copying)"
                    ev_conf = min(ev_conf, 0.50)

        earned = min(w, round_half_mark(w * frac))
        passed = frac >= 0.55 or earned >= (w * 0.55)
        min_pred_conf = min(min_pred_conf, ev_conf)
        total_suggested += earned

        if ded_expl and earned < w:
            deductions_notes.append(f"{pid} (-{round(w - earned, 2)}M): {ded_expl}")
        if ev_conf < LOW_CONFIDENCE_THRESHOLD or rev_reason:
            note = rev_reason or f"Uncertain evidence ({int(ev_conf * 100)}%)"
            review_reasons.append(f"{pid}: {note}")

        if frac >= 0.85:
            matches.append(HighlightedMatch(text_span=(ev or desc)[:100], rubric_point=desc, status="correct"))
        elif earned > 0.0:
            matches.append(HighlightedMatch(text_span=(ev or desc)[:100], rubric_point=desc, status="partial"))
            gaps.append(HighlightedGap(expected_concept=f"{desc} ({ded_expl or f'partial {earned}/{w}M'})", status="partial_credit"))
        else:
            gaps.append(HighlightedGap(expected_concept=f"{desc}" + (f" — {ded_expl}" if ded_expl else ""), status="missing_or_incorrect"))

        atomic_breakdown.append({
            "predicate_id": pid,
            "description": desc,
            "weight": w,
            "earned_marks": earned,
            "score_fraction": round(frac, 2),
            "passed": passed,
            "confidence": round(ev_conf, 2),
            "evidence_text": ev or "No supporting student evidence found.",
            "deduction_explanation": ded_expl,
            "review_reason": rev_reason,
            "arbitrated": False,
        })

    suggested_m = round_half_mark(min(max_marks, max(0.0, total_suggested)))
    discrepancy_penalty = 0.15 if disagreements else 0.0
    combined_conf = round(max(0.0, min(mapping_conf, readability_conf, min_pred_conf) - discrepancy_penalty), 2)
    needs_review = combined_conf < LOW_CONFIDENCE_THRESHOLD or len(review_reasons) > 0

    gap = abs(suggested_m - float(original_marks))
    gap_threshold = 0.5 if max_marks <= 1.0 else (1.0 if max_marks <= 2.0 else mark_gap_threshold)
    if needs_review:
        flag = "low_confidence_review"
    elif gap >= gap_threshold:
        flag = "recheck_recommended"
    else:
        flag = "no_recheck_needed"

    transcript_parts = []
    if ocr_txt:
        transcript_parts.append(ocr_txt)
    if algo_txt:
        transcript_parts.append(f"[Algorithm / Recurrence]\n{algo_txt}")
    if diag_txt or nodes_txt:
        diag_block = f"Visible Nodes: [{nodes_txt}]\n{diag_txt}".strip() if nodes_txt else diag_txt
        transcript_parts.append(f"[Visual Diagrams]\n{diag_block}")
    if table_txt:
        transcript_parts.append(f"[Visual DP / Calculation Tables]\n{table_txt}")
    if final_txt:
        transcript_parts.append(f"[Final Answer]\n{final_txt}")
    full_transcript = "\n\n".join(transcript_parts) or f"[Evaluated visually on {page_label_str}]"

    reasoning = str(judge_data.get("reasoning") or "").strip() or (
        f"Evaluated Q{question_no} ({topic}) across {page_label_str} against official AAM marking scheme."
    )
    ded_summary = "; ".join(deductions_notes) if deductions_notes else "No deductions."

    return QuestionResult(
        question_no=question_no,
        subject=subject,
        max_marks=max_marks,
        original_marks=original_marks,
        suggested_marks=suggested_m,
        flag=flag,
        transcribed_answer=full_transcript,
        ocr_confidence=combined_conf,
        highlighted_matches=matches,
        highlighted_gaps=gaps,
        justification=f"Q{question_no}: {suggested_m}/{max_marks}M (Teacher {original_marks}M). {reasoning}",
        atomic_breakdown=atomic_breakdown,
        compiler_diagnostics={
            "syntax_valid": True,
            "mode": "aam_multimodal_scheme",
            "pages": page_label_str,
            "diagram_visually_inspected": bool(judge_data.get("diagram_visually_inspected", is_visual_heavy)),
            "readability_confidence": round(readability_conf, 2),
            "ocr_visual_disagreements": disagreements,
            "scheme_ambiguous": bool(judge_data.get("scheme_ambiguous", False)),
        },
        evaluation_stage="aam_multimodal_evaluated",
        discrepancy_score=round(gap, 2),
        correct_model_answer=benchmark,
        verification_status="aam_evaluated",
        reasoning=reasoning,
        needs_review=needs_review,
        review_reasons=review_reasons or None,
        page_numbers=used_page_nums,
        page_files=page_file_names,
        mapping_confidence=round(mapping_conf, 2),
        mapping_evidence=mapping_ev,
        deductions_summary=ded_summary,
    )
