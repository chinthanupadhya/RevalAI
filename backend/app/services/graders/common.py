# backend/app/services/graders/common.py
"""
Shared utilities for RevalAI v2 Layer 3 specialist graders.
"""

import os
import re
import json
import base64
from pathlib import Path
from typing import Dict, Any, List, Optional
from rapidfuzz import fuzz

from backend.app.config import MARK_GAP_THRESHOLD, OCR_CONFIDENCE_THRESHOLD, MODEL_TIERS, MAX_SECOND_CHANCE_CROPS_PER_SCRIPT
from backend.app.schemas.submission import QuestionResult, HighlightedMatch, HighlightedGap
from backend.app.services.llm_client import (
    metered_chat_completion,
    BudgetExceededError,
    try_reserve_second_chance_crop,
)
from backend.app.services.synonyms import apply_diagram_synonym_rules, resolve_abbreviations_from_text


_CONTRADICTION_RE = re.compile(
    r"\b(missing|not clearly|unclear|does not|do not|no mention|absent|lacks)\b",
    re.IGNORECASE,
)


def round_half_mark(val: float) -> float:
    """Rounds marks to the nearest 0.5 increment (eliminates 0.38 / 1.88)."""
    return round(val * 2.0) / 2.0


_GENERIC_QHEADER_RE = re.compile(
    r"(?im)(?:^|\n)\s*\[(?:Q\.?\s*)?([1-6])\s*[\).:\-\s]*([a-d])\s*[\).:\]]"
    r"|(?:^|\n)\s*(?:Q\.?\s*)?([1-6])\s*[\).:\-\s]*([a-d])\s*[\).:\]]"
)


def _qheader_regex(qno: str) -> Optional[re.Pattern]:
    m = re.match(r"^(\d+)([a-d])$", str(qno or "").strip().lower())
    if not m:
        return None
    num, sub = m.group(1), m.group(2)
    return re.compile(
        rf"(?im)(?:^|\n)\s*\[?\s*(?:Q\.?\s*)?{re.escape(num)}\s*[\).:\-\s]*{re.escape(sub)}\s*[\).:\]]"
    )


def trim_transcript_to_question(transcript: str, question_no: str) -> str:
    """Deterministically trim a blind-read transcript to `question_no`'s segment.

    Shared pages (e.g. 1a + 1b on one sheet) make per-question blind reads prone
    to (a) leading bleed — a previous question's tail before this question's
    header — and (b) trailing spillover — the next question's content after this
    question's header. This splits the transcript at handwritten question-header
    anchors (``1a)``, ``[1b]``, ``Q2a.`` ...) and keeps only ``[own header, next
    main-question header)``. Conservative: if no own-header anchor is found the
    transcript is returned unchanged (never destroys captured content).
    """
    if not transcript or not str(transcript).strip():
        return transcript
    target_re = _qheader_regex(question_no)
    if target_re is None:
        return transcript
    m_target = target_re.search(transcript)
    if not m_target:
        return transcript
    start = m_target.start()
    if start > 0 and transcript[start] == "\n":
        start += 1
    end = len(transcript)
    target_norm = str(question_no).strip().lower()
    for m in _GENERIC_QHEADER_RE.finditer(transcript):
        found = f"{m.group(1) or m.group(3)}{(m.group(2) or m.group(4) or '').lower()}"
        if found == target_norm:
            continue
        if m.start() > start:
            # Skip partial overlap with the target's own header match.
            if m.start() < m_target.end():
                continue
            end = m.start()
            break
    segment = transcript[start:end].strip()
    return segment or transcript


