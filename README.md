# DataLens

DataLens is a commercial and customer analytics application built on the UCI **Online Retail II** dataset (`1,067,371` raw invoice lines across `2009-12-01` to `2011-12-09`). It pairs a reproducible DuckDB analytical pipeline (`staging` -> `cleaning` -> `core` -> `marts`), a leak-guarded `scikit-learn` 90-day purchase-inactivity model, a read-only FastAPI API with generated TypeScript contracts, and a four-view React workbench.

---

## Business Problem

Transactional retail spreadsheets commonly mix valid guest checkouts, credit-note cancellations (`C*` invoices), shipping/fee/manual charges (`POST`, `DOT`, `M`, `AMAZONFEE`), test records (`TEST001`/`TEST002`), bad-debt adjustments (`A*`), zero-price write-offs, and cross-sheet overlap rows into a single table. In Online Retail II specifically:

- `243,007` of `1,067,371` raw rows (`22.77%`) have no `Customer ID` (`226,881` deduplicated paid confirmed-merchandise lines). Dropping them erases almost a quarter of commercial demand; including them or unattributed cancellations inside customer metrics distorts retention, RFM, and churn labels.
- `C`-prefixed credit notes (`8,288` disposition invoices; `7,404` merchandise cancellation invoices) do not reference originating invoice IDs in the source data, so returns cannot be attributed cleanly at the original invoice line.
- The two Excel sheets (`Year 2009-2010` and `Year 2010-2011`) share `22,523` exact 8-column overlap rows in December 2010.

DataLens makes these data-quality boundaries explicit rather than hiding them behind silent row filters. Every metric and view separates **Lens 1 (Transaction Analysis)** across all valid merchandise lines (`1,014,994` paid lines, `£19,699,566.1270` GMS) from **Lens 2 (Identified-Customer Intelligence)** across qualifying identified buyer events (`788,113` lines across `5,852` qualifying accounts and `£17,123,635.9970` spend).

---

## What the Application Does

- **Full-Row Lineage & Cleaning Audit:** Accounts for `100%` of the `1,067,371` raw Excel rows across `13` mutually exclusive disposition categories while preserving raw `source_sheet` and `excel_row` provenance and non-destructive outlier flags (`1,044,848` deduplicated rows + `22,523` overlap duplicates).
- **Dimensional Warehouse & Versioned SQL Marts:** Materializes `core.dim_customer`, `core.dim_product`, `core.dim_date`, `core.fact_invoice_lines`, and pre-aggregated DuckDB marts (`sql/marts/`, `sql/analytics/`) verified by an independent SQL reconciliation checker (`36/36` checks).
- **Interactive Analytics Workbench:** Provides Executive Overview, Revenue & Seasonality, Cohort Retention, and Products & Returns views, with URL-synchronized filters, cohort exploration, product detail, and return-exposure analysis.
- **API Documentation:** Publishes the active FastAPI contract through Swagger UI, ReDoc, and the OpenAPI JSON endpoint. Customer, RFM, segment-builder, and retention-watchlist views and routes are not part of the current application; their analytical marts and pipeline outputs remain available locally.
- **90-Day Purchase-Inactivity Modeling (Offline Batch):** Evaluates temporally stepped, zero-leakage snapshots (`T1`–`T4`, `91`-day intervals) for 90-day inactivity risk (`target_inactive_90d`), explicitly distinguishing temporary dormancy (`17.20%` natural inter-purchase gaps exceed `90` days) from permanent churn.

---

## Technology Stack

| Layer | Technologies | Role |
| :--- | :--- | :--- |
| **Data Pipeline & Warehouse** | Python 3.12+ (verified locally on 3.14.7), Pandas, NumPy, openpyxl, DuckDB (`2.0.1`), SQL | Read-only XLSX ingestion, row cleaning, star schema, and precomputed analytical marts |
| **Statistical & ML Pipeline** | Python `statistics`, SciPy, scikit-learn (`1.9.1`) | Bootstrap CIs, FDR-corrected hypothesis tests, regularized logistic regression baseline & holdout scoring |
| **Backend API & Contracts** | FastAPI, Pydantic v2, Pydantic Settings, Uvicorn | Strictly read-only DuckDB query layer, `/health` & `/health/ready` probes, OpenAPI -> TS codegen |
| **Frontend Workbench** | React 19, TypeScript 6, Vite 8 | Four-view SPA with URL-synchronized filter state, abort-safe data hooks, and SVG charts/heatmaps |
| **Quality & Packaging** | Pytest, Ruff, Prettier, ESLint, GitHub Actions, Docker + Nginx | Automated backend/frontend verification and optional container/reverse-proxy configuration |

