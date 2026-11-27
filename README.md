# DataLens — Commercial & Customer Intelligence Workbench

- **Last updated:** 2026-11-26
- **Current Stage:** Phase 2 — Acquisition, Verification & DuckDB Staging Complete (Tasks 2.1–2.8; Phase 3 Not Started)

DataLens is a full-stack commercial and customer intelligence application built on the UCI **Online Retail II** dataset (`1,067,371` raw rows across `2009-12-01` through `2011-12-09`), designed around audited data lineage, precomputed DuckDB marts, two explicit analytical lenses (**Transaction Analysis** vs. **Identified-Customer Intelligence**), a typed FastAPI/Pydantic API, a React/TypeScript workbench, and a supporting 90-day purchase-inactivity risk model.

---

## Repository Structure

```text
DataLens/
├── .env.example                    # Local environment configuration template (no secrets)
├── .gitignore                      # Protects .venv, .env, node_modules, caches, marts; keeps raw workbook
├── pyproject.toml                  # Python metadata, dependency bounds, pytest & Ruff configuration
├── requirements.txt                # Exact pinned Python dependencies from .venv
├── README.md
├── backend/
│   ├── app/
│   │   ├── main.py                 # FastAPI application factory (create_app) & ASGI entry point
│   │   └── routers/
│   │       └── health.py           # GET /health readiness endpoint
│   ├── core/
│   │   ├── config.py               # Shared Pydantic Settings configuration (DATALENS_* env vars)
│   │   └── db.py                   # On-demand DuckDB connection helpers (no import-time connection)
│   └── pipeline/
│       ├── audit.py                # Reproducible StockCode evidence & customer metric audit CLI
│       ├── download.py             # Official UCI archive downloader with validation & overwrite guard
│       ├── ingest.py               # Transactional workbook-to-DuckDB staging orchestrator & CLI
│       ├── staging.py              # DuckDB staging schema, typed batch loads & run logs
│       ├── verify.py               # SHA-256 integrity verification and source metadata recorder
│       └── workbook.py             # Read-only workbook schema validation & streaming batch reader
├── frontend/
│   ├── README.md                   # Frontend-specific commands
│   ├── package.json                # React 19, Vite 8, TypeScript 6, ESLint 10, Prettier 3
│   ├── package-lock.json           # Locked npm dependency tree
│   ├── tsconfig*.json              # Strict TypeScript configurations
│   ├── eslint.config.js            # ESLint flat config
│   ├── .prettierrc                 # Prettier config
│   └── src/                        # Minimal starter workbench UI
├── data/
│   ├── metadata/
│   │   └── online_retail_II.metadata.json  # Official UCI provenance & locally calculated SHA-256
│   ├── raw/online_retail_II.xlsx   # Immutable source workbook (must not be modified)
│   ├── processed/                  # Generated intermediate outputs (gitignored)
│   └── marts/                      # Generated DuckDB marts (gitignored)
├── docs/
│   ├── project_charter.md
│   ├── roadmap_progress.md         # Master Phase 0–2+ progress record
│   ├── decisions/
│   │   ├── ADR-001-architecture.md
│   │   └── ADR-002-analytics-lenses.md
│   ├── methodology/
│   │   └── cleaning_policy.md
│   └── research/
│       ├── dataset_card.md
│       └── initial_data_quality_audit.md
└── tests/                          # Automated backend, pipeline, and invariant tests
```

---

## Configuration (`.env`)

Configuration is environment-driven via `backend/core/config.py` (`Settings`, `DATALENS_` prefix) with safe local defaults:

```powershell
Copy-Item .env.example .env
```

All paths (`DATALENS_RAW_XLSX_PATH`, `DATALENS_METADATA_PATH`, `DATALENS_PROCESSED_DIR`, `DATALENS_MARTS_DIR`, `DATALENS_DUCKDB_PATH`) resolve relative to the repository root unless an explicit path override is provided. Never commit `.env` or real credentials.

---

## Backend Setup & Commands (Windows PowerShell)

DataLens uses a local virtual environment (`.venv`) with pinned dependencies in `requirements.txt` and compatible version ranges (`requires-python = ">=3.12"`) in `pyproject.toml`.

> **Environment Verification Note:** The existing `.venv` on **Python 3.14.7** has been verified via dependency imports, Ruff checks, and `pytest` against `requirements.txt`. An independent end-to-end reinstall from `requirements.txt` into a separate fresh virtual environment has not yet been tested.

### Install Dependencies

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\pip.exe install -r requirements.txt
```

### Run FastAPI Development Server

```powershell
.\.venv\Scripts\uvicorn.exe backend.app.main:app --host 127.0.0.1 --port 8000 --reload
```

Verify health endpoint: `GET http://127.0.0.1:8000/health`.

### Run Backend Tests, Linter, and Formatter

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\ruff.exe check backend tests
.\.venv\Scripts\ruff.exe format --check backend tests
```

*(macOS / Linux test equivalent: `.venv/bin/python -m pytest`)*

### Official Dataset Download & Verification (Phase 2 — Tasks 2.1–2.2)

```powershell
# Verify existing workbook size & SHA-256 against data/metadata/online_retail_II.metadata.json
.\.venv\Scripts\python.exe -m backend.pipeline.verify --check

