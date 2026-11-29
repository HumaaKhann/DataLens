# Phase 6, Batch 1 â€” 90-Day Purchase-Inactivity Target, Time-Aware Windows & Point-in-Time Features (Tasks 6.1â€“6.3)

**Status:** Verified Complete (Feature Pipeline & Synthetic/Production Validation Only â€” No Model Training Yet)
**Scope Covered:** Original Master Roadmap Tasks **6.1**, **6.2**, and **6.3** (`backend/pipeline/features.py`, `tests/test_phase6_features_batch1.py`)
**Dataset Boundaries Verified:** `2009-12-01` through `2011-12-09 12:50:00` (`core.fact_invoice_lines`; last complete calendar day `2011-12-08`)
**Warehouse State:** Strictly read-only execution over existing DuckDB (`22` existing tables across `staging`, `cleaning`, `core`, and `marts` verified preserved bit-for-bit via `(COUNT(*), BIT_XOR(HASH(src)))`)

---

## 1. Executive Summary

Phase 6, Batch 1 establishes the predictive framing, zero-leakage temporal validation geometry, and deterministic point-in-time feature matrix for DataLens prior to any model training (Tasks **6.4â€“6.7**). Using strictly read-only queries over `core.fact_invoice_lines`, [`backend/pipeline/features.py`](../../backend/pipeline/features.py) builds a `(customer_id, as_of_date)` panel spanning **four non-overlapping 91-day-stepped observation snapshots** (`T1_2010-12-10` through `T4_2011-09-09`):

- **Panel Size:** **`19,075`** eligible customer-snapshot observations across **`5,256`** unique eligible customers (**`4,951`** customers appearing in `>= 2` snapshots; `4,287` appearing in all `4`).
- **Adjacent Future Outcome Overlap:** **`0` days** across every consecutive `(T_k, T_{k+1})` pair (`cross_split_leakage_free = True`).
- **Point-in-Time Feature Set:** **`37`** leakage-free behavioral, cadence, spend-trend, cancellation, censoring, and geography features computed strictly from `calendar_date <= as_of_date`.
- **Target Heterogeneity & Seasonality:** Baseline 90-day inactivity ranges from **`69.40%`** (`T1`, Janâ€“Mar 2011 outcome) and **`64.85%â€“67.97%`** (`T2â€“T3`) down to **`56.49%`** in **`T4`** (Sep 10 â€“ Dec 8, 2011 outcome capturing Q4 holiday restocking). Across snapshots, single-order buyers (`=1` prior qualifying order) show `79.49%â€“90.28%` 90-day inactivity versus `46.64%â€“59.16%` for repeat buyers (`>=2` prior qualifying orders).

---

## 2. Task 6.1 â€” 90-Day Purchase-Inactivity Target (`target_inactive_90d`)

### 2.1 Formal Binary Definition

For an eligible identified customer `c` observed at observation cutoff date `as_of_date`:

$$\text{target\_inactive\_90d}(c, t_0) = \begin{cases} 1 & \text{if } \text{future\_90d\_qualifying\_orders}(c, t_0) = 0 \\ 0 & \text{if } \text{future\_90d\_qualifying\_orders}(c, t_0) \ge 1 \end{cases}$$

where `future_90d_qualifying_orders(c, t_0)` counts distinct qualifying invoices for customer `c` inside the **strictly future, complete 90-day calendar window**:

$$\text{Outcome Window} = (\text{as\_of\_date},\ \text{as\_of\_date} + 90\text{ days}] = [\text{as\_of\_date} + 1\text{ day},\ \text{as\_of\_date} + 90\text{ days}]$$

### 2.2 Justification for the 90-Day Horizon & Lens 2 Qualification Rules

