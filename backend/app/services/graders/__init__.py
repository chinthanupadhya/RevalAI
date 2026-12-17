# backend/app/services/graders/__init__.py
from backend.app.services.graders.theory_grader import grade_theory_question
from backend.app.services.graders.state_machine_grader import grade_state_machine_question
from backend.app.services.graders.class_diagram_grader import grade_class_diagram_question
from backend.app.services.graders.graph_flow_grader import grade_graph_flow_question
from backend.app.services.graders.dp_table_grader import grade_dp_table_question

from backend.app.services.graders.multimodal_grader import grade_question_multimodal

__all__ = [
    "grade_question_multimodal",
    "grade_theory_question",
    "grade_state_machine_question",
    "grade_class_diagram_question",
    "grade_graph_flow_question",
    "grade_dp_table_question",
]
