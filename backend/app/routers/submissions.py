# backend/app/routers/submissions.py
import json
import uuid
import shutil
from pathlib import Path
from typing import List, Optional
from fastapi import APIRouter, HTTPException, UploadFile, File, BackgroundTasks

from backend.app.config import STORAGE_DIR
from backend.app.schemas.submission import (
    SubmissionCreateRequest,
    SubmissionStatusResponse,
    SubmissionResultReport,
    TeacherReviewRequest,
    QuestionResult
)
from backend.app.services.pipeline_worker import (
    run_evaluation_pipeline,
    get_submission_status,
    update_status
)

def get_safe_sub_dir(sub_id: str) -> Path:
    clean_id = Path(sub_id).name
    sub_dir = (STORAGE_DIR / clean_id).resolve()
    storage_root = STORAGE_DIR.resolve()
    if not str(sub_dir).startswith(str(storage_root)):
        raise HTTPException(status_code=400, detail="Invalid submission ID.")
    return sub_dir

router = APIRouter(prefix="/api/submissions", tags=["Submissions"])

@router.post("", summary="Create a new re-evaluation submission")
def create_submission(req: SubmissionCreateRequest):
    sub_id = f"sub_{uuid.uuid4().hex[:8]}"
    sub_dir = STORAGE_DIR / sub_id
    sub_dir.mkdir(parents=True, exist_ok=True)

    metadata = req.model_dump()
    metadata["submission_id"] = sub_id

    with open(sub_dir / "metadata.json", "w") as f:
        json.dump(metadata, f, indent=2)

    update_status(sub_id, "created", "Submission initialized. Awaiting page images.", 0, 0)
    return {"submission_id": sub_id, "status": "created", "message": "Submission initialized."}

@router.post("/{sub_id}/images", summary="Upload answer script pages (Images or PDF)")
async def upload_script_pages(sub_id: str, files: List[UploadFile] = File(...)):
    sub_dir = STORAGE_DIR / sub_id
    if not sub_dir.exists():
        raise HTTPException(status_code=404, detail="Submission not found.")

    saved_files = []
    page_counter = 1

    # Check if existing pages exist to append correctly
    existing_pages = [f for f in sub_dir.iterdir() if f.name.startswith("page_")]
    if existing_pages:
        page_counter = len(existing_pages) + 1

    for file in files:
        ext = Path(file.filename).suffix.lower() or ".jpg"
        content = await file.read()

        if ext == ".pdf":
            try:
                import pypdfium2 as pdfium
                pdf = pdfium.PdfDocument(content)
                for page_idx in range(len(pdf)):
                    page = pdf[page_idx]
                    # Render high-resolution ~200 DPI image for optimal OCR/VLM accuracy
                    pil_img = page.render(scale=2).to_pil()
                    save_path = sub_dir / f"page_{page_counter:02d}.jpg"
                    pil_img.convert("RGB").save(save_path, "JPEG", quality=95)
                    saved_files.append(save_path.name)
                    page_counter += 1
            except Exception as e:
                print(f"[Upload] PDF conversion error: {e}, saving raw file.")
                save_path = sub_dir / f"page_{page_counter:02d}.pdf"
                with open(save_path, "wb") as f:
                    f.write(content)
                saved_files.append(save_path.name)
                page_counter += 1
        else:
            save_path = sub_dir / f"page_{page_counter:02d}{ext}"
            with open(save_path, "wb") as f:
                f.write(content)
            saved_files.append(save_path.name)
            page_counter += 1

    update_status(sub_id, "images_uploaded", f"Loaded {len(saved_files)} page(s) successfully.", 0, len(saved_files))
    return {"submission_id": sub_id, "uploaded_count": len(saved_files), "files": saved_files}

@router.post("/{sub_id}/front-sheet", summary="Upload front sheet marks table (Image or PDF)")
async def upload_front_sheet(sub_id: str, file: UploadFile = File(...)):
    sub_dir = STORAGE_DIR / sub_id
    if not sub_dir.exists():
        raise HTTPException(status_code=404, detail="Submission not found.")

    ext = Path(file.filename).suffix.lower() or ".jpg"
    content = await file.read()
    save_path = sub_dir / "front_sheet.jpg"

    if ext == ".pdf":
        try:
            import pypdfium2 as pdfium
            pdf = pdfium.PdfDocument(content)
            page = pdf[0]
            pil_img = page.render(scale=2).to_pil()
            pil_img.convert("RGB").save(save_path, "JPEG", quality=95)
        except Exception as e:
            with open(save_path, "wb") as f:
                f.write(content)
    else:
        with open(save_path, "wb") as f:
            f.write(content)

    return {"submission_id": sub_id, "status": "front_sheet_uploaded"}

