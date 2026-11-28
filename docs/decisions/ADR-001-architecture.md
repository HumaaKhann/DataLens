# ADR-001: System Architecture and Precomputed Marts

- **Last updated:** 2026-11-28
- **Status:** Accepted (Phase 0 Baseline + Phase 3 Four-Schema Storage Decision; `cleaning` schema implemented and production-validated for Tasks `3.2–3.5`; Task `3.1` review, Task `3.6`, and `core` Tasks `3.7–3.9` pending; serving/deployment details marked open below)
- **Scope:** DataLens end-to-end data pipeline, analytical storage, API, frontend, and verification

---

## 1. Context

DataLens is a commercial and customer intelligence workbench built over the **Online Retail II** dataset (`data/raw/online_retail_II.xlsx`), containing **1,067,371** raw rows (`45,622,278` bytes) across two worksheets (`525,461` in `Year 2009-2010` and `541,910` in `Year 2010-2011`; `1,044,848` rows after exact cross-sheet overlap removal) spanning `2009-12-01` through `2011-12-09`.

The architecture must support:
- Auditable, non-destructive cleaning and classification preserving `source_sheet` and `excel_row` provenance across all `1,067,371` rows.
- Two distinct analytical lenses (Lens 1: Transaction Analysis and Lens 2: Identified-Customer Intelligence per [ADR-002](./ADR-002-analytics-lenses.md)).
- Interactive exploration of commercial transaction views, cohorts, RFM segments, product returns, concentration, and seasonality.
- A supporting `scikit-learn` 90-day purchase-inactivity risk model (predicting whether an eligible customer makes no qualifying purchase during the next 90 days).
- Portfolio-grade engineering clarity, automated testing, and CI without operational bloat.

---

## 2. Decision

Adopt a **five-part architecture** tailored to a single-node ~1.07M-row dataset, backed by a **four-schema DuckDB storage model** inside the single configured database (`DATALENS_DUCKDB_PATH`, default `data/marts/datalens.duckdb`):

1. **Analytical Pipeline (`Python`, `Pandas`, `NumPy`, `SQL`, `DuckDB`):**
   - Reads `data/raw/online_retail_II.xlsx` strictly in read-only mode, preserving both source worksheets and source-sheet provenance (`source_sheet`, `excel_row`).
   - Applies version-controlled cleaning and `StockCode` normalization/classification rules ([cleaning_policy.md](../methodology/cleaning_policy.md), [phase3_cleaning_specification.md](../methodology/phase3_cleaning_specification.md)), producing row-level disposition audits reconciling all `1,067,371` raw rows.
   - Materializes immutable staging, row-level reconciliation, cleaned dimensions/facts, and precomputed analytical marts across **four isolated schemas** (`staging`, `cleaning`, `core`, `marts`) inside DuckDB.
2. **Statistical and ML Pipeline (`statistics`, `scikit-learn`):**
   - Consumes leakage-safe, post-cleaning identified-customer tables from `core` and `marts` in DuckDB.
   - Trains, validates, and scores the supporting 90-day purchase-inactivity risk model offline across temporal cutoffs, persisting evaluation metrics, calibration outputs, and risk tiers back into precomputed `marts` tables.
3. **Backend API (`FastAPI`, `Pydantic`):**
   - Serves strictly typed JSON responses over HTTP by querying the precomputed `marts` (and parameterized `core` tables where interactive slicing requires it), never parsing the raw `.xlsx` file or executing ad-hoc Pandas cleaning on request.
4. **Frontend Workbench (`React`, `TypeScript`):**
   - Renders interactive analytical views, data-quality lineage summaries, and model diagnostics from typed API contracts.
5. **Automated Testing and CI:**
   - Tests validate cleaning rule invariants, `1,067,371`-row reconciliation, DuckDB mart schemas/values, ML temporal-split leakage guards, FastAPI endpoint contracts, and TypeScript/frontend builds in CI.

---

## 3. Four-Schema DuckDB Responsibilities and Rationale

All persistent analytical layers reside inside the configured single DuckDB database (`Settings.duckdb_path = data/marts/datalens.duckdb`; see [`backend/core/config.py`](../../backend/core/config.py), [`backend/core/db.py`](../../backend/core/db.py), [`backend/pipeline/staging.py`](../../backend/pipeline/staging.py), and [`backend/pipeline/cleaning.py`](../../backend/pipeline/cleaning.py)):