def verify_item_evidence(
    item: Dict[str, Any],
    blind_text: str = "",
    is_text_item: bool = False,
    skip_contradiction: bool = False,
) -> Dict[str, Any]:
    """
    Code-level contradiction verification:
      If full marks (or passed) AND reason/evidence says 'missing'/'unclear'/'does not'
      (and item was NOT code-verified by synonyms/second-chance)
      -> reset contradictory marks to 0.0; otherwise allot scheme marks directly.
    """
    ev = str(item.get("evidence_text") or "")
    w = float(item.get("weight", 1.0))
    earned = float(item.get("earned_marks", 0.0))

    if skip_contradiction or "[Synonym Verified:" in ev or "[SecondChance Crop Verified" in ev:
        item["status"] = "verified"
        return item

    # Strip system tags like [Keyword Gate: ...], [Synonym ...], [SecondChance ...] before checking
    clean_ev = re.sub(r"\[(?:Keyword Gate|Synonym|Blind Read|SecondChance)[^\]]*\]", "", ev).strip()

    if (earned >= w * 0.95 or item.get("passed")) and _CONTRADICTION_RE.search(clean_ev):
        item["status"] = "contradiction"
        item["earned_marks"] = 0.0
        item["score_fraction"] = 0.0
        item["passed"] = False
        return item

    item["status"] = "verified"
    return item


def encode_image_b64(image_path: str) -> str:
    with open(image_path, "rb") as f:
        return base64.b64encode(f.read()).decode("utf-8")


def build_image_blocks(
    image_paths: Optional[List[str]],
    detail: str = "high",
    max_images: int = 3,
    max_side: int = 1024,
    max_short: int = 768,
) -> List[Dict[str, Any]]:
    import io
    from PIL import Image
    from backend.app.services.preprocessing import resize_to_2_tile_max

    blocks: List[Dict[str, Any]] = []
    if not image_paths:
        return blocks
    valid_paths = [p for p in image_paths[:max_images] if p and Path(p).exists()]
    total = len(valid_paths)
    for idx, img_p in enumerate(valid_paths, start=1):
        try:
            with Image.open(img_p) as im:
                rgb = im.convert("RGB")
                rgb = resize_to_2_tile_max(
                    rgb,
                    max_short=min(max_short, max_side) if max_side else max_short,
                    max_long=max_side or 1024,
                )
                buf = io.BytesIO()
                rgb.save(buf, format="JPEG", quality=88)
                b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
                mime = "image/jpeg"
            if total > 1:
                blocks.append({
                    "type": "text",
                    "text": f"[Attached Answer Image {idx} of {total}: {Path(img_p).name}]",
                })
            blocks.append({
                "type": "image_url",
                "image_url": {"url": f"data:{mime};base64,{b64}", "detail": detail},
            })
        except Exception:
            continue
    return blocks


def parse_json_safely(raw_text: Optional[str]) -> Optional[Dict[str, Any]]:
    if not raw_text:
        return None
    text = str(raw_text).strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        return json.loads(text)
    except Exception:
        s, e = text.find("{"), text.rfind("}")
        if s != -1 and e != -1 and e > s:
            try:
                return json.loads(text[s:e + 1])
            except Exception:
                pass
    return None


def needs_second_pass(earned_total: float, max_marks: float) -> bool:
    """
    Adaptive gray-zone gate for cost optimization:
    Only trigger Pass 2 when Pass 1 score lands in the uncertain 40%..80% band.
    """
    if max_marks <= 1.0:
        return False
    ratio = earned_total / max_marks if max_marks > 0 else 0.0
    return 0.40 <= ratio <= 0.80


def extract_fraction(item: Dict[str, Any]) -> float:
    if "score_fraction" in item and item["score_fraction"] is not None:
        try:
            return min(1.0, max(0.0, float(item["score_fraction"])))
        except (TypeError, ValueError):
            pass
    return 1.0 if bool(item.get("passed", False)) else 0.0


