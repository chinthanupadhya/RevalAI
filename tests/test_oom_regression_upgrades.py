"""Regression unit tests for the 4 RevalAI OOM pipeline upgrades."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image, ImageDraw

from backend.app.services.preprocessing import auto_orient_diagram_crop
from backend.app.services.routing import QuestionBundle, route_fingerprints_to_questions
from backend.app.services.graders.blind_extractor import _normalize_uml_diagram_json, _parse_plain_hybrid
from backend.app.services.graders.theory_grader import grade_theory_question
from backend.app.services.graders.state_machine_grader import grade_state_machine_question
from backend.app.services.subjects import get_subject_adapter
from backend.app.services.synonyms import (
    classify_coffee_scenarios_2d,
    normalize_entity_name,
    resolve_abbreviations_from_text,
    verify_uml_graph_against_rubric,
)


class TestOOMRegressionUpgrades(unittest.TestCase):
    def test_1_q1a_cross_page_question_bundle_stitching(self):
        """Q1a text on Page N + unlabeled top-of-Page-(N+1) diagram before Q1b must stitch into QuestionBundle."""
        with tempfile.TemporaryDirectory() as td:
            p3 = Path(td) / "page_03.jpg"
            p4 = Path(td) / "page_04.jpg"
            for p in (p3, p4):
                img = Image.new("RGB", (600, 900), "white")
                ImageDraw.Draw(img).rectangle([50, 50, 550, 850], outline="black")
                img.save(p)

            oom_rubric = json.loads(Path("backend/app/rubrics/oom.json").read_text())
            fps = [
                {
                    "page_idx": 1,
                    "page_path": str(p3),
                    "blocks": [
                        {
                            "raw_label": "1a",
                            "region": "full",
                            "has_diagram": True,
                            "is_continuation": False,
                            "fingerprint": "Association class and qualified association",
                        }
                    ],
                },
                {
                    "page_idx": 2,
                    "page_path": str(p4),
                    "blocks": [
                        {
                            "raw_label": "1b",
                            "region": "middle",
                            "has_diagram": True,
                            "is_continuation": False,
                            "fingerprint": "Guard condition boolean transition",
                        }
                    ],
                },
            ]
            routed, _ = route_fingerprints_to_questions(fps, rubric_data=oom_rubric)
            self.assertIn("1a", routed)
            bundle = routed["1a"]["bundle"]
            self.assertIsInstance(bundle, QuestionBundle)
            self.assertTrue(bundle.spans_across_pages)
            self.assertEqual(len(bundle.page_images), 2)
            self.assertEqual(len(bundle.page_crops), 2)
            self.assertIn("cross_page_top", bundle.regions)
            self.assertTrue(Path(bundle.page_crops[1]).exists())

    def test_2_q2b_abbreviation_fusion_tol(self):
        """ToL inside diagram + 'Turn onLight' in accompanying_text resolves cleanly for P_2b_effects."""
        blind = {
            "found": True,
            "states": ["Idle", "Standby", "Recording"],
            "transitions": [
                {"from": "Standby", "to": "Recording", "label": "motionDetected / ToL"},
                {"from": "Recording", "to": "Standby", "label": "after(30 sec) / turnOffLight"},
            ],
            "do_and_entry_activities": ["do/monitorMotion", "do/streamVideo"],
            "effects_and_actions": ["ToL", "turnOffLight"],
            "accompanying_text": "Effects are Turn onLight (ToL) and turnOffLight.",
            "observed_labels": ["motionDetected", "after(30 sec)", "ToL", "turnOffLight"],
            "summary": "Smart Security Camera state machine with ToL transition action.",
        }
        resolved = resolve_abbreviations_from_text(blind)
        self.assertIn("turnonlight", resolved)

        oom_rubric = json.loads(Path("backend/app/rubrics/oom.json").read_text())
        q2b_def = next(q for q in oom_rubric["questions"] if q["question_no"] == "2b")

        fake_judge_json = json.dumps({
            "predicates": [
                {"predicate_id": "P_2b_events", "score_fraction": 1.0, "passed": True, "evidence": "motionDetected, after(30 sec)"},
                {"predicate_id": "P_2b_do_activities", "score_fraction": 1.0, "passed": True, "evidence": "do/monitorMotion, do/streamVideo"},
                {"predicate_id": "P_2b_effects", "score_fraction": 0.5, "passed": False, "evidence": "ToL and turnOffLight"},
            ],
            "reasoning": "Good state machine.",
        })
        fake_resp = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=fake_judge_json))])
        with patch("backend.app.services.graders.common.metered_chat_completion", return_value=fake_resp):
            qr = grade_state_machine_question(
                "2b", "OOM", 5.0, 5.0, q2b_def, pre_blind_data=blind
            )
        p_eff = next(p for p in qr.atomic_breakdown if p["predicate_id"] == "P_2b_effects")
        self.assertEqual(p_eff["earned_marks"], 1.0)
        self.assertIn("[Accompanying Notes]", qr.transcribed_answer)

    def test_3_q2d_list_ocr_and_semantic_entailment(self):
        """Q2d recovers clipped margin 'a)' list label and avoids hard-failing valid semantic entailment."""
        hybrid_raw = """FOUND: yes
