# backend/app/services/repository.py
"""
Persistence + analytics over the SQLite store (see backend/app/db.py).

Papers are saved permanently; every evaluation run is a versioned row so a
teacher can re-evaluate the same paper many times and designate the best
result. Analytics aggregates run entirely in SQL over the normalized
question/atomic tables (the full report JSON is retained verbatim per row).
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.app.config import STORAGE_DIR
from backend.app.db import DB_PATH, get_conn


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _f(v: Any) -> Optional[float]:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


# ── Writes ────────────────────────────────────────────────────────────────

def save_evaluation(
    report: Dict[str, Any],
    page_files: Optional[List[str]] = None,
    cost_usd: Optional[float] = None,
    status: str = "completed",
    db_path: Optional[Path] = None,
) -> int:
    """Persist a completed evaluation as a new versioned row. Returns its id."""
    submission_id = str(report.get("submission_id") or "")
    if not submission_id:
        raise ValueError("report missing submission_id")
    now = _now()
    with get_conn(db_path) as conn:
        # Canonical identity: the frontsheet VLM reads handwritten names/USNs
        # nondeterministically across runs, so each new version used to flap
        # the displayed name. Keep the FIRST non-empty name/USN ever stored for
        # this paper (existing wins) and rewrite the report to match, so every
        # version/list/detail view shows one stable identity.
        _existing = conn.execute(
            "SELECT student_name, usn FROM papers WHERE submission_id = ?", (submission_id,)
        ).fetchone()
        if _existing is not None:
            if _existing["student_name"]:
                report["student_name"] = _existing["student_name"]
            if _existing["usn"]:
                report["usn"] = _existing["usn"]
        conn.execute(
            """
            INSERT INTO papers (submission_id, student_name, usn, subject, semester, page_files, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(submission_id) DO UPDATE SET
                student_name = COALESCE(papers.student_name, excluded.student_name),
                usn = COALESCE(papers.usn, excluded.usn),
                subject = COALESCE(excluded.subject, papers.subject),
                semester = COALESCE(excluded.semester, papers.semester),
                page_files = COALESCE(excluded.page_files, papers.page_files),
                updated_at = excluded.updated_at
            """,
            (
                submission_id,
                report.get("student_name"),
                report.get("usn"),
                report.get("subject"),
                report.get("semester"),
                json.dumps(page_files or report.get("page_files") or []),
                now,
                now,
            ),
        )
        row = conn.execute(
            "SELECT COALESCE(MAX(version), 0) + 1 AS nv, COUNT(*) AS cnt FROM evaluations WHERE submission_id = ?",
            (submission_id,),
        ).fetchone()
        version = int(row["nv"])
        is_first = int(row["cnt"]) == 0
        cur = conn.execute(
            """
            INSERT INTO evaluations
                (submission_id, version, status, original_total, suggested_total, final_total,
                 recheck_count, cost_usd, is_best, raw_result, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                submission_id,
                version,
                status,
                _f(report.get("original_total")),
                _f(report.get("suggested_total")),
                _f(report.get("final_total")),
                int(report.get("recheck_recommended_count") or 0),
                _f(cost_usd),
                1 if is_first else 0,
                json.dumps(report),
                now,
            ),
        )
        eval_id = int(cur.lastrowid)
        for q in report.get("questions") or []:
            if not isinstance(q, dict):
                continue
            final_marks = q.get("teacher_final_marks")
            if final_marks is None:
                final_marks = q.get("suggested_marks")
            qcur = conn.execute(
                """
                INSERT INTO question_results
                    (evaluation_id, question_no, max_marks, original_marks, suggested_marks,
                     final_marks, flag, evaluation_stage, ocr_confidence, discrepancy_score)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    eval_id,
                    str(q.get("question_no") or ""),
                    _f(q.get("max_marks")),
                    _f(q.get("original_marks")),
                    _f(q.get("suggested_marks")),
                    _f(final_marks),
                    q.get("flag"),
                    q.get("evaluation_stage"),
                    _f(q.get("ocr_confidence")),
                    _f(q.get("discrepancy_score")),
                ),
            )
            qr_id = int(qcur.lastrowid)
            for pred in q.get("atomic_breakdown") or []:
                if not isinstance(pred, dict):
                    continue
                conn.execute(
                    """
                    INSERT INTO atomic_breakdowns
                        (question_result_id, predicate_id, description, weight, earned_marks,
                         score_fraction, passed, confidence)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        qr_id,
                        pred.get("predicate_id"),
                        pred.get("description"),
                        _f(pred.get("weight")),
                        _f(pred.get("earned_marks")),
                        _f(pred.get("score_fraction")),
                        1 if pred.get("passed") else 0,
                        _f(pred.get("confidence")),
                    ),
                )
    return eval_id


