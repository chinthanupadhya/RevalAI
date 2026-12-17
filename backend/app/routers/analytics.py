# backend/app/routers/analytics.py
"""
Saved-papers & analytics API backed by the SQLite store (backend/app/db.py).

Every route requires an authenticated session (router-level dependency).
Staff routes additionally require a staff role + CSRF on mutations, and
teachers are scoped to their assigned subjects. Student routes require a
student session matching the USN (staff may preview). Approved-only gating
for student visibility lives in the repository layer.

Every graded paper is persisted with each evaluation run versioned, so a
teacher can browse all saved papers, inspect cross-paper analytics, re-evaluate
any paper (creating a new version), and designate the best result to keep.
"""

from typing import Any, Dict, Optional

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Query
from fastapi.responses import Response as PdfResponse

from backend.app.routers.auth import (
    STAFF_ROLES,
    assert_evaluation_scope,
    assert_paper_scope,
    get_current_user,
    require_csrf,
    require_roles,
    user_scope_subjects,
)
from backend.app.routers.submissions import get_safe_sub_dir
from backend.app.services import repository
from backend.app.services.pipeline import run_evaluation_pipeline, update_status

router = APIRouter(
    prefix="/api/analytics",
    tags=["Analytics & Saved Papers"],
    dependencies=[Depends(get_current_user)],
)

_STAFF = require_roles(*STAFF_ROLES)


def _assert_student_access(user: Dict[str, Any], usn: str) -> None:
    """Student self-service gate: a student session may only access its OWN
    USN's approved results. Staff are deliberately blocked here — teachers use
    the staff history endpoint (/students/{usn}) instead of impersonating the
    student dashboard."""
    if user.get("role") != "student":
        raise HTTPException(status_code=403, detail="Student sign-in required for this view.")
    if (user.get("usn") or "").upper() != (usn or "").upper():
        raise HTTPException(status_code=403, detail="Students can only access their own results.")


def _actor(user: Dict[str, Any]) -> Optional[str]:
    return user.get("email") or user.get("usn")


@router.get("/papers", summary="List saved papers (best/latest evaluation per paper)")
def list_papers(
    subject: Optional[str] = Query(None),
    usn: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user: Dict[str, Any] = Depends(_STAFF),
):
    subjects = user_scope_subjects(user)
    papers = repository.list_papers(subject=subject, usn=usn, search=search, limit=limit, offset=offset, subjects=subjects)
    return {
        "total": repository.count_papers(subject=subject, usn=usn, search=search, subjects=subjects),
        "papers": papers,
    }


@router.get("/papers/{submission_id}/evaluations", summary="List all evaluation versions of a paper")
def list_evaluations(submission_id: str, user: Dict[str, Any] = Depends(_STAFF)):
    assert_paper_scope(user, submission_id)
    return {"submission_id": submission_id, "evaluations": repository.list_evaluations(submission_id)}


