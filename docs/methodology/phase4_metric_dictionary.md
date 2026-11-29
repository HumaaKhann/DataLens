# DataLens — Phase 4 Official Metric Dictionary (Task 4.6)

- **Last updated:** 2026-11-29
- **Stage:** Phase 4 — Authoritative Metric Dictionary, Independent Reconciliation & Edge-Case Governance (`Tasks 4.6–4.9`)
- **Upstream Dependencies:**
  - [Phase 4 Batch 1 Metric Definitions](./phase4_batch1_metric_definitions.md) (`Tasks 4.1–4.5`)
  - [Phase 3 Cleaning Specification](./phase3_cleaning_specification.md) & [Cleaning Policy Baseline](./cleaning_policy.md)
  - [ADR-001 Architecture](../decisions/ADR-001-architecture.md) & [ADR-002 Dual Analytical Lenses](../decisions/ADR-002-analytics-lenses.md)
- **Dataset Scope:** UCI Online Retail II (`data/raw/online_retail_II.xlsx`), `2009-12-01 07:45:00` through `2011-12-09 12:50:00` (`1,067,371` raw -> `1,044,848` deduplicated rows)

---

## 1. Mart Catalog & Column Inventory Overview

This dictionary documents every KPI and supporting column published across the five version-controlled DuckDB tables in schema `marts` (refreshed atomically by [`backend/pipeline/marts.py`](../../backend/pipeline/marts.py)):

| Target Table | SQL Source | Grain | Production Rows | Primary Entities & Coverage |
| :--- | :--- | :--- | ---: | :--- |
| **`marts.mart_commercial_daily`** | [`sql/marts/01_mart_commercial_daily.sql`](../../sql/marts/01_mart_commercial_daily.sql) | `calendar_date` (`DATE`) | `739` | Full continuous calendar (`604` trading days + `135` zero-row days), daily Lens 1/2 revenue, cancellations, exclusions, orders, AOV, unidentified shares |
| **`marts.mart_commercial_monthly`** | [`sql/marts/02_mart_commercial_monthly.sql`](../../sql/marts/02_mart_commercial_monthly.sql) | `period_month` (`DATE`, 1st of month) | `25` | Monthly Lens 1/2 revenue, cancellations, orders, AOV, active/new/returning/in-month repeat, MoM retention, trailing `90d` active, `is_partial_period` |
| **`marts.mart_customer_lifetime_kpis`** | [`sql/marts/03_mart_customer_lifetime_kpis.sql`](../../sql/marts/03_mart_customer_lifetime_kpis.sql) | `customer_id` (`BIGINT`) | `5,942` | All identified customers (`5,852` Lens 2 qualifying vs. `90` non-qualifying), spend, AOV, identified net revenue, 3 repeat grains, `90d` active at cutoff |
| **`marts.mart_cohort_retention_monthly`** | [`sql/marts/04_mart_cohort_retention_monthly.sql`](../../sql/marts/04_mart_cohort_retention_monthly.sql) | `(cohort_month, period_month)` | `325` | Dense monthly Lens 2 acquisition cohort triangle (`period_index >= 0`), M0 cohort size, retained buyers, repeat buyers, retention rate, cohort AOV |
| **`marts.mart_executive_kpi_summary`** | [`sql/marts/05_mart_executive_kpi_summary.sql`](../../sql/marts/05_mart_executive_kpi_summary.sql) | Single baseline row (`summary_scope = 'dataset_baseline'`) | `1` | Authoritative end-to-end financial reconciliation bridge (`£18,909,762.1180`), Lens 1/2 revenue, AOVs, orders, repeat rates, and cutoff active totals |

---

## 2. Structural Dimensions, Calendar Flags & Metadata Columns

These structural, identifier, and period-integrity columns anchor grains cleanly across marts (all are **non-monetary metadata**; calendar attributes join cleanly 1:1 from `core.dim_date`):

