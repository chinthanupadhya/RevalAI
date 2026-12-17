# RevalAI — Feature Roadmap: Teacher Analytics + Student Insight (both in one pass)

## Context (data already available, nothing speculative)
The SQLite store (`data/revalai.db`) already captures everything these features need:
`papers` (student/usn/subject/pages), `evaluations` (versioned, totals, `cost_usd`, `approval_status`, `is_best`),
`question_results` (per-question teacher/AI/final marks, flag, discrepancy), `atomic_breakdowns`
(per-predicate earned/fraction/passed), `reviews` (accept/override audit). Existing endpoints:
`/api/analytics/papers|evaluations|overview|questions|student/{usn}`, approve/best/reevaluate.
**No new pipeline/VLM work — this is aggregation + presentation over stored data.**

## Decisions locked
- Scope: **both dashboards in one pass** (teacher analytics/queue + student insight).
- Notifications v1: **in-app only** (student "new since last visit" badge via localStorage last-seen timestamp; no email/SMS infra).
- Student re-check: lightweight flag table feeding the teacher queue; no chat/threading in v1.
- Percentile/rank: computed within (subject) cohort from best-approved finals.

---

## Teacher features

### T1. Class analytics dashboard (Library view, top section)
- Per-question difficulty table: avg teacher vs AI vs |Δ|, n, flagged % (extend `get_question_analytics`).
- **Predicate failure heatmap:** from `atomic_breakdowns`, per-predicate pass-rate + avg fraction across best evaluations → worst predicates highlighted. New repo fn `get_predicate_analytics(subject=None)`.
- Δ distribution histogram (CSS bars): buckets 0, 0.5, 1, 2, 3, 5+.
- Percentile strip per subject (min/p25/median/p75/max of final totals).

### T2. Triage + approval queue
- Papers list sortable by |Δ| desc (worst first); filter chips by approval status (Draft/Pending/Approved).
- Multi-select + **batch approve/publish** (new endpoint `POST /api/analytics/evaluations/batch-approval {ids[], status}` → loops `set_approval_status`). Approve also sets best (existing rule).
- Pending count badge in header.

### T3. Class register export
- `GET /api/analytics/register?subject=` → USN × question matrix (final marks), ordered by USN. UI "Export Register CSV" in library (reuse `downloadCsv`).

### T4. Rubric health signals
- Override frequency per question/predicate from `reviews` + teacher-vs-AI gaps: "most-overridden questions" list. New repo fn `get_override_analytics()`.
- Surface in analytics view as "Rubric watchlist".

### T5. Cost dashboard
- Spend by subject + last-7-days volume from `evaluations.cost_usd`; cap headroom vs $0.20/script, $2 run, $5 day. Extend `get_overview_analytics`.

## Student features (approved-only, read-only — existing gate)

### S1. "Why this mark?" explainer (per question, in student audit view)
- Plain-language block under each question: benchmark expected (short) → you wrote (quoted transcript) → predicates missed with deduction reasons (from `atomic_breakdown.deduction_explanation`, already stored; fall back to description gap). No override controls (already hidden in student role).

### S2. Model-answer reveal
- Show `correct_model_answer` per question in student view (already in payload; just render it — teacher-only gating removed for approved papers).

### S3. Personal progress
- `GET /api/analytics/student/{usn}/progress` → papers over time (subject, final, Δ), weakest topics/predicates (lowest avg fraction from atomic rows), cohort percentile per paper. Student dashboard cards + trend bars.

### S4. Request re-check
- New table `student_flags (id, evaluation_id, question_no, reason, status[open/resolved], created_at)`.
- `POST /api/analytics/student/{usn}/flags {evaluation_id, question_no, reason}` (approved evals only); teacher sees open flags in triage queue; `POST /api/analytics/flags/{id}/resolve`.

### S5. Downloadable marksheet
- Student-view "Download Marksheet" → print stylesheet already exists; add a clean marksheet layout (student header, per-question table, totals, approval stamp) via `@media print` + `window.print()`. (Server PDF deferred.)

## Shared
- **Audit trail viewer:** per-paper timeline from `reviews` (action, marks, reason, timestamp) — teacher view; read-only in student view ("Examiner adjustments").
- **New-result badge:** student dashboard marks papers approved after last-seen timestamp as "New".

---

## Ordered implementation tasks
1. **Repo aggregations** (`repository.py`): `get_predicate_analytics`, `get_override_analytics`, `get_cost_analytics`, `get_register(subject)`, `get_student_progress(usn)`, `create_student_flag`, `list_student_flags`, `resolve_student_flag`, `batch_set_approval(ids,status)`; extend `get_overview_analytics` (histogram buckets, percentiles). Add `student_flags` table + index in `db.py` schema/migration.
2. **Endpoints** (`routers/analytics.py`): `GET /analytics/predicates`, `GET /analytics/overrides`, `GET /analytics/costs`, `GET /analytics/register`, `GET /analytics/student/{usn}/progress`, `POST /analytics/evaluations/batch-approval`, `POST /analytics/student/{usn}/flags`, `GET /analytics/flags`, `POST /analytics/flags/{id}/resolve`. Guard student-flag writes to approved evals.
3. **Teacher UI**: analytics sections in Library (heatmap + watchlist + cost), triage sort/filter + multi-select batch approve, register export button, flags queue panel.
4. **Student UI**: explainer block + model-answer block in audit cards (student role), progress cards on student home, "Request re-check" per question, marksheet print button + print CSS, "New" badges.
5. **Audit trail**: timeline component in paper detail (both roles, role-appropriate).

## Validation
- TestClient: each new endpoint returns sane shapes on the imported 128-paper dataset; batch-approve flips statuses; student flag write rejected for unapproved eval (403), accepted when approved; register matrix row/col counts match papers×questions.
- JS syntax check; served-page element check; all 23 existing suites pass.
- Manual: teacher triage sorts worst-Δ first; student sees explainer + model answer only post-approval; override controls absent in student role.

## Out of scope (explicit)
Email/SMS notifications, chat threading, server-side PDF generation, React migration, SSE/WebSocket.
