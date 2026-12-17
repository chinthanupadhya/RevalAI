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
import asyncio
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
    SCRIPT_BUDGET_SOFT_CEILING_USD,
    MAX_USD_PER_RUN,
    MAX_USD_PER_DAY,
    MAX_CALLS_PER_QUESTION,
    MAX_RETRIES_PER_CALL,
    GPT4O_MINI_HIGH_TILE_TOKENS,
    GPT4O_MINI_LOW_TOKENS,
    GPT4O_HIGH_4TILE_TOKENS,
    GPT4O_LOW_TOKENS,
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
        self.soft_ceiling_usd = min(float(max_usd_per_script), float(SCRIPT_BUDGET_SOFT_CEILING_USD))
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
        self.script_tokens: Dict[str, Dict[str, int]] = {}
        self.downgraded_calls: Dict[str, int] = {}
        self.question_calls: Dict[Tuple[str, str], int] = {}
        self.second_chance_crops: Dict[str, int] = {}
        # Reservations are made before an API request.  This prevents parallel
        # graders from all seeing the same remaining budget and collectively
        # overspending it.
        self._reserved_usd = 0.0
        self._reservations: Dict[str, Tuple[str, float]] = {}

    def recommended_image_detail(
        self,
        script_id: Optional[str] = None,
        is_diagram: bool = False,
        num_images: int = 1,
        model: str = "gpt-4o-mini",
    ) -> str:
        """
        Enforces the $0.14 soft safety ceiling under $0.15:
        If cumulative spend (+ reservations + estimated high-detail call) approaches or reaches
        the soft ceiling (`$0.14`), non-diagram pages automatically downgrade from `'high'` to `'low'`
        (~2,833 tokens/page on gpt-4o-mini instead of ~14,167 tokens/page).
        """
        eff_script = script_id or _ACTIVE_SCRIPT.get()
        is_mini = "mini" in (model or "").lower() or "nano" in (model or "").lower()
        # gpt-4o-mini: 14,167 tokens (2 tiles); gpt-4o: 85 + 170 * 4 = 765 tokens/page (up to 4 tiles @ 1024x1536)
        high_toks = (num_images * GPT4O_MINI_HIGH_TILE_TOKENS) if is_mini else (num_images * GPT4O_HIGH_4TILE_TOKENS)
        est_high_usd = compute_cost_usd(model, high_toks + 600, 750)
        soft_cap = min(float(self.max_usd_per_script), float(self.soft_ceiling_usd))
        with self._lock:
            spent = self.script_usd.get(eff_script, 0.0) + self._reserved_usd
            # If already near soft ceiling (e.g. >= $0.10 or would cross soft_cap) and page is non-diagram, downgrade
            if not is_diagram and (spent + est_high_usd > soft_cap or spent >= soft_cap * 0.85):
                self.downgraded_calls[eff_script] = self.downgraded_calls.get(eff_script, 0) + 1
                return "low"
            return "high"

    def get_script_cost_summary(self, script_id: Optional[str] = None) -> Dict[str, Any]:
        eff_script = script_id or _ACTIVE_SCRIPT.get()
        with self._lock:
            tok = dict(self.script_tokens.get(eff_script, {"prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": 0}))
            spent = round(float(self.script_usd.get(eff_script, 0.0)), 6)
            downgrades = int(self.downgraded_calls.get(eff_script, 0))
        return {
            "script_id": eff_script,
            "prompt_tokens": tok.get("prompt_tokens", 0),
            "completion_tokens": tok.get("completion_tokens", 0),
            "total_tokens": tok.get("prompt_tokens", 0) + tok.get("completion_tokens", 0),
            "cached_tokens": tok.get("cached_tokens", 0),
            "cost_usd": spent,
            "soft_ceiling_usd": round(min(float(self.max_usd_per_script), float(self.soft_ceiling_usd)), 4),
            "hard_cap_usd": round(float(self.max_usd_per_script), 4),
            "downgraded_to_low_count": downgrades,
            "within_cap": spent <= float(self.max_usd_per_script) + 1e-9,
        }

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

    def reserve_estimated_call(self, script_id: str, question: str, estimate_usd: float) -> str:
        """Record a conservative pre-request reservation (advisory only).

        Reservations track in-flight estimated spend for observability, but they
        NEVER abort a call. Aborting on a *projected* peak (actual spend +
        concurrent reservations + this estimate) falsely kills papers whose
        actual cost is well within cap — e.g. a $0.097 paper was aborted at a
        $0.167 projected spike because parallel blind-read workers stacked their
        reservations. The hard stop is `check_budget`, which enforces caps on
        ACTUAL recorded spend before every API attempt; bounded overshoot from
        in-flight calls is at most ~concurrency x per-call cost.
        """
        estimate = max(0.0, float(estimate_usd))
        reservation_id = hashlib.sha256(
            f"{self.run_id}:{script_id}:{question}:{time.time_ns()}".encode()
        ).hexdigest()[:20]
        with self._lock:
            self._reserved_usd += estimate
            self._reservations[reservation_id] = (script_id, estimate)
        return reservation_id

    def release_reservation(self, reservation_id: Optional[str]) -> None:
        if not reservation_id:
            return
        with self._lock:
            held = self._reservations.pop(reservation_id, None)
            if held:
                self._reserved_usd = max(0.0, self._reserved_usd - held[1])

    def record_call(self, record: Dict[str, Any], reservation_id: Optional[str] = None) -> None:
        script_id = str(record["script"])
        question = str(record["question"])
        cost = float(record["cost_usd"])
        in_t = int(record.get("input_tokens", 0) or 0)
        out_t = int(record.get("output_tokens", 0) or 0)
        ca_t = int(record.get("cached_tokens", 0) or 0)
        with self._lock:
            held = self._reservations.pop(reservation_id, None) if reservation_id else None
            if held:
                self._reserved_usd = max(0.0, self._reserved_usd - held[1])
            self.run_usd += cost
            self.script_usd[script_id] = self.script_usd.get(script_id, 0.0) + cost
            st = self.script_tokens.setdefault(script_id, {"prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": 0})
            st["prompt_tokens"] += in_t
            st["completion_tokens"] += out_t
            st["cached_tokens"] += ca_t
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


