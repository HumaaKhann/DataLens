# Initial Data Quality Audit: Online Retail II

**Last updated:** 2026-11-26  
**Project:** DataLens — Commercial & Customer Intelligence Workbench  
**Stage:** Phase 0 — Completed Evidence Audit  
**Source Audited:** `data/raw/online_retail_II.xlsx` (`45,622,278` bytes; read-only `openpyxl 3.1.5` inspection; raw workbook untouched)

---

## Audit Labelling Convention

- **Verified Finding:** Directly observed count, intersection, type, or example from read-only workbook inspection, reconciled to sheet totals.
- **Preliminary Interpretation:** Evidence-backed analytical interpretation subject to Phase 1–4 policy or metric-dictionary finalization.
- **Unresolved Question:** Item requiring further investigation or explicit business-rule decision before Phase 1–4 implementation.

---

## 1. Workbook Structure, Scale, and Raw Excel Types (Verified)

| Scope | Row Count | Start Timestamp | End Timestamp | Status |
| :--- | ---: | :--- | :--- | :--- |
| Worksheet 1 (`Year 2009-2010`) | 525,461 | `2009-12-01 07:45:00` | `2010-12-09 20:01:00` | Verified |
| Worksheet 2 (`Year 2010-2011`) | 541,910 | `2010-12-01 08:26:00` | `2011-12-09 12:50:00` | Verified |
| **Combined Raw Workbook** | **1,067,371** | **`2009-12-01 07:45:00`** | **`2011-12-09 12:50:00`** | **Verified** |
| **Combined After Exact 8-Col Overlap Removal** | **1,044,848** | **`2009-12-01 07:45:00`** | **`2011-12-09 12:50:00`** | **Verified** |

### Combined Distinct Identifier Counts & Raw Excel Cell Types (Verified)

| Column | Unique Count | Observed Excel Cell Types | Status |
| :--- | ---: | :--- | :--- |
| `Invoice` | 53,628 | `int` (`1,047,871`), `str` (`19,500`) | Verified |
| `StockCode` | 5,131 (`5,305` raw; `5,304` stripped) | `int` (`932,385`), `str` (`134,986`) | Verified |
| `Description` | — | `str` (`1,062,985`), `NoneType` (`4,382`), `int` (`4`) | Verified |
| `Quantity` | — | `int` (`1,067,371`) | Verified |
| `InvoiceDate` | — | `datetime` (`1,067,371`) | Verified |
| `Price` | — | `float` (`1,057,347`), `int` (`10,024`) | Verified |
| `Customer ID` (raw identified) | 5,942 (`5,852` strict merch.) | `int` (`824,364`), `NoneType` (`243,007`) | Verified |
| `Country` | — | `str` (`1,067,371`) | Verified |

---

## 2. Missing Values and Mixed-Customer Invoice Check (Verified)

| Column | Missing Rows | Non-Missing Rows | Share of 1,067,371 Rows | Status |
| :--- | ---: | ---: | :--- | :--- |
| `Invoice` | 0 | 1,067,371 | 0.00% | Verified |
| `StockCode` | 0 | 1,067,371 | 0.00% | Verified |
| `Description` | 4,382 | 1,062,989 | 0.41% (`4,382 / 1,067,371`) | Verified |
| `Quantity` | 0 | 1,067,371 | 0.00% | Verified |
| `InvoiceDate` | 0 | 1,067,371 | 0.00% | Verified |
| `Price` | 0 | 1,067,371 | 0.00% | Verified |
| `Customer ID` | 243,007 | 824,364 | Approx. 22.77% (`243,007 / 1,067,371` = `22.7669%`) | Verified |
| `Country` | 0 | 1,067,371 | 0.00% | Verified |

### Invoice-Level `Customer ID` Consistency (`53,628` Unique `Invoice`s, Verified)

