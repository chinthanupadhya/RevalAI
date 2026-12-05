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
    "routing": os.environ.get("REVALAI_MODEL_ROUTING", "gpt-4o-mini"),
    "text_reader": os.environ.get("REVALAI_MODEL_TEXT_READER", "gpt-4o-mini"),
    "diagram_reader": os.environ.get("REVALAI_MODEL_DIAGRAM_READER", "gpt-4o-mini"),
    "judge": os.environ.get("REVALAI_MODEL_JUDGE", "gpt-4o-mini"),
    "second_look": os.environ.get("REVALAI_MODEL_SECOND_LOOK", "gpt-4o-mini"),
}

MAX_USD_PER_SCRIPT = float(os.environ.get("REVALAI_MAX_USD_PER_SCRIPT", "0.25"))
MAX_USD_PER_RUN = float(os.environ.get("REVALAI_MAX_USD_PER_RUN", "2.00"))
MAX_USD_PER_DAY = float(os.environ.get("REVALAI_MAX_USD_PER_DAY", "5.00"))
MAX_CALLS_PER_QUESTION = int(os.environ.get("REVALAI_MAX_CALLS_PER_QUESTION", "12"))
MAX_RETRIES_PER_CALL = int(os.environ.get("REVALAI_MAX_RETRIES_PER_CALL", "2"))
MAX_SECOND_LOOK_SHARE = float(os.environ.get("REVALAI_MAX_SECOND_LOOK_SHARE", "0.20"))
MAX_SECOND_CHANCE_CROPS_PER_SCRIPT = int(os.environ.get("REVALAI_MAX_SECOND_CHANCE_CROPS", "4"))

# Ablation & Phase flags
RED_INK_MASKING = os.environ.get("REVALAI_RED_INK_MASKING", "0") == "1"
BLIND_READER = os.environ.get("REVALAI_BLIND_READER", "1") == "1"
CODE_COMPUTED_MARKS = os.environ.get("REVALAI_CODE_COMPUTED_MARKS", "0") == "1"
