# scripts/oracle_test.py
"""
Oracle Test Runner (Hand-Corrected Extraction -> Judge Only)
=============================================================
Feeds clean, hand-verified transcripts and diagram structures for Navya Pandey
directly into Layer 3 judges (skipping OCR/blind-reading) to isolate whether
score gaps come from reading vs. the rubric/judge.
"""

import sys
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.config import RUBRICS_DIR
from backend.app.services.llm_client import RunMeter, set_active_meter, reset_active_meter, set_call_scope, reset_call_scope, summarize_usage_jsonl, format_usage_summary
from backend.app.services.graders import (
    grade_theory_question,
    grade_state_machine_question,
    grade_class_diagram_question,
)


ORACLE_EXTRACTS = {
    "1a": {
        "mode": "hybrid",
        "teacher": 5.0,
        "text": (
            "Association class is an association that is also a class. It contains common attributes "
            "and operations that derive identity from constituent classes, drawn with a dotted line. "
            "Example: Employee works for Company (WorksFor association class with attributes).\n"
            "Qualified Association degrades/reduces the multiplicity of a class from many to one (1 to 1 / 0..1) "
            "using a unique qualifier. Example: Bank [account_no] 1 -- 1 Bank_Account."
        ),
    },
    "1b": {
        "mode": "hybrid",
        "teacher": 5.0,
        "text": (
            "A guard condition is a Boolean expression written in square brackets [condition] next to an event "
            "that must be true for the transition to fire. A guard condition is checked only once when the event occurs.\n"
            "[Drawn UML Diagram: Traffic intersection states North/South/East/West with timeout [no cars left] transitions]"
        ),
    },
    "2a": {
        "mode": "hybrid",
        "teacher": 5.0,
        "text": (
            "Book & Author: many to 1..* relationship, normal independent association (books can exist without authors, "
            "no cascade deletion). Multiplicities: Book 1..*, Author *.\n"
            "Book & Page: composition (filled diamond); Pages cannot exist without Book (existential dependency). "
            "Multiplicities: Book 1 contain Page 1..* / 0..*."
        ),
    },
    "2b": {
        "mode": "state_machine",
        "teacher": 5.0,
        "diagram": {
            "found": True,
            "states": ["Standby", "Recording"],
            "transitions": [
                {"from": "Standby", "to": "Recording", "label": "motionDetected / turnOnLight"},
                {"from": "Recording", "to": "Standby", "label": "after(30 seconds No motion) / turnOffLights"},
                {"from": "Recording", "to": "Standby", "label": "when(battery <= 5%) / turnOffLights"},
            ],
            "do_and_entry_activities": ["do/monitorMotion (Standby)", "do/streamVideo (Recording)"],
            "effects_and_actions": ["turnOnLight", "turnOffLights"],
            "return_paths_to_idle": [],
            "observed_labels": ["Standby", "Recording", "motionDetected", "after(30 seconds No motion)", "when(battery <= 5%)", "do/monitorMotion", "do/streamVideo", "turnOnLight", "turnOffLights"],
            "summary": "Smart Security Camera state machine with Standby (do/monitorMotion), Recording (do/streamVideo), motionDetected/turnOnLight, after(30s)/turnOffLights, when(battery<=5%)/turnOffLights.",
        },
    },
    "2d": {
        "mode": "hybrid",
        "teacher": 9.0,
        "text": (
            "1) Signal event: explicit one-way transmission of a signal from one object/device to another, <<signal>> box notation.\n"
            "2) Change event: Boolean condition continuously checked until it becomes true, when(condition) notation.\n"
            "3) Time event: caused by an absolute time or elapsed time interval, after(10 seconds) / when(date) notation.\n"
            "Coffee Machine: a) Signal event, b) Change event, c) Signal event, d) Time event, e) Time event, f) Change event."
        ),
    },
    "4a": {
        "mode": "state_machine",
        "teacher": 10.0,
        "diagram": {
            "found": True,
            "states": ["Idle", "Dial Tone", "Dialing", "Timed Out", "Recorded Message", "Connecting", "Busy tone", "Routing", "Connected", "Disconnected"],
            "transitions": [
                {"from": "Idle", "to": "Dial Tone", "label": "offhook"},
                {"from": "Dial Tone", "to": "Dialing", "label": "digits(n)"},
                {"from": "Dialing", "to": "Dialing", "label": "digits(n)"},
                {"from": "Dial Tone", "to": "Timed Out", "label": "timeout"},
                {"from": "Dialing", "to": "Timed Out", "label": "timeout"},
                {"from": "Dialing", "to": "Recorded Message", "label": "invalid"},
                {"from": "Dialing", "to": "Connecting", "label": "valid"},
                {"from": "Connecting", "to": "Busy tone", "label": "caller busy / trunk busy"},
                {"from": "Connecting", "to": "Routing", "label": "routed"},
                {"from": "Routing", "to": "Connected", "label": "picks up"},
                {"from": "Connected", "to": "Disconnected", "label": "hangs up"},
            ],
            "do_and_entry_activities": [],
            "effects_and_actions": [],
            "return_paths_to_idle": ["Busy tone -> onhook -> Idle", "Timed Out -> onhook -> Idle", "Recorded Message -> onhook -> Idle", "Disconnected -> onhook -> Idle"],
            "observed_labels": ["Idle", "Dial Tone", "Dialing", "Timed Out", "Recorded Message", "Connecting", "Busy tone", "Routing", "Connected", "Disconnected", "offhook", "digits(n)", "timeout", "invalid", "valid", "routed", "picks up", "hangs up", "onhook"],
            "summary": "Complete Telephone Line state machine with shared onhook border return buses to Idle.",
        },
    },
    "4b": {
        "mode": "uml_class_diagram",
        "teacher": 8.0,
        "diagram": {
            "found": True,
            "classes": [
                {"name": "Department", "stereotypes": [], "attrs_methods": ["deptId", "name"]},
                {"name": "Course", "stereotypes": [], "attrs_methods": ["courseId", "title"]},
                {"name": "Section", "stereotypes": [], "attrs_methods": ["sectionId", "semester"]},
                {"name": "User", "stereotypes": ["<<abstract>>"], "attrs_methods": ["username", "password", "login()"]},
                {"name": "Student", "stereotypes": [], "attrs_methods": ["enroll()"]},
                {"name": "Professor", "stereotypes": [], "attrs_methods": ["teach()"]},
                {"name": "Assigned", "stereotypes": [], "attrs_methods": ["assignedDate", "role"]},
                {"name": "Enrollment", "stereotypes": [], "attrs_methods": ["enrollmentDate", "grade"]},
            ],
            "relationships": [
                "Department --(solid, diamond=filled, mult=1..0..* )--> Course [offers]",
                "Course --(solid, diamond=filled, mult=1..0..* )--> Section [has]",
                "Student --(solid, arrow=hollow_triangle)--> User",
                "Professor --(solid, arrow=hollow_triangle)--> User",
                "Professor --(dashed assoc class Assigned)--> Section [0..* to 0..*]",
                "Student --(dashed assoc class Enrollment)--> Section [0..* to 0..*]",
            ],
            "notes_or_constraints": [],
            "observed_labels": ["Department", "Course", "Section", "<<abstract>> User", "Student", "Professor", "Assigned", "Enrollment", "1", "0..*", "login()"],
            "summary": "Complete University Course Management System class diagram with filled diamonds, abstract User inheritance, and Assigned/Enrollment association classes.",
        },
    },
}


