# backend/app/services/pipeline_worker.py
"""
Backwards-compatible entry point delegating to the RevalAI v2 3-layer pipeline
in `backend.app.services.pipeline`.
"""

from backend.app.services.pipeline import (
    SUBMISSION_STATUS,
    get_submission_status,
    update_status,
    run_evaluation_pipeline,
)

__all__ = [
    "SUBMISSION_STATUS",
    "get_submission_status",
    "update_status",
    "run_evaluation_pipeline",
]
