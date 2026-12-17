# backend/app/services/frontsheet/__init__.py
"""
Layer 1: Front Sheet Ground-Truth Anchor
=========================================
Combines structured 6x5 Grid OCR (`grid_extractor.py`) with pure Python
arithmetic & domain validation (`arithmetic_solver.py`).
"""

import re
from pathlib import Path
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass, field

from backend.app.services.frontsheet.grid_extractor import extract_frontsheet_grid
from backend.app.services.frontsheet.arithmetic_solver import solve_marks_grid, build_part_caps_from_rubric


@dataclass
class FrontSheetResult:
    """Immutable ground truth extracted from the teacher-stamped CIE front sheet."""
    detected: bool = False
    student_name: str = "Unknown"
    usn: str = ""
    course_title: str = ""
    course_code: str = ""
    section: str = ""
    booklet_number: str = ""
    teacher_marks: Dict[str, float] = field(default_factory=dict)
    total_teacher_marks: float = 0.0
    max_marks: float = 50.0
    page_index: int = 0
    raw_extraction: str = ""
    parse_error: Optional[str] = None
    needs_manual_review: bool = False
    solver_notes: List[str] = field(default_factory=list)


def _parse_mark_value(val, default_none: bool = False):
    """Parses numeric marks or handwritten expressions like '8+1', '8+1=9', '4 (arrow)', '9/10' -> float."""
    if val is None or isinstance(val, bool):
        return None if default_none else 0.0
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    if not s or s.lower() in ("null", "none", "nan", "-", "--", "na", "n/a"):
        return None if default_none else 0.0
    if "=" in s:
        rhs = s.split("=")[-1].strip()
        parsed_rhs = _parse_mark_value(rhs, default_none=True)
        if parsed_rhs is not None:
            return parsed_rhs
        s = s.split("=")[0].strip()
    if "+" in s:
        parts = [p.strip() for p in s.split("+")]
        nums = []
        ok = True
        for p in parts:
            if not p:
                continue
            m = re.match(r"^(\d+(?:\.\d+)?)", p)
            if m:
                nums.append(float(m.group(1)))
            else:
                ok = False
                break
        if ok and nums:
            return round(sum(nums), 2)
    slash_m = re.match(r"^(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)", s)
    if slash_m:
        num, den = float(slash_m.group(1)), float(slash_m.group(2))
        if den > 0 and num <= den:
            return num
    lead_m = re.match(r"^(\d+(?:\.\d+)?)(?:\s*\([^)]*\)|[*✓✔↑↓]+|\s+.*)?$", s)
    if lead_m:
        try:
            return float(lead_m.group(1))
        except ValueError:
            pass
    try:
        return float(s)
    except (TypeError, ValueError):
        return None if default_none else 0.0


def parse_front_sheet(
    image_path: str,
    page_index: int = 0,
    part_max_caps: Optional[Dict[str, float]] = None,
) -> FrontSheetResult:
    """Parses a BMSCE CIE front-sheet image and solves the 6x5 marks grid."""
    result = FrontSheetResult(page_index=page_index)

    if not Path(image_path).exists():
        result.parse_error = f"Image file not found: {image_path}"
        return result

    try:
        data, raw = extract_frontsheet_grid(image_path)
        result.raw_extraction = raw
    except Exception as e:
        result.parse_error = f"Vision API error: {e}"
        return result

    if data.get("error") == "not_a_frontsheet":
        result.detected = False
        return result

    result.detected = True
    result.student_name = str(data.get("student_name", "Unknown")).strip() or "Unknown"
    result.usn = str(data.get("usn", "")).strip().upper()
    result.course_title = str(data.get("course_title", "")).strip()
    result.course_code = str(data.get("course_code", "")).strip().upper()
    result.section = str(data.get("section", "")).strip()
    result.booklet_number = str(data.get("booklet_number", "")).strip()

    marks_table_raw = data.get("marks_table", {})
    raw_marks: Dict[str, float] = {}
    for qid, val in marks_table_raw.items():
        raw_marks[str(qid).strip()] = _parse_mark_value(val)

    raw_gt = (
        marks_table_raw.get("grand_total")
        or marks_table_raw.get("Grand_Total")
        or marks_table_raw.get("total")
        or data.get("grand_total")
        or data.get("total_teacher_marks")
    )
    parsed_gt = _parse_mark_value(raw_gt, default_none=True)

    solved_marks, final_total, needs_review, notes = solve_marks_grid(
        raw_marks, grand_total=parsed_gt, part_max_caps=part_max_caps
    )
    for note in notes:
        print(f"[FrontSheetSolver] {note}")

    result.teacher_marks = solved_marks
    result.total_teacher_marks = final_total
    result.needs_manual_review = needs_review
    result.solver_notes = notes
    return result


