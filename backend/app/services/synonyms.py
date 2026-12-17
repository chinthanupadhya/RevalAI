# backend/app/services/synonyms.py
"""
Semantic Equivalence Layer (Deterministic Post-Grading Normalization)
======================================================================
Prevents VLM literalness from penalizing valid UML / student shorthand.

Crucial safety invariant:
  Synonym promotion checks POSITIVE observed labels extracted from the student
  diagram/answer (e.g. `observed_labels`, `return_bus_detected`, `transcribed_answer`),
  NEVER raw negative grader feedback like "does not clearly show time-out".
"""

import json
import re
from typing import Dict, List, Tuple, Set, Any, Optional


STATE_MACHINE_SYNONYMS: Dict[str, str] = {
    # Telephone Line (4a)
    "invalid": "invalid number",
    "invalid no": "invalid number",
    "invalid num": "invalid number",
    "valid": "valid number",
    "valid no": "valid number",
    "picks up": "answers",
    "called party picks up": "answers",
    "receiver picks up": "answers",
    "phone answers": "answers",
    "called phone answers": "answers",
    "digits(n)": "digit(n)",
    "digits": "digit(n)",
    "digit": "digit(n)",
    "timeout": "time-out",
    "timed out": "time-out",
    "timedout": "time-out",
    "time out": "time-out",
    "if out of time": "time-out",
    "time countdown": "time-out",
    "offhook": "off-hook",
    "off hook": "off-hook",
    "onhook": "on-hook",
    "on hook": "on-hook",
    "hangs up": "hangs up",
    "hang up": "hangs up",
    "hangup": "hangs up",
    "end": "hangs up",
    "called phone hangs up": "hangs up",
    "picked the call": "answers",
    "don't picked the call": "time-out",
    "didn't pick the call": "time-out",
    "calling": "routing",
    "conversation": "connected",
    "caller busy": "busy tone",
    "trunk busy": "busy tone",
    "number busy": "busy tone",
    "fast busy tone": "busy tone",
    "ringing": "routing",
    "ringing/routing": "routing",
    "dialtone": "dial tone",
    # Security Camera (2b)
    "after(30 seconds no motion)": "after(30 sec)",
    "after(30 seconds)": "after(30 sec)",
    "after(30s)": "after(30 sec)",
    "after 30 sec": "after(30 sec)",
    "after 30 seconds": "after(30 sec)",
    "30 seconds no motion": "after(30 sec)",
    "no motion till 30 sec": "after(30 sec)",
    "no motion for 30 sec": "after(30 sec)",
    "motion detected": "motiondetected",
    "motiondetected": "motiondetected",
    "battery < 5%": "when(battery < 5%)",
    "battery <= 5": "when(battery < 5%)",
    "battery <= 5%": "when(battery < 5%)",
    "when(battery<5%)": "when(battery < 5%)",
    "when battery < 5%": "when(battery < 5%)",
    "monitor motion": "do/monitormotion",
    "do/monitor motion": "do/monitormotion",
    "do: monitormotion": "do/monitormotion",
    "monitormotion": "do/monitormotion",
    "stream video": "do/streamvideo",
    "do/stream video": "do/streamvideo",
    "do: streamvideo": "do/streamvideo",
    "streamvideo": "do/streamvideo",
    "turn on light": "turnonlight",
    "turn onlight": "turnonlight",
    "turnonlight()": "turnonlight",
    "tol": "turnonlight",
    "turn off light": "turnofflight",
    "turnofflight()": "turnofflight",
    "turnoffspotlight": "turnofflight",
    "tosl": "turnofflight",
    "tofl": "turnofflight",
    "spotlight off": "turnofflight",
}

UML_SYNONYMS: Dict[str, str] = {
    "many to 1..*": "many-to-many",
    "1..* to *": "many-to-many",
    "* to 1..*": "many-to-many",
    "0..* to 1..*": "many-to-many",
    "1..* to 0..*": "many-to-many",
    "1..* to 1..*": "many-to-many",
    "m:n": "many-to-many",
    "m to n": "many-to-many",
    "dotted line": "dashed line",
    "dotted": "dashed line",
    "1..n": "1..*",
    "0..n": "0..*",
    "degrades": "reduces",
    "degrade": "reduces",
    "reduces": "reduces",
    "reduce": "reduces",
    "assigned": "sectionteaching",
    "section teaching": "sectionteaching",
    "enroll": "enrollment",
    "enrolls": "enrollment",
}