| `Invoice` Customer-Population Category | Unique `Invoice`s | Share of 53,628 |
| :--- | ---: | ---: |
| All rows populated, single `Customer ID` | 44,876 | 83.68% |
| All rows populated, multiple `Customer ID`s | 0 | 0.00% |
| All rows missing `Customer ID` | 8,752 | 16.32% |
| Mixed (both populated and missing `Customer ID`s) | 0 | 0.00% |
| **Total** | **53,628** | **100.00%** |

---

## 3. Cross-Sheet Overlap (`2010-12-01` to `2010-12-09`) and Within-Sheet Duplicates

### 3.1 Full Eight-Column Cross-Sheet Comparison (Verified)

- **Six-field signature matches** (`Invoice`, `StockCode`, `InvoiceDate`, `Customer ID`, `Quantity`, `Price`): **`22,523`**
- **Full eight-column exact matches** (including `Description` and `Country`): **`22,523`** (`100.00%`)
- **Differences in `Description` or `Country`:** `0` (`0` `Description`-only, `0` `Country`-only, `0` both)
- **Cross-sheet matches outside `2010-12-01`..`2010-12-09`:** `0`

| Date | Day of Week | Sheet 1 Rows | Sheet 2 Rows | 6-Field Matches | 8-Field Exact Matches | Unmatched Sheet 1 | Unmatched Sheet 2 |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `2010-12-01` | Wednesday | 3,108 | 3,108 | 3,108 | 3,108 | 0 | 0 |
| `2010-12-02` | Thursday | 2,109 | 2,109 | 2,109 | 2,109 | 0 | 0 |
| `2010-12-03` | Friday | 2,202 | 2,202 | 2,202 | 2,202 | 0 | 0 |
| `2010-12-04` | **Saturday** | **0** | **0** | **0** | **0** | **0** | **0** |
| `2010-12-05` | Sunday | 2,725 | 2,725 | 2,725 | 2,725 | 0 | 0 |
| `2010-12-06` | Monday | 3,878 | 3,878 | 3,878 | 3,878 | 0 | 0 |
| `2010-12-07` | Tuesday | 2,963 | 2,963 | 2,963 | 2,963 | 0 | 0 |
| `2010-12-08` | Wednesday | 2,647 | 2,647 | 2,647 | 2,647 | 0 | 0 |
| `2010-12-09` | Thursday | 2,891 | 2,891 | 2,891 | 2,891 | 0 | 0 |
| **Total** | — | **22,523** | **22,523** | **22,523** | **22,523** | **0** | **0** |

**Why December 4, 2010 Has Zero Matches (Verified):** `2010-12-04` was a **Saturday**, and both sheets have `0` rows on that date. Across the entire workbook, Sheet 2 (`Year 2010-2011`) contains `0` Saturday rows (`Monday`–`Friday` + `Sunday` only), and Sheet 1 (`Year 2009-2010`) contains only `402` Saturday rows (`0.08%` of `525,461`). Both worksheets therefore hold identical 8-column multisets across `2010-12-01` through `2010-12-09` (`2.11%` of `1,067,371` raw rows, including `658` cancellation rows).

### 3.2 Within-Sheet Exact Eight-Column Duplicates (Verified)

| Metric | `Year 2009-2010` | `Year 2010-2011` |
| :--- | ---: | ---: |
| Total worksheet rows | 525,461 | 541,910 |
| Unique 8-column signatures | 518,596 | 536,642 |
| Unique duplicated signatures (`count >= 2`) | 6,418 | 4,879 |
| Total rows in duplicated groups | 13,283 | 10,147 |
| **Excess duplicate occurrences (`count - 1`)** | **6,865** (`1.31%`) | **5,268** (`0.97%`) |
| Excess duplicate occurrences outside `2010-12-01..09` | 6,544 | 4,947 *(note below)* |
| Distinct `Invoice`s affected | 2,538 | 1,933 |
| Consecutive vs. non-consecutive duplicate groups | 832 / 5,586 (`87.0%` non-consec.) | 574 / 4,305 (`88.2%` non-consec.) |
| Excess occurrences with `Quantity == 1` / `> 1` / `< 0` | `4,841 / 2,000 / 24` | `3,732 / 1,499 / 37` |
| Excess occurrences with `Customer ID` present / missing | `6,771 / 94` | `5,225 / 43` |
| Excess occurrences with `Price == 0` | 6 | 5 |
| Multiplicity (`2x / 3x / 4x / >=5x`, max) | `6,037 / 330 / 40 / 11` (max `6`) | `4,588 / 238 / 39 / 14` (max `20`) |

