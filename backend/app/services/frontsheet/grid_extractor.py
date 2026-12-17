# backend/app/services/frontsheet/grid_extractor.py
"""
Layer 1A: Structured Grid OCR for BMSCE CIE Front Sheets
=========================================================
Uses gpt-4o-mini Vision with two views (full cover page + zoomed Marks Obtained
table crop) to read student metadata and the raw 6x5 red-ink marks grid.

Key design insight:
  Totals (`grand_total`, `Q1_total..Q6_total`) are extracted FIRST in the JSON
  schema BEFORE sub-parts (`1a..6d`). Because Vision LLMs are autoregressive,
  emitting totals first forces pure visual reading of the right-hand TOTAL
  column instead of letting misread sub-parts corrupt Q_total/grand_total.
"""

import os
import re
import io
import json
import base64
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple


def _image_to_b64(image_path: str) -> str:
    """Loads cover page resized within 2-tile bounds (<=768x1024) for reliable Vision JSON parsing."""
    try:
        from PIL import Image
        from backend.app.services.preprocessing import resize_to_2_tile_max

        with Image.open(image_path) as im:
            rgb = resize_to_2_tile_max(im.convert("RGB"), max_short=768, max_long=1024)
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=92)
            return base64.b64encode(buf.getvalue()).decode("utf-8")
    except Exception:
        with open(image_path, "rb") as f:
            return base64.b64encode(f.read()).decode("utf-8")


