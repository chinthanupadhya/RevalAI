# backend/app/services/llm_client.py
"""
Metered LLM Client, Usage Logger, Budget Guard & Dry-Run Estimator
==================================================================
Centralizes all OpenAI Vision/Text calls so every single call:
  - Enforces max_usd_per_script, max_usd_per_run, max_usd_per_day, and max_calls_per_question
  - Retries at most MAX_RETRIES_PER_CALL times with backoff
  - Logs tokens (input, cached, output), latency_ms, and USD cost to runs/<run_id>/usage.jsonl
  - Supports deterministic record/replay for zero-cost offline tests
"""

import os
import json
import time
import hashlib
import threading
import contextvars
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.app.config import (
    RUNS_DIR,
    MODEL_PRICING_PER_1M,
    MAX_USD_PER_SCRIPT,
    MAX_USD_PER_RUN,
    MAX_USD_PER_DAY,
    MAX_CALLS_PER_QUESTION,
    MAX_RETRIES_PER_CALL,
)


class BudgetExceededError(RuntimeError):
    """Raised when a per-script, per-run, per-day, or per-question cap is reached."""


_WRITE_LOCK = threading.Lock()
_ACTIVE_CTX: contextvars.ContextVar[Optional["RunMeter"]] = contextvars.ContextVar(
    "revalai_run_meter", default=None
)
_ACTIVE_SCRIPT: contextvars.ContextVar[str] = contextvars.ContextVar("revalai_script_id", default="unknown")
_ACTIVE_STAGE: contextvars.ContextVar[str] = contextvars.ContextVar("revalai_stage", default="unknown")
_ACTIVE_QUESTION: contextvars.ContextVar[str] = contextvars.ContextVar("revalai_question", default="-")


def compute_cost_usd(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int = 0,
) -> float:
    """Calculates USD spend from `MODEL_PRICING_PER_1M`."""
    pricing = MODEL_PRICING_PER_1M.get(model) or MODEL_PRICING_PER_1M["gpt-4o-mini"]
    non_cached = max(0, input_tokens - cached_tokens)
    cost = (
        (non_cached * pricing["input"])
        + (cached_tokens * pricing.get("cached_input", pricing["input"]))
        + (output_tokens * pricing["output"])
    ) / 1_000_000.0
    return round(cost, 8)


def _today_utc_prefix() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def get_daily_spend_usd(runs_dir: Path = RUNS_DIR) -> float:
    """Sums today's UTC USD spend across all `runs/*/usage.jsonl` logs."""
    if not runs_dir.exists():
        return 0.0
    today = _today_utc_prefix()
    total = 0.0
    for usage_file in runs_dir.glob("*/usage.jsonl"):
        try:
            with open(usage_file, "r") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    rec = json.loads(line)
                    if str(rec.get("timestamp", "")).startswith(today):
                        total += float(rec.get("cost_usd", 0.0))
        except Exception:
            continue
    return round(total, 6)


