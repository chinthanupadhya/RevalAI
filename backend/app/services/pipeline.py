# backend/app/services/pipeline.py
"""
RevalAI v2 — 3-Layer Deterministic Cost-Optimized Pipeline
===========================================================
Layer 1: Front-Sheet Structured Grid OCR + Arithmetic Solver (Locked Teacher Marks)
Layer 2: Plain-Text Low-Detail Fingerprinter + Python Keyword Router (Zero JSON truncation)
Layer 3: Mode-Specific Specialist Graders (Theory / StateMachine / ClassDiagram)
         + Deterministic Synonym Normalization + Adaptive Gray-Zone Dual Pass

Zero-cost orientation: EXIF-only (skips 8-9 VLM orientation calls per booklet).
Zero-duplication OCR: Combined transcription & grading inside TheoryGrader.
"""

import os
import re
import io
import json
import base64
import concurrent.futures
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

from backend.app.config import (
    STORAGE_DIR,
    RUNS_DIR,
    RUBRICS_DIR,
    AUTO_PURGE_IMAGES,
    MARK_GAP_THRESHOLD,
    MODEL_TIERS,
    MAX_USD_PER_SCRIPT,
)
from backend.app.schemas.submission import SubmissionResultReport, QuestionResult
from backend.app.services.llm_client import (
    RunMeter,
    BudgetExceededError,
    metered_chat_completion,
    set_active_meter,
    reset_active_meter,
    set_call_scope,
    reset_call_scope,
    submit_with_context,
    estimate_script_cost,
    summarize_usage_jsonl,
    format_usage_summary,
)
from backend.app.services.frontsheet import (
    detect_student_boundaries,
    FrontSheetResult,
    build_part_caps_from_rubric,
)
from backend.app.services.routing import fingerprint_answer_pages, route_fingerprints_to_questions
from backend.app.services.graders import (
    grade_theory_question,
    grade_state_machine_question,
    grade_class_diagram_question,
    grade_graph_flow_question,
    grade_dp_table_question,
)


# ---------------------------------------------------------------------------
# Persistent status tracker
# ---------------------------------------------------------------------------

SUBMISSION_STATUS: Dict[str, Dict[str, Any]] = {}


def get_submission_status(submission_id: str) -> Dict[str, Any]:
    sub_dir = STORAGE_DIR / submission_id
    status_file = sub_dir / "status.json"
    if status_file.exists():
        try:
            with open(status_file, "r") as f:
                return json.load(f)
        except Exception:
            pass
    return SUBMISSION_STATUS.get(submission_id, {
        "submission_id": submission_id,
        "status": "not_found",
        "progress_message": "Submission not found.",
        "current_page": 0,
        "total_pages": 0,
    })


def update_status(
    submission_id: str,
    status: str,
    message: str,
    current_page: int = 0,
    total_pages: int = 0,
    extra: Optional[Dict[str, Any]] = None,
):
    status_dict = {
        "submission_id": submission_id,
        "status": status,
        "progress_message": message,
        "current_page": current_page,
        "total_pages": total_pages,
    }
    if extra:
        status_dict.update(extra)
    SUBMISSION_STATUS[submission_id] = status_dict
    sub_dir = STORAGE_DIR / submission_id
    if sub_dir.exists():
        try:
            with open(sub_dir / "status.json", "w") as f:
                json.dump(status_dict, f)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Helpers: Rubric resolver, EXIF-only orientation, OR-group selection, Lock
# ---------------------------------------------------------------------------

def _resolve_rubric(metadata: Dict[str, Any], course_code: str = "") -> Tuple[Path, Dict[str, Any]]:
    if course_code:
        for f in RUBRICS_DIR.glob("*.json"):
            try:
                data = json.loads(f.read_text())
                if course_code.upper() in str(data.get("subject_code", "")).upper():
                    return f, data
            except Exception:
                continue

    subject = metadata.get("subject", "").lower()
    for f in RUBRICS_DIR.glob("*.json"):
        try:
            data = json.loads(f.read_text())
            sid = str(data.get("subject_id", "")).lower()
            sname = str(data.get("subject_name", "")).lower()
            if any(kw in subject for kw in (sid, sname[:6])):
                return f, data
        except Exception:
            continue

    all_rubrics = list(RUBRICS_DIR.glob("*.json"))
    if all_rubrics:
        f = all_rubrics[0]
        return f, json.loads(f.read_text())

    raise FileNotFoundError(f"No rubric JSON files found in {RUBRICS_DIR}")