ALL_SYNONYMS: Dict[str, str] = {**STATE_MACHINE_SYNONYMS, **UML_SYNONYMS}


def canonicalize_token(raw: str) -> str:
    """Normalizes whitespace/punctuation and maps known student variants to canonical tokens."""
    s = re.sub(r"\s+", " ", (raw or "").strip().lower())
    s_compact = re.sub(r"[\s_()/\-]+", "", s)
    if s in ALL_SYNONYMS:
        return ALL_SYNONYMS[s]
    for variant, canon in ALL_SYNONYMS.items():
        if variant == s:
            return canon
        if len(variant) >= 4 and variant in s:
            return canon
        if len(s_compact) >= 4 and re.sub(r"[\s_()/\-]+", "", variant) == s_compact:
            return canon
    return s


def canonicalize_label_set(labels: List[str]) -> Set[str]:
    """Expands a list of student-drawn labels into their canonical forms."""
    out: Set[str] = set()
    for lbl in labels or []:
        if not lbl:
            continue
        low = re.sub(r"\s+", " ", str(lbl).strip().lower())
        out.add(low)
        out.add(canonicalize_token(low))
        for variant, canon in ALL_SYNONYMS.items():
            if variant in low:
                out.add(canon)
    return out


# Expected canonical clusters per predicate for deterministic symbolic verification
PREDICATE_CANONICAL_TARGETS: Dict[str, List[Set[str]]] = {
    "P_2b_events": [
        {"motiondetected"},
        {"after(30 sec)"},
        {"when(battery < 5%)"},
    ],
    "P_2b_do_activities": [
        {"do/monitormotion"},
        {"do/streamvideo"},
    ],
    "P_2b_effects": [
        {"turnonlight"},
        {"turnofflight"},
    ],
    "P_4a_states": [
        {"idle"},
        {"dial tone"},
        {"dialing"},
        {"time-out"},
        {"recorded message"},
        {"connecting"},
        {"routing"},
        {"connected"},
        {"disconnected"},
    ],
    "P_4a_transitions": [
        {"off-hook"},
        {"digit(n)"},
        {"time-out"},
        {"invalid number"},
        {"valid number"},
        {"answers"},
        {"hangs up"},
        {"on-hook"},
    ],
    "P_4a_exception_paths": [
        {"busy tone"},
        {"recorded message"},
        {"time-out"},
        {"on-hook"},
    ],
}


def apply_diagram_synonym_rules(
    predicate_id: str,
    observed_labels: List[str],
    score_fraction: float,
    evidence: str,
    return_bus_detected: bool = False,
    blind_data: Optional[Dict[str, Any]] = None,
) -> Tuple[float, str, bool]:
    """
    Applies deterministic synonym matching over the diagram's POSITIVE `observed_labels`,
    requiring topology confirmation (transitions/relationships) before promoting
    structural/transition predicates to full marks.
    Returns `(updated_score_fraction, updated_evidence, was_boosted)`.
    """
    if not observed_labels and not return_bus_detected:
        return score_fraction, evidence, False

    canon_set = canonicalize_label_set(observed_labels)
    joined = " | ".join(canon_set)
    boosted = False

    def _has(target: str) -> bool:
        return target in canon_set or target in joined

    # Verify structural topology is actually present for transition/edge predicates
    if blind_data is not None:
        if predicate_id in ("P_4a_transitions", "P_4a_exception_paths", "P_2b_events"):
            transitions = blind_data.get("transitions") or []
            if len(transitions) < 2 and not return_bus_detected:
                return min(score_fraction, 0.5), f"{evidence} [Topology Check: fewer than 2 transitions drawn]", False
        if predicate_id in ("P_4b_composition", "P_4b_inheritance", "P_4b_assoc_classes"):
            rels_txt = " ".join(str(r).lower() for r in (blind_data.get("relationships") or []))
            if predicate_id == "P_4b_composition" and "filled" not in rels_txt:
                return min(score_fraction, 0.6), f"{evidence} [Topology Check: missing filled diamond composition]", False
            if predicate_id == "P_4b_assoc_classes" and "dashed" not in rels_txt:
                return min(score_fraction, 0.4), f"{evidence} [Topology Check: missing dashed association class line]", False

    targets = PREDICATE_CANONICAL_TARGETS.get(predicate_id)
    if targets:
        matched_groups = sum(1 for grp in targets if any(_has(t) for t in grp))
        ratio = matched_groups / len(targets)

        if predicate_id == "P_4a_exception_paths":
            # Exception states + return bus/on-hook to Idle
            err_hits = sum(1 for t in ("busy tone", "recorded message", "time-out") if _has(t))
            has_return = return_bus_detected or _has("on-hook")
            if err_hits >= 2 and has_return and score_fraction < 0.75:
                new_frac = 1.0 if err_hits == 3 else 0.75
                return (
                    max(score_fraction, new_frac),
                    f"{evidence} [Synonym/Return-Bus Verified: {err_hits}/3 exception paths + on-hook return to Idle]",
                    True,
                )

        # Deterministic coverage floor when VLM extracted valid equivalent labels
        if ratio >= 0.85 and score_fraction < 0.9:
            return (
                max(score_fraction, 1.0),
                f"{evidence} [Synonym Verified: {matched_groups}/{len(targets)} elements matched via canonical table]",
                True,
            )
        if ratio >= 0.65 and score_fraction < 0.75:
            return (
                max(score_fraction, 0.75),
                f"{evidence} [Synonym Verified: {matched_groups}/{len(targets)} elements matched]",
                True,
            )

    return score_fraction, evidence, boosted


