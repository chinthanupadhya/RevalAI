# backend/app/services/frontsheet/arithmetic_solver.py
"""
Layer 1B: Deterministic Arithmetic & Domain-Constraint Solver
==============================================================
Pure Python solver for the 6x5 CIE front-sheet marks grid (zero LLM calls).

Enforces:
  1. Leading-zero decimal fix (`0.6` -> `6.0` when row_total is an integer)
  2. Column-shift corrections:
     - `Q1`/`Q3`/`Q4` ONLY have `a, b` in OOM CIE-1:
       * if `a == 0, b == 0` and `(c > 0 or d > 0)` with non-zero `Q_total`,
         recover into `a` before clearing spillover columns `c, d`.
       * if `b == 0` and `c > 0` and `d == 0`, shift `c -> b` (Dhanyasri `4c -> 4b`).
  3. Domain caps FIRST (so oversized misreads like 19->10 or 8->3 don't block row solving)
  4. Row invariant: `sum(a, b, c, d) == Q_total`
  5. Single missed cell recovery using `Q_total` AND `grand_total`
  6. Flags genuine multi-cell conflicts (`needs_manual_review=True`).
"""

import re
from typing import Any, Dict, List, Optional, Tuple


FIVE_MARK_PARTS = {"1a", "1b", "2a", "2b"}
TEN_MARK_PARTS = {"2c", "2d", "3a", "3b", "4a", "4b"}
VALID_ACTIVE_PARTS = FIVE_MARK_PARTS | TEN_MARK_PARTS


def build_part_caps_from_rubric(rubric_data: Optional[Dict[str, Any]]) -> Optional[Dict[str, float]]:
    """Extracts per-question max_marks caps from any loaded rubric JSON."""
    if not rubric_data or not rubric_data.get("questions"):
        return None
    caps: Dict[str, float] = {}
    for q in rubric_data["questions"]:
        qno = str(q.get("question_no", "")).strip().lower()
        if qno:
            caps[qno] = float(q.get("max_marks", 10.0))
    return caps or None


def _max_cap(cell_key: str, part_max_caps: Optional[Dict[str, float]] = None) -> float:
    if part_max_caps:
        return float(part_max_caps.get(cell_key.lower(), 10.0))
    return 5.0 if cell_key in FIVE_MARK_PARTS else 10.0


def _row_total_key(marks: Dict[str, float], q_num: int) -> str:
    existing = next(
        (k for k in marks if re.match(rf"(?i)^q?{q_num}_?total$", k)),
        None,
    )
    return existing or f"Q{q_num}_total"


