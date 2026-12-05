# backend/app/services/graders/blind_extractor.py
"""
Blind Evidence Extractor (Step A of Two-Step Grading — ZERO Benchmark Leakage)
===============================================================================
Inspects ONLY upright answer page image(s) and extracts verbatim student text
and drawn UML diagram elements WITHOUT ever seeing the benchmark model answer,
rubric predicates, or expected identifier names.

Multi-page answers are extracted PER PAGE in parallel so Page 2 (e.g. Qualified
Association, Book & Page, or Coffee Machine scenarios) is never skipped or
lost to JSON truncation.
"""

import os
import re
import json
import concurrent.futures
from pathlib import Path
from typing import Dict, Any, List

from backend.app.config import MODEL_TIERS
from backend.app.services.llm_client import metered_chat_completion, submit_with_context, BudgetExceededError
from backend.app.services.preprocessing import crop_diagram_regions
from backend.app.services.graders.common import build_image_blocks, parse_json_safely


def strip_struck_text(text: str) -> str:
    """Removes `[struck]...[/struck]` spans so crossed-out student text is never graded."""
    cleaned = re.sub(r"\[struck\].*?\[/struck\]", "", text or "", flags=re.DOTALL | re.IGNORECASE)
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


_HYBRID_BLIND_PROMPT = """Transcribe and describe ONLY what the student physically wrote and drew for Question {question_no} on THIS exam page.
Notice: Other questions may also appear on the page — extract ONLY the section answering Question {question_no} ({topic}). Check TOP, MIDDLE, and BOTTOM of the page carefully.
(Ignore red teacher ink and margin bleed outside the green vertical dotted cut line.)

STRICT GROUNDING RULES:
- Include EVERY subpart and numbered continuation of Question {question_no} on this page (e.g., if `3) Time event` appears above `2d)` on a continuation page for 2d, include BOTH!).
- Drop crossed-out/struck-through handwriting, or wrap it as `[struck] ... [/struck]` so it is excluded from grading.
- Transcribe ALL remaining handwritten lines for Question {question_no} VERBATIM, including spelling/grammar quirks. NEVER replace student wording with textbook definitions or infer unstated concepts!
- If the student drew any inline UML diagrams/boxes/arrows for Question {question_no}, describe ONLY what is physically drawn: exact box names, arrow labels, exact multiplicity characters (`1`, `*`, `0..*`, `1..*`), solid vs dashed lines (e.g. a dashed line dropping down to an association class box like `Works for`), hollow vs filled diamonds, qualifier square boxes attached to the edge of a class box (e.g. `[account_no]` on `Bank`), and `[bracket]` guards.
- Output ONLY this plain-text format (NO JSON, NO markdown fences):
FOUND: yes (or no if Q{question_no} does not appear anywhere on this page)
VERBATIM_TEXT:
<exact handwritten text written by the student for Q{question_no} on this page>
DRAWN_DIAGRAMS:
<concise factual description of ONLY the UML boxes, lines, dashed lines, diamonds, qualifier boxes, guards, and multiplicities physically drawn, or "none">"""


_STATE_MACHINE_BLIND_PROMPT = """Inspect ONLY the handwritten STATE MACHINE diagram drawn for Question {question_no} ({topic}) on the attached page(s).
(Ignore red teacher ink, margin bleed outside the dotted cut line, and other unrelated questions on the sheet.)

STRICT GROUNDING RULES:
- Read handwritten text inside ovals, along arrows, and near borders literally (labels may be natural-language phrases like "motion detected", "no motion till 30 sec", "battery <= 5", "calling", "conversation", "if out of time", "didn't pick up", "end", OR formal identifiers like `motionDetected`, `after(30 sec)`, `do/...`).
- Read carefully near the bottom curve inside state ovals for small cursive `do/...` or `entry/...` annotations — ONLY list them in `do_and_entry_activities` if you can physically see `do` / `entry` text written inside an oval! Otherwise return `[]`.
- NEVER copy camelCase textbook labels unless the student physically wrote them.
- Completely EXCLUDE any crossed-out / struck-through states, arrows, or labels from `states`, `transitions`, and `observed_labels`.
- Trace return arrows (including shared left/right border vertical lines returning to Idle) literally.

Return ONLY STRICT JSON:
{{
  "found": true,
  "states": ["<exact state names written>"],
  "transitions": [
    {{"from": "<state>", "to": "<state>", "label": "<exact arrow label or empty>"}}
  ],
  "do_and_entry_activities": ["<ONLY physically visible do/ or entry/ text inside ovals, else []>"],
  "effects_and_actions": ["<exact /action or effect phrases written on arrows>"],
  "return_paths_to_idle": ["<transitions or border return lines leading back to Idle>"],
  "observed_labels": ["<every distinct state/transition/action label literally seen>"],
  "summary": "<2-sentence factual summary of what is drawn>"
}}"""