class RunMeter:
    """Tracks calls & USD spend for a single script or multi-script evaluation run."""

    def __init__(
        self,
        run_id: str,
        runs_dir: Path = RUNS_DIR,
        max_usd_per_script: float = MAX_USD_PER_SCRIPT,
        max_usd_per_run: float = MAX_USD_PER_RUN,
        max_usd_per_day: float = MAX_USD_PER_DAY,
        max_calls_per_question: int = MAX_CALLS_PER_QUESTION,
        replay_dir: Optional[Path] = None,
        record_dir: Optional[Path] = None,
    ):
        self.run_id = run_id
        self.run_dir = runs_dir / run_id
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.usage_path = self.run_dir / "usage.jsonl"

        self.max_usd_per_script = max_usd_per_script
        self.max_usd_per_run = max_usd_per_run
        self.max_usd_per_day = max_usd_per_day
        self.max_calls_per_question = max_calls_per_question

        self.replay_dir = replay_dir
        self.record_dir = record_dir
        if self.record_dir:
            self.record_dir.mkdir(parents=True, exist_ok=True)

        self._lock = threading.Lock()
        self.run_usd = 0.0
        self.base_daily_usd = get_daily_spend_usd(runs_dir)
        self.script_usd: Dict[str, float] = {}
        self.question_calls: Dict[Tuple[str, str], int] = {}
        self.second_chance_crops: Dict[str, int] = {}

    def reserve_second_chance_crop(self, script_id: str, max_crops: int) -> bool:
        with self._lock:
            used = self.second_chance_crops.get(script_id, 0)
            if used >= max_crops:
                return False
            self.second_chance_crops[script_id] = used + 1
            return True

    def check_budget(self, script_id: str, question: str) -> None:
        with self._lock:
            s_usd = self.script_usd.get(script_id, 0.0)
            if s_usd >= self.max_usd_per_script:
                raise BudgetExceededError(
                    f"Per-script USD cap reached for {script_id}: ${s_usd:.5f} >= ${self.max_usd_per_script:.5f}"
                )
            if self.run_usd >= self.max_usd_per_run:
                raise BudgetExceededError(
                    f"Per-run USD cap reached: ${self.run_usd:.5f} >= ${self.max_usd_per_run:.5f}"
                )
            if (self.base_daily_usd + self.run_usd) >= self.max_usd_per_day:
                raise BudgetExceededError(
                    f"Daily USD cap reached: ${self.base_daily_usd + self.run_usd:.5f} >= ${self.max_usd_per_day:.5f}"
                )
            if question and question != "-":
                qc = self.question_calls.get((script_id, question), 0)
                if qc >= self.max_calls_per_question:
                    raise BudgetExceededError(
                        f"Max model calls ({self.max_calls_per_question}) reached for {script_id} Q{question}"
                    )

    def record_call(self, record: Dict[str, Any]) -> None:
        script_id = str(record["script"])
        question = str(record["question"])
        cost = float(record["cost_usd"])
        with self._lock:
            self.run_usd += cost
            self.script_usd[script_id] = self.script_usd.get(script_id, 0.0) + cost
            if question and question != "-":
                key = (script_id, question)
                self.question_calls[key] = self.question_calls.get(key, 0) + 1

        line = json.dumps(record) + "\n"
        with _WRITE_LOCK:
            with open(self.usage_path, "a") as f:
                f.write(line)


def set_active_meter(meter: Optional[RunMeter]) -> contextvars.Token:
    return _ACTIVE_CTX.set(meter)


def reset_active_meter(token: contextvars.Token) -> None:
    _ACTIVE_CTX.reset(token)


def set_call_scope(script_id: Optional[str] = None, stage: Optional[str] = None, question: Optional[str] = None) -> Dict[str, contextvars.Token]:
    tokens: Dict[str, contextvars.Token] = {}
    if script_id is not None:
        tokens["script"] = _ACTIVE_SCRIPT.set(script_id)
    if stage is not None:
        tokens["stage"] = _ACTIVE_STAGE.set(stage)
    if question is not None:
        tokens["question"] = _ACTIVE_QUESTION.set(question)
    return tokens


def reset_call_scope(tokens: Dict[str, contextvars.Token]) -> None:
    if "script" in tokens:
        _ACTIVE_SCRIPT.reset(tokens["script"])
    if "stage" in tokens:
        _ACTIVE_STAGE.reset(tokens["stage"])
    if "question" in tokens:
        _ACTIVE_QUESTION.reset(tokens["question"])


def try_reserve_second_chance_crop(max_crops: int = 4) -> bool:
    """Thread-safe script-wide reservation for targeted second-chance crops."""
    meter = _ACTIVE_CTX.get()
    if meter is None:
        return True
    script_id = _ACTIVE_SCRIPT.get()
    return meter.reserve_second_chance_crop(script_id, max_crops)


def submit_with_context(pool: Any, fn: Any, *args: Any, **kwargs: Any) -> Any:
    """Submits a callable to a ThreadPoolExecutor preserving the caller's RunMeter/scope contextvars."""
    ctx = contextvars.copy_context()
    return pool.submit(ctx.run, fn, *args, **kwargs)


def map_with_context(pool: Any, fn: Any, iterable: Any) -> List[Any]:
    """Parallel map preserving caller's RunMeter/scope contextvars across worker threads."""
    futures = [submit_with_context(pool, fn, item) for item in iterable]
    return [f.result() for f in futures]