# Re-record locally calculated metadata (requires --overwrite to replace existing JSON)
.\.venv\Scripts\python.exe -m backend.pipeline.verify --record --overwrite

# Download from UCI into a staging path (refuses to overwrite existing destination by default)
.\.venv\Scripts\python.exe -m backend.pipeline.download --destination data/processed/online_retail_II.staging.xlsx
```

- `data/metadata/online_retail_II.metadata.json` records verified UCI attribution (`10.24432/C5CG6D`, `CC BY 4.0`) alongside the locally calculated SHA-256 digest and exact byte size (`45,622,278` bytes).
- **Limitation:** UCI does not publish an official MD5, SHA-1, or SHA-256 checksum for this archive. The stored SHA-256 (`locally_calculated`) verifies local bit-for-bit integrity after capture rather than upstream publisher signing.

### Workbook Ingestion & DuckDB Staging (Phase 2 — Tasks 2.3–2.8)

```powershell
# Verify source SHA-256 and stream both sheets into DuckDB staging tables
.\.venv\Scripts\python.exe -m backend.pipeline.ingest

# Run reproducible evidence-based StockCode & customer metric audit
.\.venv\Scripts\python.exe -m backend.pipeline.audit
```

- **Workflow & Source Immutability:** [`backend/pipeline/workbook.py`](backend/pipeline/workbook.py) verifies the workbook checksum against `data/metadata/online_retail_II.metadata.json`, validates both required sheets (`Year 2009-2010`, `Year 2010-2011`) and exact 8 columns, and streams rows read-only in `25,000`-row batches. `data/raw/online_retail_II.xlsx` is never modified, and no generated files are written into `data/raw/`.
- **Staging Schema & Types (`staging` schema in `DATALENS_DUCKDB_PATH`):**
  - `staging.raw_transactions`: stores all `1,067,371` raw rows with provenance (`ingestion_run_id`, `source_sheet`, `excel_row`, `ingested_at_utc`) plus source columns (`invoice VARCHAR`, `stock_code VARCHAR`, `description VARCHAR`, `quantity BIGINT`, `invoice_date TIMESTAMP`, `price DECIMAL(18,4)`, `customer_id BIGINT`, `country VARCHAR`), composite primary key `(source_sheet, excel_row)`.
  - Missing values remain SQL `NULL` (`243,007` null `customer_id`, `4,382` null `description`), identifier formatting is preserved verbatim (`5,305` distinct raw `stock_code` strings vs. `5,131` normalized), and no Phase 3 cleaning or cross-sheet overlap deduplication is applied prematurely.
- **Observability & Rollback (`staging.ingestion_runs`):** Records run ID, source SHA-256/size, timestamps, per-sheet rows read vs. staged, `status` (`running` / `succeeded` / `failed`), and sanitized `error_category` / `error_message` without exposing secrets. Data loads execute inside a single transaction with `ROLLBACK` on failure so partial batches or failed re-runs never corrupt staged data.
- **Test Coverage & Known Limitations:** Deterministic fixture tests (`tests/test_ingestion_and_staging.py`) verify valid/repeated loads, types, SQL `NULL`s, missing sheets/columns, corrupt files, checksum mismatches, mixed decimal precision, and transaction rollback without touching `data/raw/online_retail_II.xlsx`. Open cleaning/revenue decisions (`M`, `PADS`, `71` zero-price identified rows, `22,523` cross-sheet overlap rows) remain intentionally unapplied until Phase 3+.

---

## Frontend Setup & Commands (Windows PowerShell)

The starter React + Vite + strict TypeScript application lives in `frontend/` (verified on **Node.js v25.9.0** and **npm 11.18.0**).

> **Directory Note:** All commands using `cd frontend` below assume your PowerShell prompt is at the **repository root** (`DataLens\`). If your terminal is already inside `frontend\`, skip `cd frontend`.

### Install Dependencies (from Lockfile)

```powershell
# Run from the repository root
cd frontend
npm ci
cd ..
```

### Run Development Server

```powershell
# Run from the repository root
cd frontend
npm run dev
```

Default URL: `http://127.0.0.1:5173`. Press `Ctrl+C` to stop the server, then run `cd ..` to return to the repository root.

### Run Frontend Quality Checks & Production Build

```powershell
# Run from the repository root
cd frontend
npm run typecheck
npm run lint
npm run format:check
npm run build
cd ..
```

---

## Raw Dataset Stewardship

- Source: Chen, D. (2012). *Online Retail II* [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5CG6D (CC BY 4.0).
- Local path: `data/raw/online_retail_II.xlsx` (`45,622,278` bytes).
- **Rule:** Never modify, rename, move, or overwrite `data/raw/online_retail_II.xlsx`. All cleaning and transformations happen downstream in reproducible pipeline layers.
