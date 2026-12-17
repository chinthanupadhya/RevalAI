# backend/app/services/auth_service.py
"""
Authentication service: staff password auth (pbkdf2) + student email-OTP auth,
server-side sessions (httpOnly cookies), bootstrap admin, and user admin helpers.

Security notes:
- Passwords: pbkdf2_hmac-sha256, 600k iterations, per-password random salt.
- Session/OTP tokens are stored only as SHA-256 hashes; raw tokens/codes are
  never persisted. OTP codes are single-use, 15-min expiry, attempt-capped.
- OTP delivery needs SMTP (REVALAI_SMTP_*). If SMTP is unconfigured the code is
  logged (dev only, gated by REVALAI_OTP_DEV_LOG) so local testing works; in
  production set SMTP or codes cannot reach students.
"""

import base64
import hashlib
import hmac
import os
import secrets
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any, Dict, List, Optional, Tuple

from backend.app.db import get_conn

_PBKDF2_ITERS = 600_000
_STAFF_SESSION_DAYS = 7
_STUDENT_SESSION_DAYS = 1
_OTP_TTL_MINUTES = 15
_OTP_MAX_ATTEMPTS = 5
_OTP_MAX_PER_HOUR = 5


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def _parse_iso(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def _normalize_phone(phone: Optional[str]) -> Optional[str]:
    """Normalise to E.164-ish: strip non-digits, default +91 for 10-digit IN numbers."""
    if not phone:
        return None
    raw = str(phone).strip()
    digits = "".join(ch for ch in raw if ch.isdigit())
    if not digits:
        return None
    if raw.startswith("+"):
        return "+" + digits
    if len(digits) == 10:
        return "+91" + digits
    if len(digits) == 12 and digits.startswith("91"):
        return "+" + digits
    return "+" + digits if len(digits) >= 10 else digits


def _mask_phone(phone: Optional[str]) -> Optional[str]:
    if not phone:
        return None
    digits = "".join(ch for ch in str(phone) if ch.isdigit())
    if len(digits) < 4:
        return "•••"
    return "•••" + digits[-4:]


def _mask_email(email: Optional[str]) -> Optional[str]:
    if not email:
        return None
    local, _, domain = str(email).partition("@")
    if not domain:
        return "•••"
    shown = local[:2] if len(local) > 2 else local[:1]
    return f"{shown}•••@{domain}"


def _sms_provider() -> str:
    return (os.environ.get("REVALAI_SMS_PROVIDER") or "log").strip().lower()


def _dev_log_enabled() -> bool:
    return os.environ.get("REVALAI_OTP_DEV_LOG", "").strip() in ("1", "true", "True")


# ── Password hashing (stdlib pbkdf2) ──────────────────────────────────────

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _PBKDF2_ITERS)
    return "pbkdf2_sha256${}${}${}".format(
        _PBKDF2_ITERS,
        base64.b64encode(salt).decode(),
        base64.b64encode(dk).decode(),
    )


def verify_password(password: str, stored: Optional[str]) -> bool:
    if not stored:
        return False
    try:
        algo, iters_s, salt_b64, hash_b64 = stored.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(hash_b64)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, int(iters_s))
        return hmac.compare_digest(dk, expected)
    except Exception:
        return False


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ── Users ─────────────────────────────────────────────────────────────────

def create_user(
    *,
    email: Optional[str] = None,
    usn: Optional[str] = None,
    phone: Optional[str] = None,
    password: Optional[str] = None,
    role: str = "student",
    display_name: Optional[str] = None,
    department: Optional[str] = None,
) -> int:
    email = (email or "").strip().lower() or None
    usn = (usn or "").strip().upper() or None
    phone = _normalize_phone(phone) or None
    pw_hash = hash_password(password) if password else None
    now = _iso(_now())
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO users (email, usn, phone, password_hash, role, display_name, department, is_active, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)",
            (email, usn, phone, pw_hash, role, display_name, department, now),
        )
        return int(cur.lastrowid)