| Column(s) | Marts | Definition, Grain, NULLs & Window Rules |
| :--- | :--- | :--- |
| `calendar_date`, `date_key`, `year`, `quarter`, `month`, `day_of_week`, `day_name`, `is_weekend`, `is_saturday`, `has_transactions`, `has_commercial_transactions`, `closure_reason` | `01_daily` (`DATE`/`INTEGER`/`VARCHAR`/`BOOLEAN`) | Exact daily calendar grid (`739` days `2009-12-01..2011-12-09`) from `core.dim_date`. Zero-row days (`135`) have `has_transactions = FALSE` and `closure_reason IN ('saturday' [104], 'holiday_or_closure' [31])`; trading days have `closure_reason = NULL`. |
| `period_month`, `year_month`, `period_start_date`, `period_end_date`, `calendar_days_observed`, `active_trading_days` | `02_monthly`, `04_cohort` | Month start (`YYYY-MM-01`), `'YYYY-MM'` label, first/last `dim_date` calendar day observed inside the slice, total days in slice, and trading days with `has_transactions = TRUE`. |
| `is_partial_period` | `01_daily`, `02_monthly`, `04_cohort` | `BOOLEAN`. `TRUE` on `01_daily` when `calendar_date = max_fact_date` and `CAST(max_fact_timestamp AS TIME) < '23:59:59'` (`2011-12-09 12:50:00`). `TRUE` on `02_monthly`/`04_cohort` when observed slice starts after the 1st OR ends before month end (`2011-12` ends `2011-12-09 < 2011-12-31`). Prevents truncated-window drops from being misread as demand collapse. |
| `summary_scope`, `min_calendar_date`, `max_calendar_date`, `max_invoice_timestamp`, `calendar_day_count`, `active_trading_day_count`, `as_of_cutoff_date` | `05_summary`, `03_customer` | Dataset observation boundaries (`2009-12-01` .. `2011-12-09 12:50:00`, `739` calendar days, `604` trading days, cutoff `2011-12-09`). `NULL` only on completely empty warehouse schemas. |
| `customer_id`, `is_lens2_qualifying_customer`, `primary_qualifying_country`, `is_multi_country_customer`, `qualifying_paid_multi_country_customer` | `03_customer` | `5,942` identified `customer_id`s from `core.dim_customer` (excludes `NULL` guest customers). `primary_qualifying_country = NULL` for the `90` non-qualifying IDs; `13` multi-country overall vs. `12` qualifying multi-country (`12745` excluded from qualifying multi-country because sole EIRE row is `ADJUST`). |
| `cohort_month`, `cohort_year_month`, `period_year_month`, `period_index`, `first_any_transaction_at`, `last_any_transaction_at`, `first_qualifying_purchase_at`, `last_qualifying_purchase_at`, `first_qualifying_date`, `last_qualifying_date`, `active_span_days` | `03_customer`, `04_cohort` | `cohort_month = CAST(DATE_TRUNC('month', first_qualifying_purchase_at) AS DATE)` using `invoice_event_timestamp = MIN(invoice_date) OVER (PARTITION BY invoice)`. `period_index = DATE_DIFF('month', cohort_month, period_month)` (`>= 0`). Non-qualifying customers (`90`) have `NULL` qualifying timestamps/dates/`cohort_month`/`active_span_days`. |

---

## 3. Financial Revenue, Cancellation & Audit Reconciliation KPIs (Task 4.1)

> [!IMPORTANT]
> **Strict Monetary Distinction:** Never equate **Gross Merchandise Sales** (`£19,699,566.1270`), **Net Merchandise Revenue** (`£18,979,903.1870`), **Identified Net Merchandise Revenue** (`£16,410,619.7470`), **Operational Charges/Cancellations** (`+£822,887.7310` / `-£745,991.7900`), and **Total Deduped Fact-Line Value** (`£18,909,762.1180`). Operational fees (`AMAZONFEE`, `BANK CHARGES`, `CRUK`, `M` Manual, postage `POST`/`DOT`/`C2`/`23444`/`23574`, discounts `D`/`ADJUST*`, samples `S`, gift vouchers `22016`/`GIFT_*`), bad debt (`B`, `-£147,614.0800`), and test rows (`TEST001`/`TEST002`, `+£203.5000`) are explicitly segregated from confirmed merchandise KPIs.

### `gross_merchandise_sales`
- **Business Definition:** Total gross invoiced value (`DECIMAL(18,4)`) of valid paid confirmed merchandise across all commercial transactions (identified customers and guest checkouts), before deducting `C`-prefixed cancellations or adding non-merchandise operational fees.
- **Exact Formula:** `CAST(COALESCE(SUM(line_value) FILTER (WHERE is_lens1_commercial), 0) AS DECIMAL(18, 4))`
- **Numerator / Denominator:** Direct additive sum (not a ratio).
- **Data Grain:** Line-aggregated cleanly to `calendar_date` (`01`), `period_month` (`02`), and `summary_scope` (`05`).
- **Source Table & Columns:** `core.fact_invoice_lines` (`line_value`, `is_lens1_commercial`, `calendar_date`).
- **Inclusion / Exclusion Rules:** Includes `valid_paid_merchandise_identified` + `valid_paid_merchandise_unidentified` (`1,014,994` rows). Excludes cross-sheet overlap duplicates (`22,523`), all `C`-cancellations, operational/fee/postage/voucher lines (`is_operational_charge`), inventory write-offs (`3,393`), zero-price rows (`6,021` non-test), `A`-bad-debt (`6`), and `TEST001`/`TEST002` (`17`).
- **Analytical Lens:** **Lens 1 (Transaction Analysis)** — **Additive** across time, SKU, country, and customer/guest partition (`identified + unidentified == gross_merchandise_sales`).
- **NULL & Zero-Denominator Behavior:** `line_value` is `NOT NULL`; empty/closure dates return `0.0000` via `COALESCE(..., 0)`.
- **Date-Window & Period-Boundary Rules:** Grouped on `CAST(invoice_date AS DATE)` (`calendar_date`); `0` invoices span midnight. Truncated final slice `2011-12-09` flagged `is_partial_period = TRUE`.
- **Cancellation Treatment:** Excludes all credit notes (`C`-invoices) completely.
- **Known Limitations & Cautions:** Includes `17` paid `PADS` rows at nominal `£0.0010` (`£0.0170` total, negligible impact) and legitimate wholesale extreme transactions (`581483` `+£168,469.60`, `541431` `+£77,183.60`).
- **Example Interpretation:** Baseline production `gross_merchandise_sales = £19,699,566.1270` (`£17,123,635.9970` identified + `£2,575,930.1300` unidentified guest sales).

