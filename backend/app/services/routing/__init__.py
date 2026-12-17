# backend/app/services/routing/__init__.py
from backend.app.services.routing.fingerprinter import (
    fingerprint_single_page,
    fingerprint_answer_pages,
)
from backend.app.services.routing.keyword_router import (
    QuestionBundle,
    TOPIC_RULES,
    resolve_block_question,
    route_fingerprints_to_questions,
)

from backend.app.services.routing.global_mapper import map_booklet_pages

__all__ = [
    "map_booklet_pages",
    "fingerprint_single_page",
    "fingerprint_answer_pages",
    "QuestionBundle",
    "TOPIC_RULES",
    "resolve_block_question",
    "route_fingerprints_to_questions",
]
