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

import re
from typing import Dict, List, Tuple, Set, Any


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
    "turnonlight()": "turnonlight",
    "turn off light": "turnofflight",
    "turnofflight()": "turnofflight",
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
) -> Tuple[float, str, bool]:
    """
    Applies deterministic synonym matching over the diagram's POSITIVE `observed_labels`.
    Returns `(updated_score_fraction, updated_evidence, was_boosted)`.
    """
    if not observed_labels and not return_bus_detected:
        return score_fraction, evidence, False

    canon_set = canonicalize_label_set(observed_labels)
    joined = " | ".join(canon_set)
    boosted = False

    def _has(target: str) -> bool:
        return target in canon_set or target in joined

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

    if predicate_id == "P_1a_assoc_def":
        if "dotted line" in low and ("association" in low or "class" in low):
            return (
                True,
                f"{evidence} [Synonym Verified: 'dotted line' normalized to dashed-line UML notation]",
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


def classify_coffee_scenarios_2d(student_text: str) -> Dict[str, Any]:
    """
    Deterministic code checker for Q2d part (ii) coffee machine scenarios (a..f):
      Key: a=signal, b=change, c=signal, d=time, e=time, f=change
    Returns counts and parsed map when scenario letters a..f are found.
    """
    key = {"a": "signal", "b": "change", "c": "signal", "d": "time", "e": "time", "f": "change"}
    low = (student_text or "").lower()
    found: Dict[str, str] = {}
    pattern = re.compile(r"(?:\(\s*|\b)([a-f])\s*[\)\.\:\-=]\s*(signal|change|time)(?:\s+event)?\b")
    for m in pattern.finditer(low):
        found[m.group(1)] = m.group(2)

    ac_correct = sum(1 for k in ("a", "b", "c") if found.get(k) == key[k])
    df_correct = sum(1 for k in ("d", "e", "f") if found.get(k) == key[k])
    return {
        "parsed": found,
        "ac_found": sum(1 for k in ("a", "b", "c") if k in found),
        "ac_correct": ac_correct,
        "df_found": sum(1 for k in ("d", "e", "f") if k in found),
        "df_correct": df_correct,
    }