### `identified_gross_merchandise_sales` *(and `qualifying_paid_spend` / `cohort_period_gross_merch_revenue`)*
- **Business Definition:** Total paid confirmed-merchandise spend (`DECIMAL(18,4)`) attributable to identified customers (`customer_id IS NOT NULL`), before deducting customer cancellations.
- **Exact Formula:** `CAST(COALESCE(SUM(line_value) FILTER (WHERE is_lens2_qualifying_purchase), 0) AS DECIMAL(18, 4))` (`core.dim_customer.qualifying_paid_spend` on `03_customer`; cohort sum on `04_cohort`).
- **Numerator / Denominator:** Direct additive sum.
- **Data Grain:** `calendar_date` (`01`), `period_month` (`02`), `customer_id` (`03`), `(cohort_month, period_month)` (`04`), and `summary_scope` (`05`).
- **Source Table & Columns:** `core.fact_invoice_lines` (`line_value`, `is_lens2_qualifying_purchase`, `customer_id`, `calendar_date`); `core.dim_customer` (`qualifying_paid_spend`).
- **Inclusion / Exclusion Rules:** Includes `valid_paid_merchandise_identified` (`788,113` rows across `5,852` qualifying customers). Excludes all `customer_id IS NULL` rows (`226,881` guest lines = `£2,575,930.1300`), cancellations, operational lines, zero-price, write-offs, bad debt, and tests.
- **Analytical Lens:** **Lens 2 (Identified-Customer Intelligence)** — **Additive**.
- **NULL & Zero-Denominator Behavior:** `0` for `NULL`-customer or closure periods; `0.0000` for the `90` non-qualifying customers in `03_customer`.
- **Date-Window & Period-Boundary Rules:** Line `calendar_date`; `04_cohort` attributes lines via `calendar_date` to cohorts defined by `DATE_TRUNC('month', first_qualifying_purchase_at)`.
- **Cancellation Treatment:** Gross paid purchases prior to `C`-cancellations.
- **Known Limitations & Cautions:** Understates total store demand by `13.0761%` (`£2,575,930.1300` guest sales). Cannot be reconciled against Lens 1 totals without adding `unidentified_gross_merchandise_sales`.
- **Example Interpretation:** Baseline production `identified_gross_merchandise_sales = £17,123,635.9970`, reconciling identically across `01` daily, `02` monthly, `03` customer lifetime (`SUM(qualifying_paid_spend)`), `04` cohort (`SUM`), and `05` executive summary.

### `unidentified_gross_merchandise_sales`
- **Business Definition:** Paid confirmed-merchandise sales (`DECIMAL(18,4)`) lacking `Customer ID` (`customer_id IS NULL`).
- **Exact Formula:** `CAST(COALESCE(SUM(line_value) FILTER (WHERE disposition_class = 'valid_paid_merchandise_unidentified'), 0) AS DECIMAL(18, 4))`
- **Numerator / Denominator:** Direct additive sum.
- **Data Grain:** `calendar_date` (`01`), `period_month` (`02`), `summary_scope` (`05`).
- **Source Table & Columns:** `core.fact_invoice_lines` (`line_value`, `disposition_class`, `customer_id`).
- **Inclusion / Exclusion Rules:** Strictly `valid_paid_merchandise_unidentified` (`226,881` rows). Never enters Lens 2.
- **Analytical Lens:** **Lens 1 Transparency Component** — **Additive**.
- **NULL & Zero-Denominator Behavior:** `customer_id` is SQL `NULL` on every contributing row; empty periods yield `0.0000`.
- **Date-Window & Period-Boundary Rules:** Aggregated on `calendar_date`.
- **Cancellation Treatment:** Excludes unidentified credit notes (`£6,646.6900`).
- **Known Limitations & Cautions:** Average value per unidentified commercial order (`£881.5640`) exceeds identified AOV (`£467.9356`), indicating wholesale/over-the-counter checkouts captured without CRM IDs.
- **Example Interpretation:** `£2,575,930.1300` (`13.0761%` of Lens 1 gross merchandise sales).

### `merchandise_cancellation_value` *(and `identified_merchandise_cancellation_value`)*
- **Business Definition:** Positive magnitude (`DECIMAL(18,4)`) of `C`-prefixed credit notes canceling confirmed merchandise (`disposition_class = 'cancellation_C_merchandise'`). Exposed as a positive deduction magnitude (`-SUM(line_value)`) so subtraction formulas are unambiguous.
- **Exact Formula:** `CAST(COALESCE(-SUM(line_value) FILTER (WHERE disposition_class = 'cancellation_C_merchandise'), 0) AS DECIMAL(18, 4))` (and `AND is_customer_identified` for identified scope).
- **Numerator / Denominator:** Direct additive sum.
- **Data Grain:** `calendar_date` (`01`), `period_month` (`02`), `customer_id` (`03` identified only), `summary_scope` (`05`).
- **Source Table & Columns:** `core.fact_invoice_lines` (`line_value`, `disposition_class`, `is_customer_identified`).
- **Inclusion / Exclusion Rules:** Includes `17,971` deduplicated `cancellation_C_merchandise` lines (`17,639` identified + `332` unidentified). Strictly excludes `cancellation_C_operational_other` (`1,189` lines, `-£745,991.7900`), `C496350` (`+£373.5700`), `4` `C`-prefixed `TEST001` lines (`test_record`), inventory write-offs, and bad debt.
- **Analytical Lens:** **Lens 1** (`merchandise_cancellation_value`) / **Lens 2 Context** (`identified_merchandise_cancellation_value`) — **Additive**.
- **NULL & Zero-Denominator Behavior:** Empty periods return `0.0000`. Unidentified cancellations (`£6,646.6900`) are included in Lens 1 and excluded from Lens 2 / `03_customer`.
- **Date-Window & Period-Boundary Rules:** Recognized at the cancellation's `calendar_date` (`invoice_date`), NOT matched back to original purchase date (`0 / 19,165` direct invoice-ID matches exist).
- **Cancellation Treatment:** Represents negated sum (`-SUM` of negative line values) so `gross - cancel == net`.
- **Known Limitations & Cautions:** Single-transaction reversals (`C581484` `-£168,469.60` on `2011-12-09`; `C541433` `-£77,183.60`) dominate short-window totals; includes left-censored cancellations of pre-`2009-12-01` sales.
- **Example Interpretation:** Production Lens 1 `merchandise_cancellation_value = £719,662.9400` (`£713,016.2500` identified + `£6,646.6900` unidentified).

