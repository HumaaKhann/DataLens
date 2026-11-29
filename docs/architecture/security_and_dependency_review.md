# DataLens — Security, Dependency & SQL Safety Review (Task 9.6)

**Scope:** Defensive review across Python & Node dependencies, secret/`.env` handling, FastAPI input/CORS/error boundaries, DuckDB read-only access, SQL identifier vs parameter hygiene, and GitHub Actions CI permissions.

---

## 1. Dependency Audit Findings

| Ecosystem | Verification Command | Result |
| :--- | :--- | :--- |
| **Python (`.venv` / `requirements.txt`)** | `.venv\Scripts\python.exe -m pip check` & isolated `pip-audit -r requirements.txt --format json` | `No broken requirements found.`; `pip-audit` reported `No known vulnerabilities found` across `38` pinned packages (`annotated-doc` through `uvicorn`). |
| **Frontend (`frontend/`)** | `npm audit --json` (online registry outside sandbox) | `0` vulnerabilities across `187` total packages (`4` prod, `184` dev, `29` optional) |

**No dependency upgrades were required.** Lockfile integrity (`frontend/package-lock.json`) and explicit version constraints (`pyproject.toml`) remain intact.

---

## 2. Secrets, Environment & Repository Hygiene

- **`.gitignore`:** Excludes `.env`, `.env.*` (keeping `!.env.example`), `*.pem`, `*.key`, `*credentials*.json`, `*secrets*.*`, `data/processed/*`, `data/marts/*`, `*.duckdb*`, `*.parquet`, `*.pkl`, and `*.joblib`. Verified no `.env` file is present in the working directory or tracked in Git.
- **Error sanitization:** `backend/app/main.py` catches `DatabaseUnavailableError`, `MartDataNotReadyError`, `RepositoryError`, and unexpected `Exception`, logging full details server-side while returning sanitized `ErrorResponse` JSON without SQL statements, filesystem paths, or stack traces. Pipeline run logs also apply `sanitize_error_message()`.

---

## 3. SQL Construction & DuckDB Safety

- **Read-only API boundary:** All FastAPI routes obtain DuckDB connections exclusively through `readonly_duckdb_connection()` in `backend/core/db.py` (`read_only=True`).
- **Identifiers vs dynamic values:**
  - `ruff check --select S --ignore S608,S101 backend/ benchmarks/ tests/` passed with **0 findings**.
  - Reviewing all `S608` matches in `backend/app/repositories/` confirms f-strings interpolate **only**:
    1. Table identifiers validated through `qualify_table()` from static module constants.
    2. Column/sort/operator/combinator fragments looked up from closed server-side allowlist dictionaries (`_CUSTOMER_SORT_MAP`, `_PRODUCT_SORT_MAP`, `_SEGMENT_FIELD_SQL`, `_BINARY_OP_SQL`, `_SORT_DIR_MAP`, `_COMBINATOR_SQL`).
    3. Generated `?` placeholder lists bounded by Pydantic caps (`MAX_SEGMENT_FILTERS = 15`, `MAX_IN_LIST_ITEMS = 50`).
  - All user-supplied values (`search` with `_escape_like()` + `ESCAPE '\'`, `country`, `rfm_segment`, dates, `customer_id`, `stock_code`, segment rule values, `LIMIT`/`OFFSET`) are passed via positional `?` parameters.

---

## 4. API Validation, CORS & CI Permissions

- **CORS (`backend/app/main.py`, `backend/core/config.py`):** Configured explicitly for read-only local dev origins (`["http://127.0.0.1:5173", "http://localhost:5173"]`), `allow_credentials=False`, `allow_methods=["GET", "POST", "OPTIONS"]`. Deployments behind reverse proxies should configure explicit production origins via `DATALENS_CORS_ORIGINS`.
- **CI Workflow (`.github/workflows/ci.yml`):** Pinned top-level `permissions: contents: read`, uses official `actions/checkout@v4`, `actions/setup-python@v5`, `actions/setup-node@v4`, requires zero secrets, and runs strictly over temporary fixtures without uploading `data/raw/`.

---

## 5. Remediation Applied (Low-Risk Finding)

| Severity | Finding | Remediation | Verification |
| :--- | :--- | :--- | :--- |
| **Low** | Float query parameters (`min_spend`, `max_spend` in `customers.py`; `min_gms` in `products.py`) allowed IEEE `inf`/`-inf` (`?min_spend=inf` returned HTTP `200`, inconsistent with `SegmentFilterRule` which rejected non-finite numbers). | Added `allow_inf_nan=False` to all 4 `Query(...)` float filter declarations in `backend/app/routers/customers.py` and `backend/app/routers/products.py`. | Confirmed `422` responses for `inf`/`nan`, verified `backend.app.codegen --check`, and added regression checks in `tests/test_pipeline_integration.py`. |

**Advisory note (no behavior rewrite):** `allow_headers=["*"]` in CORS middleware is acceptable for cookie-free read-only local analytics (`allow_credentials=False`), and should be narrowed if authenticated headers are introduced. Reverse-proxy HTTP security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, and `Content-Security-Policy`) are provided in [`deploy/nginx.conf`](../../deploy/nginx.conf) for containerized/reverse-proxy deployments (Task 9.8).
