# backend/app/services/graders/second_chance.py
"""
Targeted Second-Chance Locate -> Crop -> Blind-Read -> Quote-Verify
===================================================================
For items that scored 0 or partial, attempts a targeted recovery without
exposing the rubric to the blind crop reader:
  1. Locate: Ask Vision (low-detail) for normalized bbox [ymin, xmin, ymax, xmax]
     and the expected quote/label on the page.
  2. Crop: Extract that exact region at high resolution using `crop_normalized_bbox`.
  3. Blind-Read: Read ONLY what is inside the crop with ZERO rubric/key in prompt.
  4. Quote-Verify: Require fuzzy match (`rapidfuzz.fuzz.partial_ratio >= 75`) between
     the located quote and the blind crop read before accepting the evidence.
"""

from pathlib import Path
from typing import Dict, Any, List, Optional
from rapidfuzz import fuzz

from backend.app.config import MODEL_TIERS
from backend.app.services.llm_client import metered_chat_completion, BudgetExceededError
from backend.app.services.preprocessing import crop_normalized_bbox
from backend.app.services.graders.common import build_image_blocks, parse_json_safely


def run_second_chance_item(
    image_paths: List[str],
    question_no: str,
    predicate: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    """
    Returns `{"verified": True, "crop_text": ..., "quote": ...}` if located &
    blind-verified on a zoomed crop; otherwise `None`.
    """
    imgs = [p for p in image_paths if p and Path(p).exists()]
    if not imgs:
        return None

    pid = predicate.get("id", "")
    desc = predicate.get("description", "")

    locate_prompt = f"""Locate where the student wrote or drew evidence for Question {question_no} item [{pid}]: "{desc}".
If present on one of the attached pages, return the page index (0-based), normalized bounding box [ymin, xmin, ymax, xmax] (0..1000), and the exact quote/label you see there.
If truly absent, return {{"found": false}}.
Return ONLY JSON: {{"found": true, "page_idx": 0, "bbox_norm": [100, 100, 400, 900], "quote": "..."}}"""

    try:
        low_blocks = build_image_blocks(imgs, detail="high", max_images=3)
        loc_resp = metered_chat_completion(
            model=MODEL_TIERS["second_look"],
            messages=[{"role": "user", "content": [{"type": "text", "text": locate_prompt}] + low_blocks}],
            stage="second_chance_locate",
            question=question_no,
            response_format={"type": "json_object"},
            max_tokens=180,
            temperature=0.0,
        )
        loc = parse_json_safely(loc_resp.choices[0].message.content) or {}
        if not loc.get("found"):
            return None

        idx = int(loc.get("page_idx", 0))
        idx = max(0, min(len(imgs) - 1, idx))
        bbox = loc.get("bbox_norm")
        quote = str(loc.get("quote") or "").strip()
        if not (isinstance(bbox, list) and len(bbox) == 4 and quote):
            return None

        src_page = imgs[idx]
        crop_dir = Path(src_page).parent / "second_chance_crops"
        crop_dir.mkdir(parents=True, exist_ok=True)
        crop_path = str(crop_dir / f"{Path(src_page).stem}_{pid}.jpg")
        crop_normalized_bbox(src_page, tuple(int(x) for x in bbox), crop_path)

        # Blind-read the zoomed crop (ZERO rubric/key in prompt)
        blind_crop_blocks = build_image_blocks([crop_path], detail="high", max_images=1)
        blind_prompt = (
            "Transcribe verbatim ALL handwritten words, symbols, brackets, `do/` or `entry/` labels, "
            "multiplicities, and diagram box/arrow labels visible inside this cropped image. "
            "Drop crossed-out text. Never guess text that is not visible."
        )
        read_resp = metered_chat_completion(
            model=MODEL_TIERS["diagram_reader"],
            messages=[{"role": "user", "content": [{"type": "text", "text": blind_prompt}] + blind_crop_blocks}],
            stage="second_chance_blind_read",
            question=question_no,
            max_tokens=300,
            temperature=0.0,
        )
        crop_text = (read_resp.choices[0].message.content or "").strip()
        if not crop_text:
            return None

        # Require quote to fuzzily match the blind crop read
        score = fuzz.partial_ratio(quote.lower(), crop_text.lower())
        if score >= 75:
            return {"verified": True, "crop_text": crop_text, "quote": quote, "match_score": score}
    except BudgetExceededError:
        raise
    except Exception as e:
        print(f"[SecondChance] Error on Q{question_no} {pid}: {e}")

    return None