_CLASS_DIAGRAM_BLIND_PROMPT = """Inspect ONLY the handwritten UML CLASS DIAGRAM drawn for Question {question_no} ({topic}) on the attached page(s).
CRITICAL: Scan ALL FOUR QUADRANTS (top, middle, bottom-left, bottom-right) thoroughly! Never stop halfway — make sure you include smaller dashed-line association classes in the middle AND inheritance superclasses/subclasses (`User`, `Student`, `Professor`) at the bottom or left/right!
(Ignore red teacher ink and margin bleed outside the dotted cut line.)

STRICT GROUNDING RULES:
- Report ONLY class boxes, stereotypes `<<...>>`, key attributes/methods, line styles (`solid` vs `dashed`), diamond types (`none`, `hollow`, `filled`), inheritance arrowheads (`hollow_triangle` vs `arrow` vs `diamond`), and multiplicities PHYSICALLY DRAWN by the student.
- Read exact class names written inside every box — NEVER invent or substitute textbook names not written on the page.
- Completely EXCLUDE any crossed-out / struck-through class boxes or relationships.

Return ONLY STRICT JSON (keep entries compact so all boxes fit cleanly):
{{
  "found": true,
  "classes": [
    {{"name": "<exact box title>", "stereotypes": ["..."], "attrs_methods": ["..."]}}
  ],
  "relationships": [
    "<from> --(<line_style>, diamond=<none|hollow|filled>, arrow=<none|hollow_triangle|arrow|diamond>, mult=<...>)--> <to> [label]"
  ],
  "notes_or_constraints": ["<any {{...}} constraint notes drawn>"],
  "observed_labels": ["<every class name, stereotype, multiplicity, and relationship label literally drawn>"],
  "summary": "<2-sentence factual summary of what is drawn>"
}}"""


def _parse_plain_hybrid(raw: str) -> Dict[str, Any]:
    text = (raw or "").strip()
    if not text:
        return {"found": False, "verbatim_text": "", "diagram_notes": ""}
    found = True
    low = text.lower()
    if low.startswith("found: no") or "\nfound: no" in low:
        found = False
    verbatim = ""
    diag_notes = ""
    if "VERBATIM_TEXT:" in text:
        after_vt = text.split("VERBATIM_TEXT:", 1)[1]
        if "DRAWN_DIAGRAMS:" in after_vt:
            vt_part, dg_part = after_vt.split("DRAWN_DIAGRAMS:", 1)
            verbatim = vt_part.strip()
            diag_notes = dg_part.strip()
        else:
            verbatim = after_vt.strip()
    else:
        verbatim = text
    if diag_notes.lower() in ("none", "none.", "n/a", "-"):
        diag_notes = ""
    if not verbatim and not diag_notes:
        found = False
    return {"found": found, "verbatim_text": verbatim, "diagram_notes": diag_notes}


