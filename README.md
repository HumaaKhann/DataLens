# DataLens — Commercial & Customer Intelligence Workbench

**Last updated:** 2026-11-26  
**Current Stage:** Phase 1 — Batch 1 Complete (Tasks 1.1–1.3)

DataLens is a full-stack commercial and customer intelligence application built on the UCI **Online Retail II** dataset (`1,067,371` raw rows across `2009-12-01` through `2011-12-09`), designed around audited data lineage, precomputed DuckDB marts, two explicit analytical lenses (**Transaction Analysis** vs. **Identified-Customer Intelligence**), a typed FastAPI/Pydantic API, a React/TypeScript workbench, and a supporting 90-day purchase-inactivity risk model.

---

## Repository Structure

```text
DataLens/
├── .env.example                    # Local environment configuration template (no secrets)
├── .gitignore                      # Protects .venv, .env, caches, generated marts; preserves raw workbook
├── pyproject.toml                  # Project metadata, compatible dependency ranges, pytest config
├── requirements.txt                # Exact pinned Python dependencies from .venv
├── README.md
├── backend/
│   ├── app/                        # FastAPI service package (Phase 4)
│   └── pipeline/                   # Analytical & ML pipeline package (Phase 1–3)
├── frontend/                       # React + TypeScript workbench (Phase 5)
├── data/
│   ├── metadata/                   # Upstream dataset metadata
│   ├── raw/online_retail_II.xlsx   # Immutable source workbook (must not be modified)
│   ├── processed/                  # Generated intermediate outputs (gitignored)
│   └── marts/                      # Generated DuckDB marts (gitignored)
├── docs/
│   ├── project_charter.md
│   ├── roadmap_progress.md         # Master Phase 0 / Phase 1 progress record
│   ├── decisions/
│   │   ├── ADR-001-architecture.md
│   │   └── ADR-002-analytics-lenses.md
│   ├── methodology/
│   │   └── cleaning_policy.md
│   └── research/
│       ├── dataset_card.md
│       └── initial_data_quality_audit.md
└── tests/                          # Automated test suite
```

---

## Python Environment & Reproducible Setup

DataLens uses a local virtual environment (`.venv`) with pinned dependencies in `requirements.txt` and compatible version ranges (`requires-python = ">=3.12"`) in `pyproject.toml`.

> **Environment Verification Note:** The existing `.venv` on **Python 3.14.7** has been verified via dependency imports and `pytest` against `requirements.txt`. An independent end-to-end reinstall from `requirements.txt` into a separate fresh virtual environment has not yet been tested.

### Windows (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\pip.exe install -r requirements.txt
```

### macOS / Linux

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
```

### Verify Environment & Smoke Tests

**Windows (PowerShell):**

```powershell
.\.venv\Scripts\python.exe -m pytest
```

**macOS / Linux:**

```bash
.venv/bin/python -m pytest
```

---

## Raw Dataset Stewardship

- Source: Chen, D. (2012). *Online Retail II* [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5CG6D (CC BY 4.0).
- Local path: `data/raw/online_retail_II.xlsx` (`45,622,278` bytes).
- **Rule:** Never modify, rename, move, or overwrite `data/raw/online_retail_II.xlsx`. All cleaning and transformations happen downstream in reproducible pipeline layers.
