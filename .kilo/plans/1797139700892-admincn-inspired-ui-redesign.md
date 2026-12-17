# RevalAI — AdminCN-Inspired UI Redesign (visual port, vanilla stack)

## Goal & constraints
Adopt the AdminCN dashboard language (sidebar shell, KPI cards, bento analytics, monochrome dark surfaces) **adapted to RevalAI** — Teacher/Student dashboards, approval gate, audit workspace, grid view. **Visual/layout only**: no API, behavior, or stack change. Stay vanilla JS + Tailwind CDN, single `index.html`, no build step. All existing section IDs/handlers keep working; functions (`resetToUpload`, `showLibrary`, `setRole`, `showResultsView`, `setViewMode`, `openPaper`, `approveCurrentEvaluation`, …) are reused, not rewritten.

Reference: AdminCN Orders dashboard — collapsible dark sidebar w/ grouped nav, breadcrumb topbar, KPI cards w/ delta chips, bento grid (mini bars, donut goal, progress), near-black monochrome surfaces.

## Design mapping (AdminCN → RevalAI)
| AdminCN element | RevalAI equivalent |
|---|---|
| Sidebar (brand, grouped nav, active pill, collapse) | Left rail: brand block; **Teacher** group (New Evaluation, Saved Papers & Analytics, Re-check Queue w/ count badge); **Student** group (My Results); footer (theme toggle, API Docs). Role-aware items. |
| Topbar (toggle, breadcrumb, actions, avatar) | Slim bar: sidebar toggle, breadcrumb (`Teacher › Saved Papers › {Paper}` updates per view), role switch, palette trigger (⌘K), theme toggle. |
| KPI cards (icon chip + number + delta) | Papers Graded, Avg \|Δ\|, Flagged for Review, API Spend — from `/api/analytics/overview`; delta/context line from real fields only (no fabricated %). |
| Mini bar chart card | Δ histogram (already in overview `delta_histogram`) as CSS bars. |
| Donut goal card | **Approval completion %** (approved-best / total best) — donut via SVG stroke-dasharray. |
| Progress rows (Total Earning style) | Per-subject avg bars + predicate pass-rate bars (restyle existing). |
| Data table | Saved-papers triage table + class register grid (compact rows, status pills). |
| Monochrome dark surfaces | Zinc-950/900 dark (primary), zinc light retained for print/marksheets. |

## Ordered tasks
1. **Repo (tiny):** add `approved_best` count to `get_overview_analytics()` (count of best evals with `approval_status='approved'`) for the donut. No other backend change.
2. **Shell restructure (`index.html`):** replace top `<header>` with `<aside>` sidebar + topbar; wrap existing sections in a content column offset by sidebar width (CSS var `--sidebar-w`, default 260px, icon-rail 72px when collapsed). Keep all section IDs. Sidebar toggle persists (`localStorage`), keyboard-accessible, aria-expanded.
3. **Nav wiring:** sidebar items call existing functions; active-pill follows current view (upload/library/results/student); role switch rebuilds nav groups (Teacher items hidden in Student role). Breadcrumb text updates in `showLibrary`/`showResultsView`/`setRole`/`goBack`.
4. **Teacher home = bento dashboard** (Library view restyled): KPI row (x4), then bento grid — Δ histogram card, approval donut card, predicate heatmap, rubric watchlist, cost card, per-subject progress. Reuse existing endpoints; only presentation changes. Add small inline SVG donut generator (no chart lib).
5. **Audit workspace restyle:** metric cards → KPI style (icon chip + tabular value + Δ chip); keep evidence splitter, thumbnail strip, Cards/Grid, approval controls, back button. No behavior change.
6. **Student dashboard restyle:** same shell; nav = My Results only; progress cards + approved papers in AdminCN card style; keep read-only gate and New badges.
7. **Responsive:** ≥lg full sidebar; md icon rail; <md off-canvas drawer w/ overlay + close on nav. Content stacks; splitter handle hidden on mobile.
8. **Theme polish:** dark-primary zinc (page `#09090B`, cards `#18181B`, borders `#27272A`); light retained (`#F4F4F5`/white). No dotted texture anywhere (guard `background-image:none` in dark). Focus rings + tabular nums retained.

## Validation
- `node --check` extracted JS; served `GET /` contains sidebar/topbar/KPI/donut hooks; all 23 existing suites pass.
- Manual both themes: sidebar collapse persists; breadcrumb correct in each view; KPI values match `/api/analytics/overview`; donut % = approved-best/total-best; upload→grade→approve→student-view flow unbroken; grid/cards, splitter, shortcuts, palette, lightbox still work; mobile drawer opens/closes.
- Regression guard: zero `radial-gradient` (dots), teacher controls hidden in student role, approval 403 gate intact.

## Out of scope
Next.js/React/shadcn migration; new deps/build step; SSE/WebSocket; server-side PDF; annotations/i18n/PWA (from earlier roadmap — separate decisions).
