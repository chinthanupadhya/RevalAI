# backend/app/config.py
import os
from pathlib import Path
from dotenv import load_dotenv

# Load local environment variables (.env)
load_dotenv()

# Base Paths
BASE_DIR = Path(__file__).resolve().parent.parent.parent
STORAGE_DIR = BASE_DIR / "storage"
RUNS_DIR = BASE_DIR / "runs"
MODELS_DIR = BASE_DIR / "models"
CHECKPOINTS_DIR = MODELS_DIR / "checkpoints"
RUBRICS_DIR = Path(__file__).resolve().parent / "rubrics"

# Create directories if they do not exist
STORAGE_DIR.mkdir(parents=True, exist_ok=True)
RUNS_DIR.mkdir(parents=True, exist_ok=True)
CHECKPOINTS_DIR.mkdir(parents=True, exist_ok=True)
RUBRICS_DIR.mkdir(parents=True, exist_ok=True)

# TrOCR Model Settings
if (CHECKPOINTS_DIR / "config.json").exists():
    FINE_TUNED_CHECKPOINT = CHECKPOINTS_DIR
else:
    FINE_TUNED_CHECKPOINT = CHECKPOINTS_DIR / "finetuned_trocr_exam_model"

FALLBACK_BASE_MODEL = "microsoft/trocr-base-handwritten"

# Threshold Settings
MARK_GAP_THRESHOLD = 1.5           # Flag if |suggested_marks - original_marks| >= 1.5
OCR_CONFIDENCE_THRESHOLD = 0.70    # Flag if average token probability < 70%

# OCR / Evaluation Engine Mode:
# "cascade": Industry-Grade Neuro-Symbolic Cascade (Vision Scribe -> Local AST Compiler -> Blind Dual-Pass -> Arbitrator)
# "trocr": Local fine-tuned TrOCR model only
# "vlm": Single-pass VLM
OCR_ENGINE_MODE = os.environ.get("REVALAI_MODE", "cascade")

# Image retention: Set to False so UI can display uploaded scripts side-by-side with OCR transcript
AUTO_PURGE_IMAGES = False

# ---------------------------------------------------------------------------
# Phase 0 / 6: Model Pricing, Tiers, Hard Budget Caps & Ablation Flags
# ---------------------------------------------------------------------------
MODEL_PRICING_PER_1M = {
    "gpt-4o-mini": {"input": 0.15, "cached_input": 0.075, "output": 0.60},
    "gpt-4o": {"input": 2.50, "cached_input": 1.25, "output": 10.00},
    "gpt-4.1-mini": {"input": 0.40, "cached_input": 0.10, "output": 1.60},
    "gpt-4.1-nano": {"input": 0.10, "cached_input": 0.025, "output": 0.40},
}

MODEL_TIERS = {
    "frontsheet": os.environ.get("REVALAI_MODEL_FRONTSHEET", "gpt-4o"),
    "orientation": os.environ.get("REVALAI_MODEL_ORIENTATION", "gpt-4o-mini"),
    "routing": os.environ.get("REVALAI_MODEL_ROUTING", "gpt-4o"),
    "text_reader": os.environ.get("REVALAI_MODEL_TEXT_READER", "gpt-4o-mini"),
    "diagram_reader": os.environ.get("REVALAI_MODEL_DIAGRAM_READER", "gpt-4o"),
    "judge": os.environ.get("REVALAI_MODEL_JUDGE", "gpt-4o-mini"),
    "second_look": os.environ.get("REVALAI_MODEL_SECOND_LOOK", "gpt-4o"),
}

