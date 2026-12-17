# scripts/run_oom_run.py
"""
Batch Metered OOM Runner with Dry-Run Projection & Artifact Archival
=====================================================================
Runs OOM scripts from `splits.json` (or `--scripts`), logs every model call
to `runs/<run_id>/usage.jsonl`, archives `result.json` + `transcript.txt` per
script into `runs/<run_id>/<script_id>/`, and prints stage/question cost summary.
"""

import sys
import json
import shutil
import argparse
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.config import STORAGE_DIR, RUNS_DIR, MAX_USD_PER_RUN, MODEL_TIERS
from backend.app.services.llm_client import (
    RunMeter,
    BudgetExceededError,
    summarize_usage_jsonl,
    format_usage_summary,
)
from backend.app.services.pipeline import run_evaluation_pipeline


def main():
    parser = argparse.ArgumentParser(description="Run RevalAI OOM evaluation batch with cost metering.")
    parser.add_argument("--run-id", required=True, help="Run name under runs/<run_id>")
    parser.add_argument("--scripts", nargs="*", default=None, help="Specific script IDs (defaults to splits.json)")
    parser.add_argument("--include-holdout", action="store_true", help="Include holdout scripts in run")
    parser.add_argument("--dry-run", action="store_true", help="Project token & USD cost without calling API")
    parser.add_argument("--force", action="store_true", help="Bypass projected cost ceiling check")
    parser.add_argument("--clear-cache", action="store_true", help="Clear v2_cache.json before run for cold baseline")
    parser.add_argument("--record-dir", default=None, help="Record raw OpenAI responses for offline replay tests")
    parser.add_argument("--replay-dir", default=None, help="Replay OpenAI responses without hitting live API")
    args = parser.parse_args()

    splits_file = ROOT / "splits.json"
    if args.scripts:
        script_ids = args.scripts
    elif splits_file.exists():
        sp = json.loads(splits_file.read_text())
        script_ids = list(sp.get("dev", []))
        if args.include_holdout:
            script_ids.extend(sp.get("holdout", []))
    else:
        script_ids = ["sub_verify_navya", "sub_verify_dhanyasri", "sub_verify_sreekar", "sub_verify_pranav", "sub_verify_namit"]

    # Always run dry-run projection first (Cost Rule #3)
    projected_total = 0.0
    print(f"=== Dry-Run Cost Projection ({len(script_ids)} scripts) ===")
    for sid in script_ids:
        est = run_evaluation_pipeline(sid, dry_run=True, force=args.force)
        if est:
            projected_total += est["projected_usd"]
            print(
                f"  {sid:<22} pages={est['pages']:>2} (landscape={est['landscape_pages']}) "
                f"calls~{est['projected_calls']:>2} | projected=${est['projected_usd']:.5f}"
            )
    print(f"Projected Run Total: ${projected_total:.5f} (Cap: ${MAX_USD_PER_RUN:.2f})")

    if projected_total > MAX_USD_PER_RUN and not args.force:
        print(f"ABORTED: Projected run cost ${projected_total:.5f} exceeds cap ${MAX_USD_PER_RUN:.2f}. Pass --force to override.")
        sys.exit(2)

    if args.dry_run:
        return

    run_dir = RUNS_DIR / args.run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    meter = RunMeter(
        run_id=args.run_id,
        replay_dir=Path(args.replay_dir) if args.replay_dir else None,
        record_dir=Path(args.record_dir) if args.record_dir else None,
    )

    meta = {
        "run_id": args.run_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "git_commit": "untracked",
        "scripts": script_ids,
        "model_tiers": MODEL_TIERS,
    }
    (run_dir / "run_meta.json").write_text(json.dumps(meta, indent=2))

    for sid in script_ids:
        sub_dir = STORAGE_DIR / sid
        if args.clear_cache:
            (sub_dir / "v2_cache.json").unlink(missing_ok=True)
        try:
            out = run_evaluation_pipeline(sid, run_id=args.run_id, meter=meter, force=args.force)
            print(f"[Run {args.run_id}] Completed {sid}: {out}")
        except BudgetExceededError as be:
            # Skip only this script (genuine cap breach on an expensive paper) and
            # keep evaluating the remaining sheets instead of aborting the batch.
            print(f"[Run {args.run_id}] BUDGET STOPPED at {sid}: {be} (continuing with remaining scripts)")
            continue

        # Archive result.json and transcript.txt into runs/<run_id>/<script_id>/
        arch_dir = run_dir / sid
        arch_dir.mkdir(parents=True, exist_ok=True)
        for fname in ("result.json", "transcript.txt", "status.json"):
            src = sub_dir / fname
            if src.exists():
                shutil.copy2(src, arch_dir / fname)

    print("\n" + format_usage_summary(summarize_usage_jsonl(meter.usage_path)))


if __name__ == "__main__":
    main()