def _payload_hash(model: str, messages: List[Dict[str, Any]], kwargs: Dict[str, Any]) -> str:
    raw = json.dumps({"model": model, "messages": messages, "kwargs": kwargs}, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def metered_chat_completion(
    messages: List[Dict[str, Any]],
    model: str = "gpt-4o-mini",
    stage: Optional[str] = None,
    question: Optional[str] = None,
    script_id: Optional[str] = None,
    max_retries: int = MAX_RETRIES_PER_CALL,
    **kwargs: Any,
) -> Any:
    """
    Executes a bounded, metered OpenAI chat completion call.
    Returns an object compatible with `resp.choices[0].message.content` (even in replay mode).
    """
    eff_script = script_id or _ACTIVE_SCRIPT.get()
    eff_stage = stage or _ACTIVE_STAGE.get()
    eff_q = question or _ACTIVE_QUESTION.get()

    meter = _ACTIVE_CTX.get()
    auto_meter = False
    if meter is None:
        meter = RunMeter(run_id="live_single")
        auto_meter = True

    meter.check_budget(eff_script, eff_q)

    # Check replay directory (env var or meter)
    replay_root = meter.replay_dir or (
        Path(os.environ["REVALAI_REPLAY_DIR"]) if os.environ.get("REVALAI_REPLAY_DIR") else None
    )
    key = _payload_hash(model, messages, kwargs)

    if replay_root:
        replay_file = replay_root / f"{key}.json"
        if replay_file.exists():
            saved = json.loads(replay_file.read_text())
            rec = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "script": eff_script,
                "stage": eff_stage,
                "question": eff_q,
                "model": model,
                "input_tokens": 0,
                "output_tokens": 0,
                "cached_tokens": 0,
                "latency_ms": 1,
                "cost_usd": 0.0,
                "replay_hit": True,
            }
            meter.record_call(rec)
            return _SimpleResponse(saved["content"], saved.get("usage", {}))

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("OPENAI_API_KEY not set and no replay fixture matched.")

    from openai import OpenAI
    client = OpenAI(api_key=api_key, timeout=45.0, max_retries=0)

    last_err: Optional[Exception] = None
    attempts = max(1, min(max_retries + 1, 3))
    for attempt in range(attempts):
        meter.check_budget(eff_script, eff_q)
        t0 = time.perf_counter()
        try:
            resp = client.chat.completions.create(model=model, messages=messages, **kwargs)
            dt_ms = round((time.perf_counter() - t0) * 1000.0, 1)

            usage = getattr(resp, "usage", None)
            in_tok = int(getattr(usage, "prompt_tokens", 0) or 0)
            out_tok = int(getattr(usage, "completion_tokens", 0) or 0)
            details = getattr(usage, "prompt_tokens_details", None)
            cached_tok = int(getattr(details, "cached_tokens", 0) or 0) if details else 0
            cost = compute_cost_usd(model, in_tok, out_tok, cached_tok)

            meter.record_call({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "script": eff_script,
                "stage": eff_stage,
                "question": eff_q,
                "model": model,
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "cached_tokens": cached_tok,
                "latency_ms": dt_ms,
                "cost_usd": cost,
                "attempt": attempt + 1,
                "replay_hit": False,
            })

            record_root = meter.record_dir or (
                Path(os.environ["REVALAI_RECORD_DIR"]) if os.environ.get("REVALAI_RECORD_DIR") else None
            )
            if record_root:
                record_root.mkdir(parents=True, exist_ok=True)
                content = resp.choices[0].message.content if resp.choices else ""
                (record_root / f"{key}.json").write_text(json.dumps({
                    "content": content,
                    "usage": {"prompt_tokens": in_tok, "completion_tokens": out_tok, "cached_tokens": cached_tok},
                }))

            return resp
        except BudgetExceededError:
            raise
        except Exception as e:
            last_err = e
            if attempt + 1 < attempts:
                time.sleep(0.5 * (2 ** attempt))

    raise last_err if last_err else RuntimeError("Unknown OpenAI completion error")


class _SimpleMessage:
    def __init__(self, content: str):
        self.content = content


class _SimpleChoice:
    def __init__(self, content: str):
        self.message = _SimpleMessage(content)


class _SimpleResponse:
    def __init__(self, content: str, usage_dict: Dict[str, Any]):
        self.choices = [_SimpleChoice(content)]
        self.usage = type("U", (), {
            "prompt_tokens": usage_dict.get("prompt_tokens", 0),
            "completion_tokens": usage_dict.get("completion_tokens", 0),
            "prompt_tokens_details": type("D", (), {"cached_tokens": usage_dict.get("cached_tokens", 0)})(),
        })()


# ---------------------------------------------------------------------------
# Dry-run Cost Estimator & Usage Summary Printer
# ---------------------------------------------------------------------------

