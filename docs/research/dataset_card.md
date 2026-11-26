# Dataset Card: Online Retail II

**Last updated:** 2026-11-26  
**Project:** DataLens — Commercial & Customer Intelligence Workbench  
**Stage:** Phase 0 — Completed Baseline  
**Document Status:** Phase 0 Finalized Dataset Card (verified against `data/raw/online_retail_II.xlsx`)

---

## 1. Source, Citation, and Licence

| Attribute | Value | Status |
| :--- | :--- | :--- |
| **Dataset Name** | Online Retail II | Verified |
| **Source Repository** | UCI Machine Learning Repository | Verified |
| **Source URL** | https://archive.ics.uci.edu/dataset/502/online+retail+ii | Verified |
| **Creator** | Daqing Chen | Verified |
| **DOI** | `10.24432/C5CG6D` | Verified |
| **Licence** | CC BY 4.0 | Verified |
| **Local File Path** | `data/raw/online_retail_II.xlsx` (`45,622,278` bytes) | Verified |

### Formal Attribution

> Chen, D. (2012). Online Retail II [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5CG6D.

### Local Data Stewardship Rule

The local source file `data/raw/online_retail_II.xlsx` is treated as an immutable raw asset. It must never be modified, renamed, moved, or deleted during analytical processing or application development.

---

## 2. Dataset Purpose

Within **DataLens**, the Online Retail II dataset serves as the empirical transaction log powering a commercial and customer intelligence workbench. Its planned analytical scope covers:

- Commercial transaction and revenue-component analysis (Lens 1)
- Customer behaviour and repeat purchasing (Lens 2)
- Cohort retention (Lens 2)
- RFM (Recency, Frequency, Monetary) segmentation (Lens 2)
- Product performance and returns/cancellations (Lens 1)
- Concentration and seasonality analysis (Lens 1 & Lens 2)
- A supporting 90-day purchase-inactivity risk model predicting whether an eligible customer makes no qualifying purchase during the next 90 days (Lens 2)

> [!NOTE]
> **Pending Verification — Upstream Business Context:** Structured UCI source provenance and locally calculated SHA-256 verification metadata are recorded in `data/metadata/online_retail_II.metadata.json`, while narrative merchant context from the UCI repository page (such as the merchant's exact operational profile and retail/wholesale mix) has not been transcribed into `data/metadata/`. No unverified merchant-specific business claims are asserted beyond what is directly observed in the workbook (note: `GIFT_0001_*` descriptions contain `£` denominations, suggesting GBP pricing, though currency metadata remains formally unconfirmed).

---

## 3. Workbook Structure and Scale

The raw Excel workbook (`data/raw/online_retail_II.xlsx`) contains **two worksheets** with a combined total of **1,067,371** data rows (`1,044,848` rows after removing the `22,523` exact cross-sheet overlap rows).

| Metric | `Year 2009-2010` | `Year 2010-2011` | Combined Raw | Status |
| :--- | ---: | ---: | ---: | :--- |
| **Data Rows** | 525,461 | 541,910 | 1,067,371 | Verified |
| **Start Timestamp** | `2009-12-01 07:45:00` | `2010-12-01 08:26:00` | `2009-12-01 07:45:00` | Verified |
| **End Timestamp** | `2010-12-09 20:01:00` | `2011-12-09 12:50:00` | `2011-12-09 12:50:00` | Verified |
| **Excess Within-Sheet Exact Duplicates** | 6,865 | 5,268 | 12,133 | Verified |
| **Unique `Invoice` Identifiers** | — | — | 53,628 | Verified (combined) |
| **Unique Canonical `StockCode`s (Uppercased)** | — | — | 5,131 | Verified (`5,305` raw / `5,304` stripped) |
| **Unique Raw Identified `Customer ID`s** | — | — | 5,942 | Verified (`5,852` under strict merchandise rule) |

---

## 4. Time Coverage and Cross-Sheet Overlap

- **Worksheet 1 (`Year 2009-2010`):** `2009-12-01 07:45:00` through `2010-12-09 20:01:00`
- **Worksheet 2 (`Year 2010-2011`):** `2010-12-01 08:26:00` through `2011-12-09 12:50:00`
- **Combined Span:** `2009-12-01` through `2011-12-09`
- **Calendar Overlap (`2010-12-01` through `2010-12-09`):** Both worksheets contain **identical 8-column multisets** across all nine days: **`22,523`** full 8-column matching records (`0` differing in `Description` or `Country`, `0` unmatched rows in either sheet, and `0` cross-sheet matches outside this 9-day window). December 4, 2010 had `0` rows in both sheets because it was a Saturday (Sheet 2 contains `0` Saturday rows across the entire year). See [initial_data_quality_audit.md](./initial_data_quality_audit.md) and [cleaning_policy.md](../methodology/cleaning_policy.md).

---

## 5. Source Columns

All documentation preserves the exact original source column names (8 columns in total), together with raw Excel cell types verified via read-only inspection:

| # | Original Column Name | Raw Excel Cell Types | Verified Characteristics |
| :--- | :--- | :--- | :--- |
| 1 | `Invoice` | `int` (`1,047,871`), `str` (`19,500`) | 53,628 unique identifiers; 0 missing values; `1,047,871` digits-only, `19,494` `C`-prefixed cancellation rows, `6` `A`-prefixed bad-debt adjustment rows. `0` invoices mix populated and missing `Customer ID`. |
| 2 | `StockCode` | `int` (`932,385`), `str` (`134,986`) | 0 missing values; `5,305` raw values (`5,304` stripped) normalizing to `5,131` canonical uppercase codes (`174` case/whitespace collisions). `4,736` codes (`1,060,972` rows) are confirmed merchandise with priced sales and product descriptions (including `18` legacy non-standard codes); `26` codes (`6,012` rows, including 5-digit `23444`, `23574`, `22016`) are confirmed operational/voucher/test records; `369` codes (`387` rows, all `Price=0`, `Customer ID=MISSING`) are unresolved/ambiguous. |
| 3 | `Description` | `str` (`1,062,985`), `NoneType` (`4,382`), `int` (`4`) | `4,382` missing values (all `Price=0`, `Customer ID=MISSING`); `4` numeric `int` anomalies (SKU-number references, all `Price=0`, `Customer ID=MISSING`). |
| 4 | `Quantity` | `int` (`1,067,371`) | 0 missing values; `1,044,421` positive rows; `22,950` negative rows (`19,493` `C`-prefixed + `3,457` non-cancellation inventory/write-off rows); `0` zero rows. |
| 5 | `InvoiceDate` | `datetime` (`1,067,371`) | 0 missing values; minute-level timestamps spanning `2009-12-01 07:45:00` to `2011-12-09 12:50:00`. |
| 6 | `Price` | `float` (`1,057,347`), `int` (`10,024`) | 0 missing values; `1,061,164` positive rows; `6,202` zero rows (`6,131` unidentified, `71` identified); `5` negative rows (all `A`-prefixed `'Adjust bad debt'`). |
| 7 | `Customer ID` | `int` (`824,364`), `NoneType` (`243,007`) | `243,007` missing values out of `1,067,371` combined rows (approximately `22.77%`); `5,942` unique raw identified customers (`5,852` under confirmed paid-merchandise purchase criteria). |
| 8 | `Country` | `str` (`1,067,371`) | 0 missing values observed. |

---

## 6. Known Limitations

Based strictly on Phase 0 + Chunk 1.1 verified audit findings:

1. **Unidentified Transactions (`Customer ID` Missingness):** `243,007` out of `1,067,371` combined rows (approximately `22.77%`) lack a `Customer ID` (`8,752` of `53,628` invoices). Removing these rows globally would distort transaction-level commercial volume, product demand, and seasonality, while including them in customer-level metrics is impossible without attribution.
2. **Cross-Sheet Calendar Overlap & Within-Sheet Repeated Scans:** The two worksheets contain `22,523` exact 8-column duplicate records across `2010-12-01` through `2010-12-09` (requiring deduplication with preserved provenance). Separately, within-sheet exact 8-column duplicates (`6,865` excess rows in Sheet 1; `5,268` in Sheet 2) are predominantly non-consecutive `Quantity == 1` basket scans (`~87%–88%` non-consecutive) and are retained.
3. **Mixed Operational Event Types:** Purchase lines coexist with `19,494` `C`-prefixed cancellations (`19,493` negative quantity + `1` positive-quantity `Manual` row `C496350`), `3,457` non-cancellation negative-quantity inventory/write-off rows (`Price=0`, `Customer ID=MISSING`), `6` `A`-prefixed bad-debt adjustments (`5` negative price + `1` positive price), `6,202` zero-price lines (`4,382` missing `Description`, `4` numeric `Description`s, `71` identified zero-price rows), non-merchandise codes including 5-digit codes (`POST`, `DOT`, `C2`, `23444`, `23574`, `M`, `D`, `AMAZONFEE`, `BANK CHARGES`, `CRUK`, `S`, `ADJUST`/`ADJUST2`, `22016`, `GIFT_*`, `TEST001`/`TEST002`), and `369` unresolved zero-price codes (`349` unpriced standard codes, `18` unpriced `DCGS*`, `GIFT`, `C3`).
4. **Raw `Invoice` Identifiers vs. Qualifying Purchase Events & Multi-Timestamp Invoices:** `90` of `5,942` raw identified customers have zero qualifying paid merchandise purchases, and `247` drop out of multi-purchase status when cancellations and non-merchandise lines are excluded (`4,481 -> 4,234`). Additionally, `83` deduplicated invoices span two `InvoiceDate` stamps separated by `1`–`9` minutes (`1`–`2` minutes among the `65` identified invoices).
5. **No Native Ground-Truth Churn Labels & Natural Long Purchase Gaps:** The dataset lacks an explicit churn label or retail-vs.-wholesale flag. Under confirmed paid-merchandise rules (`30,742` repeat intervals), `17.20%` of inter-purchase intervals naturally exceed `90` days, and 90-day inactivity rates vary substantially across seasonal cutoffs (`46.68%`–`58.88%` for `>=2` prior purchases).

---

## 7. Appropriate and Inappropriate Use

### Appropriate Use
- Building an auditable, two-lens commercial and customer intelligence workbench separating **Lens 1 (Transaction Analysis)**—valid identified and unidentified transaction lines—from **Lens 2 (Identified-Customer Intelligence)**—qualifying purchase events from identified customers (see [ADR-002-analytics-lenses.md](../decisions/ADR-002-analytics-lenses.md)).
- Removing the verified `22,523` exact cross-sheet overlap rows with preserved provenance while retaining within-sheet repeated basket lines.
- Retaining the `4,736` evidence-confirmed merchandise `StockCode`s while classifying unknown/unpriced codes (`369` existing codes + any unseen code) as `unresolved_ambiguous` rather than assuming merchandise by code format.
- Framing the ML objective strictly as predicting **90-day purchase inactivity** (no qualifying purchase in the next 90 days) rather than permanent churn, subject to finalized eligibility, seasonal validation, and downstream pipeline and modeling verification.

### Inappropriate Use
- Treating raw row counts or raw `Quantity * Price` sums as fully reconciled accounting revenue; `Quantity * Price` alone does not establish accounting revenue, postage/fees/discounts/vouchers/adjustments remain separately classified, and formal metric definitions are pending the Phase 4 metric dictionary.
- Dropping rows with missing `Customer ID` from Lens 1 transaction-level reporting.
- Counting raw `Invoice` identifiers, cancellations, returns, inventory adjustments, or test codes automatically as qualifying customer purchases.
- Classifying all alphanumeric `StockCode` values as non-products (`1,516` alphanumeric codes are merchandise).
- Claiming final model performance, permanent churn semantics, or causal explanations from Phase 0 exploratory figures.
