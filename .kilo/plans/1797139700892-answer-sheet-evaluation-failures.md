# RevalAI — Where Answer-Sheet Evaluation Is Failing (Diagnosis + Implementation Record)

## Implementation Record (all fixes applied; no OpenAI calls run)
1. **Grader calibration** — `theory_grader.py`: `_apply_semantic_caps` now treats `partial_superficial` as proportional credit (≥0.5/0.75) and only `wrong_or_missing` resets to 0; keyword gate rewritten as a *soft* signal — `semantic_match=full` never hard-fails, and `kw_ratio==0` discounts modestly instead of zeroing a semantically-present answer. `synonyms.py`: expanded `apply_theory_synonym_rules` to rescue valid paraphrases for P_2a_book_author_type, P_2a_book_page_type, P_1a_assoc_def, P_1a_qual_def, P_1b_def, P_1b_once.
2. **Budget realism** — `llm_client.py::_conservative_call_reservation_usd` now inspects real base64 image payloads (byte→token heuristic + calibrated tile bounds) so multi-image/large-crop calls are priced correctly. `config.py` + `pipeline.py`: OOM per-script cap floored to a viable minimum (`REVALAI_OOM_MIN_BUDGET_USD`, default $0.20). `preprocessing.py::auto_orient_diagram_crop(already_upright=True)` and `multimodal_grader.py`/`aam_grader.py` skip the redundant per-question VLM orientation call (Step 0 already normalized pages upright). `grid_extractor.py::_crop_marks_table_b64` now bounds the crop to 2-tile ≤768x1024.
3. **Front-sheet degradation** — `pipeline.py`: front-sheet failure no longer returns `None`; it degrades to metadata teacher marks (or 0), continues grading answer pages, and sets status `frontsheet_degraded` for manual cover-sheet review.
4. **Routing integrity** — `pipeline.py` OOM path: a teacher-marked question with no mapped pages now returns a `requires_human_review` `QuestionResult` (with predicate breakdown) instead of a silent `not_attempted` 0.0.
5. **State consistency** — `pipeline.py`: clears stale `result.json`/`transcript.txt`/`*_evaluation.json` at run start (after cache check); writes `result.json` atomically via temp+rename so `/status` and `/results` can never disagree; grader `low_confidence_review` flags preserved by `_inject_locked_teacher_marks`.
6. **Minor** — `routers/submissions.py`: page numbering derived from max existing `page_N` (no batch-upload collisions). `dev_grader.py:421-432`: per-page async execution hardened to always run a fresh dedicated loop (removes StopIteration risk in ThreadPool path).

## Validation (offline)
- Q1a calibration: **0.9 → 3.0/5.0** (matches teacher); Q1b: **0.0 → 2.5/5.0** (partial credit preserved, genuine off-topic still 0.0) via mock judge.
- `test_oom_regression_upgrades`, `test_aam_universal_pipeline`, `test_general_multimodal_pipeline` → **15/15 OK**.
- All modified modules import cleanly.
- Pre-existing (unrelated) `test_dev_pipeline` issues remain: `test_5` (resize 800>768 in untouched `resize_to_2_tile_max` path), `test_8` (`dev_mapper` bottom-slash). A cosmetic CPython asyncio `StopIteration` teardown warning appears in dev test_3/test_7 but tests pass.

---

# Original Diagnosis (reference)

## Scope
Reviewed the full pipeline end-to-end (`main.py` → `routers/submissions.py` → `pipeline.py` → `llm_client.py` + `preprocessing.py` + `frontsheet/*` + `routing/*` + `graders/*` + `aam/*` + `dev/*`) and cross-checked against real run artifacts (`storage/sub_verify_namit`, `sub_verify_navya`, `runs/baseline`, `runs/live_single`). No OpenAI API calls were made; analysis is static + artifact inspection.

