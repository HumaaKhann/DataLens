# Phase 5 Evidence-Based Analytical Report (Batch 1 & Batch 2 Consolidated: Tasks 5.1–5.8)

- **Document Role:** Deliverable for **Task 5.8** integrating **Phase 5 Batch 1 (`Tasks 5.1–5.4`)** and **Batch 2 (`Tasks 5.5–5.7`)** verified outputs from [analytics.py](file:///C:/Users/Nahila/Documents/DevProjects/Personal/DataLens/backend/pipeline/analytics.py) and [analytics_batch2.py](file:///C:/Users/Nahila/Documents/DevProjects/Personal/DataLens/backend/pipeline/analytics_batch2.py).
- **Observation Window:** `2009-12-01` through `2011-12-09 12:50:00` (`739` calendar days, `604` open trading days, `24` complete calendar months plus partial `9`-day `2011-12`). Cutoff date (`as_of_cutoff_date`): `2011-12-09`.
- **Reproducibility Seed:** `seed = 20261129`, `B = 2,000` bootstrap resamples (`numpy.random.default_rng`), read-only DuckDB warehouse `data/marts/datalens.duckdb` (`22` preserved tables verified bit-for-bit).

---

## 1. Executive Summary

DataLens establishes an audited, dual-lens commercial baseline across `1,067,371` raw workbook rows (`1,044,848` deduplicated fact lines) from the UCI Online Retail II ledger:

1. **Dual-Lens Revenue & Population Reconciliation:** Commercial confirmed-merchandise Gross Merchandise Sales (**Lens 1 `GMS`**) total **`£19,699,566.1270`** across `39,516` paid invoices, yielding **`£18,979,903.1870`** in net merchandise revenue after **`£719,662.9400`** in unlinked `C`-prefixed credit notes (`3.6532%` period flow ratio). **Lens 2** (`5,852` qualifying identified buyers, `36,594` orders) accounts for **`£17,123,635.9970`** (`86.92%` of Lens 1 `GMS`), reconciling exactly with Task `5.4` RFM Monetary Spend (`£17,123,635.9970`). Guest orders without `Customer ID` (`2,922` invoices) supply the remaining **`£2,575,930.1300`** (`13.08%`).
2. **Extreme Customer Pareto & Heavy Wholesale Core (`Task 5.5`):** Qualifying customer spend is highly concentrated (`Gini = 0.740170`, 95% bootstrap CI `[0.7101, 0.7685]`): the top **`10%`** (`586` accounts) generate **`63.81%`** (`£10,926,878.9670`, 95% CI `[59.47%, 67.86%]`), and the top **`1%`** (`59` accounts) generate **`32.01%`** (`£5,481,392.4730`). Buyers with `11+` qualifying orders (`14.76%` of customers = `864` accounts) contribute **`64.50%`** of Lens 2 spend (`£11.05M`), whereas single-order accounts (`27.65%` = `1,618`) contribute `3.26%`.
3. **Bimodal Guest Tail vs. Identified Basket (`Tasks 5.2–5.3, 5.7`):** Like-for-like complete-month `Jan–Nov` Lens 1 `GMS` grew **`+2.88%`** (`£8,628,418.42` → `£8,876,777.19`) in `2011` despite `670` fewer orders. Although guest mean AOV (`£881.56`) is higher than identified mean AOV (`£467.94`), guest **median** order GMS (`£184.48`, `95% CI [155.25, 206.95]`) is lower than identified median order GMS (`£303.08`, `95% CI [301.88, 304.25]`; `H-A4` invoice-grain $r = +0.126$, `P95/P99` = `£3,758.25 / £6,328.72` vs. `£1,221.55 / £3,528.02`). This pattern is consistent with a heavier guest upper tail, though observational comparison does not establish its causal origin, and identified invoices remain dependent at customer grain.
4. **SKU Concentration & Concentrated Cancellation Exposure (`Task 5.6`):** Among `5,131` canonical StockCodes, `4,736` are confirmed merchandise (`4,722` with paid sales, `SKU Gini = 0.747166`, 95% CI `[0.7326, 0.7613]`, top `10%` = `61.90%` of `GMS`), cleanly isolated from `395` operational/test/unresolved codes. Just two extreme wholesale order-reversal SKUs (`23843` at `£168,469.60` and `23166` at `£77,479.64`) represent **`34.18%`** (`£245,949.2400`) of all `£719,662.9400` merchandise cancellations; excluding those two drops the catalog-wide cancellation-to-gross ratio from **`3.65%`** to **`2.40%`**. Among `2,479` volume-filtered SKUs (`paid_lines >= 20`, `GMS >= £1,000`), specific lighting/decorative families (e.g., *Cherry Lights* `79323B`/`79323G`/`79323S`/`79323W`, *Willow Branch Lights* `79341`) show persistent multi-invoice cancellation exposure warranting quality review.

---

## 2. Dataset Scope, Analytical Populations & Metric Reconciliation

All metrics strictly preserve [ADR-002](../decisions/ADR-002-analytics-lenses.md) and the [Phase 4 Metric Dictionary](./phase4_metric_dictionary.md):

| Scope / Population | Entity / Line Count | Gross Value (`GBP`) | Merchandise Cancellations (`C`) | Net Merchandise Revenue (`GBP`) | Analytical Role |
| --- | ---: | ---: | ---: | ---: | --- |
| **Raw Staged Ledger** | `1,067,371` rows (`53,628` inv) | — | — | — | Immutable workbook staging (`staging.raw_transactions`) |
| **Cross-Sheet Overlap Removed** | `22,523` rows | — | — | — | Exact 8-col duplicate window (`2010-12-01..09`) |
| **Core Deduplicated Fact** | `1,044,848` rows | — | — | `£18,909,762.1180` *(all line types)* | Full audited financial ledger (`core.fact_invoice_lines`) |
| **Lens 1 Commercial (`is_lens1_commercial`)** | `1,014,994` paid lines / `39,516` orders | **`£19,699,566.1270`** | **`£719,662.9400`** (`17,971` lines) | **`£18,979,903.1870`** | Commercial, country & SKU analytics (`5.1`, `5.2`, `5.6`) |
| ↳ **Identified Lens 2 Qualifying (`5,852` buyers)** | `788,113` lines / `36,594` orders | **`£17,123,635.9970`** | `£711,610.1200` *(within `5,852`)* | **`£16,412,025.8770`** | Cohorts, RFM Monetary, customer patterns (`5.3–5.5`) |
| ↳ **Non-Qualifying Identified (`90` IDs)** | `0` paid lines | `£0.0000` | `£1,406.1300` | `-£1,406.1300` | Cancel/fee/test-only accounts; excluded from Lens 2 |
| **All Identified Customers (`5,942` IDs)** | `788,113` paid lines | `£17,123,635.9970` | `£713,016.2500` (`17,639` lines) | `£16,410,619.7470` | `marts.mart_customer_lifetime_kpis` (`03`) & Exec Summary |
| ↳ **Unidentified Guest Checkouts (`customer_id IS NULL`)** | `226,881` paid lines / `2,922` orders | **`£2,575,930.1300`** (`13.08%`) | `£6,646.6900` (`332` lines) | `£2,569,283.4400` | Explicit Lens 1 guest context; excluded from Lens 2 |
| **Non-Merchandise & Audit Exclusions** | **`11,883`** deduped non-merch lines *(incl. `1,189` oper `C`-lines + `1` `C496350`)* | `+£822,887.7310` oper / `+£373.57` `C496350` / `+£203.50` test / `-£147,614.08` `A`-bad-debt | `£745,991.7900` oper `C`-lines | `-£70,141.0690` net non-merch | Explicitly separated; `0` synthetic offsets (`bad_debt_offset_pairs = 0`); `1,014,994 + 17,971 + 11,883 = 1,044,848` |

> [!NOTE]
> **RFM Monetary Reconciliation Check:** Task `5.4` RFM Monetary (`£17,123,635.9970` across `5,852` qualifying buyers) equals `identified_gross_merchandise_sales` (`£17,123,635.9970`) to the exact ten-thousandth of a pound. RFM purposefully retains **gross qualifying paid spend** rather than subtracting `£711,610.1200` of unlinked `C`-cancellations, preventing negative Monetary values across the `21` qualifying (`111` all-identified incl. `90` non-qualifying) accounts with `identified_net_merchandise_revenue <= 0`.

---

## 3. Methodology & Safeguards

- **Epistemic Separation:** Throughout Sections 4–7, **Observed Facts** (exact ledger aggregations), **Statistical Associations** (rank/proportion tests, effect sizes, 95% CIs, FDR $q$-values), **Interpretations** (plausible commercial explanations), and **Recommendations** (decision options) are explicitly separated.
- **Clustering & Independence (`Task 5.7`):** Hypothesis tests never treat `1,044,848` line items as independent draws. Customer metrics operate strictly at **`customer_id`** grain (`n = 5,852`), guest vs. identified basket tests operate strictly at **`invoice`** grain (`n = 39,516`), weekday tests run on complete-month **`calendar_date`** trading days (`n = 595`, excluding partial `2011-12` and single-day Saturday `n = 1`), and SKU inference filters to `paid_lines >= 20` and `GMS >= £1,000` (`n = 2,479`).
- **Cancellation Terminology Rule:** Because **`0 / 8,292`** distinct `C`-prefixed invoices (`19,165` `C`-prefixed lines; `8,288` disposition cancellation invoices; `7,404` merchandise `C`-invoices) reference an original invoice ID in source data, product and customer cancellation metrics are termed **observed cancellation value**, **cancellation exposure**, and **cancellation-to-gross-sales ratio**—never attributed order return rates. All **`3,393`** zero-price inventory write-off lines (`quantity < 0`, `price = 0`) stay strictly separated from `C`-merchandise credit notes.

---

## 4. Customer Purchasing Behaviour & Concentration (Task 5.5 + Batch 1)

### 4.1 Purchase Frequency, Repeat Grains & Active Purchasing Span

- **Observed Repeat Purchase Grains (`5,852` qualifying accounts):**
  - **Invoice grain (approved primary):** `4,234` repeat (`72.3513%`, Wilson 95% CI `[71.19%, 73.48%]`) vs. `1,618` single-order (`27.6487%`).
  - **Timestamp grain:** `4,232` (`2` accounts placed multiple invoices inside one minute).
  - **Calendar-day grain:** `4,179` (`55` accounts placed all invoices on a single day).
- **Frequency Tier Distribution (`mart_customer_lifetime_kpis`, `is_lens2_qualifying_customer = TRUE`):**

| Frequency Tier | Customers (`Share`) | Qualifying Orders (`Share`) | Qualifying Paid Spend (`Share`) | Cancellation Exposure (`C`) |
| --- | ---: | ---: | ---: | ---: |
| `1 order` | `1,618` (`27.65%`) | `1,618` (`4.42%`) | `£558,485.2620` (`3.26%`) | `£13,364.6700` |
| `2 orders` | `945` (`16.15%`) | `1,890` (`5.16%`) | `£810,432.8030` (`4.73%`) | `£182,309.8700` *(incl. bulk reversal)* |
| `3–5 orders` | `1,503` (`25.68%`) | `5,708` (`15.60%`) | `£2,110,882.2710` (`12.33%`) | `£159,965.2700` |
| `6–10 orders` | `922` (`15.76%`) | `6,951` (`18.99%`) | `£2,598,278.3320` (`15.17%`) | `£62,607.0800` |
| `11+ orders` | `864` (`14.76%`) | `20,427` (`55.82%`) | **`£11,045,557.3290` (`64.50%`)** | `£293,363.2300` |
| **Total (`Lens 2`)** | **`5,852` (`100%`)** | **`36,594` (`100%`)** | **`£17,123,635.9970` (`100%`)** | **`£711,610.1200`** |

- **Observed Active Purchasing Span:** Across all `5,852` qualifying accounts, median `active_span_days` is **`223.0` days** (zero for `1`-day buyers; max `738` days). Restricting to the `4,234` invoice-repeat accounts yields median span **`383.0` days** (`IQR 166.0–588.0` days), matching Batch 1 RFM persistence where `1,249` `High-Recency, High-Frequency, High-Spend` buyers (`21.34%`) drive `67.45%` of spend (`£11.55M`, median `11` orders, `15d` recency).

### 4.2 Inter-Purchase Intervals & Boundary Sensitivity (`30,742` Repeat Gaps)

Using exact `(customer_id, invoice, invoice_event_timestamp)` ordering on qualifying paid invoices:

| Sensitivity Scope | Intervals (`n`) | Q25 (`d`) | Median (`d`) | Q75 (`d`) | P90 (`d`) | Intervals `> 90d` (`Share`) | Same-Minute (`0d`) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Baseline (All qualifying intervals)** | `30,742` | `7.02` | **`25.03`** | `62.08` | `135.97` | `5,287` (**`17.20%`**) | `178` |
| **Excl. partial `2011-12` (`< 2011-12-01`)** | `29,994` | `7.03` | `25.24` | `62.88` | `136.01` | `5,190` (`17.30%`) | `174` |
| **Excl. left-censored `2009-12` cohort** | `16,532` | `13.16` | **`35.13`** | `83.26` | `168.13` | `3,838` (**`23.22%`**) | `71` |

**Interpretation & Key Finding:** Excluding partial `2011-12` barely moves gap distributions (`25.03d` → `25.24d`), whereas excluding the pre-existing `2009-12` launch cohort shifts median inter-purchase interval from `25.03` days to **`35.13` days** and pushes `>90d` intervals from **`17.20%`** to **`23.22%`**. The `951` accounts observed in `2009-12` (`48.67%` of Lens 2 spend) represent higher-frequency legacy wholesale accounts, confirming Batch 1's warning that `90`-day gaps frequently occur among active repeat buyers (`>1 in 5` gaps in post-launch cohorts) rather than signaling permanent churn.

### 4.3 Customer Concentration (Pareto, Gini & Lorenz Curve)

- **Gini Coefficients (`customer_id` grain, `n = 5,852`):**
  - Qualifying Paid Spend Gini = **`0.740170`** (seeded 95% bootstrap CI **`[0.7101, 0.7685]`**).
  - Qualifying Order Count Gini = **`0.591207`**.
- **Pareto Tiers (`CEIL(pct * 5852)`, zero tie-boundary splits at top cutoffs):**
  - **Top `1%`** (`59` customers): **`£5,481,392.4730`** (**`32.01%`** of spend, `12.85%` of orders).
  - **Top `5%`** (`293` customers): **`£8,886,791.4340`** (**`51.90%`** of spend, `29.67%` of orders).
  - **Top `10%`** (`586` customers): **`£10,926,878.9670`** (**`63.81%`** of spend, 95% CI `[59.47%, 67.86%]`, `42.91%` of orders).
  - **Top `20%`** (`1,171` customers): **`£13,203,241.0010`** (**`77.11%`** of spend, `59.32%` of orders).
- **Ascending Spend Lorenz Curve:** Bottom `50%` of qualifying accounts (`2,926` customers) generate only **`6.49%`** of spend (`£1,111,801.8520`), while the top decile alone generates `63.81%`.

```mermaid
xychart-beta
    title "Customer Spend Lorenz Curve: Cumulative Spend Share by Customer Decile (%)"
    x-axis ["D1", "D2", "D3", "D4", "D5", "D6", "D7", "D8", "D9", "D10"]
    y-axis "Cumulative Spend (%)" 0 --> 105
    line [0.37, 1.12, 2.29, 4.00, 6.49, 10.01, 15.09, 22.89, 36.19, 100.00]
```

### 4.4 Customer-Level Cancellation Exposure vs. Net Revenue

- `2,422` / `5,852` qualifying accounts (`41.39%`, Wilson 95% CI `[40.13%, 42.65%]`) carry at least one unlinked `C`-merchandise credit note, totaling `£711,610.1200`.
- Combining `90` non-qualifying identified accounts (`£1,406.1300` cancellations) yields `111` identified accounts (`21` qualifying + `90` non-qualifying) with `identified_net_merchandise_revenue <= 0` (`26` strictly negative `< 0`). Twelve qualifying accounts (`0.21%`) also bought across multiple primary countries.

---

## 5. Product Performance & Cancellation Analysis (Task 5.6)

### 5.1 Full `5,131` Canonical SKU Taxonomy Partition

Reconciling every row of `core.dim_product` (`5,131` canonical SKUs) joined cleanly to `core.fact_invoice_lines`:

| `stock_code_category` | SKUs | Merch Paid Lines | Merch `GMS` (`GBP`) | Merch `C`-Lines / `Val` | Oper Paid / Cancel `Val` | Write-offs (`price=0, q<0`) | Pos `price=0` / `Bad Debt` / `Test` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `confirmed_merchandise` | **`4,736`** | `1,014,994` | **`£19,699,566.1270`** | `17,971` / **`£719,662.9400`** | `0` / `0` | **`3,069`** | `2,515` / `0` / `0` |
| `unresolved_ambiguous` | `369` | `0` | `£0.0000` | `0` / `£0.0000` | `0` / `0` | **`324`** | `63` / `0` / `0` |
| `gift_vouchers` | `10` | `0` | `£0.0000` | `0` / `£0.0000` | `+£1,839.50` / `£69.56` | `0` | `24` / `0` / `0` |
| `postage_and_carriage` | `5` | `0` | `£0.0000` | `0` / `£0.0000` | `+£450,267.53` / `£15,582.02` | `0` | `19` / `0` / `0` |
| `discounts_and_adjustments` | `4` | `0` | `£0.0000` | `0` / `£0.0000` | `+£10,026.87` / `£15,340.21` | `0` | `0` / `6` / `0` |
| `fees_and_commissions` | `3` | `0` | `£0.0000` | `0` / `£0.0000` | `+£20,987.041` / `£285,923.22` | `0` | `0` / `0` / `0` |
| `test_records` | `2` | `0` | `£0.0000` | `0` / `£0.0000` | `0` / `0` | `0` | `3` / `0` / `17` |
| `other_confirmed_operational` (`M`) | `1` | `0` | `£0.0000` | `0` / `£0.0000` | `+£339,629.94` / `£422,939.08` | `0` | `7` / `0` / `0` |
| `samples` (`S`) | `1` | `0` | `£0.0000` | `0` / `£0.0000` | `+£136.85` / `£6,137.70` | `0` | `0` / `0` / `0` |
| **Total Warehouse Catalog** | **`5,131`** | **`1,014,994`** | **`£19,699,566.1270`** | `17,971` / **`£719,662.9400`** | `+£822,887.731` / `£745,991.79` | **`3,393`** | `2,631` / `6` / `17` |

*(Confirmed parity: `3,069 + 324 = 3,393` zero-price inventory write-off lines strictly isolated from `£719,662.9400` `C`-merchandise cancellations.)*

### 5.2 Confirmed Merchandise SKU Rankings & Concentration (`4,736` SKUs)

- **Coverage & Extremes:** `4,722` confirmed merchandise SKUs record paid sales (`14` are cancellation/zero-price-only with `0` paid lines); `2,884` have `>=1` `C`-merchandise cancellation line; `23` carry negative net merchandise revenue (`£-126.00` worst, led by `20879` and cancel-only codes like `22003` and `79340W` plus nominal-priced `PADS`).
- **SKU Concentration (`4,722` paid SKUs):**
  - `SKU GMS Gini = 0.747166` (95% bootstrap CI **`[0.7326, 0.7613]`**); `SKU Paid Unit Gini = 0.746440`.
  - **Top `10` SKUs:** `8.03%` (`0.080314`) of merchandise `GMS` | **Top `1%`** (`48` SKUs): `19.02%` | **Top `5%`** (`237` SKUs): `46.01%` | **Top `10%`** (`473` SKUs): **`61.90%`** (95% CI `[59.59%, 64.24%]`) | **Top `20%`** (`945` SKUs): **`78.07%`**.

**Top Merchandise Leaders (`Lens 1 Paid GMS`):**

| Rank | `StockCode` | Description | Paid Orders | Paid Units | `GMS` (`Share`) | Cancel Value (`Ratio`) | Net Revenue | Guest `GMS` Share |
| :---: | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `1` | `22423` | `REGENCY CAKESTAND 3 TIER` | `3,918` | `26,519` | `£331,084.27` (`1.68%`) | `£16,570.80` (`5.01%`) | **`£314,513.47`** | `15.99%` |
| `2` | `85123A` | `WHITE HANGING HEART T-LIGHT HOLDER` | `5,464` | `94,839` | `£261,509.93` (`1.33%`) | `£9,387.10` (`3.59%`) | **`£252,122.83`** | `5.34%` |
| `3` | `85099B` | `JUMBO BAG RED RETROSPOT` | `4,013` | **`97,350`** | `£182,999.67` (`0.93%`) | `£2,168.82` (`1.19%`) | **`£180,830.85`** | `8.07%` |
| `4` | `23843` | `PAPER CRAFT , LITTLE BIRDIE` *(bulk rev.)* | `1` | `80,995` | `£168,469.60` (`0.86%`) | `£168,469.60` (`100.0%`) | `£0.00` | `0.00%` |
| `5` | `47566` | `PARTY BUNTING` | `2,674` | `28,216` | `£148,395.98` (`0.75%`) | `£1,238.55` (`0.83%`) | **`£147,157.43`** | `30.35%` |

*(Highest paid unit SKU is `84077` `WORLD WAR 2 GLIDERS ASSTD DESIGNS` with `106,379` paid units and only `1.48%` cancellation ratio.)*

### 5.3 Cancellation Exposure Concentration & Volume-Filtered Sensitivity

- **Wholesale Reversal Concentration:** Two isolated bulk-reversal SKUs — **`23843`** (`£168,469.60`, `1` order) and **`23166`** (*MEDIUM CERAMIC TOP STORAGE JAR*, `£77,479.64`, `10` credit notes) — total **`£245,949.2400`**, representing **`34.18%`** (`0.341756`) of all `£719,662.9400` confirmed-merchandise cancellation value. Excluding just those two SKUs reduces total merchandise cancellation exposure to **`£473,713.7000`** (**`2.40%`** of `GMS` vs. `3.65%` baseline).
- **Volume-Filtered High-Exposure Ranking (`2,479` SKUs with `paid_lines >= 20` and `GMS >= £1,000`):** Filtering prevents tiny denominators (e.g., `79301` at `1` order) and single-order reversals (`23843`) from dominating rate comparisons, surfacing recurring multi-invoice exposure:
  - `79323B` (*BLACK CHERRY LIGHTS*): `59` paid lines (`£1,572.45`), `51` `C`-invoices (`£1,557.20`), **`99.03%`** ratio; alongside `79341` (*WILLOW BRANCH LIGHTS.*, `56.96%`, `23` `C`-invoices), `79323G` (`55.70%`, `25` `C`-invoices), `79323S` (`47.84%`, `22` `C`-invoices), and high-gross `79323W` (`£18,048.72` `GMS`, `124` `C`-invoices, `35.58%`).
  - `23166` (*MEDIUM CERAMIC TOP STORAGE JAR*): `250` paid lines (`£81,700.92`), `10` `C`-invoices (`£77,479.64`), `94.83%` ratio (`74,494` total cancelled units across `10` `C`-invoices, dominated by `C541433` at `74,215` units / `-£77,183.60` recorded in Phase 4 [phase4\_metric\_dictionary.md](./phase4_metric_dictionary.md) and `core.fact_invoice_lines`).
  - `23113` (*PANTRY CHOPPING BOARD*): `57` paid lines (`£5,868.50`), `6` `C`-invoices (`£4,803.06`), `81.84%` ratio.

---

## 6. Statistical Findings & Uncertainty Estimates (Task 5.7)

### 6.1 Hypothesis Test Battery (`alpha = 0.05`, Family-wise Benjamini–Hochberg FDR `q`)

| ID | Question & Test (`Unit`) | `n_a` vs. `n_b` | Estimate A (`95% CI`) vs. Estimate B (`95% CI`) | Effect Size | Raw `p` / BH FDR `q` | Practical Interpretation |
| --- | --- | --- | --- | --- | --- | --- |
| **H-A1** | Repeat vs. Single-Order customer AOV (`customer_id`) — *Mann-Whitney U* | `4,234` vs `1,618` | `£292.17` `[285.04, 299.95]` vs `£229.93` `[219.40, 240.50]` | `r = +0.189` | `3.68e-29` / `4.90e-29` | Repeat buyers place **larger** median baskets (`+£62.24`), rejecting equal AOV distributions. |
| **H-A2** | Cancellation-exposed vs. Zero-cancel buyer gross spend (`customer_id`) — *MWU* | `2,422` vs `3,430` | `£2,086.40` `[1,970.66, 2,203.97]` vs `£486.16` `[454.27, 509.55]` | `r = +0.604` | `< 1e-300` / `< 1e-300` | Large rank gap reflects **purchase-volume confounding** (high-spend frequent buyers accumulate more unlinked credit notes). |
| **H-A3** | UK vs. International qualifying spend (`customer_id`) — *MWU* | `5,334` vs `518` | `£834.36` `[798.34, 875.05]` vs `£1,139.82` `[963.19, 1,274.28]` | `r = -0.146` | `4.18e-08` / `4.18e-08` | International identified accounts skew higher in median lifetime spend across pooled `42` markets (`EIRE n=3` unpooled). |
| **H-A4** | Identified (`Lens 2`) vs. Guest (`NULL` ID) order value (`invoice` grain; *non-independent within `customer_id`*) — *MWU* | `36,594` vs `2,922` | `£303.08` `[301.88, 304.25]` vs `£184.48` `[155.25, 206.95]` *(P95/P99: `£1,221.55`/`£3,528.02` vs `£3,758.25`/`£6,328.72`)* | `r = +0.126` | `6.20e-30` / `1.24e-29` | Guest median is lower than identified despite higher guest mean (`£881.56` vs `£467.94`), consistent with a heavier upper tail (causal mechanism unestablished; customer dependence makes invoice CIs/p-value optimistic). |
| **H-B1** | Weekday daily `GMS` across `Mon–Fri` & `Sun` (`calendar_date`) — *Omnibus Kruskal-Wallis* | `101` *(Thu)* vs `98` *(Sun)*, `595` total | Thu `£33,920.67` `[31.7K, 36.8K]` vs Sun `£17,165.74` `[15.0K, 20.1K]` | `eps^2 = 0.205` | `1.65e-25` / `1.65e-25` | **Omnibus test only:** establishes an overall weekday distributional difference across the `6` tested days (`2011-12` & Saturday `n=1` excluded), not pairwise differences. |
| **H-C1** | Repeat rate: UK vs. International (`customer_id`) — *Pearson chi-sq* | `5,334` vs `518` | `72.52%` `[71.30, 73.70%]` vs `70.66%` `[66.59, 74.41%]` | `+1.86 pp` | `0.3663` / `0.3663` | **No statistically significant difference** in lifetime repeat-buyer prevalence across UK vs. overseas accounts. |
| **H-C2** | Cancellation prevalence: Repeat vs. Single-order (`customer_id`) — *chi-sq* | `4,234` vs `1,618` | `52.29%` `[50.79, 53.79%]` vs `12.86%` `[11.31, 14.57%]` | `+39.44 pp` | `3.15e-165` / `9.44e-165` | Repeat customers naturally accumulate more opportunities for unlinked credit notes (`non-causal`). |
| **H-C3** | `M1` retention: `2010` (`Jan–Dec`) vs. `2011` (`Jan–Oct`) cohorts — *chi-sq* | `3,364` vs `1,318` | `19.95%` `[18.63, 21.33%]` vs `23.60%` `[21.38, 25.96%]` | `-3.65 pp` | `0.0058` / `0.0087` | Asymmetric calendar coverage (`12` `2010` `Jan–Dec` cohorts vs `10` `2011` `Jan–Oct` cohorts; `2011-11` excluded due to right-censored `2011-12`). |
| **H-D1** | Orders vs. Customer cancel-to-spend ratio (`customer_id`) — *Spearman* | `5,852` | `rho = +0.428` `[+0.406, +0.450]` | `rho = +0.428` | `2.99e-259` / `5.97e-259` | Positive rank correlation driven by zero-inflation transition (`0` vs `>=1` cancel event among multi-order accounts). |
| **H-D2** | Volume-filtered SKU `GMS` vs. cancel-to-gross ratio (`SKU`) — *Spearman* | `2,479` | `rho = +0.162` `[+0.122, +0.201]` | `rho = +0.162` | `4.76e-16` / `4.76e-16` | Modest positive association (`rho = 0.162`) among established SKUs (`paid_lines >= 20, GMS >= £1,000`). |

### 6.2 Key Uncertainty Summary (Wilson & Seeded Bootstrap `95% CIs`)

| Metric | Population (`n`) | Method | Point Estimate | `95% CI` |
| --- | ---: | --- | ---: | --- |
| Lifetime repeat purchase rate (`>=2` orders) | `5,852` buyers | Wilson score | `72.3513%` | `[71.1910%, 73.4823%]` |
| Customer cancellation exposure rate | `5,852` buyers | Wilson score | `41.3876%` | `[40.1317%, 42.6547%]` |
| Customer qualifying spend Gini | `5,852` buyers | Bootstrap (`B=2000, seed=20261229`) | `0.740170` | `[0.710114, 0.768499]` |
| Customer Top `10%` spend share (`CEIL`) | `5,852` buyers | Bootstrap (`B=2000, seed=20261230`) | `63.8117%` | `[59.4747%, 67.8564%]` |
| SKU `GMS` Gini (paid merchandise) | `4,722` SKUs | Bootstrap (`B=2000, seed=20261231`) | `0.747166` | `[0.732641, 0.761263]` |
| SKU Top `10%` `GMS` share (`CEIL`) | `4,722` SKUs | Bootstrap (`B=2000, seed=20261232`) | `61.9047%` | `[59.5889%, 64.2384%]` |

---

## 7. Evidence-Backed Business Recommendations

Every recommendation separates underlying **observed evidence** and **uncertainty** from the proposed action:

1. **Tiered Retention & Account Management for Top `10%` (`586`) / `High-RFM` (`1,249`) Wholesale Accounts:**
   - *Evidence:* Top `10%` buyers generate `63.81%` (`[59.47%, 67.86%]`) of identified revenue; `Lower-Recency, High-Historical-Activity` holds `478` historically active accounts (`£1.49M`, median `5` orders, `365d` median recency) absent in the trailing `90` days; and `23.22%` of post-`2009-12` repeat gaps naturally exceed `90` days (`median 35.13d`).
   - *Recommendation:* Avoid triggering "churn" alerts at `90` days on seasonal/B2B buyers (`2010-09`/`2010-11` cohorts rebound at `M12`); trigger seasonal pre-Q4 account outreach around days `90–180` targeted specifically at the `478` lapsed high-historical accounts, while protecting the `1,249` active high-value core with SLA account reviews.
2. **Enforce CRM Capture on Unidentified Bulk Checkouts:**
   - *Evidence:* Unidentified orders (`2,922`, `£2.58M`, `13.08%` of `GMS`) have higher mean AOV (`£881.56` vs. `£467.94` identified) but lower median order value (`£184.48` vs. `£303.08`; `H-A4`) and heavier upper tail (`P95/P99 = £3,758.25 / £6,328.72` vs. `£1,221.55 / £3,528.02`), consistent with large high-value checkouts occurring without `Customer ID` attribution (without implying `H-A4` proves their cause).
   - *Recommendation:* Require account-ID capture on wholesale/high-value checkout workflows above `£500` so large B2B orders enter Lens 2 cohort, RFM, and retention tracking without distorting guest vs. CRM analytics.
3. **Product Quality & Credit-Approval Audit on Multi-Invoice Cancellation Families & Extreme Bulk Orders:**
   - *Evidence:* Excluding `23843` and `23166` (`£245.95K` / `34.18%` of cancellation value) drops overall merchandise cancellations from `3.65%` to `2.40%`. Among `2,479` established SKUs, the *Cherry Lights* / *Willow Lights* lighting cluster (`79323B`, `79323W`, `79323G`, `79323S`, `79341`) and *Chopping Board* (`23113`) show elevated `35%–99%` cancellation-to-gross ratios across multiple invoices.
   - *Recommendation:* Implement pre-fulfillment confirmation/credit checks for single-SKU orders exceeding `£10,000` (which would have flagged `23843` and `23166`) and route the recurring lighting-SKU cluster to supplier QA / packaging inspection rather than treating period `C`-ratios across the whole catalog as uniform return problems.
4. **Align Warehouse Operations to Mid-Week Wholesale Peaks (`Tue`–`Thu`) vs. Weekend Closures:**
   - *Evidence:* From Phase 5 Batch 1 ([analytics.py](file:///C:/Users/Nahila/Documents/DevProjects/Personal/DataLens/backend/pipeline/analytics.py) / [phase5\_batch1\_analytics.md](./phase5_batch1_analytics.md)) complete-month trading breakdowns, open-day **mean** GMS on Thursday (`£39,027` mean; Batch 2 `H-B1` median `£33,921`) and Tuesday (`£37,385` open-day mean) more than doubles Sunday open-day mean GMS (`£18,194` mean; Batch 2 median `£17,166`), while Batch 2's omnibus Kruskal–Wallis test (`H-B1`: $\epsilon^2 = 0.205, p = 1.65 \times 10^{-25}$) confirms significant overall weekday differences (with only `1` historical Saturday open day excluded).
   - *Recommendation:* Concentrate fulfillment staffing and dispatch capacity `Mon–Thu`, and keep Saturday closed unless weekend B2C demand expands materially.

---

## 8. Limitations, Potential Biases & Analytical Risks

1. **Missing `Customer ID` (`22.77%` of raw rows / `13.08%` of Lens 1 `GMS`):** Cannot link `2,922` guest invoices (`£2,575,930.1300`) to Lens 2 cohorts, RFM, or customer Pareto shares; if guest checkouts are disproportionately large B2B or seasonal buyers, Lens 2 understates true top-buyer concentration.
2. **Unlinked `C`-Invoices (`0 / 8,292` distinct `C`-prefixed invoices; `19,165` `C`-prefixed lines; `8,288` disposition cancellation invoices; `7,404` merchandise `C`-invoices):** Period/SKU cancellation ratios compare same-period cancellations against gross sales and cannot be interpreted as matched cohort order-return rates; extreme reversals (`C581484` on `2011-12-09`) distort thin monthly/SKU windows.
3. **Left-Censoring (`2009-12`) & Right-Censoring (`2011-12`):** `2009-12` (`951` buyers, `48.67%` of Lens 2 spend) inflates baseline repeat rates (`25.03d` vs. `35.13d` post-`2009-12` median gap) and `M19–M23` retention; partial `2011-12` (`9` days) truncates trailing activity and cohort retention unless filtered with `NOT is_partial_period`.
4. **Wholesale Outliers & Small Subgroups:** Top-2 SKU reversals shift merchandise cancellation rates by `1.25 pp`, and small international cells (e.g., `EIRE` `n = 3` qualifying accounts contributing `£623.79K`) preclude per-country statistical testing without pooling.
5. **Observational Non-Causality & Multiple Testing:** All Phase 5 findings are observational associations; frequency/exposure confounding drives raw `H-A2` / `H-C2` / `H-D1` cancellation correlations, and even FDR-adjusted small $p$-values reflect large sample size (`N = 5,852` / `36,594`) rather than causal magnitude.
6. **Zero-Price Write-Offs & Unmatched Operational Fees:** `3,393` zero-price write-offs and `6` `A`-bad-debt records (`-£147,614.08`) lack cost/recovery accounting data and stay explicitly segregated.

---

## 9. Reproducibility Commands

All Batch 1 & Batch 2 figures, CIs, and reconciliation invariants reproduce deterministically (`0` DuckDB mutations):

```powershell
# Phase 5 Batch 1 (read-only verification of EDA, seasonality, cohorts & RFM marts)
.\.venv\Scripts\python.exe -m backend.pipeline.analytics --read-only

# Phase 5 Batch 2 (Tasks 5.5-5.7 read-only CLI summary & seeded bootstrap intervals)
.\.venv\Scripts\python.exe -m backend.pipeline.analytics_batch2 --seed 20261129 --resamples 2000

# Full Phase 4 SQL reconciliation (36/36 checks)
.\.venv\Scripts\python.exe -m backend.pipeline.validation

# Code quality & full automated test suite
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\ruff.exe format --check .
.\.venv\Scripts\python.exe -m pytest -q
```

---

## 10. Conclusions & Next Analytical Steps

Phase 5 (`Tasks 5.1–5.8`) is complete with full dual-lens data hygiene, reconciled KPIs, uncertainty-quantified empirical evidence, and reproducible tooling. **Recommended Next Steps (Phase 6+):**
1. **Leakage-Free 90-Day Inactivity Feature Engineering & Modeling (`Phase 6`):** Build temporal-cutoff cohorts respecting the `35.13d` post-`2009-12` median gap and seasonal `M12` reactivation patterns before training/calibrating predictive risk models.
2. **FastAPI & Interactive Workbench (`Phase 6/7`):** Expose precomputed Phase 4 & Batch 1 RFM marts alongside validated Batch 2 concentration/SKU endpoints over typed FastAPI schemas in the React UI.
