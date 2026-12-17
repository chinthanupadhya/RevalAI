# backend/app/services/graders/class_diagram_grader.py
"""
Layer 3C: Blind Two-Step UML Class Diagram Grader (`3b`, `4b`)
=============================================================
Step A (Blind Read): extracts literal class boxes, stereotypes, relationships,
  line styles, diamond types, and arrowheads via `extract_blind_evidence`.
Step B (Text-Only Rubric Comparison): grades strictly from the blind extract.
"""

from typing import Dict, Any, List, Optional

from backend.app.schemas.submission import QuestionResult
from backend.app.services.graders.common import run_diagram_cascade


_CLASS_DIAGRAM_PROMPT = """You are a university UML examiner grading a UML CLASS DIAGRAM for Question {question_no}: {topic}.
Below is a BLIND literal extraction of ONLY what the student physically drew (never invent missing elements):

BLIND EXTRACTED DIAGRAM:
{blind_diagram_json}

BENCHMARK MODEL ANSWER:
{benchmark}

RUBRIC PREDICATES (Total Marks: {max_marks}):
{predicates_json}

STRICT GRADING RULES:
1. Grade STRICTLY from the BLIND EXTRACTED DIAGRAM (`nodes`, `edges`, `classes`, `relationships`) covering all four quadrants — NEVER invent `Enrollment` / `SectionTeaching` if absent from the blind extract!
2. Treat entity names as singularized/lemmatized (`Users` == `User`, `Courses` == `Course`, `Sections` == `Section`, `Students` == `Student`, `Professors` == `Professor`, `Enroll` == `Enrollment`, `Assigned` == `SectionTeaching`) and treat edge direction (`source -> target` vs `target -> source`) symmetrically when checking `hollow_triangle` inheritance, `filled_diamond` composition, and `dashed` association class links!
3. Deduct proportionally only when UML syntax is genuinely wrong or missing:
   - Missing `Enrollment` / `SectionTeaching` association classes with dashed lines (`line_style: "dashed"`) -> low/0 score on `P_4b_assoc_classes` (0.0 if neither association class exists; 0.25–0.4 if role/date attributes were only placed inside `User`/`Student`/`Teacher` instead).
   - Wrong arrowheads (`arrowhead: "diamond"` instead of `"hollow_triangle"` for Student/Professor -> User, or missing `<<abstract>>`) -> deduct (`score_fraction <= 0.6`).
   - Hollow diamond instead of filled diamond on Department-Course / Course-Section -> deduct (`score_fraction <= 0.75`).
   - Accept `*` and `0..*` and `1..*`/`1..N` as valid "many" multiplicities.

Return ONLY STRICT JSON:
{{
  "predicates": [
    {{
      "predicate_id": "...",
      "score_fraction": 0.5,
      "passed": false,
      "confidence": 0.9,
      "evidence": "<cite ONLY literal classes/relationships from the blind extracted diagram above>"
    }}
  ],
  "reasoning": "<1-2 sentence summary based strictly on the blind diagram extract>"
}}"""


def grade_class_diagram_question(
    question_no: str,
    subject: str,
    max_marks: float,
    original_marks: float,
    rubric_def: Dict[str, Any],
    page_image_paths: Optional[List[str]] = None,
    pre_blind_data: Optional[Dict[str, Any]] = None,
) -> QuestionResult:
    """Grades a handwritten UML class diagram question via the blind two-step diagram cascade."""
    return run_diagram_cascade(
        prompt_template=_CLASS_DIAGRAM_PROMPT,
        grader_label="ClassDiagramGrader",
        transcript_prefix="UML Class Diagram",
        default_reasoning="Evaluated against UML class diagram rubric.",
        question_no=question_no,
        subject=subject,
        max_marks=max_marks,
        original_marks=original_marks,
        rubric_def=rubric_def,
        page_image_paths=page_image_paths,
        use_return_bus=False,
        pre_blind_data=pre_blind_data,
    )
