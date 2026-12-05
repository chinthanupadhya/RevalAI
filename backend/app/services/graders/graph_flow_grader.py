# backend/app/services/graders/graph_flow_grader.py
"""
Blind Two-Step Graph & Network Flow Grader (`eval_mode == "graph_flow"`)
=========================================================================
Handles Residual Graphs, Bipartite Matching Networks, and Ford-Fulkerson / Min-Cut.
Enforces strict scheme grounding: if no graph/edges were drawn, graph predicates score 0.
"""

from typing import Dict, Any, List, Optional

from backend.app.schemas.submission import QuestionResult
from backend.app.services.graders.common import run_diagram_cascade


_GRAPH_FLOW_PROMPT = """You are a university Algorithms examiner grading a FLOW NETWORK / GRAPH answer for Question {question_no}: {topic}.
Below is a BLIND literal extraction of ONLY what the student physically drew and wrote (never invent missing elements):

BLIND EXTRACTED GRAPH & STEPS:
{blind_diagram_json}

BENCHMARK MODEL ANSWER:
{benchmark}

RUBRIC PREDICATES (Total Marks: {max_marks}):
{predicates_json}

STRICT GRADING RULES:
1. Grade STRICTLY from the BLIND EXTRACTED GRAPH & STEPS above.
2. If the student did NOT draw a graph (`nodes` and `edges` empty), assign `score_fraction: 0.0` to graph/diagram predicates — NEVER award graph marks for prose alone.
3. For Residual Graphs: verify BOTH forward remaining capacities AND backward residual edges (e.g., positive flow `4/12` creates forward `8` and backward `4`). If the student only drew flow values (`7/12`) instead of residual capacities (`8`, `4`), deduct proportionally (`score_fraction <= 0.4` on capacities).
4. For Bipartite Matching & Ford-Fulkerson: credit super-source `S` / super-sink `T`, unit capacities, augmenting paths, Max Flow value, and Min-Cut edges strictly as present in the blind extract.

Return ONLY STRICT JSON:
{{
  "predicates": [
    {{
      "predicate_id": "...",
      "score_fraction": 0.5,
      "passed": false,
      "confidence": 0.9,
      "evidence": "<cite ONLY literal nodes/edges/paths/totals from the blind extract above>"
    }}
  ],
  "reasoning": "<1-2 sentence summary based strictly on the blind extract>"
}}"""


def grade_graph_flow_question(
    question_no: str,
    subject: str,
    max_marks: float,
    original_marks: float,
    rubric_def: Dict[str, Any],
    page_image_paths: Optional[List[str]] = None,
    pre_blind_data: Optional[Dict[str, Any]] = None,
    subject_id: str = "aam",
) -> QuestionResult:
    """Grades a handwritten graph / flow-network question via blind two-step evaluation."""
    return run_diagram_cascade(
        prompt_template=_GRAPH_FLOW_PROMPT,
        grader_label="GraphFlowGrader",
        transcript_prefix="Graph / Flow Diagram",
        default_reasoning="Evaluated via blind graph & flow extraction.",
        question_no=question_no,
        subject=subject,
        max_marks=max_marks,
        original_marks=original_marks,
        rubric_def=rubric_def,
        page_image_paths=page_image_paths,
        use_return_bus=False,
        pre_blind_data=pre_blind_data,
        diagram_mode="graph_flow",
        subject_id=subject_id,
    )
