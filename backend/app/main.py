# backend/app/main.py
"""
RevalAI - Automated Answer Script Re-Evaluation Using Vision-Language Models
FastAPI Application Entrypoint
UG CSE 5th Semester Mini Project | B.M.S. College of Engineering
"""

import sys
# Gracefully bypass broken system torchvision C-extension on macOS if needed
try:
    import torchvision
except Exception:
    sys.modules["torchvision"] = None

import os
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from backend.app.routers import analytics, auth, subjects, submissions

app = FastAPI(
    title="RevalAI API",
    description="Automated Answer Script Re-Evaluation Backend Using Vision-Language Models (TrOCR + Rubric LLM)",
    version="1.0.0"
)

# Enable CORS for frontend integration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register routers
app.include_router(auth.router)
app.include_router(subjects.router)
app.include_router(submissions.router)
app.include_router(analytics.router)


@app.on_event("startup")
def _init_persistence() -> None:
    """Initialise the SQLite store and import any pre-existing file-based
    results once, so saved papers/analytics work immediately. Failures here
    must never prevent the API from booting."""
    try:
        from backend.app.db import init_db
        from backend.app.services.auth_service import bootstrap_admin
        from backend.app.services.repository import import_existing_storage

        init_db()
        bootstrap_admin()
        import_existing_storage()
    except Exception as _e:  # pragma: no cover - boot must never fail on persistence
        print(f"[startup] persistence init skipped: {_e}")

STATIC_DIR = Path(__file__).resolve().parent / "static"
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

@app.get("/", summary="RevalAI UI Dashboard")
def serve_ui():
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return {"status": "healthy", "service": "RevalAI Backend API"}

@app.get("/api/health", summary="Health Check")
def health_check():
    return {
        "status": "healthy",
        "service": "RevalAI Backend API",
        "version": "1.0.0",
        "endpoints": {
            "docs": "/docs",
            "ui": "/",
            "subjects": "/api/subjects",
            "submissions": "/api/submissions"
        }
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.app.main:app", host="0.0.0.0", port=8000, reload=True)
