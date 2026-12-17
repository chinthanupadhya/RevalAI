# RevalAI UI Improvement Plan

## Current State Assessment

The existing UI (`backend/app/static/index.html`) is a **fully functional single-page application** (~2300 lines) with:

- Drag-and-drop multi-image/PDF upload with preview
- 4-step progress tracker (Upload → OCR → Grading → Complete)
- Results dashboard with 4 metric cards (Teacher / RevalAI / Delta / Final)
- Two-column workspace: left = Script Pages / Transcript tabs, right = Question cards
- Fast-jump question pill bar + segmented filter (All / Flagged / MCQ / Theory)
- Synchronized evidence inspector (Script Pages gallery + OCR Transcript)
- Lightbox modal with zoom/pan/navigation for script pages
- Teacher accept/override controls per question (Accept / Quick marks / Manual override)
- Atomic rubric breakdown per question with evidence quotes
- Benchmark rubric key callouts
- Teacher review status badges
- Filter tabs (All / Flagged / MCQ / Theory) + Fast-jump question pill bar
- Lightbox modal with zoom/pan/prev-next navigation
- Toast notifications
- Responsive Tailwind CSS styling with custom design system

**This is already a production-grade assessment UI** - not "extremely simple." The improvements below focus on polish, power-user workflows, collaboration, and extensibility.

---

## Phase 1: Visual Polish & Design System (Week 1-2)

### 1.1 Design Token System
- Extract all colors, spacing, typography, shadows, radii into `design-tokens.json`
- Generate CSS custom properties + Tailwind config from tokens
- Enable theming (light/dark/custom) via CSS variable override

```json
{
  "colors": {
    "neutral": { "50": "#F8F6F1", "100": "#EFEBE2", ... },
    "indigo": { "50": "#EEF2FF", "600": "#4F46E5", ... },
    "amber": { "50": "#FFF9EB", "500": "#F59E0B", ... },
    "emerald": { "50": "#ECFDF5", "500": "#10B981", ... },
    "rose": { "50": "#FFF1F2", "500": "#F43F5E", ... }
  },
  "spacing": { "xs": "4px", "sm": "8px", "md": "16px", "lg": "24px", "xl": "32px" },
  "radius": { "sm": "4px", "md": "8px", "lg": "12px", "xl": "16px", "full": "9999px" },
  "shadows": { "xs": "0 1px 2px rgba(0,0,0,0.05)", "sm": "0 1px 3px rgba(0,0,0,0.1)", "md": "0 4px 6px rgba(0,0,0,0.1)", "lg": "0 10px 15px rgba(0,0,0,0.1)", "xl": "0 20px 25px rgba(0,0,0,0.15)" }
}
```

### 1.2 Dark Mode Support
- Add `data-theme="dark"` toggle in header (persisted to localStorage)
- Define dark variants for all design tokens
- Use CSS `@media (prefers-color-scheme: dark)` as fallback

### 1.3 Typography Scale
- Define fluid type scale with `clamp()` for responsive sizing
- Add variable font (e.g., Inter Variable) for weight flexibility
- Consistent line-heights and letter-spacing per scale step

### 1.4 Micro-interactions & Motion
- Add Framer Motion or native CSS transitions for:
  - Card hover/tap states (scale + shadow)
  - Filter tab transitions (slide indicator)
  - Lightbox zoom/pan (spring physics)
  - Toast enter/exit (slide + fade)
  - Progress step transitions
  - Question card expand/collapse

---

## Phase 2: Power-User Workflows (Week 2-3)

### 2.1 Keyboard Shortcuts (Command Palette)
- `Cmd/Ctrl + K` → Command palette (fuzzy search actions)
- `J/K` / `ArrowDown/Up` → Navigate questions
- `Enter` → Accept verified mark
- `O` → Override mark (focus input)
- `A` → Accept all verified
- `F` → Toggle filter
- `T` → Toggle transcript/pages
- `Z` / `X` → Zoom lightbox in/out
- `←/→` → Navigate lightbox pages
- `Esc` → Close modals / clear selection
- `?` → Show shortcuts help modal

### 2.2 Bulk Actions
- Multi-select questions (checkbox + Shift-click range)
- Bulk accept verified / Bulk override to max / Bulk flag for review
- Bulk export selected to CSV

### 2.3 Advanced Filtering & Sorting
- Multi-select filter chips (Flagged + MCQ + Theory simultaneously)
- Sort questions by: Number / Teacher marks / Suggested marks / Delta / Flag status / Confidence
- Saved filter presets (e.g., "All flagged theory questions")

