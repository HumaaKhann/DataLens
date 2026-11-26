# Project Charter: DataLens

**Last updated:** 2026-11-26  
**Stage:** Phase 0 — Project Definition and Dataset Audit (Complete)  
**Document Status:** Phase 0 Approved Baseline Charter

---

## 1. Product Vision

**DataLens** is a commercial and customer intelligence workbench built on the **Online Retail II** dataset (`data/raw/online_retail_II.xlsx`). It is designed as a serious, portfolio-grade, full-stack analytical application that combines audited data lineage, reproducible SQL/DuckDB precomputed marts, a typed FastAPI/Pydantic API, an interactive React/TypeScript workbench, and honest statistical/ML modeling.

Rather than hiding anomalies behind opaque scripts, DataLens makes data quality, analytical scope (**Lens 1: Transaction Analysis** vs. **Lens 2: Identified-Customer Intelligence**), and modeling limitations first-class architectural concepts.

---

## 2. Intended Users

1. **Commercial & Merchandising Analysts:** Exploring transaction volume, cancellations/returns, product mix, geographic concentration, and seasonal demand without losing the `243,007` out of `1,067,371` raw rows (approximately `22.77%`) that lack a `Customer ID`.
2. **CRM & Retention Analysts:** Investigating identified-customer repeat purchasing, cohort retention, RFM segmentation, and 90-day purchase-inactivity risk among the `5,852` strict-merchandise qualifying customers (`5,942` raw identified IDs) using explicitly defined and tested purchase-eligibility rules.
3. **Independent Technical Reviewers & Hiring Managers:** Evaluating end-to-end analytical engineering, DuckDB mart modeling, leakage-controlled `scikit-learn` modeling, backend API contracts, frontend engineering, and automated CI testing.

---

## 3. Core Business Questions & ML Objective

Formal definitions and accounting reconciliation for commercial revenue metrics (gross sales, net revenue, cancellation rate, return rate) are pending the **Phase 4 metric dictionary**; `Quantity * Price` alone does not establish fully reconciled accounting revenue, and postage, fees, discounts, vouchers, and adjustments remain separately classified until verified.

1. **Transaction & Commercial Analysis (Lens 1):** How do deduplicated commercial transaction lines (`1,014,994` confirmed-merchandise paid lines after removing `22,523` exact cross-sheet overlap rows and operational/voucher codes `23444`, `23574`, `22016`), cancellations (`19,494` `C`-rows), order values, and market shares evolve over `2009-12-01` through `2011-12-09`, including the split between identified (`788,113`) and unidentified (`226,881`) merchandise lines?
2. **Customer Behaviour & Repeat Purchasing (Lens 2):** Among identified customers with qualifying purchase events (excluding cancellations, `3,457` zero-price inventory adjustments, `6` bad-debt adjustments, postage/packing/vouchers, and `TEST001`/`TEST002`), what is the distribution of purchase frequency (`4,234` multi-event vs. `1,618` single-event under confirmed merchandise rules) and inter-purchase intervals (`25.03`-day median; `17.20%` exceeding `90` days)?
3. **Cohort Retention (Lens 2):** How do identified-customer acquisition cohorts retain qualifying purchase activity over subsequent monthly or periodic intervals?
4. **RFM Segmentation (Lens 2):** How do identified customers segment by Recency, Frequency, and Monetary value under explicitly defined qualifying purchase-event and Phase 4 monetary rules?
5. **Product Performance & Returns (Lens 1):** Which of the `4,736` confirmed merchandise `StockCode`s (numeric and verified legacy alphanumeric) drive unit volume and commercial value, which experience elevated cancellation activity, and how do operational, voucher, and `369` unresolved zero-price codes reconcile separately?
6. **Concentration & Seasonality (Lens 1 & Lens 2):** How concentrated is activity across top products, countries, and identified customers, and how do Q4 holiday spikes and weekday trading patterns (e.g., near-absent Saturday trading) shape volume?
7. **Supporting ML Objective — 90-Day Purchase-Inactivity Risk (Lens 2):**
   - **Objective:** Predict whether an eligible customer makes **no qualifying purchase during the next 90 days**.
   - **Explicit Distinction from Permanent Churn:** Purchase inactivity in the next 90 days is **not** permanent churn. Phase 0 evidence across `30,742` repeat-buyer intervals shows **`17.20%`** of natural inter-purchase gaps exceed `90` days, and cutoff inactivity rates vary across seasons (`46.68%` at `2011-09-09` vs. `58.88%` at `2011-06-10` for `>=2` prior purchases).
   - **Scope Guardrail:** Final eligibility thresholds, temporal split design, and model performance remain unverified until downstream pipeline and modeling implementation and evaluation.

---

## 4. Scope and Explicit Exclusions