_GRAPH_FLOW_BLIND_PROMPT = """Inspect ONLY the handwritten FLOW NETWORK / GRAPH DIAGRAM and supporting steps written for Question {question_no} ({topic}) on the attached page(s).
(Ignore red teacher ink, margin bleed outside the green dotted cut line, and other unrelated questions.)

STRICT GROUNDING RULES:
- Extract ONLY nodes, directed/undirected edges, edge weights (`0/15`, `7/12`, `8`, `1`), paths, and computed totals PHYSICALLY WRITTEN on the page.
- Completely EXCLUDE any crossed-out / struck-through graphs or equations.
- Distinguish forward vs backward arrows literally (`from` -> `to`). If NO graph/network is drawn at all, return `"nodes": [], "edges": []`.

Return ONLY STRICT JSON:
{{
  "found": true,
  "nodes": ["<exact node labels drawn e.g. s, a, b, c, d, t, S1, P1>"],
  "edges": [
    {{"from": "<node>", "to": "<node>", "label": "<exact capacity or flow/capacity e.g. 8 or 7/12>", "directed": true}}
  ],
  "paths_or_matchings": ["<augmenting paths or matched pairs written e.g. s-a-b-c-d-t = 3, S1-P1>"],
  "computed_totals": ["<exact final numbers/cuts written e.g. Total=6, Max flow=14>"],
  "algorithm_or_steps": ["<any algorithm lines or numbered steps written verbatim>"],
  "observed_labels": ["<all distinct node, edge, path, and total strings literally seen>"],
  "summary": "<2-sentence factual summary of what is drawn>"
}}"""


_DP_TABLE_BLIND_PROMPT = """Inspect ONLY the handwritten ALGORITHM and/or DYNAMIC PROGRAMMING TABLE(S) written for Question {question_no} ({topic}) on the attached page(s).
(Ignore red teacher ink, margin bleed outside the green dotted cut line, and other unrelated questions.)

STRICT GROUNDING RULES:
- CRITICAL: Students often cross out whole rough DP tables with large diagonal lines or X marks (e.g. an entire 10x10 table crossed out on a previous attempt). Completely IGNORE and EXCLUDE any struck-through / crossed-out table or crossed-out steps! Extract ONLY the active, un-struck final table(s), recurrence, and code/pseudocode.
- If the student did NOT write an algorithm/pseudocode/recurrence, return `"recurrence_and_algorithm": []`. If NO active DP table is drawn, return `"tables": []`.
- Transcribe numbers inside matrix/DP cells, optimal parenthesization, final answers, and Time/Space Complexity LITERALLY (do NOT correct the student's math or fill in missing steps from textbook memory!).

Return ONLY STRICT JSON:
{{
  "found": true,
  "tables": [
    {{"name": "<e.g. DP table, m[i,j], s[i,j]>", "headers": ["..."], "rows": [["..."]]}}
  ],
  "recurrence_and_algorithm": ["<verbatim recurrence formulas, pseudocode steps, or C/code lines written>"],
  "final_answers": ["<exact final value/parenthesization/subsequence/cuts written e.g. 15, ((A1A2)A3)A4, Minimum steps=5>"],
  "complexity": ["<exact TC/SC strings written e.g. O(n^2), O(n^3), else []>"],
  "observed_labels": ["<key cell values, final answers, complexity, and step headers literally seen>"],
  "summary": "<2-sentence factual summary of the active tables, algorithm, and final answer>"
}}"""


def _extract_hybrid_single_page(question_no: str, topic: str, img_path: str) -> Dict[str, Any]:
    prompt = _HYBRID_BLIND_PROMPT.format(question_no=question_no, topic=topic)
    img_blocks = build_image_blocks([img_path], detail="high", max_images=1)
    try:
        resp = metered_chat_completion(
            model=MODEL_TIERS["text_reader"],
            messages=[{"role": "user", "content": [{"type": "text", "text": prompt}] + img_blocks}],
            stage="blind_read",
            question=question_no,
            max_tokens=1800,
            temperature=0.0,
        )
        raw = resp.choices[0].message.content or ""
        return _parse_plain_hybrid(raw)
    except BudgetExceededError:
        raise
    except Exception as e:
        print(f"[BlindExtractor] Hybrid page error on {Path(img_path).name} (Q{question_no}): {e}")
    return {"found": False, "verbatim_text": "", "diagram_notes": ""}