def build_blank_question_result(
    question_no: str,
    subject: str,
    max_marks: float,
    original_marks: float,
    rubric_def: Dict[str, Any],
    evaluation_stage: str = "blank_response_verified",
    transcribed_answer: str = "No answer submitted (Blank response).",
    justification: Optional[str] = None,
    verification_status: str = "blank_verified",
) -> QuestionResult:
    predicates = rubric_def.get("predicates", [])
    benchmark = rubric_def.get("correct_model_answer")
    gap_threshold = 0.5 if max_marks <= 1.0 else (1.0 if max_marks <= 2.0 else MARK_GAP_THRESHOLD)
    flag_val = "recheck_recommended" if original_marks >= gap_threshold else "no_recheck_needed"
    just_text = justification or (
        f"Question {question_no} was not attempted in this answer script (Blank response). 0.0 marks awarded."
    )
    return QuestionResult(
        question_no=question_no,
        subject=subject,
        max_marks=max_marks,
        original_marks=original_marks,
        suggested_marks=0.0,
        flag=flag_val,
        transcribed_answer=transcribed_answer,
        ocr_confidence=1.0,
        highlighted_matches=[],
        highlighted_gaps=[
            HighlightedGap(expected_concept=p.get("description", ""), status="missing_or_incorrect")
            for p in predicates
        ],
        justification=just_text,
        atomic_breakdown=[{
            "predicate_id": p["id"],
            "description": p["description"],
            "weight": float(p.get("weight", 1.0)),
            "earned_marks": 0.0,
            "score_fraction": 0.0,
            "passed": False,
            "confidence": 1.0,
            "evidence_text": "Not attempted / Unmapped.",
        } for p in predicates],
        compiler_diagnostics={"syntax_valid": True, "domain": "general", "summary": "No answer mapped to this question."},
        evaluation_stage=evaluation_stage,
        verification_status=verification_status,
        discrepancy_score=round(float(original_marks), 2),
        correct_model_answer=benchmark,
    )


def assemble_question_result(
    question_no: str,
    subject: str,
    max_marks: float,
    original_marks: float,
    transcribed_answer: str,
    ocr_confidence: float,
    rubric_def: Dict[str, Any],
    atomic_breakdown: List[Dict[str, Any]],
    total_suggested: float,
    evaluation_stage: str,
    discrepancy_score: float,
    reasoning: Optional[str] = None,
    verification_status: Optional[str] = None,
    arbitration_note: Optional[str] = None,
    summary_diag: str = "OOM conceptual verification.",
) -> QuestionResult:
    matches: List[HighlightedMatch] = []
    gaps: List[HighlightedGap] = []

    for item in atomic_breakdown:
        frac = float(item.get("score_fraction", 1.0 if item.get("passed") else 0.0))
        ev = str(item.get("evidence_text", "") or "")
        desc = str(item.get("description", ""))
        w = float(item.get("weight", 1.0))
        earned = float(item.get("earned_marks", round(w * frac, 2)))

        if frac >= 0.85:
            matches.append(HighlightedMatch(text_span=ev[:90], rubric_point=desc, status="correct"))
        elif frac > 0.0:
            matches.append(HighlightedMatch(text_span=ev[:90], rubric_point=desc, status="partial"))
            gaps.append(HighlightedGap(expected_concept=f"{desc} (partial: {earned}/{w}M)", status="partial_credit"))
        else:
            gaps.append(HighlightedGap(expected_concept=desc, status="missing_or_incorrect"))

    suggested_m = round_half_mark(min(max_marks, max(0.0, total_suggested)))
    gap = abs(suggested_m - original_marks)
    gap_threshold = 0.5 if max_marks <= 1.0 else (1.0 if max_marks <= 2.0 else MARK_GAP_THRESHOLD)

    review_reasons: List[str] = []
    needs_review = False

    if ocr_confidence < OCR_CONFIDENCE_THRESHOLD:
        flag = "low_ocr_confidence_review"
    elif gap >= gap_threshold:
        flag = "recheck_recommended"
    else:
        flag = "no_recheck_needed"

    just_base = (
        f"Evaluated {question_no}: suggested {suggested_m}/{max_marks} marks "
        f"(Teacher awarded {original_marks})."
    )
    if reasoning:
        just_base = f"{just_base} {reasoning}"

    return QuestionResult(
        question_no=question_no,
        subject=subject,
        max_marks=max_marks,
        original_marks=original_marks,
        suggested_marks=suggested_m,
        flag=flag,
        transcribed_answer=transcribed_answer,
        ocr_confidence=ocr_confidence,
        highlighted_matches=matches,
        highlighted_gaps=gaps,
        justification=just_base,
        atomic_breakdown=atomic_breakdown,
        compiler_diagnostics={"syntax_valid": True, "domain": "oom_uml_cie", "summary": summary_diag},
        evaluation_stage=evaluation_stage,
        discrepancy_score=round(discrepancy_score, 2),
        arbitration_note=arbitration_note,
        correct_model_answer=rubric_def.get("correct_model_answer"),
        verification_status=verification_status,
        reasoning=reasoning,
        needs_review=needs_review,
        review_reasons=review_reasons or None,
    )