def get_active_meter() -> Optional[RunMeter]:
    return _ACTIVE_CTX.get()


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


def _openai_tile_count(w: float, h: float) -> int:
    """OpenAI `detail='high'` tile count for an image of size (w, h).

    Matches the documented algorithm: (1) downscale only so the longest side
    fits within 2048 (never upscale), (2) downscale only so the shortest side
    is at most 768 (never upscale small images/crops), (3) count 512x512 tiles.
    """
    import math
    if max(w, h) > 2048:
        scale = 2048.0 / max(w, h)
        w, h = w * scale, h * scale
    if min(w, h) > 768:
        scale = 768.0 / min(w, h)
        w, h = w * scale, h * scale
    return max(1, math.ceil(w / 512.0)) * max(1, math.ceil(h / 512.0))


def _estimate_image_tokens(model: str, url: str, detail: str) -> int:
    """Token estimate for one image_url block.

    Uses exact OpenAI tile math from the decoded pixel dimensions when the
    payload is a decodable data:image URL; otherwise falls back to the
    calibrated per-image constants (safe bounds for the pipeline's bounded
    images). Never derives tokens from compressed JPEG byte size — gpt-4o and
    `detail='low'` are priced by fixed tile math, not file bytes.
    """
    is_mini = "mini" in (model or "").lower() or "nano" in (model or "").lower()
    if detail == "low":
        return GPT4O_MINI_LOW_TOKENS if is_mini else GPT4O_LOW_TOKENS

    fallback = GPT4O_MINI_HIGH_TILE_TOKENS if is_mini else GPT4O_HIGH_4TILE_TOKENS
    try:
        import base64
        import io
        if not str(url).startswith("data:image"):
            return fallback
        b64_part = str(url).split(",", 1)[1]
        from PIL import Image
        with Image.open(io.BytesIO(base64.b64decode(b64_part))) as im:
            w, h = im.size
        tiles = _openai_tile_count(w, h)
        if is_mini:
            # gpt-4o-mini applies the 33.33x patch multiplier to base + per-tile:
            # 2,833 (base) + 5,667 per tile; GPT4O_MINI_HIGH_TILE_TOKENS == 14,167
            # is the 2-tile (768x1024) value, so per-tile = (14,167-2,833)/2 = 5,667.
            per_tile = (GPT4O_MINI_HIGH_TILE_TOKENS - GPT4O_MINI_LOW_TOKENS) // 2
            return GPT4O_MINI_LOW_TOKENS + per_tile * tiles
        return GPT4O_LOW_TOKENS + 170 * tiles
    except Exception:
        # Invalid/mock payload (e.g. "AA=="): use the calibrated constant bound.
        return fallback


