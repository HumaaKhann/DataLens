# ADR-001: System Architecture and Precomputed Marts

**Last updated:** 2026-11-26  
**Status:** Accepted (Phase 0 Baseline; implementation details marked open below)  
**Scope:** DataLens end-to-end data pipeline, analytical storage, API, frontend, and verification

---

## 1. Context

DataLens is a commercial and customer intelligence workbench built over the **Online Retail II** dataset (`data/raw/online_retail_II.xlsx`), containing **1,067,371** raw rows (`45,622,278` bytes) across two worksheets (`525,461` in `Year 2009-2010` and `541,910` in `Year 2010-2011`; `1,044,848` rows after exact cross-sheet overlap removal) spanning `2009-12-01` through `2011-12-09`.

The architecture must support:
- Auditable, non-destructive cleaning and classification preserving `source_sheet` and `excel_row` provenance across all `1,067,371` rows.
- Two distinct analytical lenses (Lens 1: Transaction Analysis and Lens 2: Identified-Customer Intelligence per [ADR-002](file:///c:/Users/Nahila/Documents/DevProjects/Personal/DataLens/docs/decisions/ADR-002-analytics-lenses.md)).
- Interactive exploration of commercial transaction views, cohorts, RFM segments, product returns, concentration, and seasonality.
- A supporting `scikit-learn` 90-day purchase-inactivity risk model (predicting whether an eligible customer makes no qualifying purchase during the next 90 days).
- Portfolio-grade engineering clarity, automated testing, and CI without operational bloat.

---

## 2. Decision

Adopt a **five-part architecture** tailored to a single-node ~1.07M-row dataset:

1. **Analytical Pipeline (`Python`, `Pandas`, `NumPy`, `SQL`, `DuckDB`):**
   - Reads `data/raw/online_retail_II.xlsx` strictly in read-only mode, preserving both source worksheets and source-sheet provenance (`source_sheet`, `excel_row`).
   - Applies version-controlled cleaning and `StockCode` normalization/classification rules ([cleaning_policy.md](file:///c:/Users/Nahila/Documents/DevProjects/Personal/DataLens/docs/methodology/cleaning_policy.md)), producing row-level disposition audits reconciling all `1,067,371` raw rows.
   - Materializes cleaned fact/dimension tables and **precomputed analytical marts** inside **DuckDB**.
2. **Statistical and ML Pipeline (`statistics`, `scikit-learn`):**
   - Consumes leakage-safe, post-cleaning identified-customer tables from DuckDB.
   - Trains, validates, and scores the supporting 90-day purchase-inactivity risk model offline across temporal cutoffs, persisting evaluation metrics, calibration outputs, and risk tiers back into precomputed serving tables.
3. **Backend API (`FastAPI`, `Pydantic`):**
   - Serves strictly typed JSON responses over HTTP by querying the precomputed DuckDB marts (never parsing the raw `.xlsx` file or executing ad-hoc Pandas cleaning on request).
4. **Frontend Workbench (`React`, `TypeScript`):**
   - Renders interactive analytical views, data-quality lineage summaries, and model diagnostics from typed API contracts.
5. **Automated Testing and CI:**
   - Tests validate cleaning rule invariants, `1,067,371`-row reconciliation, DuckDB mart schemas/values, ML temporal-split leakage guards, FastAPI endpoint contracts, and TypeScript/frontend builds in CI.

---

## 3. Rationale for Precomputed Marts and DuckDB

- **Right-Sized Scale (Expectation to Benchmark):** At `1,067,371` raw rows (`1,044,848` overlap-deduped; `~45.6 MB` `.xlsx`), single-machine batch processing and embedded analytical queries via Pandas and DuckDB are expected to run efficiently without distributed compute. This single-machine performance is an architectural expectation to be measured on representative workloads before concrete runtime or latency targets are established—not a verified Phase 0 benchmark.
- **Single Source of Truth:** Precomputing marts guarantees that commercial dashboards, customer RFM/cohorts, and ML features share identical overlap, cancellation, stock-code, and Phase 4 metric-dictionary definitions.
- **Decoupled Serving Architecture:** Serving precomputed marts via FastAPI + DuckDB avoids parsing Excel or maintaining stateful in-memory Pandas DataFrames inside the web server; representative API query workloads will be benchmarked once marts are built to establish latency targets.
- **Zero Daemon Overhead:** DuckDB runs embedded in-process without requiring separate database server administration in development or CI.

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

## 6. Unresolved Implementation Details

- Exact persistence layout for marts (single `.duckdb` file vs. DuckDB database backed by versioned Parquet intermediates).
- Concurrency/read-only connection handling for DuckDB inside FastAPI workers.
- Exact boundary between pre-aggregated mart tables and parameterized DuckDB SQL queries for interactive UI filters.
- Python environment/packaging standard and whether an optional containerized run configuration will be provided alongside native local execution.
