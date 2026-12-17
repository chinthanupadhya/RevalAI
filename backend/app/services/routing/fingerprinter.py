# backend/app/services/routing/fingerprinter.py
"""
Layer 2A: Plain-Text Page Fingerprinter
========================================
Extracts a concise, unprimed plain-text topic fingerprint per answer page
using `detail: "high"` (~765 image tokens, ~$0.0001/page) and ~30 output tokens
in plain text (zero JSON -> 0% truncation risk).

Crucially, the prompt avoids long topic-example lists that can cause the VLM
to hallucinate unseen topics (e.g. "traffic light") on faint handwriting; it
reads the student's actual question label and handwritten keywords verbatim.
"""

import os
import io
import json
import base64
import concurrent.futures
from pathlib import Path
from typing import Dict, Any, List, Optional

from backend.app.config import MODEL_TIERS
from backend.app.services.llm_client import metered_chat_completion, submit_with_context, BudgetExceededError


_FINGERPRINT_PROMPT_TEMPLATE = """Look at this handwritten university exam answer page for {subject_name} (ignore red teacher ink and ignore text outside the green vertical dotted cut line).

For EACH distinct answer section on this page, output 1 short plain-text line (NO JSON, NO markdown):
BLOCK | label=<question number written by student e.g. 1a, 2b, 3a, or none> | region=<top|middle|bottom|full> | diagram=<yes if a diagram/graph/DP table appears, else no> | cont=<yes if continues previous page with no heading, else no> | <up to 12 exact words/headings/formulas copied from the student's ink>

Rules:
- Scan TOP, MIDDLE, and BOTTOM of the page! If an answer from a previous question continues at the top before a new heading below, emit a separate BLOCK line for the top continuation AND a BLOCK line for the new question below.
- Ignore crossed-out / struck-through sections or crossed-out tables.
- Copy ONLY real words, headings, symbols, class/node/state names, or numbers visibly written by the student on THIS page. NEVER invent or guess terms that are not clearly written on the page.
- If two different questions appear on the same page (e.g. top and bottom), output two BLOCK lines.
- If this page is a printed BMSCE CIE COVER / FRONT SHEET (showing "B.M.S. COLLEGE OF ENGINEERING", "CONTINUOUS INTERNAL EVALUATION", "USN", and the "Marks Obtained" table), output ONLY: COVER_SHEET
- If the page is blank / has no student writing, output ONLY: BLANK"""


def _build_fingerprint_prompt(
    subject_name: str = "University Exam",
    subject_hints: Optional[List[str]] = None,
) -> str:
    return _FINGERPRINT_PROMPT_TEMPLATE.format(
        subject_name=subject_name or "University Exam",
    )


def _encode_image_scaled(image_path: str, max_side: int = 1280) -> str:
    try:
        from PIL import Image
        img = Image.open(image_path).convert("RGB")
        if max(img.size) > max_side:
            img.thumbnail((max_side, max_side))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        return base64.b64encode(buf.getvalue()).decode("utf-8")
    except Exception:
        with open(image_path, "rb") as f:
            return base64.b64encode(f.read()).decode("utf-8")