MAX_USD_PER_SCRIPT = float(os.environ.get("REVALAI_MAX_USD_PER_SCRIPT", "0.15"))
# A full OOM script legitimately needs front-sheet + routing + per-question blind
# read/judge. A misconfigured tiny cap would abort mid-run and zero many questions,
# so clamp the effective OOM cap to at least this floor unless the user explicitly
# opts out (0 disables the floor).
OOM_MIN_BUDGET_USD = float(os.environ.get("REVALAI_OOM_MIN_BUDGET_USD", "0.20"))
SCRIPT_BUDGET_SOFT_CEILING_USD = float(os.environ.get("REVALAI_BUDGET_SOFT_CEILING_USD", "0.14"))
MAX_USD_PER_RUN = float(os.environ.get("REVALAI_MAX_USD_PER_RUN", "2.00"))
MAX_USD_PER_DAY = float(os.environ.get("REVALAI_MAX_USD_PER_DAY", "5.00"))
# Cost cap ($0.20 per run / script) — enough headroom for a full paper on gpt-4o
# readers (~$0.15 typical) so later questions are not zeroed mid-paper.
AAM_MAX_USD_PER_SCRIPT = float(os.environ.get("REVALAI_AAM_MAX_USD_PER_SCRIPT", "0.20"))
AAM_MAX_USD_PER_RUN = float(os.environ.get("REVALAI_AAM_MAX_USD_PER_RUN", "0.20"))
# AAM performs many page-level checks.  Keep its default execution tier cheap;
# deployments can opt into a different model per stage through these variables.
AAM_MODEL_TIERS = {
    "orientation": os.environ.get("REVALAI_AAM_MODEL_ORIENTATION", "gpt-4o"),
    "routing": os.environ.get("REVALAI_AAM_MODEL_ROUTING", "gpt-4o"),
    "reader": os.environ.get("REVALAI_AAM_MODEL_READER", "gpt-4o"),
    "judge": os.environ.get("REVALAI_AAM_MODEL_JUDGE", "gpt-4o-mini"),
}
# Cost cap ($0.20 per script / $0.14 safety downgrade ceiling) — a full DEV paper
# on gpt-4o readers costs ~$0.15, so $0.20 lets it finish without zeroing later Qs.
DEV_MAX_USD_PER_SCRIPT = float(os.environ.get("REVALAI_DEV_MAX_USD_PER_SCRIPT", "0.20"))
DEV_MAX_USD_PER_RUN = float(os.environ.get("REVALAI_DEV_MAX_USD_PER_RUN", "0.20"))
DEV_MODEL_TIERS = {
    "orientation": os.environ.get("REVALAI_DEV_MODEL_ORIENTATION", "gpt-4o-mini"),
    "routing": os.environ.get("REVALAI_DEV_MODEL_ROUTING", "gpt-4o-mini"),
    "reader": os.environ.get("REVALAI_DEV_MODEL_READER", "gpt-4o"),
    "judge": os.environ.get("REVALAI_DEV_MODEL_JUDGE", "gpt-4o-mini"),
}
# DEV Stage 2 4-tile max resizing bounds on gpt-4o (85 + 170*4 = 765 tokens/page)
DEV_MAX_IMAGE_SHORT_SIDE = int(os.environ.get("REVALAI_DEV_MAX_IMAGE_SHORT_SIDE", "1024"))
DEV_MAX_IMAGE_LONG_SIDE = int(os.environ.get("REVALAI_DEV_MAX_IMAGE_LONG_SIDE", "1536"))
GPT4O_HIGH_4TILE_TOKENS = 85 + 170 * 4  # 765
GPT4O_LOW_TOKENS = 85
# Strict 2-tile max resizing bounds (OpenAI detail='high' stays <= 2 tiles / 14,167 tokens on gpt-4o-mini)
MAX_IMAGE_SHORT_SIDE = int(os.environ.get("REVALAI_MAX_IMAGE_SHORT_SIDE", "768"))
MAX_IMAGE_LONG_SIDE = int(os.environ.get("REVALAI_MAX_IMAGE_LONG_SIDE", "1024"))
GPT4O_MINI_HIGH_TILE_TOKENS = 14167
GPT4O_MINI_LOW_TOKENS = 2833
MAX_CALLS_PER_QUESTION = int(os.environ.get("REVALAI_MAX_CALLS_PER_QUESTION", "12"))
MAX_RETRIES_PER_CALL = int(os.environ.get("REVALAI_MAX_RETRIES_PER_CALL", "2"))
MAX_SECOND_LOOK_SHARE = float(os.environ.get("REVALAI_MAX_SECOND_LOOK_SHARE", "0.20"))
MAX_SECOND_CHANCE_CROPS_PER_SCRIPT = int(os.environ.get("REVALAI_MAX_SECOND_CHANCE_CROPS", "4"))

# Ablation & Phase flags
RED_INK_MASKING = os.environ.get("REVALAI_RED_INK_MASKING", "0") == "1"
BLIND_READER = os.environ.get("REVALAI_BLIND_READER", "1") == "1"
CODE_COMPUTED_MARKS = os.environ.get("REVALAI_CODE_COMPUTED_MARKS", "0") == "1"
