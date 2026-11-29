# Phase 5 Batch 1: Core Customer and Business Analytics Methodology (Tasks 5.1–5.4)

## 1. Scope & Governance

This document defines the analytical methodology, SQL/Python derivations, and empirically verified production findings for **Phase 5, Batch 1** of the DataLens UCI Online Retail II warehouse:

- **Task 5.1 — Exploratory Data Analysis (`EDA`):** Dataset dimensions, temporal coverage, deduplication impact, NULL/unidentified share, extreme line values, and customer/country/SKU concentration.
- **Task 5.2 — Revenue and Seasonality Analysis:** Complete-month vs. partial-month series (`2009-12`–`2011-12`), like-for-like `Jan–Nov` `2010 vs. 2011` YoY comparison, Q4 (`Sep–Nov`) surge, Lens 1 vs. Lens 2 divergence, cancellation volatility, and weekday open-day trading patterns.
- **Task 5.3 — Customer Cohorts and Retention:** Monthly acquisition cohorts (`325` dense cohort-horizon cells), left-censoring in `2009-12`, right-censoring in partial `2011-12`, non-censored horizon retention curve (`M0–M23`), and Q4 seasonal reactivation.
- **Task 5.4 — Deterministic RFM Customer Segmentation:** Version-controlled SQL marts (`marts.mart_rfm_customer_segments`, `marts.mart_rfm_segment_summary`) built over the `5,852` Lens 2 qualifying customers using tie-invariant integer quantile scoring.

> [!IMPORTANT]
> **Upstream Preservation Guarantee:** Batch 1 is read-only with respect to all `14` Phase 3 tables (`staging.*`, `cleaning.*`, `core.*`) and all `6` Phase 4 tables (`marts.mart_commercial_daily`, `marts.mart_commercial_monthly`, `marts.mart_customer_lifetime_kpis`, `marts.mart_cohort_retention_monthly`, `marts.mart_executive_kpi_summary`, `marts.mart_refresh_runs`). All approved Lens 1 (`StockCode` commercial merchandise) and Lens 2 (Lens 1 + identified positive-spend `customer_id`) semantics remain unchanged, and bad-debt/adjustment rows remain excluded without synthetic offsets. Phase 5 Batch 2 (Tasks `5.5–5.8`) is out of scope for this document.

---

## 2. Task 5.1 — Exploratory Data Analysis (`EDA`)

### 2.1 Dataset Scale, Coverage & Pipeline Attrition

Source tables: `staging.raw_transactions`, `cleaning.row_dispositions`, `core.fact_invoice_lines`, and `marts.mart_executive_kpi_summary`.

| Stage / Scope | Row / Entity Count | Notes |
| --- | ---: | --- |
| Raw staged workbook rows (`staging.raw_transactions`) | `1,067,371` | Both sheets (`Year 2009-2010`, `Year 2010-2011`) |
| Exact cross-sheet overlap duplicates removed | `22,523` | Paired across overlapping `2010-12-01`–`2010-12-09` window |
| Deduplicated core fact lines (`core.fact_invoice_lines`) | `1,044,848` | Exact temporal span: `2009-12-01` to `2011-12-09 12:50:00` |
| Calendar days / active trading days | `739` / `604` | `24` complete months + `1` partial month (`2011-12`, `9` days, `8` open days) |
| Distinct raw invoices | `53,628` | Includes cancellations (`C*`), adjustments (`A*`), operational fees, and tests |
| Commercial paid orders (**Lens 1**) | `39,516` | Non-`C`/non-`A`, `quantity > 0`, `price > 0`, `confirmed_merchandise` |
| Qualifying paid customer orders (**Lens 2**) | `36,594` | Lens 1 + `customer_id IS NOT NULL` |
| Unidentified guest commercial orders | `2,922` | `7.39%` of Lens 1 orders; `235,287` deduped rows (`226,881` commercial lines, `22.35%` of commercial lines) |
| Canonical SKUs / Confirmed merchandise SKUs | `5,131` / `4,736` | Operational (`POST`, `DOT`, `M`, etc.), test, and unresolved codes isolated in taxonomy |
| Distinct countries | `43` | UK domestic wholesale + `42` international territories |
| Identified customers / Lens 2 qualifying customers | `5,942` / `5,852` | `90` identified customers have no qualifying paid purchase (cancellation/fee/test only) |

