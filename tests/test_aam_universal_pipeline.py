"""Offline mocked tests for the isolated AAM Universal Evaluation Upgrade (NO OpenAI API calls)."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image

from backend.app.main import app  # noqa: F401
from backend.app.config import AAM_MAX_USD_PER_RUN, AAM_MAX_USD_PER_SCRIPT, MAX_USD_PER_SCRIPT, RUBRICS_DIR
from backend.app.services.llm_client import (
    BudgetExceededError,
    RunMeter,
    _conservative_call_reservation_usd,
    reset_active_meter,
    reset_call_scope,
    set_active_meter,
    set_call_scope,
)
from backend.app.schemas.submission import QuestionResult
from backend.app.services.aam import (
    build_aam_strict_json_report,
    grade_aam_question,
    map_aam_booklet_pages,
    resolve_aam_or_best_of_attempted,
    select_aam_questions_to_evaluate,
    validate_aam_results,
)


class TestAAMUniversalPipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.aam_rubric = json.loads((RUBRICS_DIR / "aam.json").read_text())

    def test_1_aam_global_mapper_misnumbered_sweep_and_human_review(self):
        """Tests non-sequential mapping, misnumbered-label detection, semantic sweep rescue, and teacher-mark uncertainty guard."""
        with tempfile.TemporaryDirectory() as td:
            pages = []
            for i in range(1, 8):
                p = Path(td) / f"page_0{i}.jpg"
                Image.new("RGB", (600, 900), "white").save(p)
                pages.append(p)

            # Pass 1 misses 1b on Page 7, detects 2d written under wrong number "2c", leaves 2c unattempted
            pass1_json = json.dumps({
                "next_cover_page": None,
                "mappings": {
                    "1a": {"pages": [2], "evidence": "DP chars + greedy diff", "confidence": 0.94, "misnumbered_as": None, "status": "mapped"},
                    "1b": {"pages": [], "evidence": "Not seen in pass 1", "confidence": 0.60, "misnumbered_as": None, "status": "not_attempted"},
                    "2a": {"pages": [3], "evidence": "Residual graph s->a..t", "confidence": 0.91, "misnumbered_as": None, "status": "mapped"},
                    "2b": {"pages": [4], "evidence": "Bipartite S1..S4", "confidence": 0.90, "misnumbered_as": None, "status": "mapped"},
                    "2c": {"pages": [], "evidence": "Not attempted", "confidence": 0.90, "misnumbered_as": None, "status": "not_attempted"},
                    "2d": {"pages": [5], "evidence": "Rod cutting DP table written under '2c'", "confidence": 0.72, "misnumbered_as": "2c", "status": "requires_human_review"},
                    "3a": {"pages": [], "evidence": "OR branch not chosen", "confidence": 0.92, "misnumbered_as": None, "status": "not_attempted"},
                    "3b": {"pages": [], "evidence": "OR branch not chosen", "confidence": 0.92, "misnumbered_as": None, "status": "not_attempted"},
                    "4a": {"pages": [], "evidence": "Not mapped in pass 1", "confidence": 0.55, "misnumbered_as": None, "status": "not_attempted"},
                    "4b": {"pages": [6], "evidence": "LIS array [10,22,9,33,21,50,41]", "confidence": 0.93, "misnumbered_as": None, "status": "mapped"},
                },
            })
            # Page 7 is unclaimed -> Pass 2 semantic sweep rescues 1b on Page 7!
            sweep_json = json.dumps({
                "recovered": {
                    "1b": {"pages": [7], "evidence": "Fibonacci top-down vs bottom-up walkthrough", "confidence": 0.84, "misnumbered_as": None, "status": "mapped"},
                }
            })

            resp_p1 = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=pass1_json))])
            resp_sweep = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=sweep_json))])
            cache_path = Path(td) / "v2_cache.json"

            # Teacher gave 4.0 marks to 4a even though 4a wasn't found -> must become requires_human_review, NOT not_attempted!
            teacher_marks = {"1a": 4.0, "1b": 4.0, "2a": 5.0, "2b": 4.0, "2d": 9.0, "4a": 4.0, "4b": 8.0}

            with patch("backend.app.services.aam.aam_mapper.metered_chat_completion", side_effect=[resp_p1, resp_sweep]) as m_llm:
                routed, summary, active_count, mapping_table = map_aam_booklet_pages(
                    pages, self.aam_rubric, frontsheet_marks=teacher_marks, cache_path=cache_path
                )

            self.assertEqual(m_llm.call_count, 2)
            self.assertEqual(active_count, 7)
            self.assertEqual(routed["1b"]["page_numbers"], [7])
            self.assertIn("Semantic Sweep", routed["1b"]["evidence"])
            self.assertEqual(routed["2d"]["misnumbered_as"], "2c")
            self.assertEqual(routed["2d"]["status"], "requires_human_review")

            table_by_q = {r["question_no"]: r for r in mapping_table}
            self.assertEqual(len(table_by_q), len(self.aam_rubric["questions"]))
            self.assertEqual(table_by_q["4a"]["status"], "requires_human_review")
            self.assertEqual(table_by_q["2c"]["status"], "not_attempted")

    def test_2_aam_grader_partial_credit_visual_priority_and_disagreement_review(self):
        """Tests blind Step A visual DP/graph read (no key leak), partial credit, and OCR/visual disagreement review."""
        with tempfile.TemporaryDirectory() as td:
            p4 = Path(td) / "page_04.jpg"
            p5 = Path(td) / "page_05.jpg"
            Image.new("RGB", (600, 900), "white").save(p4)
            Image.new("RGB", (600, 900), "white").save(p5)

            q_2d = next(q for q in self.aam_rubric["questions"] if q["question_no"] == "2d")
            blind_json = json.dumps({
                "found_relevant_work": True,
                "ocr_text_transcript": "Rod cutting bottom-up DP solved.",
                "algorithms_and_recurrences": "R[0]=0; for i=1..n: q=-inf; for j=1..i: q=max(q, p[j]+R[i-j])",
                "visual_diagrams": "",
                "visual_tables": "Table R[0..6] = [0, 2, 5, 7, 10, 12, 15]",
                "final_answers": "Max revenue = 15 with cuts 2m + 2m + 2m",
                "crossed_out_ignored": "",
                "ocr_visual_disagreements": ["OCR read 13 at index 5 while visual table clearly shows 12"],
                "readability_confidence": 0.78,
            })
            judge_json = json.dumps({
                "diagram_visually_inspected": True,
                "scheme_ambiguous": False,
                "predicates": [
                    {"predicate_id": "P_2d_algorithm", "score_fraction": 1.0, "passed": True, "evidence_confidence": 0.90, "evidence": "R[0]=0; q=max(q, p[j]+R[i-j])", "deduction_explanation": "", "review_reason": ""},
                    {"predicate_id": "P_2d_dp_table_trace", "score_fraction": 1.0, "passed": True, "evidence_confidence": 0.78, "evidence": "Visual table [0, 2, 5, 7, 10, 12, 15] verified on image", "deduction_explanation": "", "review_reason": "Verify OCR vs visual cell index 5"},
                    {"predicate_id": "P_2d_optimal_cuts", "score_fraction": 1.0, "passed": True, "evidence_confidence": 0.92, "evidence": "Max revenue = 15, cuts 2+2+2", "deduction_explanation": "", "review_reason": ""},
                ],
                "reasoning": "Visual DP table matches [0,2,5,7,10,12,15] and optimal revenue 15.",
            })

            r_a = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=blind_json))])
            r_b = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=judge_json))])

            with patch("backend.app.services.aam.aam_grader.metered_chat_completion", side_effect=[r_a, r_b]) as m_llm:
                qr = grade_aam_question(
                    question_no="2d",
                    subject="Advanced Algorithms",
                    max_marks=10.0,
                    original_marks=9.0,
                    rubric_def=q_2d,
                    mapping_entry={"mapping_confidence": 0.94, "evidence": "Rod cutting header + table", "status": "mapped"},
                    page_image_paths=[str(p4), str(p5)],
                    page_numbers=[4, 5],
                )

            step_a_prompt = m_llm.call_args_list[0].kwargs["messages"][0]["content"][0]["text"]
            step_b_prompt = m_llm.call_args_list[1].kwargs["messages"][0]["content"][0]["text"]
            self.assertNotIn("predicates", step_a_prompt.lower())
            self.assertNotIn("OFFICIAL MARKING SCHEME REFERENCE", step_a_prompt)
            self.assertIn("visible_node_labels", step_a_prompt)
            self.assertIn("VISIBLE NODE LABELS DRAWN", step_b_prompt)
            self.assertIn("No supporting student evidence found", step_b_prompt)
            self.assertEqual(qr.suggested_marks, 10.0)
            self.assertTrue(qr.needs_review)  # Due to OCR vs visual disagreement + readability < 0.80
            self.assertEqual(qr.flag, "low_confidence_review")
            self.assertLess(qr.ocr_confidence, 0.80)
            self.assertEqual(qr.page_numbers, [4, 5])

    def test_shared_page_is_rescued_for_teacher_scored_question(self):
        """A second answer on an already-claimed page must not become a false zero."""
        with tempfile.TemporaryDirectory() as td:
            pages = []
            for i in range(1, 4):
                p = Path(td) / f"page_0{i}.jpg"
                Image.new("RGB", (600, 900), "white").save(p)
                pages.append(p)

            # Every answer page is already claimed: Pass 1 saw Q1a on page 2
            # and Q2a at the top of page 3, but missed Q2b lower on page 3.
            pass1_json = json.dumps({
                "next_cover_page": None,
                "mappings": {
                    "1a": {"pages": [2], "evidence": "DP characteristics", "confidence": 0.94, "status": "mapped"},
                    "2a": {"pages": [3], "evidence": "Residual graph", "confidence": 0.92, "status": "mapped"},
                    "2b": {"pages": [], "evidence": "Not seen", "confidence": 0.65, "status": "not_attempted"},
                },
            })
            rescue_json = json.dumps({
                "recovered": {
                    "2b": {"pages": [3], "evidence": "Bipartite matching starts below residual graph", "confidence": 0.83, "misnumbered_as": None, "status": "mapped"},
                }
            })
            p1 = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=pass1_json))])
            p2 = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=rescue_json))])

            with patch("backend.app.services.aam.aam_mapper.metered_chat_completion", side_effect=[p1, p2]) as mocked:
                routed, _, _, table = map_aam_booklet_pages(
                    pages, self.aam_rubric, frontsheet_marks={"2b": 3.0}
                )

            self.assertEqual(mocked.call_count, 2)
            self.assertEqual(routed["2b"]["page_numbers"], [3])
            self.assertIn("Semantic Sweep", routed["2b"]["evidence"])
            self.assertEqual({row["question_no"]: row for row in table}["2b"]["status"], "mapped")

    def test_3_aam_validator_reconciles_sums_and_rechecks_unexplained_zero(self):
        """Tests 10-point validation pass: fixes sum drift & triggers consistency recheck on unexplained 0 vs teacher marks."""
        with tempfile.TemporaryDirectory() as td:
            pages = []
            for i in range(1, 5):
                p = Path(td) / f"page_0{i}.jpg"
                Image.new("RGB", (600, 900), "white").save(p)
                pages.append(p)

            qr_bad_zero = QuestionResult(
                question_no="4b",
                subject="Advanced Algorithms",
                max_marks=10.0,
                original_marks=8.0,
                suggested_marks=0.0,
                transcribed_answer="lis[i]=1; array [10,22,9,33,21,50,41] length=4 O(n^2)",
                ocr_confidence=0.85,
                evaluation_stage="aam_multimodal_evaluated",
                page_numbers=[3],
                page_files=["page_03.jpg"],
                atomic_breakdown=[
                    {"predicate_id": "P_4b_algorithm", "description": "LIS DP", "weight": 4.0, "earned_marks": 0.0, "score_fraction": 0.0, "confidence": 0.85, "evidence_text": ""},
                    {"predicate_id": "P_4b_trace", "description": "Trace", "weight": 4.0, "earned_marks": 0.0, "score_fraction": 0.0, "confidence": 0.85, "evidence_text": ""},
                    {"predicate_id": "P_4b_complexity", "description": "O(n^2)", "weight": 2.0, "earned_marks": 0.0, "score_fraction": 0.0, "confidence": 0.85, "evidence_text": ""},
                ],
                compiler_diagnostics={"diagram_visually_inspected": True},
            )
            recheck_json = json.dumps({
                "predicates": [
                    {"predicate_id": "P_4b_algorithm", "score_fraction": 1.0, "confidence": 0.88, "evidence": "lis[i]=1 + loop", "deduction_explanation": ""},
                    {"predicate_id": "P_4b_trace", "score_fraction": 1.0, "confidence": 0.88, "evidence": "length 4, 10->22->33->50", "deduction_explanation": ""},
                    {"predicate_id": "P_4b_complexity", "score_fraction": 1.0, "confidence": 0.90, "evidence": "O(n^2)", "deduction_explanation": ""},
                ],
                "reasoning": "Consistency pass verified complete valid LIS answer on Page 3.",
            })
            resp_recheck = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=recheck_json))])

            mapping_table = [
                {"question_no": q["question_no"], "expected_topic": q.get("topic", ""), "detected_pages": [3] if q["question_no"] == "4b" else [], "evidence": "Mapped", "mapping_confidence": 0.9, "status": "mapped" if q["question_no"] == "4b" else "not_attempted"}
                for q in self.aam_rubric["questions"]
            ]

            with patch("backend.app.services.aam.aam_validator.metered_chat_completion", return_value=resp_recheck) as m_val:
                res, checks, review_q = validate_aam_results(
                    [qr_bad_zero], self.aam_rubric, mapping_table, pages, allow_recheck=True
                )

            self.assertEqual(m_val.call_count, 1)
            self.assertEqual(res[0].suggested_marks, 10.0)
            self.assertEqual(res[0].evaluation_stage, "aam_consistency_verified")
            self.assertTrue(checks["full_script_searched"])
            self.assertTrue(checks["rubric_allocations_consistent"])
            self.assertTrue(checks["exam_total_within_official_max"])
            self.assertEqual(checks["targeted_rechecks_run"], 1)
            self.assertGreaterEqual(len(review_q), 1)
            self.assertLessEqual(AAM_MAX_USD_PER_SCRIPT, 0.20)
            self.assertLessEqual(AAM_MAX_USD_PER_RUN, 0.20)
            self.assertLessEqual(MAX_USD_PER_SCRIPT, 0.20)  # OOM default cap untouched

    def test_4_aam_strict_015_run_cap_enforced_and_oom_untouched(self):
        """RunMeter strictly blocks AAM execution at cap; validator skips recheck cleanly near cap."""
        with tempfile.TemporaryDirectory() as td:
            meter = RunMeter(
                run_id="test_aam_cap",
                runs_dir=Path(td),
                max_usd_per_script=AAM_MAX_USD_PER_SCRIPT,
                max_usd_per_run=AAM_MAX_USD_PER_RUN,
            )
            meter.run_usd = AAM_MAX_USD_PER_SCRIPT - 0.005
            meter.script_usd["sub_aam"] = AAM_MAX_USD_PER_SCRIPT - 0.005
            tok = set_active_meter(meter)
            stoks = set_call_scope(script_id="sub_aam", stage="aam_validator", question="4b")
            try:
                qr = QuestionResult(
                    question_no="4b",
                    subject="Advanced Algorithms",
                    max_marks=10.0,
                    original_marks=8.0,
                    suggested_marks=0.0,
                    evaluation_stage="aam_multimodal_evaluated",
                    page_numbers=[2],
                    page_files=["page_02.jpg"],
                    atomic_breakdown=[],
                    compiler_diagnostics={"diagram_visually_inspected": True},
                )
                map_tbl = [{"question_no": q["question_no"], "detected_pages": [2] if q["question_no"] == "4b" else []} for q in self.aam_rubric["questions"]]
                res, checks, _ = validate_aam_results([qr], self.aam_rubric, map_tbl, [], allow_recheck=True)
                self.assertEqual(checks["targeted_rechecks_run"], 0)
                self.assertTrue(res[0].needs_review)

                meter.run_usd = AAM_MAX_USD_PER_SCRIPT
                meter.script_usd["sub_aam"] = AAM_MAX_USD_PER_SCRIPT
                with self.assertRaises(BudgetExceededError):
                    meter.check_budget("sub_aam", "4b")
            finally:
                reset_call_scope(stoks)
                reset_active_meter(tok)

    def test_5_aam_cost_reservation_and_or_skip_sweep_efficiency(self):
        """Verifies gpt-4o multi-page reservation accuracy and OR-branch sweep skipping under cap."""
        fake_msgs = [{
            "role": "user",
            "content": [{"type": "text", "text": "x" * 2400}] + [
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AA==", "detail": "high"}}
                for _ in range(11)
            ],
        }]
        res_usd = _conservative_call_reservation_usd("gpt-4o", fake_msgs, {"max_tokens": 1100})
        self.assertLess(res_usd, 0.06)

        with tempfile.TemporaryDirectory() as td:
            pages = []
            for i in range(1, 7):
                p = Path(td) / f"page_0{i}.jpg"
                Image.new("RGB", (600, 900), "white").save(p)
                pages.append(p)

            # All chosen questions mapped (1a,1b,2a,2b,2d,3a,3b), all answer pages 2..6 claimed, OR siblings 2c/4a/4b empty w/ 0 teacher marks
            pass1_json = json.dumps({
                "next_cover_page": None,
                "mappings": {
                    "1a": {"pages": [2], "evidence": "1a", "confidence": 0.95, "status": "mapped"},
                    "1b": {"pages": [2], "evidence": "1b", "confidence": 0.95, "status": "mapped"},
                    "2a": {"pages": [3], "evidence": "2a", "confidence": 0.95, "status": "mapped"},
                    "2b": {"pages": [3], "evidence": "2b", "confidence": 0.95, "status": "mapped"},
                    "2c": {"pages": [], "evidence": "OR skipped", "confidence": 0.92, "status": "not_attempted"},
                    "2d": {"pages": [4], "evidence": "2d", "confidence": 0.95, "status": "mapped"},
                    "3a": {"pages": [5], "evidence": "3a", "confidence": 0.95, "status": "mapped"},
                    "3b": {"pages": [6], "evidence": "3b", "confidence": 0.95, "status": "mapped"},
                    "4a": {"pages": [], "evidence": "OR skipped", "confidence": 0.92, "status": "not_attempted"},
                    "4b": {"pages": [], "evidence": "OR skipped", "confidence": 0.92, "status": "not_attempted"},
                },
            })
            resp_p1 = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=pass1_json))])
            with patch("backend.app.services.aam.aam_mapper.metered_chat_completion", return_value=resp_p1) as m_llm:
                map_aam_booklet_pages(
                    pages,
                    self.aam_rubric,
                    frontsheet_marks={"1a": 5.0, "1b": 3.0, "2a": 4.0, "2b": 3.0, "2d": 10.0, "3a": 10.0, "3b": 9.0},
                    cache_path=Path(td) / "v2_cache.json",
                )
            # Only Pass 1 called; redundant semantic sweep is skipped cleanly!
            self.assertEqual(m_llm.call_count, 1)

    def test_6_both_2c_and_2d_attempted_picks_max_marks(self):
        """When both 2c and 2d are written in AAM, both are evaluated and the max-scoring branch is counted."""
        fake_frontsheet = SimpleNamespace(
            teacher_marks={"1a": 5.0, "1b": 2.0, "2a": 4.0, "2b": 4.0, "2c": 6.0, "3a": 5.0, "3b": 8.0},
            total_teacher_marks=38.0,
        )
        fake_routed = {
            "1a": {"page_images": ["p7.jpg"]},
            "1b": {"page_images": ["p7.jpg"]},
            "2a": {"page_images": ["p2.jpg"]},
            "2b": {"page_images": ["p8.jpg"]},
            "2c": {"page_images": ["p9.jpg"]},
            "2d": {"page_images": ["p3.jpg"]},
            "3a": {"page_images": ["p4.jpg"]},
            "3b": {"page_images": ["p5.jpg", "p6.jpg"]},
        }
        selected = select_aam_questions_to_evaluate(self.aam_rubric, fake_frontsheet, fake_routed)
        selected_qnos = [q["question_no"] for q in selected]
        self.assertIn("2c", selected_qnos)
        self.assertIn("2d", selected_qnos)
        self.assertNotIn("4a", selected_qnos)
        self.assertNotIn("4b", selected_qnos)

        mock_results = [
            QuestionResult(question_no="1a", subject="Advanced Algorithms", max_marks=5.0, original_marks=5.0, suggested_marks=2.5),
            QuestionResult(question_no="1b", subject="Advanced Algorithms", max_marks=5.0, original_marks=2.0, suggested_marks=2.0),
            QuestionResult(question_no="2a", subject="Advanced Algorithms", max_marks=5.0, original_marks=4.0, suggested_marks=3.0),
            QuestionResult(question_no="2b", subject="Advanced Algorithms", max_marks=5.0, original_marks=4.0, suggested_marks=4.5),
            QuestionResult(question_no="2c", subject="Advanced Algorithms", max_marks=10.0, original_marks=6.0, suggested_marks=4.0, page_numbers=[9]),
            QuestionResult(question_no="2d", subject="Advanced Algorithms", max_marks=10.0, original_marks=0.0, suggested_marks=10.0, page_numbers=[3]),
            QuestionResult(question_no="3a", subject="Advanced Algorithms", max_marks=10.0, original_marks=5.0, suggested_marks=4.0),
            QuestionResult(question_no="3b", subject="Advanced Algorithms", max_marks=10.0, original_marks=8.0, suggested_marks=3.0),
        ]
        resolved, notes = resolve_aam_or_best_of_attempted(mock_results, self.aam_rubric, frontsheet_total=38.0)
        by_q = {qr.question_no: qr for qr in resolved}

        # Both 2c and 2d stay visible: 2c marked EXTRA (0 counted), 2d counted (10.0M)!
        self.assertIn("2c", by_q)
        self.assertTrue(by_q["2c"].is_extra)
        self.assertEqual(by_q["2c"].suggested_marks, 0.0)
        self.assertIn("EXTRA (0 counted toward total)", by_q["2c"].justification)

        self.assertIn("2d", by_q)
        self.assertFalse(by_q["2d"].is_extra)
        self.assertEqual(by_q["2d"].suggested_marks, 10.0)
        self.assertEqual(by_q["2d"].original_marks, 10.0)  # Reconciled from 38.0 - 28.0 = 10.0!
        self.assertEqual(round(sum(qr.max_marks for qr in resolved if not qr.is_extra), 1), 50.0)
        self.assertEqual(round(sum(qr.suggested_marks for qr in resolved if not qr.is_extra), 1), 29.0)
        self.assertIn("OR Best-of-Attempted", by_q["2d"].arbitration_note)
        self.assertEqual(len(notes), 1)

        strict_json = build_aam_strict_json_report(
            resolved,
            [{"question_no": q.question_no, "detected_pages": [3] if q.question_no == "2d" else [9] if q.question_no == "2c" else []} for q in resolved],
        )
        self.assertEqual(strict_json["final_total_marks"], 29.0)
        eval_by_id = {e["question_id"]: e for e in strict_json["evaluations"]}
        self.assertTrue(eval_by_id["2c"]["is_extra"])
        self.assertFalse(eval_by_id["2d"]["is_extra"])
        self.assertEqual(eval_by_id["2d"]["mapped_pages"], [3])


if __name__ == "__main__":
    unittest.main()
