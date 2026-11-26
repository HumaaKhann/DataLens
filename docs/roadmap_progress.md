# DataLens — Project Roadmap & Progress Record

**Last updated:** 2026-11-26  
**Current Stage:** Phase 1 — Infrastructure Complete (Tasks 1.1–1.7 Verified; Ready for Review)

> [!NOTE]
> No standalone 80-task master checklist file was present in the repository at project initialization. This file preserves the Phase 0 and Phase 1 task numbering and records verified completion status strictly from executed checks.

---

## Phase 0 — Project Definition and Dataset Audit (**COMPLETE**)

| Task | Description | Status | Verified Evidence |
| :--- | :--- | :--- | :--- |
| **0.1** | Workspace creation and verification | **Complete** | Directory layout and baseline repository verified. |
| **0.2** | Official raw dataset preservation and provenance | **Complete** | `data/raw/online_retail_II.xlsx` untouched (`45,622,278` bytes); source/DOI/licence recorded in [dataset_card.md](./research/dataset_card.md). |
| **0.3** | Workbook sheets, columns, data types and row counts | **Complete** | `525,461` + `541,910` = `1,067,371` rows, 8 original columns, raw Excel types verified in [initial_data_quality_audit.md](./research/initial_data_quality_audit.md). |
| **0.4** | Missing values, duplicates and cross-sheet overlap | **Complete** | `243,007` missing `Customer ID` (`~22.77%`), `4,382` missing `Description`, `0` mixed-`Customer ID` invoices, `22,523` exact 8-column cross-sheet matches (`Dec 1–9, 2010`, Saturday `Dec 4` = `0`), within-sheet repeats (`6,865` / `5,268`). |
| **0.5** | Cancellations, returns, non-product codes and anomalies | **Complete** | Exact 2×3 `cancel × qty` matrix (`19,493` `C`+neg, `1` `C`+pos `C496350`, `3,457` non-`C`+neg, `0` zero), `6` `A`-rows (`5` neg price), `4` numeric `Description`s, all `5,131` uppercase `StockCode`s classified. |
| **0.6** | Customer coverage, purchase history and time-based prediction feasibility | **Complete** | `5,942` raw (`225.02`d median span) vs. `5,852` strict paid merchandise (`223.00`d median), `17.20%` >90d repeat intervals, cutoff sensitivity (`46.68%`–`58.88%` for `>=2` prior). |
| **0.7** | Final documentation, cleaning policies, project charter and architecture decisions | **Complete** | All six Phase 0 documents verified and consistency-audited. |

---

## Phase 1 — Project Foundation & Infrastructure (**COMPLETE — Tasks 1.1–1.7**)

| Task | Description | Status | Verified Evidence |
| :--- | :--- | :--- | :--- |
| **1.1** | Repository structure | **Complete** | `backend/` (`app/`, `core/`, `pipeline/`), `frontend/`, `data/` (`raw/`, `metadata/`, `processed/`, `marts/`), `tests/`, and configuration files created with Phase 0 docs and raw workbook preserved. |
| **1.2** | Git and `.gitignore` | **Complete** | Git initialized (`1546499`); `.gitignore` protects `.venv/`, `.env`, `node_modules/`, `dist/`, caches, generated datasets/marts, and credentials while preserving `data/raw/online_retail_II.xlsx`. |
| **1.3** | Python environment and dependencies | **Complete** | `.venv` (`Python 3.14.7`) verified with `pandas`, `numpy`, `duckdb`, `openpyxl`, `fastapi`, `pydantic`, `uvicorn`, `httpx`, `scikit-learn`, `pytest`; frozen in `requirements.txt` and configured in `pyproject.toml`. |
| **1.4** | FastAPI foundation | **Complete** | Created `create_app()` factory in `backend/app/main.py` and `GET /health` router in `backend/app/routers/health.py`; verified with `TestClient` tests in `tests/test_health.py`. |
| **1.5** | React, Vite, and strict TypeScript foundation | **Complete** | Created React 19 + Vite 8 + strict TypeScript 6 starter workbench in `frontend/` with `package-lock.json`; verified `npm ci`, dev server startup (`http://127.0.0.1:5173`), `tsc --noEmit`, and `npm run build`. |
| **1.6** | DuckDB and shared settings | **Complete** | Added `pydantic-settings` shared `Settings` (`backend/core/config.py`) and on-demand DuckDB connection manager (`backend/core/db.py`); verified via isolated tests in `tests/test_config_and_db.py` without modifying raw workbook or creating tracked DB files. |
| **1.7** | Formatting, linting, tests, and initial documentation | **Complete** | Configured `ruff` (`pyproject.toml`), `eslint` + `prettier` (`frontend/`), updated `README.md`, `frontend/README.md`, and `docs/roadmap_progress.md`; all backend and frontend quality gates verified passing. |