def apply_theory_synonym_rules(
    predicate_id: str,
    transcribed_answer: str,
    passed: bool,
    evidence: str,
) -> Tuple[bool, str, bool]:
    """
    Deterministic semantic equivalence check on student theory transcripts.

    These rules rescue valid paraphrases that an LLM judge scored as partial or
    below-threshold but which contain the core concept in the student's own words.
    Returns ``(passed, evidence, was_boosted)``.
    """
    if passed or not transcribed_answer:
        return passed, evidence, False

    low = re.sub(r"\s+", " ", transcribed_answer.lower())

    if predicate_id == "P_2a_book_author_type":
        # Check student text for many-to-many indicators like 'many to 1..*', '* to 1..*', 'm:n', 'm to n'
        has_mn = any(
            pat in low
            for pat in (
                "many to 1..*",
                "many-to-many",
                "* to 1..*",
                "1..* to *",
                "0..* to 1..*",
                "1..* to 1..*",
                "m:n",
                "m to n",
            )
        )
        if has_mn and ("author" in low or "book" in low):
            return (
                True,
                f"{evidence} [Synonym Verified: 1..* / * multiplicity normalized to Many-to-Many (M:N)]",
                True,
            )
        # Student said "independent association" / "not dependent" without literal "no cascade"
        if ("aggregation" in low or "independent" in low or "not depend" in low) and (
            "author" in low or "book" in low
        ):
            return (
                True,
                f"{evidence} [Synonym Verified: independent aggregation / association semantics recognized]",
                True,
            )

    if predicate_id == "P_2a_book_page_type":
        # Student wrote "composition" with existential dependency in their own words
        if ("composition" in low or "composite" in low) and (
            "cannot exist" in low or "can't exist" in low or "dependent" in low or "without" in low
        ):
            return (
                True,
                f"{evidence} [Synonym Verified: composition with existential dependency recognized]",
                True,
            )

    if predicate_id == "P_1a_assoc_def":
        if "dotted line" in low and ("association" in low or "class" in low):
            return (
                True,
                f"{evidence} [Synonym Verified: 'dotted line' normalized to dashed-line UML notation]",
                True,
            )
        # "associated to two classes which tell the relationship" == association class definition
        if ("associated to two" in low or "association of two" in low or "relationship between two class" in low) and (
            "class" in low
        ):
            return (
                True,
                f"{evidence} [Synonym Verified: association class = class capturing relationship between two classes]",
                True,
            )

    if predicate_id == "P_1a_qual_def":
        # Qualified association: student describes narrowing/selecting target via a qualifier attribute
        if ("relation between two classes" in low or "define the relation" in low or "select" in low) and (
            "attribute" in low or "box" in low or "sq" in low
        ):
            return (
                True,
                f"{evidence} [Synonym Verified: qualifier attribute narrowing association recognized]",
                True,
            )

    if predicate_id == "P_1b_def":
        # Guard condition: student says "condition" / "if" that gates a state shift
        if ("condition" in low) and ("shift" in low or "transition" in low or "state" in low or "if" in low):
            return (
                True,
                f"{evidence} [Synonym Verified: guard condition as gating Boolean expression recognized]",
                True,
            )

    if predicate_id == "P_1b_once":
        # "checked only once" paraphrases
        if any(k in low for k in ("only once", "once only", "checked once", "single time", "one time", "only when the event")):
            return (
                True,
                f"{evidence} [Synonym Verified: guard evaluated once per event recognized]",
                True,
            )

    return passed, evidence, False