def main():
    rubric = json.loads((RUBRICS_DIR / "oom.json").read_text())
    q_map = {q["question_no"]: q for q in rubric["questions"]}

    meter = RunMeter(run_id="oracle_navya")
    m_tok = set_active_meter(meter)
    s_tok = set_call_scope(script_id="oracle_navya", stage="judge", question="-")
    total_ai = 0.0
    total_teacher = 0.0
    try:
        for qno, item in ORACLE_EXTRACTS.items():
            qdef = q_map[qno]
            if item["mode"] == "hybrid":
                res = grade_theory_question(
                    qno, rubric["subject_name"], float(qdef["max_marks"]), item["teacher"],
                    qdef, page_image_paths=None, pre_transcript=item["text"],
                )
            elif item["mode"] == "state_machine":
                res = grade_state_machine_question(
                    qno, rubric["subject_name"], float(qdef["max_marks"]), item["teacher"],
                    qdef, page_image_paths=None, pre_blind_data=item["diagram"],
                )
            else:
                res = grade_class_diagram_question(
                    qno, rubric["subject_name"], float(qdef["max_marks"]), item["teacher"],
                    qdef, page_image_paths=None, pre_blind_data=item["diagram"],
                )
            total_ai += res.suggested_marks
            total_teacher += item["teacher"]
            print(f"Q{qno}: teacher={item['teacher']} | oracle_ai={res.suggested_marks}/{qdef['max_marks']} | flag={res.flag}")
        print(f"\nORACLE TOTAL: {total_ai:.1f} / 50.0 (Teacher: {total_teacher:.1f})")
        print(format_usage_summary(summarize_usage_jsonl(meter.usage_path)))
    finally:
        reset_call_scope(s_tok)
        reset_active_meter(m_tok)


if __name__ == "__main__":
    main()