def get_user_by_id(user_id: int) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (int(user_id),)).fetchone()
        return dict(row) if row else None


def get_user_by_email(email: str) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", ((email or "").strip().lower(),)).fetchone()
        return dict(row) if row else None


def get_user_by_usn(usn: str) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE usn = ?", ((usn or "").strip().upper(),)).fetchone()
        return dict(row) if row else None


def list_users(role: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        if role:
            rows = conn.execute("SELECT * FROM users WHERE role = ? ORDER BY created_at", (role,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM users ORDER BY created_at").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d.pop("password_hash", None)
            out.append(d)
        return out


def set_user_active(user_id: int, active: bool) -> bool:
    with get_conn() as conn:
        cur = conn.execute("UPDATE users SET is_active = ? WHERE id = ?", (1 if active else 0, int(user_id)))
        return cur.rowcount > 0


def assign_subjects(user_id: int, subjects: List[str]) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM subject_assignments WHERE user_id = ?", (int(user_id),))
        for s in subjects:
            s = str(s).strip()
            if s:
                conn.execute(
                    "INSERT OR IGNORE INTO subject_assignments (user_id, subject) VALUES (?, ?)",
                    (int(user_id), s),
                )


def get_user_subjects(user_id: int) -> List[str]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT subject FROM subject_assignments WHERE user_id = ?", (int(user_id),)
        ).fetchall()
        return [r["subject"] for r in rows]


def user_public(user: Dict[str, Any]) -> Dict[str, Any]:
    """Strip secrets before serialising a user to the client."""
    return {
        "id": user.get("id"),
        "email": user.get("email"),
        "usn": user.get("usn"),
        "phone": user.get("phone"),
        "role": user.get("role"),
        "display_name": user.get("display_name"),
        "department": user.get("department"),
        "is_active": bool(user.get("is_active")),
        "subjects": get_user_subjects(int(user["id"])) if user.get("id") else [],
    }


def bootstrap_admin() -> None:
    """Create the first admin from env on first boot (no-op if users exist)."""
    email = (os.environ.get("REVALAI_ADMIN_EMAIL") or "").strip().lower()
    password = os.environ.get("REVALAI_ADMIN_PASSWORD") or ""
    if not email or not password:
        return
    with get_conn() as conn:
        n = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
    if n:
        return
    create_user(email=email, password=password, role="admin", display_name="Administrator")
    print(f"[auth] Bootstrap admin created: {email}")


# ── Sessions ──────────────────────────────────────────────────────────────

def create_session(user: Dict[str, Any]) -> Tuple[str, datetime]:
    token = secrets.token_urlsafe(32)
    days = _STUDENT_SESSION_DAYS if user.get("role") == "student" else _STAFF_SESSION_DAYS
    expires = _now() + timedelta(days=days)
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO sessions (token_hash, user_id, created_at, expires_at, last_seen_at) VALUES (?, ?, ?, ?, ?)",
            (_hash_token(token), int(user["id"]), _iso(_now()), _iso(expires), _iso(_now())),
        )
        conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (_iso(_now()), int(user["id"])))
    return token, expires


def validate_session(token: Optional[str]) -> Optional[Dict[str, Any]]:
    if not token:
        return None
    th = _hash_token(token)
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM sessions WHERE token_hash = ?", (th,)).fetchone()
        if row is None or row["revoked_at"]:
            return None
        exp = _parse_iso(row["expires_at"])
        if exp is None or exp <= _now():
            return None
        user = conn.execute("SELECT * FROM users WHERE id = ?", (row["user_id"],)).fetchone()
        if user is None or not user["is_active"]:
            return None
        # Throttled last-seen touch (at most once a minute).
        last = _parse_iso(row["last_seen_at"])
        if last is None or (_now() - last).total_seconds() > 60:
            conn.execute("UPDATE sessions SET last_seen_at = ? WHERE token_hash = ?", (_iso(_now()), th))
        return dict(user)