### 2.2 Baseline Commercial Financials & Extremes

Across `core.fact_invoice_lines` (`1,044,848` rows):
- **Line-level value range:** `£-168,469.6000` to `£+168,469.6000` (median `£9.9000`); quantities range `-80,995` to `+80,995` (median `3.0`); unit prices range `£-53,594.3600` to `£38,970.0000` (median `£2.1000`). Both the maximum positive order line (`+80,995` units of `23843` *PAPER CRAFT , LITTLE BIRDIE*, `£168,469.60`) and maximum negative reversal occur in `2011-12`, directly explaining the partial-month cancellation spike.
- **Lens 1 Totals:** Gross Merchandise Sales (`GMS`) = `£19,699,566.1270`; Merchandise Cancellations = `£719,662.9400` (`3.6532%` rate); Net Merchandise Revenue = `£18,979,903.1870`; Lens 1 AOV = `£498.5213`.
- **Lens 2 Totals:** Identified `GMS` = `£17,123,635.9970` (`86.92%` of Lens 1); Identified Merchandise Cancellations = `£713,016.2500` (`4.1639%` rate); Identified Net Merchandise Revenue = `£16,410,619.7470`; Lens 2 AOV = `£467.9356`.
- **Non-Merchandise & Excluded Traffic:** Unidentified guest `GMS` = `£2,575,930.1300` (`13.08%` of Lens 1); Operational charges = `£822,887.7310` vs. operational cancellations = `£745,991.7900`; Positive cancellation exceptions = `£373.5700`; Excluded bad-debt (`A*`) = `£-147,614.0800`; Excluded test records = `£203.5000`. All components sum identically to `total_fact_line_value` = `£18,909,762.1180`.

### 2.3 Concentration & Geographic Structure

- **Customer Pareto Skew (among `5,852` Lens 2 qualifying customers):**
  - Top `1%` of customers (`58` accounts) account for **`32.01%`** (`0.3201`) of identified `GMS`.
  - Top `10%` of customers (`585` accounts) account for **`63.81%`** (`0.6381`) of identified `GMS`.
  - Top `20%` of customers (`1,170` accounts) account for **`77.11%`** (`0.7711`) of identified `GMS`.
- **Top 5 Countries (Lens 1 Commercial `GMS`):**
  1. `United Kingdom`: `£16,854,957.6260` (`85.56%` of Lens 1 `GMS`, `36,184` orders, `5,334` qualifying customers)
  2. `EIRE`: `£623,788.3500` (`581` orders, only `3` qualifying customers — ultra-concentrated wholesale buyers)
  3. `Netherlands`: `£549,775.0600` (`216` orders, `22` qualifying customers)
  4. `Germany`: `£383,847.6710` (`753` orders, `107` qualifying customers)
  5. `France`: `£311,280.8800` (`598` orders, `93` qualifying customers)
- **Top 5 Merchandise SKUs (Lens 1 Paid `GMS`):**
  1. `22423` (*REGENCY CAKESTAND 3 TIER*): `£331,084.2700` (`26,519` units)
  2. `85123A` (*WHITE HANGING HEART T-LIGHT HOLDER*): `£261,509.9300` (`94,839` units)
  3. `85099B` (*JUMBO BAG RED RETROSPOT*): `£182,999.6700` (`97,350` units)
  4. `23843` (*PAPER CRAFT , LITTLE BIRDIE*): `£168,469.6000` (`80,995` units; single bulk order later reversed)
  5. `47566` (*PARTY BUNTING*): `£148,395.9800` (`28,216` units)

### 2.4 Data Limitations Identified in EDA