def compute_keyword_coverage(
    predicate: Dict[str, object],
    student_text: str,
) -> Tuple[float, List[str]]:
    """
    Deterministic scheme keyword gate:
    Checks each group in `predicate['required_keyword_groups']` against
    `student_text` (exact substring first, then fuzzy >= 84% for words >= 5 chars
    to tolerate minor handwriting OCR typos).
    """
    groups = predicate.get("required_keyword_groups")
    if not groups or not isinstance(groups, list):
        return 1.0, []

    from rapidfuzz import fuzz

    low = re.sub(r"\s+", " ", (student_text or "").lower())
    matched = 0
    missing_samples: List[str] = []

    for grp in groups:
        if not grp:
            continue
        hit = False
        for kw in grp:
            kw_low = str(kw).lower().strip()
            if not kw_low:
                continue
            if kw_low in low:
                hit = True
                break
            if len(kw_low) >= 5 and fuzz.partial_ratio(kw_low, low) >= 84:
                hit = True
                break
        if hit:
            matched += 1
        else:
            missing_samples.append(str(grp[0]))

    total = len(groups)
    ratio = round(matched / total, 2) if total > 0 else 1.0
    return ratio, missing_samples


def normalize_entity_name(name: str) -> str:
    """Lemmatizes/singularizes UML class or entity names (e.g. 'Users' -> 'user', 'Courses' -> 'course')."""
    s = re.sub(r"<<[^>]+>>", "", (name or "").lower())
    s = re.sub(r"[^a-z0-9]", "", s)
    if not s:
        return ""
    if s in ("enroll", "enrolls", "enrolling", "enrolled"):
        return "enrollment"
    if s in ("assigned", "assign", "teaches"):
        return "sectionteaching"
    if s.endswith("ies") and len(s) > 4:
        return s[:-3] + "y"
    if s.endswith("sses") or s.endswith("ches") or s.endswith("xes"):
        return s[:-2]
    if s.endswith("s") and not s.endswith("ss") and len(s) > 3:
        return s[:-1]
    return s


def fuzzy_entity_match(actual: str, expected_aliases: Set[str]) -> bool:
    """Matches normalized entity name via exact alias hit or fuzzy ratio >= 82."""
    from rapidfuzz import fuzz
    norm = normalize_entity_name(actual)
    if not norm:
        return False
    norm_aliases = {normalize_entity_name(a) for a in expected_aliases}
    if norm in norm_aliases:
        return True
    return any(fuzz.ratio(norm, ea) >= 82 for ea in norm_aliases if ea)


def resolve_abbreviations_from_text(blind_data: Dict[str, Any]) -> List[str]:
    """
    Unified multimodal fusion: scans `accompanying_text`, `effects_and_actions`, and `summary`
    to resolve short diagram acronyms like `ToL` -> `turnOnLight` or `turnOffSpotlight`.
    """
    resolved: List[str] = []
    acc = str(blind_data.get("accompanying_text") or "")
    combined = " ".join([
        acc,
        " ".join(str(x) for x in blind_data.get("effects_and_actions", [])),
        " ".join(str(x) for x in blind_data.get("observed_labels", [])),
        str(blind_data.get("summary") or ""),
    ]).lower()
    compact = re.sub(r"[\s_\-()]+", "", combined)

    if "turnonlight" in compact or "turn on light" in combined or "tol" in re.findall(r"\btol\b", combined):
        if "turnonlight" in compact or ("tol" in re.findall(r"\btol\b", combined) and ("light" in combined or "turn" in combined)):
            resolved.append("turnonlight")
    if "turnofflight" in compact or "turnoffspotlight" in compact or "spotlight off" in combined:
        resolved.append("turnofflight")
    return resolved


