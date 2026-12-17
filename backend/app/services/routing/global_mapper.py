# backend/app/services/routing/global_mapper.py
"""
Pass 1: Global Booklet Page-Mapper (Canonical 1-Based Indexing)
==============================================================
Sends numbered thumbnails (`Page 1`, `Page 2`, ..., `Page N`) of the full script
in a single VLM call to output a canonical 1-based JSON mapping:
  `{"1a": [2, 3], "1b": [3], ...}` where `images[page_num - 1]` is exact.

- Page 1 is always the CIE Cover / Front Sheet.
- Anchors strictly on primary left-margin question headers.
- Includes cross-page continuations (e.g. diagram at the top of Page N+1 before
  the next primary question heading begins).
- Ignores right-margin scratchwork outside the dotted cut line.
- Detects `next_cover_page` (> 1) to trim multi-student combined PDFs cleanly.
"""

import io
import json
import re
import hashlib
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

from PIL import Image, ImageDraw

from backend.app.config import MODEL_TIERS
from backend.app.services.llm_client import metered_chat_completion, BudgetExceededError


def _make_numbered_thumbnail_b64(image_path: Path, page_num: int, max_side: int = 1024, max_short: int = 768) -> str:
    """Stamps canonical 1-based `Page N (filename)` onto a 2-tile-bounded upright thumbnail."""
    import base64
    from backend.app.services.preprocessing import resize_to_2_tile_max

    with Image.open(str(image_path)) as im:
        img = resize_to_2_tile_max(
            im.convert("RGB"),
            max_short=min(max_short, max_side),
            max_long=max_side,
        )
    w, h = img.size
    banner_h = 28
    # Keep total height within max_side after adding banner
    if h + banner_h > max_side:
        img = resize_to_2_tile_max(img, max_short=min(max_short, max_side), max_long=max_side - banner_h)
        w, h = img.size
    canvas = Image.new("RGB", (w, h + banner_h), (24, 34, 62))
    canvas.paste(img, (0, banner_h))
    draw = ImageDraw.Draw(canvas)
    draw.text((10, 8), f"Page {page_num} ({image_path.name})", fill=(255, 255, 255))

    buf = io.BytesIO()
    canvas.save(buf, format="JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode("utf-8")


def _parse_json_obj(raw: str) -> Dict[str, Any]:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        m = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if m:
            try:
                obj = json.loads(m.group(0))
                return obj if isinstance(obj, dict) else {}
            except Exception:
                pass
    return {}


def map_booklet_pages(
    all_pages: List[Path],
    rubric_data: Dict[str, Any],
    cache_path: Optional[Path] = None,
) -> Tuple[Dict[str, Dict[str, Any]], str, int]:
    """
    Maps the full ordered booklet `[Page 1, Page 2, ..., Page N]` (where Page 1
    is the cover sheet) in ONE global VLM call using canonical 1-based indexing.

    Returns:
      `(routed_dict, routing_summary_text, active_page_count)`
    where `routed_dict[qno]["page_numbers"]` contains sorted 1-based `page_num`
    integers and `routed_dict[qno]["page_images"]` is `[str(all_pages[pn - 1])]`.
    """
    if len(all_pages) < 2:
        return {}, "No answer pages supplied.", len(all_pages)

    subject_id = str(rubric_data.get("subject_id") or "generic").lower()
    subject_name = str(rubric_data.get("subject_name") or "University Exam")
    q_list = [
        f"- {q['question_no']}: {q.get('topic', '')}"
        for q in rubric_data.get("questions", [])
        if q.get("question_no")
    ]
    valid_qnos = [str(q["question_no"]) for q in rubric_data.get("questions", []) if q.get("question_no")]

    sig_h = hashlib.sha256()
    for pf in all_pages:
        sz = pf.stat().st_size if pf.exists() else 0
        sig_h.update(f"{pf.name}:{sz}|".encode("utf-8"))
    cache_key = f"global_map:v7_nested:{subject_id}:{sig_h.hexdigest()[:16]}"

    raw_mapping: Optional[Dict[str, Any]] = None
    cache: Dict[str, Any] = {}
    if cache_path and cache_path.exists():
        try:
            cache = json.loads(cache_path.read_text())
            if isinstance(cache.get(cache_key), dict) and (
                "question_pages" in cache[cache_key]
                or any(k.lower() in {q.lower() for q in valid_qnos} for k in cache[cache_key])
            ):
                raw_mapping = cache[cache_key]
        except Exception:
            cache = {}

    if raw_mapping is None:
        capped_pages = all_pages[:15]
        content_blocks: List[Dict[str, Any]] = []
        prompt = (
            f"You are indexing a {subject_name} exam answer booklet ({len(capped_pages)} upright pages labeled Page 1..Page {len(capped_pages)}) against a marking scheme.\n"
            "Students frequently answer questions out of order, jump back and forth between pages, skip optional ('OR') questions, and continue answers across page breaks.\n"
            "`Page 1` is the Cover / Front Sheet — do NOT include Page 1 in any question's page list.\n\n"
            "EXPECTED QUESTION IDs IN ACTIVE MARKING SCHEME:\n" + "\n".join(q_list) + "\n\n"
            "INSTRUCTIONS:\n"
            "1. Scan EVERY upright page from top to bottom (`Page 2` through `Page " + str(len(capped_pages)) + "`) for handwritten question labels in the left margin matching the scheme's Question IDs (`1a`, `1b`, `2a`, `2[d]`, `3a`, `4a`, etc. — also tolerate messy handwriting such as `40`/`4A` for `4a` or `46`/`4B` for `4b`).\n"
            "2. DISTINGUISH MAIN QUESTION IDs vs. NESTED SUB-PARTS: When a main question (e.g., `2a`) contains nested sub-questions labeled `a)` and `b)` or `I.` and `II.`, keep ALL nested sub-parts grouped under `2a`, and look separately for the subsequent main header `2b` (and its diagram/content) for `2b`.\n"
            "3. Return a JSON mapping in `question_pages` from EVERY Question ID in the scheme to its sorted list of 1-based page numbers containing any part of that question's text, equations, code, or diagrams.\n"
            "4. Map a Question ID to `[]` ONLY if the student never attempted it anywhere in the booklet.\n"
            "5. CROSS-PAGE CONTINUATIONS: Whenever Question `Q` starts on `Page N` and continues onto `Page N+1` (e.g., `II.`, `b)`, diagram, table, code, or prose at the top of `Page N+1` BEFORE the next primary left-margin question heading), include ALL those 1-based pages (e.g. `[N, N+1]`). Ignore scratchwork outside the right-hand dotted margin cut line.\n"
            "6. MULTI-STUDENT GUARD: If any page AFTER `Page 1` (`page_number >= 2`) is a new student's printed CIE Cover Sheet ('B.M.S. COLLEGE OF ENGINEERING', 'CONTINUOUS INTERNAL EVALUATION', 'Marks Obtained' grid), set `\"next_cover_page\"` to that canonical 1-based page number and DO NOT map pages at or after it.\n\n"
            "Return ONLY valid JSON:\n"
            "{\n"
            "  \"next_cover_page\": null,\n"
            "  \"question_pages\": {\"1a\": [5], \"2a\": [2], \"3a\": [], \"4a\": [3, 4]},\n"
            "  \"page_notes\": {\"2\": \"2a\", \"3\": \"4a\", \"4\": \"4a contd\", \"5\": \"1a\"}\n"
            "}"
        )
        content_blocks.append({"type": "text", "text": prompt})
        for page_num, pf in enumerate(capped_pages, start=1):
            b64 = _make_numbered_thumbnail_b64(pf, page_num, max_side=768)
            content_blocks.append({"type": "text", "text": f"Page {page_num}:"})
            content_blocks.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "high"},
            })

        try:
            resp = metered_chat_completion(
                model=MODEL_TIERS["routing"],
                messages=[{"role": "user", "content": content_blocks}],
                stage="global_mapping",
                question="-",
                response_format={"type": "json_object"},
                max_tokens=900,
                temperature=0.0,
            )
            raw_mapping = _parse_json_obj(resp.choices[0].message.content or "")
            if cache_path and raw_mapping:
                try:
                    cache[cache_key] = raw_mapping
                    cache_path.write_text(json.dumps(cache, indent=2))
                except Exception:
                    pass
        except BudgetExceededError:
            raise
        except Exception as e:
            print(f"[GlobalMapper] Error mapping booklet pages: {e}")
            raw_mapping = {}

    next_cov = raw_mapping.get("next_cover_page")
    active_limit = len(all_pages)
    if isinstance(next_cov, (int, float)) and int(next_cov) >= 2:
        active_limit = min(active_limit, int(next_cov) - 1)
    active_pages = all_pages[:active_limit]

    q_pages_raw = raw_mapping.get("question_pages")
    if not isinstance(q_pages_raw, dict):
        q_pages_raw = {
            k: v for k, v in raw_mapping.items()
            if k not in ("next_cover_page", "page_notes") and isinstance(v, list)
        }

    canon_lookup = {q.lower(): q for q in valid_qnos}
    routed: Dict[str, Dict[str, Any]] = {}
    summary_lines: List[str] = []

    for raw_q, p_nums in q_pages_raw.items():
        clean_q = re.sub(r"[^a-z0-9]", "", str(raw_q).lower())
        if clean_q.startswith("q") and len(clean_q) >= 3:
            clean_q = clean_q[1:]
        q_no = canon_lookup.get(clean_q)
        if not q_no or not isinstance(p_nums, list):
            continue

        seen_nums = set()
        valid_nums: List[int] = []
        valid_paths: List[str] = []
        for pn in p_nums:
            try:
                page_num = int(pn)
            except (TypeError, ValueError):
                continue
            # Strictly 1-based answer page range: 2 .. len(active_pages)
            if 2 <= page_num <= len(active_pages) and page_num not in seen_nums:
                seen_nums.add(page_num)
                valid_nums.append(page_num)

        valid_nums.sort()
        valid_paths = [str(active_pages[page_num - 1]) for page_num in valid_nums]

        if valid_paths:
            routed[q_no] = {
                "page_images": valid_paths,
                "page_numbers": valid_nums,
                "has_diagram": True,
                "confidence": 0.96,
            }
            summary_lines.append(
                f"Q{q_no} -> Pages {valid_nums} ({', '.join(Path(p).name for p in valid_paths)})"
            )

    if isinstance(next_cov, (int, float)) and int(next_cov) >= 2:
        summary_lines.append(f"[Boundary Guard] Stopped before next CIE cover sheet at Page {int(next_cov)}.")

    return routed, ("\n".join(summary_lines) or "No questions mapped."), len(active_pages)