def revoke_session(token: Optional[str]) -> None:
    if not token:
        return
    with get_conn() as conn:
        conn.execute(
            "UPDATE sessions SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
            (_iso(_now()), _hash_token(token)),
        )


def authenticate_staff(email: str, password: str) -> Optional[Dict[str, Any]]:
    user = get_user_by_email(email)
    if user is None or not user.get("is_active"):
        return None
    if user.get("role") == "student":
        return None
    if not verify_password(password, user.get("password_hash")):
        return None
    return user


def authenticate_password(identifier: str, password: str) -> Optional[Dict[str, Any]]:
    """Password auth by email OR USN, for any role that has a password set
    (staff always; students once a password has been issued). OTP remains
    available for students without passwords."""
    ident = (identifier or "").strip()
    if not ident or not password:
        return None
    user = get_user_by_email(ident) or get_user_by_usn(ident.upper())
    if user is None or not user.get("is_active"):
        return None
    if not verify_password(password, user.get("password_hash")):
        return None
    return user


# ── Student OTP ───────────────────────────────────────────────────────────

def _email_code(email: str, usn: str, code: str) -> bool:
    """Email the OTP via SMTP if configured; else dev-log. Returns True if sent/logged."""
    host = os.environ.get("REVALAI_SMTP_HOST", "").strip()
    dev_log = _dev_log_enabled()
    if not host:
        if dev_log:
            print(f"[auth-dev] OTP for {usn} -> {email}: {code}")
            return True
        print(f"[auth] OTP requested for {usn} but SMTP is not configured (set REVALAI_SMTP_HOST); code not emailed.")
        return False
    port = int(os.environ.get("REVALAI_SMTP_PORT", "587") or "587")
    user = os.environ.get("REVALAI_SMTP_USER", "").strip()
    pw = os.environ.get("REVALAI_SMTP_PASS", "")
    sender = os.environ.get("REVALAI_SMTP_FROM", user or "no-reply@revalai.local")
    use_tls = os.environ.get("REVALAI_SMTP_TLS", "1").strip() not in ("0", "false", "False")
    msg = EmailMessage()
    msg["Subject"] = "RevalAI sign-in code"
    msg["From"] = sender
    msg["To"] = email
    msg.set_content(
        f"Your RevalAI sign-in code for USN {usn} is: {code}\n\n"
        "It expires in 15 minutes. If you did not request this, ignore this email."
    )
    with smtplib.SMTP(host, port, timeout=20) as smtp:
        if use_tls:
            smtp.starttls()
        if user:
            smtp.login(user, pw)
        smtp.send_message(msg)
    return True