1. **Right-Censored Terminal Month (`2011-12`):** Ends `2011-12-09 12:50:00` (`9` calendar days / `8` trading days); must be excluded from trend peaks, YoY growth, and retention horizon denominators.
2. **Left-Censored Initial Month (`2009-12`):** Dataset begins mid-operation; existing repeat buyers appear as "new" in `2009-12`.
3. **Unidentified Orders Skew Lens 1 Higher than Lens 2:** `2,922` guest orders carry higher mean order value (making Lens 1 AOV `£498.52` vs. Lens 2 AOV `£467.94`, notably elevated in `2010-12` and `2011-11`).
4. **Wholesale Bulk / Reversal Outliers:** Isolated extreme orders (`23843`, `23166`) drive sharp spikes in monthly cancellation rates (`2011-01` `13.62%`, `2011-12` `28.30%`) without indicating broad product-return degradation.

---

## 3. Task 5.2 — Revenue and Seasonality Analysis

Source tables: `marts.mart_commercial_monthly` (`25` months) and `marts.mart_commercial_daily` (`739` days, filtering `period_date < DATE '2011-12-01'` for complete-month weekday cadence).

### 3.1 Like-for-Like Annual & Q4 Comparison (`Jan–Nov` `2010 vs. 2011`)

Comparing only complete overlapping calendar months (`Jan–Nov`, `11` months each year) avoids December truncation bias (`2011-12` is only `9` days) and excludes `2009-12`:

| Metric (`Jan–Nov` Like-for-Like) | `2010` (`Jan–Nov`) | `2011` (`Jan–Nov`) | YoY Change |
| --- | ---: | ---: | ---: |
| Lens 1 Gross Merchandise Sales (`GMS`) | `£8,628,418.4240` | `£8,876,777.1930` | **`+£248,358.7690` (`+2.88%`)** |
| Lens 1 Commercial Paid Orders | `18,077` | `17,407` | `-670` (`-3.71%`) |
| Peak Q4 Window (`Sep–Nov` `GMS`) | `£3,405,576.1330` | `£3,594,223.2110` | `+£188,647.0780` (`+5.54%`) |

Key findings across the `24` complete calendar months:
- **Peak Full Month:** `2011-11` (`£1,457,333.0300` Lens 1 `GMS`, `2,751` commercial orders), slightly exceeding `2010-11` (`£1,435,680.1220`, `2,719` orders).
- **Trough Full Month:** `2011-02` (`£508,886.2000` Lens 1 `GMS`, `1,093` commercial orders), reflecting post-holiday wholesale restocking lull.
- **Higher Ticket Offset Fewer Orders in 2011:** Total `Jan–Nov` revenue grew `+2.88%` despite `-3.71%` fewer commercial orders (`17,407` vs. `18,077`), driven by Q4 growth (`+5.54%`) and higher AOV in `Aug–Oct 2011` (`£541.66–£566.75` vs. `£482.21–£489.31` in `Aug–Oct 2010`).
- **Cancellation Anomalies vs. Baseline:** Across typical months, Lens 1 gross merchandise cancellation rates sit at `1.2%–3.9%`. Two outliers stand out: `2011-01` (`13.6213%`, `£91,526.30` cancelled on `23166` reversal) and partial `2011-12` (`28.2978%`, `£174,126.76` cancelled on `23843` reversal).
- **Lens 1 vs. Lens 2 Divergence:** Monthly identified `customer_id` share drops noticeably during peak winter gifting/retail seasons — `2010-12` (`36.93%` commercial lines unidentified), `2011-01` (`38.10%` unidentified), and `2011-11` (`£315,599.76` unidentified `GMS`) — explaining why Lens 2 AOV sits `£97.60` below Lens 1 AOV in `2011-11` (`£432.15` vs. `£529.75`).

