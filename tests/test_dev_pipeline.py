"""Offline mocked unit tests for the isolated DEV (23CS5PCDEV - CIE-II) pipeline (NO OpenAI API calls)."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image

from backend.app.main import app  # noqa: F401
from backend.app.config import (
    DEV_MAX_USD_PER_RUN,
    DEV_MAX_USD_PER_SCRIPT,
    RUBRICS_DIR,
)
from backend.app.schemas.submission import QuestionResult
from backend.app.services.frontsheet import (
    FrontSheetResult,
    build_part_caps_from_rubric,
    parse_front_sheet,
    re_solve_frontsheet_with_rubric,
    solve_marks_grid,
)
from backend.app.services.dev import (
    build_dev_strict_json_report,
    compute_dev_teacher_total,
    grade_dev_question,
    map_dev_booklet_pages,
    resolve_dev_best_k_choices,
    select_dev_questions_to_evaluate,
    validate_dev_results,
)
from backend.app.services.pipeline import _resolve_rubric


class TestDEVPipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dev_rubric = json.loads((RUBRICS_DIR / "dev.json").read_text())

    def test_1_dev_rubric_structure_and_frontsheet_cie2_caps(self):
        """DEV CIE-II predicate sums match max_marks, and caps preserve 1a/1b/2a/2b=5M & 2c/2d/3a/3b/4a/4b=10M."""
        for q in self.dev_rubric["questions"]:
            w_sum = round(sum(float(p["weight"]) for p in q["predicates"]), 2)
            self.assertAlmostEqual(w_sum, float(q["max_marks"]), places=2)

        caps = build_part_caps_from_rubric(self.dev_rubric)
        for qn in ("1a", "1b", "2a", "2b"):
            self.assertEqual(caps[qn], 5.0)
        for qn in ("2c", "2d", "3a", "3b", "4a", "4b"):
            self.assertEqual(caps[qn], 10.0)

        raw_extraction = json.dumps({
            "student_name": "Test Student",
            "usn": "1BM24CS100",
            "course_code": "23CS5PCDEV",
            "grand_total": 44.0,
            "marks_table": {
                "1a": 5.0, "1b": 4.0, "Q1_total": 9.0,
                "2a": 4.5, "2b": 5.0, "2c": 8.5, "Q2_total": 18.0,
                "3a": 8.0, "3b": 9.0, "Q3_total": 17.0,
            },
        })
        fs = FrontSheetResult(
            detected=True,
            course_code="23CS5PCDEV",
            teacher_marks={"1a": 5.0, "1b": 4.0, "2a": 4.5, "2b": 5.0, "2c": 8.5, "3a": 8.0, "3b": 9.0},
            total_teacher_marks=44.0,
            raw_extraction=raw_extraction,
        )
        re_solved = re_solve_frontsheet_with_rubric(fs, self.dev_rubric)
        self.assertEqual(re_solved.teacher_marks["2a"], 4.5)
        self.assertEqual(re_solved.teacher_marks["2b"], 5.0)
        self.assertEqual(re_solved.teacher_marks["2c"], 8.5)
        self.assertEqual(re_solved.teacher_marks["2d"], 0.0)
        self.assertEqual(re_solved.total_teacher_marks, 44.0)

    def test_2_dev_part_b_2c_or_2d_best_marks_and_extra_tagging(self):
        """When both 2c and 2d are written alongside mandatory 2a+2b, higher-scoring counts and extra is EXTRA."""
        fake_frontsheet = SimpleNamespace(
            teacher_marks={"1a": 4.0, "1b": 5.0, "2a": 5.0, "2b": 4.0, "2c": 8.5, "2d": 0.0, "3a": 9.0, "3b": 8.0},
            total_teacher_marks=43.5,
        )
        fake_routed = {
            "1a": {"page_images": ["p2.jpg"]},
            "1b": {"page_images": ["p2.jpg"]},
            "2a": {"page_images": ["p3.jpg"]},
            "2b": {"page_images": ["p3.jpg"]},
            "2c": {"page_images": ["p4.jpg"]},
            "2d": {"page_images": ["p5.jpg"]},
            "3a": {"page_images": ["p6.jpg"]},
            "3b": {"page_images": ["p7.jpg"]},
        }
        selected = select_dev_questions_to_evaluate(self.dev_rubric, fake_frontsheet, fake_routed)
        sel_qnos = [q["question_no"] for q in selected]
        for qn in ("1a", "1b", "2a", "2b", "2c", "2d", "3a", "3b"):
            self.assertIn(qn, sel_qnos)
        self.assertNotIn("4a", sel_qnos)
        self.assertNotIn("4b", sel_qnos)

        mock_results = [
            QuestionResult(question_no="1a", subject="Data Exploration and Visualization", max_marks=5.0, original_marks=4.0, suggested_marks=4.5, page_numbers=[2]),
            QuestionResult(question_no="1b", subject="Data Exploration and Visualization", max_marks=5.0, original_marks=5.0, suggested_marks=5.0, page_numbers=[2]),
            QuestionResult(question_no="2a", subject="Data Exploration and Visualization", max_marks=5.0, original_marks=5.0, suggested_marks=5.0, page_numbers=[3]),
            QuestionResult(question_no="2b", subject="Data Exploration and Visualization", max_marks=5.0, original_marks=4.0, suggested_marks=4.5, page_numbers=[3]),
            QuestionResult(question_no="2c", subject="Data Exploration and Visualization", max_marks=10.0, original_marks=8.5, suggested_marks=8.5, page_numbers=[4]),
            QuestionResult(question_no="2d", subject="Data Exploration and Visualization", max_marks=10.0, original_marks=0.0, suggested_marks=6.0, page_numbers=[5]),
            QuestionResult(question_no="3a", subject="Data Exploration and Visualization", max_marks=10.0, original_marks=9.0, suggested_marks=8.5, page_numbers=[6]),
            QuestionResult(question_no="3b", subject="Data Exploration and Visualization", max_marks=10.0, original_marks=8.0, suggested_marks=8.0, page_numbers=[7]),
        ]

        resolved, best_notes = resolve_dev_best_k_choices(mock_results, self.dev_rubric, frontsheet_total=43.5)
        by_q = {qr.question_no: qr for qr in resolved}

        self.assertFalse(by_q["2c"].is_extra)
        self.assertTrue(by_q["2d"].is_extra)
        self.assertEqual(by_q["2d"].suggested_marks, 0.0)
        self.assertIn("EXTRA (0 counted toward total)", by_q["2d"].justification)
        self.assertEqual(round(sum(q.max_marks for q in resolved if not q.is_extra), 1), 50.0)
        self.assertEqual(round(sum(q.suggested_marks for q in resolved if not q.is_extra), 1), 44.0)
        self.assertEqual(len(best_notes), 1)

        with tempfile.TemporaryDirectory() as td:
            p2 = Path(td) / "page_02.jpg"
            Image.new("RGB", (600, 900), "white").save(p2)
            map_tbl = [
                {"question_no": q["question_no"], "detected_pages": [2] if q["question_no"] in by_q else [], "status": "mapped" if q["question_no"] in by_q else "not_attempted"}
                for q in self.dev_rubric["questions"]
            ]
            validated, checks, _ = validate_dev_results(resolved, self.dev_rubric, map_tbl, [p2, p2, p2, p2, p2, p2, p2], allow_recheck=False)
            self.assertTrue(checks["exam_total_within_official_max"])
            self.assertEqual(checks["active_max_total"], 50.0)

            strict = build_dev_strict_json_report(validated, map_tbl)
            self.assertEqual(strict["final_total_marks"], 44.0)
            eval_map = {e["question_id"]: e for e in strict["evaluations"]}
            self.assertTrue(eval_map["2d"]["is_extra"])
            self.assertFalse(eval_map["2c"]["is_extra"])

    def test_3_dev_mapper_2d_skip_and_grader_blind_pandas_equivalence(self):
        """DEV CIE-II mapper skips sweep on unchosen OR questions; Step A leaks zero rubric keys; $0.15 cap set."""
        with tempfile.TemporaryDirectory() as td:
            pages = []
            for i in range(1, 8):
                p = Path(td) / f"page_0{i}.jpg"
                Image.new("RGB", (600, 900), "white").save(p)
                pages.append(p)

            pass1_json = json.dumps({
                "next_cover_page": None,
                "mappings": {
                    "1a": {"pages": [2], "evidence": "Skewness types & tails", "confidence": 0.94, "status": "mapped"},
                    "1b": {"pages": [2], "evidence": "5 Aesthetic properties", "confidence": 0.94, "status": "mapped"},
                    "2a": {"pages": [3], "evidence": "Univariate/Bivariate/Multivariate", "confidence": 0.95, "status": "mapped"},
                    "2b": {"pages": [3], "evidence": "Energy drinks causation", "confidence": 0.95, "status": "mapped"},
                    "2c": {"pages": [], "evidence": "2d Retail sales chosen", "confidence": 0.92, "status": "not_attempted"},
                    "2d": {"pages": [4], "evidence": "Grouped vs Stacked Bar Chart", "confidence": 0.93, "status": "mapped"},
                    "3a": {"pages": [5], "evidence": "Crop yield time series", "confidence": 0.92, "status": "mapped"},
                    "3b": {"pages": [6, 7], "evidence": "Vehicle groupby Type/Fuel", "confidence": 0.93, "status": "mapped"},
                    "4a": {"pages": [], "evidence": "OR skipped", "confidence": 0.92, "status": "not_attempted"},
                    "4b": {"pages": [], "evidence": "OR skipped", "confidence": 0.92, "status": "not_attempted"},
                },
            })
            resp_map = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=pass1_json))])
            with patch("backend.app.services.dev.dev_mapper.metered_chat_completion", return_value=resp_map) as m_map:
                routed, _, active_cnt, _ = map_dev_booklet_pages(
                    pages,
                    self.dev_rubric,
                    frontsheet_marks={"1a": 5.0, "1b": 4.0, "2a": 5.0, "2b": 4.0, "2d": 9.0, "3a": 8.0, "3b": 9.0},
                    cache_path=Path(td) / "v2_cache.json",
                )
            self.assertEqual(m_map.call_count, 1)
            map_prompt = m_map.call_args_list[0].kwargs["messages"][0]["content"][0]["text"]
            self.assertIn("DISAMBIGUATE `2c` vs `2d`", map_prompt)
            self.assertEqual(active_cnt, 7)
            self.assertEqual(routed["3b"]["page_numbers"], [6, 7])
            self.assertEqual(routed["2d"]["page_numbers"], [4])

            q_3b = next(q for q in self.dev_rubric["questions"] if q["question_no"] == "3b")
            blind_json = json.dumps({
                "found_relevant_work": True,
                "visible_diagram_elements": [],
                "ocr_text_transcript": "Diesel buses have highest fuel and maintenance costs; positive correlation between distance and fuel.",
                "python_pandas_code": (
                    "grouped = df.groupby(['Type', 'Fuel'])[['Distance_Travelled', 'Fuel_Consumed', 'Maintenance_Cost']].mean()\n"
                    "df['Distance_Travelled'] = df['Distance_Travelled'] * 1.15\n"
                    "r = df['Distance_Travelled'].corr(df['Fuel_Consumed'])"
                ),
                "visual_tables": "Bus Diesel: 295.0, 29.5, 3425.0 | Car Diesel: 195.0, 11.0, 1750.0 | Car Petrol: 135.0, 11.0, 1650.0",
                "final_answers": "Correlation r = 0.9497 (positive)",
                "ocr_visual_disagreements": [],
                "readability_confidence": 0.93,
            })
            judge_json = json.dumps({
                "diagram_visually_inspected": True,
                "scheme_ambiguous": False,
                "predicates": [
                    {"predicate_id": "P_3b_code_dataset_groupby", "score_fraction": 1.0, "passed": True, "evidence_confidence": 0.93, "evidence": "df.groupby(['Type', 'Fuel'])...mean()", "deduction_explanation": ""},
                    {"predicate_id": "P_3b_code_transform", "score_fraction": 1.0, "passed": True, "evidence_confidence": 0.93, "evidence": "df['Distance_Travelled'] * 1.15", "deduction_explanation": ""},
                    {"predicate_id": "P_3b_code_corr", "score_fraction": 1.0, "passed": True, "evidence_confidence": 0.93, "evidence": "df['Distance_Travelled'].corr(df['Fuel_Consumed'])", "deduction_explanation": ""},
                    {"predicate_id": "P_3b_output_values", "score_fraction": 1.0, "passed": True, "evidence_confidence": 0.93, "evidence": "Bus Diesel 295.0, r=0.9497", "deduction_explanation": ""},
                    {"predicate_id": "P_3b_interpretation_strategy", "score_fraction": 1.0, "passed": True, "evidence_confidence": 0.93, "evidence": "Diesel buses highest cost; positive correlation", "deduction_explanation": ""},
                ],
                "reasoning": "Complete pandas implementation with equivalent * 1.15 transform and accurate outputs.",
            })
            r_a = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=blind_json))])
            r_b = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=judge_json))])

            def _fake_dev_metered(**kwargs):
                # Stage-routed mock: blind reads are per-page now (2 calls) + 1 judge call.
                if kwargs.get("stage") == "dev_scheme_judge":
                    return r_b
                return r_a

            with patch("backend.app.services.dev.dev_grader.metered_chat_completion", side_effect=_fake_dev_metered) as m_gr:
                qr = grade_dev_question(
                    "3b", "Data Exploration and Visualization", 10.0, 9.0, q_3b,
                    mapping_entry={"mapping_confidence": 0.93, "evidence": "Vehicle groupby Type/Fuel", "status": "mapped"},
                    page_image_paths=[str(pages[5]), str(pages[6])],
                    page_numbers=[6, 7],
                )
            # Verify Stage 1 sent detail='low' and zero rubric leakage in Stage 2 + text-only Stage 3
            stage1_blocks = m_map.call_args_list[0].kwargs["messages"][0]["content"]
            img_details = [b["image_url"]["detail"] for b in stage1_blocks if b.get("type") == "image_url"]
            self.assertTrue(len(img_details) > 0 and all(d == "low" for d in img_details))

            step_a_msg_content = m_gr.call_args_list[0].kwargs["messages"][0]["content"]
            step_a_prompt = step_a_msg_content[0]["text"]
            self.assertNotIn("OFFICIAL MARKING SCHEME REFERENCE", step_a_prompt)
            self.assertIn("STRICT QUESTION BOUNDARY SCOPING", step_a_prompt)
            self.assertIn("python_pandas_code", step_a_prompt)

            # Stage 3 MUST be text-only (no image_url blocks) with temperature=0.0 and concise max_tokens.
            # Per-page Stage 2 now makes 2 dev_blind_read calls (pages 6, 7); the judge is found by stage.
            judge_calls = [c for c in m_gr.call_args_list if c.kwargs.get("stage") == "dev_scheme_judge"]
            self.assertEqual(len(judge_calls), 1)
            step_b_kwargs = judge_calls[0].kwargs
            step_b_content = step_b_kwargs["messages"][0]["content"]
            self.assertIsInstance(step_b_content, str)
            self.assertEqual(step_b_kwargs["temperature"], 0.0)
            self.assertLessEqual(step_b_kwargs["max_tokens"], 750)

            self.assertEqual(qr.suggested_marks, 10.0)
            self.assertLessEqual(DEV_MAX_USD_PER_SCRIPT, 0.20)
            self.assertLessEqual(DEV_MAX_USD_PER_RUN, 0.20)

    def test_5_local_preprocessing_budget_manager_and_contradiction_check(self):
        """Verifies zero-API preprocessing (sideways orient, ink crop, blank/X filter, <=1024x1536), $0.14 downgrade, and contradiction 0M."""
        from PIL import ImageDraw
        from backend.app.services.llm_client import (
            TokenBudgetManager,
            reset_active_meter,
            reset_call_scope,
            set_active_meter,
            set_call_scope,
        )
        from backend.app.services.preprocessing import (
            detect_local_sideways_rotation,
            preprocess_script_pages,
            resize_to_2_tile_max,
        )

        # 1. Strict 2-tile max resizing (short <= 768, long <= 1024)
        big = Image.new("RGB", (2160, 2880), "white")
        resized = resize_to_2_tile_max(big, max_short=768, max_long=1024)
        self.assertLessEqual(min(resized.size), 768)
        self.assertLessEqual(max(resized.size), 1024)

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            p_cover = td_p / "page_01.jpg"
            Image.new("RGB", (768, 1024), "white").save(p_cover)

            # Page 2: Sideways rotated (landscape with dense vertical ink strokes representing horizontal lines rotated 90 deg)
            p_side = td_p / "page_02.jpg"
            im_side = Image.new("RGB", (1400, 900), "white")
            d_side = ImageDraw.Draw(im_side)
            for x in range(320, 1200, 45):
                d_side.rectangle([x, 120, x + 12, 760], fill=(20, 20, 20))
            im_side.save(p_side)
            self.assertIn(detect_local_sideways_rotation(str(p_side)), (90, 270))

            # Page 3: Completely blank page
            p_blank = td_p / "page_03.jpg"
            Image.new("RGB", (800, 1100), "white").save(p_blank)

            # Page 4: Giant diagonal 'X' crossed-out blank page
            p_cross = td_p / "page_04.jpg"
            im_cross = Image.new("RGB", (800, 1100), "white")
            d_cross = ImageDraw.Draw(im_cross)
            d_cross.line([(60, 60), (740, 1040)], fill=(15, 15, 15), width=6)
            d_cross.line([(740, 60), (60, 1040)], fill=(15, 15, 15), width=6)
            im_cross.save(p_cross)

            # Page 5: Upright page with content only in top-left quarter (empty bottom/right should crop!)
            p_top = td_p / "page_05.jpg"
            im_top = Image.new("RGB", (1600, 2200), "white")
            d_top = ImageDraw.Draw(im_top)
            for y in range(120, 520, 40):
                d_top.rectangle([120, y, 760, y + 12], fill=(20, 20, 20))
            im_top.save(p_top)

            prep = preprocess_script_pages([p_cover, p_side, p_blank, p_cross, p_top], out_dir=td_p / "prep")
            self.assertIn(3, prep["blank_pages"])
            # Diagonal-slash/'X' rejection is disabled so crossed_out_pages stays empty
            self.assertEqual(prep["crossed_out_pages"], [])
            self.assertIn("page_02.jpg", prep["locally_rotated"])
            for proc_p in prep["processed_pages"][1:]:
                with Image.open(proc_p) as im_chk:
                    self.assertLessEqual(min(im_chk.size), 1024)
                    self.assertLessEqual(max(im_chk.size), 1536)

            # Verify truly blank pages are skipped in Stage 1 low-detail call while crossed pages are preserved
            pass1_json = json.dumps({
                "next_cover_page": None,
                "mappings": {
                    "1a": {"pages": [5], "evidence": "Header 1a", "confidence": 0.92, "status": "mapped"},
                },
            })
            resp_map = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=pass1_json))])
            with patch("backend.app.services.dev.dev_mapper.metered_chat_completion", return_value=resp_map) as m_map:
                map_dev_booklet_pages(
                    prep["processed_pages"],
                    self.dev_rubric,
                    blank_pages={3},
                )
            sent_imgs = [b for b in m_map.call_args_list[0].kwargs["messages"][0]["content"] if b.get("type") == "image_url"]
            # Cover (1) + active pages (2, 4, 5) = 4 images (truly blank page 3 skipped!)
            self.assertEqual(len(sent_imgs), 4)

            # 2. TokenBudgetManager ($0.14 soft ceiling auto-downgrades non-diagram pages to 'low')
            mgr = TokenBudgetManager(run_id="tbm_test", runs_dir=td_p, hard_cap_usd=0.15, soft_ceiling_usd=0.14)
            mgr.script_usd["s1"] = 0.05
            self.assertEqual(mgr.recommended_image_detail("s1", is_diagram=False, model="gpt-4o-mini"), "high")
            mgr.script_usd["s1"] = 0.135
            self.assertEqual(mgr.recommended_image_detail("s1", is_diagram=False, model="gpt-4o-mini"), "low")
            summary = mgr.get_script_cost_summary("s1")
            self.assertEqual(summary["downgraded_to_low_count"], 1)
            self.assertEqual(summary["hard_cap_usd"], 0.15)
            self.assertEqual(summary["soft_ceiling_usd"], 0.14)

            # 3. Contradiction Check forces 0.0 marks even if matching keywords appear
            q_2b = next(q for q in self.dev_rubric["questions"] if q["question_no"] == "2b")
            tok = set_active_meter(mgr)
            stoks = set_call_scope(script_id="s1", stage="test", question="2b")
            try:
                blind_c = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
                    "found_relevant_work": True,
                    "visible_diagram_elements": [],
                    "ocr_text_transcript": "Exercise duration and energy drinks show positive correlation, so correlation proves causation directly.",
                    "python_pandas_code": "",
                    "visual_tables": "",
                    "final_answers": "Energy drinks cause longer exercise.",
                    "ocr_visual_disagreements": [],
                    "readability_confidence": 0.92,
                })))])
                judge_c = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
                    "diagram_visually_inspected": True,
                    "scheme_ambiguous": False,
                    "predicates": [
                        {"predicate_id": "P_2b_scenario", "score_fraction": 0.8, "passed": True, "contradiction_detected": True, "evidence_confidence": 0.9, "evidence": "correlation proves causation directly", "deduction_explanation": "Directly contradicts scenario requirement"},
                        {"predicate_id": "P_2b_analysis", "score_fraction": 0.0, "passed": False, "contradiction_detected": True, "evidence_confidence": 0.9, "evidence": "correlation proves causation", "deduction_explanation": "Failed to distinguish correlation vs causation"},
                        {"predicate_id": "P_2b_justification", "score_fraction": 0.0, "passed": False, "contradiction_detected": True, "evidence_confidence": 0.9, "evidence": "Energy drinks cause longer exercise", "deduction_explanation": "Claims causation directly"},
                        {"predicate_id": "P_2b_conclusion", "score_fraction": 0.0, "passed": False, "contradiction_detected": True, "evidence_confidence": 0.9, "evidence": "Energy drinks cause longer exercise", "deduction_explanation": "Recommends opposite conclusion"},
                    ],
                    "reasoning": "Zero awarded due to direct contradiction claiming correlation proves causation.",
                })))])
                with patch("backend.app.services.dev.dev_grader.metered_chat_completion", side_effect=[blind_c, judge_c]) as m_c:
                    qr_c = grade_dev_question(
                        "2b", "Data Exploration and Visualization", 5.0, 4.0, q_2b,
                        mapping_entry={"mapping_confidence": 0.92, "evidence": "Energy drinks", "status": "mapped"},
                        page_image_paths=[str(p_top)],
                        page_numbers=[5],
                    )
                # Verify P_2b_scenario was zeroed despite model emitting score_fraction=0.8 because contradiction_detected=True!
                self.assertEqual(qr_c.suggested_marks, 0.0)
                # Also verify near-$0.14 budget auto-downgraded Stage 2 non-diagram image detail to 'low'!
                stage2_img = [b for b in m_c.call_args_list[0].kwargs["messages"][0]["content"] if b.get("type") == "image_url"][0]
                self.assertEqual(stage2_img["image_url"]["detail"], "low")
            finally:
                reset_call_scope(stoks)
                reset_active_meter(tok)

    def test_dev_rubric_resolution_and_blank_teacher_total(self):
        # 1. Bare prefix "23CS" + course_title "DEV" must route to DEV (not AAM alphabetically)
        _, resolved = _resolve_rubric(
            {"subject": "aam"},
            course_code="23CS",
            course_title="DEV",
        )
        self.assertEqual(resolved.get("subject_id"), "dev")

        # Full/suffix code still routes to AAM cleanly
        _, resolved_aam = _resolve_rubric(
            {"subject": "oom"},
            course_code="23CS5PEAAM",
            course_title="",
        )
        self.assertEqual(resolved_aam.get("subject_id"), "aam")

        # 2. Verify compound expression & noisy digit parsing + high-res crop helper + B&W-safe prompt
        from backend.app.services.frontsheet import _parse_mark_value
        from backend.app.services.frontsheet.grid_extractor import (
            _GRID_EXTRACTION_PROMPT,
            _crop_marks_table_b64,
        )
        self.assertEqual(_parse_mark_value("8+1"), 9.0)
        self.assertEqual(_parse_mark_value("8+1=9"), 9.0)
        self.assertEqual(_parse_mark_value("4 (arrow)"), 4.0)
        self.assertEqual(_parse_mark_value("9/10"), 9.0)
        self.assertIsNone(_parse_mark_value("-", default_none=True))
        self.assertNotIn("vertical green grid lines", _GRID_EXTRACTION_PROMPT)
        self.assertIn("black, blue, or red ink", _GRID_EXTRACTION_PROMPT)

        # 3. Mock Layer 1 grid extraction matching DEV CIE-II script (blank TOTALs, "8+1=9" / "4 (arrow)" / "6")
        raw_grid = {
            "is_frontsheet": True,
            "student_name": "N. SREEKAR REDDY",
            "usn": "1BF24CS187",
            "course_title": "DEV",
            "course_code": "23CS",
            "row_totals": {
                "Q1_total": None, "Q2_total": None, "Q3_total": None,
                "Q4_total": None, "Q5_total": None, "Q6_total": None,
            },
            "marks_table": {
                "1a": 5, "1b": 2, "1c": None, "1d": None,
                "2a": 5, "2b": "4 (arrow)", "2c": 6, "2d": None,
                "3a": 6, "3b": "8+1", "3c": None, "3d": None,
                "4a": None, "4b": None, "4c": None, "4d": None,
            },
            "grand_total": None,
        }
        with tempfile.TemporaryDirectory() as td:
            p1 = Path(td) / "page_01.jpg"
            Image.new("RGB", (779, 1024), color="white").save(p1)
            b64_crop = _crop_marks_table_b64(str(p1))
            self.assertTrue(bool(b64_crop))
            with patch("backend.app.services.frontsheet.extract_frontsheet_grid", return_value=(raw_grid, json.dumps(raw_grid))):
                fs_initial = parse_front_sheet(str(p1), page_index=0, part_max_caps=build_part_caps_from_rubric(resolved_aam))

        self.assertEqual(fs_initial.teacher_marks["2b"], 4.0)
        self.assertEqual(fs_initial.teacher_marks["3b"], 9.0)
        fs_dev = re_solve_frontsheet_with_rubric(fs_initial, self.dev_rubric)
        self.assertFalse(fs_dev.needs_manual_review)
        # Under CIE-II: 1a(5)+1b(2)=7 + 2a(5)+2b(4)+max(2c=6,2d=0)=15 + max(3a+3b=15, 4a+4b=0)=15 => 37.0
        eff_total = compute_dev_teacher_total(fs_dev, self.dev_rubric)
        self.assertEqual(eff_total, 37.0)

        # Explicit grand_total written by teacher should be honored when present
        raw_explicit = json.loads(json.dumps(raw_grid))
        raw_explicit["marks_table"]["grand_total"] = 35
        raw_explicit["grand_total"] = 35
        fs_dev.raw_extraction = json.dumps(raw_explicit)
        self.assertEqual(compute_dev_teacher_total(fs_dev, self.dev_rubric), 35.0)

    def test_6_frontsheet_grid_cell_segmentation_locks_empty_cells_and_separates_2b_2c(self):
        """Verifies deterministic 6x5 grid segmentation, dark-ink isolation on red-over-black cells, and empty-cell locking."""
        from PIL import ImageDraw
        from backend.app.services.frontsheet.cell_segmenter import segment_marks_grid_cells
        from backend.app.services.frontsheet.grid_extractor import extract_frontsheet_grid

        with tempfile.TemporaryDirectory() as td:
            p1 = Path(td) / "page_01_grid.jpg"
            w, h = 1000, 1400
            im = Image.new("RGB", (w, h), "white")
            d = ImageDraw.Draw(im)
            vx = [80, 190, 310, 420, 520, 620, 720, 820, 920]
            hy = [710, 745, 780, 825, 870, 915, 960, 1005, 1050, 1110]
            for y in hy:
                d.line([(vx[0], y), (vx[-1], y)], fill=(20, 20, 20), width=3)
            for x in vx:
                d.line([(x, hy[0]), (x, hy[-1])], fill=(20, 20, 20), width=3)

            def draw_mark(row, col_idx, color=(15, 15, 15)):
                x0, x1 = vx[col_idx] + 22, vx[col_idx + 1] - 22
                y0, y1 = hy[1 + row] + 12, hy[2 + row] - 8
                d.rectangle([x0, y0, x0 + 20, y1], fill=color)

            draw_mark(1, 3)  # 1a
            draw_mark(1, 4)  # 1b
            draw_mark(2, 3)  # 2a
            draw_mark(2, 4)  # 2b black + overlapping red arrow
            draw_mark(2, 4, color=(200, 20, 20))
            draw_mark(2, 5)  # 2c
            draw_mark(3, 3)  # 3a
            draw_mark(3, 4)  # 3b
            draw_mark(5, 3, color=(210, 20, 20))  # pure red OOM mark
            im.save(p1, quality=95)

            seg = segment_marks_grid_cells(str(p1))
            self.assertIsNotNone(seg)
            self.assertEqual(seg["occupied_ids"], ["1a", "1b", "2a", "2b", "2c", "3a", "3b", "5a"])
            self.assertIn("4c", seg["empty_ids"])
            self.assertIn("Q2_total", seg["empty_ids"])
            self.assertIn("grand_total", seg["empty_ids"])

            hallucinated_json = json.dumps({
                "student_name": "N. SREEKAR REDDY",
                "usn": "1BF24CS187",
                "course_title": "DEV",
                "course_code": "23CS",
                "grand_total": 37,
                "row_totals": {"Q1_total": 7, "Q2_total": 15, "Q3_total": 15, "Q4_total": None, "Q5_total": None, "Q6_total": None},
                "marks_table": {
                    "1a": 5, "1b": 2, "1c": None, "1d": None,
                    "2a": 5, "2b": 4, "2c": 6, "2d": None,
                    "3a": 6, "3b": "8+1", "3c": None, "3d": None,
                    "4a": None, "4b": None, "4c": 6, "4d": None,
                    "5a": 3, "5b": None, "5c": None, "5d": None,
                    "6a": None, "6b": None, "6c": None, "6d": None,
                },
            })
            resp_fs = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=hallucinated_json))])
            with patch("backend.app.services.frontsheet.grid_extractor.metered_chat_completion", return_value=resp_fs) as m_fs:
                parsed, _ = extract_frontsheet_grid(str(p1))

            msg_content = m_fs.call_args_list[0].kwargs["messages"][0]["content"]
            self.assertEqual(len([c for c in msg_content if c.get("type") == "image_url"]), 3)
            self.assertIn("IMAGE 3 OCCUPIED CELLS VERIFIED", msg_content[-1]["text"])
            self.assertIsNone(parsed["marks_table"]["4c"])
            self.assertIsNone(parsed["grand_total"])
            self.assertEqual(parsed["marks_table"]["2b"], 4)
            self.assertEqual(parsed["marks_table"]["2c"], 6)
            self.assertEqual(parsed["marks_table"]["3b"], "8+1")
            self.assertEqual(parsed["marks_table"]["5a"], 3)

    def test_7_multipage_continuation_inheritance_bleed_split_and_q3b_rules(self):
        """Verifies Stage 1 continuation inheritance (stopping at blank pages), 1a->1b regex bleed split, 4-page grading & Q3b partial credit rules."""
        from backend.app.services.dev import (
            extract_dev_question_blind,
            grade_dev_question_from_extract,
            split_and_merge_leading_bleed,
        )

        with tempfile.TemporaryDirectory() as td:
            pages = []
            for i in range(1, 15):
                p = Path(td) / f"page_{i:02d}.jpg"
                Image.new("RGB", (600, 800), "white").save(p)
                pages.append(p)

            # 1. Stage 1 maps 3b -> [12, 13], leaving non-blank Page 14 unclaimed -> must inherit to [12, 13, 14]!
            pass1 = json.dumps({
                "next_cover_page": None,
                "mappings": {
                    "1a": {"pages": [2], "evidence": "1a", "confidence": 0.94, "status": "mapped"},
                    "1b": {"pages": [3, 4], "evidence": "1b", "confidence": 0.94, "status": "mapped"},
                    "2a": {"pages": [5], "evidence": "2a", "confidence": 0.94, "status": "mapped"},
                    "2b": {"pages": [6], "evidence": "2b", "confidence": 0.94, "status": "mapped"},
                    "2c": {"pages": [7, 8], "evidence": "2c", "confidence": 0.94, "status": "mapped"},
                    "3a": {"pages": [9, 10], "evidence": "3a", "confidence": 0.94, "status": "mapped"},
                    "3b": {"pages": [11, 12, 13], "evidence": "3b code", "confidence": 0.93, "status": "mapped"},
                },
            })
            resp_map = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=pass1))])
            with patch("backend.app.services.dev.dev_mapper.metered_chat_completion", return_value=resp_map):
                routed, _, _, _ = map_dev_booklet_pages(pages, self.dev_rubric, blank_pages=set())
            self.assertEqual(routed["3b"]["page_numbers"], [11, 12, 13, 14])

            # If Page 13 is flagged blank/crossed-out, Page 14 after it must NOT inherit from Page 12!
            pass1_gap = json.loads(pass1)
            pass1_gap["mappings"]["3b"]["pages"] = [11, 12]
            resp_gap = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(pass1_gap)))])
            resp_sw = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({"recovered": {}})))])
            with patch("backend.app.services.dev.dev_mapper.metered_chat_completion", side_effect=[resp_gap, resp_sw]):
                routed_gap, _, _, _ = map_dev_booklet_pages(pages, self.dev_rubric, blank_pages={13})
            self.assertEqual(routed_gap["3b"]["page_numbers"], [11, 12])

            # 2. Strict header bleed splitting: 1b starts with trailing 1a conclusion before "1b)"
            q1a = next(q for q in self.dev_rubric["questions"] if q["question_no"] == "1a")
            q1b = next(q for q in self.dev_rubric["questions"] if q["question_no"] == "1b")
            q3b = next(q for q in self.dev_rubric["questions"] if q["question_no"] == "3b")

            ext_1a = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
                "found_relevant_work": True, "leading_prior_text": "",
                "visible_diagram_elements": [], "ocr_text_transcript": "1a) Positive skew has right tail.",
                "python_pandas_code": "", "visual_tables": "", "final_answers": "", "ocr_visual_disagreements": [], "readability_confidence": 0.9,
            })))])
            ext_1b = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
                "found_relevant_work": True, "leading_prior_text": "",
                "visible_diagram_elements": [],
                "ocr_text_transcript": "In Negative skewness mean is on left side due to extreme low values.\n\n1b) Data attributes mapped to Position, Colour, Size, Shape, Line Width.",
                "python_pandas_code": "", "visual_tables": "", "final_answers": "", "ocr_visual_disagreements": [], "readability_confidence": 0.9,
            })))])
            ext_1b_cont = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
                "found_relevant_work": True, "leading_prior_text": "",
                "visible_diagram_elements": [],
                "ocr_text_transcript": "1b) Data attributes mapped to Position, Colour, Size, Shape, Line Width (continued).",
                "python_pandas_code": "", "visual_tables": "", "final_answers": "", "ocr_visual_disagreements": [], "readability_confidence": 0.9,
            })))])
            ext_3b = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
                "found_relevant_work": True, "leading_prior_text": "",
                "visible_diagram_elements": [], "ocr_text_transcript": "Bus with diesel has higher fuel and maintenance cost.",
                "python_pandas_code": "df.groupby(['Type', 'Fuel'])['Distance_Travelled'].mean()\ndf.groupby(['Type', 'Fuel'])['Fuel_Consumed'].mean()",
                "visual_tables": "Bus Diesel 295, 29.5", "final_answers": "", "ocr_visual_disagreements": [], "readability_confidence": 0.9,
            })))])

            def fake_metered_ext(**kwargs):
                # Per-page Stage 2: blind reads are now 1 call per page. Route by question;
                # for 1b, page 3 carries the 1a bleed while page 4 is a clean continuation.
                q = kwargs.get("question")
                if q == "1a":
                    return ext_1a
                if q == "1b":
                    prompt = str(kwargs["messages"][0]["content"][0].get("text", ""))
                    return ext_1b if "Page 3 (" in prompt else ext_1b_cont
                return ext_3b

            with patch("backend.app.services.dev.dev_grader.metered_chat_completion", side_effect=fake_metered_ext) as m_ext:
                b_1a = extract_dev_question_blind("1a", "DEV", 5.0, 5.0, q1a, page_image_paths=[str(pages[1])], page_numbers=[2])
                b_1b = extract_dev_question_blind("1b", "DEV", 5.0, 2.0, q1b, page_image_paths=[str(pages[2]), str(pages[3])], page_numbers=[3, 4])
                b_3b = extract_dev_question_blind("3b", "DEV", 10.0, 9.0, q3b, page_image_paths=[str(pages[10]), str(pages[11]), str(pages[12]), str(pages[13])], page_numbers=[11, 12, 13, 14])

            # Verify 4-page answer (pages 11, 12, 13, 14) is read as 4 SEPARATE per-page
            # dev_blind_read calls (1 image each) instead of truncating/pooling to 3!
            self.assertEqual(b_3b["used_page_nums"], [11, 12, 13, 14])
            blind_calls_3b = [
                c for c in m_ext.call_args_list
                if c.kwargs.get("stage") == "dev_blind_read" and c.kwargs.get("question") == "3b"
            ]
            self.assertEqual(len(blind_calls_3b), 4)
            for c in blind_calls_3b:
                imgs = [blk for blk in c.kwargs["messages"][0]["content"] if blk.get("type") == "image_url"]
                self.assertEqual(len(imgs), 1)
            pages_seen_3b = set()
            for c in blind_calls_3b:
                prompt_text = c.kwargs["messages"][0]["content"][0]["text"]
                for pn in (11, 12, 13, 14):
                    if f"Page {pn} (" in prompt_text:
                        pages_seen_3b.add(pn)
            self.assertEqual(pages_seen_3b, {11, 12, 13, 14})

            bundles = {"1a": b_1a, "1b": b_1b, "3b": b_3b}
            split_and_merge_leading_bleed(bundles, ["1a", "1b", "3b"])
            self.assertIn("Negative skewness", bundles["1a"]["blind_data"]["ocr_text_transcript"])
            self.assertIn("Continuation from Page 3", bundles["1a"]["blind_data"]["ocr_text_transcript"])
            self.assertNotIn("Negative skewness", bundles["1b"]["blind_data"]["ocr_text_transcript"])
            self.assertTrue(bundles["1b"]["blind_data"]["ocr_text_transcript"].startswith("1b)"))

            # Verify Stage 3 grading prompt includes multi-statement & numerical partial credit rules
            judge_ok = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
                "diagram_visually_inspected": True, "scheme_ambiguous": False,
                "predicates": [
                    {"predicate_id": "P_3b_code_dataset_groupby", "score_fraction": 0.75, "passed": True, "contradiction_detected": False, "evidence_confidence": 0.9, "evidence": "multi-line groupby", "deduction_explanation": ""},
                    {"predicate_id": "P_3b_code_transform", "score_fraction": 1.0, "passed": True, "contradiction_detected": False, "evidence_confidence": 0.9, "evidence": "transform", "deduction_explanation": ""},
                    {"predicate_id": "P_3b_code_corr", "score_fraction": 0.0, "passed": False, "contradiction_detected": False, "evidence_confidence": 0.9, "evidence": "None", "deduction_explanation": "missing corr"},
                    {"predicate_id": "P_3b_output_values", "score_fraction": 0.5, "passed": True, "contradiction_detected": False, "evidence_confidence": 0.9, "evidence": "Bus Diesel 295, 29.5", "deduction_explanation": "partial outputs"},
                    {"predicate_id": "P_3b_interpretation_strategy", "score_fraction": 0.5, "passed": True, "contradiction_detected": False, "evidence_confidence": 0.9, "evidence": "higher fuel and maintenance", "deduction_explanation": ""},
                ],
                "reasoning": "Multi-line groupby and partial outputs credited.",
            })))])
            with patch("backend.app.services.dev.dev_grader.metered_chat_completion", return_value=judge_ok) as m_j:
                qr_3b = grade_dev_question_from_extract(bundles["3b"])
            judge_prompt = m_j.call_args_list[0].kwargs["messages"][0]["content"]
            self.assertIn("multi-statement equivalent pandas code", judge_prompt)
            self.assertIn("at least 50% of expected outputs are present", judge_prompt)
            self.assertIn("3425", judge_prompt)
            # Verify text-only judge prompt stays compact (well under $0.001/question on gpt-4o-mini)
            est_judge_tokens = len(judge_prompt) / 4.0
            self.assertLess(est_judge_tokens, 2500)
            self.assertEqual(qr_3b.suggested_marks, 5.5)  # 1.5 + 2.0 + 0 + 1.0 + 1.0

    def test_8_bottom_slash_preservation_shared_page10_dual_map_and_multipage_completion(self):
        """Verify bottom-margin slashes are preserved, shared mid-page spreads dual-map, and missed continuation pages append."""
        from PIL import ImageDraw
        import numpy as np
        from backend.app.services.preprocessing import is_crossed_out_or_blank
        from backend.app.services.dev.dev_grader import extract_dev_question_blind
        from backend.app.services.llm_client import (
            TokenBudgetManager,
            reset_active_meter,
            reset_call_scope,
            set_active_meter,
            set_call_scope,
        )

        # 1) Bottom-margin slash with >= 3 readable lines in upper region MUST NOT be flagged blank/crossed-out
        pil_text_slash = Image.new("L", (750, 1000), 0)
        draw = ImageDraw.Draw(pil_text_slash)
        for y in (80, 120, 160, 200, 240):
            draw.rectangle((80, y, 650, y + 10), fill=255)
        draw.line((60, 480, 690, 960), fill=255, width=8)
        draw.line((690, 480, 60, 960), fill=255, width=8)
        ink_with_text_and_bottom_slash = np.asarray(pil_text_slash) > 0
        is_blank, is_crossed = is_crossed_out_or_blank(ink_with_text_and_bottom_slash)
        self.assertFalse(is_blank)
        self.assertFalse(is_crossed)

        # Diagonal cross pages MUST NOT be rejected as crossed-out either (diagonal-slash/'X' rejection removed)
        pil_empty_cross = Image.new("L", (750, 1000), 0)
        draw2 = ImageDraw.Draw(pil_empty_cross)
        draw2.line((50, 50, 700, 950), fill=255, width=6)
        draw2.line((700, 50, 50, 950), fill=255, width=6)
        ink_empty_cross = np.asarray(pil_empty_cross) > 0
        is_blank2, is_crossed2 = is_crossed_out_or_blank(ink_empty_cross)
        self.assertFalse(is_blank2)
        self.assertFalse(is_crossed2)

        # 2) Shared mid-page / 2-page spread (e.g., Page 10 with 2c(b) on left & 4a. on right) dual-maps to BOTH 2c & 4a
        with tempfile.TemporaryDirectory() as td:
            pages = []
            for idx in range(1, 16):
                p = Path(td) / f"page_{idx:02d}.jpg"
                Image.new("RGB", (600, 800), (255, 255, 255)).save(p)
                pages.append(p)

            pass1_resp = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
                "next_cover_page": None,
                "mappings": {
                    "1a": {"pages": [2], "evidence": "Page 2", "confidence": 0.95, "status": "mapped"},
                    "1b": {"pages": [3, 4, 5], "evidence": "Pages 3-5", "confidence": 0.95, "status": "mapped"},
                    "2a": {"pages": [6], "evidence": "Page 6", "confidence": 0.95, "status": "mapped"},
                    "2b": {"pages": [8], "evidence": "Page 8", "confidence": 0.95, "status": "mapped"},
                    "2c": {"pages": [9], "evidence": "Page 9", "confidence": 0.95, "status": "mapped"},
                    "2d": {"pages": [11, 12], "evidence": "Hallucinated copy from 4a", "confidence": 0.65, "status": "mapped"},
                    "3a": {"pages": [2, 3], "evidence": "Hallucinated copy from 1a", "confidence": 0.65, "status": "mapped"},
                    "4a": {"pages": [11, 12, 13], "evidence": "Pages 11-13", "confidence": 0.95, "status": "mapped"},
                    "4b": {"pages": [14], "evidence": "Page 14", "confidence": 0.95, "status": "mapped"},
                },
            })))])
            # Even if sweep tries to assign pages to unattempted OR-branch questions (2d/3a), they stay Not Attempted!
            sweep_resp = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
                "recovered": {
                    "2c": {"pages": [10], "evidence": "Page 10 left half has Leptokurtic/Platykurtic curves", "confidence": 0.90},
                    "4a": {"pages": [10], "evidence": "Page 10 right half starts 4a.", "confidence": 0.92},
                    "2d": {"pages": [10], "evidence": "Hallucinated extra OR mapping", "confidence": 0.85},
                    "3a": {"pages": [12], "evidence": "Hallucinated extra OR mapping", "confidence": 0.85},
                }
            })))])
            # Pass blank_pages={8} to confirm Stage 1 header mapping for 2b is NEVER stripped/overwritten by Stage 0!
            with patch("backend.app.services.dev.dev_mapper.metered_chat_completion", side_effect=[pass1_resp, sweep_resp]) as m_map:
                page_map, _, _, mapping_table = map_dev_booklet_pages(pages, self.dev_rubric, frontsheet_marks={"2b": 4.0, "2c": 6.0, "4a": 8.0, "4b": 8.0}, blank_pages={8})

            self.assertEqual(m_map.call_count, 2)
            sweep_prompt = m_map.call_args_list[1].kwargs["messages"][0]["content"][0]["text"]
            self.assertNotIn("- 2d:", sweep_prompt)
            self.assertNotIn("- 3a:", sweep_prompt)
            self.assertNotIn("- 3b:", sweep_prompt)
            # Sweep must run at detail="high" when <= 3 boundary/unclaimed pages remain
            sweep_imgs = [c for c in m_map.call_args_list[1].kwargs["messages"][0]["content"] if c.get("type") == "image_url"]
            self.assertEqual(sweep_imgs[0]["image_url"]["detail"], "high")
            self.assertEqual(page_map["2b"]["page_numbers"], [8])
            self.assertNotIn("2d", page_map)
            self.assertNotIn("3a", page_map)
            self.assertNotIn("3b", page_map)
            by_q = {m["question_no"]: m for m in mapping_table}
            self.assertEqual(by_q["2d"]["status"], "not_attempted")
            self.assertEqual(by_q["3a"]["status"], "not_attempted")
            self.assertEqual(page_map["2c"]["page_numbers"], [9, 10])
            self.assertEqual(page_map["4a"]["page_numbers"], [10, 11, 12, 13])
            self.assertEqual(page_map["2a"]["page_numbers"], [6, 7])
            self.assertEqual(page_map["4b"]["page_numbers"], [14, 15])

            # 3) Multi-page extraction guard appends missed Page 7 when Stage 2 reports pages_covered=[6]
            q2a = next(q for q in self.dev_rubric["questions"] if q["question_no"] == "2a")
            ext_p6_only = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
                "found_relevant_work": True,
                "pages_covered": [6],
                "leading_prior_text": "",
                "visible_diagram_elements": [],
                "ocr_text_transcript": "2a) (i) Trend (ii) Outlier (iii) Seasonality",
                "python_pandas_code": "", "visual_tables": "", "final_answers": "", "ocr_visual_disagreements": [], "readability_confidence": 0.92,
            })))])
            ext_p7_cont = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
                "found_relevant_work": True,
                "pages_covered": [7],
                "leading_prior_text": "",
                "visible_diagram_elements": [],
                "ocr_text_transcript": "(iv) Cyclical fluctuations (v) Abrupt change in baseline",
                "python_pandas_code": "", "visual_tables": "", "final_answers": "(iv), (v) answered", "ocr_visual_disagreements": [], "readability_confidence": 0.91,
            })))])
            meter = TokenBudgetManager(
                run_id="t8_budget", runs_dir=Path(td),
                hard_cap_usd=DEV_MAX_USD_PER_SCRIPT, soft_ceiling_usd=0.14,
            )
            def fake_metered_p6p7(**kwargs):
                # Per-page Stage 2: route the 2a blind read by page (6 -> p6 content, 7 -> cont).
                prompt = str((kwargs.get("messages") or [{}])[0].get("content", [{}])[0].get("text", "")) if kwargs.get("messages") else ""
                if "Page 7 (" in prompt:
                    return ext_p7_cont
                return ext_p6_only

            tok = set_active_meter(meter)
            stoks = set_call_scope(script_id="s_t8", stage="test", question="2a")
            try:
                with patch("backend.app.services.dev.dev_grader.metered_chat_completion", side_effect=fake_metered_p6p7) as m_ext2:
                    b_2a = extract_dev_question_blind(
                        "2a", "DEV", 5.0, 5.0, q2a,
                        page_image_paths=[str(pages[5]), str(pages[6])], page_numbers=[6, 7],
                    )
            finally:
                reset_call_scope(stoks)
                reset_active_meter(tok)
            self.assertEqual(m_ext2.call_count, 2)
            # Per-page Stage 2 runs pages in parallel, so call order is nondeterministic:
            # assert across ALL blind-read prompts (pages 6 and 7 both read, 1 image each).
            all_prompts = " ".join(
                c.kwargs["messages"][0]["content"][0]["text"] for c in m_ext2.call_args_list
            )
            self.assertIn("Page 6 (page_06.jpg)", all_prompts)
            self.assertIn("Page 7 (page_07.jpg)", all_prompts)
            self.assertIn("SHARED / 2-PAGE SPREAD SCANS", all_prompts)
            self.assertIn("EMPTY lower half of a page", all_prompts)
            self.assertIn("(iv) Cyclical", b_2a["blind_data"]["ocr_text_transcript"])
            self.assertEqual(b_2a["blind_data"]["pages_covered"], [6, 7])
            self.assertLess(meter.get_script_cost_summary("s_t8")["cost_usd"], DEV_MAX_USD_PER_RUN)

            # 4) Stage 2 fallback is skipped cleanly when Cover Sheet recorded 0 marks
            with patch("backend.app.services.dev.dev_grader.metered_chat_completion", return_value=ext_p6_only) as m_zero:
                b_zero_pages = extract_dev_question_blind(
                    "2a", "DEV", 5.0, 0.0, q2a,
                    page_image_paths=[str(pages[5]), str(pages[6])], page_numbers=[6, 7],
                )
            # Per-page Stage 2: exactly one primary OCR call per page (2 pages -> 2 calls),
            # with NO continuation-fallback retries since original_marks == 0.0.
            self.assertEqual(m_zero.call_count, 2)
            self.assertIsNone(b_zero_pages.get("early_result"))

            with patch("backend.app.services.dev.dev_grader.metered_chat_completion") as m_empty:
                b_empty_zero = extract_dev_question_blind(
                    "2d", "DEV", 10.0, 0.0, q2a,
                    mapping_entry={"status": "requires_human_review", "evidence": "uncertain"},
                    page_image_paths=[], page_numbers=[],
                )
            self.assertEqual(m_empty.call_count, 0)
            self.assertEqual(b_empty_zero["early_result"].evaluation_stage, "not_attempted")

            # 5) Anti-lazy-abort verbatim retry recovers full transcript if primary Stage 2 returned empty JSON
            q1b = next(q for q in self.dev_rubric["questions"] if q["question_no"] == "1b")
            lazy_empty = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
                "found_relevant_work": False, "pages_covered": [3], "leading_prior_text": "",
                "visible_diagram_elements": [], "ocr_text_transcript": "", "python_pandas_code": "",
                "visual_tables": "", "final_answers": "", "ocr_visual_disagreements": [], "readability_confidence": 0.2,
            })))])
            retry_full = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
                "found_relevant_work": True, "pages_covered": [3], "leading_prior_text": "",
                "visible_diagram_elements": [],
                "ocr_text_transcript": "1b) Size, Position, Colour, Shape, Line width, Line type with examples.",
                "python_pandas_code": "", "visual_tables": "", "final_answers": "", "ocr_visual_disagreements": [], "readability_confidence": 0.90,
            })))])
            with patch("backend.app.services.dev.dev_grader.metered_chat_completion", side_effect=[lazy_empty, retry_full]) as m_ret:
                b_1b_rec = extract_dev_question_blind(
                    "1b", "DEV", 5.0, 5.0, q1b,
                    page_image_paths=[str(pages[2])], page_numbers=[3],
                )
            self.assertEqual(m_ret.call_count, 2)
            self.assertIn("Size, Position, Colour", b_1b_rec["blind_data"]["ocr_text_transcript"])

            # 6) Continuation inheritance restores 4a->[6,7] even if Pass 1 hallucinated 3b->[7] on unchosen OR branch
            with tempfile.TemporaryDirectory() as td2:
                pages9 = [Path(td2) / f"page_{i:02d}.jpg" for i in range(1, 10)]
                for pf in pages9:
                    Image.new("RGB", (600, 800), (255, 255, 255)).save(pf)
                p1_3b = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
                    "next_cover_page": None,
                    "mappings": {
                        "1a": {"pages": [2], "evidence": "1a", "confidence": 0.95, "status": "mapped"},
                        "1b": {"pages": [3], "evidence": "1b", "confidence": 0.95, "status": "mapped"},
                        "2a": {"pages": [4], "evidence": "2a", "confidence": 0.95, "status": "mapped"},
                        "2b": {"pages": [], "evidence": "absent", "confidence": 0.90, "status": "not_attempted"},
                        "2c": {"pages": [5], "evidence": "2c", "confidence": 0.95, "status": "mapped"},
                        "3b": {"pages": [7], "evidence": "3b groupby hallucination", "confidence": 0.80, "status": "mapped"},
                        "4a": {"pages": [6], "evidence": "4a", "confidence": 0.95, "status": "mapped"},
                        "4b": {"pages": [8, 9], "evidence": "4b", "confidence": 0.95, "status": "mapped"},
                    },
                })))])
                sw_2b = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({"recovered": {}})))])
                with patch("backend.app.services.dev.dev_mapper.metered_chat_completion", side_effect=[p1_3b, sw_2b]):
                    pm2, _, _, tbl2 = map_dev_booklet_pages(
                        pages9, self.dev_rubric,
                        frontsheet_marks={"1a": 5.0, "1b": 5.0, "2a": 5.0, "2c": 6.5, "4a": 10.0, "4b": 5.0},
                    )
                self.assertEqual(pm2["4a"]["page_numbers"], [6, 7])
                self.assertNotIn("3b", pm2)
                self.assertEqual({m["question_no"]: m for m in tbl2}["3b"]["status"], "not_attempted")

                # Mixed diagram+text guard: diagram-only primary response retries to recover prose + diagram
                q2c = next(q for q in self.dev_rubric["questions"] if q["question_no"] == "2c")
                diag_only = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
                    "found_relevant_work": True, "pages_covered": [5], "leading_prior_text": "",
                    "visible_diagram_elements": ["distribution curves labeled mesokurtic, leptokurtic, platykurtic"],
                    "ocr_text_transcript": "", "python_pandas_code": "", "visual_tables": "",
                    "final_answers": "", "ocr_visual_disagreements": [], "readability_confidence": 0.85,
                })))])
                diag_plus_prose = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
                    "found_relevant_work": True, "pages_covered": [5], "leading_prior_text": "",
                    "visible_diagram_elements": ["distribution curves labeled mesokurtic, leptokurtic, platykurtic"],
                    "ocr_text_transcript": "(i) Mesokurtic kurtosis=0 (ii) Leptokurtic >3 positive (iii) Platykurtic <3 Class B platykurtic Class A leptokurtic",
                    "python_pandas_code": "", "visual_tables": "", "final_answers": "Class A leptokurtic, Class B platykurtic",
                    "ocr_visual_disagreements": [], "readability_confidence": 0.92,
                })))])
                with patch("backend.app.services.dev.dev_grader.metered_chat_completion", side_effect=[diag_only, diag_plus_prose]) as m_diag:
                    b_2c = extract_dev_question_blind(
                        "2c", "DEV", 10.0, 6.5, q2c,
                        page_image_paths=[str(pages9[4])], page_numbers=[5],
                    )
                self.assertEqual(m_diag.call_count, 2)
                self.assertIn("Mesokurtic", b_2c["blind_data"]["ocr_text_transcript"])
                self.assertTrue(b_2c["blind_data"]["visible_diagram_elements"])

                # 7) Unconditional continuation inheritance when frontsheet_marks is faint/0.0 + cover-sheet upright rotation
                p1_4a_zero = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
                    "next_cover_page": None,
                    "mappings": {
                        "1a": {"pages": [2], "evidence": "1a", "confidence": 0.95, "status": "mapped"},
                        "1b": {"pages": [3], "evidence": "1b", "confidence": 0.95, "status": "mapped"},
                        "2a": {"pages": [4], "evidence": "2a", "confidence": 0.95, "status": "mapped"},
                        "2c": {"pages": [5], "evidence": "2c", "confidence": 0.95, "status": "mapped"},
                        "4a": {"pages": [6], "evidence": "4a", "confidence": 0.95, "status": "mapped"},
                        "4b": {"pages": [8, 9], "evidence": "4b", "confidence": 0.95, "status": "mapped"},
                    },
                })))])
                with patch("backend.app.services.dev.dev_mapper.metered_chat_completion", side_effect=[p1_4a_zero, sw_2b]):
                    pm3, _, _, _ = map_dev_booklet_pages(pages9, self.dev_rubric, frontsheet_marks={})
                self.assertEqual(pm3["4a"]["page_numbers"], [6, 7])

                # Synthetic sideways landscape cover sheet must rotate upright at detail="high"
                from backend.app.services.frontsheet.grid_extractor import detect_frontsheet_upright_rotation, extract_frontsheet_grid
                side_fs = Path(td2) / "side_fs.jpg"
                im_fs = Image.new("RGB", (1200, 900), "white")
                dfs = ImageDraw.Draw(im_fs)
                dfs.rectangle([30, 60, 220, 840], fill=(190, 45, 45))
                im_fs.save(side_fs)
                self.assertEqual(detect_frontsheet_upright_rotation(str(side_fs)), 90)
                ok_fs = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
                    "student_name": "Nandini Dhanyashri", "usn": "1BF24CS189", "course_title": "DEV",
                    "course_code": "23CS5PCDEV", "grand_total": None,
                    "row_totals": {"Q1_total": None, "Q2_total": None, "Q3_total": None, "Q4_total": None, "Q5_total": None, "Q6_total": None},
                    "marks_table": {"1a": 5, "1b": 5, "2a": 5, "2b": 0, "2c": "5+1.5", "4a": 10, "4b": 5},
                })))])
                with patch("backend.app.services.frontsheet.grid_extractor.metered_chat_completion", return_value=ok_fs) as m_fs2:
                    parsed_fs, _ = extract_frontsheet_grid(str(side_fs))
                fs_imgs = [c for c in m_fs2.call_args_list[0].kwargs["messages"][0]["content"] if c.get("type") == "image_url"]
                self.assertTrue(all(im_c["image_url"]["detail"] == "high" for im_c in fs_imgs))
                with Image.open(side_fs) as rot_chk:
                    self.assertLess(rot_chk.width, rot_chk.height)
                self.assertEqual(parsed_fs["marks_table"]["2c"], "5+1.5")


if __name__ == "__main__":
    unittest.main()