| Schema | Lifecycle / Phase | Primary Tables & Grain | Responsibilities |
| :--- | :--- | :--- | :--- |
| **`staging`** | Phase 2 (Implemented) | `staging.raw_transactions` (`1,067,371` rows, PK `(source_sheet, excel_row)`), `staging.ingestion_runs` (PK `ingestion_run_id`) | Immutable typed landing store preserving raw `stock_code`, `description`, `country`, `NULL`s, exact `DECIMAL(18,4)` prices, and batch ingestion audit logs. Never mutated by Phase 3+. |
| **`cleaning`** | Phase 3 (Tasks `3.2–3.5` implemented and production-validated; Task `3.1` review and Tasks `3.6–3.9` pending) | `cleaning.row_dispositions` (`1,067,371` rows, PK `(source_sheet, excel_row)`), `cleaning.stock_code_taxonomy` (`5,131` canonical SKUs, PK `stock_code_canonical`), `cleaning.cleaning_runs` (PK `cleaning_run_id`) | Complete 1:1 source-row audit mapping every staged record to the `13` mutually exclusive disposition buckets, canonical `StockCode` taxonomy (`cleaning.stock_code_taxonomy`), overlap survivor linkage, `line_value DECIMAL(18,4)`, cleaning boolean flags (`is_overlap_duplicate` plus `is_customer_identified`, `is_core_fact_eligible`, `is_lens1_commercial`, `is_lens2_qualifying_purchase`, `is_revenue_included`, `is_operational_charge`, `is_nominal_price`, `is_test_record`, `is_cancellation`, `is_bad_debt_adjustment`, `is_inventory_writeoff`, `is_zero_price`), implemented Batch 2 fail-closed anomaly validation guards, planned non-destructive Task `3.6` outlier/offset flags, and transactional (`COMMIT`/`ROLLBACK`) run provenance. Lineage from `cleaning.cleaning_runs` (`source_ingestion_run_id`) and `cleaning.row_dispositions` (`(source_sheet, excel_row)`, `source_ingestion_run_id`) to `staging` is strictly logical with **no physical foreign keys** so Phase 2 repeat ingestion (`clear_staged_transactions`) is never blocked by `cleaning` tables. |
| **`core`** | Phase 3 (Planned; Tasks `3.7–3.9` pending; profiling/exploratory figures only) | Exploratory targets: `core.dim_customer` (`5,942` identified customers, PK `customer_id`; `is_multi_country_customer` `13` vs. `qualifying_paid_multi_country_customer` `12`; `primary_qualifying_country` `NULL` for the `90` with zero qualifying paid purchases), `core.dim_product` (`5,131` canonical SKUs, PK `stock_code_canonical`; confirmed-merchandise-only `canonical_merchandise_description`), `core.dim_date` (`739` calendar days, PK `calendar_date`), `core.fact_invoice_lines` (`1,044,848` deduped rows, PK `(source_sheet, excel_row)`, including all `17` flagged `test_record` rows) | Planned dimensional star model (not yet built) supporting both analytical lenses while preserving line-level `description_raw`, `country`, original `invoice_date`, persisted `invoice_event_timestamp = MIN(invoice_date)` per invoice, explicit `CAST(quantity * price AS DECIMAL(18,4))` `line_value`, and `(source_sheet, excel_row)` provenance. Inside one atomic DDL+DML transaction (`COMMIT`/`ROLLBACK`), full refresh **drops/deletes child-first** (`core.fact_invoice_lines` before `core.dim_*`, avoiding DuckDB `CatalogException` from `DROP`/`CREATE OR REPLACE` on referenced parent keys) and **creates/populates parent-first** (`customer_id` nullable for `235,287` unidentified deduped lines; planned foreign-key and logical-integrity validation in Task `3.9`). |
| **`marts`** | Phase 4–5 (Planned) | Pre-aggregated Lens 1 commercial, Lens 2 cohort/RFM, and ML risk serving tables | Read-only serving tables aligned to the Phase 4 metric dictionary and queried by FastAPI endpoints. |

