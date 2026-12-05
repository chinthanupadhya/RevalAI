# backend/app/services/routing/__init__.py
from backend.app.services.routing.fingerprinter import (
    fingerprint_single_page,
    fingerprint_answer_pages,
)
from backend.app.services.routing.keyword_router import (
    TOPIC_RULES,
    resolve_block_question,
    route_fingerprints_to_questions,
)

__all__ = [
    "fingerprint_single_page",
    "fingerprint_answer_pages",
    "TOPIC_RULES",
    "resolve_block_question",
    "route_fingerprints_to_questions",
]