def _conservative_call_reservation_usd(model: str, messages: List[Dict[str, Any]], kwargs: Dict[str, Any]) -> float:
    """Reserve a safe pre-request upper bound calibrated to model and image detail.

    OpenAI prices vision by tile math (85 + 170*tiles on gpt-4o high; 85 for low),
    not by compressed JPEG byte size. This estimates exact tile counts from the
    actual image dimensions when decodable, else falls back to calibrated
    per-image constants. A large front-sheet crop (~1400x600) therefore costs
    only ~595-1,445 tokens instead of a byte-derived $0.22 false abort.
    """
    low_tok = 0
    high_tok = 0
    text_chars = 0
    for message in messages:
        content = message.get("content", "") if isinstance(message, dict) else ""
        if isinstance(content, str):
            text_chars += len(content)
        elif isinstance(content, list):
            for item in content:
                if not isinstance(item, dict):
                    continue
                if item.get("type") == "image_url":
                    img_obj = item.get("image_url") or {}
                    detail = str(img_obj.get("detail", "high") if isinstance(img_obj, dict) else "high").lower()
                    url = str((img_obj if isinstance(img_obj, dict) else {}).get("url", "") or "")
                    toks = _estimate_image_tokens(model, url, detail)
                    if detail == "low":
                        low_tok += toks
                    else:
                        high_tok += toks
                elif item.get("type") == "text":
                    text_chars += len(str(item.get("text", "")))
    img_tokens = low_tok + high_tok
    input_tokens = int(text_chars / 4.0) + img_tokens
    output_tokens = int(kwargs.get("max_tokens", 1000) or 1000)
    return round(compute_cost_usd(model, input_tokens, output_tokens) * 1.25, 6)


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

    reservation_id = meter.reserve_estimated_call(
        eff_script,
        eff_q,
        _conservative_call_reservation_usd(model, messages, kwargs),
    )

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        meter.release_reservation(reservation_id)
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
            }, reservation_id=reservation_id)
            reservation_id = None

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
            meter.release_reservation(reservation_id)
            raise
        except Exception as e:
            last_err = e
            if attempt + 1 < attempts:
                time.sleep(0.5 * (2 ** attempt))

    meter.release_reservation(reservation_id)
    raise last_err if last_err else RuntimeError("Unknown OpenAI completion error")


async def async_metered_chat_completion(**kwargs: Any) -> Any:
    """Async wrapper over metered_chat_completion preserving RunMeter/scope contextvars."""
    ctx = contextvars.copy_context()
    return await asyncio.to_thread(ctx.run, metered_chat_completion, **kwargs)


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


def format_usage_summary(summary: Dict[str, Any], meter: Optional[RunMeter] = None) -> str:
    t = summary["totals"]
    lines = [
        f"=== Cost & Token Summary: {t['calls']} calls | prompt_tokens={t['input_tokens']} (cached={t['cached_tokens']}) | completion_tokens={t['output_tokens']} | total_cost=${t['cost_usd']:.5f} ===",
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
    if meter is not None:
        downgrades = sum(meter.downgraded_calls.values())
        lines.append(f"Budget Guard: soft_ceiling=${meter.soft_ceiling_usd:.2f} | hard_cap=${meter.max_usd_per_script:.2f} | auto_downgrades_to_low={downgrades}")
    return "\n".join(lines)


class TokenBudgetManager(RunMeter):
    """
    Single-script Token & Cost Guard enforcing a $0.14 soft downgrade ceiling
    inside a hard $0.15 USD maximum cap ($0.15/1M prompt, $0.60/1M completion on gpt-4o-mini).
    """

    def __init__(
        self,
        run_id: str,
        runs_dir: Path = RUNS_DIR,
        hard_cap_usd: float = 0.15,
        soft_ceiling_usd: float = 0.14,
        **kwargs: Any,
    ):
        super().__init__(
            run_id=run_id,
            runs_dir=runs_dir,
            max_usd_per_script=min(float(hard_cap_usd), float(kwargs.pop("max_usd_per_script", hard_cap_usd))),
            **kwargs,
        )
        self.soft_ceiling_usd = min(float(self.max_usd_per_script), float(soft_ceiling_usd))

