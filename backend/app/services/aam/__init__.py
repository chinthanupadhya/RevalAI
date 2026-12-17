# backend/app/services/aam/__init__.py
"""
Isolated Advanced Algorithms (AAM / 23CS5PEAAM) Evaluation Pipeline.
Kept separate from OOM so OOM evaluation behavior remains untouched.
"""

from backend.app.services.aam.aam_mapper import map_aam_booklet_pages
from backend.app.services.aam.aam_grader import grade_aam_question
from backend.app.services.aam.aam_validator import (
    build_aam_strict_json_report,
    resolve_aam_or_best_of_attempted,
    select_aam_questions_to_evaluate,
    validate_aam_results,
)

__all__ = [
    "map_aam_booklet_pages",
    "grade_aam_question",
    "select_aam_questions_to_evaluate",
    "resolve_aam_or_best_of_attempted",
    "validate_aam_results",
    "build_aam_strict_json_report",
]
