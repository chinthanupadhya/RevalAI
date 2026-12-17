# backend/app/services/pipeline.py
"""
RevalAI v2 — 3-Layer Deterministic Cost-Optimized Pipeline
===========================================================
Layer 1: Front-Sheet Structured Grid OCR + Arithmetic Solver (Locked Teacher Marks)
Layer 2: Plain-Text Low-Detail Fingerprinter + Python Keyword Router (Zero JSON truncation)
Layer 3: Mode-Specific Specialist Graders (Theory / StateMachine / ClassDiagram)
         + Deterministic Synonym Normalization + Adaptive Gray-Zone Dual Pass

Step 0: General 4-Way VLM Orientation Normalization across ALL pages (`0°/90°/180°/270°`).
Layer 1: Front-Sheet Structured Grid OCR + Arithmetic Solver (Locked Teacher Marks)
Layer 2: Global Upright Page-Mapper (1-based non-sequential + cross-page routing)
Layer 3: Two-Step Blind Read -> Calibrated Multimodal Grader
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
    AAM_MAX_USD_PER_SCRIPT,
    AAM_MAX_USD_PER_RUN,
    AAM_MODEL_TIERS,
    OOM_MIN_BUDGET_USD,
    DEV_MAX_USD_PER_SCRIPT,
    DEV_MAX_USD_PER_RUN,
    DEV_MODEL_TIERS,
    DEV_MAX_IMAGE_SHORT_SIDE,
    DEV_MAX_IMAGE_LONG_SIDE,
    MAX_IMAGE_SHORT_SIDE,
    MAX_IMAGE_LONG_SIDE,
    SCRIPT_BUDGET_SOFT_CEILING_USD,
)
from backend.app.schemas.submission import SubmissionResultReport, QuestionResult, HighlightedGap
from backend.app.services.llm_client import (
    RunMeter,
    TokenBudgetManager,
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
from backend.app.services.preprocessing import (
    detect_local_sideways_rotation,
    preprocess_script_pages,
)
from backend.app.services.frontsheet import (
    detect_student_boundaries,
    FrontSheetResult,
    build_part_caps_from_rubric,
    re_solve_frontsheet_with_rubric,
)
from backend.app.services.routing import map_booklet_pages
from backend.app.services.graders import grade_question_multimodal
from backend.app.services.graders.common import build_blank_question_result
from backend.app.services.aam import (
    build_aam_strict_json_report,
    grade_aam_question,
    map_aam_booklet_pages,
    resolve_aam_or_best_of_attempted,
    select_aam_questions_to_evaluate,
    validate_aam_results,
)
from backend.app.services.dev import (
    build_dev_strict_json_report,
    compute_dev_teacher_total,
    extract_dev_question_blind,
    grade_dev_question,
    grade_dev_question_from_extract,
    map_dev_booklet_pages,
    resolve_dev_best_k_choices,
    select_dev_questions_to_evaluate,
    split_and_merge_leading_bleed,
    validate_dev_results,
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

def _resolve_rubric(
    metadata: Dict[str, Any],
    course_code: str = "",
    course_title: str = "",
) -> Tuple[Path, Dict[str, Any]]:
    rubrics: List[Tuple[Path, Dict[str, Any]]] = []
    for f in sorted(RUBRICS_DIR.glob("*.json")):
        try:
            rubrics.append((f, json.loads(f.read_text())))
        except Exception:
            continue

    def _clean_code(v: Any) -> str:
        return re.sub(r"[^A-Za-z0-9]", "", str(v or "")).upper()

    def _norm_code(cleaned: str) -> str:
        # Scheme-year drift tolerance: "22CS5PEAAM" (old scheme) vs "23CS5PEAAM"
        # differ only in the leading year digits — compare the remainder.
        return re.sub(r"^\d+", "", cleaned)

    # Code candidates in trust order: frontsheet-extracted code, then the
    # course_code recorded in submission metadata at creation. The metadata
    # value matters when the frontsheet code was misread/blank on that run:
    # ignoring it silently fell through to the (possibly wrong) subject pick.
    code_candidates = [course_code, metadata.get("course_code") if isinstance(metadata, dict) else ""]
    seen_codes = set()
    for cand in code_candidates:
        clean_code = _clean_code(cand)
        if not clean_code or clean_code in seen_codes:
            continue
        seen_codes.add(clean_code)
        norm_code = _norm_code(clean_code)
        for f, data in rubrics:
            scode = _clean_code(data.get("subject_code", ""))
            if not scode:
                continue
            if clean_code == scode or (norm_code and norm_code == _norm_code(scode)):
                return f, data
        for f, data in rubrics:
            scode = _clean_code(data.get("subject_code", ""))
            sid_up = str(data.get("subject_id", "")).upper()
            if not scode:
                continue
            if len(clean_code) >= 8 and (clean_code in scode or scode in clean_code):
                return f, data
            if len(clean_code) >= 3 and sid_up and clean_code.endswith(sid_up) and scode.endswith(sid_up):
                return f, data

    clean_title = re.sub(r"[^A-Za-z0-9\s]", " ", str(course_title or "")).lower().strip()
    if clean_title:
        title_tokens = set(clean_title.split())
        for f, data in rubrics:
            sid = str(data.get("subject_id", "")).lower().strip()
            sname = str(data.get("subject_name", "")).lower().strip()
            if sid and (sid in title_tokens or clean_title == sid):
                return f, data
            if sname and len(sname) >= 6 and (sname in clean_title or (len(clean_title) >= 8 and clean_title in sname)):
                return f, data
        if "data" in title_tokens and "explor" in clean_title:
            for f, data in rubrics:
                if str(data.get("subject_id", "")).lower() == "dev":
                    return f, data
        if "algorithm" in clean_title or "aam" in title_tokens:
            for f, data in rubrics:
                if str(data.get("subject_id", "")).lower() == "aam":
                    return f, data
        if "object" in title_tokens or "oom" in title_tokens:
            for f, data in rubrics:
                if str(data.get("subject_id", "")).lower() == "oom":
                    return f, data

    subject = str(metadata.get("subject", "") or "").lower().strip()
    if subject:
        for f, data in rubrics:
            sid = str(data.get("subject_id", "")).lower()
            sname = str(data.get("subject_name", "")).lower()
            if any(kw and kw in subject for kw in (sid, sname[:6])):
                return f, data

    if rubrics:
        return rubrics[0]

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


def _detect_clockwise_rotation(image_path: Path, is_aam: bool = False, is_dev: bool = False) -> int:
    """
    Zero-API local sideways check first (0 API cost when clearly 90°/270° rotated),
    then 4-way Vision-LLM orientation check (0, 90, 180, or 270 deg clockwise).
    """
    if image_path.name.startswith("page_01"):
        try:
            from backend.app.services.frontsheet.grid_extractor import detect_frontsheet_upright_rotation
            fs_deg = detect_frontsheet_upright_rotation(str(image_path))
            if fs_deg in (90, 180, 270):
                print(f"[Stage0-Local] Detected {fs_deg}° CW cover-sheet rotation needed for {image_path.name} ($0.00).")
                return fs_deg
        except Exception:
            pass

    local_deg = detect_local_sideways_rotation(str(image_path))
    if local_deg in (0, 90, 180, 270):
        if local_deg != 0:
            print(f"[Stage0-Local] Detected {local_deg}° CW rotation needed for {image_path.name} ($0.00).")
        return local_deg

    try:
        from PIL import Image

        use_512_gpt4o = is_aam or is_dev
        with Image.open(str(image_path)) as raw_img:
            preview = raw_img.convert("RGB")
            # For AAM/DEV ($0.15 strict budget): 512px high-detail on gpt-4o uses 255 tokens (~$0.00064/page),
            # avoiding the 25,589-token ($0.00384/page) gpt-4o-mini high-detail image multiplier trap.
            preview.thumbnail((512, 512) if use_512_gpt4o else (1024, 1024))
            buf = io.BytesIO()
            preview.save(buf, format="JPEG", quality=85)
        b64 = base64.b64encode(buf.getvalue()).decode("utf-8")

        prompt_txt = (
            "Inspect the handwritten/printed text, ruled margin header, and printed page number on this page. "
            "Determine the exact clockwise rotation (`0`, `90`, `180`, or `270` degrees) required so that all "
            "normal text is upright (0°) and readable from left to right.\n"
            "Return ONLY valid JSON: {\"clockwise_rotation_needed\": 0 | 90 | 180 | 270}."
        )

        if is_aam:
            orient_model = AAM_MODEL_TIERS["orientation"]
        elif is_dev:
            orient_model = DEV_MODEL_TIERS["orientation"]
        else:
            orient_model = MODEL_TIERS["orientation"]
        resp = metered_chat_completion(
            model=orient_model,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt_txt},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "high"}},
                ],
            }],
            stage="orientation",
            question="-",
            response_format={"type": "json_object"},
            max_tokens=32,
            temperature=0.0,
        )
        parsed = json.loads(resp.choices[0].message.content or "{}")
        raw_val = parsed.get("clockwise_rotation_needed")
        if raw_val is None:
            raw_val = parsed.get("rotate_cw", 0)
        deg = int(raw_val)
        return deg if deg in (0, 90, 180, 270) else 0
    except BudgetExceededError:
        raise
    except Exception:
        return 0


def _ensure_upright_pages(page_paths: List[Path], cache_path: Path, is_aam: bool = False, is_dev: bool = False) -> None:
    """EXIF-transposes and normalizes every page to canonical upright (0°) orientation."""
    cache: Dict[str, Any] = {}
    if cache_path.exists():
        try:
            cache = json.loads(cache_path.read_text())
        except Exception:
            cache = {}

    to_check: List[Path] = []
    for pf in page_paths:
        _orient_image_exif(pf)
        if f"oriented_v3_4way:{pf.name}" not in cache:
            to_check.append(pf)

    if not to_check:
        return

    def _fix_one(pf: Path) -> Tuple[str, int]:
        cw_deg = _detect_clockwise_rotation(pf, is_aam=is_aam, is_dev=is_dev)
        if cw_deg in (90, 180, 270):
            try:
                from PIL import Image
                with Image.open(str(pf)) as raw_im:
                    img = raw_im.convert("RGB")
                    # PIL rotate() is counter-clockwise for positive angles, so -cw_deg applies clockwise rotation.
                    rotated = img.rotate(-cw_deg, expand=True)
                    rotated.save(str(pf), "JPEG", quality=95)
                print(f"[Stage0] Rotated {pf.name} clockwise {cw_deg}° to upright.")
            except Exception as e:
                print(f"[Stage0] Failed rotating {pf.name}: {e}")
                cw_deg = 0
        return pf.name, cw_deg

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futs = [submit_with_context(pool, _fix_one, pf) for pf in to_check]
        for f in futs:
            fname, deg = f.result()
            cache[f"oriented_v3_4way:{fname}"] = {"clockwise_rotation_needed": deg}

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
        if qr.flag == "low_confidence_review" or qr.needs_review:
            qr.flag = "low_confidence_review"
            flags += 1
        elif abs(float(qr.suggested_marks) - float(qr.original_marks)) >= threshold:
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
        meta_subj = ""
        try:
            meta_subj = str(json.loads(meta_file.read_text()).get("subject", "")).lower()
        except Exception:
            pass
        cap_usd = (
            AAM_MAX_USD_PER_SCRIPT if meta_subj == "aam"
            else (DEV_MAX_USD_PER_SCRIPT if meta_subj == "dev" else MAX_USD_PER_SCRIPT)
        )
        if est["projected_usd"] > cap_usd and not force:
            raise BudgetExceededError(
                f"Dry-run refused {submission_id}: projected ${est['projected_usd']:.5f} > cap ${cap_usd:.5f}"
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

    # Clear stale outputs from any earlier failed/partial run so /status and
    # /results can never disagree. (Cache-hit path already returned above.)
    for stale in ("result.json", "transcript.txt", "aam_evaluation.json", "dev_evaluation.json"):
        (sub_dir / stale).unlink(missing_ok=True)

    owns_meter = meter is None
    # Clamp the effective OOM/generic per-script cap to a viable minimum so a
    # misconfigured tiny budget cannot abort essential front-sheet + routing setup
    # and zero out every question mid-run. AAM/DEV keep their own dedicated caps.
    oom_cap = max(float(MAX_USD_PER_SCRIPT), float(OOM_MIN_BUDGET_USD))
    active_meter = meter or TokenBudgetManager(
        run_id=run_id or f"live_{submission_id}",
        hard_cap_usd=oom_cap,
        soft_ceiling_usd=min(float(SCRIPT_BUDGET_SOFT_CEILING_USD), float(oom_cap)),
    )
    meter_tok = set_active_meter(active_meter)
    scope_toks = set_call_scope(script_id=submission_id, stage="init", question="-")

    try:
        metadata = json.loads(meta_file.read_text())
        meta_subj_hint = str(metadata.get("subject", "")).lower()
        if meta_subj_hint == "aam":
            active_meter.max_usd_per_script = min(float(active_meter.max_usd_per_script), AAM_MAX_USD_PER_SCRIPT)
            if owns_meter:
                active_meter.max_usd_per_run = min(float(active_meter.max_usd_per_run), AAM_MAX_USD_PER_RUN)
        elif meta_subj_hint == "dev":
            active_meter.max_usd_per_script = min(float(active_meter.max_usd_per_script), DEV_MAX_USD_PER_SCRIPT)
            if owns_meter:
                active_meter.max_usd_per_run = min(float(active_meter.max_usd_per_run), DEV_MAX_USD_PER_RUN)
        total_pages = len(page_files)
        if total_pages < 2:
            update_status(submission_id, "failed", "Expected at least Page 1 (front sheet) + answer pages.")
            return None

        # ── Step 0: Global Page Orientation Normalization (Every Page 1..N) ───────
        is_aam_hint = meta_subj_hint == "aam"
        is_dev_hint = meta_subj_hint == "dev"
        update_status(submission_id, "preprocessing", f"Normalizing upright orientation across all {total_pages} pages…", 0, total_pages)
        _ensure_upright_pages(page_files, cache_path=sub_dir / "v2_cache.json", is_aam=is_aam_hint, is_dev=is_dev_hint)

        # ── Layer 1: Front-Sheet Ground Truth Anchor (Page 1 ONLY) ────────────────
        update_status(
            submission_id, "frontsheet_detection",
            "Reading CIE front sheet & locking teacher marks…", 1, total_pages,
        )
        # Hint initial layout caps from UI-selected subject before Page 1 resolves course_code
        hint_rubric: Dict[str, Any] = {}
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
            # Front-sheet is a single point of failure. If the cover sheet cannot be
            # parsed (e.g. Vision timeout), DO NOT abort the whole script: degrade to
            # metadata-provided teacher marks (or 0) and continue grading the answer
            # pages, flagging the submission for manual review of the cover sheet.
            print(f"[Layer1] Front sheet not detected ({frontsheet.parse_error}). Degrading to metadata teacher marks.")
            update_status(
                submission_id, "frontsheet_degraded",
                "⚠️ No CIE front sheet detected on Page 1; proceeding with answer-page grading using metadata marks. Cover sheet needs manual review.",
                extra={"frontsheet_error": frontsheet.parse_error, "degraded": True},
            )
            # Fall back to any teacher marks supplied in submission metadata.
            meta_marks = metadata.get("teacher_marks") or metadata.get("frontsheet_teacher_marks") or {}
            if isinstance(meta_marks, dict):
                for k, v in meta_marks.items():
                    try:
                        frontsheet.teacher_marks[str(k)] = float(v)
                    except (TypeError, ValueError):
                        continue
            frontsheet.total_teacher_marks = round(sum(
                float(v) for v in frontsheet.teacher_marks.values() if isinstance(v, (int, float))
            ), 1)
            frontsheet.detected = True
            frontsheet.needs_manual_review = True

        print(f"[Layer1] Bound: {frontsheet.student_name} | {frontsheet.usn} | Course: {frontsheet.course_code} ({frontsheet.course_title}) | Teacher total: {frontsheet.total_teacher_marks}")
        _, rubric_data = _resolve_rubric(metadata, course_code=frontsheet.course_code, course_title=frontsheet.course_title)
        subject_id = str(rubric_data.get("subject_id") or "oom").lower()
        if subject_id == "aam":
            active_meter.max_usd_per_script = min(float(active_meter.max_usd_per_script), AAM_MAX_USD_PER_SCRIPT)
            if owns_meter:
                active_meter.max_usd_per_run = min(float(active_meter.max_usd_per_run), AAM_MAX_USD_PER_RUN)
        elif subject_id == "dev":
            active_meter.max_usd_per_script = min(float(active_meter.max_usd_per_script), DEV_MAX_USD_PER_SCRIPT)
            if owns_meter:
                active_meter.max_usd_per_run = min(float(active_meter.max_usd_per_run), DEV_MAX_USD_PER_RUN)
            if str(hint_rubric.get("subject_id") or "").lower() != "dev":
                frontsheet = re_solve_frontsheet_with_rubric(frontsheet, rubric_data)
            frontsheet.total_teacher_marks = compute_dev_teacher_total(frontsheet, rubric_data)
            print(f"[Layer1-DEV] Effective Teacher Total (best-k/50M): {frontsheet.total_teacher_marks}")

        raw_fs_preview = {}
        if frontsheet.raw_extraction:
            try:
                raw_fs_preview = json.loads(frontsheet.raw_extraction)
            except Exception:
                raw_fs_preview = {"raw": str(frontsheet.raw_extraction)[:500]}

        metadata.update({
            # Preserve creation-time identity when present: frontsheet VLM
            # handwriting reads flap run-to-run (same script, different name),
            # while the typed creation values are stable across re-evaluations.
            "student_name": metadata.get("student_name") or frontsheet.student_name,
            "usn": metadata.get("usn") or frontsheet.usn,
            "subject": subject_id,
            "course_code": frontsheet.course_code or rubric_data.get("subject_code", ""),
            "frontsheet_bound": True,
            "frontsheet_needs_review": frontsheet.needs_manual_review,
            "frontsheet_teacher_marks": frontsheet.teacher_marks,
            "frontsheet_solver_notes": frontsheet.solver_notes,
            "frontsheet_raw": raw_fs_preview,
        })
        meta_file.write_text(json.dumps(metadata, indent=2))

        # ── Layer 2: Global Booklet Page-Mapper (Canonical 1-based Page 1..N) ───
        update_status(
            submission_id, "ocr_in_progress",
            f"Mapping {len(page_files)} script pages globally to rubric questions…", 1, total_pages,
        )
        is_aam = subject_id == "aam"
        is_dev = subject_id == "dev"
        vlm_pages = page_files
        blank_pages_set = set()
        if is_dev:
            prep_info = preprocess_script_pages(
                page_files,
                out_dir=sub_dir / "preprocessed",
                max_short=DEV_MAX_IMAGE_SHORT_SIDE,
                max_long=DEV_MAX_IMAGE_LONG_SIDE,
            )
            vlm_pages = prep_info["processed_pages"]
            blank_pages_set = set(prep_info["blank_pages"])
            if blank_pages_set or prep_info["locally_rotated"]:
                print(
                    f"[Preprocess-DEV] Truly blank skipped={sorted(blank_pages_set)} | "
                    f"local_rotations={prep_info['locally_rotated']}"
                )

        aam_mapping_table: List[Dict[str, Any]] = []
        aam_map_by_q: Dict[str, Dict[str, Any]] = {}
        dev_mapping_table: List[Dict[str, Any]] = []
        dev_map_by_q: Dict[str, Dict[str, Any]] = {}
        if is_aam:
            routed, route_summary, active_count, aam_mapping_table = map_aam_booklet_pages(
                page_files,
                rubric_data=rubric_data,
                frontsheet_marks=frontsheet.teacher_marks,
                cache_path=sub_dir / "v2_cache.json",
            )
            aam_map_by_q = {str(m["question_no"]): m for m in aam_mapping_table if m.get("question_no")}
        elif is_dev:
            routed, route_summary, active_count, dev_mapping_table = map_dev_booklet_pages(
                vlm_pages,
                rubric_data=rubric_data,
                frontsheet_marks=frontsheet.teacher_marks,
                cache_path=sub_dir / "v2_cache.json",
                blank_pages=blank_pages_set,
            )
            dev_map_by_q = {str(m["question_no"]): m for m in dev_mapping_table if m.get("question_no")}
        else:
            routed, route_summary, active_count = map_booklet_pages(
                page_files, rubric_data=rubric_data, cache_path=sub_dir / "v2_cache.json"
            )
        active_answer_pages = vlm_pages[1:active_count] if is_dev else page_files[1:active_count]

        # ── Layer 3: Rubric-Conditioned Multimodal Grading ────────────────────────
        if is_aam:
            active_questions = select_aam_questions_to_evaluate(rubric_data, frontsheet, routed)
        elif is_dev:
            active_questions = select_dev_questions_to_evaluate(rubric_data, frontsheet, routed)
        else:
            active_questions = _select_active_questions(rubric_data, frontsheet, routed)
        total_q = len(active_questions)
        update_status(
            submission_id, "grading_in_progress",
            f"Grading {total_q} questions with direct multimodal evaluation…", 0, total_q,
        )

        def eval_q(q_def: Dict[str, Any]) -> QuestionResult:
            q_no = str(q_def["question_no"])
            max_m = float(q_def["max_marks"])
            orig_m = float(frontsheet.teacher_marks.get(q_no, 0.0))

            q_route = routed.get(q_no, {})
            linked_imgs = q_route.get("page_images") or []
            linked_pnums = q_route.get("page_numbers") or []

            if is_aam:
                return grade_aam_question(
                    question_no=q_no,
                    subject=rubric_data["subject_name"],
                    max_marks=max_m,
                    original_marks=orig_m,
                    rubric_def=q_def,
                    mapping_entry=aam_map_by_q.get(q_no, q_route),
                    page_image_paths=linked_imgs,
                    page_numbers=linked_pnums,
                    mark_gap_threshold=MARK_GAP_THRESHOLD,
                )

            if is_dev:
                return grade_dev_question(
                    question_no=q_no,
                    subject=rubric_data["subject_name"],
                    max_marks=max_m,
                    original_marks=orig_m,
                    rubric_def=q_def,
                    mapping_entry=dev_map_by_q.get(q_no, q_route),
                    page_image_paths=linked_imgs,
                    page_numbers=linked_pnums,
                    mark_gap_threshold=MARK_GAP_THRESHOLD,
                )

            if not linked_imgs:
                # Never silently zero an attempted question: if the teacher awarded
                # marks on the front sheet but no page was mapped to this question,
                # route it to human review instead of an automatic 0.0.
                if orig_m > 0.0:
                    return QuestionResult(
                        question_no=q_no,
                        subject=rubric_data["subject_name"],
                        max_marks=max_m,
                        original_marks=orig_m,
                        suggested_marks=0.0,
                        flag="low_confidence_review",
                        transcribed_answer="REQUIRES_HUMAN_REVIEW: Teacher awarded marks but no pages mapped to this question.",
                        ocr_confidence=0.0,
                        highlighted_matches=[],
                        highlighted_gaps=[
                            HighlightedGap(expected_concept=p.get("description", ""), status="missing_or_incorrect")
                            for p in q_def.get("predicates", [])
                        ],
                        justification=f"Q{q_no} flagged for human review: Teacher awarded {orig_m}M but question was not mapped to any page (0.0 marks proposed).",
                        atomic_breakdown=[{
                            "predicate_id": p["id"],
                            "description": p.get("description", ""),
                            "weight": float(p.get("weight", 1.0)),
                            "earned_marks": 0.0,
                            "score_fraction": 0.0,
                            "passed": False,
                            "confidence": 0.0,
                            "evidence_text": "Mapping uncertain across script",
                        } for p in q_def.get("predicates", [])],
                        compiler_diagnostics={"syntax_valid": False, "mode": "mapping_uncertain"},
                        evaluation_stage="requires_human_review",
                        discrepancy_score=round(float(orig_m), 2),
                        correct_model_answer=q_def.get("correct_model_answer"),
                        verification_status="requires_human_review",
                        reasoning=f"Teacher awarded {orig_m}M but no answer pages were mapped to Q{q_no}; requires human verification.",
                        needs_review=True,
                        review_reasons=[f"Teacher awarded {orig_m}M but no pages mapped to Q{q_no}."],
                    )
                return build_blank_question_result(
                    question_no=q_no,
                    subject=rubric_data["subject_name"],
                    max_marks=max_m,
                    original_marks=orig_m,
                    rubric_def=q_def,
                    evaluation_stage="not_attempted",
                    transcribed_answer="Not Attempted (no pages mapped for this question).",
                    justification=f"Not Attempted: Question {q_no} was not mapped to any page in this booklet (0.0 marks).",
                    verification_status="not_attempted",
                )

            return grade_question_multimodal(
                question_no=q_no,
                subject=rubric_data["subject_name"],
                max_marks=max_m,
                original_marks=orig_m,
                rubric_def=q_def,
                page_image_paths=linked_imgs,
                page_numbers=linked_pnums,
                mark_gap_threshold=MARK_GAP_THRESHOLD,
            )

        question_results: List[QuestionResult] = []
        completed_q = 0
        budget_hit_msg: Optional[str] = None
        if is_dev:
            # DEV Two-Phase Pipeline:
            # Phase A (Stage 2 Blind Read) -> Regex/Header Bleed Split & Merge -> Phase B (Stage 3 Text-Only Judge)
            def extract_dev_q(q_def: Dict[str, Any]) -> Dict[str, Any]:
                q_no = str(q_def["question_no"])
                q_route = routed.get(q_no, {})
                return extract_dev_question_blind(
                    question_no=q_no,
                    subject=rubric_data["subject_name"],
                    max_marks=float(q_def["max_marks"]),
                    original_marks=float(frontsheet.teacher_marks.get(q_no, 0.0)),
                    rubric_def=q_def,
                    mapping_entry=dev_map_by_q.get(q_no, q_route),
                    page_image_paths=q_route.get("page_images") or [],
                    page_numbers=q_route.get("page_numbers") or [],
                )

            dev_bundles: Dict[str, Dict[str, Any]] = {}
            ext_pool = concurrent.futures.ThreadPoolExecutor(max_workers=2)
            ext_futs = {submit_with_context(ext_pool, extract_dev_q, q): q for q in active_questions}
            try:
                for fut in concurrent.futures.as_completed(ext_futs, timeout=180):
                    q_def = ext_futs[fut]
                    qno_str = str(q_def["question_no"])
                    try:
                        dev_bundles[qno_str] = fut.result()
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
                            justification=f"Question OCR error: {qe}",
                            evaluation_stage="grader_error",
                        ))
            except concurrent.futures.TimeoutError:
                for fut, q_def in ext_futs.items():
                    qno_str = str(q_def["question_no"])
                    if qno_str not in dev_bundles:
                        fut.cancel()
                        question_results.append(QuestionResult(
                            question_no=qno_str,
                            subject=rubric_data["subject_name"],
                            max_marks=float(q_def["max_marks"]),
                            original_marks=float(frontsheet.teacher_marks.get(qno_str, 0.0)),
                            suggested_marks=0.0,
                            flag="recheck_recommended",
                            justification="Timed out waiting for OpenAI OCR response.",
                            evaluation_stage="timeout_fallback",
                        ))
            finally:
                ext_pool.shutdown(wait=False, cancel_futures=True)

            rubric_idx_map = {str(q["question_no"]): idx for idx, q in enumerate(active_questions)}
            ordered_qs = sorted(
                dev_bundles.keys(),
                key=lambda qn: (min(dev_bundles[qn].get("used_page_nums") or [999]), rubric_idx_map.get(qn, 999)),
            )
            split_and_merge_leading_bleed(dev_bundles, ordered_qs)

            judge_pool = concurrent.futures.ThreadPoolExecutor(max_workers=2)
            judge_futs = {
                submit_with_context(judge_pool, grade_dev_question_from_extract, dev_bundles[qn], MARK_GAP_THRESHOLD): qn
                for qn in ordered_qs
            }
            done_qnos = set()
            try:
                for fut in concurrent.futures.as_completed(judge_futs, timeout=180):
                    qno_str = judge_futs[fut]
                    q_def = next((q for q in active_questions if str(q["question_no"]) == qno_str), {"max_marks": 10.0})
                    done_qnos.add(qno_str)
                    try:
                        question_results.append(fut.result())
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
                for fut, qno_str in judge_futs.items():
                    if qno_str not in done_qnos:
                        fut.cancel()
                        q_def = next((q for q in active_questions if str(q["question_no"]) == qno_str), {"max_marks": 10.0})
                        question_results.append(QuestionResult(
                            question_no=qno_str,
                            subject=rubric_data["subject_name"],
                            max_marks=float(q_def["max_marks"]),
                            original_marks=float(frontsheet.teacher_marks.get(qno_str, 0.0)),
                            suggested_marks=0.0,
                            flag="recheck_recommended",
                            justification="Timed out waiting for OpenAI grading response.",
                            evaluation_stage="timeout_fallback",
                        ))
            finally:
                judge_pool.shutdown(wait=False, cancel_futures=True)
        else:
            executor = concurrent.futures.ThreadPoolExecutor(max_workers=2 if is_aam else 6)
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

        aam_validation_summary = None
        aam_review_questions = None
        dev_validation_summary = None
        dev_review_questions = None
        if is_aam:
            question_results, or_best_notes = resolve_aam_or_best_of_attempted(
                question_results=question_results,
                rubric_data=rubric_data,
                frontsheet_total=frontsheet.total_teacher_marks,
            )
            question_results, aam_validation_summary, aam_review_questions = validate_aam_results(
                question_results=question_results,
                rubric_data=rubric_data,
                mapping_table=aam_mapping_table,
                all_pages=page_files[:active_count],
                mark_gap_threshold=MARK_GAP_THRESHOLD,
                allow_recheck=(not budget_hit_msg),
            )
            if or_best_notes and isinstance(aam_validation_summary, dict):
                aam_validation_summary["or_best_of_decisions"] = or_best_notes
            for qr in question_results:
                if qr.question_no in budget_flags:
                    qr.flag = "budget_exceeded"
            recheck_count = sum(
                1 for qr in question_results
                if qr.flag in ("recheck_recommended", "low_confidence_review", "low_ocr_confidence_review", "budget_exceeded") or qr.needs_review
            )
        elif is_dev:
            question_results, dev_best_notes = resolve_dev_best_k_choices(
                question_results=question_results,
                rubric_data=rubric_data,
                frontsheet_total=frontsheet.total_teacher_marks,
            )
            question_results, dev_validation_summary, dev_review_questions = validate_dev_results(
                question_results=question_results,
                rubric_data=rubric_data,
                mapping_table=dev_mapping_table,
                all_pages=vlm_pages[:active_count],
                mark_gap_threshold=MARK_GAP_THRESHOLD,
                allow_recheck=(not budget_hit_msg),
            )
            if dev_best_notes and isinstance(dev_validation_summary, dict):
                dev_validation_summary["best_k_decisions"] = dev_best_notes
            for qr in question_results:
                if qr.question_no in budget_flags:
                    qr.flag = "budget_exceeded"
            recheck_count = sum(
                1 for qr in question_results
                if qr.flag in ("recheck_recommended", "low_confidence_review", "low_ocr_confidence_review", "budget_exceeded") or qr.needs_review
            )

        suggested_total = round(sum(qr.suggested_marks for qr in question_results if not qr.is_extra), 1)
        original_total = round(frontsheet.total_teacher_marks, 1)

        # Wrong-rubric alarm: teacher awarded substantial marks but the AI
        # suggested near-zero overall — the signature of grading against the
        # wrong subject's rubric (e.g. frontsheet course-code misread). Surface
        # loudly for human verification instead of silently trusting garbage.
        subject_mismatch_suspected = bool(
            original_total >= 10
            and suggested_total <= 0.15 * original_total
            and not budget_hit_msg
        )
        if subject_mismatch_suspected:
            print(
                f"[Pipeline] WARNING possible subject mismatch for {submission_id}: "
                f"teacher={original_total} suggested={suggested_total} (rubric={subject_id})"
            )

        aam_strict_report = None
        dev_strict_report = None
        if is_aam:
            aam_strict_report = build_aam_strict_json_report(
                question_results=question_results,
                mapping_table=aam_mapping_table,
                final_total_marks=suggested_total,
            )
            (sub_dir / "aam_evaluation.json").write_text(json.dumps(aam_strict_report, indent=2))
        elif is_dev:
            dev_strict_report = build_dev_strict_json_report(
                question_results=question_results,
                mapping_table=dev_mapping_table,
                final_total_marks=suggested_total,
            )
            (sub_dir / "dev_evaluation.json").write_text(json.dumps(dev_strict_report, indent=2))

        transcript_parts = [f"=== Page Routing Summary ===\n{route_summary}"]
        for qr in question_results:
            transcript_parts.append(f"[{qr.question_no}] {qr.transcribed_answer}")
        (sub_dir / "transcript.txt").write_text("\n\n".join(transcript_parts))

        script_cost_summary = active_meter.get_script_cost_summary(submission_id)
        usage_agg = summarize_usage_jsonl(active_meter.usage_path)
        script_cost_summary["by_stage"] = usage_agg.get("by_stage", {})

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
            max_total_marks=round(sum(float(q.max_marks) for q in question_results if not q.is_extra), 1) if (is_aam or is_dev) else None,
            page_mapping_table=(aam_mapping_table if is_aam else (dev_mapping_table if is_dev else None)),
            human_review_questions=(aam_review_questions if is_aam else (dev_review_questions if is_dev else None)),
            validation_summary=(aam_validation_summary if is_aam else (dev_validation_summary if is_dev else None)),
            aam_strict_report=aam_strict_report if is_aam else None,
            dev_strict_report=dev_strict_report if is_dev else None,
            cost_summary=script_cost_summary,
            subject_mismatch_suspected=subject_mismatch_suspected,
        )

        # Atomic write: write to a temp file then rename so a crash mid-write can
        # never leave a corrupt/partial result.json (keeps /status and /results consistent).
        result_path = sub_dir / "result.json"
        tmp_result = sub_dir / "result.json.tmp"
        tmp_result.write_text(report.model_dump_json(indent=2))
        tmp_result.replace(result_path)

        # Persist to the SQLite store (versioned) so graded papers survive for
        # analytics and re-evaluation. Never let a DB hiccup fail the evaluation.
        try:
            from backend.app.services.repository import save_evaluation as _db_save_evaluation
            _db_save_evaluation(
                report.model_dump(),
                page_files=[p.name for p in page_files],
                cost_usd=script_cost_summary.get("cost_usd") if isinstance(script_cost_summary, dict) else None,
                status="budget_exceeded" if budget_hit_msg else "completed",
            )
        except Exception as _db_err:
            print(f"[Pipeline] DB persist skipped for {submission_id}: {_db_err}")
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
            print(format_usage_summary(usage_agg, meter=active_meter))
        return {"submission_id": submission_id, "original_total": original_total, "suggested_total": suggested_total, "cost_summary": script_cost_summary}

    except BudgetExceededError as be:
        update_status(submission_id, "budget_exceeded", f"Stopped at budget cap: {be}")
        if owns_meter:
            print(format_usage_summary(summarize_usage_jsonl(active_meter.usage_path), meter=active_meter))
        return {"submission_id": submission_id, "status": "budget_exceeded", "error": str(be)}
    except Exception as e:
        import traceback
        traceback.print_exc()
        update_status(submission_id, "failed", f"Pipeline error: {str(e)}")
        return None
    finally:
        reset_call_scope(scope_toks)
        reset_active_meter(meter_tok)