@router.post("/{sub_id}/process", summary="Trigger the OCR + grading pipeline")
def process_submission(sub_id: str, background_tasks: BackgroundTasks, force: bool = False):
    sub_dir = get_safe_sub_dir(sub_id)
    if not sub_dir.exists():
        raise HTTPException(status_code=404, detail="Submission not found.")

    status_info = get_submission_status(sub_id)
    current_status = status_info.get("status", "")
    if current_status in ["queued", "ocr_in_progress", "grading_in_progress"]:
        return {"submission_id": sub_id, "status": current_status, "message": "Pipeline already running."}

    page_files = [f for f in sub_dir.iterdir() if f.is_file() and f.name.startswith("page_") and f.suffix.lower() in [".jpg", ".jpeg", ".png", ".webp", ".bmp"]]
    if not page_files:
        raise HTTPException(status_code=400, detail="No script pages uploaded yet.")

    update_status(sub_id, "queued", "Job queued for OCR and rubric grading.", 0, len(page_files))
    background_tasks.add_task(run_evaluation_pipeline, sub_id, force=force)

    return {"submission_id": sub_id, "status": "queued", "job_id": sub_id}

@router.get("/{sub_id}/status", summary="Poll processing status")
def get_status(sub_id: str) -> SubmissionStatusResponse:
    status_info = get_submission_status(sub_id)
    return SubmissionStatusResponse(**status_info)

@router.get("/{sub_id}/results", summary="Get full grading report")
def get_results(sub_id: str):
    sub_dir = get_safe_sub_dir(sub_id)
    res_file = sub_dir / "result.json"
    if not res_file.exists():
        raise HTTPException(status_code=404, detail="Grading report not ready or not found.")

    with open(res_file, "r") as f:
        data = json.load(f)

    # Attach available rendered page files for client preview
    page_files = sorted([
        f.name for f in sub_dir.iterdir()
        if f.is_file() and f.name.startswith("page_") and f.suffix.lower() in [".jpg", ".jpeg", ".png", ".webp", ".bmp"]
    ])
    data["page_files"] = page_files
    return data

@router.get("/{sub_id}/results/{question_no}", summary="Drill down into a single question with evidence")
def get_question_result(sub_id: str, question_no: str):
    sub_dir = get_safe_sub_dir(sub_id)
    res_file = sub_dir / "result.json"
    if not res_file.exists():
        raise HTTPException(status_code=404, detail="Results not ready.")

    with open(res_file, "r") as f:
        data = json.load(f)

    for q in data.get("questions", []):
        if q["question_no"].lower() == question_no.lower():
            return q

    raise HTTPException(status_code=404, detail=f"Question '{question_no}' not found in results.")

from fastapi.responses import FileResponse, PlainTextResponse

@router.get("/{sub_id}/pages/{page_filename}", summary="Serve uploaded page image")
def get_page_image(sub_id: str, page_filename: str):
    sub_dir = get_safe_sub_dir(sub_id)
    clean_filename = Path(page_filename).name
    file_path = (sub_dir / clean_filename).resolve()
    if not str(file_path).startswith(str(sub_dir)):
        raise HTTPException(status_code=403, detail="Access denied.")
    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(status_code=404, detail="Page image not found.")
    return FileResponse(file_path)

@router.get("/{sub_id}/transcript", summary="Get raw page-by-page OCR transcript text")
def get_transcript(sub_id: str):
    sub_dir = get_safe_sub_dir(sub_id)
    transcript_file = sub_dir / "transcript.txt"
    if not transcript_file.exists():
        raise HTTPException(status_code=404, detail="Transcript not ready.")
    with open(transcript_file, "r") as f:
        return PlainTextResponse(f.read())

@router.post("/{sub_id}/results/{question_no}/review", summary="Teacher's accept/override action")
def review_question(sub_id: str, question_no: str, req: TeacherReviewRequest):
    sub_dir = get_safe_sub_dir(sub_id)
    res_file = sub_dir / "result.json"
    if not res_file.exists():
        raise HTTPException(status_code=404, detail="Results not ready.")

    with open(res_file, "r") as f:
        data = json.load(f)

    updated = False
    new_total = 0.0

    for q in data.get("questions", []):
        if q["question_no"].lower() == question_no.lower():
            q["teacher_final_marks"] = req.final_marks
            q["teacher_override_reason"] = req.override_reason or (
                "Accepted AI suggestion" if req.action == "accept" else "Teacher manual override"
            )
            updated = True
        # Calculate current total
        tfm = q.get("teacher_final_marks")
        if tfm is not None:
            new_total += float(tfm)
        else:
            orig = q.get("original_marks")
            new_total += float(orig) if orig is not None else 0.0

    if not updated:
        raise HTTPException(status_code=404, detail=f"Question '{question_no}' not found.")

    data["final_total"] = round(new_total, 1)

    with open(res_file, "w") as f:
        json.dump(data, f, indent=2)

    return {"message": "Final mark recorded successfully.", "final_total": data["final_total"]}

@router.delete("/{sub_id}", summary="Wipe out submission data from disk")
def delete_submission(sub_id: str):
    sub_dir = get_safe_sub_dir(sub_id)
    if sub_dir.exists():
        shutil.rmtree(sub_dir)
        return {"message": f"Submission '{sub_id}' and all associated files deleted."}
    return {"message": "Directory already removed."}
