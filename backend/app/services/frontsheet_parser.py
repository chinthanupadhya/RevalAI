# backend/app/services/frontsheet_parser.py
"""
Backwards-compatible facade for Layer 1 Front-Sheet parsing.
Delegates to `backend.app.services.frontsheet`.
"""

from backend.app.services.frontsheet import (
    FrontSheetResult,
    parse_front_sheet,
    detect_student_boundaries,
    extract_frontsheet_grid,
    solve_marks_grid,
)

__all__ = [
    "FrontSheetResult",
    "parse_front_sheet",
    "detect_student_boundaries",
    "extract_frontsheet_grid",
    "solve_marks_grid",
]
