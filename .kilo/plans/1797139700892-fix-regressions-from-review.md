# RevalAI — Fix Regressions Introduced by Previous Implementation (Reviewer-Identified)

## Goal
Revert/correct four regressions flagged in review. No OpenAI API calls are made; all validation is offline (mocked).

## Verified Findings (code-confirmed)
1. `llm_client.py:375-390` — `_tokens_from_bytes(n_bytes)=n_bytes*0.35` is applied inside `max(...)` for **both** gpt-4o and gpt-4o-mini, and for **both** high and low detail. A 200 KB JPEG at `detail="low"` or on gpt-4o → ~70,000 estimated input tokens → ~$0.22 reserved → `BudgetExceededError` against $0.15/$0.20 caps. OpenAI charges vision by **tile math**, not compressed JPEG bytes (and only gpt-4o-mini applies the 33.33× patch multiplier).
2. `grid_extractor.py:61-62` — after upscaling the "Marks Obtained" crop to 1100–1400 px for digit crispness (lines 54–60), `resize_to_2_tile_max(crop, max_short=768, max_long=1024)` immediately downscales it again, blurring 5+1.5 / 8+1 digits. Front-sheet uses gpt-4o where a 1400×600 crop costs only 85+170×3 = 595 tokens — the downscale is both harmful and pointless. `grid_extractor.py` sets no request timeout itself (the 45 s timeout is the OpenAI client default at `llm_client.py:460`), so the crop downscale never was a timeout fix.
3. `dev_grader.py:421-435` — the per-page async execution wraps `asyncio.run` in a ThreadPoolExecutor and calls `metered_chat_completion` via `asyncio.to_thread` (line 339). When a test mock's `side_effect` list is exhausted (e.g. `test_dev_pipeline.py:209` supplies 2 responses but 2 pages + 1 judge = 3 calls), the raised `StopIteration` is chained into an asyncio Future → `TypeError: StopIteration interacts badly with generators` + hang. Tests were never updated for call counts.
4. `preprocessing.py:20-43` — dead `already_upright` parameter added (no caller passes it; verified `grep -rn already_upright backend/` → only the definition), plus a **duplicated docstring** block at lines 38–43. `multimodal_grader.py`/`aam_grader.py` do not call `auto_orient_diagram_crop` at all; the only live caller is `blind_extractor.py:315` (legitimate — it orients diagram crops that may be rotated within an upright page).

---

## Fix Tasks

### 1. `backend/app/services/llm_client.py` — replace byte heuristic with exact tile math
- Remove `_tokens_from_bytes` entirely.
- In `_conservative_call_reservation_usd`, for each `image_url` payload, try to read **actual image dimensions** via `PIL.Image.open(io.BytesIO(base64.b64decode(b64)))`; on failure fall back to the calibrated per-image constants (safe upper bounds for ≤768×1024 images).
- Apply OpenAI tile math:
  - gpt-4o `detail="high"`: scale shortest side to 768 (cap longest at 2048), `tiles = ceil(w/512) * ceil(h/512)`, tokens = `85 + 170*tiles` (fallback `GPT4O_HIGH_4TILE_TOKENS` when undecodable).
  - gpt-4o `detail="low"`: `85` tokens each (never byte-based).
  - gpt-4o-mini `detail="high"`: `2833 + 2833*tiles` (matches `GPT4O_MINI_HIGH_TILE_TOKENS=14167` for 4 tiles; fallback constant when undecodable).
  - gpt-4o-mini `detail="low"`: `2833` each.
- Keep the 1.25× safety multiplier. Keep `compute_cost_usd` unchanged.
- Preserve existing behavior of `estimate_script_cost` (line ~154, already pure constants — no change).

### 2. `backend/app/services/frontsheet/grid_extractor.py` — keep crop readable
- Delete line 61-62 (`resize_to_2_tile_max(crop, max_short=768, max_long=1024)`) and its comment from `_crop_marks_table_b64`.
- Keep the 1100–1400 px width normalization (upscale small crops, downscale huge ones to 1400). The correct cost bound is now enforced by the tile-math estimator (Task 1), so the crop can stay at full readable resolution.

