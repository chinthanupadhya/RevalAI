# RevalAI — Department-Wide Rollout: Auth Foundation + Incremental Features

## Decisions made
- **Scope:** department-wide, multiple teachers (not single-user).
- **Auth:** local accounts + httpOnly session cookies (stdlib `pbkdf2_hmac` hashing, no new deps; SQLite sessions table for revocation).
- **Students:** passwordless — USN → 6-digit email OTP (15-min, hashed at rest, rate-limited). Requires configurable SMTP (env `SMTP_*`).
- **Staff identities:** admin/HOD, teacher, moderator (email + password). Password reset v1 = admin-assisted.
- **Approval:** single approver per subject (owning teacher publishes; HOD/moderator dept-wide). `pending` state kept for a later large-|Δ| two-person rule. `approved_by` now records the real session user.

## Current state (why this is needed)
Roles are a **client-side toggle only** — anyone can open Teacher view and approve/publish, and any student result is viewable by anyone who knows the USN. The DB (versioned evaluations, approval states, review audit, costs) already holds everything except identity/ownership.

## Data model additions (`db.py` migration, idempotent)
- `users(id, email UNIQUE, usn UNIQUE NULL, password_hash NULL, role[admin|teacher|moderator|student], display_name, department, is_active, created_at, last_login_at)` — students have `password_hash=NULL`, keyed by `usn`, OTP via their institute `email`.
- `subject_assignments(user_id, subject)` — teacher/moderator scoping.
- `sessions(id=token_hash, user_id, created_at, expires_at, last_seen_at, revoked_at)`.
- `otp_challenges(id, usn, email, code_hash, expires_at, attempts, consumed_at, created_at)`.
- Backfill: existing 128 papers unowned → visible to admin/HOD only until claimed (`subject_assignments` empty = unassigned). Bootstrap first admin from `REVALAI_ADMIN_EMAIL`/`REVALAI_ADMIN_PASSWORD` env on first boot if `users` empty.

## Auth flows
- **Staff:** `POST /api/auth/login` → verify pbkdf2 → create session row → `Set-Cookie: session=<token>` (HttpOnly, SameSite=Lax, Secure in prod, 7-day). `POST /api/auth/logout` revokes. `GET /api/auth/me`.
- **Student:** `POST /api/auth/student/request-otp {usn}` → lookup student's email → store hashed OTP → email it → `POST /api/auth/student/verify {usn, code}` → 1-day session cookie. Rate-limit per USN (e.g. 5/hr) + attempt cap (5).
- **CSRF:** require `X-CSRF-Token` (double-submit cookie) on mutating requests.
- **Enforcement (server-side, every protected route):** `get_current_user` dependency → 401 unauthenticated; scope filter by role/subject_assignments → 403 cross-scope; student session → own USN + approved-only (existing gate). **The header role toggle becomes display-only** (server is source of truth); students land in student dash, staff in teacher dash.

## Ordered tasks
1. **Schema + seed/migration** (above) incl. bootstrap-admin and unowned-paper handling.
2. **Auth service** (`services/auth.py`): hash/verify (pbkdf2), session create/validate/revoke, OTP generate/hash/verify + SMTP send (stdlib `smtplib`), rate limiting. No OpenAI/API spend.
3. **Auth routes** (`routers/auth.py`): login/logout/me, student OTP request/verify, admin user CRUD + bulk student import (CSV: usn,email,name,role), subject assignment mgmt. Register in `main.py`; protect existing routers (`submissions`, `analytics`, `subjects`) with dependencies + scope filters in `repository.py` queries.
4. **Frontend gate:** unauthenticated → login screen (staff form / student OTP tabs); header shows user + role + Logout; remove manual role-switch authority; keep dashboards otherwise identical.
5. **Approval ownership:** `set_approval_status` records session user as `approved_by`; batch approve scoped to caller's subjects; audit `reviews` gain actor (user id/email).
6. **Teacher throughput:** batch re-evaluate (subject queue + progress), auto-approve sweep (rule: `only-if |Δ| ≤ T AND min-confidence ≥ C`, as an explicit admin/teacher-triggered action producing an audit entry, never silent).
7. **Rubric authoring UI:** edit predicates/weights/benchmarks per question with versioning (snapshot JSON + history), wired to `rubrics/*.json` load path.
8. **Student extras:** server-side official marksheet PDF (`reportlab`, already a dep) at `GET /api/student/{usn}/marksheet.pdf`; revision side-by-side (their answer vs benchmark per predicate); email on approve/re-check-resolved (reuse SMTP/OTP patterns).
9. **Discovery/trust (fast follows):** FTS5 transcript search (`GET /api/search?q=` scoped), tamper-evident audit export (hash-chained CSV).

## Risks / dependencies
- **SMTP is on the critical path** for student OTP (institute relay approval, deliverability). Fallback if mail is blocked: admin-issued one-time codes shown in class (same challenges table, manual delivery) — spec the fallback now.
- Existing 23 tests use unauthenticated TestClient → add a test auth fixture (create session in setUp) rather than weakening enforcement.
- Cookie/CSRF correctness on the single-file frontend (ensure `fetch` sends cookies: same-origin default is fine; mutation helper adds CSRF header).
- Bulk student provisioning hygiene: inactive/graduated accounts, duplicate USN/email handling.

## Validation
- Auth: staff login wrong/right password, logout revocation, session expiry; student OTP happy path + expiry + attempt limit + wrong-USN 403; cross-teacher approve attempt → 403; unauthenticated → 401 on protected routes.
- Migration: fresh DB boots with bootstrap admin; existing 128 papers load and are HOD-visible only.
- Regression: all 23 suites pass (with auth fixtures); JS syntax check; upload→grade→approve→student-view flow intact in both themes.
- No OpenAI spend in any validation (auth/analytics paths are DB-only).