def _get_sorted_page_files(sub_dir: Path) -> List[Path]:
    return sorted([
        f for f in sub_dir.iterdir()
        if f.is_file()
        and f.name.startswith("page_")
        and f.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".bmp")
    ])


def _orient_image_exif(image_path: Path) -> Path:
    """Applies EXIF transpose."""
    try:
        from PIL import Image, ImageOps
        img = Image.open(str(image_path))
        transposed = ImageOps.exif_transpose(img)
        if transposed is not None and (transposed.size != img.size or img.mode != "RGB"):
            if transposed.mode != "RGB":
                transposed = transposed.convert("RGB")
            transposed.save(str(image_path), "JPEG", quality=95)
    except Exception as e:
        print(f"[Stage0] EXIF orientation skipped for {image_path.name}: {e}")
    return image_path


def _detect_clockwise_rotation(image_path: Path) -> int:
    """
    Fast low-detail Vision check (~85 image tokens) to detect 90/180/270 rotation
    (landscape sideways scans AND upside-down 180° portrait scans) while cropping
    out scanner watermarks at the bottom margin.
    """
    try:
        from PIL import Image

        img = Image.open(str(image_path)).convert("RGB")
        w, h = img.size

        crop = img.crop((int(w * 0.05), int(h * 0.05), int(w * 0.95), int(h * 0.90)))
        crop.thumbnail((640, 640))
        buf = io.BytesIO()
        crop.save(buf, format="JPEG", quality=80)
        b64 = base64.b64encode(buf.getvalue()).decode("utf-8")

        prompt_txt = (
            "Look at the GREEN DOUBLE-LINE TOP HEADER MARGIN of this BMSCE exam booklet page "
            "(the blank un-ruled border strip at the top of the sheet, opposite the small round green BMSCE logo at the bottom).\n"
            "Which edge of the image is that blank GREEN TOP HEADER MARGIN currently on?\n"
            "- TOP -> 0 (already upright)\n"
            "- LEFT -> 90 (rotate 90° clockwise to put LEFT at TOP)\n"
            "- BOTTOM -> 180 (upside-down)\n"
            "- RIGHT -> 270 (rotate 270° clockwise to put RIGHT at TOP)\n"
            "Reply ONLY with JSON: {\"header_edge\": \"LEFT\", \"rotate_cw\": 90}"
        )

        resp = metered_chat_completion(
            model=MODEL_TIERS["orientation"],
            messages=[{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt_txt},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "low"}},
                ],
            }],
            stage="orientation",
            question="-",
            response_format={"type": "json_object"},
            max_tokens=32,
            temperature=0.0,
        )
        parsed = json.loads(resp.choices[0].message.content)
        edge_map = {"TOP": 0, "LEFT": 90, "BOTTOM": 180, "RIGHT": 270}
        edge = str(parsed.get("header_edge", "")).strip().upper()
        if edge in edge_map:
            return edge_map[edge]
        deg = int(parsed.get("rotate_cw", 0))
        return deg if deg in (0, 90, 180, 270) else 0
    except BudgetExceededError:
        raise
    except Exception:
        return 0


