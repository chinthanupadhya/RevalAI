# backend/app/routers/auth.py
"""
Authentication & user administration.

Staff (admin/teacher/moderator): email + password, httpOnly session cookie.
Students: USN + email OTP (passwordless), shorter session cookie.
Mutating requests additionally require an X-CSRF-Token header matching the
`csrf` cookie (double-submit), on top of SameSite=Lax session cookies.
"""

import hmac
import secrets
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Cookie, Depends, HTTPException, Request, Response

from backend.app.services import auth_service

router = APIRouter(prefix="/api/auth", tags=["Authentication"])

SESSION_COOKIE = "session"
CSRF_COOKIE = "csrf"
STAFF_ROLES = ("admin", "teacher", "moderator")


def _set_auth_cookies(response: Response, user: Dict[str, Any]) -> None:
    token, expires = auth_service.create_session(user)
    max_age = int((expires - auth_service._now()).total_seconds())
    secure = False  # set True behind HTTPS in production via env if needed
    response.set_cookie(
        SESSION_COOKIE, token, max_age=max_age, httponly=True,
        samesite="lax", secure=secure, path="/",
    )
    response.set_cookie(
        CSRF_COOKIE, secrets.token_urlsafe(24), max_age=max_age, httponly=False,
        samesite="lax", secure=secure, path="/",
    )


def get_current_user(request: Request) -> Dict[str, Any]:
    token = request.cookies.get(SESSION_COOKIE)
    user = auth_service.validate_session(token)
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated.")
    return user