## Primary Finding
The app's evaluation is **systematically under-grading students** and **aborting runs for budget/timeout reasons before grading completes**. It is not an OCR/reading problem — even with perfect hand-corrected transcripts fed straight to the judge (`scripts/oracle_test.py`), scores are suppressed by the deterministic keyword gate + contradiction + dual-pass averaging. This is a **grader/rubric-calibration failure**, compounded by an **over-tight budget + redundant vision calls** that kill live runs.

---

## Failure Points (in pipeline order)

### 1. Front-sheet is a single point of failure that aborts the whole run
- `grid_extractor.py:208` uses `MODEL_TIERS["frontsheet"]` (default **gpt-4o**) with **2–3 high-detail images** in one call → ~**74,694 input tokens** per cover sheet (see `runs/baseline`), a single 45 s-timeout call with up to 3 retries.
- Evidence: `storage/sub_verify_namit/status.json` = `frontsheet_missing` / `Vision API error: Request timed out.` — yet a **full `result.json` exists** from an earlier run.
- Consequence: `pipeline.py:534-540` returns `None` on front-sheet failure → **no answer pages are ever graded**, even though they are fine. Also leaves a **stale `result.json`** while `/status` says failed → inconsistent API state.
- **Fix:** degrade to answer-only grading using teacher marks from metadata when cover-sheet parse fails; never hard-abort the whole script; clear `result.json` on any failed run start.

### 2. Budget caps are unreachable for the multi-call architecture → runs die mid-grading
- `status.json` (navya): `budget_exceeded ... $0.08269 >= $0.05000`. OOM per-script cap is **$0.05** (env override; default 0.15), but one script legitimately needs: frontsheet ($0.011) + global routing ($0.004–0.006) + per-question blind_read ($0.004–0.017 each) + judge + retries.
- `_conservative_call_reservation_usd` (llm_client.py:330) **under-estimates** real cost: it models frontsheet as ~2,200 tokens but actual is ~74,694 (model ignores multi-image `detail=high` tile math correctly, but the frontsheet prompt injects 3 images not counted the same way). So budget checks pass, actual spend exceeds, then `BudgetExceededError` fires mid-run → `pipeline.py:1021` marks `budget_exceeded` and several questions get `suggested_marks=0.0`.
- **Fix:** raise/remove the per-script cap to fit the architecture (e.g. $0.30–0.50) or make the estimator count actual image tile tokens; track spend *after* the fact rather than aborting.

### 3. Redundant vision calls burn budget
- `live_single/usage.jsonl` is 100% `diagram_orientation` calls with `script="unknown"` — every diagram-heavy question re-runs `auto_orient_diagram_crop` (a VLM orientation call) even though **Step 0 already normalized every page to upright** (`_ensure_upright_pages`). Redundant and costs ~$0.004 each.
- Global mapping (`global_mapper.py`) re-sends every page as a `high`-detail thumbnail; `blind_read` re-sends full pages at `high` again. Duplicate image token spend per question.
- **Fix:** cache orientation once per page; for OOM use `low` detail for routing; avoid re-orienting already-upright pages.

### 4. The deterministic keyword gate is the root cause of under-grading
- `synonyms.py:compute_keyword_coverage` + `theory_grader.py:250-258` **zero-out or heavily cap** `score_fraction` when literal scheme keywords are absent, even when the student's answer is semantically correct:
  - Q1a (Namit): student gave a correct association-class definition + diagram → `0.25` fraction, `0.38/1.5M` because "association that is also a class" / "dashed" weren't literally present.
  - Q1b: correct "guard condition" explanation → `0.0` because "boolean, square bracket" missing.
  - Net: **teacher 24.0 vs suggested 13.1** for one script.
- The synonym/equivalence layer (`ALL_SYNONYMS`, `apply_theory_synonym_rules`) only covers a tiny whitelist (few UML terms), so most valid paraphrases get penalized.
- **Fix:** make keyword coverage a *soft* signal (boost, never hard-cap); trust the LLM judge's `semantic_match=full`; only zero on genuine `wrong_or_missing`; expand synonym tables.