---

## Architecture & Data Flow

```text
data/raw/online_retail_II.xlsx  (immutable source workbook; SHA-256 verified)
   │
   ▼  backend/pipeline/ingest.py  ──▶  DuckDB staging.*   (1,067,371 raw rows + run log)
   │
   ▼  backend/pipeline/cleaning.py & outliers.py  ──▶  DuckDB cleaning.*  (13 dispositions, 5,131 SKUs)
   │
   ▼  backend/pipeline/core.py  ──▶  DuckDB core.*        (dim_customer, dim_product, dim_date, fact_invoice_lines)
   │
   ▼  sql/marts/*.sql & sql/analytics/*.sql  ──▶  DuckDB marts.*  (commercial, cohort, RFM, executive summary)
   │
   ├──▶ backend/pipeline/analytics*.py & features.py / modeling.py  ──▶  data/processed/phase6/
   │
   ▼  FastAPI (readonly_duckdb_connection, per-request read_only=True)
   │     └── /health, /health/ready, /api/v1/{overview,revenue,cohorts,products}
   │
   ▼  backend/app/codegen.py  ──▶  frontend/src/types/api.ts  ──▶  React 19 Workbench (/)
```

FastAPI never parses the source `.xlsx` file or writes to DuckDB; online requests open `DATALENS_DUCKDB_PATH` read-only and close the connection after each request so offline ETL refreshes are never blocked by file locks. Architectural decisions and formal metric definitions are documented in [ADR-001](docs/decisions/ADR-001-architecture.md), [ADR-002](docs/decisions/ADR-002-analytics-lenses.md), and the [Phase 4 Metric Dictionary](docs/methodology/phase4_metric_dictionary.md).

---

## Repository Structure

```text
DataLens/
├── .github/workflows/ci.yml        # GitHub Actions CI (backend lint/format/codegen/verify/pytest + frontend checks/build)
├── .env.example                    # Environment configuration template (DATALENS_* variables, no secrets)
├── .gitignore                      # Protects .venv, .env, node_modules, caches, generated DBs/outputs; tracks raw XLSX
├── .dockerignore                   # Excludes local virtualenvs, caches, raw workbook, and DBs from build contexts
├── compose.yaml                    # Optional multi-container backend (read-only DB mount) + Nginx frontend setup
├── pyproject.toml                  # Python project metadata, dependencies, Ruff, and pytest configuration
├── requirements.txt                # Pinned Python dependencies exported from .venv
├── deploy/
│   ├── backend.Dockerfile          # Non-root Python 3.12 container with /health/ready check
│   ├── frontend.Dockerfile         # Node 22 Vite build + Nginx runtime image
│   └── nginx.conf                  # SPA routing, /api & /health proxy pass, and response security headers
├── backend/
│   ├── core/                       # Pydantic Settings (DATALENS_*) and read/write vs read-only DuckDB managers
│   ├── pipeline/                   # Download, SHA-256 verify, staging, cleaning, outliers, core, marts, analytics, ML
│   └── app/                        # FastAPI app factory, read-only repositories, routers, schemas, OpenAPI TS codegen
├── benchmarks/
│   └── run_benchmarks.py           # Reproducible read-only DuckDB & FastAPI ASGI latency benchmark runner
├── sql/
│   ├── marts/                      # Commercial daily/monthly, customer lifetime, cohort retention, executive summary
│   └── analytics/                  # Deterministic RFM customer & segment summary SQL marts
├── frontend/
│   ├── README.md                   # Frontend dev, routing, and build scripts
│   ├── package.json                # React 19, Vite 8, TypeScript 6, ESLint 10, Prettier 3
│   ├── package-lock.json           # Locked npm dependency tree
│   ├── .env.example                # Optional VITE_API_BASE_URL override
│   ├── src/                        # Components, hooks, URL-state utilities, SVG charts, pages & generated api.ts
│   └── tests/                      # Unit, URL-state, rule-compiler & Vite SSR integration tests (node --test)
├── data/
│   ├── metadata/online_retail_II.metadata.json  # Source provenance metadata & locally calculated SHA-256
│   ├── raw/online_retail_II.xlsx                # Immutable source workbook (must remain unmodified)
│   ├── processed/                               # Generated intermediate artifacts (gitignored)
│   └── marts/                                   # Generated DuckDB warehouse & marts (gitignored)
├── docs/
│   ├── project_charter.md          # Scope baseline and business questions
│   ├── roadmap_progress.md         # Master task status across Phases 0–9
│   ├── architecture/               # API docs, frontend architecture, benchmarks, security review, deployment guide
│   ├── decisions/                  # ADR-001 (DuckDB architecture) & ADR-002 (Lens 1 vs Lens 2 scope)
│   ├── methodology/                # Cleaning spec, metric dictionary, statistical analysis & ML reports
│   └── research/                   # Dataset card and Phase 0 data-quality audit
└── tests/                          # Automated backend, reconciliation, leakage, API & integration pytest suites
```

