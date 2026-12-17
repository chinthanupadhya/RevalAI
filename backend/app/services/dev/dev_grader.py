# backend/app/services/dev/dev_grader.py
"""
DEV Two-Step Blind Multimodal Grader (23CS5PCDEV)
=================================================
Isolated to Data Exploration & Visualization (`dev`) so OOM & AAM stay untouched.
Handles DEV CIE-II modalities: skewness/kurtosis distribution curves, bar chart
comparisons, time-series feature identification, IQR/quartile statistics,
and Pandas groupby/transform/corr/agg/crosstab/pivot_table code & outputs.
"""

import concurrent.futures
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.app.config import (
    DEV_MAX_IMAGE_LONG_SIDE,
    DEV_MAX_IMAGE_SHORT_SIDE,
    DEV_MODEL_TIERS,
)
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
)
from backend.app.services.llm_client import BudgetExceededError, get_active_meter, metered_chat_completion, submit_with_context


LOW_CONFIDENCE_THRESHOLD = 0.80


def _build_dev_blind_prompt(
    question_no: str,
    subject: str,
    page_label_str: str,
    misnumbered_as: Optional[str] = None,
    num_pages: int = 1,
    page_numbers: Optional[List[int]] = None,
) -> str:
    label_note = (
        f"Note: the Global Page-Mapper found this answer written under label `{misnumbered_as}` on the script."
        if misnumbered_as
        else f"Target Question ID: `{question_no}`."
    )
    multi_page_note = ""
    if num_pages >= 2:
        pg_list = ", ".join(f"Page {pn}" for pn in (page_numbers or [])) or f"{num_pages} attached pages"
        multi_page_note = (
            f"\nCRITICAL MULTI-PAGE INSTRUCTION: You are given {num_pages} pages ({pg_list}). "
            "Transcribe ALL handwritten text, code, tables, and diagrams top-to-bottom across EVERY attached page "
            "in sequence — DO NOT stop after Image 1 (specifically extract remaining sub-parts like (iv), (v) "
            "and concluding comparison paragraphs on later pages)."
        )
    return f"""You are inspecting upright exam script pages ({page_label_str}) for **{subject} — Question {question_no}**.
{label_note}{multi_page_note}

TASK: Perform a thorough **VISUAL + TEXTUAL** blind inspection across ALL attached pages BEFORE seeing any marking scheme.

ANTI-HALLUCINATION & BOUNDARY EXTRACTION RULES:
1. STRICT QUESTION BOUNDARY SCOPING (IGNORE ADJACENT FACING-PAGE MARGIN SLIVERS!): Extract ONLY content belonging to Question {question_no} from the main ruled page body.
   - BAN LAZY ABORTS: If ANY legible handwritten content exists in the main ruled body of the attached page(s), you MUST transcribe it verbatim and set `"found_relevant_work": true`. NEVER return an empty transcript just because a cursive label looks like `16`/`6)` instead of `1b)`, or `40` instead of `4a`, or because a narrow sliver of the facing page (`| Q2a)` or `| Q4a)`) peeks outside the far-right dotted/red margin line! Ignore anything strictly beyond the right dotted cut line and transcribe ALL main-body handwriting verbatim.
   - Preserve Question {question_no}'s own handwritten header verbatim at the start of `ocr_text_transcript` (e.g., `1b)` or `2c)`).
   - If the TOP of a page contains trailing lines/tables/conclusions from a PREVIOUS question BEFORE Question {question_no}'s header starts, place that prior trailing text in `"leading_prior_text"` (do NOT mix it into `ocr_text_transcript` — or if uncertain, include `{question_no})` verbatim where {question_no} starts so Python can split at `{question_no})`).
   - SHARED / 2-PAGE SPREAD SCANS: If two full main questions share the main body of a page (e.g., `4a(ii)` on top and `2b)` at the bottom, or two halves separated inside the writing area), extract ONLY content belonging to Q{question_no} (`STOP IMMEDIATELY` before the next main question inside the body; when reading Q{question_no} as the second question on a shared page, start at `{question_no})`).
2. STRICT GROUNDING & CROSS-PAGE CONTINUATIONS: Transcribe ONLY what is physically written or drawn for Q{question_no} across ALL attached pages in order as ONE unified answer (including inner sub-parts like `a), b)` or `(i)-(v)` and concluding comparison paragraphs on later pages). NEVER autocomplete missing pandas outputs, missing calculations, un-drawn distribution curves, or textbook examples not physically written by the student.
3. PYTHON / PANDAS CODE: Transcribe handwritten Python/pandas statements verbatim, preserving exact function names and arguments (`groupby(['Type', 'Fuel'])`, `groupby(['Type'])`, `.mean()`, `.transform(...)`, `.corr(...)`, `df.agg(...)`, `pd.crosstab(...)`, `pd.pivot_table(..., aggfunc=...)`).
4. TABLES, STATS & DATAFRAMES: Read comparison tables, sorted number lists, quartiles/IQR bounds, DataFrame outputs, crosstab counts, and pivot tables row-by-row and column-by-column. Preserve student calculations verbatim even if arithmetic contains errors.
5. MIXED TEXT + DIAGRAMS / CURVES (EXTRACT BOTH!): When a page contains diagrams or distribution curves alongside handwritten prose, definitions, or bullets above, between, or below the drawings (e.g., Kurtosis types & Class A/B scenarios plus overlaid curves), you MUST transcribe **ALL handwritten prose/bullet points above, between, and below the diagrams first** into `ocr_text_transcript`, AND separately list every drawn curve/peak/tail/annotation in `visible_diagram_elements`. NEVER return ONLY `[Block Diagram]` or `visible_diagram_elements` with an empty `ocr_text_transcript` when handwritten text exists on the page! NEVER assume a curve or label exists unless physically drawn.
6. ANTI-TAMPERING BOTTOM SLASHES & CROSSED-OUT WORK: IMPORTANT: Students frequently draw a diagonal line or 'X' across the EMPTY lower half of a page after finishing an answer. Do NOT treat a page as crossed-out or unreadable if there is legible handwritten text above or beside the diagonal line—transcribe all legible handwritten text verbatim and set `"found_relevant_work": true`. Only ignore individual text lines/tables specifically struck through by horizontal/cross-out strokes right over those words; ignore red teacher ink/marks and right-margin scratchwork outside the dotted cut line. Record any illegible strokes or OCR/visual disagreements in `ocr_visual_disagreements`.

Return ONLY STRICT JSON:
{{
  "found_relevant_work": true,
  "pages_covered": {list(page_numbers) if page_numbers else []},
  "leading_prior_text": "<verbatim text/conclusion at the TOP of the first page BEFORE Q{question_no} header begins, else empty string>",
  "visible_diagram_elements": ["<exact block boxes/arrows seen if a diagram is drawn, else []>"],
  "ocr_text_transcript": "<verbatim prose, justifications, scenario classifications, and analytical explanations across ALL attached pages>",
  "python_pandas_code": "<verbatim pandas/Python snippets written by student>",
  "visual_tables": "<row-by-row handwritten classification tables, sample data tables, and output DataFrames incl. NaN positions>",
  "final_answers": "<computed counts, means/medians/ratios, bin differences, differing income values, classifications>",
  "crossed_out_ignored": "<brief note of struck-through sections ignored, or empty string>",
  "ocr_visual_disagreements": [],
  "readability_confidence": 0.90
}}"""