1. **Behavioral Horizon Calibration (Phase 5 Evidence):** Phase 5 (`30,742` empirical repeat inter-purchase intervals) showed a baseline `25.03`-day median repeat gap (`35.13` days excluding the left-censored `2009-12` cohort), with **`17.20%`** of all repeat intervals (`23.22%` post-launch cohort) exceeding `90` days and **`69.29%`** of repeat active spans reaching `>180` days. Ninety days (`~3` months / one commercial quarter) captures meaningful dormancy for active online retail / wholesale buyers while keeping enough non-overlapping temporal snapshots in a 24-month dataset.
2. **Lens 2 Merchandise Qualification:** Both historical eligibility and future outcome events require `is_lens2_qualifying_purchase = TRUE` AND `customer_id IS NOT NULL`. Specifically excluded from counting as active purchases:
   - **Guest / Unidentified orders (`customer_id IS NULL`):** `2,922` Lens 1 commercial orders (`22.3529%` commercial lines) lack customer identity and cannot be attributed cleanly to customer histories or outcomes.
   - **Cancellation (`C*`) invoices, operational StockCodes (`POST`, `DOT`, `M`, `BANK CHARGES`, etc.), zero-price (`0.00`) write-offs, bad debt (`B`), and test accounts (`20999`, `21000`):** These events **never** count as active purchases (`target_inactive_90d` remains `1` if a customer only emits a cancellation, postage line, or Â£0 line during the 90-day outcome window).
3. **Customer Eligibility Rule (`prior_qualifying_orders >= 1` as of `as_of_date`):** Only customers who already completed at least one Lens 2 qualifying paid purchase on `calendar_date <= as_of_date` enter that snapshot's risk set.
   - Customers whose first qualifying purchase occurs strictly after `as_of_date` are excluded from that snapshot (preventing survival/future-entry leakage).
   - Identified accounts with only cancellations or operational charges prior to `as_of_date` (part of the `90` non-qualifying IDs among `5,942` identified IDs dataset-wide) are likewise excluded because they have no prior qualifying purchase to become "inactive" from.

### 2.3 Right-Censoring Protection & Partial-Day Exclusion

`core.fact_invoice_lines` starts at `2009-12-01` and ends at **`2011-12-09 12:50:00`**. Consistent with `sql/marts/01_mart_commercial_daily.sql`, any final calendar day whose latest timestamp precedes `23:59:59` is incomplete (`final_day_is_partial = True`), making **`2011-12-08`** the **`last_complete_calendar_date`**.

- `validate_snapshot_window()` **fails closed** with `IncompleteOutcomeWindowError` whenever `as_of_date + 90 days > last_complete_calendar_date`.
- Consequently, **`2011-09-09`** (`2011-09-09 + 90 days = 2011-12-08`) is the latest leakage-free, uncensored observation snapshot supported by Online Retail II.

### 2.4 Critical Distinction: 90-Day Inactivity vs. Permanent Churn

`target_inactive_90d = 1` indicates **absence of a qualifying paid order during the next 90 calendar days**, **not** irreversible contractual churn:

- Phase 5 demonstrated strong annual/Q4 restocking (cohort retention rebounding at `M12` to `22.74%`) and long repeat return intervals (`17.20%â€“23.22%` of eventual repeat orders happen `>90` days apart).
- Therefore, downstream models trained on `target_inactive_90d` estimate **short-term 90-day dormancy risk / reactivation priority**, rather than true customer death.

---

## 3. Task 6.2 â€” Time-Aware Training and Validation Windows

### 3.1 Rejection of Random Splitting

Random row splitting (`train_test_split` over transactions or panel rows) is prohibited for two independent structural reasons:

1. **Temporal / Future-Target Leakage:** Random customer splits mix future holiday regimes (`Q4 2011`) into training and leak overlapping outcome windows across splits.
2. **Clustered Panel Correlation:** `4,951` of `5,256` eligible customers appear across multiple snapshots (`4,287` appear in all `4` snapshots), so naive row-level random splitting places the exact same customer in both train and validation/test sets at overlapping dates.

### 3.2 Approved Non-Overlapping Chronological Snapshot Schedule (`91`-Day Step)

Stepping backward from `last_complete_calendar_date - 90 days = 2011-09-09` in `DEFAULT_WINDOW_STEP_DAYS = 91` (`OUTCOME_WINDOW_DAYS + 1`) subject to `history_days_available >= 365` (`MIN_RECOMMENDED_HISTORY_DAYS`) guarantees **`0` days of outcome overlap** between every adjacent pair `(T_k.outcome_end_date < T_{k+1}.outcome_start_date)` and matches the exact baseline quarterly dates established in `docs/research/initial_data_quality_audit.md`:

| Snapshot ID | Split Role | `as_of_date` | History Range (`history_days`) | Outcome Range (`90d` Complete) | Eligible (`=1` / `>=2` prior) | Excluded (`0` prior) | Inactive `90d` Count | Active `90d` Count | Inactivity Rate (Overall / `=1` / `>=2`) |
| :--- | :--- | :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: |
| `T1_2010-12-10` | `train` | `2010-12-10` | `2009-12-01`..`2010-12-10` (`375d`) | `2010-12-11`..`2011-03-10` | `4,287` (`1,410` / `2,877`) | `1,655` | `2,975` | `1,312` | **`69.40%`** (`90.28%` / `59.16%`) |
| `T2_2011-03-11` | `train` | `2011-03-11` | `2009-12-01`..`2011-03-11` (`466d`) | `2011-03-12`..`2011-06-09` | `4,581` (`1,517` / `3,064`) | `1,361` | `2,971` | `1,610` | **`64.85%`** (`84.11%` / `55.32%`) |
| `T3_2011-06-10` | `validation` | `2011-06-10` | `2009-12-01`..`2011-06-10` (`557d`) | `2011-06-11`..`2011-09-08` | `4,951` (`1,547` / `3,404`) | `991` | `3,365` | `1,586` | **`67.97%`** (`88.17%` / `58.78%`) |
| `T4_2011-09-09` | `holdout_test` | `2011-09-09` | `2009-12-01`..`2011-09-09` (`648d`) | `2011-09-10`..`2011-12-08` | `5,256` (`1,575` / `3,681`) | `686` | `2,969` | `2,287` | **`56.49%`** (`79.49%` / `46.64%`) |
| **Total Panel** | **Chronological** | `T1..T4` | Expanding (`375d -> 648d`) | **0-day adjacent overlap** | **`19,075` rows** | `â€”` | `12,280` | `6,795` | **`64.38%` pooled** |

*Note:* Across every snapshot, `eligible_customers + excluded_no_prior_purchase_customers = 5,942` (all distinct identified `customer_id`s in `core.fact_invoice_lines`).

### 3.3 Repeated Customers Across Snapshots & Downstream Modeling Guidance

- **Multiplicity Distribution (`5,256` unique eligible customers across `19,075` rows):**
  - `1` snapshot only: **`305`** customers (`5.80%`)
  - `2` snapshots: **`370`** customers (`7.04%`)
  - `3` snapshots: **`294`** customers (`5.59%`)
  - All `4` snapshots (`T1â€“T4`): **`4,287`** customers (`81.56%`)
- **Why this happens:** By design, live scoring evaluates the active historical customer base each quarter (`T1..T4`). Training (`T1 + T2`, `8,868` rows) is strictly prior to validation (`T3`, `4,951` rows), which is strictly prior to untouched holdout test (`T4`, `5,256` rows), with `0` days of outcome overlap across boundaries.
- **Implication for Tasks `6.4â€“6.7`:** Models **must** treat `T4` as the single untouched temporal holdout test, compute cluster/customer-bootstrap confidence intervals (resampling by `customer_id`, not naive panel rows), and evaluate probability calibration carefully under `T4`'s **`~11.5â€“12.9` percentage-point lower inactivity base rate** (`56.49%` vs. `64.85%â€“69.40%`).

---

## 4. Task 6.3 â€” Point-in-Time Customer Features (`37` Features)

### 4.1 Zero-Leakage Isolation Guarantees

1. **Direct Core Fact Filtering:** [`backend/pipeline/features.py`](../../backend/pipeline/features.py) reads **only** `core.fact_invoice_lines` filtered strictly by `calendar_date <= as_of_date` and `customer_id IS NOT NULL` for every feature and eligibility check.
2. **No Lifetime Mart/Dimension Contamination:** It **never** reads lifetime aggregates from `core.dim_customer`, `marts.mart_customer_lifetime_kpis`, or `marts.mart_rfm_customer_segments` (which summarize through `2011-12-09`).
3. **Midnight Timestamp Safety:** Because the Phase 1 audit established that `0` of `83` multi-timestamp invoices cross midnight, `calendar_date <= as_of_date` produces identical cutoffs under invoice `MIN(timestamp)` and `MAX(timestamp)`.
4. **Target/Identifier Exclusion from Model Inputs:** `customer_id`, `as_of_date`, `snapshot_id`, `split_role`, `snapshot_index`, `outcome_start_date`, `outcome_end_date`, `target_inactive_90d`, and `future_90d_qualifying_orders` are key/metadata/target columns and are **excluded** from `IMPLEMENTED_FEATURE_NAMES` (`37` model input features).