VERBATIM_TEXT:
Time event: an event that triggers after a duration.
signal event
b) change event
c) signal event
d) time event
e) time event
f) change event
LIST_ANSWERS:
{"a": "Signal event", "b": "Change event", "c": "Signal event", "d": "Time event", "e": "Time event", "f": "Change event"}
DRAWN_DIAGRAMS:
none"""
        parsed = _parse_plain_hybrid(hybrid_raw)
        self.assertEqual(parsed["list_answers"]["a"], "Signal event")

        # Also test clipped 'a)' WITHOUT LIST_ANSWERS JSON block
        clipped_text = "signal event\nb) change event\nc) signal event\nd) time event\ne) time event\nf) change event"
        c2d = classify_coffee_scenarios_2d(clipped_text)
        self.assertEqual(c2d["ac_correct"], 3)
        self.assertEqual(c2d["df_correct"], 3)

        # Test semantic entailment beats missing literal substring ('continual')
        oom_rubric = json.loads(Path("backend/app/rubrics/oom.json").read_text())
        q2d_def = next(q for q in oom_rubric["questions"] if q["question_no"] == "2d")
        pred_change = next(p for p in q2d_def["predicates"] if p["id"] == "P_2d_change")
        tiny_rubric = {**q2d_def, "predicates": [pred_change], "max_marks": 1.75}

        judge_json = json.dumps({
            "predicates": [{
                "predicate_id": "P_2d_change",
                "semantic_match": "full",
                "missing_elements": [],
                "score_fraction": 1.0,
                "passed": True,
                "evidence_line": "Evaluates a condition repeatedly and triggers on true",
            }],
            "reasoning": "Captures change event concept.",
        })
        fake_resp = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=judge_json))])
        with patch("backend.app.services.graders.theory_grader.metered_chat_completion", return_value=fake_resp):
            qr = grade_theory_question(
                "2d", "OOM", 1.75, 1.75, tiny_rubric,
                pre_transcript="Evaluates a condition repeatedly and triggers on true",
                subject_id="oom",
            )
        self.assertGreaterEqual(qr.suggested_marks, 1.5)
        self.assertIn("Semantic Entailment Verified", qr.atomic_breakdown[0]["evidence_text"])

    def test_4_q4b_auto_orient_and_direction_agnostic_fuzzy_graph(self):
        """Q4b auto-rotates rotated diagram and scores bidirectional fuzzy Users<->Professor inheritance & filled_diamond."""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "diag_rot.jpg"
            Image.new("RGB", (600, 900), "white").save(p)
            fake_rot = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"rotate_cw": 90}'))])
            with patch("backend.app.services.llm_client.metered_chat_completion", return_value=fake_rot):
                out_p = auto_orient_diagram_crop(str(p), out_dir=Path(td) / "rot")
            self.assertNotEqual(out_p, str(p))
            with Image.open(out_p) as rotated_im:
                self.assertEqual(rotated_im.size, (900, 600))

        self.assertEqual(normalize_entity_name("Users"), "user")
        self.assertEqual(normalize_entity_name("Courses"), "course")
        self.assertEqual(normalize_entity_name("Sections"), "section")

        uml_json = _normalize_uml_diagram_json({
            "found": True,
            "nodes": [
                {"id": "n1", "label": "Users", "stereotype": "abstract", "attributes": ["username"], "methods": ["login()"]},
                {"id": "n2", "label": "Student", "stereotype": None, "attributes": [], "methods": []},
                {"id": "n3", "label": "Professor", "stereotype": None, "attributes": [], "methods": []},
                {"id": "n4", "label": "Department", "stereotype": None, "attributes": [], "methods": []},
                {"id": "n5", "label": "Courses", "stereotype": None, "attributes": [], "methods": []},
                {"id": "n6", "label": "Sections", "stereotype": None, "attributes": [], "methods": []},
                {"id": "n7", "label": "Enroll", "stereotype": None, "attributes": ["grade"], "methods": []},
                {"id": "n8", "label": "Assigned", "stereotype": None, "attributes": ["role"], "methods": []},
            ],
            "edges": [
                # Reversed Parent -> Child direction with plural 'Users'
                {"source": "Users", "target": "Professor", "line_style": "solid", "source_decoration": "hollow_triangle", "target_decoration": "none"},
                {"source": "Student", "target": "Users", "line_style": "solid", "source_decoration": "none", "target_decoration": "hollow_triangle"},
                {"source": "Department", "target": "Courses", "line_style": "solid", "source_decoration": "filled_diamond", "target_decoration": "none"},
                {"source": "Courses", "target": "Sections", "line_style": "solid", "source_decoration": "filled_diamond", "target_decoration": "none"},
                {"source": "Enroll", "target": "Sections", "line_style": "dashed", "source_decoration": "none", "target_decoration": "none"},
                {"source": "Professor", "target": "Assigned", "line_style": "dashed", "source_decoration": "none", "target_decoration": "none"},
            ],
        })

        oom_ad = get_subject_adapter("oom")
        f_inh, _, b_inh = oom_ad.run_diagram_post_checks("P_4b_inheritance", uml_json, uml_json["observed_labels"], 0.0, "")
        self.assertEqual(f_inh, 1.0)
        self.assertTrue(b_inh)

        f_comp, _, _ = oom_ad.run_diagram_post_checks("P_4b_composition", uml_json, uml_json["observed_labels"], 0.5, "")
        self.assertEqual(f_comp, 1.0)

        f_assoc, _, _ = oom_ad.run_diagram_post_checks("P_4b_assoc_classes", uml_json, uml_json["observed_labels"], 0.0, "")
        self.assertEqual(f_assoc, 1.0)


if __name__ == "__main__":
    unittest.main()
