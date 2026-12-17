# backend/app/services/graders/state_machine_grader.py
"""
Layer 3B: Blind Two-Step State Machine Diagram Grader (`2b`, `3a`, `4a`)
========================================================================
Step A (Blind Read): extracts literal states, transitions, do/entry activities,
  and return paths via `extract_blind_evidence("state_machine", ...)`.
Step B (Text-Only Rubric Comparison): grades strictly from the blind extract,
  applying fair natural-language & question-prompt equivalences (`synonyms.py`).
"""

from typing import Dict, Any, List, Optional

from backend.app.schemas.submission import QuestionResult
from backend.app.services.graders.common import run_diagram_cascade


_STATE_MACHINE_PROMPT = """You are a university UML examiner grading a STATE MACHINE diagram for Question {question_no}: {topic}.
Below is a BLIND literal extraction of ONLY what the student physically drew (never invent missing elements):

BLIND EXTRACTED DIAGRAM:
{blind_diagram_json}

BENCHMARK MODEL ANSWER:
{benchmark}

RUBRIC PREDICATES (Total Marks: {max_marks}):
{predicates_json}

STRICT GRADING RULES:
1. Grade STRICTLY from the BLIND EXTRACTED DIAGRAM above. NEVER invent or award credit for textbook identifiers (`do/monitorMotion`, `do/streamVideo`, `turnOnLight`) unless they are explicitly present in the blind extract!
2. If NO `do/` or `entry/` activities are written inside state ovals on the page (check near the bottom curve inside ovals carefully), `P_2b_do_activities` MUST get `score_fraction: 0.0`.
3. Accept natural-language equivalents AND fuse diagram abbreviations with the student's `accompanying_text` in the blind extract above:
   - If the diagram uses an acronym/shorthand (e.g., `ToL`) and `accompanying_text` explains `Effects are Turn onLight` / `turnOffSpotlight`, resolve `ToL` = `turnOnLight` and award full credit!
   - Telephone Line (`4a`): `"Calling"` ≈ `Connecting/Ringing/Routing`; `"Conversation"` ≈ `Connected`; `"if out of time"` / `"don't picked"` ≈ `time-out`; `"picked the call"` ≈ `answers`; `"end"` ≈ `hangs up`. Note: `Busy tone` / `Fast busy tone` appear only in the textbook figure, NOT in the question text — do not fail exception return paths if the student returned time-out / invalid / unpicked / conversation back to `Idle`!
   - Security Camera (`2b`): `"motion detected"` = `motionDetected`; `"no motion till 30 sec"` / `"after (30 sec)"` = `after(30 sec)`; `"battery <= 5"` = `when(battery < 5%)`; `"start recording"` / `"spotlight off"` = partial/full transition effects.

Return ONLY STRICT JSON:
{{
  "predicates": [
    {{
      "predicate_id": "...",
      "score_fraction": 0.5,
      "passed": false,
      "confidence": 0.9,
      "evidence": "<cite ONLY literal items from the blind extracted diagram above>"
    }}
  ],
  "reasoning": "<1-2 sentence summary based strictly on the blind diagram extract>"
}}"""


def grade_state_machine_question(
    question_no: str,
    subject: str,
    max_marks: float,
    original_marks: float,
    rubric_def: Dict[str, Any],
    page_image_paths: Optional[List[str]] = None,
    pre_blind_data: Optional[Dict[str, Any]] = None,
) -> QuestionResult:
    """Grades a handwritten state machine question via the blind two-step diagram cascade."""
    return run_diagram_cascade(
        prompt_template=_STATE_MACHINE_PROMPT,
        grader_label="StateMachineGrader",
        transcript_prefix="State Machine Diagram",
        default_reasoning="Evaluated against UML state machine rubric.",
        question_no=question_no,
        subject=subject,
        max_marks=max_marks,
        original_marks=original_marks,
        rubric_def=rubric_def,
        page_image_paths=page_image_paths,
        use_return_bus=True,
        pre_blind_data=pre_blind_data,
    )
