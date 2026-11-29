# Phase 8, Batch 1 — Frontend Architecture, Responsive Shell & Core Analytics (Tasks 8.1–8.5)

**Status:** Implemented — Pending Independent Acceptance (`frontend/src/`, `frontend/tests/batch1.test.mjs`)
**Scope Covered:** Original Master Roadmap Tasks **8.1**, **8.2**, **8.3**, **8.4**, and **8.5** (Tasks **8.6–8.9** reserved for Batch 2)
**Backend Integration:** Strict read-only consumption of Phase 7 Batch 1 FastAPI contracts via [`frontend/src/types/api.ts`](../../frontend/src/types/api.ts)

---

## 1. Architecture & Dependency Rationale (Task 8.1)

### 1.1 Zero-Bloat Technology Choices

- **No External UI Framework or Third-Party Chart Library Added:** With React `19.3.1`, TypeScript `~6.0.3`, Vite `8.4.0`, and zero pre-existing runtime dependencies beyond `react` / `react-dom`, installing a heavy component library or React 18–era charting dependency was unnecessary and risked React 19 peer conflicts. Instead, Batch 1 implements cohesive CSS design tokens and custom accessible SVG visualization components (`SvgBarChart`, `SvgTimeSeriesChart`, `CohortHeatmap`) with full pointer and keyboard inspection.
- **Native History API Routing (`useAppRoute.ts`):** Client routing between `/`, `/revenue`, and `/cohorts` uses browser `window.history.pushState` and `popstate` listeners without adding a router dependency.
- **Native `node:test` + Vite `ssrLoadModule` Test Runner:** Component and client tests execute offline via Node's built-in test runner and `react-dom/server` (`npm test`) without extra test-framework dependencies.

### 1.2 Folder Structure & Module Responsibilities

```
frontend/
├── .env.example                        # VITE_API_BASE_URL=http://127.0.0.1:8000 default
├── .prettierignore                     # Excludes dist, node_modules, package-lock.json, src/types/api.ts
├── tests/batch1.test.mjs               # Offline unit, API client & SSR component tests
└── src/
    ├── config/env.ts                   # Centralized base URL normalization & API prefix (/api/v1)
    ├── styles/
    │   ├── tokens.css                  # Design tokens (surfaces, inks, accents, typography, spacing, radii, shadows)
    │   └── global.css                  # Responsive shell primitives, tabular numerals, accessible focus rings, tables
    ├── index.css                       # Stylesheet barrel importing tokens.css & global.css
    ├── types/
    │   ├── api.ts                      # Auto-generated Phase 7 OpenAPI TypeScript interfaces (unmodified)
    │   └── navigation.ts               # AppRoute union & route metadata
    ├── utils/
    │   ├── format.ts                   # Currency (£ GBP), integers, percentages, ISO dates, UTC timestamps
    │   ├── charts.ts                   # Zero-anchored linear scale ticks & SVG polyline segment builder
    │   ├── cohorts.ts                  # Cohort matrix cell indexer & accessible retention heatmap palette
    │   └── viewState.ts                # Mutually exclusive invalid-range view phase & drawer a11y selectors
    ├── services/apiClient.ts           # Typed GET client, ErrorResponse envelope parser, AbortSignal support
    ├── hooks/
    │   ├── useApiQuery.ts              # Abort-safe, race-free async fetch hook with retry support
    │   ├── useAppRoute.ts              # URL path synchronization & document title updates
    │   └── useBackendHealth.ts         # Non-blocking /health indicator hook for top bar
    ├── layouts/AppShell.tsx            # Shared sidebar, mobile drawer, top bar, Lens disclosure & health pill
    ├── components/
    │   ├── ui/                         # PageHeader, KpiCard, FilterBar, StateBanner, DataTable, ChartCard
    │   └── charts/                     # SvgBarChart, SvgTimeSeriesChart, CohortHeatmap
    └── pages/
        ├── OverviewPage.tsx            # Task 8.3: Executive Overview
        ├── RevenuePage.tsx             # Task 8.4: Revenue & Seasonality Explorer
        └── CohortsPage.tsx             # Task 8.5: Cohort Retention Explorer
```

---

## 2. Shared Responsive Shell & Design System (Task 8.2)