def run_diagram_cascade(
    prompt_template: str,
    grader_label: str,
    transcript_prefix: str,
    default_reasoning: str,
    question_no: str,
    subject: str,
    max_marks: float,
    original_marks: float,
    rubric_def: Dict[str, Any],
    page_image_paths: Optional[List[str]] = None,
    use_return_bus: bool = False,
    pre_blind_data: Optional[Dict[str, Any]] = None,
    diagram_mode: Optional[str] = None,
    subject_id: str = "oom",
) -> QuestionResult:
    """
    Shared parameterized structured/diagram evaluation engine:
      1. Step A: Blind Extraction (or `pre_blind_data` in oracle mode)
      2. Step B: Pass 1 + optional gray-zone Pass 2
      3. Targeted second chance for lost-mark items (capped script-wide)
      4. SubjectAdapter post-checks (synonyms / strict no-graph guards), 0.5-mark rounding, contradiction checks
    """
    predicates = rubric_def.get("predicates", [])
    topic = rubric_def.get("topic", "")
    benchmark = rubric_def.get("correct_model_answer", "")
    imgs = [p for p in (page_image_paths or []) if p and Path(p).exists()]

    if not imgs and not pre_blind_data:
        return build_blank_question_result(question_no, subject, max_marks, original_marks, rubric_def)

    if pre_blind_data is not None:
        blind_data = pre_blind_data
    else:
        from backend.app.services.graders.blind_extractor import extract_blind_evidence
        resolved_mode = diagram_mode or ("state_machine" if use_return_bus else "uml_class_diagram")
        blind_data = extract_blind_evidence(resolved_mode, question_no, topic, imgs)
        if not blind_data.get("found", True) and not blind_data.get("observed_labels"):
            return build_blank_question_result(question_no, subject, max_marks, original_marks, rubric_def)

    obs_labels = [str(x) for x in blind_data.get("observed_labels", []) if x]
    for abbr_resolved in resolve_abbreviations_from_text(blind_data):
        if abbr_resolved not in obs_labels:
            obs_labels.append(abbr_resolved)
    blind_json = json.dumps(blind_data, indent=2)

    prompt = prompt_template.format(
        question_no=question_no,
        topic=topic,
        benchmark=benchmark,
        max_marks=max_marks,
        predicates_json=json.dumps(predicates, indent=2),
        blind_diagram_json=blind_json,
    )

    def _call_once(strict_pass: bool = False) -> Dict[str, Any]:
        pass_prompt = (
            "INDEPENDENT STRICT VERIFICATION PASS: Check every predicate skeptically against the blind extract; do not award credit for implied or unstated UML elements.\n\n"
            + prompt
            if strict_pass
            else prompt
        )
        resp = metered_chat_completion(
            model=MODEL_TIERS["judge"],
            messages=[{"role": "user", "content": pass_prompt}],
            stage="judge",
            question=question_no,
            response_format={"type": "json_object"},
            max_tokens=1200,
            temperature=0.2 if strict_pass else 0.0,
        )
        return parse_json_safely(resp.choices[0].message.content) or {}

    p1_data: Dict[str, Any] = {}
    try:
        p1_data = _call_once(strict_pass=False)
    except BudgetExceededError:
        raise
    except Exception as e:
        print(f"[{grader_label}] Pass 1 error on Q{question_no}: {e}")

    p1_map = {item.get("predicate_id"): item for item in p1_data.get("predicates", []) if item.get("predicate_id")}

    p1_total = sum(float(pred.get("weight", 1.0)) * extract_fraction(p1_map.get(pred["id"], {})) for pred in predicates)

    p2_map: Dict[str, Dict[str, Any]] = {}
    p2_data: Dict[str, Any] = {}
    eval_stage = "blind_single_pass"
    if needs_second_pass(p1_total, max_marks):
        eval_stage = "blind_dual_pass"
        try:
            p2_data = _call_once(strict_pass=True)
            p2_map = {item.get("predicate_id"): item for item in p2_data.get("predicates", []) if item.get("predicate_id")}
        except BudgetExceededError:
            raise
        except Exception as e:
            print(f"[{grader_label}] Pass 2 error on Q{question_no}: {e}")
            eval_stage = "blind_primary_only"

    atomic_breakdown: List[Dict[str, Any]] = []
    total_suggested = 0.0
    discrepancy_score = 0.0
    second_chance_used = 0

    for pred in predicates:
        pid = pred["id"]
        w = float(pred.get("weight", 1.0))
        d1 = p1_map.get(pid, {})
        d2 = p2_map.get(pid, d1)

        f1 = extract_fraction(d1)
        f2 = extract_fraction(d2)
        disagree = bool(p2_map) and abs(f1 - f2) > 0.25
        if disagree:
            discrepancy_score += round(w * abs(f1 - f2), 2)

        final_frac = round((f1 + f2) / 2.0, 2) if p2_map else round(f1, 2)
        ev = str(d1.get("evidence") or d2.get("evidence") or "Verified against blind diagram extract")

        # Targeted second chance on lost-mark items (capped script-wide via RunMeter)
        if (
            final_frac < 1.0
            and imgs
            and pre_blind_data is None
            and second_chance_used < 2
            and try_reserve_second_chance_crop(MAX_SECOND_CHANCE_CROPS_PER_SCRIPT)
        ):
            from backend.app.services.graders.second_chance import run_second_chance_item
            try:
                sc = run_second_chance_item(imgs, question_no, pred)
                second_chance_used += 1
                if sc and sc.get("verified"):
                    obs_labels.append(sc["crop_text"])
                    ev = f"{ev} [SecondChance Crop Verified: {sc['quote']}]"
                    if pid == "P_2b_do_activities" and "do/" in sc["crop_text"].lower():
                        blind_data.setdefault("do_and_entry_activities", []).append(sc["crop_text"])
                        final_frac = max(final_frac, 1.0)
            except BudgetExceededError:
                second_chance_used = MAX_SECOND_CHANCE_CROPS_PER_SCRIPT

        # Ground-truth guard + SubjectAdapter post-checks (synonyms / strict guards)
        boosted = False
        if pid == "P_2b_do_activities" and not blind_data.get("do_and_entry_activities") and final_frac < 0.6:
            final_frac = 0.0
            ev = f"{ev} [Blind Read Verified: no do/ or entry/ activities drawn inside states]"
        else:
            from backend.app.services.subjects import get_subject_adapter
            adapter = get_subject_adapter(subject_id)
            final_frac, ev, boosted = adapter.run_diagram_post_checks(
                pid, blind_data, obs_labels, final_frac, ev
            )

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
            "arbitrated": disagree,
        }
        verify_item_evidence(item_dict, blind_text=blind_json, is_text_item=False, skip_contradiction=boosted)
        total_suggested += float(item_dict["earned_marks"])
        atomic_breakdown.append(item_dict)

    reasoning = p2_data.get("reasoning") or p1_data.get("reasoning") or default_reasoning
    diagram_summary = str(blind_data.get("summary") or "").strip()
    acc_txt = str(blind_data.get("accompanying_text") or "").strip()
    page_names = ", ".join(Path(p).name for p in imgs)
    transcript = (
        f"[{transcript_prefix} on {page_names}]\n{diagram_summary}"
        if diagram_summary
        else f"[{transcript_prefix} blind evaluation on {page_names}]"
    )
    if acc_txt:
        transcript = f"{transcript}\n\n[Accompanying Notes]\n{acc_txt}"

    return assemble_question_result(
        question_no=question_no,
        subject=subject,
        max_marks=max_marks,
        original_marks=original_marks,
        transcribed_answer=transcript,
        ocr_confidence=0.96,
        rubric_def=rubric_def,
        atomic_breakdown=atomic_breakdown,
        total_suggested=total_suggested,
        evaluation_stage=eval_stage,
        discrepancy_score=discrepancy_score,
        reasoning=reasoning,
        verification_status="diagram_evaluated",
        summary_diag=f"v2 Blind {grader_label} on {page_names}.",
    )