### 4.2 Complete Feature Dictionary (`37` Features)

*(Missingness counts and percentages measured across all `19,075` production panel rows.)*

#### Group A â€” Recency, Tenure & Censoring Context (`5` features)

| Feature | Exact Definition (`<= as_of_date`, Lens 2 Qualifying) | Type / Bounds | Missing (`N` / `%`) | NULL / Edge-Case Rule |
| :--- | :--- | :--- | ---: | :--- |
| `recency_days` | `(as_of_date - MAX(calendar_date))` in days | `int >= 0` | `0` (`0.00%`) | `0` if purchased on `as_of_date` |
| `tenure_days` | `(as_of_date - MIN(calendar_date))` in days | `int >= 0` | `0` (`0.00%`) | Days since first observed qualifying order |
| `active_span_days` | `(MAX(calendar_date) - MIN(calendar_date))` in days | `int >= 0` | `0` (`0.00%`) | `0` when all orders fall on 1 day or 1 order |
| `is_left_censored_2009_12` | `1` (`True`) iff first observed qualifying order was in `2009-12`, else `0` | `bool` | `0` (`0.00%`) | Explicit launch-month pre-existing buyer flag |
| `is_mature_90d_history` | `1` (`True`) iff `tenure_days >= 90`, else `0` | `bool` | `0` (`0.00%`) | Distinguishes newly acquired `<90d` buyers |

#### Group B â€” Cumulative Activity, Monetary Value & Breadth (`8` features)

| Feature | Exact Definition (`<= as_of_date`, Lens 2 Qualifying) | Type / Bounds | Missing (`N` / `%`) | NULL / Edge-Case Rule |
| :--- | :--- | :--- | ---: | :--- |
| `prior_qualifying_orders` | `COUNT(DISTINCT invoice)` | `int >= 1` | `0` (`0.00%`) | Always `>= 1` by eligibility filter |
| `prior_qualifying_lines` | `COUNT(*)` qualifying lines | `int >= 1` | `0` (`0.00%`) | Invoice-line count |
| `prior_qualifying_units` | `SUM(quantity)` across qualifying lines | `int >= 1` | `0` (`0.00%`) | Total paid units |
| `prior_distinct_skus` | `COUNT(DISTINCT stock_code_canonical)` | `int >= 1` | `0` (`0.00%`) | Catalog assortment breadth |
| `prior_qualifying_spend` | `SUM(line_value)` in GBP (`DECIMAL(18,4)`) | `Decimal > 0` | `0` (`0.00%`) | Gross Lens 2 merchandise spend to date |
| `prior_aov` | `prior_qualifying_spend / prior_qualifying_orders` | `Decimal > 0` | `0` (`0.00%`) | Exact numerator/denominator AOV (`q4`) |
| `prior_order_frequency_per_30d` | `(prior_qualifying_orders * 30) / MAX(1, tenure_days + 1)` | `Decimal > 0` | `0` (`0.00%`) | Inclusive tenure rate (`q6`); bounded for day-0 buyers |
| `is_repeat_customer_as_of` | `prior_qualifying_orders >= 2` | `bool` | `0` (`0.00%`) | Binary repeat status (`T4`: `70.03%` repeat) |

#### Group C â€” Multi-Horizon Trailing Activity (`8` features)

*(Lookback windows `[as_of_date - (W - 1), as_of_date]` inclusive so `W` calendar days end on `as_of_date`.)*