```mermaid
xychart-beta
    title "Monthly Lens 1 Gross Merchandise Sales (Complete Months, GBP Thousands)"
    x-axis ["09-12", "10-01", "10-02", "10-03", "10-04", "10-05", "10-06", "10-07", "10-08", "10-09", "10-10", "10-11", "10-12", "11-01", "11-02", "11-03", "11-04", "11-05", "11-06", "11-07", "11-08", "11-09", "11-10", "11-11"]
    y-axis "GMS (£K)" 0 --> 1550
    bar [801.1, 613.9, 539.7, 764.3, 649.0, 645.6, 699.3, 634.9, 676.1, 871.9, 1098.0, 1435.7, 777.9, 671.9, 508.9, 691.3, 516.2, 741.2, 738.6, 689.2, 725.3, 1030.3, 1106.5, 1457.3]
```

### 3.2 Weekday Trading Cadence (`2009-12-01` through `2011-11-30`, Full Months Only)

Because the warehouse closes on nearly all Saturdays (`1` active day out of `105` Saturdays!), revenue per **active trading day** (`GMS / active_days`) separates demand intensity from store-open schedule:

| Weekday | Calendar Days | Active Trading Days | Total Lens 1 `GMS` | `GMS` / Active Day | Commercial Orders |
| --- | ---: | ---: | ---: | ---: | ---: |
| `Monday` | `105` | `94` | `£3,424,214.6150` | `£36,427.8151` | `6,245` |
| `Tuesday` | `106` | `104` | `£3,887,992.1820` | `£37,384.5402` | `7,147` |
| `Wednesday` | `106` | `104` | `£3,383,953.1130` | `£32,538.0107` | `7,115` |
| `Thursday` | `106` | `103` | **`£4,019,806.0720`** | **`£39,027.2434`** | **`8,167`** |
| `Friday` | `105` | `98` | `£2,974,450.6630` | `£30,351.5374` | `5,944` |
| `Saturday` | `105` | `1` | `£9,803.0500` | `£9,803.0500` | `30` |
| `Sunday` | `105` | `99` | `£1,801,232.1720` | `£18,194.2644` | `4,824` |

Mid-week B2B wholesale ordering drives peak volume on **Thursday** (`£39,027.24`/open day, `8,167` orders) and **Tuesday** (`£37,384.54`/open day), whereas **Sunday** trading runs at roughly half weekday intensity (`£18,194.26`/open day) and **Saturday** operations occurred on only one historical date (`30` orders).

```mermaid
xychart-beta
    title "Weekday Average Lens 1 GMS per Active Trading Day (£K, Complete Months)"
    x-axis ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    y-axis "GMS / Active Day (£K)" 0 --> 42
    bar [36.4, 37.4, 32.5, 39.0, 30.4, 9.8, 18.2]
```

---

## 4. Task 5.3 — Customer Cohorts and Retention

Source table: `marts.mart_cohort_retention_monthly` (`325` dense rows = `25` cohorts across `period_index` `M0..M24`).

### 4.1 Censoring Boundaries & Horizon Aggregation Rule

Cohort retention is weighted by qualifying cohort acquisition size:

$$\text{Weighted Retention}(h) = \frac{\sum_{c \in \mathcal{C}_h} \text{active\_customers}_{c,h}}{\sum_{c \in \mathcal{C}_h} \text{cohort\_size}_c}$$

Two structural censoring boundaries govern interpretation:
1. **Left-Censoring (`2009-12` Launch Cohort):** `951` customers (`16.25%` of all `5,852` qualifying accounts) generated `£8,333,776.3360` in lifetime qualifying paid spend (**`48.67%`** of total Lens 2 `GMS`). Because the ledger opens on `2009-12-01`, established recurring accounts appear as "new" in `2009-12`, producing much stronger retention (`M1 = 35.02%`, `M3 = 42.48%`, `M6 = 37.64%`, `M12 = 37.64%`, `M23 = 40.59%`) than later true-acquisition cohorts.
2. **Right-Censoring (Partial `2011-12` Observation Month):** Any cohort-horizon cell landing on `2011-12` observes only `9` calendar days (`8` trading days). Computing horizon averages with `NOT is_partial_period` (full months only) eliminates downward censoring distortion:
   - Cohort `2011-11` at `M1` (`2011-12` partial): `14.14%` vs. `2011-10` at `M1` (`2011-11` full): `31.67%`.
   - Cohort `2011-06` at `M6` (`2011-12` partial): `8.33%` vs. `2011-05` at `M6` (`2011-11` full): `26.13%`.
   - Cohort `2010-12` at `M12` (`2011-12` partial): `2.63%` vs. `2010-11` at `M12` (`2011-11` full): `25.15%`.

