# RevalAI — Formal SaaS UI Redesign (Foolproof Plan)

## Diagnosis (why it looks bland + the "star wars" dots)

1. **White dots in dark mode (bug):** `index.html:56` paints `background-image: radial-gradient(#D5CEBF 0.85px, transparent 0.85px)` on `<body>` — a light dotted texture. My dark-mode override darkened `background-color` but never touched `background-image`, so light dots glow on black. **Fix is mandatory and trivial: delete the dotted texture entirely** (it also fights the clean SaaS look in light mode).
2. **Why it reads "bland":** the palette is warm cream/stone (`#F8F6F1`, `#D5CEBF`, `#78716C`, `#EAE5DC`) with a dotted paper texture, mixed warm grays, and many similar-tone surfaces. There is no strong neutral scale, no clear primary-action color hierarchy, and type/spacing are ad-hoc. It looks like a default template, not a designed product.

## Design Decisions (confirmed with user)

- **Direction:** Modern Corporate SaaS (Linear/Stripe-grade): clean **slate/zinc neutrals**, all-sans typography, subtle 1px borders, restrained shadows, one clear primary (indigo).
- **Density:** Comfortable & spacious (generous padding, larger targets, 1.6–1.7 line-height in reading panes).
- **Constraint:** No framework migration, no build step. Stay vanilla + Tailwind CDN. All functionality (Teacher/Student dashboards, approval gate, Cards/Grid, shortcuts, palette, splitter, export) must keep working identically — this is a **visual reskin only**.

---

## Step 0 — Kill the dots (do first, independently shippable)

- Delete `background-image: radial-gradient(...)` from the `body` rule (line ~52–58). Replace with a flat background color.
- In `html.dark body`, also set `background-image: none` as a belt-and-braces guard so no dark-mode regression can reintroduce it.
- Verify: dark mode page background is a flat, uniform dark surface with zero dots.

## Step 1 — Neutral palette token swap (scripted, verifiable)

The file uses ~95 hexes, but only the **warm stone/cream family** needs remapping; semantic emerald/rose/amber/indigo stay. Perform a **programmatic find/replace** of each old hex → new hex across `index.html` (including inside my `html.dark` override selectors, which reference class names like `.bg-\[\#F8F6F1\]` — these must be renamed to match the new classes). Suggested mapping:

| Role | Old (warm) | New light | New dark (override target) |
|---|---|---|---|
| Page bg | `#F8F6F1` | `#F4F4F5` (zinc-100) | `#09090B` (zinc-950) |
| Card surface | `#FCFAF7` | `#FFFFFF` | `#18181B` (zinc-900) |
| Inset/chip | `#EAE5DC`, `#E3DDD1`, `#EAE5DB` | `#F4F4F5` (zinc-100) | `#27272A` (zinc-800) |
| Inset deep | `#EFEBE2`, `#F5F5F4`, `#EFECE6`-family | `#FAFAFA` (zinc-50) | `#111113` |
| Border | `#D5CEBF`, `#D8D1C2` | `#E4E4E7` (zinc-200) | `#27272A` (zinc-800) |
| Border strong | `#C5BDAC`, `#D2CABA`, `#D8D0BF` | `#D4D4D8` (zinc-300) | `#3F3F46` (zinc-700) |
| Text primary | `#1C1917` | `#18181B` (zinc-900) | `#FAFAFA` (zinc-50) |
| Text secondary | `#57534E` | `#52525B` (zinc-600) | `#D4D4D8` (zinc-300) |
| Text muted | `#78716C` | `#71717A` (zinc-500) | `#A1A1AA` (zinc-400) |
| Text faint | `#44403C` | `#3F3F46` (zinc-700) | `#E4E4E7` (zinc-200) |
| Dark button | `#292524` | `#18181B` (zinc-900) | `#FAFAFA` bg + `#18181B` text |
| Indigo tint bg | `#EEF2FF` | `#EEF2FF` (keep) | `#1E1B4B`-family dark indigo |
| Indigo border | `#C7D2FE` | `#C7D2FE` (keep) | `#4338CA` |
| Status tints | emerald/rose/amber families | keep hues, neutralize warmth (e.g. `#ECFDF5`, `#FEF2F2`, `#FFF9EB`) | deepened equivalents (already in overrides; retune to zinc-dark) |

**Method (foolproof):** write a one-off Python script that (a) counts occurrences, (b) replaces old→new hex strings globally, (c) asserts zero remaining old warm hexes in class attributes. Run it, then eyeball-verify. Named Tailwind palette classes (`indigo-600`, `emerald-500`, `rose-600`, `amber-500`, `zinc-*`) need no change.

