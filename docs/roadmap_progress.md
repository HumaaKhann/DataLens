# DataLens — Project Roadmap & Progress Record

**Last updated:** 2026-11-26  
**Current Stage:** Phase 1 — Batch 1 Complete (Tasks 1.1–1.3); Tasks 1.4–1.7 Pending

> [!NOTE]
> No pre-existing checklist file was present in the repository at the start of Phase 1. This file records verified completion status strictly based on executed deliverables and verification checks.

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

## Phase 1 — Foundation, Pipeline & DuckDB Marts (**IN PROGRESS**)

| Task | Description | Status | Verification / Notes |
| :--- | :--- | :--- | :--- |
| **1.1** | Repository structure | **Complete** | `backend/` (`app/`, `pipeline/`), `frontend/`, `data/` (`raw/`, `metadata/`, `processed/`, `marts/`), `tests/`, and configuration files created with Phase 0 docs and raw workbook preserved. |
| **1.2** | Git and `.gitignore` | **Complete** | Git initialized at repo root; `.gitignore` protects `.venv/`, `.env`, caches, generated datasets/marts, and credentials while explicitly preserving `data/raw/online_retail_II.xlsx` (`git check-ignore` verified). |
| **1.3** | Python environment and dependencies | **Complete** | `.venv` created (`Python 3.14.7`); `pandas`, `numpy`, `duckdb`, `openpyxl`, `fastapi`, `pydantic`, `uvicorn`, `httpx`, `scikit-learn`, `pytest` installed, frozen to `requirements.txt`, documented in `pyproject.toml` and `README.md`, and verified via imports + `pytest`. |
| **1.4** | Data ingestion & raw profiling/validation | **Pending** | Not started in Batch 1. |
| **1.5** | Cleaning & classification pipeline implementation | **Pending** | Not started in Batch 1 (must resolve open `M` / `71` zero-price / outlier rules first). |
| **1.6** | DuckDB analytical marts & Lens 1/Lens 2 tables | **Pending** | Not started in Batch 1. |
| **1.7** | Pipeline tests & reconciliation checks | **Pending** | Not started in Batch 1. |