### 2.4 Question Detail Drawer (vs. Full Card)
- Click question number → slide-over drawer (right side)
- Shows: Full transcript, all images, atomic breakdown, evidence, teacher controls
- Keeps context in question list (no scroll loss)

### 2.5 Split View Enhancements
- Resizable splitter (drag handle between evidence/question panes)
- Collapsible evidence panel (icon-only when collapsed)
- Sync scroll: clicking transcript line → highlights corresponding image region (future)

---

## Phase 3: Data Visualization & Reporting (Week 3-4)

### 3.1 Dashboard Analytics
- Score distribution histogram (Teacher vs RevalAI)
- Discrepancy heatmap (Question × Student)
- Per-predicate performance radar chart
- Budget utilization gauge (real-time)
- Processing time waterfall

### 3.2 Question-Level Visualization
- Sparkline per question: Teacher vs RevalAI across students
- Evidence coverage % per predicate
- Confidence interval visualization

### 3.3 Export & Reporting
- **PDF Report**: Branded, paginated, with cover page, per-question detail, summary stats, signature line
- **CSV/Excel**: Flat (one row per question) + Pivot (Student × Question matrix)
- **JSON**: Full raw payload for downstream processing
- **Batch Export**: Multiple submissions → ZIP with individual PDFs + master CSV

### 3.3 Comparison Views
- Side-by-side: Teacher marks vs RevalAI vs Final (color-coded)
- Diff view: Highlight changed marks on override
- Audit trail: Show all mark changes with timestamp/user

---

## Phase 4: Collaboration & Teacher Workflow (Week 4-5)

### 4.1 Inline Annotations
- Click transcript → add comment (pinned to text range)
- Click image region → add pin annotation
- Threaded replies (teacher ↔ moderator)
- Resolve/unresolve threads

### 4.2 Review Workflow
- "Submit for Review" button → locks marks, notifies moderator
- Moderator queue dashboard (pending / in-review / resolved)
- Approve / Request Changes / Override with reason

### 4.3 Audit Trail
- Immutable log: Every mark change (user, timestamp, before/after, reason)
- Export audit log (CSV)
- Tamper-evident hash chain (optional)

### 4.4 Notifications
- In-app notification bell (real-time via SSE/WebSocket)
- Email digest (daily/weekly)
- Webhook support for external systems (Slack, Teams)

---

## Phase 5: Accessibility & Internationalization (Week 5-6)

### 5.1 WCAG 2.1 AA Compliance
- Semantic HTML5 landmarks (`<main>`, `<nav>`, `<aside>`, `<section>`)
- ARIA labels/roles for all interactive elements
- Focus management (traps in modals, visible focus rings)
- Color contrast ratios ≥ 4.5:1 (all states)
- Keyboard-only navigation (tab order, skip links)
- Screen reader announcements for toasts/status changes (`aria-live`)

### 5.2 i18n Framework
- Extract all strings to `locales/en.json`, `locales/hi.json`, `locales/kn.json`
- `useTranslation()` hook / `t()` function
- RTL support for future languages
- Date/number formatting per locale

---

## Phase 6: Architecture & Performance (Ongoing)

### 6.1 Code Organization
- Split monolithic `index.html` into ES modules:
  ```
  static/
  ├── index.html          (shell)
  ├── main.js             (bootstrap)
  ├── styles.css          (design tokens + utilities)
  ├── components/
  │   ├── UploadZone.js
  │   ├── ProgressTracker.js
  │   ├── MetricsDashboard.js
  │   ├── FilterBar.js
  │   ├── QuestionCard.js
  │   ├── EvidenceInspector.js
  │   ├── LightboxModal.js
  │   ├── ToastContainer.js
  │   └── CommandPalette.js
  ├── hooks/
  │   ├── useSubmission.js
  │   ├── useKeyboardShortcuts.js
  │   └── useTheme.js
  ├── utils/
  │   ├── api.js
  │   ├── date.js
  │   └── export.js
  └── workers/
      └── pdfWorker.js
  ```
- Add Vite or esbuild for dev server + production bundling
- Tree-shaking, code splitting, dynamic imports

### 6.2 Performance
- Virtual scrolling for question list (react-window style)
- Lazy-load images (IntersectionObserver + `loading="lazy"`)
- Service Worker + Cache API for offline-first
- PDF generation in Web Worker (pdf-lib + Comlink)
- Debounced search/filter (300ms)
- Memoization for derived data (memoize-one pattern)

### 6.3 Real-time Updates
- Replace polling with Server-Sent Events (SSE) or WebSocket
- `/api/submissions/{id}/events` stream (status, progress, partial results)
- Optimistic UI updates with rollback on error

---

## Phase 7: Developer Experience & Quality (Ongoing)