### 4.2 Cohort Retention Curve & Seasonal Q4 Reactivation

Key full-month-weighted horizon benchmarks (`weighted_retention_full_months_only`):

| Horizon | Observed Cohorts (All / Full Months) | Weighted Retention (All Observed) | Weighted Retention (Full Months Only) |
| --- | --- | ---: | ---: |
| `M0` | `25` / `24` | `100.00%` | `100.00%` |
| `M1` | `24` / `23` | `23.04%` | `23.34%` |
| `M2` | `23` / `22` | `23.29%` | `23.60%` |
| `M3` | `22` / `21` | `24.63%` | `24.98%` |
| `M6` | `19` / `18` | `21.87%` | `22.17%` |
| `M9` | `16` / `15` | `19.06%` | `19.44%` |
| `M12` | `13` / `12` | `22.39%` | **`22.74%`** |
| `M14` (trough) | `11` / `10` | `17.10%` | `18.17%` |
| `M18` | `7` / `6` | `19.59%` | `21.05%` |
| `M23` (`2009-12` only) | `2` / `1` | `30.86%` | `40.59%` |
| `M24` (`2009-12` in `2011-12`) | `1` / `0` | `19.66%` | `N/A` (censored) |

- **Stabilization & Annual Echo:** Across full-month horizons, active retention drops from `100%` at `M0` to **`23.34%`** at `M1`, holds relatively flat (`21.8%–25.0%` over `M1–M7`), dips slightly through `M8–M14` (`18.17%–19.91%`), and exhibits an annual Q4 reactivation bump at **`M12` (`22.74%`)**.
- **Annual Seasonal Buyers:** Q4-acquired cohorts display deep winter-to-spring drop-off followed by strong year-over-year Q4 return: `2010-11` (`n = 326`) drops to `9.51%` at `M3` (`2011-02`) before rebounding to `25.15%` at `M12` (`2011-11`); `2010-09` (`n = 239`) dips to `12.97%` at `M3` (`2010-12`) and rebounds to `22.59%` at `M12` (`2011-09`).
- **Survivor Selection Beyond `M15`:** Horizons `M19–M23` rise mechanically (`23.18%` to `40.59%`) because only early (`2009-12`–`2010-04`) cohorts — dominated by the left-censored `2009-12` base — have sufficient tenure to reach those horizons.

```mermaid
xychart-beta
    title "Weighted Cohort Retention Curve M1 to M23 (Full Months Only, %)"
    x-axis ["M1", "M2", "M3", "M4", "M5", "M6", "M7", "M8", "M9", "M10", "M11", "M12", "M13", "M14", "M15", "M16", "M17", "M18", "M19", "M20", "M21", "M22", "M23"]
    y-axis "Retention (%)" 0 --> 45
    line [23.3, 23.6, 25.0, 22.8, 21.9, 22.2, 21.8, 19.9, 19.4, 19.7, 21.8, 22.7, 19.7, 18.2, 20.3, 20.2, 21.5, 21.1, 23.2, 24.1, 25.6, 29.0, 40.6]
```

---

## 5. Task 5.4 — Deterministic RFM Customer Segmentation