*Correction note on Sheet 2 duplicate count:* Across all `541,910` rows of `Year 2010-2011`, excess exact duplicates total **`5,268`**. The earlier preliminary note of `4,947` matches the excess duplicates in Sheet 2 **outside `2010-12-01`..`2010-12-09`** (`5,268 - 4,947 = 321` duplicate occurrences fall inside the 9-day overlap window, matching the `321` duplicate occurrences in Sheet 1 during the same 9 days).

**Preliminary Interpretation:** Because `87%–88%` of duplicate groups occur non-consecutively within multi-item baskets (e.g., Invoice `489517` rows `364`/`387` and `536409` rows `487`/`541`) and `~71%` have `Quantity == 1`, they are consistent with repeated line-item basket scans and are retained.

---

## 4. Cancellations, Quantity Sign, and Invoice Prefixes (Verified)

### 4.1 Exact Cancellation-Prefix × Quantity-Sign Intersection (`1,067,371` rows)

| `Invoice` Prefix Category | `Quantity < 0` | `Quantity == 0` | `Quantity > 0` | Total |
| :--- | ---: | ---: | ---: | ---: |
| **Cancellation-prefixed (`C`)** | **19,493** (`1.826%`) | **0** (`0.000%`) | **1** (`0.0001%`) | **19,494** |
| **Non-cancellation-prefixed** (`digits_only` + `A`) | **3,457** (`0.324%`) | **0** (`0.000%`) | **1,044,420** (`97.850%`) | **1,047,877** |
| **Combined Total** | **22,950** (`2.150%`) | **0** (`0.000%`) | **1,044,421** (`97.850%`) | **1,067,371** |

- **Exception (`C`-prefixed with positive `Quantity`):** `Year 2009-2010`, row `76801` — `Invoice='C496350'`, `StockCode='M'`, `Description='Manual'`, `Quantity=1`, `InvoiceDate='2010-02-01 08:24:00'`, `Price=373.57`, `Customer ID=MISSING`, `Country='United Kingdom'`. (Because `C`-prefixed rows include `19,493` negative and `1` positive quantity, non-cancellation negative-quantity rows total **`3,457`**.)

### 4.2 Invoice Prefix Taxonomy and Negative-Quantity Profiles

| Prefix | Rows | `Quantity > 0` | `Quantity < 0` | `Price > 0` | `Price == 0` | `Price < 0` | `Customer ID` Missing |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `digits_only` | 1,047,871 | 1,044,414 | 3,457 | 1,041,669 | 6,202 | 0 | 242,251 |
| `C` | 19,494 | 1 | 19,493 | 19,494 | 0 | 0 | 750 |
| `A` | 6 | 6 | 0 | 1 | 0 | 5 | 6 |
| **Total** | **1,067,371** | **1,044,421** | **22,950** | **1,061,164** | **6,202** | **5** | **243,007** |