### 7.1 Testing
- Unit tests: Vitest (utils, hooks, pure functions)
- Component tests: Playwright Component Testing / @testing-library
- E2E: Playwright (critical paths: upload → process → review → export)
- Visual regression: Percy / Chromatic
- Contract tests: API schema (Zod/OpenAPI)

### 7.2 Linting & Formatting
- ESLint + Prettier + Stylelint
- Husky pre-commit hooks
- TypeScript (gradual migration from JSDoc)

### 7.3 Documentation
- Storybook for component library
- API docs (OpenAPI/Swagger from FastAPI)
- Architecture decision records (ADRs)
- Onboarding guide for new contributors

---

## Technical Stack Recommendations

| Layer | Current | Recommended |
|-------|---------|-------------|
| Framework | Vanilla JS + Tailwind CDN | **React 18 + TypeScript + Vite** (or stay vanilla + esbuild) |
| State | Global variables | **Zustand** (lightweight) or **React Context** |
| Routing | None (SPA) | **TanStack Router** (type-safe) or **Wouter** |
| Data Fetching | Manual `fetch` | **TanStack Query** (caching, deduping, retries) |
| Forms | Manual | **React Hook Form** + **Zod** validation |
| Charts | None | **Recharts** or **Chart.js** |
| PDF | `pdf-lib` (main thread) | **pdf-lib + Comlink (Web Worker)** |
| Icons | Inline SVG | **Lucide React** or **Tabler Icons** |
| Notifications | Custom toast | **Sonner** or **React Hot Toast** |
| Drag & Drop | Native | **@dnd-kit/core** (accessible) |
| Virtual Scroll | None | **@tanstack/virtual** |

> **Decision Point**: Stay vanilla + esbuild (lower bundle, no framework tax) vs. migrate to React + TS (ecosystem, hiring, maintainability). Recommendation: **React + TypeScript + Vite** for long-term maintainability given team size and feature velocity.

---

## Open Questions for Stakeholder Alignment

1. **Framework Migration**: Greenfield React rewrite vs. incremental vanilla → modules? (Impacts timeline 2-4 weeks)
2. **Dark Mode Priority**: Must-have for launch or post-launch?
3. **Real-time (SSE/WS)**: Required for launch? (Backend changes needed)
4. **PDF Generation**: Client-side (current) vs. Server-side (Headless Chrome/Puppeteer)? Server gives perfect pagination but needs infra.
5. **Multi-tenancy**: Single institution now; plan for multi-college deployment?
5. **Offline Support**: Required? (Service Worker adds complexity)
6. **Theming**: Per-institution branding (logo, colors, footer) needed?
7. **Mobile PWA**: Target installable PWA? (Add manifest, SW, splash screens)
8. **Analytics**: Event tracking (PostHog/Plausible) for usage insights?

---

## Prioritized MVP Scope (Next 4 Weeks)

| Week | Focus | Deliverable |
|------|-------|-------------|
| 1 | Design tokens + Dark mode + Module split + esbuild | `design-tokens.json`, `vite.config.ts`, dark toggle, modular entry |
| 2 | Keyboard shortcuts + Command palette + Bulk actions + Splitter | Power-user workflows |
| 3 | PDF export (Worker) + CSV export + Dashboard charts (Recharts) | Reporting MVP |
| 3-4 | WCAG AA audit + Dark mode polish + Keyboard nav | Accessibility baseline |
| 4 | Component split + Vitest + Playwright E2E + CI pipeline | Quality foundation |

**Out of Scope for v1**: Real-time SSE, Annotations/Comments, Multi-tenancy, i18n, PWA, Full React migration (decide first).

---

## Validation Checklist

- [ ] All 23 existing tests pass after each phase
- [ ] Lighthouse Performance ≥ 90, Accessibility ≥ 95, Best Practices ≥ 90
- [ ] Bundle size < 200KB gzipped (JS + CSS)
- [ ] Keyboard-only navigation works end-to-end
- [ ] Screen reader (NVDA/VoiceOver) reads all dynamic content
- [ ] Dark mode renders correctly on all pages
- [ ] PDF export matches on-screen layout (pixel-perfect)
- [ ] Offline: Service worker caches shell + API responses
- [ ] Bundle analysis: No duplicate dependencies, tree-shaking works

---

## File Locations

- **Plan**: `.kilo/plans/1797139700892-ui-improvement-plan.md`
- **Design Tokens** (to create): `backend/app/static/design-tokens.json`
- **UI Source** (to restructure): `backend/app/static/` → `backend/app/static/src/`
- **API Contract**: `backend/app/routers/submissions.py` (OpenAPI from FastAPI)