def extract_blind_evidence(
    mode: str,
    question_no: str,
    topic: str,
    image_paths: List[str],
) -> Dict[str, Any]:
    """
    Runs a blind Vision read (ZERO benchmark/rubric leakage) on upright page(s).
    `mode` is one of: 'hybrid', 'state_machine', 'uml_class_diagram'.
    """
    imgs = [p for p in image_paths if p and Path(p).exists()]
    if not imgs:
        return {"found": False}

    # Multi-page hybrid answers: extract each page independently in parallel
    # so Page 2 (e.g. Qualified Association, Book & Page, Coffee Scenarios) is never skipped.
    if mode == "hybrid":
        if len(imgs) == 1:
            return _extract_hybrid_single_page(question_no, topic, imgs[0])
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            futs = [submit_with_context(pool, _extract_hybrid_single_page, question_no, topic, p) for p in imgs[:3]]
            per_page = [f.result() for f in futs]
        texts: List[str] = []
        diags: List[str] = []
        any_found = False
        for d in per_page:
            if d.get("found", False) or d.get("verbatim_text") or d.get("diagram_notes"):
                any_found = True
            t = str(d.get("verbatim_text") or "").strip()
            if t:
                texts.append(t)
            dn = str(d.get("diagram_notes") or "").strip()
            if dn:
                diags.append(dn)
        return {
            "found": any_found,
            "verbatim_text": "\n\n".join(texts),
            "diagram_notes": "\n".join(diags),
        }

    # Diagram / Graph / DP extraction: attach zoomed region crops too
    if mode == "state_machine":
        prompt = _STATE_MACHINE_BLIND_PROMPT.format(question_no=question_no, topic=topic)
    elif mode == "graph_flow":
        prompt = _GRAPH_FLOW_BLIND_PROMPT.format(question_no=question_no, topic=topic)
    elif mode == "dp_table_algorithm":
        prompt = _DP_TABLE_BLIND_PROMPT.format(question_no=question_no, topic=topic)
    else:
        prompt = _CLASS_DIAGRAM_BLIND_PROMPT.format(question_no=question_no, topic=topic)

    diag_inputs = list(imgs[:2])
    first_dir = Path(imgs[0]).parent / "diag_crops"
    for p in imgs[:2]:
        crops = crop_diagram_regions(p, first_dir, max_crops=2)
        for c in crops:
            if c != p and c not in diag_inputs:
                diag_inputs.append(c)

    img_blocks = build_image_blocks(diag_inputs, detail="high", max_images=4)
    try:
        resp = metered_chat_completion(
            model=MODEL_TIERS["diagram_reader"],
            messages=[{"role": "user", "content": [{"type": "text", "text": prompt}] + img_blocks}],
            stage="blind_read",
            question=question_no,
            response_format={"type": "json_object"},
            max_tokens=2200,
            temperature=0.0,
        )
        raw = resp.choices[0].message.content or ""
        data = parse_json_safely(raw)
        if data is not None:
            if "found" not in data:
                data["found"] = True
            return data
        if raw.strip():
            return {"found": True, "observed_labels": [], "summary": raw.strip()[:800]}
    except BudgetExceededError:
        raise
    except Exception as e:
        print(f"[BlindExtractor] Error on Q{question_no} ({mode}): {e}")
        return {"found": False, "error": str(e)}
    return {"found": False}


def format_hybrid_transcript(extracted: Dict[str, Any]) -> str:
    """
    Formats blind hybrid extraction into a faithful student response string
    containing both verbatim handwritten text (with `[struck]` dropped) AND drawn UML diagram facts.
    """
    txt = strip_struck_text(str(extracted.get("verbatim_text") or ""))
    dg = str(extracted.get("diagram_notes") or "").strip()
    if txt and dg:
        return f"{txt}\n\n[Drawn UML Diagrams]\n{dg}"
    if dg:
        return f"[Drawn UML Diagrams]\n{dg}"
    return txt
