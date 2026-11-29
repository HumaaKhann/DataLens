# Phase 7, Batch 1 — FastAPI Backend Architecture, Repository & Core Analytics Endpoints (Tasks 7.1–7.4)

**Status:** Verified Complete (`backend/app/`, `backend/core/`, `tests/test_phase7_api_batch1.py`)  
**Scope Covered:** Original Master Roadmap Tasks **7.1**, **7.2**, **7.3**, and **7.4** (`Tasks 7.5–7.8` reserved for Batch 2)  
**Database Mode:** Strictly read-only DuckDB queries over Phase 4/5 marts (`marts.*`) with parameterized SQL (`?` placeholders)

---

## 1. Architecture & Configuration (Task 7.1)

### 1.1 Layer Separation

```
backend/
├── core/
│   ├── config.py                  # Pydantic BaseSettings (env prefix DATALENS_)
│   └── db.py                      # connect_duckdb, duckdb_connection, readonly_duckdb_connection
└── app/
    ├── main.py                    # create_app(), CORSMiddleware, typed HTTP error handlers, router wiring
    ├── dependencies.py            # Per-request read-only DB session & AnalyticsRepository DI providers
    ├── repositories/
    │   └── analytics_repo.py      # Parameterized DuckDB mart queries & domain exceptions
    ├── schemas/
    │   ├── common.py              # ApiBaseSchema & ErrorResponse (4xx/5xx error envelope)
    │   ├── overview.py            # OverviewResponse
    │   ├── revenue.py             # RevenueTimeseriesResponse, RevenueSeasonalityResponse
    │   └── cohorts.py             # CohortRetentionResponse, CohortDetailResponse, MonthlyRetentionResponse
    └── routers/
        ├── health.py              # GET /health (system readiness)
        ├── overview.py            # GET /api/v1/overview
        ├── revenue.py             # GET /api/v1/revenue/timeseries, /api/v1/revenue/seasonality
        └── cohorts.py             # GET /api/v1/cohorts/retention, /monthly-retention, /{cohort_year_month}
```

### 1.2 Environment Configuration (`Settings`)

| Setting Field | Env Var | Default | Purpose |
| :--- | :--- | :--- | :--- |
| `api_host` | `DATALENS_API_HOST` | `127.0.0.1` | Bind host for ASGI serving |
| `api_port` | `DATALENS_API_PORT` | `8000` | Bind port |
| `api_prefix` | `DATALENS_API_PREFIX` | `/api/v1` | Root prefix for analytics API routers (`/health` remains at `/health`) |
| `cors_origins` | `DATALENS_CORS_ORIGINS` | `["http://127.0.0.1:5173", "http://localhost:5173"]` | Allowed read-only browser origins (`GET`, `OPTIONS`); configured as a JSON array in `.env` |
| `default_max_query_rows` | `DATALENS_DEFAULT_MAX_QUERY_ROWS` | `5000` | Server-side query row guard validated in `[1, 50000]` (`MAX_ALLOWED_QUERY_ROWS = 50_000`) |
| `duckdb_path` | `DATALENS_DUCKDB_PATH` | `data/marts/datalens.duckdb` | Portable repo-relative DuckDB path (no hardcoded machine paths) |

### 1.3 Standardized HTTP Error Handling

| Exception | HTTP Status | `error_code` | Trigger Condition |
| :--- | :---: | :--- | :--- |
| `DatabaseUnavailableError` | `503` | `database_unavailable` | Configured DuckDB file missing or fails to open read-only |
| `MartDataNotReadyError` | `503` | `marts_not_ready` | Required `marts.*` tables missing, no succeeded `mart_refresh_runs`, or DuckDB query error |
| `ResourceNotFoundError` | `404` | `resource_not_found` | Requested cohort (`YYYY-MM`) absent or overview summary empty |
| `InvalidQueryRangeError` | `422` | `invalid_query_range` | `start_date > end_date` or `cohort_start > cohort_end` |
| FastAPI Pydantic Validation | `422` | `validation_error` | Malformed date/month pattern, unsupported `granularity`, or out-of-range integer |

Every custom domain error returns `ErrorResponse`: `{ "detail": "<message>", "error_code": "<code>", "status_code": <int> }`.

---

## 2. Database Safety & Repository Pattern (Task 7.2)

- **Short-Lived Read-Only Connections:** `get_readonly_db_connection()` opens DuckDB with `read_only=True` via `readonly_duckdb_connection()` and closes the connection cleanly in `finally` at the end of every request (preventing file lock contention across concurrent requests or pipeline runs).
- **Parameterized SQL Only:** User inputs (`start_date`, `end_date`, `cohort_start`, `cohort_end`, `cohort_year_month`, `max_period_index`, `max_rows`) are **exclusively** passed via DuckDB `?` bound parameters. Table names come strictly from compile-time constants (`MART_*_TABLE`) resolved through `_qualify()`, and `granularity` selects between two fixed `Literal["monthly", "daily"]` SQL branches.
- **No Metric Redefinition:** All metrics read directly from Phase 4 analytical marts (`mart_executive_kpi_summary`, `mart_commercial_monthly`, `mart_commercial_daily`, `mart_cohort_retention_monthly`, `mart_refresh_runs`) and reuse Phase 5's `_compute_seasonality_overview()` helper verbatim.

