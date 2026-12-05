# scripts/usage_summary.py
"""Prints per-stage, per-question, and per-script token & USD cost summary for a run."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.config import RUNS_DIR
from backend.app.services.llm_client import summarize_usage_jsonl, format_usage_summary


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 scripts/usage_summary.py <run_id>")
        sys.exit(1)
    run_id = sys.argv[1]
    usage_path = RUNS_DIR / run_id / "usage.jsonl"
    if not usage_path.exists():
        print(f"No usage.jsonl found at {usage_path}")
        sys.exit(1)
    print(format_usage_summary(summarize_usage_jsonl(usage_path)))


if __name__ == "__main__":
    main()
