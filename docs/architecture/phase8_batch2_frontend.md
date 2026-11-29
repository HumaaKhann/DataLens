# Phase 8, Batch 2 — Customer Intelligence, Product/Return Explorer, Segment Builder & Cross-App Integration (Tasks 8.6–8.9)

**Status:** Implemented — Pending Independent Acceptance (`frontend/src/`, `frontend/tests/batch2.test.mjs`)
**Scope Covered:** Original Master Roadmap Tasks **8.6**, **8.7**, **8.8**, and **8.9** (builds on [Phase 8 Batch 1 Architecture](./phase8_batch1_frontend.md))
**Backend Integration:** Strictly read-only consumption of Phase 7 Batch 1 & Batch 2 FastAPI contracts via [`frontend/src/types/api.ts`](../../frontend/src/types/api.ts) without modifying backend semantics

---

## 1. Functionality Implemented (Tasks 8.6–8.9)

### 1.1 Customers & RFM Intelligence (Task 8.6 — [`CustomersPage.tsx`](../../frontend/src/pages/CustomersPage.tsx))
- **RFM Segment Overview (`GET /api/v1/rfm/summary`):** Displays qualifying vs non-qualifying identified buyer totals, a revenue-by-segment `SvgBarChart`, and interactive segment summary rows whose buttons toggle the directory `rfm_segment` filter directly.
- **Customer Directory (`GET /api/v1/customers`):** Exposes non-PII `qualifying_only`, `country`, `rfm_segment`, `repeat_only`, `active_trailing_90d`, `min_spend`/`max_spend` (validated client-side against inverted bounds), `sort_by`, `sort_order`, and shared `PaginationBar` (`page`, `page_size`).
- **Non-PII Customer Profile (`GET /api/v1/customers/{customer_id}`):** Triggered via row selection or direct numeric `Customer ID lookup` (`?customerId=...`), presenting paid spend, net revenue, C-cancellation counts/value, operational charges, nullable `active_span_days`, repeat indicators, RFM score decomposition (or explicit exclusion note for non-qualifying accounts), and direct cross-navigation to `/cohorts`.
- **Contract Limitation Note:** Because customer accounts contain zero PII and `/api/v1/customers` does not provide a fuzzy text search parameter, directory discovery uses exact `Customer ID` lookup alongside structured RFM, country, spend, and activity filters.

### 1.2 Product Performance & Return Explorer (Task 8.7 — [`ProductsPage.tsx`](../../frontend/src/pages/ProductsPage.tsx))
- **Returns & C-Cancellation Overview (`GET /api/v1/products/returns/summary`):** Separates Lens 1 merchandise GMS from unlinked `C*` credit-note cancellation exposure, exposes `min_lines` / `min_gms` / `include_partial_monthly` parameters, surfaces `terminology_limitation_note`, renders the monthly C-cancellation trend (`SvgTimeSeriesChart`), displays the StockCode taxonomy reconciliation table (isolating merchandise from operational codes, writeoffs, bad debt, and tests), and offers tabbed SKU spotlights (`Top Revenue`, `Top C-Cancels`, `High Cancel Ratio`).
- **Product Catalog Explorer & SKU Detail (`GET /api/v1/products`, `GET /api/v1/products/{stock_code}`):** Supports `search` (preserving backend wildcard escaping), `merchandise_only`, `start_date`/`end_date` (client-validated range guard), `min_paid_lines`, `min_gms`, `negative_net_only`, sorting, and `PaginationBar`. Selecting any StockCode (`?stockCode=...`) loads SKU-level GMS/cancellation/net-revenue KPIs, `writeoff_lines`, and chronological `monthly_series`.

### 1.3 Segment Builder & Retention Watchlist (Task 8.8 — [`SegmentsPage.tsx`](../../frontend/src/pages/SegmentsPage.tsx))
- **Retention Watchlist Presets (`GET /api/v1/rfm/summary` + `POST /api/v1/segments/query`):** Provides transparent watchlist cohorts strictly backed by Phase 4/5 metrics (no invented churn probabilities or predictive heuristics): *Dormant Repeat Buyers (Trailing 90d+)*, *High-Spend Lapsed (>90d Recency, ≥£500)*, *Cancellation-Exposed Repeat Buyers*, plus per-RFM-segment trailing-90d inactivity inspection buttons.
- **Interactive Segment Rule Builder (`GET /api/v1/segments/schema` + `POST /api/v1/segments/query`):** Dynamically derives allowlisted fields (`19`), per-type operators, and rule/list caps (`15` rules, `50` list items) from live schema metadata, compiles and validates client rules cleanly in [`viewState.ts`](../../frontend/src/utils/viewState.ts), displays matched cohort KPIs and `top_countries` `SvgBarChart`, and lets analysts jump directly from any matched row into `/customers?customerId=...`.

### 1.4 Cross-App URL State & Unified Lifecycle Integration (Task 8.9)
- [`urlState.ts`](../../frontend/src/utils/urlState.ts) and upgraded [`useAppRoute.ts`](../../frontend/src/hooks/useAppRoute.ts) synchronize filters, search terms, sorting, pagination, presets/rules, and detail selections (`customerId`, `stockCode`, `cohort`) across **all** explorer pages (`/revenue`, `/cohorts`, `/customers`, `/products`, `/segments`) with `history.pushState`/`replaceState` and `popstate` Back/Forward restoration.
- All views share `useApiQuery` (`AbortController` cancellation, out-of-order response protection, key-scoped stale-data suppression), mutually exclusive `resolvePagedListViewPhase` / `resolveRevenueViewPhase` / `resolveCohortViewPhase` states, and the responsive `AppShell` navigation menu.

---

## 2. Verification & Limitations

- Verified offline unit, URL-serialization, rule-compilation, API-client (`GET`/`POST`), and Vite SSR component rendering via [`frontend/tests/batch1.test.mjs`](../../frontend/tests/batch1.test.mjs) and [`frontend/tests/batch2.test.mjs`](../../frontend/tests/batch2.test.mjs), plus TypeScript (`tsc -b --noEmit`), ESLint (`eslint .`), Prettier (`prettier --check .`), Vite production build (`npm run build`), OpenAPI parity (`backend.app.codegen --check`), and a live FastAPI probe across all Batch 1 + Batch 2 routes.
- Interactive DOM browser clicks/keyboard tests remain subject to manual verification in Vite dev/preview mode against the running FastAPI backend because no browser test runner (Playwright/jsdom) is configured in `frontend/`.
