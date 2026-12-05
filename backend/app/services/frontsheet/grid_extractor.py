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
    with open(image_path, "rb") as f:
        return base64.b64encode(f.read()).decode("utf-8")


def _crop_marks_table_b64(image_path: str) -> Optional[str]:
    """
    Crops the 'To be filled by the faculty in charge' Marks Obtained grid
    (middle-lower region of the BMSCE CIE front sheet) for crisp digit OCR.
    """
    try:
        from PIL import Image, ImageEnhance
        img = Image.open(image_path).convert("RGB")
        w, h = img.size
        crop = img.crop((int(w * 0.08), int(h * 0.48), int(w * 0.96), int(h * 0.92)))
        crop = ImageEnhance.Contrast(crop).enhance(1.35)
        buf = io.BytesIO()
        crop.save(buf, format="JPEG", quality=95)
        return base64.b64encode(buf.getvalue()).decode("utf-8")
    except Exception:
        return None


_GRID_EXTRACTION_PROMPT = """You are reading a scanned BMSCE (B.M.S. College of Engineering) CIE Answer Booklet cover/front sheet.
You are given TWO images:
  Image 1: The full cover page.
  Image 2: A zoomed-in crop of the "Marks Obtained" table.

FIRST CHECK: Is this actually a CIE cover / front sheet?
- It MUST show "B.M.S. COLLEGE OF ENGINEERING", "CONTINUOUS INTERNAL EVALUATION (CIE)", "Name of the Candidate", "USN", and the "Marks Obtained" table (rows 1..6, columns a, b, c, d, TOTAL).
- If this is a handwritten answer page or diagram page, IMMEDIATELY return: {"error": "not_a_frontsheet"}

If this IS the CIE front sheet, inspect Image 1 & Image 2 carefully and output STRICT JSON with TOTALS FIRST, then each row's sub-columns:
{
  "student_name": "<Candidate full name from 'Name of the Candidate' box>",
  "usn": "<exact 10-char USN boxes, e.g. 1BF24CS223>",
  "course_title": "<subject name>",
  "course_code": "<course code boxes, e.g. 23CS5PCOOM>",
  "section": "<section>",
  "booklet_number": "<booklet serial number>",
  "grand_total": <number in bottom-right 'Total Mark Obtained' box>,
  "row_totals": {
    "Q1_total": <number in Row 1 rightmost TOTAL column, or 0>,
    "Q2_total": <number in Row 2 rightmost TOTAL column, or 0>,
    "Q3_total": <number in Row 3 rightmost TOTAL column, or 0>,
    "Q4_total": <number in Row 4 rightmost TOTAL column, or 0>,
    "Q5_total": <number in Row 5 rightmost TOTAL column, or 0>,
    "Q6_total": <number in Row 6 rightmost TOTAL column, or 0>
  },
  "marks_table": {
    "1a": <col a>, "1b": <col b>, "1c": <col c>, "1d": <col d>,
    "2a": <col a>, "2b": <col b>, "2c": <col c>, "2d": <col d>,
    "3a": <col a>, "3b": <col b>, "3c": <col c>, "3d": <col d>,
    "4a": <col a>, "4b": <col b>, "4c": <col c>, "4d": <col d>,
    "5a": <col a>, "5b": <col b>, "5c": <col c>, "5d": <col d>,
    "6a": <col a>, "6b": <col b>, "6c": <col c>, "6d": <col d>
  }
}

CRITICAL VISUAL RULES:
1. Read `grand_total` and `row_totals` (`Q1_total..Q6_total`) DIRECTLY from the rightmost `TOTAL` column and `Total Mark Obtained` box in Image 2.
2. In Image 2, notice the 5 sub-columns under `Marks Obtained` from left to right:
   col 1 = `a`, col 2 = `b`, col 3 = `c`, col 4 = `d`, col 5 = `TOTAL`.
   Pay close attention to the vertical green grid lines! For each row, check WHICH column `a`, `b`, `c`, or `d` each red digit actually sits in:
   - Column `a` is immediately to the right of the wide empty `Maximum Marks` column! So the leftmost red number in a row is almost always in column `a` (NOT `b` or `d`).
   - Do NOT skip column `d` in Row 2 (e.g. `2d` often has `05`, `08`, `09`, or `02` right next to `TOTAL`).
   - Ignore tiny ink specks or dots (`.` or `:`) in empty cells — treat blank cells as `0`.
3. Leading zeros: `"01"=1`, `"02"=2`, `"03"=3`, `"04"=4`, `"05"=5`, `"06"=6`, `"08"=8`, `"09"=9`, `"00"=0`.
4. Read handwritten USN boxes carefully (`1BF24CS...` — exactly 10 characters, do not insert extra digits).
5. Return ONLY valid JSON. No markdown fences or commentary."""


from backend.app.config import MODEL_TIERS
from backend.app.services.llm_client import metered_chat_completion


def extract_frontsheet_grid(image_path: str) -> Tuple[Dict[str, Any], str]:
    """
    Runs a two-view metered Vision call to extract identity fields,
    grand/row totals first, and the raw 6x4 sub-marks grid from Page 1.
    """
    b64_full = _image_to_b64(image_path)
    ext = Path(image_path).suffix.lower().lstrip(".")
    mime = "image/jpeg" if ext in ("jpg", "jpeg") else f"image/{ext}"

    content: List[Dict[str, Any]] = [
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64_full}", "detail": "high"}}
    ]
    b64_crop = _crop_marks_table_b64(image_path)
    if b64_crop:
        content.append(
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_crop}", "detail": "high"}}
        )
    content.append({"type": "text", "text": _GRID_EXTRACTION_PROMPT})

    response = metered_chat_completion(
        model=MODEL_TIERS["frontsheet"],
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

    try:
        parsed = json.loads(raw)
        # Flatten row_totals into marks_table for unified downstream solving
        if isinstance(parsed.get("row_totals"), dict) and isinstance(parsed.get("marks_table"), dict):
            for k, v in parsed["row_totals"].items():
                parsed["marks_table"].setdefault(k, v)
        if parsed.get("grand_total") is not None and isinstance(parsed.get("marks_table"), dict):
            parsed["marks_table"].setdefault("grand_total", parsed["grand_total"])
        return parsed, raw
    except json.JSONDecodeError as e:
        raise ValueError(f"Vision LLM returned invalid JSON: {e}\nRaw: {raw[:300]}")