def _send_sms(phone: str, code: str, usn: str) -> bool:
    """Send an OTP SMS via the configured provider (env REVALAI_SMS_PROVIDER).

    Providers: log (default, dev console), twilio, msg91, webhook. Real sending
    needs provider credentials in env; returns False on any failure so the
    caller can fall back to email/dev-log. Never raises.
    """
    provider = _sms_provider()
    try:
        if provider in ("log", ""):
            print(f"[auth-dev] SMS OTP for {usn} -> {phone}: {code}")
            return True
        if provider == "twilio":
            import urllib.parse
            import urllib.request

            sid = os.environ.get("REVALAI_TWILIO_ACCOUNT_SID", "").strip()
            token = os.environ.get("REVALAI_TWILIO_AUTH_TOKEN", "").strip()
            sender = os.environ.get("REVALAI_TWILIO_FROM", "").strip()
            if not (sid and token and sender):
                print("[auth] Twilio SMS requested but REVALAI_TWILIO_* env is incomplete.")
                return False
            body = urllib.parse.urlencode({
                "To": phone,
                "From": sender,
                "Body": f"Your RevalAI sign-in code is {code}. It expires in 15 minutes.",
            }).encode()
            req = urllib.request.Request(
                f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
                data=body, method="POST",
            )
            creds = base64.b64encode(f"{sid}:{token}".encode()).decode()
            req.add_header("Authorization", f"Basic {creds}")
            with urllib.request.urlopen(req, timeout=20) as resp:
                return 200 <= resp.status < 300
        if provider == "msg91":
            import urllib.parse
            import urllib.request

            authkey = os.environ.get("REVALAI_MSG91_AUTH_KEY", "").strip()
            sender = os.environ.get("REVALAI_MSG91_SENDER", "").strip()
            template_id = os.environ.get("REVALAI_MSG91_TEMPLATE_ID", "").strip()
            mobile = "".join(ch for ch in str(phone) if ch.isdigit())
            if not (authkey and sender and template_id and mobile):
                print("[auth] MSG91 SMS requested but REVALAI_MSG91_* env is incomplete.")
                return False
            qs = urllib.parse.urlencode({
                "template_id": template_id, "mobile": mobile, "otp": code, "sender": sender,
            })
            req = urllib.request.Request(f"https://api.msg91.com/api/v5/otp?{qs}", method="POST")
            req.add_header("authkey", authkey)
            req.add_header("Content-Type", "application/json")
            with urllib.request.urlopen(req, timeout=20) as resp:
                return 200 <= resp.status < 300
        if provider == "webhook":
            import json as _json
            import urllib.request

            url = os.environ.get("REVALAI_SMS_WEBHOOK_URL", "").strip()
            if not url:
                print("[auth] webhook SMS requested but REVALAI_SMS_WEBHOOK_URL is unset.")
                return False
            payload = _json.dumps({"phone": phone, "code": code, "usn": usn}).encode()
            req = urllib.request.Request(url, data=payload, method="POST")
            req.add_header("Content-Type", "application/json")
            secret = os.environ.get("REVALAI_SMS_WEBHOOK_SECRET", "").strip()
            if secret:
                req.add_header("X-Webhook-Secret", secret)
            with urllib.request.urlopen(req, timeout=20) as resp:
                return 200 <= resp.status < 300
        print(f"[auth] Unknown REVALAI_SMS_PROVIDER={provider!r}; falling back to log.")
        print(f"[auth-dev] SMS OTP for {usn} -> {phone}: {code}")
        return True
    except Exception as e:
        print(f"[auth] SMS delivery failed ({provider}): {e}")
        return False


def _deliver_code(user: Dict[str, Any], usn: str, code: str) -> Tuple[Optional[str], Optional[str]]:
    """Pick a channel (SMS > email > dev-log) and deliver. Returns (channel, masked)."""
    phone = (user.get("phone") or "").strip()
    if phone and _send_sms(phone, code, usn):
        return "sms", _mask_phone(phone)
    email = (user.get("email") or "").strip()
    if email and _email_code(email, usn, code):
        return "email", _mask_email(email)
    if _dev_log_enabled():
        print(f"[auth-dev] OTP for {usn}: {code}")
        return "log", None
    return None, None