def require_roles(*roles: str):
    def _dep(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        if user.get("role") not in roles:
            raise HTTPException(status_code=403, detail="Insufficient permissions.")
        return user
    return _dep


def require_staff() -> Dict[str, Any]:
    return Depends(require_roles(*STAFF_ROLES))


def require_csrf(request: Request) -> None:
    """Double-submit CSRF check for mutating requests (safe methods exempt)."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    cookie_token = request.cookies.get(CSRF_COOKIE) or ""
    header_token = request.headers.get("X-CSRF-Token") or ""
    if not cookie_token or not header_token or not hmac.compare_digest(cookie_token, header_token):
        raise HTTPException(status_code=403, detail="CSRF token missing or invalid.")


def user_scope_subjects(user: Dict[str, Any]) -> Optional[List[str]]:
    """Subjects a user may access. None = unrestricted (admin/moderator)."""
    if user.get("role") in ("admin", "moderator"):
        return None
    if user.get("role") == "teacher":
        return auth_service.get_user_subjects(int(user["id"]))
    return []  # students: no staff scope (teacher endpoints forbidden anyway)


def assert_paper_scope(user: Dict[str, Any], submission_id: str) -> None:
    """403 if a teacher tries to access a paper outside their subjects."""
    subjects = user_scope_subjects(user)
    if subjects is None:
        return
    from backend.app.db import get_conn

    with get_conn() as conn:
        row = conn.execute(
            "SELECT subject FROM papers WHERE submission_id = ?", (submission_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Paper not found.")
    if row["subject"] not in subjects:
        raise HTTPException(status_code=403, detail="Paper is outside your assigned subjects.")


def assert_evaluation_scope(user: Dict[str, Any], evaluation_id: int) -> None:
    """403 if a teacher tries to act on an evaluation outside their subjects."""
    subjects = user_scope_subjects(user)
    if subjects is None:
        return
    from backend.app.db import get_conn

    with get_conn() as conn:
        row = conn.execute(
            "SELECT p.subject AS subject FROM evaluations e "
            "JOIN papers p ON p.submission_id = e.submission_id WHERE e.id = ?",
            (int(evaluation_id),),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Evaluation not found.")
    if row["subject"] not in subjects:
        raise HTTPException(status_code=403, detail="Evaluation is outside your assigned subjects.")


# ── Staff auth ────────────────────────────────────────────────────────────

@router.post("/login", summary="Staff login (email + password)")
def login(payload: dict = Body(...), response: Response = None):  # type: ignore[assignment]
    email = str(payload.get("email") or "")
    password = str(payload.get("password") or "")
    user = auth_service.authenticate_staff(email, password)
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    _set_auth_cookies(response, user)
    return {"user": auth_service.user_public(user)}


@router.post("/password-login", summary="Password login by email or USN (staff + students)")
def password_login(payload: dict = Body(...), response: Response = None):  # type: ignore[assignment]
    identifier = str(payload.get("identifier") or payload.get("email") or payload.get("usn") or "")
    password = str(payload.get("password") or "")
    user = auth_service.authenticate_password(identifier, password)
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid credentials.")
    _set_auth_cookies(response, user)
    return {"user": auth_service.user_public(user)}


@router.post("/logout", summary="Log out (revoke session)")
def logout(request: Request, response: Response):
    auth_service.revoke_session(request.cookies.get(SESSION_COOKIE))
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
    return {"ok": True}


@router.get("/me", summary="Current authenticated user")
def me(user: Dict[str, Any] = Depends(get_current_user)):
    return {"user": auth_service.user_public(user)}


# ── Student OTP auth ──────────────────────────────────────────────────────

@router.post("/student/request-otp", summary="Request a sign-in code by USN (SMS or email)")
def student_request_otp(payload: dict = Body(...)):
    usn = str(payload.get("usn") or "")
    # Anti-enumeration: always return ok; only deliver when the student exists.
    # On success, surface the delivery channel + masked destination for UX
    # ("code sent via SMS to ••••1234") — never the code itself.
    try:
        ok, _code, channel, masked = auth_service.request_student_otp(usn)
    except Exception:
        ok, channel, masked = False, None, None
    resp: Dict[str, Any] = {"ok": True, "message": "If your USN is registered, a sign-in code is on its way."}
    if ok and channel:
        resp["channel"] = channel
        resp["destination"] = masked
    return resp


@router.post("/student/verify", summary="Verify OTP and start a student session")
def student_verify(payload: dict = Body(...), response: Response = None):  # type: ignore[assignment]
    usn = str(payload.get("usn") or "")
    code = str(payload.get("code") or "")
    user = auth_service.verify_student_otp(usn, code)
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid or expired code.")
    _set_auth_cookies(response, user)
    return {"user": auth_service.user_public(user)}


# ── Admin user management ─────────────────────────────────────────────────

@router.get("/users", summary="List users (admin/moderator)")
def list_users(role: Optional[str] = None, _user=Depends(require_roles("admin", "moderator"))):
    return {"users": auth_service.list_users(role)}


@router.post("/users", summary="Create a user (admin)")
def create_user(payload: dict = Body(...), _user=Depends(require_roles("admin"))):
    role = str(payload.get("role") or "student")
    if role not in ("admin", "teacher", "moderator", "student"):
        raise HTTPException(status_code=400, detail="Invalid role.")
    try:
        uid = auth_service.create_user(
            email=payload.get("email"),
            usn=payload.get("usn"),
            phone=payload.get("phone"),
            password=payload.get("password"),
            role=role,
            display_name=payload.get("display_name"),
            department=payload.get("department"),
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Could not create user: {e}")
    user = auth_service.get_user_by_id(uid)
    return {"user": auth_service.user_public(user) if user else {"id": uid}}


@router.post("/users/import-students", summary="Bulk-import students from CSV rows (admin)")
def import_students(payload: dict = Body(...), _user=Depends(require_roles("admin"))):
    rows = payload.get("rows") or []
    created = 0
    skipped = 0
    for r in rows:
        if not isinstance(r, dict):
            skipped += 1
            continue
        usn = str(r.get("usn") or "").strip().upper()
        email = str(r.get("email") or "").strip().lower()
        if not usn or not email:
            skipped += 1
            continue
        if auth_service.get_user_by_usn(usn) or auth_service.get_user_by_email(email):
            skipped += 1
            continue
        try:
            auth_service.create_user(
                email=email, usn=usn, phone=r.get("phone"), role="student",
                display_name=r.get("display_name") or r.get("name"),
                department=r.get("department"),
            )
            created += 1
        except Exception:
            skipped += 1
    return {"created": created, "skipped": skipped}


@router.post("/users/{user_id}/subjects", summary="Assign subjects to a teacher (admin)")
def assign_subjects(user_id: int, payload: dict = Body(...), _user=Depends(require_roles("admin"))):
    subjects = payload.get("subjects") or []
    auth_service.assign_subjects(user_id, [str(s) for s in subjects])
    return {"user_id": user_id, "subjects": auth_service.get_user_subjects(user_id)}


@router.post("/users/{user_id}/active", summary="Activate/deactivate a user (admin)")
def set_active(user_id: int, payload: dict = Body(...), _user=Depends(require_roles("admin"))):
    ok = auth_service.set_user_active(user_id, bool(payload.get("active", True)))
    if not ok:
        raise HTTPException(status_code=404, detail="User not found.")
    return {"user_id": user_id, "is_active": bool(payload.get("active", True))}