### `net_merchandise_revenue` & `identified_net_merchandise_revenue`
- **Business Definition:** Confirmed merchandise revenue (`DECIMAL(18,4)`) net of period confirmed-merchandise `C`-cancellations.
- **Exact Formula:** `CAST(gross_merchandise_sales - merchandise_cancellation_value AS DECIMAL(18, 4))` (and `identified_gross_merchandise_sales - identified_merchandise_cancellation_value`).
- **Numerator / Denominator:** Derived additive difference (`gross` + signed negative `C`-merchandise).
- **Data Grain:** `calendar_date` (`01`), `period_month` (`02`), `customer_id` (`03` identified only), `summary_scope` (`05`).
- **Source Table & Columns:** Derived over `core.fact_invoice_lines` (`is_lens1_commercial`, `is_lens2_qualifying_purchase`, `disposition_class = 'cancellation_C_merchandise'`, `line_value`).
- **Inclusion / Exclusion Rules:** Includes paid merchandise minus merchandise credit notes; excludes operational fees/discounts/postage/vouchers, `C496350`, write-offs, test records, and bad debt.
- **Analytical Lens:** **Lens 1** (`net_merchandise_revenue`) / **Lens 2 Context** (`identified_net_merchandise_revenue`) — **Additive**.
- **NULL & Zero-Denominator Behavior:** Yields `0.0000` on closure days (`has_transactions = FALSE`); **can be negative** on thin days/customers where credit notes exceed same-day/customer purchases (e.g., `customer_id`-level cancellation-only accounts `90` have `identified_net_merchandise_revenue <= 0`, and reversal days like `C541433` can go negative).
- **Date-Window & Period-Boundary Rules:** Combines period sales and period cancellations on `calendar_date`.
- **Cancellation Treatment:** Period-recognized deduction (`unlinked`); cross-category `M`-reversals such as `556444` (`+£38,970.00`) vs. `C556445` (`M`, `-£38,970.00`) leave `+£38,970.00` inside merchandise and `-£38,970.00` inside `operational_cancellation_value` (not netted silently).
- **Known Limitations & Cautions:** `0` operational shipping/fee deductions occur here; cross-category operational credit notes like `C556445` are intentionally reflected in operational audit columns pending any accounting reclassification.
- **Example Interpretation:** Production `net_merchandise_revenue = £18,979,903.1870`; `identified_net_merchandise_revenue = £16,410,619.7470` (identical across `01`, `02`, `03` customer sum, and `05` summary).

### `merchandise_cancellation_rate` & `identified_merchandise_cancellation_rate`
- **Business Definition:** Period merchandise cancellation value expressed as a fraction (`DECIMAL(18,6)`) of period gross merchandise sales.
- **Exact Formula:** `CAST(merchandise_cancellation_value / NULLIF(gross_merchandise_sales, 0) AS DECIMAL(18, 6))` (and identified numerator/denominator on `05`).
- **Numerator / Denominator:** Numerator = `merchandise_cancellation_value`; Denominator = `gross_merchandise_sales`.
- **Data Grain:** `calendar_date` (`01`), `period_month` (`02`), `summary_scope` (`05` includes both Lens 1 & identified rate).
- **Source Table & Columns:** `marts` aggregates over `core.fact_invoice_lines`.
- **Inclusion / Exclusion Rules:** Confirmed merchandise scope only (operational credit notes excluded so `AMAZONFEE` / `M` reversals do not inflate product return rates).
- **Analytical Lens:** **Lens 1** (`merchandise_cancellation_rate`) / **Lens 2 Context** (`identified_merchandise_cancellation_rate`) — **Non-additive ratio** (must recompute from summed numerators & denominators, never average daily/monthly rates).
- **NULL & Zero-Denominator Behavior:** `NULLIF(gross, 0)` yields SQL `NULL` on closure/cancellation-only days where `gross_merchandise_sales = 0.0000`.
- **Date-Window & Period-Boundary Rules:** Co-period ratio on `calendar_date`; truncated `2011-12` (`9` days) exhibits `0.282978` (`28.30%`) due to `C581484` arriving on `2011-12-09`.
- **Cancellation Treatment:** Period flow ratio (cancellation value in period / sales value in period), not a cohort-matched order return rate; **can exceed `1.0`** when prior-period reversals exceed current-day sales.
- **Known Limitations & Cautions:** Sensitive to wholesale single-line reversals (`C581484`, `C541433`).
- **Example Interpretation:** Baseline production Lens 1 rate = `0.036532` (`3.6532%`); identified rate = `0.041639` (`4.1639%`).

