# scripts/eval.py
"""
RevalAI Evaluation Harness (Phase 0 & Phase 8)
===============================================
Evaluates a run directory (`runs/<run_id>`) against teacher marks (embedded in
result.json or optional teacher_marks.json) and optional item-level adjudication
CSV (`script,question,item_id,label,comment`).

Enforces holdout split protection via `splits.json`: refuses to evaluate or
print holdout scripts unless `--final` is explicitly supplied.
"""

import csv
import sys
import json
import argparse
from pathlib import Path
from typing import Dict, Any, List, Optional

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.services.llm_client import summarize_usage_jsonl


def _cohens_kappa(pairs: List[tuple]) -> Optional[float]:
    if not pairs:
        return None
    labels = sorted({a for a, _ in pairs} | {b for _, b in pairs})
    n = len(pairs)
    po = sum(1 for a, b in pairs if a == b) / n
    pe = sum(
        (sum(1 for a, _ in pairs if a == lbl) / n)
        * (sum(1 for _, b in pairs if b == lbl) / n)
        for lbl in labels
    )
    if abs(1.0 - pe) < 1e-9:
        return 1.0 if abs(po - 1.0) < 1e-9 else 0.0
    return round((po - pe) / (1.0 - pe), 3)


def _load_adjudication(adj_path: Path) -> Dict[tuple, str]:
    out: Dict[tuple, str] = {}
    with open(adj_path, "r", newline="") as f:
        for row in csv.DictReader(f):
            key = (row["script"].strip(), row["question"].strip(), row["item_id"].strip())
            out[key] = row["label"].strip().lower()
    return out


def _item_pred_label(pred: Dict[str, Any]) -> str:
    if pred.get("meets"):
        return str(pred["meets"]).lower()
    frac = float(pred.get("score_fraction", 1.0 if pred.get("passed") else 0.0))
    if frac >= 0.85 or pred.get("passed"):
        return "yes"
    if frac > 0.0:
        return "partial"
    return "no"


def evaluate_run(
    run_dir: Path,
    splits_path: Path,
    final: bool = False,
    adjudication_path: Optional[Path] = None,
) -> int:
    if not run_dir.exists():
        print(f"Run directory not found: {run_dir}")
        return 1

    splits = json.loads(splits_path.read_text()) if splits_path.exists() else {"dev": [], "holdout": []}
    dev_set = set(splits.get("dev", []))
    holdout_set = set(splits.get("holdout", []))

    script_dirs = sorted([
        d for d in run_dir.iterdir()
        if d.is_dir() and (d / "result.json").exists()
    ])
    if not script_dirs:
        print(f"No script result.json files found in {run_dir}")
        return 1

    # Holdout lock check
    present_holdout = [d.name for d in script_dirs if d.name in holdout_set]
    if present_holdout and not final:
        print(f"[HOLDOUT LOCK] Filtering out holdout script(s) {present_holdout}. Pass --final to evaluate holdout.")

    eval_dirs = [
        d for d in script_dirs
        if (final or d.name not in holdout_set) and (not dev_set or d.name in dev_set or d.name in holdout_set)
    ]

    if not eval_dirs:
        print("No eligible scripts to evaluate.")
        return 1

    adj_map = _load_adjudication(adjudication_path) if adjudication_path and adjudication_path.exists() else {}
    adj_pairs: List[tuple] = []

    signed_gaps: List[float] = []
    abs_gaps: List[float] = []
    flag_counts: Dict[str, int] = {}

    print(f"=== Eval Report: {run_dir.name} ({'FINAL incl. holdout' if final else 'DEV ONLY'}) ===")
    for sd in eval_dirs:
        res = json.loads((sd / "result.json").read_text())
        split_tag = "HOLDOUT" if sd.name in holdout_set else "dev"
        print(f"\n[{split_tag}] {sd.name} ({res.get('student_name', '?')}) | Teacher={res.get('original_total')} | AI={res.get('suggested_total')} | Flags={res.get('recheck_recommended_count')}")
        for q in res.get("questions", []):
            qno = str(q["question_no"])
            orig = float(q.get("original_marks", 0.0))
            ai = float(q.get("suggested_marks", 0.0))
            sg = round(ai - orig, 2)
            ag = round(abs(ai - orig), 2)
            signed_gaps.append(sg)
            abs_gaps.append(ag)
            flg = str(q.get("flag", "unknown"))
            flag_counts[flg] = flag_counts.get(flg, 0) + 1
            print(f"  Q{qno:<3}: teacher={orig:>4.1f} | ai={ai:>4.1f}/{q.get('max_marks')} | gap={sg:+5.1f} (abs {ag:4.1f}) | flag={flg}")

            for item in q.get("atomic_breakdown") or []:
                iid = str(item.get("predicate_id") or item.get("item_id") or "")
                if (sd.name, qno, iid) in adj_map:
                    adj_pairs.append((_item_pred_label(item), adj_map[(sd.name, qno, iid)]))

    n_q = len(abs_gaps)
    mae = round(sum(abs_gaps) / n_q, 2) if n_q else 0.0
    bias = round(sum(signed_gaps) / n_q, 2) if n_q else 0.0

    usage = summarize_usage_jsonl(run_dir / "usage.jsonl")
    t = usage["totals"]
    cost_per_script = round(t["cost_usd"] / len(eval_dirs), 5) if eval_dirs else 0.0

    print("\n=== Summary Metrics ===")
    print(f"Scripts evaluated : {len(eval_dirs)} | Questions: {n_q}")
    print(f"Per-question MAE  : {mae:.2f} marks | Signed bias (AI-Teacher): {bias:+.2f}")
    print(f"Flags             : {flag_counts}")
    if adj_pairs:
        agree = sum(1 for a, b in adj_pairs if a == b) / len(adj_pairs)
        print(f"Adjudicator agree : {agree:.1%} ({len(adj_pairs)} items) | Cohen's kappa: {_cohens_kappa(adj_pairs)}")
    print(f"Run cost          : ${t['cost_usd']:.5f} (${cost_per_script:.5f}/script across {t['calls']} calls)")
    return 0


def main():
    parser = argparse.ArgumentParser(description="Evaluate a RevalAI run directory.")
    parser.add_argument("--run-dir", required=True, help="Path to runs/<run_id>")
    parser.add_argument("--splits", default=str(ROOT / "splits.json"), help="Path to splits.json")
    parser.add_argument("--adjudication", default=None, help="Optional CSV of adjudicated item labels")
    parser.add_argument("--final", action="store_true", help="Allow evaluating holdout split")
    args = parser.parse_args()
    sys.exit(evaluate_run(
        Path(args.run_dir),
        Path(args.splits),
        final=args.final,
        adjudication_path=Path(args.adjudication) if args.adjudication else None,
    ))


if __name__ == "__main__":
    main()