Version-controlled SQL scripts:
- [01_rfm_customer_segments.sql](file:///C:/Users/Nahila/Documents/DevProjects/Personal/DataLens/sql/analytics/01_rfm_customer_segments.sql) -> `marts.mart_rfm_customer_segments` (`5,852` rows)
- [02_rfm_segment_summary.sql](file:///C:/Users/Nahila/Documents/DevProjects/Personal/DataLens/sql/analytics/02_rfm_segment_summary.sql) -> `marts.mart_rfm_segment_summary` (`7` rows)

### 5.1 Population & Feature Definitions

Filtered strictly to `is_lens2_qualifying_customer = TRUE` in `marts.mart_customer_lifetime_kpis` (`5,852` customers; `90` non-qualifying identified customers and guest `customer_id IS NULL` rows excluded):
- **Recency (`R`, `recency_days`):** `DATE_DIFF('day', last_qualifying_date, as_of_cutoff_date)` where `as_of_cutoff_date = 2011-12-09`; observed range `0..738` days (lower is more recent).
- **Frequency (`F`, `frequency_orders`):** `qualifying_paid_invoice_count` (distinct qualifying paid invoices); observed range `1..373` orders (total `36,594` orders).
- **Monetary (`M`, `monetary_spend`):** `qualifying_paid_spend` (`SUM(line_value)` across qualifying paid lines in GBP); observed range `£2.9500..£580,987.0400`, totaling `£17,123,635.9970`.

### 5.2 Tie-Invariant Quantile Scoring Justification

Among the `5,852` qualifying customers, **`1,618` (`27.65%`) have `frequency_orders = 1`** and **`945` (`16.15%`) have `frequency_orders = 2`**. Using DuckDB/SQL `NTILE(5)` would arbitrarily split tied `F = 1` customers across Score `1` (`1,171` rows) and Score `2` (`447` rows) depending on physical scan order, violating reproducibility.

Instead, Task 5.4 scores all three dimensions with deterministic integer quantile binning:

$$\text{score} = 1 + \left\lfloor \frac{(\text{RANK() OVER (ORDER BY metric)} - 1) \times 5}{N} \right\rfloor$$

- `r_score`: ordered by `recency_days DESC` (`5` = smallest/most recent `recency_days`).
- `f_score`: ordered by `frequency_orders ASC` (`5` = highest `frequency_orders`).
- `m_score`: ordered by `monetary_spend ASC` (`5` = highest `monetary_spend`).
- Guaranteed properties: strictly `1..5` (since `0 <= RANK - 1 <= N - 1`), `0` tie contradictions (equal metric values always receive identical scores), and exact deterministic rebuilds.

Verified production score bucket distributions across `5,852` qualifying customers:

| Score | `r_score` Count (`recency_days` range) | `f_score` Count (`frequency_orders` range) | `m_score` Count (`monetary_spend` range) |
| :---: | --- | --- | --- |
| `1` | `1,179` (`408–738` days) | `1,618` (`1–1` order) | `1,171` (`£2.95–£286.60`) |
| `2` | `1,166` (`186–407` days) | `945` (`2–2` orders) | `1,170` (`£287.05–£605.58`) |
| `3` | `1,184` (`58–185` days) | `1,148` (`3–4` orders) | `1,171` (`£605.90–£1,213.05`) |
| `4` | `1,169` (`19–57` days) | `1,025` (`5–8` orders) | `1,170` (`£1,213.13–£2,900.58`) |
| `5` | `1,154` (`0–18` days) | `1,116` (`9–373` orders) | `1,170` (`£2,903.01–£580,987.04`) |

### 5.3 Neutral Behavioral Segments & Empirical Breakdown

Every scored customer is mapped deterministically in `CASE` priority order to one of `7` mutually exclusive neutral segments:

| Segment (`rfm_segment`) | Rule (`CASE` precedence) | Customers (`Share`) | Orders (`Share`) | Qualifying Spend (`Share`) | Median `R` / `F` / `M` | `90d` Active | Single-Order |
| --- | --- | ---: | ---: | ---: | --- | ---: | ---: |
| `High-Recency, High-Frequency, High-Spend` | `R >= 4 AND F >= 4 AND M >= 4` | `1,249` (`21.34%`) | `21,639` (`59.13%`) | **`£11,550,200.4950` (`67.45%`)** | `15d` / `11` / `£4,006.06` | `1,249` | `0` |
| `Moderate-Recency Repeat` | `R = 3 AND F >= 2` | `936` (`15.99%`) | `5,609` (`15.33%`) | `£2,168,132.7070` (`12.66%`) | `95d` / `5` / `£1,417.68` | `430` | `0` |
| `Lower-Recency, High-Historical-Activity` | `R <= 2 AND (F >= 4 OR M >= 4)` | `478` (`8.17%`) | `3,001` (`8.20%`) | `£1,489,601.3530` (`8.70%`) | `365d` / `5` / `£1,732.47` | `0` | `26` |
| `High-Recency, Repeat Multi-Order` | `R >= 4 AND F >= 2` | `839` (`14.34%`) | `2,822` (`7.71%`) | `£992,117.6710` (`5.79%`) | `22d` / `3` / `£799.13` | `839` | `0` |
| `Lower-Recency Repeat` | `R <= 2 AND F >= 2` | `758` (`12.95%`) | `1,931` (`5.28%`) | `£441,611.6800` (`2.58%`) | `389.5d` / `2` / `£546.79` | `0` | `0` |
| `Older / Mid-Recency Single-Order` | `ELSE` (`R <= 3 AND F = 1`) | `1,357` (`23.19%`) | `1,357` (`3.71%`) | `£402,754.3110` (`2.35%`) | `413d` / `1` / `£225.15` | `132` | `1,357` |
| `Recent Single-Order` | `R >= 4 AND F = 1` | `235` (`4.02%`) | `235` (`0.64%`) | `£79,217.7800` (`0.46%`) | `29d` / `1` / `£240.55` | `235` | `235` |
| **Total (`Lens 2` Qualifying)** | — | **`5,852` (`100%`)** | **`36,594` (`100%`)** | **`£17,123,635.9970` (`100%`)** | — | **`2,885`** | **`1,618`** |

**Key Behavioral Insights:**
1. **`High-Recency, High-Frequency, High-Spend` Core:** Just `21.34%` of customers (`1,249` accounts) drive **`67.45%`** (`£11.55M`) of identified `GMS` and `59.13%` of qualifying orders, with `100%` active within `90` days of cutoff (median `15` days recency, `11` orders).
2. **Win-Back & Seasonal Risk Pool:** `Lower-Recency, High-Historical-Activity` (`478` customers, `8.17%`) previously averaged `5` orders and `£1,732.47` median spend (`£1.49M` total), making them the highest-leverage reactivation target (`0` active in trailing `90` days).
3. **Single-Order Tail:** Combined single-order segments (`1,592` customers plus `26` high-spend single-order accounts in `Lower-Recency, High-Historical-Activity` = `1,618` single-order accounts, `27.65%` of base) represent only `2.81%` + minor high-ticket slice of total spend. Note that the `26` accounts with `F = 1`, `R <= 2`, and `M >= 4` highlight why neutral multi-dimensional rules track `single_order_customers` explicitly alongside `frequency_orders`.

```mermaid
xychart-beta
    title "RFM Segment Share: Customers (%) vs. Spend (%)"
    x-axis ["High-RFM", "Mod-Repeat", "LowR-HighAct", "HighR-Repeat", "LowR-Repeat", "Old-1Order", "Rec-1Order"]
    y-axis "Share (%)" 0 --> 70
    bar [21.34, 15.99, 8.17, 14.34, 12.95, 23.19, 4.02]
    bar [67.45, 12.66, 8.70, 5.79, 2.58, 2.35, 0.46]
```

---

## 6. Reproducibility & Verification Commands

All Batch 1 analytics and checks run cleanly against the configured environment (`.venv`):

```powershell
# Persist RFM marts and print EDA, Seasonality, Cohort, and RFM summaries
.venv\Scripts\python.exe -m backend.pipeline.analytics

# Read-only verification against an already-populated DuckDB warehouse
.venv\Scripts\python.exe -m backend.pipeline.analytics --read-only

# Phase 4 independent SQL reconciliation (36/36 checks)
.venv\Scripts\python.exe -m backend.pipeline.validation

# Code quality and full unit/integration test suite (119 tests)
.venv\Scripts\ruff.exe check backend tests
.venv\Scripts\ruff.exe format --check backend tests
.venv\Scripts\pytest.exe
```