### `operational_charge_value`, `operational_cancellation_value` *(incl. `identified_operational_*`)*, `positive_cancel_exception_value`, `excluded_bad_debt_value`, `excluded_test_value`, & `total_fact_line_value`
- **Business Definition:** Explicit reconciliation bridge columns (`DECIMAL(18,4)`) accounting for 100% of non-merchandise monetary flows in `core.fact_invoice_lines`:
  - `operational_charge_value`: paid non-`C/A` operational/shipping/fee/discount/sample/voucher lines (`is_operational_charge = TRUE`, `4,649` rows = `+£822,887.7310`; identified subset in `03_customer` = `+£307,689.1810`).
  - `operational_cancellation_value`: positive magnitude (`-SUM(line_value)`) of `cancellation_C_operational_other` (`1,189` rows = `£745,991.7900`, dominated by `-£285,923.2200` fees and `-£422,565.5100` `M` Manual).
  - `positive_cancel_exception_value`: exceptional positive `C`-row `C496350` (`M`, `qty=+1`, `+£373.5700`).
  - `excluded_bad_debt_value`: `6` `A`-prefixed / `StockCode='B'` rows (`-£147,614.0800`; isolated, never netted/paired).
  - `excluded_test_value`: `17` `TEST001`/`TEST002` rows (`+£203.5000`).
  - `total_fact_line_value`: raw deduplicated `SUM(line_value)` across all `1,044,848` fact rows (`£18,909,762.1180`).
- **Exact Formula:** Exact invariant bridge: `net_merchandise_revenue + operational_charge_value - operational_cancellation_value + positive_cancel_exception_value + excluded_bad_debt_value + excluded_test_value == total_fact_line_value`.
- **Grain & Additivity:** All six are **Additive** across `01_daily`, `02_monthly`, and `05_summary` (with customer-attributed operational charges on `03_customer`).
- **NULL & Exclusion Rules:** `COALESCE(..., 0)` returns `0.0000` when absent; zero-price write-offs (`£0.0000`) contribute zero monetary delta.
- **Known Limitations & Cautions:** Operational charges/cancellations remain intentionally outside product revenue pending downstream finance policy; bad-debt adjustments remain permanently outside commercial revenue and product analytics.
- **Example Interpretation:** Production bridge: `18,979,903.1870 + 822,887.7310 - 745,991.7900 + 373.5700 - 147,614.0800 + 203.5000 = £18,909,762.1180`.

---

## 4. Invoice, Order, Line, Unit & Customer Count KPIs (Task 4.2)

### `commercial_order_count` & `qualifying_order_count` *(and `unidentified_commercial_order_count`)*
- **Business Definition:** Distinct commercial invoice counts (`BIGINT`), separated strictly from `53,628` raw `Invoice` strings:
  - `commercial_order_count` (**Lens 1**): distinct invoices containing `>= 1` `is_lens1_commercial` line (`39,516` orders).
  - `qualifying_order_count` (**Lens 2**, `qualifying_paid_invoice_count` on `03`, `cohort_period_orders` on `04`): distinct invoices containing `>= 1` `is_lens2_qualifying_purchase` line (`36,594` orders).
  - `unidentified_commercial_order_count` (**Lens 1 Transparency**): distinct guest invoices containing `>= 1` `valid_paid_merchandise_unidentified` line (`2,922` orders; `39,516 = 36,594 + 2,922` exact partition because `0` invoices mix identified and NULL customers).
- **Exact Formula:** `COUNT(DISTINCT invoice) FILTER (WHERE is_lens1_commercial)` / `FILTER (WHERE is_lens2_qualifying_purchase)` / `FILTER (WHERE disposition_class = 'valid_paid_merchandise_unidentified')`.
- **Inclusion / Exclusion Rules:** Excludes `8,288` cancellation `C`-invoices (`0` overlap with paid merchandise), `3,393` write-off slips, `1,858` free/zero-price-only slips, `550` operational-only invoices (`POST`, `AMAZONFEE`, `ADJUST`, `M`), `17` test slips, and `6` bad-debt slips. Mixed invoices containing paid merchandise + `POST`/zero-price (`3,921` + `105` invoices) count **once** per distinct `invoice`. Zero Lens 2 orders consist solely of nominal `PADS` (`0` sensitivity diff).
- **Additivity:** **Additive across non-overlapping days and months** (`0` multi-timestamp invoices cross midnight), **Additive across non-overlapping customer sets**; **Non-additive across product/category slices** (a single invoice spans multiple SKUs).
- **NULL & Duplicate Handling:** Within-sheet basket repeats count once per `invoice`; multi-timestamp splits (`83` invoices) count once per `invoice`; `0` NULL `invoice`s.
- **Known Limitations & Cautions:** Assumes 1 `invoice` identifier represents 1 commercial order; never sum across SKUs.
- **Example Interpretation:** Baseline production: `39,516` commercial orders (`36,594` Lens 2 + `2,922` unidentified guest).

### `merchandise_cancellation_invoice_count` & `total_cancellation_invoice_count`
- **Business Definition:** Distinct `C`-prefixed credit-note invoices (`BIGINT`): `merchandise_cancellation_invoice_count` (`disposition_class = 'cancellation_C_merchandise'`, `7,404` total = `7,265` merch-only + `139` mixed merch+operational) vs. `total_cancellation_invoice_count` (`is_cancellation = TRUE`, `8,288`, adding `884` operational-only `C`-invoices). Both exclude `C`-prefixed `TEST001` rows.
- **Lens & Additivity:** Lens 1 (`01`, `02`, `05`; identified merch subset on `03_customer`). **Additive across time/disjoint invoices**.
- **Example Interpretation:** `7,404` merchandise cancellation invoices out of `8,288` actual cancellation credit notes.