### 4.1 In Scope
- **Phase 0 Research & Governance:** Dataset card, comprehensive data quality audit, Phase 0 baseline cleaning policy, project charter, and foundational ADRs.
- **Reproducible Analytical Pipeline (`Python`, `Pandas`, `NumPy`, `SQL`, `DuckDB`):** Read-only ingestion of `data/raw/online_retail_II.xlsx`, source-sheet provenance (`source_sheet`, `excel_row`), `100%` row-disposition accounting across all `1,067,371` raw rows, and precomputed DuckDB marts.
- **Dual Analytical Lenses ([ADR-002](./decisions/ADR-002-analytics-lenses.md)):** Explicit separation between Lens 1 (Transaction Analysis) and Lens 2 (Identified-Customer Intelligence).
- **Statistical & ML Pipeline (`statistics`, `scikit-learn`):** Offline training and leakage-free temporal evaluation of the 90-day purchase-inactivity risk model.
- **Backend API (`FastAPI`, `Pydantic`):** Typed REST endpoints reading precomputed DuckDB marts.
- **Frontend Workbench (`React`, `TypeScript`):** Interactive commercial and customer intelligence UI.
- **Automated Testing & CI:** Unit/integration tests for cleaning invariants, reconciliation, DuckDB marts, ML leakage guards, API contracts, and frontend builds.

### 4.2 Explicit Exclusions
- **No Raw Data Mutation:** `data/raw/online_retail_II.xlsx` must never be modified, renamed, moved, or deleted.
- **No Unnecessary Infrastructure:** No Spark, Kafka, Airflow/Dagster, Kubernetes, or external cloud data warehouses ([ADR-001](./decisions/ADR-001-architecture.md)).
- **No Multi-Tenant SaaS Overhead:** No auth/billing portals or speculative microservices.
- **No Unverified Claims:** No claims of permanent churn certainty, final model performance, or fully reconciled accounting revenue prior to empirical model evaluation and the formal metric dictionary.

---

## 5. Technology Direction

| Part | Selected Stack | Role |
| :--- | :--- | :--- |
| **Analytical Pipeline** | Python, Pandas, NumPy, SQL, DuckDB | Auditable batch ingestion, cleaning, and precomputed marts |
| **Statistical & ML Pipeline** | Python, statistics, scikit-learn | 90-day purchase-inactivity modeling and temporal validation |
| **Backend API** | FastAPI, Pydantic | Typed HTTP API querying precomputed DuckDB marts |
| **Frontend Workbench** | React, TypeScript | Interactive workbench consuming typed API responses |
| **Automated Testing & CI** | pytest, TypeScript/UI checks, CI | Invariant, reconciliation, leakage, contract, and build verification |

---

## 6. Planned Deliverables

*Phase 0 baseline documentation deliverables are complete; see [roadmap_progress.md](./roadmap_progress.md) for current task execution status:*

1. **Phase 0 — Project Definition & Dataset Audit (Complete):**
   - `docs/project_charter.md`
   - `docs/research/dataset_card.md`
   - `docs/research/initial_data_quality_audit.md`
   - `docs/methodology/cleaning_policy.md`
   - `docs/decisions/ADR-001-architecture.md`
   - `docs/decisions/ADR-002-analytics-lenses.md`
2. **Subsequent Implementation Roadmap:**
   - **Infrastructure Foundation (Phase 1):** Repository layout, Git/ignores, Python dependencies, FastAPI health shell, DuckDB/settings core, React + Vite + strict TypeScript shell, and quality tooling.
   - **Data Acquisition, Cleaning & Analytical Pipeline (Phase 2+):** Verified official download/checksum provenance, resolution of open cleaning items (`M`, `71` identified zero-price rows, wholesale outliers), `100%`-reconciled ingestion, and precomputed DuckDB commercial/customer marts.
   - **Modeling & Evaluation:** Leakage-free 90-day purchase-inactivity modeling, temporal validation, and calibration outputs.
   - **Metric Dictionary, API & Interactive Workbench:** Formal metric dictionary, analytical FastAPI + Pydantic endpoints, benchmarked queries, interactive React + TypeScript views, and CI verification.

---

## 7. Success Criteria

1. **100% Row Accounting:** All `1,067,371` raw rows in `data/raw/online_retail_II.xlsx` reconcile deterministically across deduplication (`22,523` overlap rows), retained merchandise/within-sheet lines, separated cancellations/adjustments, and excluded test rows with preserved `source_sheet` provenance.
2. **Lens Fidelity and Population Clarity:** Lens 1 retains valid identified and unidentified transaction lines (`Customer ID` present or null); Lens 2 operates strictly on qualifying purchase events from identified customers (`5,852` under strict merchandise baseline), with coverage shares and Phase 4 metric-dictionary definitions surfaced clearly in API and UI.
3. **Benchmark-Validated Performance:** Backend endpoints query precomputed DuckDB marts rather than parsing Excel on request. Representative batch-pipeline and API query workloads will be benchmarked before concrete runtime or latency targets are established.
4. **Honest ML Evaluation:** The 90-day purchase-inactivity model uses leakage-free temporal splits across seasonal cutoffs, reports exact eligible sample sizes, distinguishes 90-day inactivity from permanent churn (`17.20%` >90d repeat gaps), and presents baseline comparisons transparently.
5. **Independent Review Readiness:** Clean repository structure, passing automated tests and CI checks, reproducible setup instructions, and documentation grounded strictly in verified evidence.
