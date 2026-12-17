# backend/app/routers/subjects.py
import json
from pathlib import Path
from typing import List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException
from backend.app.config import RUBRICS_DIR
from backend.app.routers.auth import get_current_user

router = APIRouter(prefix="/api/subjects", tags=["Subjects"], dependencies=[Depends(get_current_user)])

@router.get("", summary="List available subjects")
def list_subjects():
    subjects = []
    for rubric_file in RUBRICS_DIR.glob("*.json"):
        with open(rubric_file, "r") as f:
            data = json.load(f)
            subjects.append({
                "subject_id": data.get("subject_id"),
                "subject_name": data.get("subject_name"),
                "subject_code": data.get("subject_code"),
                "question_count": len(data.get("questions", []))
            })
    return subjects

@router.get("/{subject_id}/questions", summary="Get question structure and rubric for subject")
def get_subject_questions(subject_id: str):
    rubric_file = RUBRICS_DIR / f"{subject_id}.json"
    if not rubric_file.exists():
        # Try finding partial match (e.g. 'c' -> 'c_programming')
        candidates = list(RUBRICS_DIR.glob(f"*{subject_id}*.json"))
        if candidates:
            rubric_file = candidates[0]
        else:
            raise HTTPException(status_code=404, detail=f"Subject '{subject_id}' not found.")

    with open(rubric_file, "r") as f:
        return json.load(f)
