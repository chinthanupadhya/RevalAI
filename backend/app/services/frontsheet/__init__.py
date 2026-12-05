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
        try:
            raw_marks[str(qid).strip()] = float(val)
        except (TypeError, ValueError):
            raw_marks[str(qid).strip()] = 0.0

    raw_gt = (
        marks_table_raw.get("grand_total")
        or marks_table_raw.get("Grand_Total")
        or marks_table_raw.get("total")
        or data.get("grand_total")
        or data.get("total_teacher_marks")
    )
    try:
        parsed_gt = float(raw_gt) if raw_gt is not None else None
    except (TypeError, ValueError):
        parsed_gt = None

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


__all__ = [
    "FrontSheetResult",
    "parse_front_sheet",
    "detect_student_boundaries",
    "extract_frontsheet_grid",
    "solve_marks_grid",
]