### `core_line_count`, `deduped_fact_lines`, `commercial_line_count`, `qualifying_line_count`, `unidentified_commercial_line_count`, `merchandise_cancellation_line_count`, `nominal_price_line_count`, `excluded_test_line_count`, `excluded_bad_debt_line_count`, `total_deduped_line_count`, `cancellation_line_count`, `commercial_units_sold`, & `qualifying_units_sold`
- **Business Definition:** Explicit line-item (`BIGINT`) and net unit quantity (`HUGEINT`) volumes reconciling `1,044,848` deduplicated fact lines (`22,523` overlap rows excluded in cleaning):
  - `commercial_line_count` (`1,014,994`) = `qualifying_line_count` (`788,113`) + `unidentified_commercial_line_count` (`226,881`).
  - `nominal_price_line_count` (`17` `PADS` `£0.0010`), `excluded_test_line_count` (`17`), `excluded_bad_debt_line_count` (`6`), `merchandise_cancellation_line_count` (`17,971`).
  - `commercial_units_sold` (`SUM(quantity) FILTER (WHERE is_lens1_commercial)`), `qualifying_units_sold` / `qualifying_units_purchased` (`SUM(quantity) FILTER (WHERE is_lens2_qualifying_purchase)`).
- **Additivity:** Strictly **Additive** across all grains (`01`, `02`, `03`, `04`, `05`).
- **Duplicate Handling:** Retains valid within-sheet repeated basket scans (`6,865` Sheet 1; `5,268` Sheet 2) per locked Phase 3 policy.

### `unidentified_commercial_line_share` & `unidentified_commercial_value_share`
- **Business Definition:** ADR-002 mandatory Lens 1 transparency ratios (`DECIMAL(18,6)`) reporting the guest (`customer_id IS NULL`) share of commercial lines and gross merchandise value.
- **Exact Formula:**
  - `CAST(CAST(unidentified_commercial_line_count AS DECIMAL(18, 6)) / NULLIF(CAST(commercial_line_count AS DECIMAL(18, 6)), 0) AS DECIMAL(18, 6))`
  - `CAST(unidentified_gross_merchandise_sales / NULLIF(gross_merchandise_sales, 0) AS DECIMAL(18, 6))`
- **Lens & Additivity:** **Lens 1 Transparency** — **Non-additive ratio**.
- **NULL Behavior:** `NULL` when `commercial_line_count = 0` or `gross_merchandise_sales = 0`.
- **Example Interpretation:** Baseline production: `22.3529%` (`0.223529`) of commercial lines and `13.0761%` (`0.130761`) of gross merchandise sales lack `Customer ID`.

### `identified_customer_count`, `qualifying_customer_count`, `repeat_qualifying_customers`, & `single_order_qualifying_customers`
- **Business Definition:** Lifetime identified-customer headcounts (`BIGINT`):
  - `identified_customer_count`: total non-null IDs in `core.dim_customer` (`5,942`).
  - `qualifying_customer_count`: **Lens 2** buyers with `>= 1` `is_lens2_qualifying_purchase` (`5,852`; excludes `90` cancellation/writeoff/operational/zero-price-only IDs).
  - `repeat_qualifying_customers` (`4,234`) & `single_order_qualifying_customers` (`1,618`): partition of `5,852` (`qualifying_paid_invoice_count >= 2` vs. `= 1`).
- **Additivity:** Additive across disjoint customers; **NEVER sum across periods**.

---

## 5. AOV & Repeat-Purchase KPIs (Task 4.3)

### `lens1_merchandise_aov`, `lens2_qualifying_aov`, `customer_qualifying_aov`, & `cohort_period_aov`
- **Business Definition:** Average gross paid confirmed-merchandise basket value (`DECIMAL(18,4)`) per distinct paid merchandise invoice within its exact lens/grain:
  - `lens1_merchandise_aov` (**Lens 1**): `gross_merchandise_sales / NULLIF(commercial_order_count, 0)` (`£498.5213`).
  - `lens2_qualifying_aov` (**Lens 2**): `identified_gross_merchandise_sales / NULLIF(qualifying_order_count, 0)` (`£467.9356`).
  - `customer_qualifying_aov` (**Lens 2, Customer** on `03_customer`): `qualifying_paid_spend / NULLIF(qualifying_paid_invoice_count, 0)`.
  - `cohort_period_aov` (**Lens 2, Cohort-Month** on `04_cohort`): `cohort_period_gross_merch_revenue / NULLIF(cohort_period_orders, 0)`.
- **Inclusion / Exclusion & Denominator Scope:** Numerators & denominators strictly use paid confirmed-merchandise invoices; `C`-cancellations, operational add-ons (`POST`, fees), test records, and free/write-off slips are excluded from both numerator and denominator. Does **not** subtract later credit notes from checkout basket AOV (`net_revenue / orders = £480.3093` is realized net per order, intentionally not conflated with checkout AOV).
- **Additivity:** **Non-additive ratio** across time, cohorts, or customers.
- **NULL Behavior:** Zero paid orders yield SQL `NULL` (including all `90` non-qualifying customers in `03_customer`, closure days in `01_daily`, and zero-activity cohort cells in `04_cohort`).
- **Known Limitations & Cautions:** Guest checkouts (`£881.5640` avg order) lift Lens 1 AOV `~£30.59` above Lens 2 AOV; single wholesale orders (`581483` `£168,469.60`) skew period means.