def _extract_graph_edges(blind_data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Normalizes both strict `edges` JSON and legacy string `relationships` into edge dicts."""
    edges: List[Dict[str, Any]] = []
    for e in (blind_data.get("edges") or []):
        if isinstance(e, dict):
            edges.append({
                "source": str(e.get("source") or ""),
                "target": str(e.get("target") or ""),
                "line_style": str(e.get("line_style") or "solid").lower(),
                "source_decoration": str(e.get("source_decoration") or "none").lower(),
                "target_decoration": str(e.get("target_decoration") or "none").lower(),
                "label": str(e.get("label") or "").lower(),
            })
    if not edges:
        rel_re = re.compile(
            r"^(.*?)\s*--\(([^)]*)\)-->\s*([^\[\n]+?)(?:\s*\[([^\]]*)\])?$",
            re.IGNORECASE,
        )
        for rel in (blind_data.get("relationships") or []):
            m = rel_re.match(str(rel).strip())
            if not m:
                continue
            src, meta, dst, lbl = m.group(1).strip(), m.group(2).lower(), m.group(3).strip(), (m.group(4) or "").lower()
            ls = "dashed" if "dashed" in meta or "dotted" in meta else "solid"
            sd = "filled_diamond" if "diamond=filled" in meta else ("hollow_diamond" if "diamond=hollow" in meta else "none")
            td = "hollow_triangle" if "hollow_triangle" in meta else ("arrow" if "arrow=arrow" in meta else "none")
            edges.append({
                "source": src,
                "target": dst,
                "line_style": ls,
                "source_decoration": sd,
                "target_decoration": td,
                "label": lbl,
            })
    return edges


def verify_uml_graph_against_rubric(
    predicate_id: str,
    blind_data: Dict[str, Any],
) -> Optional[Tuple[float, str, bool]]:
    """
    Direction-agnostic & fuzzy UML graph verifier (`Q4b`):
      - Lemmatizes/singularizes class names ('Users'->'user', 'Courses'->'course', 'Sections'->'section')
      - Matches symmetric/reversible edges in BOTH `(source, target)` and `(target, source)` directions.
    """
    edges = _extract_graph_edges(blind_data)
    nodes = [
        str(n.get("label") or n.get("name") or "")
        for n in ((blind_data.get("nodes") or []) + (blind_data.get("classes") or []))
        if isinstance(n, dict)
    ]

    def _edge_between(set_a: Set[str], set_b: Set[str]) -> List[Dict[str, Any]]:
        hits = []
        for e in edges:
            if (fuzzy_entity_match(e["source"], set_a) and fuzzy_entity_match(e["target"], set_b)) or (
                fuzzy_entity_match(e["source"], set_b) and fuzzy_entity_match(e["target"], set_a)
            ):
                hits.append(e)
        return hits

    if predicate_id == "P_4b_inheritance":
        user_stu = _edge_between({"user"}, {"student"})
        user_prof = _edge_between({"user"}, {"professor", "prof", "teacher"})
        has_user = any(fuzzy_entity_match(n, {"user"}) for n in nodes)
        tri_stu = any("hollow_triangle" in (e["source_decoration"], e["target_decoration"]) for e in user_stu)
        tri_prof = any("hollow_triangle" in (e["source_decoration"], e["target_decoration"]) for e in user_prof)
        if tri_stu and tri_prof:
            return 1.0, "[Graph Verifier: bidirectional hollow_triangle inheritance User<->Student & User<->Professor]", True
        if tri_stu or tri_prof:
            both_links = bool(user_stu and user_prof)
            frac = 0.85 if both_links else 0.7
            return frac, f"[Graph Verifier: hollow_triangle inheritance verified (stu_tri={tri_stu}, prof_tri={tri_prof})]", True
        if has_user and (user_stu or user_prof):
            return 0.5, "[Graph Verifier: User inheritance connected without hollow_triangle arrowhead]", True

    elif predicate_id == "P_4b_composition":
        dept_course = _edge_between({"department", "dept"}, {"course"})
        course_sec = _edge_between({"course"}, {"section"})
        dc_filled = any("filled_diamond" in (e["source_decoration"], e["target_decoration"]) for e in dept_course)
        cs_filled = any("filled_diamond" in (e["source_decoration"], e["target_decoration"]) for e in course_sec)
        if dc_filled and cs_filled:
            return 1.0, "[Graph Verifier: filled_diamond composition Department<->Course & Course<->Section]", True
        if dc_filled or cs_filled:
            return 0.7, f"[Graph Verifier: partial filled_diamond composition (Dept-Course={dc_filled}, Course-Sec={cs_filled})]", True

    elif predicate_id == "P_4b_assoc_classes":
        enroll_edges = _edge_between({"enrollment", "enroll"}, {"student", "section", "studying", "enrolls"})
        teach_edges = _edge_between({"sectionteaching", "assigned"}, {"professor", "section", "teaches", "teaching"})
        has_enroll_node = any(fuzzy_entity_match(n, {"enrollment", "enroll"}) for n in nodes)
        has_teach_node = any(fuzzy_entity_match(n, {"sectionteaching", "assigned"}) for n in nodes)
        dash_enroll = any(e["line_style"] == "dashed" for e in enroll_edges) or (
            has_enroll_node and any(e["line_style"] == "dashed" and fuzzy_entity_match(e["target"], {"enrollment", "enroll"}) or e["line_style"] == "dashed" and fuzzy_entity_match(e["source"], {"enrollment", "enroll"}) for e in edges)
        )
        dash_teach = any(e["line_style"] == "dashed" for e in teach_edges) or (
            has_teach_node and any(e["line_style"] == "dashed" and fuzzy_entity_match(e["target"], {"sectionteaching", "assigned"}) or e["line_style"] == "dashed" and fuzzy_entity_match(e["source"], {"sectionteaching", "assigned"}) for e in edges)
        )
        if dash_enroll and dash_teach:
            return 1.0, "[Graph Verifier: dashed association classes Enrollment & SectionTeaching/Assigned]", True
        if dash_enroll or dash_teach:
            return 0.65, f"[Graph Verifier: 1 dashed association class verified (enroll={dash_enroll}, teach={dash_teach})]", True

    return None


def classify_coffee_scenarios_2d(student_text: str) -> Dict[str, Any]:
    """
    Deterministic code checker for Q2d part (ii) coffee machine scenarios (a..f):
      Key: a=signal, b=change, c=signal, d=time, e=time, f=change
    Parses `[Structured List Answers]` JSON, labeled `a)..f)` lines, AND recovers
    a clipped leading `a` line when `b..f` appear right after an unlabeled event line.
    """
    key = {"a": "signal", "b": "change", "c": "signal", "d": "time", "e": "time", "f": "change"}
    found: Dict[str, str] = {}

    # 1. Check structured LIST_ANSWERS JSON block if extracted
    if "[Structured List Answers]" in (student_text or ""):
        raw_blk = student_text.split("[Structured List Answers]", 1)[1].split("[Drawn UML Diagrams]", 1)[0].strip()
        try:
            obj = json.loads(raw_blk)
            if isinstance(obj, dict):
                for k in ("a", "b", "c", "d", "e", "f"):
                    val = str(obj.get(k) or "").lower()
                    m_type = re.search(r"\b(signal|change|time)\b", val)
                    if m_type:
                        found[k] = m_type.group(1)
        except Exception:
            pass

    # 2. Parse inline labeled lines across transcript
    low = (student_text or "").lower()
    pattern = re.compile(r"(?:\(\s*|\b)([a-f])\s*[\)\.\:\-=]\s*(signal|change|time)(?:\s+event)?\b")
    for m in pattern.finditer(low):
        found.setdefault(m.group(1), m.group(2))

    # 3. Recover clipped margin label 'a)' if 'a' is missing while 'b'..'f' are present
    if "a" not in found and all(k in found for k in ("b", "c", "d", "e", "f")):
        lines = [ln.strip().lower() for ln in (student_text or "").splitlines() if ln.strip()]
        for idx, ln in enumerate(lines):
            if re.match(r"^(?:\(\s*)?b\s*[\)\.\:\-=]", ln) and idx > 0:
                prev_m = re.search(r"\b(signal|change|time)\s+event\b", lines[idx - 1])
                if prev_m:
                    found["a"] = prev_m.group(1)
                break

    ac_correct = sum(1 for k in ("a", "b", "c") if found.get(k) == key[k])
    df_correct = sum(1 for k in ("d", "e", "f") if found.get(k) == key[k])
    return {
        "parsed": found,
        "ac_found": sum(1 for k in ("a", "b", "c") if k in found),
        "ac_correct": ac_correct,
        "df_found": sum(1 for k in ("d", "e", "f") if k in found),
        "df_correct": df_correct,
    }