- **Non-Cancellation Negative Quantities (`3,457` rows):** `2,121` in Sheet 1 + `1,336` in Sheet 2. **`100%` (`3,457 / 3,457`) have `Price == 0` and `Customer ID = MISSING`**; `2,689` have missing `Description` and non-null descriptions are warehouse/inventory terms (`'check'` `123`, `'damages'` `84`, `'?'` `83`, `'damaged'` `78`, `'missing'` `27`, `'smashed'` `9`, `'thrown away'` `9`, `'Unsaleable, destroyed.'` `9`).
- **Cancellation-Prefixed Records (`19,494` rows):** `10,206` in Sheet 1 + `9,288` in Sheet 2 (`658` inside `Dec 1–9, 2010`); `100%` have `Price > 0`; `18,744` (`96.15%`) have `Customer ID` present and `750` (`3.85%`) are missing `Customer ID`. Among the `18,744` identified negative `C`-rows, `17,260` (`92.08%`) match a positive `(Customer ID, StockCode)` pair and `7,573` (`40.40%`) match exact `(Customer ID, StockCode, abs(Quantity))`.
- **`A`-Prefixed Records (`6` rows):** All `6` are `StockCode='B'`, `Description='Adjust bad debt'`, `Quantity=1`, `Customer ID=MISSING`, `Country='United Kingdom'` (`5` negative-price rows plus `A563185` at `Price=11062.06` on `2011-08-12 14:50:00`, followed at `14:51` and `14:52` by `A563186` and `A563187` at `-11062.06` each).

---

## 5. Price and Description Anomalies (Verified, Customer IDs Redacted)

### 5.1 All Five Negative-Price Records

| Sheet | Excel Row | `Invoice` | `StockCode` | `Description` | `Quantity` | `InvoiceDate` | `Price` | `Customer ID` | `Country` |
| :--- | ---: | :--- | :--- | :--- | ---: | :--- | ---: | :--- | :--- |
| `Year 2009-2010` | 179405 | `A506401` | `B` | `'Adjust bad debt'` | 1 | `2010-04-29 13:36:00` | -53594.36 | `MISSING` | United Kingdom |
| `Year 2009-2010` | 276276 | `A516228` | `B` | `'Adjust bad debt'` | 1 | `2010-07-19 11:24:00` | -44031.79 | `MISSING` | United Kingdom |
| `Year 2009-2010` | 403474 | `A528059` | `B` | `'Adjust bad debt'` | 1 | `2010-10-20 12:04:00` | -38925.87 | `MISSING` | United Kingdom |
| `Year 2010-2011` | 299985 | `A563186` | `B` | `'Adjust bad debt'` | 1 | `2011-08-12 14:51:00` | -11062.06 | `MISSING` | United Kingdom |
| `Year 2010-2011` | 299986 | `A563187` | `B` | `'Adjust bad debt'` | 1 | `2011-08-12 14:52:00` | -11062.06 | `MISSING` | United Kingdom |

### 5.2 All Four Numeric `Description` Records (Excel `int`)

| Sheet | Excel Row | `Invoice` | `StockCode` | `Description` (`int`) | `Quantity` | `InvoiceDate` | `Price` | `Customer ID` | `Country` |
| :--- | ---: | :--- | :--- | ---: | ---: | :--- | ---: | :--- | :--- |
| `Year 2009-2010` | 6913 | `490007` | `84347` | `21494` | -720 | `2009-12-03 12:09:00` | 0 | `MISSING` | United Kingdom |
| `Year 2009-2010` | 274054 | `516016` | `22467` | `22719` | 2 | `2010-07-16 10:11:00` | 0 | `MISSING` | United Kingdom |
| `Year 2009-2010` | 274055 | `516017` | `22719` | `22467` | -2 | `2010-07-16 10:11:00` | 0 | `MISSING` | United Kingdom |
| `Year 2010-2011` | 420392 | `572891` | `23343` | `20713` | -400 | `2011-10-26 14:14:00` | 0 | `MISSING` | United Kingdom |

### 5.3 Zero-Price (`6,202`) and Missing-`Description` (`4,382`) Intersection

