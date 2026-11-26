# DataLens — Project Roadmap & Progress Record

**Last updated:** 2026-11-26  
**Current Stage:** Phase 2 — Official Dataset Download & Verification Complete (Tasks 2.1–2.2; Tasks 2.3+ Not Started)

> [!NOTE]
> No standalone 80-task master checklist file was present in the repository at project initialization. This file preserves the Phase 0–2+ task numbering and records verified completion status strictly from executed checks.

---

## Phase 0 — Project Definition and Dataset Audit (**COMPLETE**)

| Task | Description | Status | Verified Evidence |
| :--- | :--- | :--- | :--- |
| **0.1** | Workspace creation and verification | **Complete** | Directory layout and baseline repository verified. |
| **0.2** | Official raw dataset preservation and provenance | **Complete** | `data/raw/online_retail_II.xlsx` untouched (`45,622,278` bytes); source/DOI/licence recorded in [dataset_card.md](./research/dataset_card.md). |
| **0.3** | Workbook sheets, columns, data types and row counts | **Complete** | `525,461` + `541,910` = `1,067,371` rows, 8 original columns, raw Excel types independently re-verified against workbook and documented in [initial_data_quality_audit.md](./research/initial_data_quality_audit.md). |
| **0.4** | Missing values, duplicates and cross-sheet overlap | **Complete** | `243,007` missing `Customer ID` (`~22.77%`), `4,382` missing `Description`, `0` mixed-`Customer ID` invoices, `22,523` exact 8-column cross-sheet matches (`Dec 1–9, 2010`, Saturday `Dec 4` = `0`), within-sheet repeats (`6,865` / `5,268`). |
| **0.5** | Cancellations, returns, non-product codes and anomalies | **Complete** | Exact 2×3 `cancel × qty` matrix (`19,493` `C`+neg, `1` `C`+pos `C496350`, `3,457` non-`C`+neg, `0` zero), `6` `A`-rows (`5` neg price), `4` numeric `Description`s, all `5,131` uppercase `StockCode`s classified via reproducible evidence in [`backend/pipeline/audit.py`](../backend/pipeline/audit.py) (`4,736` confirmed merchandise, `26` operational/voucher/test including 5-digit `23444`/`23574`/`22016`, `369` unresolved zero-price codes). |
| **0.6** | Customer coverage, purchase history and time-based prediction feasibility | **Complete** | `5,942` raw (`225.02`d median span) vs. `5,852` confirmed paid merchandise (`788,113` deduped rows; `223.00`d median using `min(InvoiceDate)` across `83` multi-timestamp invoices, verified insensitive vs. `max`), `17.20%` >90d repeat intervals (`30,742` gaps), cutoff sensitivity (`46.68%`–`58.88%` for `>=2` prior). |
| **0.7** | Final documentation, cleaning policies, project charter and architecture decisions | **Complete** | All six Phase 0 documents verified, portable relative links restored, StockCode classification & customer metrics validated via `tests/test_audit.py`. |

---

## Phase 1 — Project Foundation & Infrastructure (**COMPLETE — Tasks 1.1–1.7**)

| Task | Description | Status | Verified Evidence |
| :--- | :--- | :--- | :--- |
| **1.1** | Repository structure | **Complete** | `backend/` (`app/`, `core/`, `pipeline/`), `frontend/`, `data/` (`raw/`, `metadata/`, `processed/`, `marts/`), `tests/`, and configuration files created with Phase 0 docs and raw workbook preserved. |
| **1.2** | Git and `.gitignore` | **Complete** | Git initialized (`1546499`); `.gitignore` protects `.venv/`, `.env`, `node_modules/`, `dist/`, caches, generated datasets/marts, and credentials while preserving `data/raw/online_retail_II.xlsx`. |
| **1.3** | Python environment and dependencies | **Complete** | `.venv` (`Python 3.14.7`) verified with runtime dependencies (`pandas`, `numpy`, `duckdb`, `openpyxl`, `fastapi`, `pydantic`, `pydantic-settings`, `uvicorn`, `scikit-learn`, `httpx`) and dev tools (`pytest`, `ruff`); pinned in `requirements.txt` and configured in `pyproject.toml`. |
| **1.4** | FastAPI foundation | **Complete** | Created `create_app()` factory in `backend/app/main.py` and `GET /health` router in `backend/app/routers/health.py`; verified with `TestClient` tests in `tests/test_health.py`. |
| **1.5** | React, Vite, and strict TypeScript foundation | **Complete** | Created React 19 + Vite 8 + strict TypeScript 6 starter workbench in `frontend/` with `package-lock.json`; fixed `npm run typecheck` to run `tsc -b --noEmit` across referenced projects and verified `eslint`, `prettier`, and `npm run build`. |
| **1.6** | DuckDB and shared settings | **Complete** | Added `pydantic-settings` shared `Settings` (`backend/core/config.py`) and on-demand DuckDB connection manager (`backend/core/db.py`); verified via isolated tests in `tests/test_config_and_db.py` including `metadata_path` overrides and exception-safe connection closure. |
| **1.7** | Formatting, linting, tests, and initial documentation | **Complete** | Configured `ruff` (`pyproject.toml`), `eslint` + `prettier` (`frontend/`), upgraded `tests/test_smoke_setup.py` to check real workbook schema/metadata/env contracts, and updated `README.md`, `frontend/README.md`, and `docs/roadmap_progress.md`. |

---

## Phase 2 — Official Acquisition & Verification (**Tasks 2.1–2.2 Complete; Tasks 2.3+ Pending**)

| Task | Description | Status | Verified Evidence |
| :--- | :--- | :--- | :--- |
| **2.1** | Official dataset download script | **Complete** | Implemented [`backend/pipeline/download.py`](../backend/pipeline/download.py) streaming from UCI with `--destination`, default overwrite refusal (`--overwrite` required), temporary staging + ZIP/workbook header validation + atomic `os.replace`, and deterministic mocked tests in [`tests/test_download_and_verify.py`](../tests/test_download_and_verify.py). |
| **2.2** | Checksum and source metadata verification | **Complete** | Implemented [`backend/pipeline/verify.py`](../backend/pipeline/verify.py), recorded [`data/metadata/online_retail_II.metadata.json`](../data/metadata/online_retail_II.metadata.json) (`45,622,278` bytes, locally calculated SHA-256, documenting that UCI publishes no official checksum), and verified integrity check & tamper/size-mismatch tests. |
| **2.3+** | Ingestion, cleaning resolution, and analytical DuckDB marts | **Pending** | Not started. Open cleaning decisions (`M`, `71` identified `Price=0` rows, wholesale outliers) and downstream pipeline layers remain deferred. |