| Feature | Lookback Window | Type / Bounds | Missing (`N` / `%`) | NULL / Edge-Case Rule |
| :--- | :--- | :--- | ---: | :--- |
| `orders_last_30d` | `[as_of - 29d, as_of]` | `int >= 0` | `0` (`0.00%`) | `0` if no orders in past `30` days |
| `orders_last_90d` | `[as_of - 89d, as_of]` | `int >= 0` | `0` (`0.00%`) | `0` if no orders in past `90` days |
| `orders_last_180d` | `[as_of - 179d, as_of]` | `int >= 0` | `0` (`0.00%`) | `0` if no orders in past `180` days |
| `orders_last_365d` | `[as_of - 364d, as_of]` | `int >= 0` | `0` (`0.00%`) | `0` if no orders in past `365` days |
| `spend_last_30d` | `[as_of - 29d, as_of]` | `Decimal >= 0` | `0` (`0.00%`) | `0.0000` if no spend in past `30` days |
| `spend_last_90d` | `[as_of - 89d, as_of]` | `Decimal >= 0` | `0` (`0.00%`) | `0.0000` if no spend in past `90` days |
| `spend_last_180d` | `[as_of - 179d, as_of]` | `Decimal >= 0` | `0` (`0.00%`) | `0.0000` if no spend in past `180` days |
| `spend_last_365d` | `[as_of - 364d, as_of]` | `Decimal >= 0` | `0` (`0.00%`) | `0.0000` if no spend in past `365` days |

#### Group D â€” Recent 90-Day vs. Prior 90-Day Momentum (`4` features)

| Feature | Exact Definition | Type / Bounds | Missing (`N` / `%`) | NULL / Edge-Case Rule |
| :--- | :--- | :--- | ---: | :--- |
| `orders_prev_90d` | Distinct qualifying orders in `[as_of - 179d, as_of - 90d]` | `int >= 0` | `0` (`0.00%`) | Disjoint preceding 90d block (`0` if silent/new) |
| `spend_prev_90d` | Qualifying spend in `[as_of - 179d, as_of - 90d]` | `Decimal >= 0` | `0` (`0.00%`) | `0.0000` if silent/new in prior block |
| `spend_trend_90d_delta` | `spend_last_90d - spend_prev_90d` | `Decimal` | `0` (`0.00%`) | Always defined (negative = decelerating spend) |
| `spend_trend_90d_ratio` | `spend_last_90d / spend_prev_90d` | `Decimal \| None` | **`10,751` (`56.36%`)** | **`None`** iff `spend_prev_90d == 0` (avoids artificial `0/0` or `inf` coercion; downstream imputers must handle alongside `spend_trend_90d_delta`) |

#### Group E â€” Empirical Purchase Cadence & Hazard (`7` features)

*(Inter-purchase timestamps computed across distinct `(invoice, invoice_event_timestamp)` ordered chronologically via `DATE_DIFF('second', LAG(ts), ts) / 86400.0` strictly for `calendar_date <= as_of_date`.)*

| Feature | Exact Definition | Type / Bounds | Missing (`N` / `%`) | NULL / Edge-Case Rule |
| :--- | :--- | :--- | ---: | :--- |
| `gap_count` | Number of observed inter-order gaps (`prior_qualifying_orders - 1`) | `int >= 0` | `0` (`0.00%`) | `0` for 1-order buyers |
| `gap_mean_days` | Arithmetic mean of inter-order gaps in days | `float \| None` | **`6,049` (`31.71%`)** | **`None`** iff `gap_count == 0` (`1,410 + 1,517 + 1,547 + 1,575 = 6,049` single-order rows) |
| `gap_median_days` | Median of inter-order gaps in days | `float \| None` | **`6,049` (`31.71%`)** | **`None`** iff `gap_count == 0` |
| `gap_std_days` | Sample std dev (`n - 1`) of inter-order gaps | `float \| None` | **`9,381` (`49.18%`)** | **`None`** iff `gap_count < 2` (`<= 2` prior orders) |
| `gap_min_days` | Minimum inter-order gap in days | `float \| None` | **`6,049` (`31.71%`)** | **`None`** iff `gap_count == 0` |
| `gap_max_days` | Maximum inter-order gap in days | `float \| None` | **`6,049` (`31.71%`)** | **`None`** iff `gap_count == 0` |
| `recency_to_median_gap_ratio` | `recency_days / gap_median_days` | `float \| None` | **`6,049` (`31.71%`)** | **`None`** iff `gap_count == 0` or `gap_median_days == 0` (e.g., same-second invoices) |