| `Description` Status | `Price > 0` | `Price == 0` | `Price < 0` | Total |
| :--- | ---: | ---: | ---: | ---: |
| `Description` present | 1,061,164 (`99.42%`) | 1,820 (`0.17%`) | 5 (`0.0005%`) | 1,062,989 |
| `Description` missing (`None`) | 0 (`0.00%`) | **4,382** (`0.41%`) | 0 (`0.00%`) | 4,382 |
| **Total** | **1,061,164** | **6,202** | **5** | **1,067,371** |

- **Missing `Description` (`4,382`):** `100%` have `Price == 0` and `Customer ID = MISSING` (`1,693` `Quantity > 0`, `2,689` `Quantity < 0`).
- **Zero `Price` (`6,202`):** `2,745` `Quantity > 0` + `3,457` `Quantity < 0`; `6,131` `Customer ID = MISSING` + **`71` `Customer ID` present** (unresolved whether these 71 rows reflect complimentary promotional items or data errors; `TEST001` accounts for part of them).

---

## 6. Complete `StockCode` Classification (`5,131` Uppercased Codes, Verified)

Normalizing via `str(StockCode).strip().upper()` resolves `174` case/whitespace collisions (`5,305` raw -> `5,304` stripped -> **`5,131`** canonical codes).

| Category | Distinct Codes | Total Rows | `Quantity > 0` | `Quantity < 0` | `Price > 0` | `Price == 0` | `Price < 0` | `Customer ID` Present | Examples / Notes |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| `merchandise_numeric` | 3,590 | 932,385 | 914,051 | 18,334 | 928,048 | 4,337 | 0 | 729,813 | 5-digit numeric SKUs |
| `merchandise_5d_alpha` | 1,480 | 128,893 | 125,516 | 3,377 | 127,114 | 1,779 | 0 | 90,813 | 5-digit + 1–3 letters (e.g., `85123A`, `85099B`) |
| `merchandise_other_alpha` | 36 | 180 | 150 | 30 | 145 | 35 | 0 | 21 | `DCGS*`, `DCGSSBOY`, `DCGSSGIRL`, `PADS`, `SP1002` |
| `postage_carriage` | 3 | 3,850 | 3,611 | 239 | 3,833 | 17 | 0 | 2,294 | `POST` (2,122), `DOT` (1,446), `C2` (282) |
| `manual` | 1 | 1,426 | 889 | 537 | 1,419 | 7 | 0 | 1,115 | `M` (`Manual`) |
| `discount` | 1 | 177 | 5 | 172 | 177 | 0 | 0 | 174 | `D` (`Discount`) |
| `fee_commission` | 3 | 161 | 39 | 122 | 161 | 0 | 0 | 54 | `BANK CHARGES` (102), `AMAZONFEE` (43), `CRUK` (16) |
| `sample` | 1 | 104 | 3 | 101 | 104 | 0 | 0 | 0 | `S` (`SAMPLES`) |
| `gift_voucher` | 9 | 100 | 99 | 1 | 78 | 22 | 0 | 0 | `GIFT_0001_10`..`GIFT_0001_90` |
| `adjustment` | 3 | 76 | 45 | 31 | 71 | 0 | 5 | 64 | `ADJUST` (67), `B` (6), `ADJUST2` (3) |
| `test` | 2 | 17 | 13 | 4 | 14 | 3 | 0 | 16 | `TEST001` (15), `TEST002` (2) |
| `unresolved` | 2 | 2 | 0 | 2 | 0 | 2 | 0 | 0 | `GIFT` (row `83306`, `Qty=-9`), `C3` (row `302043`, `Qty=-4999`) |
| **Total** | **5,131** | **1,067,371** | **1,044,421** | **22,950** | **1,061,164** | **6,202** | **5** | **824,364** | — |

---

## 7. Customer Coverage, Candidate Purchase Rules, and Inactivity Feasibility

### 7.1 Raw Baseline vs. Candidate Qualifying Merchandise Rules (Verified)