def _build_dev_judge_prompt(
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

    diag_elems = blind_extract.get("visible_diagram_elements") or []
    transcript_sections = [
        f"PROSE / ANALYSIS:\n{blind_extract.get('ocr_text_transcript') or '(none)'}",
        f"PYTHON / PANDAS CODE:\n{blind_extract.get('python_pandas_code') or '(none)'}",
        f"VISIBLE DIAGRAM ELEMENTS:\n{diag_elems if diag_elems else '(none reported)'}",
        f"VISUAL TABLES / DATAFRAMES:\n{blind_extract.get('visual_tables') or '(none)'}",
        f"FINAL ANSWERS / CALCULATIONS:\n{blind_extract.get('final_answers') or '(none)'}",
    ]
    if blind_extract.get("ocr_visual_disagreements"):
        transcript_sections.append(f"OCR/VISUAL DISAGREEMENTS:\n{blind_extract['ocr_visual_disagreements']}")

    blind_text_block = "\n\n".join(transcript_sections)

    return f"""You are a strict, fair university examiner evaluating **{subject} — Question {question_no}** ({topic}, Max Marks: {max_marks}) in a **TEXT-ONLY PASS** from Stage 2's isolated blind transcript.
Mapped Pages: {page_label_str} | Mapping Confidence: {mapping_entry.get('mapping_confidence', 0.9)} | Mapping Evidence: {mapping_entry.get('evidence', '')}

SOURCE HIERARCHY, CONTRADICTION CHECK & ANTI-HALLUCINATION RULES:
1. **Official Marking Scheme (Single Source of Truth)**: Follow the benchmark solution and atomic rubric weights below. Never infer expected answers from the student's transcript or modify rubric weights. Set `"scheme_ambiguous": true` only if a rubric item itself is unclear.
2. **STRICT CONTRADICTION CHECK (CRITICAL ZERO RULE)**: Before awarding ANY mark for a criterion, verify whether the student's actual claim directly contradicts the core concept required by the rubric:
   - If the student writes the OPPOSITE / wrong classification or conclusion (e.g., classifying Class B as `"Mesokurtic"` instead of `"Platykurtic"`, `"Positive"` instead of `"Negative"` skew, claiming `"Correlation proves Causation"` or that `"energy drinks directly increase exercise"` when the rubric requires refuting causation, calling `"Multivariate"` `"Univariate"`, or swapping Grouped vs Stacked recommendation), you **MUST set `"contradiction_detected": true` and `"score_fraction": 0.0` (0 marks)** for that criterion EVEN IF related keywords appear in the same paragraph!
3. **Exact Student Evidence Only**: Quote verbatim evidence from Step A's Stage 2 extract ONLY. NEVER credit un-written DataFrame/crosstab/pivot output tables, un-drawn skewness/kurtosis curves, missing outlier calculations, or missing code. If no evidence exists, write `"No supporting student evidence found"` and award `0.0` marks.
4. **Valid Pandas, Multi-Statement & Partial-Credit Equivalences (DEV Fairness Rules)**:
   - Accept **multi-statement equivalent pandas code** (e.g., computing `df.groupby(['Type', 'Fuel'])['Distance_Travelled'].mean()`, `df.groupby(['Type', 'Fuel'])['Fuel_Consumed'].mean()`, and `df.groupby(['Type', 'Fuel'])['Maintenance_Cost'].mean()` across separate lines instead of chaining all 3 columns in one bracket) for **full credit (`score_fraction: 1.0`)**. When DataFrame creation + multiple column `.groupby(...).mean()` lines are present with a minor bracket/column omission (e.g. grouping one line by `['Type']` instead of `['Type', 'Fuel']`), award proportional **partial credit (`score_fraction: 0.50`–`0.75`)** instead of `0.0`!
   - Also accept valid single/chained equivalences (`df['Distance_Travelled'] * 1.15` ≡ `df['Distance_Travelled'].transform(lambda x: x + x * 0.15)`; `df.assign(...)` / `np.corrcoef(...)` ≡ `df['Distance_Travelled'].corr(df['Fuel_Consumed'])`; `df.groupby('Employee_Category')['Working_Hours'].agg(...)` or `unstack()` ≡ `pd.pivot_table(...)`; separate `.agg(['mean', ...])` ≡ `df.agg(aggregation_dict)`).
   - **Proportional Multi-Part Output Scoring & `±1` Digit OCR Tolerance**: When a single rubric criterion bundles multiple outputs (e.g. `P_3b_output_values`: (a) group averages + (b) `+15%` transformed distances + (c) correlation coefficient), score **proportionally** by how many sub-components are present rather than all-or-nothing `0`: if at least 50% of expected outputs are present and accurate (e.g. group averages and `+15%` distances match even if correlation output is missing), award at least **`score_fraction: 0.50` (`1.0/2.0M`)**. Furthermore, when the underlying code/formula is valid and the majority of table values match (`295`, `29.5`, `195`, `135`, `1650`, `287.5`, `207`, `172.5`, `322`, `241.5`, `402.5`), treat isolated single-digit handwriting OCR slips (`3425` read as `3125`, or `1750` as `750`) as valid rather than penalizing the entire table.
   - For `P_3b_interpretation_strategy`, award partial credit (`0.50–0.75`) when valid vehicle performance comparisons are stated clearly even if management recommendations are brief or omitted.
   - For `1b` ("write any five" aesthetic properties) and `2b` (confounding variables), accept any 5 valid aesthetic mappings (e.g. Hue/Color saturation alongside Position, Colour, Size, Shape, Line Width, Line Type, Transparency/Opacity) and any sound confounding variables (workout intensity, fitness goals, age, diet).
   - For `4a(i)`, verify sorted order, quartiles (`Q1=118, Q2=132, Q3=145, IQR=27, Range=140`), and IQR fences (`77.5` to `185.5`, outlier `248`); award partial credit for correct method if one arithmetic slip occurs without double-deducting.
   - Retain methodology/code marks when a criterion combines code + output proportional split without double-deducting one small slip.

=== STAGE 2 ISOLATED STUDENT TRANSCRIPT ===
{blind_text_block}
=== END STUDENT TRANSCRIPT ===

OFFICIAL MARKING SCHEME REFERENCE:
{benchmark}

ATOMIC RUBRIC CRITERIA (Total Max Marks = {max_marks}):
{json.dumps(predicates, indent=2)}

Return ONLY STRICT CONCISE JSON:
{{
  "diagram_visually_inspected": true,
  "scheme_ambiguous": false,
  "predicates": [
    {{
      "predicate_id": "...",
      "score_fraction": 0.75,
      "passed": true,
      "contradiction_detected": false,
      "evidence_confidence": 0.85,
      "evidence": "<verbatim quote / code / table cells from Stage 2 extract, or 'No supporting student evidence found'>",
      "deduction_explanation": "<specific contradiction, missing element, or error if score_fraction < 1.0, else empty string>",
      "review_reason": "<short note if uncertain/ambiguous, else empty string>"
    }}
  ],
  "reasoning": "<concise 1-2 sentence evidence-backed examiner summary of marks and deductions>"
}}"""


def _split_leading_question_bleed(question_no: str, blind_data: Dict[str, Any]) -> str:
    """
    Separates any trailing prior-question text appearing at the top of a shared page
    before `{question_no}`'s own header (`1b)`, `2a)`, etc.).
    Returns the stripped prior-question carryover text (if any) and mutates `blind_data`
    in place so `ocr_text_transcript` starts cleanly at `{question_no}`.
    """
    lead_chunks: List[str] = []
    explicit_lead = str(blind_data.get("leading_prior_text") or "").strip()
    if explicit_lead:
        lead_chunks.append(explicit_lead)
        blind_data["leading_prior_text"] = ""

    ocr_txt = str(blind_data.get("ocr_text_transcript") or "").strip()
    m_q = re.match(r"^(\d+)([a-z]+)$", str(question_no or "").strip().lower())
    if ocr_txt and m_q:
        num, sub = m_q.group(1), m_q.group(2)
        hdr_re = re.compile(
            rf"(?im)(?:^|\n)\s*(?:Q\.?\s*)?{re.escape(num)}\s*[\).:\-\s]*{re.escape(sub)}\s*[\).:\]]"
        )
        m = hdr_re.search(ocr_txt)
        if m and m.start() > 0:
            prefix = ocr_txt[: m.start()].strip()
            # Avoid splitting mere section banners like "PART-B"
            if len(prefix) >= 12 and not re.fullmatch(r"(?i)(?:part|section)\s*[-:]?\s*[a-c]", prefix):
                lead_chunks.append(prefix)
                blind_data["ocr_text_transcript"] = ocr_txt[m.start() :].lstrip("\n").strip()

    return "\n\n".join(lead_chunks).strip()


def split_and_merge_leading_bleed(
    extracts_by_q: Dict[str, Dict[str, Any]],
    question_order: List[str],
) -> Dict[str, Dict[str, Any]]:
    """
    Between Stage 2 OCR and Stage 3 Grading (0 API calls):
    For each question in canonical order (`1a -> 1b -> 2a -> ...`), splits any
    leading prior-question carryover text before `{q_no})` and appends it onto
    the immediately preceding attempted question's transcript.
    """
    prev_q: Optional[str] = None
    for q_no in question_order:
        bundle = extracts_by_q.get(q_no)
        if not bundle:
            continue
        if bundle.get("early_result") is not None:
            continue
        blind_data = bundle.get("blind_data") or {}
        carryover = _split_leading_question_bleed(q_no, blind_data)
        if carryover and prev_q and prev_q in extracts_by_q:
            prev_bundle = extracts_by_q[prev_q]
            if prev_bundle.get("early_result") is None:
                prev_bd = prev_bundle.setdefault("blind_data", {})
                first_pn = (bundle.get("used_page_nums") or ["?"])[0]
                prev_txt = str(prev_bd.get("ocr_text_transcript") or "").strip()
                addition = f"[Continuation from Page {first_pn}]\n{carryover}"
                prev_bd["ocr_text_transcript"] = f"{prev_txt}\n\n{addition}".strip() if prev_txt else addition
        prev_q = q_no
    return extracts_by_q


def extract_dev_question_blind(
    question_no: str,
    subject: str,
    max_marks: float,
    original_marks: float,
    rubric_def: Dict[str, Any],
    mapping_entry: Optional[Dict[str, Any]] = None,
    page_image_paths: Optional[List[str]] = None,
    page_numbers: Optional[List[int]] = None,
) -> Dict[str, Any]:
    """Runs Stage 2 Isolated Blind Read for one DEV question without seeing any rubric keys."""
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

    if not paired:
        # Guard empty-map fallback: ONLY flag requires_human_review if Layer 1 Cover Sheet recorded marks > 0.
        if float(original_marks) > 0.0:
            reason = mapping_ev or (
                f"Question {question_no} could not be mapped cleanly across the booklet "
                f"(Teacher awarded {original_marks}M) — requires human verification rather than automatic zero."
            )
            early = QuestionResult(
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
                compiler_diagnostics={"syntax_valid": False, "mode": "dev_mapping_uncertain"},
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
        else:
            early = build_blank_question_result(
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
        return {"question_no": question_no, "early_result": early}

    reader_model = DEV_MODEL_TIERS["reader"]
    paired = paired[:5]
    used_page_nums = [pn for pn, _ in paired]
    raw_imgs = [p for _, p in paired]
    is_diagram_q = str(rubric_def.get("eval_mode") or rubric_def.get("type") or "").lower() == "diagram"
    active_meter = get_active_meter()
    page_label_str = ", ".join(f"Page {pn} ({Path(p).name})" for pn, p in paired)
    page_file_names = [Path(p).name for p in raw_imgs]

    def _has_payload(d: Dict[str, Any]) -> bool:
        return any(
            bool(str(d.get(k) or "").strip())
            for k in ("ocr_text_transcript", "python_pandas_code", "visual_tables", "final_answers")
        ) or any(bool(str(x).strip()) for x in (d.get("visible_diagram_elements") or []))

    def _diagram_only_missing_prose(d: Dict[str, Any]) -> bool:
        has_diag = any(bool(str(x).strip()) for x in (d.get("visible_diagram_elements") or []))
        has_prose = bool(str(d.get("ocr_text_transcript") or "").strip()) or bool(str(d.get("python_pandas_code") or "").strip())
        return has_diag and not has_prose

    def _transcribe_single_page(pn: int, img_path: str) -> tuple[int, Dict[str, Any]]:
        """Synchronous blind read for one page; called in ThreadPoolExecutor via submit_with_context."""
        single_label = f"Page {pn} ({Path(img_path).name})"
        ocr_detail = (
            active_meter.recommended_image_detail(is_diagram=is_diagram_q, num_images=1, model=reader_model)
            if active_meter is not None
            else "high"
        )
        img_blocks = build_image_blocks(
            [img_path],
            detail=ocr_detail,
            max_images=1,
            max_side=DEV_MAX_IMAGE_LONG_SIDE,
            max_short=DEV_MAX_IMAGE_SHORT_SIDE,
        )
        blind_prompt = _build_dev_blind_prompt(
            question_no=question_no,
            subject=subject,
            page_label_str=single_label,
            misnumbered_as=misnumbered_as,
            num_pages=1,
            page_numbers=[pn],
        )
        p_data: Dict[str, Any] = {}
        try:
            resp_a = metered_chat_completion(
                model=reader_model,
                messages=[{"role": "user", "content": [{"type": "text", "text": blind_prompt}] + img_blocks}],
                stage="dev_blind_read",
                question=question_no,
                response_format={"type": "json_object"},
                max_tokens=1500,
                temperature=0.0,
            )
            p_data = parse_json_safely(resp_a.choices[0].message.content or "") or {}
        except BudgetExceededError:
            raise
        except Exception as e:
            print(f"[DEVGrader] Step A error on Q{question_no} page {pn}: {e}")

        if not _has_payload(p_data) or _diagram_only_missing_prose(p_data):
            can_retry = True
            if active_meter is not None:
                cur_cost = float(active_meter.get_script_cost_summary().get("cost_usd", 0.0))
                if cur_cost >= float(getattr(active_meter, "soft_ceiling_usd", 0.14)):
                    can_retry = False
            if can_retry:
                retry_prompt = (
                    f"DIRECT VERBATIM HANDWRITING OCR — {subject} Question {question_no} ({single_label}).\n"
                    "Transcribe ALL handwritten prose, definitions, bullets, examples, equations, Python/pandas code, "
                    "tables, and conclusions written ABOVE, BETWEEN, and BELOW any diagrams/curves in the MAIN writing area verbatim into `ocr_text_transcript`, AND preserve diagram elements in `visible_diagram_elements`.\n"
                    "CRITICAL: Never return only a diagram summary when handwritten text paragraphs exist above or below the drawing! "
                    "Messy headers like `b)` vs `6)` or narrow slivers peeking outside the far-right dotted margin edge MUST NOT cause an empty output.\n"
                    "Return ONLY JSON with keys: `found_relevant_work` (true), `pages_covered`, `leading_prior_text`, "
                    "`visible_diagram_elements`, `ocr_text_transcript`, `python_pandas_code`, `visual_tables`, `final_answers`, "
                    "`crossed_out_ignored`, `ocr_visual_disagreements`, `readability_confidence`."
                )
                try:
                    resp_retry = metered_chat_completion(
                        model=reader_model,
                        messages=[{"role": "user", "content": [{"type": "text", "text": retry_prompt}] + img_blocks}],
                        stage="dev_blind_retry",
                        question=question_no,
                        response_format={"type": "json_object"},
                        max_tokens=1500,
                        temperature=0.0,
                    )
                    retry_data = parse_json_safely(resp_retry.choices[0].message.content or "") or {}
                    if _has_payload(retry_data):
                        prev_diag = p_data.get("visible_diagram_elements") if isinstance(p_data.get("visible_diagram_elements"), list) else []
                        new_diag = retry_data.get("visible_diagram_elements") if isinstance(retry_data.get("visible_diagram_elements"), list) else []
                        if prev_diag and not new_diag:
                            retry_data["visible_diagram_elements"] = prev_diag
                        p_data = retry_data
                except BudgetExceededError:
                    raise
                except Exception as e_r:
                    print(f"[DEVGrader] Blind retry error on Q{question_no} page {pn}: {e_r}")

        return pn, p_data

    # Parallel blind reads via ThreadPoolExecutor + submit_with_context (preserves RunMeter/scope)
    max_workers = min(3, len(paired))
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = [submit_with_context(pool, _transcribe_single_page, pn, p) for pn, p in paired]
        per_page_results = [f.result() for f in futs]

    # Stitch per-page verbatim extracts in exact canonical page order before bleed split & Stage 3 judge
    per_page_results.sort(key=lambda item: item[0])
    if len(per_page_results) == 1:
        blind_data = dict(per_page_results[0][1] or {})
        blind_data.setdefault("pages_covered", [per_page_results[0][0]])
    else:
        blind_data = {
            "found_relevant_work": False,
            "pages_covered": [],
            "leading_prior_text": "",
            "visible_diagram_elements": [],
            "ocr_text_transcript": "",
            "python_pandas_code": "",
            "visual_tables": "",
            "final_answers": "",
            "crossed_out_ignored": "",
            "ocr_visual_disagreements": [],
            "readability_confidence": 0.90,
        }
        txt_buckets: Dict[str, List[str]] = {
            "ocr_text_transcript": [],
            "python_pandas_code": [],
            "visual_tables": [],
            "final_answers": [],
            "crossed_out_ignored": [],
        }
        conf_vals: List[float] = []
        any_found = False
        for idx, (pn, pd_item) in enumerate(per_page_results):
            if not isinstance(pd_item, dict):
                continue
            if pd_item.get("found_relevant_work"):
                any_found = True
            if idx == 0:
                lead = str(pd_item.get("leading_prior_text") or "").strip()
                if lead:
                    blind_data["leading_prior_text"] = lead
            if _has_payload(pd_item):
                blind_data["pages_covered"].append(pn)
            for tk in txt_buckets:
                val = str(pd_item.get(tk) or "").strip()
                if val:
                    if tk == "crossed_out_ignored":
                        txt_buckets[tk].append(f"Page {pn}: {val}")
                    else:
                        txt_buckets[tk].append(f"[Page {pn}]\n{val}" if idx > 0 or len(per_page_results) > 1 else val)
            for lk in ("visible_diagram_elements", "ocr_visual_disagreements"):
                items = pd_item.get(lk)
                if isinstance(items, list):
                    for x in items:
                        if str(x).strip() and x not in blind_data[lk]:
                            blind_data[lk].append(x)
            try:
                c_val = float(pd_item.get("readability_confidence", 0.0))
                if c_val > 0.0:
                    conf_vals.append(c_val)
            except (TypeError, ValueError):
                pass
        blind_data["found_relevant_work"] = any_found or bool(blind_data["pages_covered"])
        if not blind_data["pages_covered"]:
            blind_data["pages_covered"] = used_page_nums
        for tk, vals in txt_buckets.items():
            blind_data[tk] = "\n\n".join(vals).strip()
        if conf_vals:
            blind_data["readability_confidence"] = round(min(conf_vals), 2)

    return {
        "question_no": question_no,
        "subject": subject,
        "max_marks": max_marks,
        "original_marks": original_marks,
        "rubric_def": rubric_def,
        "mapping_entry": mapping_entry,
        "used_page_nums": used_page_nums,
        "page_file_names": page_file_names,
        "page_label_str": page_label_str,
        "blind_data": blind_data,
        "early_result": None,
    }


def grade_dev_question_from_extract(
    bundle: Dict[str, Any],
    mark_gap_threshold: float = 1.5,
) -> QuestionResult:
    """Runs Stage 3 Text-Only Scheme Judge on a Stage 2 blind extract bundle."""
    if bundle.get("early_result") is not None:
        return bundle["early_result"]

    question_no = str(bundle["question_no"])
    subject = str(bundle["subject"])
    max_marks = float(bundle["max_marks"])
    original_marks = float(bundle["original_marks"])
    rubric_def = bundle["rubric_def"]
    mapping_entry = bundle["mapping_entry"] or {}
    used_page_nums = bundle["used_page_nums"]
    page_file_names = bundle["page_file_names"]
    page_label_str = bundle["page_label_str"]
    blind_data = bundle.get("blind_data") or {}

    predicates = rubric_def.get("predicates", [])
    topic = str(rubric_def.get("topic") or "")
    benchmark = str(rubric_def.get("correct_model_answer") or "")
    mapping_conf = float(mapping_entry.get("mapping_confidence", 0.9))
    mapping_ev = str(mapping_entry.get("evidence") or "")
    misnumbered_as = mapping_entry.get("misnumbered_as")
    judge_model = DEV_MODEL_TIERS["judge"]

    ocr_txt = str(blind_data.get("ocr_text_transcript") or "").strip()
    code_txt = str(blind_data.get("python_pandas_code") or "").strip()
    diag_elems = ", ".join(str(x) for x in (blind_data.get("visible_diagram_elements") or []) if str(x).strip())
    table_txt = str(blind_data.get("visual_tables") or "").strip()
    final_txt = str(blind_data.get("final_answers") or "").strip()
    disagreements = blind_data.get("ocr_visual_disagreements") or []
    if not isinstance(disagreements, list):
        disagreements = [str(disagreements)]

    try:
        readability_conf = max(0.0, min(1.0, float(blind_data.get("readability_confidence", 0.88))))
    except (TypeError, ValueError):
        readability_conf = 0.75

    has_any_extract = any(bool(s) for s in (ocr_txt, code_txt, diag_elems, table_txt, final_txt))
    if not has_any_extract and blind_data.get("found_relevant_work") is False:
        if float(original_marks) <= 0.0:
            return build_blank_question_result(
                question_no,
                subject,
                max_marks,
                original_marks,
                rubric_def,
                evaluation_stage="not_attempted",
                transcribed_answer="Not Attempted (0 marks on Cover Sheet and no answer work on mapped pages).",
                justification=f"Not Attempted: Question {question_no} has 0 Cover Sheet marks and no work found (0.0 marks).",
                verification_status="not_attempted",
            )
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
            compiler_diagnostics={"syntax_valid": False, "mode": "dev_requires_human_review", "pages": page_label_str},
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

    # ── Step B: Official Marking Scheme Judge (Strict Text-Only Pass) ─────────
    judge_prompt = _build_dev_judge_prompt(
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
            messages=[{"role": "user", "content": judge_prompt}],
            stage="dev_scheme_judge",
            question=question_no,
            response_format={"type": "json_object"},
            max_tokens=750,
            temperature=0.0,
        )
        judge_data = parse_json_safely(resp_b.choices[0].message.content or "") or {}
    except BudgetExceededError:
        raise
    except Exception as e:
        print(f"[DEVGrader] Step B error on Q{question_no}: {e}")

    pred_map = {
        item.get("predicate_id"): item
        for item in judge_data.get("predicates", [])
        if isinstance(item, dict) and item.get("predicate_id")
    }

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
        contradiction = bool(item.get("contradiction_detected"))

        if contradiction:
            frac = 0.0
            if not ded_expl:
                ded_expl = "Contradiction detected against core rubric concept (0 marks awarded)."
        elif frac > 0.0 and not ev:
            ev = "Extracted content present (verify exact span)."
            ev_conf = min(ev_conf, 0.70)

        earned = 0.0 if contradiction else min(w, round_half_mark(w * frac))
        passed = False if contradiction else (frac >= 0.55 or earned >= (w * 0.55))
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
    if diag_elems:
        transcript_parts.append(f"[Block Diagram]\n{diag_elems}")
    if code_txt:
        transcript_parts.append(f"[Python / Pandas Code]\n{code_txt}")
    if table_txt:
        transcript_parts.append(f"[Tables / DataFrame Outputs]\n{table_txt}")
    if final_txt:
        transcript_parts.append(f"[Final Answers]\n{final_txt}")
    full_transcript = "\n\n".join(transcript_parts) or f"[Evaluated visually on {page_label_str}]"

    reasoning = str(judge_data.get("reasoning") or "").strip() or (
        f"Evaluated Q{question_no} ({topic}) across {page_label_str} against official DEV marking scheme."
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
            "mode": "dev_multimodal_scheme",
            "pages": page_label_str,
            "diagram_visually_inspected": bool(judge_data.get("diagram_visually_inspected", True)),
            "readability_confidence": round(readability_conf, 2),
            "ocr_visual_disagreements": disagreements,
            "scheme_ambiguous": bool(judge_data.get("scheme_ambiguous", False)),
        },
        evaluation_stage="dev_multimodal_evaluated",
        discrepancy_score=round(gap, 2),
        correct_model_answer=benchmark,
        verification_status="dev_evaluated",
        reasoning=reasoning,
        needs_review=needs_review,
        review_reasons=review_reasons or None,
        page_numbers=used_page_nums,
        page_files=page_file_names,
        mapping_confidence=round(mapping_conf, 2),
        mapping_evidence=mapping_ev,
        deductions_summary=ded_summary,
    )


def grade_dev_question(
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
    """Evaluates one DEV question via Stage 2 Blind Read -> Bleed Strip -> Stage 3 Scheme Judge."""
    bundle = extract_dev_question_blind(
        question_no=question_no,
        subject=subject,
        max_marks=max_marks,
        original_marks=original_marks,
        rubric_def=rubric_def,
        mapping_entry=mapping_entry,
        page_image_paths=page_image_paths,
        page_numbers=page_numbers,
    )
    if bundle.get("early_result") is None and bundle.get("blind_data"):
        _split_leading_question_bleed(question_no, bundle["blind_data"])
    return grade_dev_question_from_extract(bundle, mark_gap_threshold=mark_gap_threshold)