def solve_marks_grid(
    raw_marks: Dict[str, float],
    grand_total: Optional[float] = None,
    enforce_oom_layout: bool = True,
    part_max_caps: Optional[Dict[str, float]] = None,
) -> Tuple[Dict[str, float], float, bool, List[str]]:
    """
    Reconciles a raw extracted 6x5 marks grid using subject rubric caps.

    Returns:
      (reconciled_marks, final_total_teacher_marks, needs_manual_review, solver_notes)
    """
    from typing import Any
    active_parts = set(part_max_caps.keys()) if part_max_caps else VALID_ACTIVE_PARTS
    five_mark_set = {k for k, v in part_max_caps.items() if v <= 5.0} if part_max_caps else FIVE_MARK_PARTS
    marks = dict(raw_marks)
    notes: List[str] = []
    needs_review = False

    for q_num in range(1, 7):
        for s in ("a", "b", "c", "d"):
            marks.setdefault(f"{q_num}{s}", 0.0)
        marks.setdefault(_row_total_key(marks, q_num), 0.0)

    # Phase 0: Row-shift fix (Row 4 marks shifted up into Row 3: Q4_total>0, 4a/4b==0, 3a/3b>0)
    # In BMSCE CIE, Q3 and Q4 are mutually exclusive OR choices; if Q4_total is non-zero
    # while Q4 sub-parts are blank and Q3 has sub-marks, Row 4 shifted up into Row 3.
    q3_rt = float(marks.get(_row_total_key(marks, 3), 0.0))
    q4_rt = float(marks.get(_row_total_key(marks, 4), 0.0))
    q3_sub = sum(float(marks.get(f"3{s}", 0.0)) for s in ("a", "b", "c", "d"))
    q4_sub = sum(float(marks.get(f"4{s}", 0.0)) for s in ("a", "b", "c", "d"))
    if q4_rt > 0.0 and q3_sub > 0.0 and q4_sub == 0.0:
        notes.append("Fixed vertical row shift: moved Row 3 sub-marks -> Row 4 (Q4_total>0, 4a/4b empty)")
        for s in ("a", "b", "c", "d"):
            marks[f"4{s}"] = marks[f"3{s}"]
            marks[f"3{s}"] = 0.0
        marks[_row_total_key(marks, 3)] = 0.0

    # Phase 1: Per-row leading-zero decimal & column-shift normalization
    for q_num in range(1, 7):
        rt_key = _row_total_key(marks, q_num)
        row_total = float(marks.get(rt_key, 0.0))
        sub_keys = [f"{q_num}{s}" for s in ("a", "b", "c", "d")]

        # 1a. Fix leading-zero decimal ('06' -> 0.6 -> 6.0)
        for k in sub_keys:
            v = float(marks.get(k, 0.0))
            if 0.0 < v < 1.0 and abs(row_total - round(row_total)) < 0.01:
                candidate = round(v * 10.0, 1)
                others = sum(float(marks[ok]) for ok in sub_keys if ok != k)
                if abs((others + candidate) - row_total) < 0.01:
                    notes.append(f"Fixed leading-zero decimal {k}: {v} -> {candidate}")
                    marks[k] = candidate

        # 1b. Column-shift fixes for Q1, Q3, Q4 (only a, b exist in OOM CIE-1)
        if q_num in (1, 3, 4):
            a_v, b_v, c_v, d_v = (float(marks[f"{q_num}{s}"]) for s in ("a", "b", "c", "d"))
            # Fix 1-col right shift: b==0 and c>0 and d==0 -> c shifts to b
            if b_v == 0.0 and c_v > 0.0 and d_v == 0.0:
                notes.append(f"Fixed column shift {q_num}c ({c_v}) -> {q_num}b")
                marks[f"{q_num}b"] = c_v
                marks[f"{q_num}c"] = 0.0
                b_v, c_v = c_v, 0.0

            # If a==0 and b==0 and row_total>0 while spillover exists in c or d (Pranav 1d=1)
            if a_v == 0.0 and b_v == 0.0 and row_total > 0.0 and (c_v > 0.0 or d_v > 0.0):
                recovered = c_v if c_v > 0.0 else d_v
                if recovered <= _max_cap(f"{q_num}a", part_max_caps) and abs(recovered - row_total) < 0.01:
                    notes.append(f"Recovered shifted single cell -> {q_num}a={recovered}")
                    marks[f"{q_num}a"] = recovered

            if enforce_oom_layout:
                for extra in ("c", "d"):
                    ek = f"{q_num}{extra}"
                    if ek in active_parts:
                        continue
                    ev = float(marks.get(ek, 0.0))
                    if ev > 0.0:
                        notes.append(f"Cleared invalid column {ek} ({ev}) outside rubric layout")
                        marks[ek] = 0.0

        # 1c. Global/row domain cap FIRST on impossible cells (e.g., 19->10, 5M cell 8->3)
        #     so missing-cell recovery below can use the clean capped value!
        vals = {k: float(marks[k]) for k in sub_keys}
        row_sum = sum(vals.values())
        oversized = [k for k, v in vals.items() if v > _max_cap(k, part_max_caps)]
        if len(oversized) == 1 and row_total > 0 and abs(row_sum - row_total) > 0.01:
            bad_k = oversized[0]
            candidate = round(row_total - (row_sum - vals[bad_k]), 1)
            if 0.0 <= candidate <= _max_cap(bad_k, part_max_caps):
                notes.append(f"Solved {bad_k}: {vals[bad_k]} -> {candidate} from row total {row_total}")
                marks[bad_k] = candidate
                vals[bad_k] = candidate
                row_sum = sum(vals.values())
        for k in list(oversized):
            cap = _max_cap(k, part_max_caps)
            if float(marks[k]) > cap:
                bad_v = float(marks[k])
                if k in five_mark_set and abs(bad_v - 8.0) < 0.01:
                    corr = 3.0
                elif abs(bad_v - 19.0) < 0.01:
                    corr = 10.0
                else:
                    corr = cap
                notes.append(f"Domain-capped {k}: {bad_v} -> {corr} (cap {cap})")
                marks[k] = corr
                vals[k] = corr
                row_sum = sum(vals.values())

        # 1d. Single missed cell when row_total > row_sum (e.g., 2d missed, 1a missed, 4a/4b missed)
        missing = round(row_total - row_sum, 1)
        if row_total > 0 and 0.5 <= missing <= 10.0:
            q_totals_sum = sum(float(marks[_row_total_key(marks, qn)]) for qn in range(1, 7))
            grand_ok = grand_total is not None and abs(q_totals_sum - float(grand_total)) < 0.01
            empty_valid = [
                k for k in sub_keys
                if (not enforce_oom_layout or k in active_parts) and vals[k] == 0.0
            ]
            target_k: Optional[str] = None
            if len(empty_valid) == 1:
                target_k = empty_valid[0]
            elif f"{q_num}d" in empty_valid and (q_num == 2 and (vals["2a"] > 0 or missing > 5.0)):
                target_k = "2d"
            elif f"{q_num}a" in empty_valid and missing <= _max_cap(f"{q_num}a", part_max_caps):
                target_k = f"{q_num}a"
            elif empty_valid:
                target_k = next((k for k in reversed(empty_valid) if missing <= _max_cap(k, part_max_caps)), None)

            if target_k and missing <= _max_cap(target_k, part_max_caps) and (
                abs(missing - 9.0) < 0.01
                or grand_ok
                or len(empty_valid) == 1
                or (grand_total is not None and row_sum > 0 and missing <= _max_cap(target_k, part_max_caps))
            ):
                notes.append(f"Recovered missed mark in {target_k}: 0.0 -> {missing} (row total {row_total})")
                marks[target_k] = missing
                vals[target_k] = missing
            elif not empty_valid and abs(missing - 1.0) < 0.01 and (grand_ok or (grand_total is not None and abs(q_totals_sum - float(grand_total)) == 10.0)):
                # Reconcile cursive digit '3' misread as '2' (e.g. 1a=2, 1b=2, Q1_total=5)
                two_cells = [k for k in sub_keys if k in active_parts and abs(vals[k] - 2.0) < 0.01 and 3.0 <= _max_cap(k, part_max_caps)]
                if two_cells:
                    ck = two_cells[0]
                    notes.append(f"Reconciled cursive 2->3 on {ck} using authoritative {rt_key}={row_total}")
                    marks[ck] = 3.0
                    vals[ck] = 3.0

    # Phase 2: Global Domain Cap across all active sub-parts (safety pass if any remain)
    sub_part_re = re.compile(r"^[1-6][a-d]$")
    oversized_all = [
        (k, float(v)) for k, v in marks.items()
        if sub_part_re.match(k) and float(v) > _max_cap(k, part_max_caps)
    ]
    if oversized_all:
        sub_sum_all = sum(float(v) for k, v in marks.items() if sub_part_re.match(k))
        for bad_k, bad_v in oversized_all:
            cap = _max_cap(bad_k, part_max_caps)
            corrected: Optional[float] = None
            if grand_total and grand_total > 0 and len(oversized_all) == 1:
                excess = sub_sum_all - float(grand_total)
                candidate = round(bad_v - excess, 1)
                if 0.0 <= candidate <= cap:
                    corrected = candidate
            if corrected is None:
                if bad_k in five_mark_set and abs(bad_v - 8.0) < 0.01:
                    corrected = 3.0  # Handwritten '03' misread as '08'
                elif abs(bad_v - 19.0) < 0.01:
                    corrected = 10.0  # Handwritten '10' over grid line misread as '19'
                else:
                    corrected = cap
                    needs_review = True
            notes.append(f"Domain-capped {bad_k}: {bad_v} -> {corrected} (cap {cap})")
            marks[bad_k] = corrected
            qn = int(bad_k[0])
            rt_key = _row_total_key(marks, qn)
            marks[rt_key] = sum(float(marks.get(f"{qn}{s}", 0.0)) for s in ("a", "b", "c", "d"))

    # Phase 3: Cross-row grand_total reconciliation (if 1 row total was missed/truncated)
    reconciled_sub_sum = round(
        sum(float(marks.get(f"{q}{s}", 0.0)) for q in range(1, 7) for s in ("a", "b", "c", "d")),
        1,
    )
    if grand_total is not None and 0.5 <= (float(grand_total) - reconciled_sub_sum) <= 10.0:
        gt_deficit = round(float(grand_total) - reconciled_sub_sum, 1)
        # Check if Q2_total was missed/under-read while Q2 has an empty 10M cell
        if enforce_oom_layout and "2d" in active_parts and float(marks.get("2d", 0.0)) == 0.0 and float(marks.get("2c", 0.0)) == 0.0 and gt_deficit <= 10.0:
            q2_sum = float(marks["2a"]) + float(marks["2b"])
            q2_rt = float(marks.get(_row_total_key(marks, 2), 0.0))
            if q2_sum > 0 and (q2_rt in (q2_sum, q2_sum + gt_deficit) or q2_rt < q2_sum + gt_deficit):
                notes.append(f"Recovered 2d=0.0 -> {gt_deficit} from grand_total={grand_total}")
                marks["2d"] = gt_deficit
                marks[_row_total_key(marks, 2)] = round(q2_sum + gt_deficit, 1)
                reconciled_sub_sum = round(float(grand_total), 1)
        elif enforce_oom_layout and "4a" in active_parts and float(marks.get("4a", 0.0)) == 0.0 and float(marks.get("4b", 0.0)) > 0.0 and gt_deficit <= 10.0:
            notes.append(f"Recovered 4a=0.0 -> {gt_deficit} from grand_total={grand_total}")
            marks["4a"] = gt_deficit
            marks[_row_total_key(marks, 4)] = round(gt_deficit + float(marks["4b"]), 1)
            reconciled_sub_sum = round(float(grand_total), 1)

    # Phase 4: Final row-total sync and integrity check
    mismatched_rows = 0
    for q_num in range(1, 7):
        rt_key = _row_total_key(marks, q_num)
        r_sum = round(sum(float(marks.get(f"{q_num}{s}", 0.0)) for s in ("a", "b", "c", "d")), 1)
        r_tot = round(float(marks.get(rt_key, 0.0)), 1)
        if abs(r_sum - r_tot) > 0.01:
            other_rt_sum = sum(
                float(marks.get(_row_total_key(marks, q), 0.0)) for q in range(1, 7) if q != q_num
            )
            if grand_total in (None, 0.0) and r_tot == 0.0 and r_sum > 0.0:
                # Teacher left rightmost TOTAL cell & grand_total blank -> calculate row total cleanly
                notes.append(f"Calculated blank {rt_key} = {r_sum}")
                marks[rt_key] = r_sum
            elif grand_total is not None and abs((other_rt_sum + r_sum) - float(grand_total)) < 0.01:
                notes.append(f"Synced {rt_key}: {r_tot} -> {r_sum}")
                marks[rt_key] = r_sum
            else:
                mismatched_rows += 1
                notes.append(f"Row Q{q_num} mismatch: sub_sum={r_sum} vs {rt_key}={r_tot}")

    reconciled_sub_sum = round(
        sum(float(marks.get(f"{q}{s}", 0.0)) for q in range(1, 7) for s in ("a", "b", "c", "d")),
        1,
    )
    q_totals_sum = round(sum(float(marks.get(_row_total_key(marks, q), 0.0)) for q in range(1, 7)), 1)

    if grand_total is not None and float(grand_total) > 0:
        # The examiner's written "Total Mark Obtained" box (and TOTAL column) is
        # GROUND TRUTH for the total. Sub-cell sums are only the breakdown; a
        # mismatch (an "extra"/circled cell, or a misread sub-cell) must NOT drag
        # the total away from the written value. (Fixes the 44 -> 38 downgrade.)
        final_total = round(float(grand_total), 1)
        if abs(final_total - reconciled_sub_sum) > 0.01:
            notes.append(
                f"Total anchored to written grand_total={final_total} (sub-cell sum={reconciled_sub_sum}); "
                "breakdown may contain an extra/circled or misread cell"
            )
            needs_review = True
    elif grand_total is not None and abs(float(grand_total) - reconciled_sub_sum) < 0.01:
        final_total = reconciled_sub_sum
    elif grand_total is not None and abs(float(grand_total) - q_totals_sum) < 0.01:
        final_total = q_totals_sum
    elif abs(reconciled_sub_sum - q_totals_sum) < 0.01 and reconciled_sub_sum > 0:
        final_total = reconciled_sub_sum
    else:
        final_total = reconciled_sub_sum if reconciled_sub_sum > 0 else float(grand_total or 0.0)
        if mismatched_rows >= 2:
            needs_review = True

    marks["grand_total"] = final_total
    return marks, final_total, needs_review, notes
