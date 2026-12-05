# backend/app/services/graders/dp_table_grader.py
"""
Blind Two-Step DP Table & Algorithm Grader (`eval_mode == "dp_table_algorithm"`)
================================================================================
Handles Rod-Cutting, Egg Drop, Matrix-Chain (m & s tables), Edit Distance, and LIS.
Excludes struck-through rough tables and requires non-empty extracted algorithms/tables
before awarding full credit.
"""

from typing import Dict, Any, List, Optional

from backend.app.schemas.submission import QuestionResult
from backend.app.services.graders.common import run_diagram_cascade


_DP_TABLE_PROMPT = """You are a university Algorithms examiner grading a DYNAMIC PROGRAMMING TABLE & ALGORITHM answer for Question {question_no}: {topic}.
Below is a BLIND literal extraction of ONLY the active (un-struck) tables, recurrence/algorithm lines, final answers, and complexities written by the student:

BLIND EXTRACTED DP SOLUTION:
{blind_diagram_json}

BENCHMARK MODEL ANSWER:
{benchmark}

RUBRIC PREDICATES (Total Marks: {max_marks}):
{predicates_json}

STRICT GRADING RULES:
1. Grade STRICTLY from the BLIND EXTRACTED DP SOLUTION above. Ignore any omitted sections.
2. If `recurrence_and_algorithm` is empty (student solved the table/problem but omitted the algorithm/pseudocode), award `0.0` on the algorithm predicate — award proportional marks ONLY for the predicates actually present (e.g. DP tables, optimal answer, complexity).
3. If `tables` is empty and a DP table predicate is evaluated, award `0.0` on that table predicate.
4. Accept valid bottom-up DP representations (e.g. 2D Rod-Cutting table `DP[i][n] = max(DP[top], DP[n-i]+P[i])` giving `15`, or 1D `R[i]` table) when mathematically equivalent to the scheme!
5. Verify numerical accuracy of matrix cells (`m[i,j]`, `s[i,j]`, `EditDistance` final cell `5`, `RodCutting` max `15`, `LIS` `10->22->33->50`) and Big-O complexity (`O(n^2)`, `O(n^3)`).

Return ONLY STRICT JSON:
{{
  "predicates": [
    {{
      "predicate_id": "...",
      "score_fraction": 0.5,
      "passed": false,
      "confidence": 0.9,
      "evidence": "<cite ONLY literal tables/formulas/answers from the blind extract above>"
    }}
  ],
  "reasoning": "<1-2 sentence summary based strictly on the blind extract>"
}}"""


def grade_dp_table_question(
    question_no: str,
    subject: str,
    max_marks: float,
    original_marks: float,
    rubric_def: Dict[str, Any],
    page_image_paths: Optional[List[str]] = None,
    pre_blind_data: Optional[Dict[str, Any]] = None,
    subject_id: str = "aam",
) -> QuestionResult:
    """Grades a handwritten DP table & algorithm question via blind two-step evaluation."""
    return run_diagram_cascade(
        prompt_template=_DP_TABLE_PROMPT,
        grader_label="DPTableGrader",
        transcript_prefix="DP Table & Algorithm",
        default_reasoning="Evaluated via blind DP table & algorithm extraction.",
        question_no=question_no,
        subject=subject,
        max_marks=max_marks,
        original_marks=original_marks,
        rubric_def=rubric_def,
        page_image_paths=page_image_paths,
        use_return_bus=False,
        pre_blind_data=pre_blind_data,
        diagram_mode="dp_table_algorithm",
        subject_id=subject_id,
    )