def _ensure_upright_pages(answer_pages: List[Path], cache_path: Path) -> None:
    """EXIF-transposes and (if not cached) rotates sideways/upside-down scans upright."""
    cache: Dict[str, Any] = {}
    if cache_path.exists():
        try:
            cache = json.loads(cache_path.read_text())
        except Exception:
            cache = {}

    to_check: List[Path] = []
    for pf in answer_pages:
        _orient_image_exif(pf)
        if f"oriented:{pf.name}" not in cache:
            to_check.append(pf)

    if not to_check:
        return

    def _fix_one(pf: Path) -> Tuple[str, int]:
        cw_deg = _detect_clockwise_rotation(pf)
        if cw_deg in (90, 180, 270):
            try:
                from PIL import Image
                img = Image.open(str(pf)).convert("RGB")
                img = img.rotate(360 - cw_deg, expand=True)
                img.save(str(pf), "JPEG", quality=95)
                print(f"[Stage0] Rotated {pf.name} clockwise {cw_deg}° to upright.")
            except Exception as e:
                print(f"[Stage0] Failed rotating {pf.name}: {e}")
                cw_deg = 0
        return pf.name, cw_deg

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futs = [submit_with_context(pool, _fix_one, pf) for pf in to_check]
        for f in futs:
            fname, deg = f.result()
            cache[f"oriented:{fname}"] = {"rotate_cw": deg}

    try:
        cache_path.write_text(json.dumps(cache, indent=2))
    except Exception:
        pass