---

## Dataset Provenance & Integrity

- **Source:** Chen, D. (2012). *Online Retail II*. UCI Machine Learning Repository (`https://doi.org/10.24432/C5CG6D`, licensed `CC BY 4.0`).
- **Workbook:** [`data/raw/online_retail_II.xlsx`](data/raw/online_retail_II.xlsx) (`45,622,278` bytes), metadata tracked in [`data/metadata/online_retail_II.metadata.json`](data/metadata/online_retail_II.metadata.json), and schema/stewardship rules detailed in [`docs/research/dataset_card.md`](docs/research/dataset_card.md) and [`docs/research/initial_data_quality_audit.md`](docs/research/initial_data_quality_audit.md).
- **Local Integrity SHA-256:** `bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980`.
- **Integrity Note:** UCI does not publish an official checksum for this workbook. The SHA-256 digest verifies bit-for-bit local consistency after capture (`locally_calculated`), not upstream cryptographic signing. Never edit or overwrite the raw workbook.

---

## Windows 11 Setup from a Clean Checkout

All commands below assume a **Windows PowerShell** terminal at the repository root (`DataLens\`) unless stated otherwise. Requires Python `>=3.12` and Node.js `22+`.

### 1. Configure Local Environment Variables

```powershell
Copy-Item .env.example .env
```

Optional frontend override if the API runs on a non-default host/port:

```powershell
Copy-Item frontend\.env.example frontend\.env.local
```

Supported environment variables (`backend/core/config.py` / `frontend/src/config/env.ts`):

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `DATALENS_ENV` | `development` | Environment label returned by `/health` & `/health/ready` |
| `DATALENS_RAW_XLSX_PATH` | `data/raw/online_retail_II.xlsx` | Source workbook path |
| `DATALENS_METADATA_PATH` | `data/metadata/online_retail_II.metadata.json` | Source checksum metadata JSON |
| `DATALENS_PROCESSED_DIR` | `data/processed` | Pipeline intermediate/ML output directory |
| `DATALENS_MARTS_DIR` | `data/marts` | Analytical database directory |
| `DATALENS_DUCKDB_PATH` | `data/marts/datalens.duckdb` | DuckDB warehouse file |
| `DATALENS_API_HOST` / `DATALENS_API_PORT` | `127.0.0.1` / `8000` | API bind address and port |
| `DATALENS_API_PREFIX` | `/api/v1` | REST route prefix |
| `DATALENS_CORS_ORIGINS` | `["http://127.0.0.1:5173","http://localhost:5173"]` | Allowed browser origins (JSON array) |
| `DATALENS_DEFAULT_MAX_QUERY_ROWS` | `5000` | Upper bound (`1..50000`) for list/timeseries queries |
| `VITE_API_BASE_URL` | `http://127.0.0.1:8000` | Frontend API origin (`/` for same-origin proxy builds) |

### 2. Install Backend Dependencies & Build the Warehouse

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\pip.exe install -r requirements.txt

# Verify source workbook integrity, stage raw rows, build cleaning/core/marts layers
.\.venv\Scripts\python.exe -m backend.pipeline.verify --check
.\.venv\Scripts\python.exe -m backend.pipeline.ingest
.\.venv\Scripts\python.exe -c "from backend.core.db import connect_duckdb; from backend.pipeline.cleaning import run_cleaning_dispositions_on_connection; c = connect_duckdb(); run_cleaning_dispositions_on_connection(c); c.close()"
.\.venv\Scripts\python.exe -m backend.pipeline.outliers
.\.venv\Scripts\python.exe -m backend.pipeline.core
.\.venv\Scripts\python.exe -m backend.pipeline.marts
.\.venv\Scripts\python.exe -m backend.pipeline.validation
```

*(Optional downstream analytics and ML outputs: run `.\.venv\Scripts\python.exe -m backend.pipeline.analytics`, `.\.venv\Scripts\python.exe -m backend.pipeline.analytics_batch2`, `.\.venv\Scripts\python.exe -m backend.pipeline.features`, and `.\.venv\Scripts\python.exe -m backend.pipeline.modeling` after marts complete.)*

### 3. Start Backend & Frontend Servers

Open two PowerShell terminals at the repository root:

**Terminal 1 — FastAPI Backend:**

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload
```

**Terminal 2 — Frontend Workbench:**

```powershell
cd frontend
npm ci
npm run dev
```

Open `http://127.0.0.1:5173` in a browser. The top-left status indicator calls `GET /health`, and analytics pages load from `http://127.0.0.1:8000/api/v1/*`.

For container/reverse-proxy packaging (`deploy/`, `compose.yaml`) and production notes, see [docs/architecture/deployment.md](docs/architecture/deployment.md).

---

## Testing, Linting, Formatting & Builds

### Backend Checks (from repository root)

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m backend.app.codegen --check
.\.venv\Scripts\python.exe -m backend.pipeline.verify --check
.\.venv\Scripts\python.exe -m pytest
```

### Frontend Checks (from `frontend/`)

```powershell
cd frontend
npm run format:check
npm run lint
npm run typecheck
npm test
npm run build
cd ..
```

`backend/app/codegen.py` regenerates `frontend/src/types/api.ts` from the live FastAPI OpenAPI schema (`--check` fails if TypeScript contracts drift). `frontend/.prettierignore` excludes `src/types/api.ts` so codegen output stays deterministic across CI and local machines.

---

## API Documentation & Endpoints

When Uvicorn is running locally on port `8000`:

- **Swagger UI:** `http://127.0.0.1:8000/docs`
- **ReDoc:** `http://127.0.0.1:8000/redoc`
- **OpenAPI JSON:** `http://127.0.0.1:8000/openapi.json`

Core endpoints:

- `GET /health` — Process liveness check (no DuckDB dependency)
- `GET /health/ready` — Readiness probe verifying read-only DuckDB access and latest `mart_refresh_runs` status (`503` if unavailable/not ready)
- `GET /api/v1/overview` — Lens 1 / Lens 2 headline KPIs and full audit ledger reconciliation
- `GET /api/v1/revenue/timeseries` & `/seasonality` — Monthly/daily series (`include_partial`, `active_trading_days_only`) and YoY/weekday seasonality
- `GET /api/v1/cohorts/retention`, `/cohorts/monthly-retention`, `/cohorts/{cohort_year_month}` — Cohort matrix, horizon decay, and single-cohort trajectory
- `GET /api/v1/products`, `/products/{stock_code}`, `/products/returns/summary` — SKU revenue vs. C-cancellation exposure and StockCode taxonomy reconciliation

See [docs/architecture/phase7_batch1_api.md](docs/architecture/phase7_batch1_api.md) for active request/response contracts. The Phase 7 Batch 2 notes document retired endpoints for historical context; they are not part of the live OpenAPI contract.

---

## Benchmark Summary

Measured read-only on `Windows-11-10.0.26300-SP0` (`Python 3.14.7`, `DuckDB 2.0.1`, `16` logical CPUs) over `data/marts/datalens.duckdb` (`126.01 MB`, `1,044,848` fact rows) using `.\.venv\Scripts\python.exe -m benchmarks.run_benchmarks --warmup 3 --runs 15 --json`:

- **Warm DuckDB Mart Reads:** `0.961 ms` median (`mart_rfm_segment_summary`) to `26.539 ms` median (`mart_commercial_daily`, `739` rows); direct `1.04M`-row catalog join runs `30.534 ms` median.
- **FastAPI ASGI Endpoints (cold read-only connection per request):**
  - `GET /health`: `4.107 ms` median (`5.414 ms` p95).
  - Precomputed mart endpoints (`/overview`, `/revenue/*`, `/cohorts/retention`, `/rfm/summary`, `/customers*`, `POST /segments/query`): `48.796–70.008 ms` median (`~44–46 ms` comes from per-request `duckdb.connect(..., read_only=True)` open/close overhead).
  - Live catalog aggregation endpoints (`/products`, `/products?search=85123A`, `/products/returns/summary`): `947.921–1,209.500 ms` median because they aggregate `core.fact_invoice_lines` (`1.04M` rows) dynamically per cold request.

Full methodology, percentiles, and bottleneck notes are in [docs/architecture/performance_benchmarks.md](docs/architecture/performance_benchmarks.md).

---

## Demo & Visual Inspection

No static screenshots are committed to the repository. To demo the remaining features:

1. Confirm the local DuckDB marts are available at the configured `DATALENS_DUCKDB_PATH` (default: `data/marts/datalens.duckdb`).
2. Start FastAPI from the repository root: `.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000`.
3. In a second terminal, start the frontend: `cd frontend; npm run dev`.
4. Open `http://127.0.0.1:5173` and explore Executive Overview, Revenue & Seasonality, Cohort Retention, and Products & Returns from the sidebar.
5. Open `http://127.0.0.1:8000/docs` for Swagger UI, `http://127.0.0.1:8000/redoc` for ReDoc, or `http://127.0.0.1:8000/openapi.json` for the live OpenAPI contract.

---

## Limitations & Scope Notes

- **Unlinked Cancellations:** `C`-prefixed credit notes carry zero foreign links to original invoices in Online Retail II, so product and overview cancellation values report concurrent cancellation exposure rather than matched order refunds.
- **Left & Right Censoring:** The `2009-12` cohort (`16.25%` of buyers, `48.67%` of Lens 2 spend) merges pre-existing and newly acquired accounts before dataset start, and `2011-12` ends mid-month on `2011-12-09 12:50:00` (`9` days).
- **Non-Causal 90-Day Inactivity Model:** Offline ML modeling scores 90-day inactivity probability (`logreg_l2`), not permanent churn certainty; Q4 seasonal buying shifts calibration relative to mid-year cutoffs (documented in [docs/methodology/phase6_batch2_modeling.md](docs/methodology/phase6_batch2_modeling.md)).
- **De-Scoped Power BI Companion:** Power BI artifacts (`Tasks 9.3–9.4`) were removed by project decision so all analytics run directly through DuckDB, FastAPI, and the React UI.
- **Deployment Scope:** Container/Nginx configuration (`deploy/`, `compose.yaml`) is included for Linux/OCI deployment, but Docker Engine was unavailable on the local Windows build host and no external cloud hosting has been provisioned.
- **UI Browser E2E Coverage:** Automated frontend tests cover utilities, URL/filter logic, `apiClient` behavior, and Vite SSR component rendering via `node --test`, rather than a headless Chromium/Playwright runner.

---

## Project Status

All repository-side milestones through Phase 9 (`Tasks 0.1–9.2` and `9.5–9.11`, with `Tasks 9.3–9.4` de-scoped) are complete or release-prepared; see [docs/roadmap_progress.md](docs/roadmap_progress.md) for the complete task ledger.