### 3. `backend/app/services/dev/dev_grader.py` — replace asyncio with sync ThreadPoolExecutor pattern
- Mirror `blind_extractor.py:285-286` (`concurrent.futures.ThreadPoolExecutor` + `submit_with_context(pool, fn, *args)`).
- Convert `_transcribe_single_page_async` → sync `_transcribe_single_page(pn, img_path)` calling `metered_chat_completion` directly (no `asyncio.to_thread`, no `contextvars.copy_context` — `submit_with_context` preserves the RunMeter/scope context).
- Replace `_run_all_pages_async()` + `asyncio.run` + ThreadPoolExecutor block (lines 421–435) with:
  ```
  with concurrent.futures.ThreadPoolExecutor(max_workers=min(3, len(paired))) as pool:
      futs = [submit_with_context(pool, _transcribe_single_page, pn, p) for pn, p in paired]
      per_page_results = [f.result() for f in futs]
  ```
- Remove now-unused `asyncio`/`contextvars` imports from this file if nothing else uses them.
- Keep retry/stitch logic identical otherwise.

### 4. `backend/app/services/preprocessing.py` — remove dead param + duplicated docstring
- Restore signature `auto_orient_diagram_crop(image_path, out_dir=None, use_vision=True)`.
- Delete the `already_upright` early-return (lines 36–37) and the second, duplicated docstring block (lines 38–43).
- Keep the rest of the function (marker-file cache + VLM orientation) unchanged — `blind_extractor.py:315` is the intended caller.
- Do NOT touch `multimodal_grader.py`/`aam_grader.py`; their `upright_imgs = raw_imgs` behavior (skip orientation because Step 0 normalized whole pages) is correct and stays.

### 5. `tests/test_dev_pipeline.py` — make mocks robust to call counts
- Replace fragile `side_effect=[...]` lists for `dev_grader.metered_chat_completion` with a **stage-keyed side_effect function**:
  ```
  def fake_metered(**kwargs):
      stage = kwargs.get("stage")
      return blind_resp if stage.startswith("dev_blind") else judge_resp
  ```
  Apply to the grader patches at lines 209, 359, 584 (extract-stage lists), 613, 740, 758, 767, 789, 840 so exhaustion/StopIteration can never occur regardless of page count.
- Leave `dev_mapper.metered_chat_completion` patches as-is (they already use `return_value`/adequate lists and don't go through asyncio).

---

## Validation (offline, no OpenAI calls)
1. `python3 -m unittest tests.test_dev_pipeline` — must complete without hang, without asyncio StopIteration traceback (all DEV tests pass).
2. `python3 -m unittest tests.test_aam_universal_pipeline tests.test_oom_regression_upgrades tests.test_general_multimodal_pipeline` — 15/15 pass; especially AAM `test_5` (`res_usd < 0.06` with 11 tiny high-detail images on gpt-4o) still passes (fallback constants path).
3. `python3 -m py_compile` on all modified files.
4. Estimator sanity (inline python, mocked messages):
   - gpt-4o + `detail="low"` + 200 KB-ish payload → reservation must be tiny (≈85-token base), NOT ~$0.22.
   - gpt-4o + `detail="high"` real 768×1024 image → ≈765 tokens (or exact tile math), NOT byte-derived.
   - front-sheet crop at ~1400×600 → 595–1,445 tokens → well under caps.
5. `grep -rn already_upright backend/` → zero matches after fix.
6. Crop readability: `_crop_marks_table_b64` on a generated grid image returns a crop whose min dimension stays ≥ ~700 px (no longer shrunk to 768×1024).

## Out of scope / notes
- AAM `test_5`'s budget math (`$0.15`) and DEV/AAM dedicated caps are unchanged.
- `scripts/oracle_test.py` and live fixtures require real API calls and are NOT run.
- The existing grader-calibration changes (theory_grader keyword soft-gate, synonyms) remain — they were not contested by the review.