def detect_student_boundaries(
    page_image_paths: List[str],
    single_paper: bool = True,
    part_max_caps: Optional[Dict[str, float]] = None,
) -> List[Tuple[int, FrontSheetResult]]:
    """
    In single-paper mode (default), ONLY Page 0 is parsed as the front sheet
    so lined answer pages can never trigger a false student boundary.
    """
    if not page_image_paths:
        return [(0, FrontSheetResult(detected=False, parse_error="No pages supplied."))]

    if single_paper:
        fs = parse_front_sheet(page_image_paths[0], page_index=0, part_max_caps=part_max_caps)
        return [(0, fs)]

    boundaries: List[Tuple[int, FrontSheetResult]] = []
    for idx, img_path in enumerate(page_image_paths):
        fs = parse_front_sheet(img_path, page_index=idx, part_max_caps=part_max_caps)
        if fs.detected:
            boundaries.append((idx, fs))

    if not boundaries:
        boundaries.append((
            0,
            FrontSheetResult(
                detected=False,
                page_index=0,
                parse_error="No CIE front sheet detected in any page of this submission.",
            ),
        ))
    return boundaries


def re_solve_frontsheet_with_rubric(
    frontsheet: FrontSheetResult,
    rubric_data: Dict,
) -> FrontSheetResult:
    """
    Pure-Python (0 API calls) re-solve of raw Layer 1 grid marks when the cover
    sheet's stamped course_code resolves to a rubric with different max-mark caps
    (e.g., DEV where 2a and 2b are 10M instead of 5M, and 2d does not exist).
    """
    import json
    if not frontsheet.detected or not frontsheet.raw_extraction:
        return frontsheet
    try:
        data = json.loads(frontsheet.raw_extraction)
    except Exception:
        return frontsheet
    marks_table_raw = dict(data.get("marks_table") or {})
    if isinstance(data.get("row_totals"), dict):
        for k, v in data["row_totals"].items():
            marks_table_raw.setdefault(k, v)
    if not marks_table_raw:
        return frontsheet
    raw_marks: Dict[str, float] = {}
    for qid, val in marks_table_raw.items():
        raw_marks[str(qid).strip()] = _parse_mark_value(val)
    raw_gt = (
        marks_table_raw.get("grand_total")
        or marks_table_raw.get("Grand_Total")
        or marks_table_raw.get("total")
        or data.get("grand_total")
        or data.get("total_teacher_marks")
    )
    parsed_gt = _parse_mark_value(raw_gt, default_none=True)

    caps = build_part_caps_from_rubric(rubric_data)
    enforce_oom = True if not caps else ("2d" in caps)
    solved_marks, final_total, needs_review, notes = solve_marks_grid(
        raw_marks,
        grand_total=parsed_gt,
        enforce_oom_layout=enforce_oom,
        part_max_caps=caps,
    )
    frontsheet.teacher_marks = solved_marks
    frontsheet.total_teacher_marks = final_total
    frontsheet.needs_manual_review = needs_review
    frontsheet.solver_notes = notes
    return frontsheet


__all__ = [
    "FrontSheetResult",
    "parse_front_sheet",
    "re_solve_frontsheet_with_rubric",
    "detect_student_boundaries",
    "extract_frontsheet_grid",
    "solve_marks_grid",
    "build_part_caps_from_rubric",
]