- **Atomic Conservation & Transactional Integrity:** Keeping `staging`, `cleaning`, `core`, and `marts` inside one DuckDB database enables SQL conservation assertions verifying that `1,067,371` staged rows = `1,044,848` `core.fact_invoice_lines` + `22,523` `cross_sheet_overlap_duplicate` rows tracked in `cleaning.row_dispositions`, committed atomically per `cleaning_run_id` with full `ROLLBACK` on validation failure.
- **Right-Sized Scale (Expectation to Benchmark):** At `1,067,371` raw rows (`1,044,848` overlap-deduped; `~45.6 MB` `.xlsx`), single-machine batch processing and embedded analytical queries via Pandas and DuckDB are expected to run efficiently without distributed compute. This single-machine performance is an architectural expectation to be measured on representative workloads before concrete runtime or latency targets are established—not a verified baseline benchmark.
- **Single Source of Truth:** Precomputing `core` and `marts` guarantees that commercial dashboards, customer RFM/cohorts, and ML features share identical overlap, cancellation, stock-code, and Phase 4 metric-dictionary definitions.
- **Decoupled Serving & Zero Daemon Overhead:** DuckDB runs embedded in-process without separate database server administration; FastAPI queries materialized tables rather than parsing Excel on request.

---

## 4. Alternatives Considered and Excluded Infrastructure

| Alternative / Component | Decision | Why Excluded |
| :--- | :--- | :--- |
| **Apache Spark / Cloud Data Warehouse (BigQuery, Snowflake)** | Excluded | Over-engineered for ~1.07M rows; adds cloud/cluster setup, cost, and latency with zero analytical advantage at this scale. |
| **Workflow Orchestrators (Airflow, Dagster, Prefect) or Kafka** | Excluded | Dataset is a bounded historical workbook (`2009-12-01` to `2011-12-09`); there is no streaming ingestion or complex multi-system DAG scheduling requirement. |
| **Live On-the-Fly Excel/Pandas Processing in FastAPI** | Excluded | Slow startup/request latency, high memory pressure per worker, and risk of inconsistent ad-hoc filtering logic across endpoints. |
| **PostgreSQL as Primary Analytical Engine** | Not selected | Requires running a separate database server and tuning OLAP indexes; DuckDB's columnar engine is better suited to analytical aggregations and embedded reproducibility. |
| **Notebooks-Only / Static JSON Export** | Excluded | Lacks typed backend contracts, SQL queryability, full-stack architectural demonstration, and automated API/UI integration testing. |

---

## 5. Consequences

### Positive
- Clean separation of concerns between offline data/ML engineering and online API/UI serving.
- Reproducible, testable pipeline steps with deterministic row-reconciliation assertions.
- Lightweight local developer experience and straightforward CI execution.

### Trade-offs & Mitigations
- **Batch Refresh Latency:** Updating data requires re-running the analytical pipeline to rebuild DuckDB marts. Acceptable because the source dataset is static/batch.
- **Arbitrary Slice Flexibility:** Fully pre-aggregated tables can limit ad-hoc filter combinations. *Mitigation:* Combine precomputed summary marts (for heavy views like cohorts, RFM, and model diagnostics) with cleaned, indexed DuckDB transaction/customer tables where interactive filtering is needed.

---

## 6. Resolved vs. Open Implementation Details

- **Resolved (Phase 1 & Phase 3 `cleaning` Layer Implemented; `core` Design Planned):**
  - Python packaging and lint/test standards (`pyproject.toml` + `requirements.txt`) established in Phase 1.
  - Four-schema persistence layout (`staging`, `cleaning`, `core`, `marts`) inside `DATALENS_DUCKDB_PATH` (`data/marts/datalens.duckdb`); `cleaning` schema tables (`cleaning.cleaning_runs`, `cleaning.stock_code_taxonomy`, `cleaning.row_dispositions`), Batch 2 disposition/flag classification, fail-closed anomaly guards, `DECIMAL(18,4)` `line_value`, and logical-only `staging` lineage (`no physical FKs`) implemented and production-validated in Tasks `3.2–3.5` ([`backend/pipeline/cleaning.py`](../../backend/pipeline/cleaning.py)). Planned `core` star-schema tables (`Tasks 3.7–3.8`), child-first drop/delete followed by parent-first create/populate refresh ordering, Task `3.6` non-destructive outlier flags, and Task `3.9` reconciliation checks await subsequent implementation.
- **Still Open (Deferred Beyond Phase 3 Spec):**
  - Concurrency/read-only connection pooling behaviour for DuckDB inside FastAPI workers.
  - Exact boundary between pre-aggregated `marts` tables and parameterized `core` SQL queries for interactive UI filters.
  - Optional versioned Parquet intermediate snapshots under `data/processed/`.
  - Optional containerized deployment packaging.