## Step 2 — Rework dark mode on the new palette

- Update every `html.dark` override selector to the **new** class names produced by Step 1, with zinc-dark targets (table above).
- `.surface-card` → `#18181B` bg, `#27272A` border; `.inset-well` → `#09090B` bg; `body` → `#09090B` + `background-image:none`.
- Scrollbars: light track `#E4E4E7`/thumb `#A1A1AA`; dark track `#18181B`/thumb `#3F3F46`.
- Script-page `<img>` backgrounds stay white (paper is white) in both modes — intentional.

## Step 3 — Typography & formality details

- Load **Inter** (400/500/600/700/800) via Google Fonts; `font-family` on body; headings `tracking-tight`.
- `font-feature-settings: "tnum"` (tabular numerals) on all marks/metrics/tables so numbers align — critical for a marks grid.
- Standardize the scale: page title 24/800, section headers 13/700 uppercase-tracking, body 14, small 12, mono 12 for IDs/marks. Remove one-off sizes (`text-[11px]` sprawl) by mapping to the nearest step.
- Focus rings everywhere: `focus-visible:ring-2 ring-indigo-500/40` + `outline-none` — the "polished" signal users feel even if they can't name it.

## Step 4 — Component polish pass (surface by surface)

- **Header:** flat white/zinc bar, hairline bottom border, no gradient logo block (flat indigo-600 square, white glyph). Role segmented control + theme toggle aligned to a 40px control height.
- **Metric cards:** white surface, 1px zinc-200 border, label (11px uppercase zinc-500) / value (28px extrabold tabular) / caption. Delta: emerald if |Δ|<0.5, amber if ≥0.5. No tinted card backgrounds (the current blue/green/cream tints are what reads "bland template").
- **Question cards:** white, `rounded-xl`, 1px border, hover shadow-sm lift only. Status as a **dot + label** (not tinted pills). Atomic rows: left status bar (emerald/amber/rose 2px), monospace evidence, tabular marks chip.
- **Grid table:** zinc-50 header row, zebra `hover`, right-aligned numeric columns, sticky header under the filter bar.
- **Library:** same table language; approval badges as small filled pills (emerald=approved, amber=pending, zinc=draft). Analytics bars: indigo (subject) / amber (question) on zinc-100 track.
- **Buttons:** one primary style per tier — Primary (indigo-600), Dark (zinc-900), Secondary (white + zinc-200 border), Ghost (zinc-100 hover), Danger (rose-600). Uniform `rounded-lg`, 36px height, `active:scale-[.98]`.
- **Modals/palette/lightbox:** white/zinc-900 surfaces, `shadow-xl`, `rounded-2xl`, backdrop `bg-zinc-950/60 backdrop-blur-sm`.
- **Empty/loading/error states:** consistent icon + message + action pattern (no bare text).

## Step 5 — Density & spacing normalization

- Page container `max-w-7xl`, section padding `p-6 sm:p-8`, card gaps `gap-4/6`, control heights 36–40px.
- Evidence pane transcript `leading-relaxed` (1.7) at 13px mono; question cards `p-5 sm:p-6`.
- Splitter handle: 8px hit area, zinc-300 grip dots → indigo on hover/drag; persists width (already implemented — restyle only).

## Explicitly out of scope
- React/TS migration, SSE/WebSocket, server-side PDF, annotations, i18n, PWA — unchanged from the prior plan; they need separate decisions.
- Any behavior/API change. This plan is **visual only**; every onclick/handler/endpoint stays identical.

## Validation (must all pass before retry)
1. `node --check` on extracted JS — syntax OK.
2. `python3 -m py_compile` on touched Python (none expected) + full suites: DEV/AAM/OOM/multimodal **23/23**.
3. Served page (`GET /`) contains new palette classes; zero occurrences of the old warm hexes (`#F8F6F1`, `#D5CEBF`, `#FCFAF7`, `#EAE5DC`, `#1C1917`, `#78716C`, `#292524`) in class attributes.
4. Manual checklist (both themes): no dots anywhere; role toggle switches; student mode hides all teacher controls; Cards⇄Grid toggles; approval badges correct; lightbox images true-color; palette/shortcuts/modals legible; focus rings visible via Tab.
5. Contrast: body text ≥ 4.5:1, large text ≥ 3:1 in both themes (spot-check zinc-500 on white, zinc-400 on zinc-950).