def _parse_fingerprint_lines(raw: str) -> List[Dict[str, Any]]:
    text = (raw or "").strip()
    if not text or text.upper().strip() == "BLANK":
        return []
    if text.upper().strip().startswith("COVER_SHEET"):
        return [{"raw_label": "COVER_SHEET", "has_diagram": False, "is_continuation": False, "fingerprint": "COVER_SHEET"}]

    blocks: List[Dict[str, Any]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.upper() == "BLANK":
            continue
        if "|" in line:
            parts = [p.strip() for p in line.split("|", 5)]
            label = "none"
            region = "full"
            has_diag = False
            is_cont = False
            topic_parts: List[str] = []
            for p in parts:
                low = p.lower()
                if low == "block":
                    continue
                if low.startswith("label="):
                    label = p.split("=", 1)[1].strip()
                elif low.startswith("region="):
                    reg = p.split("=", 1)[1].strip().lower()
                    if reg in ("top", "middle", "bottom", "full"):
                        region = reg
                elif low.startswith("diagram="):
                    has_diag = p.split("=", 1)[1].strip().lower() in ("yes", "true", "1")
                elif low.startswith("cont="):
                    is_cont = p.split("=", 1)[1].strip().lower() in ("yes", "true", "1")
                else:
                    topic_parts.append(p)
            blocks.append({
                "raw_label": label,
                "region": region,
                "has_diagram": has_diag,
                "is_continuation": is_cont,
                "fingerprint": " ".join(topic_parts).strip(),
            })
        else:
            blocks.append({
                "raw_label": "none",
                "region": "full",
                "has_diagram": any(k in line.lower() for k in ("diagram", "state", "class", "uml", "graph", "flow", "table", "matrix")),
                "is_continuation": False,
                "fingerprint": line[:140],
            })
    return blocks


def fingerprint_single_page(
    image_path: str,
    page_idx: int,
    subject_name: str = "University Exam",
    subject_hints: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Runs a plain-text Vision fingerprint call on an answer page."""
    b64 = _encode_image_scaled(image_path)
    prompt = _build_fingerprint_prompt(subject_name=subject_name, subject_hints=subject_hints)

    try:
        resp = metered_chat_completion(
            model=MODEL_TIERS["routing"],
            messages=[{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "high"}},
                ],
            }],
            stage="routing",
            question="-",
            max_tokens=160,
            temperature=0.0,
        )
        raw = (resp.choices[0].message.content or "").strip()
        blocks = _parse_fingerprint_lines(raw)
        is_cover = raw.upper().strip().startswith("COVER_SHEET")
        return {
            "page_path": image_path,
            "page_idx": page_idx,
            "raw": raw,
            "blocks": [] if is_cover else blocks,
            "is_cover_sheet": is_cover,
        }
    except BudgetExceededError:
        raise
    except Exception as e:
        print(f"[Fingerprinter] Error on {Path(image_path).name}: {e}")
        return {"page_path": image_path, "page_idx": page_idx, "raw": "", "blocks": []}


def fingerprint_answer_pages(
    answer_pages: List[Path],
    cache_path: Optional[Path] = None,
    rubric_data: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """
    Fingerprints all answer pages in parallel with per-submission disk caching.
    Cache key includes subject_id + version prefix so prompt/subject changes cleanly invalidate.
    """
    subject_id = str((rubric_data or {}).get("subject_id") or "generic").lower()
    subject_name = str((rubric_data or {}).get("subject_name") or "University Exam")
    subject_hints = (rubric_data or {}).get("fingerprint_hints")

    cache: Dict[str, Any] = {}
    if cache_path and cache_path.exists():
        try:
            cache = json.loads(cache_path.read_text())
        except Exception:
            cache = {}

    results: List[Optional[Dict[str, Any]]] = [None] * len(answer_pages)
    to_run: List[tuple[int, Path, str]] = []

    for idx, pf in enumerate(answer_pages):
        sig = f"v2.7:{subject_id}:{pf.name}:{pf.stat().st_size if pf.exists() else 0}"
        cached = cache.get(sig)
        if cached and isinstance(cached, dict) and "blocks" in cached:
            entry = dict(cached)
            entry["page_path"] = str(pf)
            entry["page_idx"] = idx
            results[idx] = entry
        else:
            to_run.append((idx, pf, sig))

    if to_run:
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            fut_map = {
                submit_with_context(
                    pool, fingerprint_single_page, str(pf), idx, subject_name, subject_hints
                ): (idx, sig)
                for idx, pf, sig in to_run
            }
            for fut in concurrent.futures.as_completed(fut_map):
                idx, sig = fut_map[fut]
                res = fut.result()
                results[idx] = res
                cache[sig] = res

        if cache_path:
            try:
                cache_path.write_text(json.dumps(cache, indent=2))
            except Exception:
                pass

    return [r for r in results if r is not None]