@router.get("/evaluations/{evaluation_id}", summary="Full report for one evaluation version")
def get_evaluation(evaluation_id: int, user: Dict[str, Any] = Depends(_STAFF)):
    assert_evaluation_scope(user, evaluation_id)
    report = repository.get_evaluation_report(evaluation_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Evaluation not found.")
    return report


@router.post("/evaluations/{evaluation_id}/best", summary="Mark an evaluation as the paper's best result", dependencies=[Depends(require_csrf)])
def mark_best(evaluation_id: int, user: Dict[str, Any] = Depends(_STAFF)):
    assert_evaluation_scope(user, evaluation_id)
    if not repository.mark_best(evaluation_id):
        raise HTTPException(status_code=404, detail="Evaluation not found.")
    return {"evaluation_id": evaluation_id, "is_best": True}


@router.post("/papers/{submission_id}/reevaluate", summary="Re-evaluate a saved paper (new version)", dependencies=[Depends(require_csrf)])
def reevaluate_paper(submission_id: str, background_tasks: BackgroundTasks, user: Dict[str, Any] = Depends(_STAFF)):
    assert_paper_scope(user, submission_id)
    sub_dir = get_safe_sub_dir(submission_id)
    if not sub_dir.exists():
        raise HTTPException(status_code=404, detail="Submission not found.")
    page_files = [f for f in sub_dir.iterdir() if f.is_file() and f.name.startswith("page_")]
    if not page_files:
        raise HTTPException(status_code=400, detail="No script pages found for re-evaluation.")
    update_status(submission_id, "queued", "Re-evaluation queued (new version).", 0, len(page_files))
    background_tasks.add_task(run_evaluation_pipeline, submission_id, force=True)
    return {"submission_id": submission_id, "status": "queued", "message": "Re-evaluation queued; a new version will be saved on completion."}


@router.get("/overview", summary="Cross-paper analytics overview")
def overview(user: Dict[str, Any] = Depends(_STAFF)):
    return repository.get_overview_analytics()


@router.get("/questions", summary="Per-question average discrepancy (best evaluations)")
def question_analytics(evaluation_id: Optional[int] = Query(None), user: Dict[str, Any] = Depends(_STAFF)):
    if evaluation_id is not None:
        assert_evaluation_scope(user, evaluation_id)
    return {"questions": repository.get_question_analytics(evaluation_id)}


@router.get("/students/{usn}", summary="A student's saved papers and evaluations (staff)")
def student_history(usn: str, user: Dict[str, Any] = Depends(_STAFF)):
    return {"usn": usn, "papers": repository.get_student_history(usn)}


@router.post("/import", summary="Import existing file-based storage into the DB (idempotent)", dependencies=[Depends(require_csrf)])
def import_existing(user: Dict[str, Any] = Depends(require_roles("admin"))):
    result = repository.import_existing_storage()
    return {"imported": result}


@router.get("/predicates", summary="Per-predicate pass rates (weakest first)")
def predicate_analytics(subject: Optional[str] = Query(None), user: Dict[str, Any] = Depends(_STAFF)):
    return {"predicates": repository.get_predicate_analytics(subject)}


@router.get("/overrides", summary="Questions most often overridden (rubric watchlist)")
def override_analytics(user: Dict[str, Any] = Depends(_STAFF)):
    return {"overrides": repository.get_override_analytics()}


@router.get("/costs", summary="API spend by subject + last 7 days")
def cost_analytics(user: Dict[str, Any] = Depends(_STAFF)):
    return repository.get_cost_analytics()


@router.get("/register", summary="Class register: USN x question final-marks matrix")
def register(subject: Optional[str] = Query(None), user: Dict[str, Any] = Depends(_STAFF)):
    return repository.get_register(subject)


@router.get("/student/{usn}/progress", summary="Student progress: timeline, weakest predicates, percentile")
def student_progress(usn: str, user: Dict[str, Any] = Depends(get_current_user)):
    _assert_student_access(user, usn)
    return repository.get_student_progress(usn)


@router.post("/evaluations/batch-approval", summary="Approve/publish multiple evaluations at once", dependencies=[Depends(require_csrf)])
def batch_approval(payload: dict = Body(...), user: Dict[str, Any] = Depends(_STAFF)):
    ids = payload.get("evaluation_ids") or []
    status = str(payload.get("status") or "approved")
    # Scope: only approve evaluations within the caller's subjects.
    in_scope = []
    for eid in ids:
        try:
            eid = int(eid)
        except Exception:
            continue
        try:
            assert_evaluation_scope(user, eid)
            in_scope.append(eid)
        except HTTPException:
            continue
    try:
        result = repository.batch_set_approval(in_scope, status, approved_by=_actor(user))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if status == "approved":
        _notify_students(in_scope)
    return result


@router.post("/student/{usn}/flags", summary="Student requests a re-check on a question", dependencies=[Depends(require_csrf)])
def create_flag(usn: str, payload: dict = Body(...), user: Dict[str, Any] = Depends(get_current_user)):
    _assert_student_access(user, usn)
    evaluation_id = payload.get("evaluation_id")
    question_no = payload.get("question_no")
    if evaluation_id is None or not question_no:
        raise HTTPException(status_code=400, detail="evaluation_id and question_no are required.")
    flag_id = repository.create_student_flag(
        int(evaluation_id), usn, str(question_no), reason=payload.get("reason")
    )
    if flag_id is None:
        raise HTTPException(status_code=403, detail="Result not approved for this student, or evaluation not found.")
    return {"flag_id": flag_id, "status": "open"}


@router.get("/flags", summary="Teacher queue: student re-check requests")
def list_flags(status: Optional[str] = Query("open"), user: Dict[str, Any] = Depends(_STAFF)):
    return {"flags": repository.list_student_flags(status)}


@router.post("/flags/{flag_id}/resolve", summary="Mark a student re-check flag resolved", dependencies=[Depends(require_csrf)])
def resolve_flag(flag_id: int, user: Dict[str, Any] = Depends(_STAFF)):
    if not repository.resolve_student_flag(flag_id):
        raise HTTPException(status_code=404, detail="Flag not found or already resolved.")
    return {"flag_id": flag_id, "status": "resolved"}


@router.get("/evaluations/{evaluation_id}/reviews", summary="Teacher review audit trail for an evaluation")
def evaluation_reviews(evaluation_id: int, user: Dict[str, Any] = Depends(_STAFF)):
    assert_evaluation_scope(user, evaluation_id)
    return {"reviews": repository.get_evaluation_reviews(evaluation_id)}


@router.post("/evaluations/{evaluation_id}/approval", summary="Approve / publish an evaluation for the student", dependencies=[Depends(require_csrf)])
def set_approval(
    evaluation_id: int,
    payload: dict = Body(...),
    user: Dict[str, Any] = Depends(_STAFF),
):
    assert_evaluation_scope(user, evaluation_id)
    status = str(payload.get("status") or "approved")
    try:
        ok = repository.set_approval_status(evaluation_id, status, approved_by=_actor(user))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not ok:
        raise HTTPException(status_code=404, detail="Evaluation not found.")
    if status == "approved":
        _notify_students([evaluation_id])
    return {"evaluation_id": evaluation_id, "approval_status": status}


@router.get("/student/{usn}", summary="Student view: only APPROVED papers for a USN")
def student_papers(usn: str, user: Dict[str, Any] = Depends(get_current_user)):
    _assert_student_access(user, usn)
    return {"usn": usn, "papers": repository.get_student_papers(usn)}


@router.get("/student/{usn}/evaluations/{evaluation_id}", summary="Student view: one APPROVED evaluation report")
def student_evaluation(usn: str, evaluation_id: int, user: Dict[str, Any] = Depends(get_current_user)):
    _assert_student_access(user, usn)
    from backend.app.db import get_conn

    with get_conn() as conn:
        row = conn.execute(
            "SELECT e.approval_status, e.raw_result, p.usn AS paper_usn "
            "FROM evaluations e JOIN papers p ON p.submission_id = e.submission_id WHERE e.id = ?",
            (int(evaluation_id),),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Evaluation not found.")
    if row["paper_usn"] != usn:
        raise HTTPException(status_code=403, detail="This result does not belong to the requested student.")
    if row["approval_status"] != "approved":
        raise HTTPException(status_code=403, detail="This result has not been approved for release yet.")
    return repository.get_evaluation_report(evaluation_id)


def _notify_students(evaluation_ids) -> None:
    """Best-effort 'result ready' emails to students for newly approved evals."""
    try:
        from backend.app.db import get_conn
        from backend.app.services.auth_service import get_user_by_usn, send_result_ready_email

        with get_conn() as conn:
            for eid in evaluation_ids:
                row = conn.execute(
                    "SELECT p.usn AS usn, p.subject AS subject FROM evaluations e "
                    "JOIN papers p ON p.submission_id = e.submission_id WHERE e.id = ?",
                    (int(eid),),
                ).fetchone()
                if row is None or not row["usn"]:
                    continue
                stu = get_user_by_usn(row["usn"])
                if stu and stu.get("email"):
                    send_result_ready_email(stu["email"], row["usn"], row["subject"])
    except Exception:
        pass  # notifications must never break approval


@router.post("/papers/batch-reevaluate", summary="Re-evaluate all papers in a subject (queue)", dependencies=[Depends(require_csrf)])
def batch_reevaluate(payload: dict = Body(...), background_tasks: BackgroundTasks = None, user: Dict[str, Any] = Depends(_STAFF)):
    subject = payload.get("subject")
    subjects = user_scope_subjects(user)
    papers = repository.list_papers(subject=subject, subjects=subjects, limit=500)
    queued = []
    for p in papers:
        sid = p["submission_id"]
        try:
            sub_dir = get_safe_sub_dir(sid)
        except HTTPException:
            continue
        if not sub_dir.exists():
            continue
        page_files = [f for f in sub_dir.iterdir() if f.is_file() and f.name.startswith("page_")]
        if not page_files:
            continue
        update_status(sid, "queued", "Batch re-evaluation queued (new version).", 0, len(page_files))
        background_tasks.add_task(run_evaluation_pipeline, sid, force=True)
        queued.append(sid)
    return {"queued": queued, "count": len(queued)}


@router.post("/auto-approve", summary="Auto-approve low-risk best evaluations (|Δ| within threshold)", dependencies=[Depends(require_csrf)])
def auto_approve(payload: dict = Body(...), user: Dict[str, Any] = Depends(_STAFF)):
    max_delta = float(payload.get("max_delta") or 1.0)
    subjects = user_scope_subjects(user)
    candidates = repository.find_autoapprove_candidates(max_delta, subjects=subjects)
    result = repository.batch_set_approval(candidates, "approved", approved_by=_actor(user))
    if candidates:
        _notify_students(candidates)
    return {"candidates": len(candidates), **result}


@router.get("/search", summary="Search papers incl. transcript text")
def search(q: str = Query(""), limit: int = Query(50, ge=1, le=200), user: Dict[str, Any] = Depends(_STAFF)):
    subjects = user_scope_subjects(user)
    return {"query": q, "results": repository.search_papers(q, subjects=subjects, limit=limit)}


@router.get("/audit-export", summary="Tamper-evident review audit trail (hash-chained)")
def audit_export(user: Dict[str, Any] = Depends(require_roles("admin", "moderator"))):
    return {"trail": repository.export_audit_trail()}


@router.get("/student/{usn}/marksheet.pdf", summary="Official marksheet PDF (approved results)")
def student_marksheet(usn: str, user: Dict[str, Any] = Depends(get_current_user)):
    _assert_student_access(user, usn)
    papers = repository.get_student_papers(usn)
    if not papers:
        raise HTTPException(status_code=404, detail="No approved results found.")

    import io

    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib import colors as rl_colors

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm)
    styles = getSampleStyleSheet()
    story = []
    story.append(Paragraph("RevalAI — CIE Re-Evaluation Marksheet", styles["Title"]))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(f"<b>University Seat Number:</b> {usn}", styles["Normal"]))
    story.append(Spacer(1, 6 * mm))
    for p in papers:
        report = repository.get_evaluation_report(int(p["evaluation_id"])) or {}
        story.append(Paragraph(f"<b>{p.get('subject') or 'Paper'}</b> &nbsp;·&nbsp; Final: {p.get('final_total')} / 50 &nbsp;·&nbsp; Approved {str(p.get('approved_at') or '')[:16].replace('T', ' ')}", styles["Heading3"]))
        data = [["Question", "Max", "Teacher", "RevalAI", "Final"]]
        total_final = 0.0
        for q in report.get("questions") or []:
            final = q.get("teacher_final_marks")
            if final is None:
                final = q.get("suggested_marks")
            total_final += float(final or 0)
            data.append([str(q.get("question_no")), str(q.get("max_marks") or ""), str(q.get("original_marks") or ""), str(q.get("suggested_marks") or ""), str(final if final is not None else "")])
        data.append(["TOTAL", "", "", "", str(round(total_final, 1))])
        t = Table(data, colWidths=[28 * mm, 18 * mm, 28 * mm, 28 * mm, 28 * mm], hAlign="LEFT")
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), rl_colors.HexColor("#18181B")),
            ("TEXTCOLOR", (0, 0), (-1, 0), rl_colors.whitesmoke),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 10),
            ("GRID", (0, 0), (-1, -1), 0.5, rl_colors.HexColor("#D4D4D8")),
            ("LINEABOVE", (0, -1), (-1, -1), 1, rl_colors.HexColor("#18181B")),
            ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ]))
        story.append(t)
        story.append(Spacer(1, 8 * mm))
    story.append(Paragraph("This marksheet reflects examiner-approved results. Generated by RevalAI.", styles["Normal"]))
    doc.build(story)
    pdf_bytes = buf.getvalue()
    return PdfResponse(
        pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="marksheet_{usn}.pdf"'},
    )