def estimate_script_cost(
    page_files: List[Path],
    expected_questions: int = 7,
    model: str = "gpt-4o-mini",
) -> Dict[str, Any]:
    """
    Projects tokens & USD cost for one script BEFORE spending:
      - Stage 0 orientation: landscape pages only (~85 img + 130 text tokens)
      - Layer 1 front sheet: 1 call (2 high-detail views ~2200 img + 450 text -> ~250 out)
      - Layer 2 fingerprinting: 1 call per answer page (~765 img + 220 text -> ~60 out)
      - Layer 3 Step A blind read: 1 high-detail call per question (~950 img + 280 text -> ~280 out)
      - Layer 3 Step B grading: ~1.4 text calls per question (~950 in -> ~260 out)
    """
    from PIL import Image

    landscape_pages = 0
    for pf in page_files[1:]:
        try:
            w, h = Image.open(pf).size
            if w > h:
                landscape_pages += 1
        except Exception:
            pass

    answer_count = max(0, len(page_files) - 1)
    est_in = (
        landscape_pages * 220
        + 2650  # frontsheet
        + answer_count * 985  # routing
        + expected_questions * 1230  # blind extract
        + int(expected_questions * 1.4) * 950  # judge passes
    )
    est_out = (
        landscape_pages * 15
        + 250
        + answer_count * 60
        + expected_questions * 280
        + int(expected_questions * 1.4) * 260
    )
    est_usd = compute_cost_usd(model, est_in, est_out, cached_tokens=0)
    return {
        "pages": len(page_files),
        "landscape_pages": landscape_pages,
        "questions": expected_questions,
        "projected_calls": landscape_pages + 1 + answer_count + expected_questions + int(expected_questions * 1.4),
        "projected_input_tokens": est_in,
        "projected_output_tokens": est_out,
        "projected_usd": est_usd,
    }


def summarize_usage_jsonl(usage_path: Path) -> Dict[str, Any]:
    """Aggregates usage.jsonl by script, stage, and question."""
    by_script: Dict[str, Dict[str, Any]] = {}
    by_stage: Dict[str, Dict[str, Any]] = {}
    by_question: Dict[str, Dict[str, Any]] = {}
    totals = {"calls": 0, "input_tokens": 0, "cached_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "latency_ms": 0.0}

    if not usage_path.exists():
        return {"totals": totals, "by_script": {}, "by_stage": {}, "by_question": {}}

    with open(usage_path, "r") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            sc = str(r.get("script", "unknown"))
            st = str(r.get("stage", "unknown"))
            qu = str(r.get("question", "-"))
            in_t = int(r.get("input_tokens", 0))
            ca_t = int(r.get("cached_tokens", 0))
            out_t = int(r.get("output_tokens", 0))
            cost = float(r.get("cost_usd", 0.0))
            lat = float(r.get("latency_ms", 0.0))

            totals["calls"] += 1
            totals["input_tokens"] += in_t
            totals["cached_tokens"] += ca_t
            totals["output_tokens"] += out_t
            totals["cost_usd"] += cost
            totals["latency_ms"] += lat

            for bucket, key in ((by_script, sc), (by_stage, st), (by_question, qu)):
                b = bucket.setdefault(key, {"calls": 0, "input_tokens": 0, "cached_tokens": 0, "output_tokens": 0, "cost_usd": 0.0})
                b["calls"] += 1
                b["input_tokens"] += in_t
                b["cached_tokens"] += ca_t
                b["output_tokens"] += out_t
                b["cost_usd"] += cost

    totals["cost_usd"] = round(totals["cost_usd"], 6)
    for bucket in (by_script, by_stage, by_question):
        for b in bucket.values():
            b["cost_usd"] = round(b["cost_usd"], 6)

    return {"totals": totals, "by_script": by_script, "by_stage": by_stage, "by_question": by_question}


def format_usage_summary(summary: Dict[str, Any]) -> str:
    t = summary["totals"]
    lines = [
        f"=== Usage Summary: {t['calls']} calls | in={t['input_tokens']} (cached={t['cached_tokens']}) | out={t['output_tokens']} | cost=${t['cost_usd']:.5f} ===",
        "By Stage:",
    ]
    for st, b in sorted(summary["by_stage"].items()):
        lines.append(f"  {st:<22} calls={b['calls']:>3} | in={b['input_tokens']:>6} | out={b['output_tokens']:>5} | ${b['cost_usd']:.5f}")
    lines.append("By Question:")
    for qu, b in sorted(summary["by_question"].items()):
        lines.append(f"  {qu:<22} calls={b['calls']:>3} | in={b['input_tokens']:>6} | out={b['output_tokens']:>5} | ${b['cost_usd']:.5f}")
    if summary.get("by_script"):
        lines.append("By Script:")
        for sc, b in sorted(summary["by_script"].items()):
            lines.append(f"  {sc:<22} calls={b['calls']:>3} | in={b['input_tokens']:>6} | out={b['output_tokens']:>5} | ${b['cost_usd']:.5f}")
    return "\n".join(lines)