---

## 3. Endpoints, Parameters & Response Contracts

### 3.1 System Health

- **`GET /health`** -> `HealthResponse` (`{status, service, version, environment}`; `200 OK`)

### 3.2 Overview & Revenue Endpoints (Task 7.3)

| Method & Path | Query Parameters | Primary Response Fields | Production Check (`datalens.duckdb`) |
| :--- | :--- | :--- | :--- |
| **`GET /api/v1/overview`** | None | Dataset bounds (`min_calendar_date`, `max_calendar_date`, `max_invoice_timestamp`, `partial_final_day_disclosed`), latest mart refresh metadata, Lens 1 & 2 order/customer/line counts, `gross_merchandise_sales`, `merchandise_cancellation_value`, `net_merchandise_revenue`, operational/bad-debt/test ledger bridge, AOVs, repeat/unidentified shares | `200 OK`: GMS `£19,699,566.1270`, Net `£18,979,903.1870`, `5,852` qualifying customers |
| **`GET /api/v1/revenue/timeseries`** | `granularity` (`"monthly"` \| `"daily"`, default `"monthly"`), `start_date` (`YYYY-MM-DD`), `end_date` (`YYYY-MM-DD`), `include_partial` (`bool`, default `true`), `active_trading_days_only` (`bool`, default `false`) | Filter echo, `total_points`, `partial_points_included`, reconciled `totals` (`total_gross_merchandise_sales`, `total_net_merchandise_revenue`, `period_cancellation_rate`, `period_lens1_aov`, `period_lens2_aov`), `items` (`period_date`, `year_month`, `is_partial_period`, order/revenue/cancellation/AOV/active customer fields + daily calendar fields or monthly MoM retention fields) | Monthly (`include_partial=false`): `24` points, GMS `£19,084,230.3570`; Daily (`active_trading_days_only=true`): `604` trading days |
| **`GET /api/v1/revenue/seasonality`** | None | `full_months_count`, `partial_months_count`, `jan_nov_2010_gms`, `jan_nov_2011_gms`, `jan_nov_yoy_gms_change`, `jan_nov_yoy_gms_pct`, `q4_sep_nov_2010_gms`, `q4_sep_nov_2011_gms`, `peak_month`, `trough_full_month`, `weekday_breakdown` | `200 OK`: `24` full months, `1` partial month (`2011-12`) |

### 3.3 Cohort & Retention Endpoints (Task 7.4)

| Method & Path | Parameters | Primary Response Fields | Production Check (`datalens.duckdb`) |
| :--- | :--- | :--- | :--- |
| **`GET /api/v1/cohorts/retention`** | `cohort_start` (`YYYY-MM`), `cohort_end` (`YYYY-MM`), `max_period_index` (`0..60`), `include_partial` (`bool`, default `false`), `exclude_left_censored_2009_12` (`bool`, default `false`) | `left_censored_2009_12_disclosed`, complete `distinct_cohorts` & `total_cells`, truncation indicators (`returned_cells`, `truncated`), complete `cohorts` summaries (`cohort_size`, `is_left_censored_launch_cohort`, `m1/m3/m6/m12_retention_rate`), weighted `horizon_summary` per `period_index`, and row-capped `cells` (`<= default_max_query_rows`) | Default (`include_partial=false`): `24` cohorts, `300` full-month cells (`returned_cells=300`, `truncated=false`) |
| **`GET /api/v1/cohorts/monthly-retention`** | `start_date` (`YYYY-MM-DD`), `end_date` (`YYYY-MM-DD`), `include_partial` (`bool`, default `true`) | `total_months`, `items` (`active_qualifying_customers`, `new_qualifying_customers`, `returning_qualifying_customers`, `in_period_repeat_customers`, `mom_retained_customers`, `trailing_90d_active_customers`, `mom_retention_rate`, `returning_customer_share`) | `include_partial=false`: `24` full months |
| **`GET /api/v1/cohorts/{cohort_year_month}`** | Path: `cohort_year_month` (`YYYY-MM`), Query: `include_partial` (`bool`, default `false`) | `summary` (`CohortSummaryItem`), `trajectory` (`list[CohortRetentionCell]`); returns `404` if absent | `2009-12`: `200 OK` |

---

## 4. Verification Summary

- Verified via [`tests/test_phase7_api_batch1.py`](../../tests/test_phase7_api_batch1.py) covering custom configuration/CORS, bit-for-bit DuckDB mart immutability, all overview/revenue/cohort/retention response parity checks, `200` empty date slices, `404` missing cohort/summary handling, `422` input validation, `503` missing/uninitialized/broken DuckDB handling, and SQL-injection resistance.
- For Batch 2 endpoints (`customers`, `rfm`, `products`, `segments`), shared pagination, sanitized 5xx errors, and generated TypeScript contracts, see [`phase7_batch2_api.md`](./phase7_batch2_api.md).