Qualifying candidate purchase-event definition tested: `Customer ID` present, `Invoice` non-`C`/non-`A`, `Quantity > 0`, `Price > 0`, `StockCode` in `merchandise` (`5,106` codes), grouped by distinct `Invoice`:

| Metric | Raw All Events | Strict Merchandise (Raw Combined) | Strict Merchandise (8-Col Overlap Deduped) | Merchandise + `M` (`Manual`, Deduped) |
| :--- | ---: | ---: | ---: | ---: |
| Qualifying line rows | 824,364 | 802,651 | 788,206 | 788,897 |
| Unique identified customers | **5,942** | **5,852** (`-90`) | **5,852** | **5,868** |
| Multi-event customers (`>=2` invoices) | 4,481 | 4,234 (`-247`) | 4,234 | 4,244 |
| Single-event customers (`1` invoice) | 1,461 | 1,618 (`+157`) | 1,618 | 1,624 |
| Observed span `>= 30 / 60 / 90` days | `4,057 / 3,842 / 3,649` | `3,985 / 3,781 / 3,588` | `3,985 / 3,781 / 3,588` | `3,986 / 3,783 / 3,589` |
| Observed span `>= 180 / 270 / 365 / 450` days | `3,185 / 2,740 / 2,301 / 1,773` | `3,127 / 2,692 / 2,254 / 1,739` | `3,127 / 2,692 / 2,254 / 1,739` | `3,131 / 2,695 / 2,257 / 1,744` |
| Median observed activity span (days) | **225.02** | **223.00** | **223.00** | **221.47** |
| Last event `>= 90d` before `2011-12-09 12:50` | 3,024 | 2,967 | 2,967 | 2,981 |

*(Note: Lens 1 paid merchandise lines across all customers total `1,037,021` raw / `1,015,088` overlap-deduped, leaving `234,370` raw / `226,882` deduped unidentified paid merchandise lines.)*

### 7.2 90-Day Purchase-Inactivity Target Feasibility & Limitations (Preliminary)

- **Inter-purchase interval distribution** (`30,742` repeat intervals under Strict Merchandise Deduped): `P25 = 7.02` days, `Median = 25.03` days, `P75 = 62.08` days, `P90 = 135.97` days. **`17.20%`** of observed inter-purchase intervals exceed `90` days.
- **Temporal cutoff sensitivity (90-day forward window):**

| Cutoff Timestamp | Outcome End | Eligible (`>=1` prior) | Inactive 90d (`>=1` prior) | Eligible (`>=2` prior) | Inactive 90d (`>=2` prior) |
| :--- | :--- | ---: | ---: | ---: | ---: |
| `2011-03-11 12:50` | `2011-06-09 12:50` | 4,576 | 2,976 (`65.03%`) | 3,061 | 1,698 (`55.47%`) |
| `2011-06-10 12:50` | `2011-09-08 12:50` | 4,949 | 3,368 (`68.05%`) | 3,402 | 2,003 (`58.88%`) |
| `2011-08-10 12:50` | `2011-11-08 12:50` | 5,154 | 3,138 (`60.88%`) | 3,591 | 1,828 (`50.91%`) |
| `2011-09-09 12:50` | `2011-12-08 12:50` | 5,254 | 2,971 (`56.55%`) | 3,680 | 1,718 (`46.68%`) |

**Assessment & Unresolved Constraints:** The dataset supports framing a **90-day purchase-inactivity** binary target (predicting whether an eligible customer makes no qualifying purchase in the next 90 days—explicitly distinct from permanent churn given `17.20%` >90-day repeat intervals), but substantial seasonal shifts across cutoffs (`46.68%` in Q4 vs. `58.88%` in summer for `>=2` prior purchases) and unresolved rules (`M` Manual, `71` zero-price identified rows, wholesale reversals) preclude final sample-size or model-performance claims in Phase 0.
