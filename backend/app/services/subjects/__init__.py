# backend/app/services/subjects/__init__.py
from backend.app.services.subjects.registry import (
    SubjectAdapter,
    OOMSubjectAdapter,
    AAMSubjectAdapter,
    DefaultSubjectAdapter,
    get_subject_adapter,
)

__all__ = [
    "SubjectAdapter",
    "OOMSubjectAdapter",
    "AAMSubjectAdapter",
    "DefaultSubjectAdapter",
    "get_subject_adapter",
]