def request_student_otp(usn: str) -> Tuple[bool, Optional[str], Optional[str], Optional[str]]:
    """Issue an OTP for a student USN via SMS (if phone on file), else email,
    else dev-log. Returns (ok, dev_code_or_none, channel, masked_destination).

    The plaintext code is returned only so tests/dev can read it; the route
    must never expose it in an HTTP response in production.
    """
    usn = (usn or "").strip().upper()
    user = get_user_by_usn(usn)
    if user is None or user.get("role") != "student" or not user.get("is_active"):
        return False, None, None, None
    email = (user.get("email") or "").strip()
    phone = (user.get("phone") or "").strip()
    if not email and not phone:
        return False, None, None, None
    now = _now()
    with get_conn() as conn:
        # Rate limit: challenges in the last hour for this USN.
        recent = conn.execute(
            "SELECT COUNT(*) AS c FROM otp_challenges WHERE usn = ? AND created_at >= ?",
            (usn, _iso(now - timedelta(hours=1))),
        ).fetchone()["c"]
        if recent >= _OTP_MAX_PER_HOUR:
            return False, None, None, None
        # Invalidate older unconsumed challenges for this USN.
        conn.execute(
            "UPDATE otp_challenges SET consumed_at = ? WHERE usn = ? AND consumed_at IS NULL",
            (_iso(now), usn),
        )
    code = f"{secrets.randbelow(1_000_000):06d}"
    code_hash = hashlib.sha256(f"{usn}:{code}".encode()).hexdigest()
    expires = now + timedelta(minutes=_OTP_TTL_MINUTES)
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO otp_challenges (usn, email, code_hash, expires_at, attempts, created_at) VALUES (?, ?, ?, ?, 0, ?)",
            (usn, email, code_hash, _iso(expires), _iso(now)),
        )
    channel, masked = _deliver_code(user, usn, code)
    if channel is None:
        return False, None, None, None
    return True, (code if _dev_log_enabled() else None), channel, masked


def verify_student_otp(usn: str, code: str) -> Optional[Dict[str, Any]]:
    usn = (usn or "").strip().upper()
    code = (code or "").strip()
    if not usn or not code:
        return None
    candidate = hashlib.sha256(f"{usn}:{code}".encode()).hexdigest()
    now = _now()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM otp_challenges WHERE usn = ? AND consumed_at IS NULL ORDER BY created_at DESC LIMIT 1",
            (usn,),
        ).fetchone()
        if row is None:
            return None
        exp = _parse_iso(row["expires_at"])
        if exp is None or exp <= now:
            return None
        if int(row["attempts"] or 0) >= _OTP_MAX_ATTEMPTS:
            return None
        if not hmac.compare_digest(candidate, row["code_hash"] or ""):
            conn.execute(
                "UPDATE otp_challenges SET attempts = attempts + 1 WHERE id = ?", (row["id"],)
            )
            return None
        conn.execute(
            "UPDATE otp_challenges SET consumed_at = ? WHERE id = ?", (_iso(now), row["id"])
        )
    user = get_user_by_usn(usn)
    if user is None or user.get("role") != "student" or not user.get("is_active"):
        return None
    return user


def send_result_ready_email(email: str, usn: str, subject: Optional[str]) -> bool:
    """Best-effort 'your result is approved' notification. Never raises:
    approval must succeed even if mail delivery fails."""
    email = (email or "").strip()
    if not email:
        return False
    host = os.environ.get("REVALAI_SMTP_HOST", "").strip()
    dev_log = os.environ.get("REVALAI_OTP_DEV_LOG", "").strip() in ("1", "true", "True")
    subject_line = subject or "your paper"
    body = (
        f"Your RevalAI result for {subject_line} (USN {usn}) has been reviewed and approved "
        "by your examiner. Sign in with your USN to view your marks and feedback."
    )
    if not host:
        if dev_log:
            print(f"[auth-dev] result-ready email to {email}: {body}")
            return True
        return False
    try:
        port = int(os.environ.get("REVALAI_SMTP_PORT", "587") or "587")
        user = os.environ.get("REVALAI_SMTP_USER", "").strip()
        pw = os.environ.get("REVALAI_SMTP_PASS", "")
        sender = os.environ.get("REVALAI_SMTP_FROM", user or "no-reply@revalai.local")
        use_tls = os.environ.get("REVALAI_SMTP_TLS", "1").strip() not in ("0", "false", "False")
        msg = EmailMessage()
        msg["Subject"] = "RevalAI: your result is ready"
        msg["From"] = sender
        msg["To"] = email
        msg.set_content(body)
        with smtplib.SMTP(host, port, timeout=20) as smtp:
            if use_tls:
                smtp.starttls()
            if user:
                smtp.login(user, pw)
            smtp.send_message(msg)
        return True
    except Exception as e:
        print(f"[auth] result-ready email failed for {usn}: {e}")
        return False