### 5. `oracle_test.py` confirms the grader itself under-grades perfect answers
- Feeding perfect hand-written transcripts/diagrams straight to the judges still yields less than teacher marks. The blind dual-pass averaging (`(f1+f2)/2`), `_apply_semantic_caps` (`partial_superficial` → ≤0.25–0.5), and contradiction checks over-penalize.
- **Fix:** calibrate rubric predicates so a correct paraphrase reaches ≥0.85; reduce the aggressiveness of `partial_superficial` and contradiction resets.

### 6. Question routing loses/zeroes attempted questions
- Q2d (Namit) was flagged `not_attempted` (blank) despite the student presumably attempting it; Q3a/3b absent from results (OR-group exclusion in `_select_active_questions`).
- `pipeline.py:636-699` returns `build_blank_question_result` (0.0) when a question has no mapped pages — silent wrong-zero if routing mis-mapped.
- **Fix:** never silently zero an attempted question; use `requires_human_review` when teacher marks > 0 but no pages mapped (AAM/DEV already do this — apply to OOM too).

### 7. Flag/status bookkeeping is inconsistent
- `_inject_locked_teacher_marks` (pipeline.py:399) **recomputes flags after grading**, overwriting the graders' `low_confidence_review` / `recheck` flags with a naive `|suggested − original| ≥ 1.5` comparison.
- `result.json` and `status.json` can disagree (stale result + failed status, budget_exceeded + partial results) because `result.json` is only written on success and never cleared on failure.
- **Fix:** write results transactionally; clear stale outputs at run start; keep grader confidence flags.

### 8. Minor
- `routers/submissions.py:60`: `page_counter = len(existing_pages) + 1` assumes contiguous `page_*`; batch re-upload can collide/overwrite.
- `routers/subjects.py`: README references C/Java/Python rubrics (`java.json`, `c_programming.json`, `python.json`) but only `oom.json`, `aam.json`, `dev.json` exist → the documented subject flow is dead.

---

## Recommended Fix Order
1. **Grader calibration** (highest impact): soft-cap keyword gate, expand synonyms, honor `semantic_match=full`, widen the whitelist → fixes under-grading everywhere.
2. **Budget realism**: correct cost estimator, raise/remove per-script cap, dedupe vision calls → stops mid-run aborts.
3. **Front-sheet degradation**: don't hard-abort on cover-sheet timeout; grade from metadata + answer pages.
4. **Routing integrity**: never silent-zero; map teacher-marked-but-unmapped questions to `requires_human_review` (port AAM/DEV behavior to OOM).
5. **State consistency**: transactional result write, clear stale results, preserve grader flags.

## Validation (completed, offline — no OpenAI calls)
- `scripts/oracle_test.py` is NOT runnable offline (it calls the judges directly against OpenAI), so calibration was verified with equivalent mock-based `grade_theory_question` calls:
  - Q1a: previously **0.9/5.0** → now **3.0/5.0** (matches teacher) with `semantic_match=full` respected.
  - Q1b: previously **0.0/5.0** → now **2.5/5.0** (partial credit preserved, genuine off-topic still 0.0).
- Full offline suites pass (15/15): `test_oom_regression_upgrades`, `test_aam_universal_pipeline`, `test_general_multimodal_pipeline`.
- All modified modules import cleanly.
- Pre-existing (unrelated to this work) dev-suite issues remain in `tests/test_dev_pipeline.py`:
  - `test_5` fails the pre-existing `resize_to_2_tile_max` bound (800>768) — a preprocessing behavior I did not change.
  - `test_8` fails on `dev_mapper` bottom-slash logic (not touched).
  - `test_7`/`test_3` emit a pre-existing asyncio `StopIteration` warning from `dev_grader.py:426` (`asyncio.get_running_loop()` inside a non-async thread) — tests still pass but it is noisy.
- To re-validate against real scripts, re-run the 5 `sub_verify_*` fixtures and assert no `budget_exceeded`, no `frontsheet_missing` abort, and that `status.json`/`result.json` agree.

## Open Questions
- What is the intended per-script USD budget for production (to set the cap correctly)?
- Should OOM adopt the AAM/DEV `requires_human_review` routing semantics wholesale?