- **Responsive Breakpoints:** Desktop (`>= 1024px`) renders a persistent dark-slate navigation sidebar alongside a sticky contextual top bar and fluid content area (`max-width: 1360px`); tablet and mobile (`< 1024px`) collapse navigation into an off-canvas drawer toggled via `aria-expanded` / `aria-controls`. Closed mobile drawers apply `inert`, `aria-hidden="true"`, and CSS `visibility: hidden` so hidden links cannot be tabbed or read by assistive tech; opening moves focus into the menu, `Escape`/backdrop/`Close` restore focus to the menu button, and `@media (prefers-reduced-motion: reduce)` disables drawer transitions.
- **Accessibility & Numerical Clarity:** Includes a keyboard skip-to-content link, `:focus-visible` outlines, semantic landmarks (`<aside>`, `<nav>`, `<header>`, `<main>`), `aria-current="page"` navigation states, `tabular-nums` alignment across all KPIs and tables, and live API connectivity feedback (`/health`).
- **Scope Discipline:** Only Batch 1 views are surfaced in interactive navigation so there are zero non-functional buttons or placeholder controls.

---

## 3. Core Analytics Views & API Semantics (Tasks 8.3–8.5)

### 3.1 Executive Overview (Task 8.3 — `GET /api/v1/overview`)

- Renders `OverviewResponse` KPIs verbatim: Lens 1 Gross Merchandise Sales, C-Cancellation Exposure & Rate, Net Merchandise Revenue, Lens 2 Qualifying vs Identified Customer counts, Lifetime Repeat Rate, Lens 1 vs Lens 2 AOVs, Trailing 90-day Active Buyers (distinct from permanent churn), and Unidentified Guest Sales shares.
- Visualizes the revenue bridge via a zero-anchored `SvgBarChart` (`GMS`, negative C-cancellation offset, `Net Revenue`, `Identified Net Revenue`, `Guest GMS`), identification/repeat proportion splits, and the complete audit ledger reconciliation table (including operational charges, positive cancellation exceptions, bad-debt exclusions, and test exclusions).
- Discloses `partial_final_day_disclosed` cutoff timestamp (`max_invoice_timestamp`) via banner and header badges.

### 3.2 Revenue & Seasonality Explorer (Task 8.4 — `GET /api/v1/revenue/timeseries`, `GET /api/v1/revenue/seasonality`)

- Supports every API query parameter (`granularity`: `monthly` | `daily`, `start_date`, `end_date`, `include_partial`, and `active_trading_days_only` enabled strictly for `daily` mode), guarding invalid date bounds client-side (`start_date > end_date`) before issuing requests.
- Separates currency views (`GMS & Net Revenue`, `C-Cancels`) from count metrics (`Orders & Buyers`) to prevent misleading dual-Y scales; marks partial periods cleanly with dashed hollow markers and badges.
- Displays full-month YoY comparisons (`jan_nov_2010_gms` vs `jan_nov_2011_gms`, `q4_sep_nov_*`, `peak_month`, `trough_full_month`) and weekday open-day averages (`avg_gms_per_open_day`) muting `active_days === 0` closed days without omitting them.

### 3.3 Cohort Retention Explorer (Task 8.5 — `GET /api/v1/cohorts/retention`, `GET /api/v1/cohorts/{cohort_year_month}`, `GET /api/v1/cohorts/monthly-retention`)

- Exposes `cohort_start`, `cohort_end` (`YYYY-MM`), `max_period_index` (`M3`..`M24` or all), `include_partial` (default `false`), and `exclude_left_censored_2009_12` filters with client-side range guardrails.
- Displays explicit banners when `left_censored_2009_12_disclosed` or `truncated` (`returned_cells < total_cells`) is true.
- Renders an accessible interactive `CohortHeatmap` (representing unobserved future horizons as `—`, partial `2011-12` observations with dashed amber outlines, and cohort `LC` badges), a pooled `SvgBarChart` horizon decay curve (`horizon_summary`), interactive single-cohort trajectory drilldown (`/cohorts/{cohort_year_month}`), and calendar-month active/returning/trailing-90d trends (`/cohorts/monthly-retention`).

---

## 4. Verification & Local Configuration Notes

- **API Base URL:** Configure `VITE_API_BASE_URL` in `frontend/.env.local` (defaults to `http://127.0.0.1:8000`).
- **Prettier & OpenAPI Codegen Coexistence:** `frontend/.prettierignore` excludes `src/types/api.ts` so Prettier checks (`npm run format:check`) never conflict with `python -m backend.app.codegen --check`.
- **Known Limitations:** `frontend/` has no Playwright/jsdom browser runner configured, so automated tests execute unit logic, abort/race state transitions, and React SSR rendering cleanly in Node rather than live browser DOM events; live browser keyboard/drawer interactions require manual verification in Vite dev/preview mode. Live API integration requires running the FastAPI server separately (`VITE_API_BASE_URL`, default `http://127.0.0.1:8000`). Batch 2 sections (Customers/RFM, Products/Returns, Segment Builder — Tasks 8.6–8.9) remain intentionally deferred.
