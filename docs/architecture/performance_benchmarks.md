# DataLens — Reproducible Performance Benchmarks (Task 9.7)

**Reproducibility Command:**

```powershell
.\.venv\Scripts\python.exe -m benchmarks.run_benchmarks --warmup 3 --runs 15 --json
```

All measurements execute strictly read-only against `data/marts/datalens.duckdb` without modifying the database or `data/raw/online_retail_II.xlsx`.

---

## 1. Environment, Dataset & Methodology

- **Platform:** `Windows-11-10.0.26300-SP0` (`16` logical CPUs)
- **Runtime:** Python `3.14.7`, DuckDB `2.0.1`, FastAPI ASGI (`TestClient`)
- **Database:** `data/marts/datalens.duckdb` (`126.01 MB`)
  - `core.fact_invoice_lines`: `1,044,848` deduplicated rows
  - `core.dim_customer`: `5,942` customer accounts
  - `core.dim_product`: `5,131` canonical StockCodes
- **Methodology:** `3` warmup runs followed by `15` measured repetitions per workload. FastAPI tests measure per-request `readonly_duckdb_connection` open/close + SQL execution + Pydantic v2 serialization; DuckDB SQL tests measure warm in-connection query execution.

---

## 2. Direct DuckDB Query Results (Warm Connection)

| Workload | Min (ms) | Median (ms) | P95 (ms) | Max (ms) | Mean (ms) | Stdev (ms) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `mart_executive_kpi_summary` (`1` row) | `1.263` | `1.293` | `1.572` | `1.904` | `1.342` | `0.160` |
| `mart_commercial_monthly` (`25` rows) | `3.201` | `3.330` | `3.977` | `4.002` | `3.418` | `0.249` |
| `mart_commercial_daily` (`739` rows) | `24.844` | `26.539` | `31.861` | `37.050` | `27.310` | `2.998` |
| `mart_cohort_retention_monthly` (`325` rows) | `3.085` | `3.251` | `3.509` | `3.514` | `3.255` | `0.134` |
| `mart_rfm_segment_summary` (`7` rows) | `0.909` | `0.961` | `1.174` | `1.182` | `0.991` | `0.090` |
| `mart_rfm_customer_segments` dormant slice (`50` rows) | `1.930` | `2.169` | `2.602` | `2.769` | `2.219` | `0.232` |
| `fact_invoice_lines -> dim_product` catalog scan (`1.04M` rows) | `22.739` | `30.534` | `34.661` | `34.780` | `29.590` | `4.312` |

---

## 3. FastAPI Endpoint Results (`TestClient`, Cold Connection per Request)

| Endpoint | Min (ms) | Median (ms) | P95 (ms) | Max (ms) | Mean (ms) | Stdev (ms) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `GET /health` | `3.430` | `4.107` | `5.414` | `5.482` | `4.209` | `0.702` |
| `GET /api/v1/overview` | `43.620` | `49.759` | `63.831` | `66.702` | `50.305` | `6.417` |
| `GET /api/v1/revenue/timeseries?granularity=monthly` | `45.082` | `49.605` | `64.075` | `67.479` | `50.960` | `6.320` |
| `GET /api/v1/revenue/timeseries?granularity=daily` | `67.273` | `70.008` | `74.186` | `76.248` | `70.515` | `2.639` |
| `GET /api/v1/revenue/seasonality` | `50.907` | `54.765` | `64.534` | `75.015` | `56.233` | `5.718` |
| `GET /api/v1/cohorts/retention` | `54.271` | `56.584` | `58.416` | `59.213` | `56.559` | `1.444` |
| `GET /api/v1/rfm/summary` | `46.453` | `48.796` | `50.423` | `50.905` | `48.753` | `1.221` |
| `GET /api/v1/customers?page_size=50` | `50.540` | `53.123` | `62.807` | `80.340` | `54.854` | `7.184` |
| `GET /api/v1/customers/14646` | `48.098` | `49.957` | `52.172` | `53.049` | `50.227` | `1.308` |
| `GET /api/v1/products?page_size=50` | `754.306` | `947.921` | `1064.685` | `1133.646` | `948.530` | `92.398` |
| `GET /api/v1/products?search=85123A` | `1037.639` | `1209.500` | `1274.986` | `1296.573` | `1187.437` | `74.330` |
| `GET /api/v1/products/returns/summary` | `947.787` | `1024.122` | `1088.795` | `1090.252` | `1021.694` | `44.267` |
| `POST /api/v1/segments/query` (`dormant_repeat`) | `65.429` | `68.253` | `71.737` | `72.127` | `68.688` | `1.841` |

---

## 4. Evidence-Backed Bottlenecks

1. **Per-Request DuckDB Connection Overhead (`~45 ms` baseline):**
   - `/health` (no DB) takes `4.107 ms` median, while single-row `/api/v1/overview` takes `49.759 ms` median despite `mart_executive_kpi_summary` taking only `1.293 ms` on an open connection. Opening/closing `duckdb.connect(..., read_only=True)` per HTTP request adds `~44–46 ms` per request.
   - *Trade-off:* Closing connections per request guarantees zero DuckDB file-lock contention during offline ETL updates and strictly satisfies the Phase 7 design; latency remains `<= 70.0 ms` median for all mart-backed endpoints.
2. **Product Fact-Scan Endpoints (`948–1,210 ms` vs `49–70 ms`):**
   - Unlike Customers, Cohorts, Revenue, and Segments (all backed by compact Phase 4/5 marts `1..5,942` rows), `GET /api/v1/products` and `GET /api/v1/products/returns/summary` dynamically aggregate `core.fact_invoice_lines` (`1,044,848` rows) on a fresh cold connection per request (with `get_products` scanning the CTE twice for `COUNT(*)` + paginated `LIMIT/OFFSET` and `get_product_returns_summary` executing multiple analytical scans + Gini/Pareto Python Decimal loops).
   - No warehouse schema changes were introduced in Batch 2 to avoid altering Phase 3–7 marts; adding a future pre-materialized `mart_product_lifetime_kpis` table or single-pass `COUNT(*) OVER()` would reduce default `/products` latency toward mart-backed levels (`~50 ms`).