### `is_repeat_customer_invoice`, `is_repeat_customer_timestamp`, `is_repeat_customer_day`, `lifetime_repeat_purchase_rate`, `repeat_order_share`, `in_period_repeat_customers`, & `in_period_repeat_customer_share`
- **Business Definition & Resolved Grain Ambiguity:** Measures repeat buying strictly inside **Lens 2 (`is_lens2_qualifying_purchase`)** across three documented grains on `03_customer`:
  - `is_repeat_customer_invoice` *(Primary)*: `qualifying_paid_invoice_count >= 2` (**`4,234`** / `5,852`).
  - `is_repeat_customer_timestamp` *(Sensitivity)*: `qualifying_event_timestamp_count >= 2` (**`4,232`**; 2 customers placed 2 invoices within the same minute).
  - `is_repeat_customer_day` *(Sensitivity)*: `qualifying_purchase_day_count >= 2` (**`4,179`**; 55 buyers only repeated intra-day).
  - `lifetime_repeat_purchase_rate` (**Non-additive**): `CAST(repeat_qualifying_customers AS DECIMAL(18,6)) / NULLIF(CAST(qualifying_customer_count AS DECIMAL(18,6)), 0)` (`0.723513` = `72.3513%`).
  - `repeat_order_share` (**Non-additive**): `CAST(qualifying_order_count - qualifying_customer_count AS DECIMAL(18,6)) / NULLIF(CAST(qualifying_order_count AS DECIMAL(18,6)), 0)` (`30,742 / 36,594 = 84.0083%` orders beyond customer's 1st order).
  - `in_period_repeat_customers` & `in_period_repeat_customer_share`: customers placing `>= 2` qualifying invoices inside a single month (`02_monthly`, `04_cohort`) divided by period active / cohort buyers. **Non-additive across months**.
- **NULL Behavior:** Non-qualifying customers (`90`) evaluate `FALSE` on repeat booleans; zero denominators return SQL `NULL`.

---

## 6. Active Customer & Retention KPIs (Task 4.4)

### `active_qualifying_customers`, `new_qualifying_customers`, `returning_qualifying_customers`, & `returning_customer_share`
- **Business Definition:** Monthly/daily Lens 2 active customer decomposition (`BIGINT` counts, `DECIMAL(18,6)` share):
  - `active_qualifying_customers`: `COUNT(DISTINCT customer_id) FILTER (WHERE is_lens2_qualifying_purchase)`.
  - `new_qualifying_customers`: active buyers whose `DATE_TRUNC('month', first_qualifying_purchase_at) = period_month` (sums cleanly across months to `5,852`).
  - `returning_qualifying_customers`: active buyers whose `DATE_TRUNC('month', first_qualifying_purchase_at) < period_month`. Guarantee: `new + returning == active` in every period.
  - `returning_customer_share`: `CAST(returning AS DECIMAL(18,6)) / NULLIF(CAST(active AS DECIMAL(18,6)), 0)`.
- **Lens & Additivity:** **Lens 2**. `new_qualifying_customers` sums to `5,852`; `active`, `returning`, and `returning_customer_share` are **Non-additive across time**.
- **Known Limitations & Cautions:** `2009-12` (`951` customers) appears 100% "new" due to left censoring prior to `2009-12-01`; `2011-12` (`614` active) is truncated to `9` days (`is_partial_period = TRUE`).

### `trailing_90d_active_customers`, `trailing_90d_active_customers_at_cutoff`, & `is_active_trailing_90d_at_cutoff`
- **Business Definition:** Customers with `>= 1` **Lens 2** qualifying purchase inside the inclusive 90-day calendar window **`[cutoff_date - INTERVAL '89 days', cutoff_date]`** (`period_end_date` per month in `02_monthly`, `max(calendar_date) = 2011-12-09` -> `[2011-09-11, 2011-12-09]` in `03_customer` and `05_summary`). Aligned directly with DataLens's Phase 5 `90`-day purchase-inactivity definition.
- **Exact Formula:** Deduplicated `(customer_id, calendar_date)` presence matching `p.calendar_date BETWEEN CAST(cutoff - INTERVAL '89 days' AS DATE) AND cutoff` (zero join fan-out).
- **Lens & Additivity:** **Lens 2** (`is_active_trailing_90d_at_cutoff` additive at customer grain to `2,885`; monthly `trailing_90d_active_customers` is **Non-additive across months**).
- **Known Limitations & Cautions:** `2009-12` and `2010-01` observe `< 90` days of history from dataset launch `2009-12-01`.
- **Example Interpretation:** `2,885` (`49.30%`) of the `5,852` qualifying customers purchased in the final 90 days ending `2011-12-09`.

### `mom_retained_customers` & `mom_retention_rate`
- **Business Definition:** Consecutive month-over-month active buyer retention (**Lens 2**): customers with `>= 1` qualifying order in both month `M - 1` (`prev.period_month + INTERVAL '1 month' = curr.period_month`) and month `M`, divided by month `M - 1`'s active qualifying customers.
- **Exact Formula:** `CAST(CAST(mom_retained_customers AS DECIMAL(18, 6)) / NULLIF(CAST(prev_month_active_customers AS DECIMAL(18, 6)), 0) AS DECIMAL(18, 6))`.
- **NULL Behavior & Boundary Rules:** First observed month (`2009-12`) and any month following a zero-active month return `NULL` for `mom_retention_rate` (`mom_retained_customers = 0`).
- **Known Limitations & Cautions:** Because `17.20%` of natural repeat intervals exceed 90 days (`25.03`-day median), consecutive-month retention systematically reads lower than multi-month cohort retention and drops sharply in truncated `2011-12` (`0.222892` over 9 days vs. `0.452608` in `2011-11`).

### `cohort_size`, `retained_customers`, & `cohort_retention_rate` *(in `mart_cohort_retention_monthly`)*
- **Business Definition:** Monthly acquisition cohort retention (**Lens 2**):
  - `cohort_size` (`BIGINT`): total qualifying buyers acquired in `cohort_month`. Constant across all `period_index >= 0` for that cohort (`SUM(cohort_size) FILTER (WHERE period_index = 0) == 5,852`).
  - `retained_customers` (`BIGINT`): distinct customers from `cohort_month` placing `>= 1` qualifying order in `period_month`. Distinct from `in_period_repeat_customers` (who placed `>= 2` orders within `period_month`). At `period_index = 0` (`M0`), `retained_customers == cohort_size` by construction (`cohort_retention_rate = 1.000000`).
  - `cohort_retention_rate` (`DECIMAL(18,6)`): `CAST(CAST(COALESCE(retained_customers, 0) AS DECIMAL(18, 6)) / NULLIF(CAST(cohort_size AS DECIMAL(18, 6)), 0) AS DECIMAL(18, 6))`.
- **Grid Guarantees & NULL Behavior:** Dense `(cohort_month, period_month)` matrix across all observed months `>= cohort_month` preserves zero-activity cells cleanly (`retained_customers = 0`, `cohort_retention_rate = 0.000000`, `cohort_period_aov = NULL`).
- **Example Interpretation:** Cohort `2009-12` (`cohort_size = 951`) retains `1.000000` (`951`) at `M0`, `0.350158` (`333`) at `M1`, `0.333333` (`317`) at `M2`, `0.424816` (`404`) at `M3`, and `0.196635` (`187`) at partial `M24` (`2011-12`).

---

## 7. Task 4.7 Independent SQL Validation Summary
Independent reconciliation executed via [`backend/pipeline/validation.py`](../../backend/pipeline/validation.py) directly against upstream **`cleaning.row_dispositions`** (`NOT is_overlap_duplicate`, without relying on `core` dimension joins, `is_lens1_commercial`/`is_lens2_qualifying_purchase` flags, or mart CTEs, and using SQL `INTERSECT` for MoM retention and invoice-level `MIN(invoice_date)` derivation for cohorts):
- Verified exact `0.0000` / `0`-row discrepancy across **all five marts** on production (`marts_b1_20261128T192057Z_f9571579`): financial metrics, cancellations, operational & excluded bridge totals, customer net revenue (`£16,410,619.7470`), order/customer counts, all `3` repeat grains (`4,234` / `4,232` / `4,179`), daily & monthly active/new/returning/MoM series (`25` months, `0` divergences), trailing `90d` (`2,885`), and all `325` cohort grid cells (`5,852` `M0` buyers, `36,594` orders, `£17,123,635.9970` revenue).

---

## 8. Task 4.8 DuckDB Query Performance & Plan Evidence
Measured on production `data/marts/datalens.duckdb` (`1,044,848` `core.fact_invoice_lines` rows; 5 warm runs each; `EXPLAIN ANALYZE` verified):

| Query / Mart | Median Latency | Engine Time (`EXPLAIN ANALYZE`) | Plan Characteristics & Findings |
| :--- | ---: | ---: | :--- |
| `01_mart_commercial_daily.sql` (`739` rows) | `136.2 ms` | `0.0933 s` | Single `SEQ_SCAN` on `fact_invoice_lines` + `dim_date`; `HASH_GROUP_BY` distinct invoice aggregations dominate thread time (`~80 ms` each); zero `NESTED_LOOP_JOIN`. |
| `02_mart_commercial_monthly.sql` (`25` rows) | `149.9 ms` | `0.155 s` | 3 narrow column-pruned scans on `fact_invoice_lines` (pushed `is_lens2_qualifying_purchase` filter to `788,113` rows for customer/date sets); `0` fan-out. |
| `03_mart_customer_lifetime_kpis.sql` (`5,942` rows) | `194.8 ms` | `0.0781 s` | Single `SEQ_SCAN` each on `fact_invoice_lines` and `dim_customer`; clean `HASH_JOIN` on `customer_id`. |
| `04_mart_cohort_retention_monthly.sql` (`325` rows) | `47.0 ms` | `0.0544 s` | Single pre-aggregated `fact_invoice_lines` scan collapsed cleanly by `(customer_id, month)` before small `325`-cell cohort grid join. |
| `05_mart_executive_kpi_summary.sql` (`1` row) | `81.9 ms` | `0.0806 s` | Independent scalar aggregations + pushed `(customer_id, calendar_date)` trailing `90d` distinct pair scan. |
| `validate_batch1_marts_on_connection` | `23.5 ms` | — | Cross-mart mathematical & cohort dense-grid invariant checks. |
| Full atomic 5-mart refresh (`refresh_batch1_marts`) | `0.713 s` | — | End-to-end DDL/DML + validation inside atomic transaction. |
| Materialized `marts.*` serving reads (`01`..`05`) | `0.72 – 2.69 ms` | — | `~50x–190x` faster API/dashboard serving latency vs. cold core scans. |

- **Optimization Decision:** **No SQL rewrite or index/materialization complexity added.** All 5 mart builds execute in `< 0.2 s` individually (`0.713 s` combined atomically) with clean vectorized columnar plans, zero fan-out joins, and `< 3 ms` read latency on materialized marts. Adding intermediate spool CTEs or persistent indexes is unjustified for DuckDB at `~1.04M` rows.
