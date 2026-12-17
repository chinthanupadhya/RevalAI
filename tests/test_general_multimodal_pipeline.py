"""Unit tests for Step 0 global orientation, out-of-order routing, and Two-Step Blind Read grading."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image

from backend.app.main import app  # noqa: F401
from backend.app.config import MAX_USD_PER_SCRIPT, MODEL_TIERS
from backend.app.services.routing import map_booklet_pages
from backend.app.services.graders import grade_question_multimodal
from backend.app.services.graders.common import build_blank_question_result
from backend.app.services.pipeline import _ensure_upright_pages


class TestGeneralMultimodalPipeline(unittest.TestCase):
    def test_1_global_booklet_page_mapper_canonical_1based_and_out_of_order(self):
        """Page 1 is Cover Sheet; supports out-of-order questions and omits unattempted OR branches."""
        with tempfile.TemporaryDirectory() as td:
            pages = []
            for i in range(1, 8):
                p = Path(td) / f"page_0{i}.jpg"
                Image.new("RGB", (600, 900), "white").save(p)
                pages.append(p)

            rubric = {
                "subject_id": "dbms",
                "subject_name": "Database Management Systems",
                "questions": [
                    {"question_no": "1a", "topic": "ER Diagram", "max_marks": 5.0},
                    {"question_no": "2a", "topic": "Relational Algebra", "max_marks": 5.0},
                    {"question_no": "3a", "topic": "Transactions (OR)", "max_marks": 5.0},
                    {"question_no": "4a", "topic": "Normalization (OR)", "max_marks": 10.0},
                ],
            }
            # Out-of-order: 2a on Page 2, 4a on Page 3..4, 1a on Page 5, next student Cover Sheet on Page 6; 3a explicitly []
            fake_map_json = json.dumps({
                "next_cover_page": 6,
                "question_pages": {"2a": [1, 2], "4a": [3, 4], "1a": [5, 6], "3a": []},
                "page_notes": {"2": "2a RA", "3": "4a prose", "4": "4a diagram", "5": "1a ER"},
            })
            fake_resp = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=fake_map_json))])
            cache_path = Path(td) / "v2_cache.json"

            with patch("backend.app.services.routing.global_mapper.metered_chat_completion", return_value=fake_resp) as m:
                routed, summary, active_count = map_booklet_pages(pages, rubric, cache_path=cache_path)
                self.assertEqual(m.call_count, 1)
                self.assertEqual(active_count, 5)  # stopped before Page 6
                self.assertEqual(routed["2a"]["page_numbers"], [2])
                self.assertEqual(routed["4a"]["page_numbers"], [3, 4])
                self.assertEqual(routed["4a"]["page_images"], [str(pages[2]), str(pages[3])])
                self.assertEqual(routed["1a"]["page_numbers"], [5])
                self.assertNotIn("3a", routed)  # unattempted OR branch stays unmapped
                self.assertIn("Boundary Guard", summary)

                # Cached re-run costs 0 VLM calls
                routed2, _, active_count2 = map_booklet_pages(pages, rubric, cache_path=cache_path)
                self.assertEqual(m.call_count, 1)
                self.assertEqual(active_count2, 5)
                self.assertEqual(routed2["4a"]["page_numbers"], [3, 4])

    def test_2_two_step_blind_read_then_calibrated_judge(self):
        """Step A sees ZERO rubric/key; Step B grades on Step A blind extract with calibrated strictness."""
        with tempfile.TemporaryDirectory() as td:
            p2 = Path(td) / "page_02.jpg"
            p3 = Path(td) / "page_03.jpg"
            Image.new("RGB", (600, 900), "white").save(p2)
            Image.new("RGB", (600, 900), "white").save(p3)

            custom_rubric = {
                "question_no": "1a",
                "max_marks": 5.0,
                "topic": "ER Modeling & Weak Entities",
                "eval_mode": "diagram",
                "correct_model_answer": "UNIQUE_SECRET_BENCHMARK_TOKEN: Weak entity uses double rectangle.",
                "predicates": [
                    {"id": "P_def", "description": "UNIQUE_PRED_DEF: Defines weak entity", "weight": 3.0},
                    {"id": "P_diag", "description": "UNIQUE_PRED_DIAG: Draws double rectangle", "weight": 2.0},
                ],
            }

            blind_json = json.dumps({
                "found": True,
                "status": "FOUND",
                "student_transcript": "Weak entity depends on strong owner entity.",
                "drawn_elements": "Box Payment with single border connected to Loan.",
            })
            judge_json = json.dumps({
                "predicates": [
                    {"predicate_id": "P_def", "score_fraction": 1.0, "passed": True, "confidence": 0.94, "evidence": "depends on strong owner entity"},
                    {"predicate_id": "P_diag", "score_fraction": 0.75, "passed": True, "confidence": 0.74, "evidence": "Box Payment with single border", "review_reason": "Single border instead of double rectangle"},
                ],
                "reasoning": "Definition complete; diagram box uses single border instead of double rectangle.",
            })
            resp_blind = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=blind_json))])
            resp_judge = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=judge_json))])

            with patch("backend.app.services.preprocessing.auto_orient_diagram_crop", side_effect=lambda x, **kw: x):
                with patch(
                    "backend.app.services.graders.multimodal_grader.metered_chat_completion",
                    side_effect=[resp_blind, resp_judge],
                ) as mock_llm:
                    qr = grade_question_multimodal(
                        "1a", "DBMS", 5.0, 4.5, custom_rubric,
                        page_image_paths=[str(p2), str(p3)],
                        page_numbers=[2, 3],
                    )

            self.assertEqual(mock_llm.call_count, 2)
            # Step A prompt must NOT leak benchmark or predicate text AND must trust Page-Mapper + separate nested sub-parts
            step_a_call = mock_llm.call_args_list[0].kwargs
            step_a_prompt = step_a_call["messages"][0]["content"][0]["text"]
            self.assertEqual(step_a_call["stage"], "blind_read")
            self.assertEqual(step_a_call["model"], MODEL_TIERS["diagram_reader"])
            self.assertNotIn("UNIQUE_SECRET_BENCHMARK_TOKEN", step_a_prompt)
            self.assertNotIn("UNIQUE_PRED_DEF", step_a_prompt)
            self.assertIn("TRUST THE PAGE-MAPPER", step_a_prompt)
            self.assertIn("NESTED SUB-PARTS", step_a_prompt)

            # Step B uses cheap judge model and preserves calibrated score + metadata
            step_b_call = mock_llm.call_args_list[1].kwargs
            self.assertEqual(step_b_call["stage"], "multimodal_grade")
            self.assertEqual(step_b_call["model"], MODEL_TIERS["judge"])

            self.assertEqual(qr.suggested_marks, 4.5)
            self.assertEqual(qr.ocr_confidence, 0.74)
            self.assertTrue(qr.needs_review)
            self.assertEqual(qr.flag, "low_confidence_review")
            self.assertEqual(qr.page_numbers, [2, 3])
            self.assertEqual(qr.page_files, ["page_02.jpg", "page_03.jpg"])
            self.assertIn("Weak entity depends on strong owner entity.", qr.transcribed_answer)

    def test_3_blind_not_found_short_circuits_without_grading(self):
        """Anti-hallucination guard: if Step A says QUESTION_NOT_FOUND_ON_PAGES, Step B is skipped."""
        with tempfile.TemporaryDirectory() as td:
            p2 = Path(td) / "page_02.jpg"
            Image.new("RGB", (600, 900), "white").save(p2)

            rubric = {
                "question_no": "3a",
                "max_marks": 5.0,
                "topic": "Deadlocks",
                "eval_mode": "theory",
                "correct_model_answer": "Coffman conditions...",
                "predicates": [{"id": "P_deadlock", "description": "Lists 4 conditions", "weight": 5.0}],
            }
            not_found_resp = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
                "found": False,
                "status": "QUESTION_NOT_FOUND_ON_PAGES",
                "student_transcript": "QUESTION_NOT_FOUND_ON_PAGES",
                "drawn_elements": "",
            })))])

            with patch("backend.app.services.graders.multimodal_grader.metered_chat_completion", return_value=not_found_resp) as mock_llm:
                qr = grade_question_multimodal(
                    "3a", "OS", 5.0, 4.0, rubric,
                    page_image_paths=[str(p2)],
                    page_numbers=[2],
                )

            self.assertEqual(mock_llm.call_count, 1)  # Step B NEVER called
            self.assertEqual(qr.suggested_marks, 0.0)
            self.assertEqual(qr.evaluation_stage, "blind_not_found")
            self.assertEqual(qr.flag, "low_confidence_review")
            self.assertTrue(qr.needs_review)
            self.assertEqual(qr.transcribed_answer, "QUESTION_NOT_FOUND_ON_PAGES")

    def test_4_global_step0_orientation_and_not_attempted_budget_guard(self):
        """Step 0 performs general 4-way orientation (0/90/180/270 via -angle) with no aspect-ratio heuristics."""
        with tempfile.TemporaryDirectory() as td:
            # p1: needs 90° CW; p2: needs 270° CW (marked blue at top-right so after 270° CW it sits at top-left);
            # p3: needs 180° CW (marked red at bottom-right so after 180° CW it sits at top-left); p4: 0° upright.
            p1 = Path(td) / "page_01.jpg"
            p2 = Path(td) / "page_02.jpg"
            p3 = Path(td) / "page_03.jpg"
            p4 = Path(td) / "page_04.jpg"

            Image.new("RGB", (800, 600), "white").save(p1)

            im2 = Image.new("RGB", (800, 600), "white")
            for x in range(740, 800):
                for y in range(0, 60):
                    im2.putpixel((x, y), (0, 0, 255))  # blue block top-right
            im2.save(p2, quality=95)

            im3 = Image.new("RGB", (600, 800), "white")
            for x in range(540, 600):
                for y in range(740, 800):
                    im3.putpixel((x, y), (255, 0, 0))  # red block bottom-right
            im3.save(p3, quality=95)

            Image.new("RGB", (600, 800), "white").save(p4)
            cache_path = Path(td) / "v2_cache.json"

            # Sideways/upside-down responses returned by the 4-way VLM orientation prompt
            rotations = iter([90, 270, 180, 0])
            # ThreadPoolExecutor preserves submission order for deterministic mapping if max_workers=1 or per-call inspection,
            # so let's map deterministically via image dimensions + marker pixel inside the submitted preview!
            import base64 as _b64, io as _io

            def fake_orient(*args, **kwargs):
                prompt_txt = kwargs["messages"][0]["content"][0]["text"]
                self.assertIn("clockwise_rotation_needed", prompt_txt)
                self.assertNotIn("LANDSCAPE", prompt_txt)
                self.assertEqual(kwargs["messages"][0]["content"][1]["image_url"]["detail"], "high")
                url = kwargs["messages"][0]["content"][1]["image_url"]["url"]
                raw_bytes = _b64.b64decode(url.split(",", 1)[1])
                with Image.open(_io.BytesIO(raw_bytes)) as prev:
                    pw, ph = prev.size
                    if pw > ph:
                        # p2 has blue at top-right, p1 is solid white
                        tr_r, tr_g, tr_b = prev.getpixel((pw - 10, 10))
                        angle = 270 if (tr_b > 180 and tr_r < 80) else 90
                    else:
                        br_r, br_g, br_b = prev.getpixel((pw - 10, ph - 10))
                        angle = 180 if (br_r > 180 and br_b < 80) else 0
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({"clockwise_rotation_needed": angle})))])

            with patch("backend.app.services.pipeline.metered_chat_completion", side_effect=fake_orient):
                _ensure_upright_pages([p1, p2, p3, p4], cache_path=cache_path)

            with Image.open(p1) as im_out1:
                self.assertEqual(im_out1.size, (600, 800))
            with Image.open(p2) as im_out2:
                self.assertEqual(im_out2.size, (600, 800))
                r2, g2, b2 = im_out2.getpixel((20, 20))  # 270° CW moves top-right to top-left!
                self.assertGreater(b2, 180)
                self.assertLess(r2, 80)
            with Image.open(p3) as im_out3:
                self.assertEqual(im_out3.size, (600, 800))
                r3, g3, b3 = im_out3.getpixel((20, 20))  # 180° CW moves bottom-right to top-left!
                self.assertGreater(r3, 180)
                self.assertLess(b3, 80)
            with Image.open(p4) as im_out4:
                self.assertEqual(im_out4.size, (600, 800))

            unmapped = build_blank_question_result(
                "3b", "DBMS", 5.0, 0.0,
                {"predicates": [{"id": "P1", "description": "Concept", "weight": 5.0}]},
                evaluation_stage="not_attempted",
                transcribed_answer="Not Attempted (no pages mapped for this question).",
                verification_status="not_attempted",
            )
            self.assertEqual(unmapped.suggested_marks, 0.0)
            self.assertEqual(unmapped.evaluation_stage, "not_attempted")
            self.assertLessEqual(MAX_USD_PER_SCRIPT, 0.20)


if __name__ == "__main__":
    unittest.main()