def _select_active_questions(
    rubric_data: Dict[str, Any],
    frontsheet: FrontSheetResult,
    routed: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """
    Content-first, marks-second OR-group resolution:
      1. Prefer the branch that actually has answer pages routed to it.
      2. Tie-break with front-sheet marks.
      3. Remap column/row-shifted teacher marks when chosen branch had 0 marks.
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

        chosen = max(branches, key=lambda b: (routed_hits(b), fs_sum(b)))

        for b in branches:
            if b != chosen:
                if fs_sum(chosen) == 0.0 and fs_sum(b) > 0.0 and len(b) == len(chosen):
                    for src_q, dst_q in zip(b, chosen):
                        src_val = float(frontsheet.teacher_marks.get(src_q, 0.0))
                        if src_val > 0.0:
                            print(f"[OR-Reconcile] Remapped teacher mark {src_q} ({src_val}) -> {dst_q}")
                            frontsheet.teacher_marks[dst_q] = src_val
                            frontsheet.teacher_marks[src_q] = 0.0
                excluded_qnos.update(b)

    return [q for q in rubric_data["questions"] if q["question_no"] not in excluded_qnos]


def _inject_locked_teacher_marks(
    question_results: List[QuestionResult],
    frontsheet: FrontSheetResult,
    threshold: float = MARK_GAP_THRESHOLD,
) -> Tuple[List[QuestionResult], int]:
    """
    Layer 3 Result Lock: Teacher marks from Layer 1 FrontSheetResult are injected
    LAST so no grading stage can ever mutate them.
    """
    teacher_map = {k.lower(): v for k, v in frontsheet.teacher_marks.items()}
    flags = 0
    for qr in question_results:
        teacher_m = teacher_map.get(str(qr.question_no).lower())
        if teacher_m is not None:
            qr.original_marks = float(teacher_m)
        if abs(float(qr.suggested_marks) - float(qr.original_marks)) >= threshold:
            qr.flag = "recheck_recommended"
            flags += 1
        elif qr.flag != "low_ocr_confidence_review":
            qr.flag = "no_recheck_needed"
    return question_results, flags


# ---------------------------------------------------------------------------
# Main v2 pipeline entry point
# ---------------------------------------------------------------------------

def run_evaluation_pipeline(
    submission_id: str,
    run_id: Optional[str] = None,
    dry_run: bool = False,
    force: bool = False,
    meter: Optional[RunMeter] = None,
) -> Optional[Dict[str, Any]]:
    """Synchronous v2 worker executed in a background thread by FastAPI or batch CLI."""
    sub_dir = STORAGE_DIR / submission_id
    meta_file = sub_dir / "metadata.json"

    if not sub_dir.exists() or not meta_file.exists():
        update_status(submission_id, "failed", "Submission metadata missing.")
        return None

    page_files = _get_sorted_page_files(sub_dir)
    if dry_run:
        est = estimate_script_cost(page_files, expected_questions=7, model=MODEL_TIERS["judge"])
        if est["projected_usd"] > MAX_USD_PER_SCRIPT and not force:
            raise BudgetExceededError(
                f"Dry-run refused {submission_id}: projected ${est['projected_usd']:.5f} > cap ${MAX_USD_PER_SCRIPT:.5f}"
            )
        return est

    # Content-addressed result cache: avoid re-calling OpenAI on unchanged scripts
    import hashlib
    sig_h = hashlib.sha256()
    for pf in page_files:
        st = pf.stat()
        sig_h.update(f"{pf.name}:{st.st_size}:{int(st.st_mtime)}|".encode("utf-8"))
    script_sig = sig_h.hexdigest()[:16]
    cache_file = sub_dir / "v2_cache.json"
    result_file = sub_dir / "result.json"
    if not force and result_file.exists() and cache_file.exists():
        try:
            cache_obj = json.loads(cache_file.read_text())
            if cache_obj.get("result_sig") == script_sig:
                cached_res = json.loads(result_file.read_text())
                update_status(submission_id, "completed", "Loaded cached evaluation ($0.00).", len(page_files), len(page_files))
                return {
                    "submission_id": submission_id,
                    "original_total": cached_res.get("original_total", 0.0),
                    "suggested_total": cached_res.get("suggested_total", 0.0),
                    "cached": True,
                }
        except Exception:
            pass

    owns_meter = meter is None
    active_meter = meter or RunMeter(run_id=run_id or f"live_{submission_id}")
    meter_tok = set_active_meter(active_meter)
    scope_toks = set_call_scope(script_id=submission_id, stage="init", question="-")

    try:
        metadata = json.loads(meta_file.read_text())
        total_pages = len(page_files)
        if total_pages < 2:
            update_status(submission_id, "failed", "Expected at least Page 1 (front sheet) + answer pages.")
            return None

        # ── Stage 0: Upright orientation (EXIF + cached low-detail check) ──────────
        update_status(submission_id, "preprocessing", f"Checking orientation on {total_pages} pages…", 0, total_pages)
        _orient_image_exif(page_files[0])
        answer_pages = page_files[1:]
        _ensure_upright_pages(answer_pages, cache_path=sub_dir / "v2_cache.json")

        # ── Layer 1: Front-Sheet Ground Truth Anchor (Page 1 ONLY) ────────────────
        update_status(
            submission_id, "frontsheet_detection",
            "Reading CIE front sheet & locking teacher marks…", 1, total_pages,
        )
        # Hint initial layout caps from UI-selected subject before Page 1 resolves course_code
        try:
            _, hint_rubric = _resolve_rubric(metadata, course_code="")
            hint_caps = build_part_caps_from_rubric(hint_rubric)
        except Exception:
            hint_caps = None
        boundaries = detect_student_boundaries(
            [str(p) for p in page_files], single_paper=True, part_max_caps=hint_caps
        )
        _, frontsheet = boundaries[0]

        if not frontsheet.detected:
            update_status(
                submission_id, "frontsheet_missing",
                "⚠️ No CIE front sheet detected on Page 1. Please ensure Page 1 is the BMSCE CIE cover sheet with the teacher's marks table.",
                extra={"frontsheet_error": frontsheet.parse_error},
            )
            return None

        print(f"[Layer1] Bound: {frontsheet.student_name} | {frontsheet.usn} | Course: {frontsheet.course_code} | Teacher total: {frontsheet.total_teacher_marks}")
        _, rubric_data = _resolve_rubric(metadata, course_code=frontsheet.course_code)
        subject_id = str(rubric_data.get("subject_id") or "oom").lower()

        metadata.update({
            "student_name": frontsheet.student_name,
            "usn": frontsheet.usn,
            "subject": subject_id,
            "course_code": frontsheet.course_code or rubric_data.get("subject_code", ""),
            "frontsheet_bound": True,
            "frontsheet_needs_review": frontsheet.needs_manual_review,
        })
        meta_file.write_text(json.dumps(metadata, indent=2))

        # ── Layer 2: Low-Detail Keyword Page Routing (with disk cache) ────────────
        update_status(
            submission_id, "ocr_in_progress",
            f"Fingerprinting & routing {len(answer_pages)} answer pages…", 1, total_pages,
        )
        fingerprints = fingerprint_answer_pages(
            answer_pages, cache_path=sub_dir / "v2_cache.json", rubric_data=rubric_data
        )
        routed, route_summary = route_fingerprints_to_questions(fingerprints, rubric_data=rubric_data)

        # ── Layer 3: Specialist Rubric-Anchored Grading ───────────────────────────
        active_questions = _select_active_questions(rubric_data, frontsheet, routed)
        total_q = len(active_questions)
        update_status(
            submission_id, "grading_in_progress",
            f"Evaluating {total_q} questions with specialist graders…", 0, total_q,
        )

        def eval_q(q_def: Dict[str, Any]) -> QuestionResult:
            q_no = str(q_def["question_no"])
            max_m = float(q_def["max_marks"])
            eval_mode = q_def.get("eval_mode") or q_def.get("type", "hybrid")
            diagram_type = q_def.get("diagram_type", "uml_class_diagram")
            orig_m = float(frontsheet.teacher_marks.get(q_no, 0.0))

            q_route = routed.get(q_no, {})
            linked_imgs = q_route.get("page_images") or q_route.get("diagram_crops") or []

            if eval_mode == "graph_flow":
                if not linked_imgs and orig_m > 0:
                    linked_imgs = [str(p) for p in answer_pages]
                return grade_graph_flow_question(
                    q_no, rubric_data["subject_name"], max_m, orig_m, q_def, linked_imgs,
                    subject_id=subject_id,
                )

            if eval_mode == "dp_table_algorithm":
                if not linked_imgs and orig_m > 0:
                    linked_imgs = [str(p) for p in answer_pages]
                return grade_dp_table_question(
                    q_no, rubric_data["subject_name"], max_m, orig_m, q_def, linked_imgs,
                    subject_id=subject_id,
                )

            if eval_mode == "diagram":
                if not linked_imgs and orig_m > 0:
                    linked_imgs = [str(p) for p in answer_pages]
                if diagram_type == "state_machine":
                    return grade_state_machine_question(
                        q_no, rubric_data["subject_name"], max_m, orig_m, q_def, linked_imgs
                    )
                if diagram_type == "graph_flow":
                    return grade_graph_flow_question(
                        q_no, rubric_data["subject_name"], max_m, orig_m, q_def, linked_imgs,
                        subject_id=subject_id,
                    )
                return grade_class_diagram_question(
                    q_no, rubric_data["subject_name"], max_m, orig_m, q_def, linked_imgs
                )

            return grade_theory_question(
                question_no=q_no,
                subject=rubric_data["subject_name"],
                max_marks=max_m,
                original_marks=orig_m,
                rubric_def=q_def,
                page_image_paths=linked_imgs,
                subject_id=subject_id,
            )

        question_results: List[QuestionResult] = []
        completed_q = 0
        budget_hit_msg: Optional[str] = None
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=6)
        futures = {submit_with_context(executor, eval_q, q): q for q in active_questions}
        done_qnos = set()
        try:
            for future in concurrent.futures.as_completed(futures, timeout=180):
                q_def = futures[future]
                qno_str = str(q_def["question_no"])
                done_qnos.add(qno_str)
                try:
                    question_results.append(future.result())
                    completed_q += 1
                    update_status(
                        submission_id, "grading_in_progress",
                        f"Evaluated {completed_q} of {total_q} questions…",
                        completed_q, total_q,
                    )
                except BudgetExceededError as be:
                    budget_hit_msg = str(be)
                    question_results.append(QuestionResult(
                        question_no=qno_str,
                        subject=rubric_data["subject_name"],
                        max_marks=float(q_def["max_marks"]),
                        original_marks=float(frontsheet.teacher_marks.get(qno_str, 0.0)),
                        suggested_marks=0.0,
                        flag="budget_exceeded",
                        justification=f"Stopped at budget cap: {be}",
                        evaluation_stage="budget_exceeded",
                    ))
                except Exception as qe:
                    question_results.append(QuestionResult(
                        question_no=qno_str,
                        subject=rubric_data["subject_name"],
                        max_marks=float(q_def["max_marks"]),
                        original_marks=float(frontsheet.teacher_marks.get(qno_str, 0.0)),
                        suggested_marks=0.0,
                        flag="recheck_recommended",
                        justification=f"Question grader error: {qe}",
                        evaluation_stage="grader_error",
                    ))
        except concurrent.futures.TimeoutError:
            for fut, q_def in futures.items():
                qno_str = str(q_def["question_no"])
                if qno_str not in done_qnos:
                    fut.cancel()
                    question_results.append(QuestionResult(
                        question_no=qno_str,
                        subject=rubric_data["subject_name"],
                        max_marks=float(q_def["max_marks"]),
                        original_marks=float(frontsheet.teacher_marks.get(qno_str, 0.0)),
                        suggested_marks=0.0,
                        flag="recheck_recommended",
                        justification="Timed out waiting for OpenAI response on this question.",
                        evaluation_stage="timeout_fallback",
                    ))
        finally:
            executor.shutdown(wait=False, cancel_futures=True)

        # Sort canonically & lock immutable teacher marks LAST
        def sort_key(qr: QuestionResult):
            nums = re.findall(r"\d+", qr.question_no)
            return (int(nums[0]) if nums else 999, qr.question_no)

        question_results.sort(key=sort_key)
        # Preserve budget_exceeded flags while locking teacher marks
        budget_flags = {qr.question_no for qr in question_results if qr.flag == "budget_exceeded"}
        question_results, recheck_count = _inject_locked_teacher_marks(question_results, frontsheet)
        for qr in question_results:
            if qr.question_no in budget_flags:
                qr.flag = "budget_exceeded"

        suggested_total = round(sum(qr.suggested_marks for qr in question_results), 1)
        original_total = round(frontsheet.total_teacher_marks, 1)

        transcript_parts = [f"=== Page Routing Summary ===\n{route_summary}"]
        for qr in question_results:
            transcript_parts.append(f"[{qr.question_no}] {qr.transcribed_answer}")
        (sub_dir / "transcript.txt").write_text("\n\n".join(transcript_parts))

        report = SubmissionResultReport(
            submission_id=submission_id,
            student_name=metadata.get("student_name", "Unknown"),
            usn=metadata.get("usn", ""),
            subject=rubric_data["subject_name"],
            semester=int(metadata.get("semester", 5)),
            original_total=original_total,
            suggested_total=suggested_total,
            final_total=None,
            recheck_recommended_count=recheck_count,
            questions=question_results,
        )

        (sub_dir / "result.json").write_text(report.model_dump_json(indent=2))
        if not budget_hit_msg:
            try:
                cache_obj = json.loads(cache_file.read_text()) if cache_file.exists() else {}
                cache_obj["result_sig"] = script_sig
                cache_file.write_text(json.dumps(cache_obj, indent=2))
            except Exception:
                pass

        if AUTO_PURGE_IMAGES:
            for pf in page_files:
                pf.unlink(missing_ok=True)

        if budget_hit_msg:
            update_status(submission_id, "budget_exceeded", f"Stopped at budget cap: {budget_hit_msg}", completed_q, total_q)
        else:
            update_status(submission_id, "completed", "Evaluation completed successfully.", total_pages, total_pages)

        if owns_meter:
            print(format_usage_summary(summarize_usage_jsonl(active_meter.usage_path)))
        return {"submission_id": submission_id, "original_total": original_total, "suggested_total": suggested_total}

    except BudgetExceededError as be:
        update_status(submission_id, "budget_exceeded", f"Stopped at budget cap: {be}")
        if owns_meter:
            print(format_usage_summary(summarize_usage_jsonl(active_meter.usage_path)))
        return {"submission_id": submission_id, "status": "budget_exceeded", "error": str(be)}
    except Exception as e:
        import traceback
        traceback.print_exc()
        update_status(submission_id, "failed", f"Pipeline error: {str(e)}")
        return None
    finally:
        reset_call_scope(scope_toks)
        reset_active_meter(meter_tok)