def _crop_marks_table_b64(image_path: str) -> Optional[str]:
    """
    Crops tightly around the 'To be filled by the faculty in charge' Marks Obtained
    grid (Question 1..6 rows through Total Mark Obtained) and normalizes width (~1100-1400px)
    for crisp digit, '+/-' expression, and row/column grid-line OCR.

    The crop is deliberately NOT downscaled below ~1100px: downscaling blurs the
    zoomed 5+1.5 / 8+1 digits and saves nothing — gpt-4o prices a 1400x600 crop
    at only 85 + 170*3 = 595 tokens. The budget estimator in `llm_client.py` now
    prices this crop via exact OpenAI tile math.
    """
    try:
        from PIL import Image
        img = Image.open(image_path).convert("RGB")
        w, h = img.size
        crop = img.crop((int(w * 0.03), int(h * 0.48), int(w * 0.97), int(h * 0.83)))
        if crop.width < 1100:
            scale = 2
            crop = crop.resize((crop.width * scale, crop.height * scale), Image.Resampling.LANCZOS)
        elif crop.width > 1400:
            ratio = 1400.0 / float(crop.width)
            crop = crop.resize((1400, max(1, int(round(crop.height * ratio)))), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        crop.save(buf, format="JPEG", quality=95)
        return base64.b64encode(buf.getvalue()).decode("utf-8")
    except Exception:
        return None


_GRID_EXTRACTION_PROMPT = """You are reading a scanned BMSCE (B.M.S. College of Engineering) CIE Answer Booklet cover/front sheet.
You are given TWO images:
  Image 1: The full cover page (use for Student Name, USN, Course Title, Course Code, Section, Booklet Number, and overall context).
  Image 2: A high-resolution zoomed crop of the "Marks Obtained" grid (`To be filled by the faculty in charge`).

FIRST CHECK: Is this actually a CIE cover / front sheet?
- It MUST show "B.M.S. COLLEGE OF ENGINEERING", "CONTINUOUS INTERNAL EVALUATION (CIE)", "Name of the Candidate", "USN", and the "Marks Obtained" table (rows 1..6, columns a, b, c, d, TOTAL).
- If this is a handwritten answer page or diagram page, IMMEDIATELY return: {"error": "not_a_frontsheet"}

If this IS the CIE front sheet, inspect Image 1 & Image 2 carefully and output ONLY STRICT JSON in this exact structure:
{
  "student_name": "<Candidate full name from 'Name of the Candidate' box>",
  "usn": "<exact 10-char USN boxes, e.g. 1BF24CS187>",
  "course_title": "<subject name from Course Title box, e.g. DEV>",
  "course_code": "<non-empty characters in Course Code boxes, e.g. 23CS or 23CS5PCDEV>",
  "section": "<section header/box>",
  "booklet_number": "<booklet serial number>",
  "grand_total": <number physically written inside the bottom-right 'Total Mark Obtained' cell, or null if that cell is blank>,
  "row_totals": {
    "Q1_total": <number physically written inside Row 1 'TOTAL' cell, or null if blank>,
    "Q2_total": <number physically written inside Row 2 'TOTAL' cell, or null if blank>,
    "Q3_total": <number physically written inside Row 3 'TOTAL' cell, or null if blank>,
    "Q4_total": <number physically written inside Row 4 'TOTAL' cell, or null if blank>,
    "Q5_total": <number physically written inside Row 5 'TOTAL' cell, or null if blank>,
    "Q6_total": <number physically written inside Row 6 'TOTAL' cell, or null if blank>
  },
  "marks_table": {
    "1a": <Row 1 col a>, "1b": <Row 1 col b>, "1c": <Row 1 col c>, "1d": <Row 1 col d>,
    "2a": <Row 2 col a>, "2b": <Row 2 col b>, "2c": <Row 2 col c>, "2d": <Row 2 col d>,
    "3a": <Row 3 col a>, "3b": <Row 3 col b>, "3c": <Row 3 col c>, "3d": <Row 3 col d>,
    "4a": <Row 4 col a>, "4b": <Row 4 col b>, "4c": <Row 4 col c>, "4d": <Row 4 col d>,
    "5a": <Row 5 col a>, "5b": <Row 5 col b>, "5c": <Row 5 col c>, "5d": <Row 5 col d>,
    "6a": <Row 6 col a>, "6b": <Row 6 col b>, "6c": <Row 6 col c>, "6d": <Row 6 col d>
  }
}

CRITICAL VISUAL RULES:
1. ROW-BY-ROW ALIGNMENT (NO VERTICAL ROW SHIFTING!):
   - Trace each printed Question Number row (`1`, `2`, `3`, `4`, `5`, `6`) horizontally across from left to right!
   - Count vertically how many Question rows have handwriting in Column `a` (`Marks Obtained -> a`): if Row 1, Row 2, AND Row 3 each contain numbers in Column `a`, then `1a`, `2a`, and `3a` MUST ALL be non-null!
   - NEVER shift Row 3 marks (e.g. `3a` or `3b` `"8+1"`) upward into Row 2, and NEVER merge digits across horizontal row borders even if a stroke, check mark, or arrow touches a border line!
2. STRICT BLANK-BOX HONESTY FOR `TOTAL` AND `Total Mark Obtained`:
   - NEVER compute or hallucinate `Q1_total..Q6_total` or `grand_total` by adding sub-parts!
   - If the rightmost `TOTAL` column or bottom-right `Total Mark Obtained` box is visually blank, output `null` for it. Only extract a number if a handwritten total is physically written inside that `TOTAL` / `Total Mark Obtained` box.
   - The examiner's written `TOTAL` column and the bottom `Total Mark Obtained` box are the GROUND TRUTH totals: read them exactly as written even if they differ from the sum of the `a/b/c/d` cells. The downstream solver anchors the final total to these written values.
2b. IGNORE "EXTRA" / CIRCLED-OUT CELLS:
   - If a sub-question cell is circled, struck through, or annotated "extra" by the examiner (e.g. an "extra" mark written then circled out), do NOT count its number as that sub-question's mark — output the dashed/single valid value the examiner settled on, or `null` if the cell was fully circled out. A stray circled digit must never be added into a sub-part or row total.
3. EXACT COLUMN ALIGNMENT (ANY INK COLOR / BLACK-AND-WHITE SCANS):
   - Handwritten marks may be written in **black, blue, or red ink** and grid borders may be **black, grey, or green**.
   - Look at the 5 sub-columns under `Marks Obtained` from left to right: `a | b | c | d | TOTAL`.
   - Column `a` is immediately right of the wide `Maximum Marks` column; `b` is 2nd; `c` is 3rd; `d` is 4th; `TOTAL` is 5th.
   - Align every digit/expression strictly inside its grid box walls (`a, b, c, d, TOTAL`).
4. ADDITION EXPRESSIONS, ARROWS vs. `+`, LEADING ZEROS & OVERLAPPING STROKES:
   - Only emit `"a+b"` (like `"8+1"` = 9, `"5+1.5"` = 6.5) when a `+` sign separates two numbers — include both terms so the solver sums them cleanly (e.g. `"5+1.5"` -> `6.5`, `"8+1"` -> `9`). If an upward/diagonal arrow, tick mark, or colored stroke crosses a single digit (like black `4` crossed by a red arrow in `2b`, also shown in `[Black Ink]` view), read ONLY the dark handwritten digit (`4`) — NEVER turn a crossed stroke into `"2+1"`.
   - `"01"=1`, `"02"=2`, ..., `"09"=9`, `"00"=0`.
   - Only treat a cell as `null` when it is empty or heavily scribbled out. Ignore tiny stray ink specks or dots (`.` or `:`).
5. Read handwritten USN boxes carefully (`1BF24CS...` — 10 characters) and read `Course Title` cleanly even if abbreviated (`DEV`, `OOM`, `AAM`).
6. If **Image 3 (Labeled Occupied Cells)** is attached (`CELL <id> =>`), treat Image 3 as authoritative for row/column coordinates: read each listed `CELL <id>` verbatim at its exact key and output `null` for all empty unlisted cells.
7. Return ONLY valid JSON. No markdown fences or commentary."""


from backend.app.config import MODEL_TIERS
from backend.app.services.frontsheet.cell_segmenter import segment_marks_grid_cells
from backend.app.services.llm_client import metered_chat_completion, BudgetExceededError


def detect_frontsheet_upright_rotation(image_path: str) -> int:
    """
    Zero-API upright detector for BMSCE CIE cover sheets.
    If the cover page is sideways landscape (`width > height`), tests `90° CW` vs
    `270° CW` using `segment_marks_grid_cells` (and warm/red banner position fallback)
    so Page 1 is always upright portrait before cropping and Vision extraction.
    """
    try:
        import tempfile
        import numpy as np
        from PIL import Image

        with Image.open(image_path) as im:
            rgb = im.convert("RGB")
            w, h = rgb.size
            if w <= h:
                return 0
            for cand_deg in (90, 270):
                rot = rgb.rotate(-cand_deg, expand=True)
                with tempfile.NamedTemporaryFile(suffix=".jpg") as tf:
                    rot.save(tf.name, "JPEG", quality=88)
                    seg_cand = segment_marks_grid_cells(tf.name)
                    if seg_cand and seg_cand.get("occupied_ids"):
                        return cand_deg
            # Structural fallback: BMSCE red/orange header banner sits on the LEFT band if 90° CW is needed
            arr = np.asarray(rgb.resize((300, max(1, int(round(300 * h / float(w)))))))
            red = arr[:, :, 0].astype(np.int16) - np.maximum(arr[:, :, 1], arr[:, :, 2]).astype(np.int16)
            rm = red > 18
            sw = rm.shape[1]
            left_warm = float(rm[:, : max(1, sw // 4)].mean())
            right_warm = float(rm[:, max(0, sw - sw // 4) :].mean())
            return 90 if left_warm >= right_warm else 270
    except Exception:
        return 0


def extract_frontsheet_grid(image_path: str) -> Tuple[Dict[str, Any], str]:
    """
    Runs a multi-view metered Vision call (full cover page + zoomed Marks Obtained
    table + deterministic 6x5 occupied-cell collage when grid lines are clean)
    and enforces empty-cell locking to eliminate row/column shifts.
    """
    work_path = image_path
    rot_deg = detect_frontsheet_upright_rotation(image_path)
    if rot_deg in (90, 180, 270):
        try:
            from PIL import Image
            with Image.open(image_path) as im:
                up = im.convert("RGB").rotate(-rot_deg, expand=True)
                up.save(image_path, "JPEG", quality=95)
                print(f"[Layer1] Normalized sideways cover sheet {Path(image_path).name} clockwise {rot_deg}° to upright.")
        except Exception:
            pass

    b64_full = _image_to_b64(work_path)
    mime = "image/jpeg"

    content: List[Dict[str, Any]] = [
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64_full}", "detail": "high"}}
    ]
    b64_crop = _crop_marks_table_b64(work_path)
    if b64_crop:
        content.append(
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_crop}", "detail": "high"}}
        )

    seg = segment_marks_grid_cells(work_path)
    prompt_txt = _GRID_EXTRACTION_PROMPT
    if seg and seg.get("collage_b64") and seg.get("occupied_ids"):
        content.append(
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{seg['collage_b64']}", "detail": "high"}}
        )
        occ_str = ", ".join(seg["occupied_ids"])
        prompt_txt += (
            f"\n\nIMAGE 3 OCCUPIED CELLS VERIFIED BY GRID SEGMENTATION: [{occ_str}]. "
            "Every cell NOT in that list has been verified physically empty (`null`). "
            "Inspect each `CELL <id> =>` crop in Image 3 carefully and map it strictly to its exact `<id>` key!"
        )

    content.append({"type": "text", "text": prompt_txt})

    primary_model = MODEL_TIERS["frontsheet"]
    candidate_models = [primary_model, "gpt-4o-mini"] if primary_model != "gpt-4o-mini" else ["gpt-4o-mini", "gpt-4o"]
    last_raw = ""
    last_err: Optional[Exception] = None

    for attempt_model in candidate_models:
        try:
            response = metered_chat_completion(
                model=attempt_model,
                messages=[{"role": "user", "content": content}],
                stage="frontsheet",
                question="-",
                response_format={"type": "json_object"},
                max_tokens=800,
                temperature=0.0,
            )
            raw = (response.choices[0].message.content or "").strip()
            raw = re.sub(r"^```(?:json)?\s*", "", raw)
            raw = re.sub(r"\s*```$", "", raw)
            last_raw = raw
            if not raw:
                continue
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                continue

            # Deterministic empty-cell lock when structural 6x5 segmentation succeeded
            empty_ids = seg.get("empty_ids") if (seg and seg.get("occupied_ids")) else None
            if empty_ids and isinstance(parsed.get("marks_table"), dict):
                for eid in empty_ids:
                    if eid == "grand_total":
                        parsed["grand_total"] = None
                        parsed["marks_table"]["grand_total"] = None
                    elif eid.endswith("_total"):
                        if isinstance(parsed.get("row_totals"), dict):
                            parsed["row_totals"][eid] = None
                        parsed["marks_table"][eid] = None
                    else:
                        parsed["marks_table"][eid] = None

            # Flatten row_totals into marks_table for unified downstream solving
            if isinstance(parsed.get("row_totals"), dict) and isinstance(parsed.get("marks_table"), dict):
                for k, v in parsed["row_totals"].items():
                    parsed["marks_table"].setdefault(k, v)
            if parsed.get("grand_total") is not None and isinstance(parsed.get("marks_table"), dict):
                parsed["marks_table"].setdefault("grand_total", parsed["grand_total"])
            return parsed, json.dumps(parsed)
        except BudgetExceededError:
            raise
        except Exception as e:
            last_err = e
            continue

    raise ValueError(f"Vision LLM returned invalid JSON: {last_err or 'empty response'}\nRaw: {last_raw[:300]}")