#### Group F â€” Prior Cancellation Exposure (`3` features)

| Feature | Exact Definition (`calendar_date <= as_of_date`) | Type / Bounds | Missing (`N` / `%`) | NULL / Edge-Case Rule |
| :--- | :--- | :--- | ---: | :--- |
| `prior_merch_cancel_invoices` | `COUNT(DISTINCT invoice)` where `disposition_class = 'cancellation_C_merchandise'` | `int >= 0` | `0` (`0.00%`) | Unlinked `C`-prefix merchandise exposure |
| `prior_merch_cancel_value` | Positive magnitude `-SUM(line_value)` of merchandise cancellations | `Decimal >= 0` | `0` (`0.00%`) | `0.0000` when no prior cancellations |
| `prior_cancel_to_spend_ratio` | `prior_merch_cancel_value / prior_qualifying_spend` | `Decimal >= 0` | `0` (`0.00%`) | `prior_qualifying_spend > 0` for all eligible rows |

#### Group G â€” Geography (`2` features)

| Feature | Exact Definition (`calendar_date <= as_of_date`) | Type / Bounds | Missing (`N` / `%`) | NULL / Edge-Case Rule |
| :--- | :--- | :--- | ---: | :--- |
| `prior_primary_country` | Qualifying-spend-dominant historical `country` (`ORDER BY country_spend DESC, country_lines DESC, country ASC`) | `str` | `0` (`0.00%`) | Computed strictly from historical qualifying lines (tie-broken lexicographically) |
| `is_uk_primary_as_of` | `1` (`True`) iff `prior_primary_country == 'United Kingdom'`, else `0` | `bool` | `0` (`0.00%`) | Derived directly from point-in-time `prior_primary_country` |

---

## 5. Verification, Reproducibility & Limitations

1. **Automated Unit & Leakage Verification ([`tests/test_phase6_features_batch1.py`](../../tests/test_phase6_features_batch1.py)):** `8` deterministic tests on synthetic DuckDB fixtures verify exact `(as_of, as_of + 90d]` boundary days, exclusion of guest / `C*` / `POST` / zero-price events from both eligibility and future active counts, fail-closed `IncompleteOutcomeWindowError` on partial-day final boundaries and insufficient spans, exact 4-snapshot `0`-overlap planning, **bit-for-bit invariance of all `37` features under arbitrary post-cutoff transactions**, repeated-customer panel uniqueness (`(customer_id, as_of_date)`), structural `None` arithmetic for `gap_*` and `spend_trend_90d_ratio`, and deterministic CLI/pipeline repeatability with zero DB mutation.
2. **Read-Only Production Validation:** Running `.\.venv\Scripts\python.exe -m backend.pipeline.features --json` reproduced `19,075` panel rows across `T1..T4` and preserved all `22` DuckDB production tables bit-for-bit (`before == after` row counts and `BIT_XOR(HASH(src))` checksums).
3. **Key Limitations Preserved for Batch 2 Modeling:**
   - **Seasonal Base-Rate Shift (`T4` = `56.49%` vs. `T1â€“T3` = `64.85%â€“69.40%`):** Models trained on Decâ€“Jun cutoffs must be evaluated explicitly for probability calibration under Q4 peak buying.
   - **Left-Censoring (`2009-12` Launch Cohort):** `is_left_censored_2009_12` captures pre-existing buyers whose `tenure_days` and `prior_qualifying_orders` are truncated at `2009-12-01`.
   - **Structural Missingness (`gap_std_days` `49.18%`, `spend_trend_90d_ratio` `56.36%`):** Missingness is **not random** â€” it directly encodes `<=2`-order buyers (`gap_std_days IS NULL`) and dormant/newly-acquired accounts with zero prior-90d spend (`spend_trend_90d_ratio IS NULL`); Batch 2 preprocessing must use missingness-preserving tree splits or missing-indicator + median imputation fitted strictly on training snapshots (`T1 + T2`).
   - **Repeatability:** Re-run from workspace root via `.\.venv\Scripts\python.exe -m backend.pipeline.features --json`.