def record_review(
    evaluation_id: int,
    question_no: str,
    action: str,
    final_marks: Optional[float],
    override_reason: Optional[str] = None,
    actor: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> None:
    with get_conn(db_path) as conn:
        conn.execute(
            "INSERT INTO reviews (evaluation_id, question_no, action, final_marks, override_reason, actor, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (int(evaluation_id), str(question_no), action, _f(final_marks), override_reason, actor, _now()),
        )


def mark_best(evaluation_id: int, db_path: Optional[Path] = None) -> bool:
    """Designate one evaluation as the paper's best result. Returns success."""
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT submission_id FROM evaluations WHERE id = ?", (int(evaluation_id),)).fetchone()
        if row is None:
            return False
        sid = row["submission_id"]
        conn.execute("UPDATE evaluations SET is_best = 0 WHERE submission_id = ?", (sid,))
        conn.execute("UPDATE evaluations SET is_best = 1 WHERE id = ?", (int(evaluation_id),))
    return True


def set_approval_status(
    evaluation_id: int,
    status: str,
    approved_by: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> bool:
    """Set an evaluation's approval state: draft | pending | approved.

    Approving also designates it the paper's best result so the student sees
    exactly the approved version. Returns success.
    """
    status = (status or "draft").strip().lower()
    if status not in ("draft", "pending", "approved"):
        raise ValueError(f"Invalid approval status: {status}")
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT submission_id FROM evaluations WHERE id = ?", (int(evaluation_id),)).fetchone()
        if row is None:
            return False
        if status == "approved":
            conn.execute("UPDATE evaluations SET is_best = 0 WHERE submission_id = ?", (row["submission_id"],))
            conn.execute("UPDATE evaluations SET is_best = 1 WHERE id = ?", (int(evaluation_id),))
            conn.execute(
                "UPDATE evaluations SET approval_status = ?, approved_at = ?, approved_by = ? WHERE id = ?",
                (status, _now(), approved_by, int(evaluation_id)),
            )
        elif status == "pending":
            conn.execute(
                "UPDATE evaluations SET approval_status = ? WHERE id = ?", (status, int(evaluation_id))
            )
        else:
            conn.execute(
                "UPDATE evaluations SET approval_status = ?, approved_at = NULL, approved_by = NULL WHERE id = ?",
                (status, int(evaluation_id)),
            )
    return True


def get_student_papers(usn: str, db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Papers for a student that have an APPROVED evaluation (transparency gate).

    Returns one entry per paper with its approved-best evaluation summary.
    Papers with no approved evaluation are omitted entirely.
    """
    with get_conn(db_path) as conn:
        rows = conn.execute("SELECT * FROM papers WHERE usn = ? ORDER BY updated_at DESC", (usn,)).fetchall()
        out: List[Dict[str, Any]] = []
        for r in rows:
            ev = conn.execute(
                "SELECT * FROM evaluations WHERE submission_id = ? AND approval_status = 'approved' "
                "ORDER BY is_best DESC, version DESC LIMIT 1",
                (r["submission_id"],),
            ).fetchone()
            if ev is None:
                continue
            out.append({
                "submission_id": r["submission_id"],
                "student_name": r["student_name"],
                "usn": r["usn"],
                "subject": r["subject"],
                "semester": r["semester"],
                "evaluation_id": ev["id"],
                "version": ev["version"],
                "original_total": ev["original_total"],
                "suggested_total": ev["suggested_total"],
                "final_total": ev["final_total"],
                "approved_at": ev["approved_at"],
                "approved_by": ev["approved_by"],
            })
        return out


# ── Reads / analytics ─────────────────────────────────────────────────────

def _paper_summary(conn, row) -> Dict[str, Any]:
    sid = row["submission_id"]
    best = conn.execute(
        "SELECT * FROM evaluations WHERE submission_id = ? AND is_best = 1 ORDER BY version DESC LIMIT 1", (sid,)
    ).fetchone()
    latest = conn.execute(
        "SELECT * FROM evaluations WHERE submission_id = ? ORDER BY version DESC LIMIT 1", (sid,)
    ).fetchone()
    n_evals = conn.execute("SELECT COUNT(*) AS c FROM evaluations WHERE submission_id = ?", (sid,)).fetchone()["c"]
    return {
        "submission_id": sid,
        "student_name": row["student_name"],
        "usn": row["usn"],
        "subject": row["subject"],
        "semester": row["semester"],
        "page_count": len(json.loads(row["page_files"] or "[]")),
        "evaluations_count": int(n_evals),
        "best": {
            "evaluation_id": best["id"], "version": best["version"],
            "original_total": best["original_total"], "suggested_total": best["suggested_total"],
            "final_total": best["final_total"], "created_at": best["created_at"],
            "approval_status": best["approval_status"] if "approval_status" in best.keys() else "draft",
            "approved_at": best["approved_at"] if "approved_at" in best.keys() else None,
        } if best else None,
        "latest": {
            "evaluation_id": latest["id"], "version": latest["version"],
            "suggested_total": latest["suggested_total"], "final_total": latest["final_total"],
            "created_at": latest["created_at"],
        } if latest else None,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_papers(
    subject: Optional[str] = None,
    usn: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
    subjects: Optional[List[str]] = None,
    db_path: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    clauses, params = [], []
    if subjects is not None:
        if not subjects:
            return []
        clauses.append("subject IN (" + ",".join("?" for _ in subjects) + ")")
        params += list(subjects)
    elif subject:
        clauses.append("subject = ?"); params.append(subject)
    if usn:
        clauses.append("usn = ?"); params.append(usn)
    if search:
        clauses.append("(student_name LIKE ? OR usn LIKE ? OR submission_id LIKE ?)")
        like = f"%{search}%"; params += [like, like, like]
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    with get_conn(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM papers{where} ORDER BY updated_at DESC LIMIT ? OFFSET ?",
            (*params, int(limit), int(offset)),
        ).fetchall()
        return [_paper_summary(conn, r) for r in rows]


def count_papers(
    subject: Optional[str] = None,
    usn: Optional[str] = None,
    search: Optional[str] = None,
    subjects: Optional[List[str]] = None,
    db_path: Optional[Path] = None,
) -> int:
    clauses, params = [], []
    if subjects is not None:
        if not subjects:
            return 0
        clauses.append("subject IN (" + ",".join("?" for _ in subjects) + ")")
        params += list(subjects)
    elif subject:
        clauses.append("subject = ?"); params.append(subject)
    if usn:
        clauses.append("usn = ?"); params.append(usn)
    if search:
        clauses.append("(student_name LIKE ? OR usn LIKE ? OR submission_id LIKE ?)")
        like = f"%{search}%"; params += [like, like, like]
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    with get_conn(db_path) as conn:
        return int(conn.execute(f"SELECT COUNT(*) AS c FROM papers{where}", tuple(params)).fetchone()["c"])


def list_evaluations(submission_id: str, db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    with get_conn(db_path) as conn:
        rows = conn.execute(
            "SELECT id, version, status, original_total, suggested_total, final_total, recheck_count, cost_usd, is_best, approval_status, approved_at, approved_by, created_at "
            "FROM evaluations WHERE submission_id = ? ORDER BY version DESC",
            (submission_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_evaluation_report(evaluation_id: int, db_path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT e.raw_result, e.version, e.is_best, e.approval_status, e.approved_at, e.approved_by, e.created_at, e.submission_id, p.page_files AS paper_page_files, p.student_name AS paper_student_name, p.usn AS paper_usn "
            "FROM evaluations e JOIN papers p ON p.submission_id = e.submission_id WHERE e.id = ?",
            (int(evaluation_id),),
        ).fetchone()
        if row is None or not row["raw_result"]:
            return None
        report = json.loads(row["raw_result"])
        # Canonical display identity from the papers row (first-seen wins), so
        # historical versions whose frontsheet name-read differed still show
        # one consistent student name/USN everywhere.
        if row["paper_student_name"]:
            report["student_name"] = row["paper_student_name"]
        if row["paper_usn"]:
            report["usn"] = row["paper_usn"]
        # Older saved reports may lack page_files (the live /results endpoint
        # augments it from disk). Backfill from the paper's stored page list,
        # then from a storage scan, so the Script Pages gallery always shows
        # EVERY sheet — never just Page 1.
        if not report.get("page_files"):
            stored = []
            try:
                stored = json.loads(row["paper_page_files"] or "[]")
            except Exception:
                stored = []
            if not stored:
                sub_dir = STORAGE_DIR / str(row["submission_id"])
                if sub_dir.exists():
                    stored = sorted(
                        p.name for p in sub_dir.iterdir()
                        if p.is_file() and p.name.startswith("page_")
                    )
            if stored:
                report["page_files"] = stored
        report["_evaluation_id"] = int(evaluation_id)
        report["_version"] = row["version"]
        report["_is_best"] = bool(row["is_best"])
        report["_approval_status"] = row["approval_status"] or "draft"
        report["_approved_at"] = row["approved_at"]
        report["_approved_by"] = row["approved_by"]
        report["_evaluated_at"] = row["created_at"]
        return report


def get_overview_analytics(db_path: Optional[Path] = None) -> Dict[str, Any]:
    with get_conn(db_path) as conn:
        n_papers = conn.execute("SELECT COUNT(*) AS c FROM papers").fetchone()["c"]
        n_evals = conn.execute("SELECT COUNT(*) AS c FROM evaluations").fetchone()["c"]
        agg = conn.execute(
            """
            SELECT AVG(original_total) AS avg_orig, AVG(suggested_total) AS avg_sugg,
                   AVG(final_total) AS avg_final, SUM(cost_usd) AS total_cost,
                   AVG(ABS(COALESCE(suggested_total,0) - COALESCE(original_total,0))) AS avg_abs_delta
            FROM evaluations WHERE is_best = 1
            """
        ).fetchone()
        subjects = conn.execute(
            """
            SELECT p.subject AS subject, COUNT(DISTINCT p.submission_id) AS papers,
                   AVG(e.original_total) AS avg_original, AVG(e.suggested_total) AS avg_suggested,
                   AVG(ABS(COALESCE(e.suggested_total,0) - COALESCE(e.original_total,0))) AS avg_abs_delta
            FROM papers p JOIN evaluations e ON e.submission_id = p.submission_id AND e.is_best = 1
            GROUP BY p.subject ORDER BY papers DESC
            """
        ).fetchall()
        flagged = conn.execute(
            "SELECT COUNT(*) AS c FROM question_results qr JOIN evaluations e ON e.id = qr.evaluation_id "
            "WHERE e.is_best = 1 AND qr.flag IN ('recheck_recommended','low_confidence_review','low_ocr_confidence_review')"
        ).fetchone()["c"]
        # Δ (suggested - original) distribution over best evaluations, bucketed.
        delta_rows = conn.execute(
            "SELECT (COALESCE(suggested_total,0) - COALESCE(original_total,0)) AS d FROM evaluations WHERE is_best = 1 AND suggested_total IS NOT NULL AND original_total IS NOT NULL"
        ).fetchall()
        buckets = {"0": 0, "0-0.5": 0, "0.5-1": 0, "1-2": 0, "2-3": 0, "3-5": 0, "5+": 0}
        finals = []
        for r in delta_rows:
            ad = abs(float(r["d"] or 0.0))
            if ad == 0:
                buckets["0"] += 1
            elif ad < 0.5:
                buckets["0-0.5"] += 1
            elif ad < 1:
                buckets["0.5-1"] += 1
            elif ad < 2:
                buckets["1-2"] += 1
            elif ad < 3:
                buckets["2-3"] += 1
            elif ad < 5:
                buckets["3-5"] += 1
            else:
                buckets["5+"] += 1
        final_rows = conn.execute(
            "SELECT final_total FROM evaluations WHERE is_best = 1 AND final_total IS NOT NULL ORDER BY final_total"
        ).fetchall()
        finals = sorted(float(r["final_total"]) for r in final_rows)
        def _pct(vals, q):
            if not vals:
                return None
            idx = min(len(vals) - 1, max(0, int(q * len(vals))))
            return vals[idx]
        percentiles = {
            "min": finals[0] if finals else None,
            "p25": _pct(finals, 0.25),
            "median": _pct(finals, 0.5),
            "p75": _pct(finals, 0.75),
            "max": finals[-1] if finals else None,
        }
        pending = conn.execute(
            "SELECT COUNT(*) AS c FROM evaluations WHERE approval_status = 'pending'"
        ).fetchone()["c"]
        approved_best = conn.execute(
            "SELECT COUNT(*) AS c FROM evaluations WHERE is_best = 1 AND approval_status = 'approved'"
        ).fetchone()["c"]
        total_best = conn.execute(
            "SELECT COUNT(*) AS c FROM evaluations WHERE is_best = 1"
        ).fetchone()["c"]
        open_flags = conn.execute(
            "SELECT COUNT(*) AS c FROM student_flags WHERE status = 'open'"
        ).fetchone()["c"]
        return {
            "papers": int(n_papers),
            "evaluations": int(n_evals),
            "avg_original": agg["avg_orig"],
            "avg_suggested": agg["avg_sugg"],
            "avg_final": agg["avg_final"],
            "avg_abs_delta": agg["avg_abs_delta"],
            "total_cost_usd": agg["total_cost"] or 0.0,
            "flagged_questions_best": int(flagged),
            "pending_approvals": int(pending),
            "approved_best": int(approved_best),
            "total_best": int(total_best),
            "open_recheck_flags": int(open_flags),
            "delta_histogram": buckets,
            "final_percentiles": percentiles,
            "by_subject": [dict(r) for r in subjects],
        }


def get_question_analytics(evaluation_id: Optional[int] = None, db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Per-question average discrepancy across best evaluations (or one evaluation)."""
    with get_conn(db_path) as conn:
        if evaluation_id is not None:
            rows = conn.execute(
                "SELECT question_no, COUNT(*) AS n, AVG(original_marks) AS avg_orig, "
                "AVG(suggested_marks) AS avg_sugg, AVG(ABS(COALESCE(suggested_marks,0)-COALESCE(original_marks,0))) AS avg_abs_delta "
                "FROM question_results WHERE evaluation_id = ? GROUP BY question_no ORDER BY question_no",
                (int(evaluation_id),),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT qr.question_no AS question_no, COUNT(*) AS n, AVG(qr.original_marks) AS avg_orig, "
                "AVG(qr.suggested_marks) AS avg_sugg, "
                "AVG(ABS(COALESCE(qr.suggested_marks,0)-COALESCE(qr.original_marks,0))) AS avg_abs_delta "
                "FROM question_results qr JOIN evaluations e ON e.id = qr.evaluation_id AND e.is_best = 1 "
                "GROUP BY qr.question_no ORDER BY qr.question_no"
            ).fetchall()
        return [dict(r) for r in rows]


def get_student_history(usn: str, db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    with get_conn(db_path) as conn:
        rows = conn.execute("SELECT * FROM papers WHERE usn = ? ORDER BY updated_at DESC", (usn,)).fetchall()
        return [_paper_summary(conn, r) for r in rows]


def latest_evaluation_id(submission_id: str, db_path: Optional[Path] = None) -> Optional[int]:
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT id FROM evaluations WHERE submission_id = ? ORDER BY version DESC LIMIT 1", (submission_id,)
        ).fetchone()
        return int(row["id"]) if row else None


# ── One-time import of existing file-based storage ────────────────────────

def import_existing_storage(db_path: Optional[Path] = None) -> Dict[str, int]:
    """Import every storage/sub_*/result.json (+ metadata) once. Idempotent:
    papers already present with an evaluation are skipped."""
    imported_papers = 0
    imported_evals = 0
    if not STORAGE_DIR.exists():
        return {"papers": 0, "evaluations": 0}
    for sub_dir in sorted(p for p in STORAGE_DIR.iterdir() if p.is_dir() and p.name.startswith("sub_")):
        result_file = sub_dir / "result.json"
        meta_file = sub_dir / "metadata.json"
        if not result_file.exists():
            continue
        try:
            report = json.loads(result_file.read_text())
        except Exception:
            continue
        sid = str(report.get("submission_id") or sub_dir.name)
        if meta_file.exists():
            try:
                meta = json.loads(meta_file.read_text())
                report.setdefault("student_name", meta.get("student_name"))
                report.setdefault("usn", meta.get("usn"))
                report.setdefault("subject", meta.get("subject"))
                report.setdefault("semester", meta.get("semester"))
            except Exception:
                pass
        report["submission_id"] = sid
        page_files = sorted(p.name for p in sub_dir.glob("page_*"))
        with get_conn(db_path) as conn:
            already = conn.execute(
                "SELECT COUNT(*) AS c FROM evaluations WHERE submission_id = ?", (sid,)
            ).fetchone()["c"]
        if already:
            continue
        save_evaluation(report, page_files=page_files, status="completed", db_path=db_path)
        imported_papers += 1
        imported_evals += 1
    return {"papers": imported_papers, "evaluations": imported_evals}


# ── Roadmap aggregations (teacher analytics + student insight) ────────────

def get_predicate_analytics(subject: Optional[str] = None, db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Per-predicate pass-rate across best evaluations (weakest first)."""
    with get_conn(db_path) as conn:
        where = "WHERE e.is_best = 1"
        params: tuple = ()
        if subject:
            where += " AND p.subject = ?"
            params = (subject,)
        rows = conn.execute(
            f"""
            SELECT ab.predicate_id AS predicate_id, ab.description AS description,
                   COUNT(*) AS n, AVG(ab.passed) AS pass_rate,
                   AVG(ab.score_fraction) AS avg_fraction, AVG(ab.earned_marks) AS avg_earned
            FROM atomic_breakdowns ab
            JOIN question_results qr ON qr.id = ab.question_result_id
            JOIN evaluations e ON e.id = qr.evaluation_id
            JOIN papers p ON p.submission_id = e.submission_id
            {where}
            GROUP BY ab.predicate_id, ab.description
            ORDER BY pass_rate ASC, avg_fraction ASC
            """,
            params,
        ).fetchall()
        return [dict(r) for r in rows]


def get_override_analytics(db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Questions most often overridden by the teacher (rubric watchlist)."""
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT question_no, COUNT(*) AS overrides,
                   AVG(final_marks) AS avg_final
            FROM reviews WHERE action = 'override'
            GROUP BY question_no ORDER BY overrides DESC
            """
        ).fetchall()
        accept_rows = conn.execute(
            "SELECT question_no, COUNT(*) AS accepts FROM reviews WHERE action = 'accept' GROUP BY question_no"
        ).fetchall()
        accepts = {r["question_no"]: int(r["accepts"]) for r in accept_rows}
        return [
            {**dict(r), "accepts": accepts.get(r["question_no"], 0)} for r in rows
        ]


def get_cost_analytics(db_path: Optional[Path] = None) -> Dict[str, Any]:
    """Spend by subject + last-7-days volume (best evaluations)."""
    with get_conn(db_path) as conn:
        by_subject = conn.execute(
            """
            SELECT p.subject AS subject, COUNT(*) AS evaluations,
                   COALESCE(SUM(e.cost_usd), 0) AS total_cost,
                   AVG(e.cost_usd) AS avg_cost
            FROM evaluations e JOIN papers p ON p.submission_id = e.submission_id
            GROUP BY p.subject ORDER BY total_cost DESC
            """
        ).fetchall()
        daily = conn.execute(
            """
            SELECT substr(created_at, 1, 10) AS day, COUNT(*) AS evaluations,
                   COALESCE(SUM(cost_usd), 0) AS total_cost
            FROM evaluations GROUP BY day ORDER BY day DESC LIMIT 7
            """
        ).fetchall()
        return {
            "by_subject": [dict(r) for r in by_subject],
            "last_7_days": [dict(r) for r in reversed(daily)],
        }


def get_register(subject: Optional[str] = None, db_path: Optional[Path] = None) -> Dict[str, Any]:
    """Class register: USN x question final-marks matrix (best evaluations)."""
    with get_conn(db_path) as conn:
        where = "WHERE e.is_best = 1"
        params: tuple = ()
        if subject:
            where += " AND p.subject = ?"
            params = (subject,)
        ev_rows = conn.execute(
            f"""
            SELECT p.submission_id, p.usn, p.student_name, p.subject, e.id AS evaluation_id, e.final_total
            FROM papers p JOIN evaluations e ON e.submission_id = p.submission_id
            {where}
            ORDER BY p.usn, p.submission_id
            """,
            params,
        ).fetchall()
        questions_set: List[str] = []
        per_paper: Dict[str, Dict[str, Any]] = {}
        for r in ev_rows:
            sid = r["submission_id"]
            per_paper[sid] = {
                "submission_id": sid, "usn": r["usn"], "student_name": r["student_name"],
                "subject": r["subject"], "final_total": r["final_total"], "marks": {},
            }
            qrows = conn.execute(
                "SELECT question_no, final_marks FROM question_results WHERE evaluation_id = ? ORDER BY question_no",
                (r["evaluation_id"],),
            ).fetchall()
            for qr in qrows:
                qno = str(qr["question_no"])
                per_paper[sid]["marks"][qno] = qr["final_marks"]
                if qno not in questions_set:
                    questions_set.append(qno)
        # Stable question order (numeric-aware)
        def _qkey(q: str):
            import re as _re
            m = _re.match(r"^(\d+)([a-z])?$", str(q).lower())
            return (int(m.group(1)) if m else 99, (m.group(2) or "") if m else "")
        questions_set.sort(key=_qkey)
        return {"questions": questions_set, "rows": list(per_paper.values())}


def get_student_progress(usn: str, db_path: Optional[Path] = None) -> Dict[str, Any]:
    """Per-student timeline (approved best papers), weakest predicates, cohort percentile."""
    with get_conn(db_path) as conn:
        papers = conn.execute(
            "SELECT submission_id, subject FROM papers WHERE usn = ?", (usn,)
        ).fetchall()
        timeline: List[Dict[str, Any]] = []
        weak: Dict[str, Dict[str, Any]] = {}
        for prow in papers:
            ev = conn.execute(
                "SELECT * FROM evaluations WHERE submission_id = ? AND approval_status = 'approved' "
                "ORDER BY is_best DESC, version DESC LIMIT 1",
                (prow["submission_id"],),
            ).fetchone()
            if ev is None:
                continue
            timeline.append({
                "submission_id": prow["submission_id"], "subject": prow["subject"],
                "version": ev["version"], "original_total": ev["original_total"],
                "suggested_total": ev["suggested_total"], "final_total": ev["final_total"],
                "approved_at": ev["approved_at"], "created_at": ev["created_at"],
            })
            # Weakest predicates for this student (lowest avg fraction)
            prows = conn.execute(
                """
                SELECT ab.predicate_id AS predicate_id, ab.description AS description,
                       AVG(ab.score_fraction) AS avg_fraction, COUNT(*) AS n
                FROM atomic_breakdowns ab JOIN question_results qr ON qr.id = ab.question_result_id
                WHERE qr.evaluation_id = ?
                GROUP BY ab.predicate_id, ab.description
                """,
                (ev["id"],),
            ).fetchall()
            for pr in prows:
                key = pr["predicate_id"] or pr["description"] or "?"
                cur = weak.get(key)
                vals = pr["avg_fraction"]
                n = int(pr["n"] or 0)
                if cur is None:
                    weak[key] = {"predicate_id": pr["predicate_id"], "description": pr["description"], "avg_fraction": vals, "n": n}
                else:
                    tot_n = cur["n"] + n
                    cur["avg_fraction"] = ((cur["avg_fraction"] or 0) * cur["n"] + (vals or 0) * n) / max(1, tot_n)
                    cur["n"] = tot_n
        timeline.sort(key=lambda x: x["created_at"] or "")
        weakest = sorted(weak.values(), key=lambda x: (x["avg_fraction"] if x["avg_fraction"] is not None else 1.0))[:8]

        # Cohort percentile per paper (within subject, best-approved finals)
        for entry in timeline:
            cohort = conn.execute(
                "SELECT e.final_total FROM evaluations e JOIN papers p ON p.submission_id = e.submission_id "
                "WHERE p.subject = ? AND e.is_best = 1 AND e.approval_status = 'approved' AND e.final_total IS NOT NULL ORDER BY e.final_total",
                (entry["subject"],),
            ).fetchall()
            vals = sorted(float(r["final_total"]) for r in cohort)
            mine = entry["final_total"]
            if vals and mine is not None:
                below = sum(1 for v in vals if v < float(mine))
                entry["percentile"] = round(100.0 * below / len(vals), 1)
                entry["cohort_size"] = len(vals)
            else:
                entry["percentile"] = None
                entry["cohort_size"] = len(vals)
        return {"usn": usn, "timeline": timeline, "weakest_predicates": weakest}


def batch_set_approval(
    evaluation_ids: List[int],
    status: str,
    approved_by: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    ok = 0
    failed: List[int] = []
    for eid in evaluation_ids:
        try:
            if set_approval_status(int(eid), status, approved_by=approved_by, db_path=db_path):
                ok += 1
            else:
                failed.append(int(eid))
        except Exception:
            failed.append(int(eid))
    return {"updated": ok, "failed": failed}


# ── Student re-check flags ────────────────────────────────────────────────

def create_student_flag(
    evaluation_id: int,
    usn: str,
    question_no: str,
    reason: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> Optional[int]:
    """Create a re-check flag. Returns flag id, or None if the evaluation is
    not approved / does not belong to the USN."""
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT e.approval_status, p.usn AS paper_usn FROM evaluations e "
            "JOIN papers p ON p.submission_id = e.submission_id WHERE e.id = ?",
            (int(evaluation_id),),
        ).fetchone()
        if row is None or row["approval_status"] != "approved" or row["paper_usn"] != usn:
            return None
        cur = conn.execute(
            "INSERT INTO student_flags (evaluation_id, usn, question_no, reason, status, created_at) VALUES (?, ?, ?, ?, 'open', ?)",
            (int(evaluation_id), usn, str(question_no), reason, _now()),
        )
        return int(cur.lastrowid)


def list_student_flags(status: Optional[str] = "open", db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    with get_conn(db_path) as conn:
        if status:
            rows = conn.execute(
                "SELECT * FROM student_flags WHERE status = ? ORDER BY created_at DESC", (status,)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM student_flags ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]


def resolve_student_flag(flag_id: int, db_path: Optional[Path] = None) -> bool:
    with get_conn(db_path) as conn:
        cur = conn.execute(
            "UPDATE student_flags SET status = 'resolved', resolved_at = ? WHERE id = ? AND status = 'open'",
            (_now(), int(flag_id)),
        )
        return cur.rowcount > 0


def get_evaluation_reviews(evaluation_id: int, db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Teacher review audit trail for one evaluation (accept/override actions)."""
    with get_conn(db_path) as conn:
        rows = conn.execute(
            "SELECT question_no, action, final_marks, override_reason, actor, created_at FROM reviews "
            "WHERE evaluation_id = ? ORDER BY created_at ASC",
            (int(evaluation_id),),
        ).fetchall()
        return [dict(r) for r in rows]


def search_papers(
    q: str,
    subjects: Optional[List[str]] = None,
    limit: int = 50,
    db_path: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Search papers by name/USN/subject and by transcript text in stored reports."""
    q = (q or "").strip()
    if not q:
        return []
    like = f"%{q}%"
    with get_conn(db_path) as conn:
        clauses = ["(p.student_name LIKE ? OR p.usn LIKE ? OR p.subject LIKE ? OR e.raw_result LIKE ?)"]
        params: List[Any] = [like, like, like, like]
        if subjects is not None:
            if not subjects:
                return []
            clauses.append("p.subject IN (" + ",".join("?" for _ in subjects) + ")")
            params += list(subjects)
        rows = conn.execute(
            "SELECT DISTINCT p.submission_id FROM papers p "
            "LEFT JOIN evaluations e ON e.submission_id = p.submission_id "
            f"WHERE {' AND '.join(clauses)} ORDER BY p.updated_at DESC LIMIT ?",
            (*params, int(limit)),
        ).fetchall()
        out = []
        for r in rows:
            prow = conn.execute("SELECT * FROM papers WHERE submission_id = ?", (r["submission_id"],)).fetchone()
            if prow:
                out.append(_paper_summary(conn, prow))
        return out


def find_autoapprove_candidates(
    max_delta: float,
    min_avg_confidence: float = 0.0,
    subjects: Optional[List[str]] = None,
    db_path: Optional[Path] = None,
) -> List[int]:
    """Best-evaluation ids eligible for auto-approval: small |AI-Teacher| gap and
    no budget/review flags. Confidence filter applies to question confidences
    when available (atomic rows); kept simple via flag/delta gates."""
    with get_conn(db_path) as conn:
        where = "WHERE e.is_best = 1 AND e.approval_status != 'approved'"
        params: List[Any] = []
        if subjects is not None:
            if not subjects:
                return []
            where += " AND p.subject IN (" + ",".join("?" for _ in subjects) + ")"
            params += list(subjects)
        rows = conn.execute(
            f"""
            SELECT e.id AS id FROM evaluations e
            JOIN papers p ON p.submission_id = e.submission_id
            {where}
              AND e.suggested_total IS NOT NULL AND e.original_total IS NOT NULL
              AND ABS(e.suggested_total - e.original_total) <= ?
              AND NOT EXISTS (
                  SELECT 1 FROM question_results qr
                  WHERE qr.evaluation_id = e.id
                    AND qr.flag IN ('budget_exceeded','low_confidence_review','low_ocr_confidence_review')
              )
            ORDER BY e.id
            """,
            (*params, float(max_delta)),
        ).fetchall()
        return [int(r["id"]) for r in rows]


def export_audit_trail(db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Tamper-evident audit export: reviews hash-chained (each row's hash covers
    the previous), so any later edit breaks the chain verifiably."""
    import hashlib

    with get_conn(db_path) as conn:
        rows = conn.execute(
            "SELECT id, evaluation_id, question_no, action, final_marks, override_reason, actor, created_at "
            "FROM reviews ORDER BY id ASC"
        ).fetchall()
    chain = []
    prev = "GENESIS"
    for r in rows:
        payload = "|".join([
            prev,
            str(r["id"]), str(r["evaluation_id"]), str(r["question_no"] or ""),
            str(r["action"] or ""), str(r["final_marks"] if r["final_marks"] is not None else ""),
            str(r["override_reason"] or ""), str(r["actor"] or ""), str(r["created_at"] or ""),
        ])
        h = hashlib.sha256(payload.encode()).hexdigest()
        chain.append({**dict(r), "prev_hash": prev, "hash": h})
        prev = h
    return chain
