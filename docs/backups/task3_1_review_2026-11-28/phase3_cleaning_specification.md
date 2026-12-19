# Phase 3 Cleaning Specification & Business Semantics (Task 3.1)

- **Last updated:** 2026-11-27
- **Stage:** Phase 3, Task 3.1 — Formal Cleaning Specification (**Draft for Review; No Code Implemented**)
- **Related Documents:**
  - Policy baseline: [cleaning_policy.md](./cleaning_policy.md)
  - Architecture: [ADR-001-architecture.md](../decisions/ADR-001-architecture.md)
  - Analytical lenses: [ADR-002-analytics-lenses.md](../decisions/ADR-002-analytics-lenses.md)
  - Data audit evidence: [initial_data_quality_audit.md](../research/initial_data_quality_audit.md)
  - Single-source SKU classifier: [`backend/pipeline/audit.py`](../../backend/pipeline/audit.py)

---

## 1. Purpose, Scope & Governing Principles

This specification defines exact cleaning rules, mutually exclusive row dispositions, dual-lens eligibility criteria, dimensional tie-break semantics, and 100% reconciliation invariants transforming immutable `staging` records into `cleaning` and `core` layers in `DATALENS_DUCKDB_PATH` (`data/marts/datalens.duckdb`).

1. **Raw & Staging Immutability:** `data/raw/online_retail_II.xlsx` (`45,622,278` bytes, SHA-256 `bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980`) and `staging.raw_transactions` (`1,067,371` rows, PK `(source_sheet, excel_row)`) remain strictly immutable inputs to Phase 3.
2. **Complete 1:1 Row Accounting:** Every staged row receives an entry in `cleaning.row_dispositions` keyed 1:1 by `(source_sheet, excel_row)` so every analytical subset and excluded record reconciles deterministically to `1,067,371` raw rows (`1,044,848` overlap-deduped in `core.fact_invoice_lines` + `22,523` cross-sheet overlap duplicates tracked in `cleaning.row_dispositions`).
3. **Four-Schema DuckDB Separation ([ADR-001](../decisions/ADR-001-architecture.md)):**
   - `staging` — immutable typed ingestion landing (`staging.raw_transactions`, PK `(source_sheet, excel_row)`; `staging.ingestion_runs`, PK `ingestion_run_id`).
   - `cleaning` — 1:1 source-row dispositions (`cleaning.row_dispositions`, PK `(source_sheet, excel_row)`), overlap pairings, non-destructive flags, and atomic `cleaning.cleaning_runs` execution log linked to `staging.ingestion_runs`.
   - `core` — cleaned star schema (`core.dim_customer` PK `customer_id`; `core.dim_product` PK `stock_code_canonical`; `core.dim_date` PK `calendar_date`; `core.fact_invoice_lines` PK `(source_sheet, excel_row)` with explicit `DECIMAL(18,4)` `line_value`).
   - `marts` — Phase 4–5 precomputed serving layer.

---

## 2. Cross-Sheet Duplicate Handling & Within-Sheet Retention

### 2.1 Cross-Sheet Overlap (`22,523` Pairs)
- **Verified Evidence:** Between `2010-12-01 00:00:00` and `2010-12-10 00:00:00` (exclusive), `Year 2009-2010` (`excel_row` `502,940`..`525,462`) and `Year 2010-2011` (`excel_row` `2`..`22,524`) both contain exactly **`22,523`** rows (`0` rows on Saturday `2010-12-04`; `0` cross-sheet 8-column matches outside this window). Full-outer-join comparison over all 8 source columns (`IS NOT DISTINCT FROM`) + within-sheet occurrence index matches all **`22,523 / 22,523`** pairs (`22,202` unique `occ = 1` + `321` repeated `occ > 1` signatures) with **`0` exceptions**.
- **Critical Pairing Rule (Do Not Use Row Position):** Naive row-offset alignment within the overlap window matches only **`18,972 / 22,523`** pairs (`3,551` rows appear in different relative row positions across sheets). Phase 3 **must**:
  1. Retain **`source_sheet = 'Year 2009-2010'`** as the canonical survivor record (`core.fact_invoice_lines`).
  2. Partition each sheet's Dec 1–9, 2010 slice by `(invoice, stock_code, description, quantity, invoice_date, price, customer_id, country)` ordered by `excel_row` (`ROW_NUMBER() ... AS occ_idx`), and pair each dropped Sheet 2 record `(source_sheet = 'Year 2010-2011', excel_row)` to its exact survivor `(overlap_survivor_sheet = 'Year 2009-2010', overlap_survivor_excel_row)` in `cleaning.row_dispositions`.

### 2.2 Within-Sheet Repeated Basket Lines (`6,865` Sheet 1; `5,268` Sheet 2)
- **Rule:** Retain all within-sheet repeated records (`87.0%`–`88.2%` non-consecutive multi-item basket scans; `321` occur inside Dec 1–9). They enter `core.fact_invoice_lines` directly from the survivor sheet.

---

## 3. Authoritative `StockCode` Taxonomy & Fail-Closed Reuse

- **Normalization:** Preserve `stock_code_raw` verbatim; compute `stock_code_canonical = UPPER(TRIM(stock_code))` (resolving `174` case/whitespace collisions: `5,305` raw -> `5,304` stripped, including trailing-space row `'47503J '` in Sheet 1 row `260888` -> `5,131` canonical codes).
- **Single Authoritative Definition:** Phase 3 reuses the exact 9-category taxonomy, frozen code sets, `STANDARD_MERCHANDISE_PATTERN` (`^\d{5}([A-Z]{1,3})?$`), `NON_PRODUCT_NOTE_DESCRIPTIONS`, `normalize_stock_code`, and `classify_from_evidence` from [`backend/pipeline/audit.py`](../../backend/pipeline/audit.py) without rule drift:
  1. `confirmed_merchandise` (`4,736` codes / `1,060,972` raw rows — `4,718` priced standard codes + `18` verified legacy non-standard codes including **`PADS`**).
  2. `postage_and_carriage` (`5` codes / `3,948` raw rows: `POST`, `DOT`, `C2`, `23444`, `23574`).
  3. `fees_and_commissions` (`3` codes / `161` raw rows: `BANK CHARGES`, `AMAZONFEE`, `CRUK`).
  4. `discounts_and_adjustments` (`4` codes / `253` raw rows: `D`, `B`, `ADJUST`, `ADJUST2`).
  5. `samples` (`1` code / `104` raw rows: `S`).
  6. `gift_vouchers` (`10` codes / `103` raw rows: `22016`, `GIFT_0001_10..90`).
  7. `test_records` (`2` codes / `17` raw rows: `TEST001`, `TEST002`).
  8. `other_confirmed_operational` (`1` code / `1,426` raw rows: **`M`**).
  9. `unresolved_ambiguous` (`369` existing codes / `387` raw rows, `0` `Price > 0`, `0` `Customer ID` — plus fail-closed default for any unseen, empty, or unpriced code).
- **Important Reuse Safeguard:** Because `audit.py` classifies at **SKU grain** rather than row grain—and defaults standalone `classify_stock_code(code)` calls with `has_priced_product_evidence=False` to `unresolved_ambiguous`—Phase 3 must compute SKU evidence over staged rows via NULL/Decimal-safe evidence rules, persist the SKU taxonomy into `core.dim_product`, and combine SKU category with row-level rules below. *(Note: `DISCOUNTS_AND_ADJUSTMENTS_CODES` groups `D`, `B`, `ADJUST`, and `ADJUST2` at SKU grain while §4 assigns distinct row-level event dispositions.)*

---

## 4. Row Classification, Dispositions & Dual-Lens Eligibility

### 4.1 Mutually Exclusive Row Disposition Precedence (`1,067,371` Staged Rows)
Evaluated strictly in top-to-bottom precedence order inside `cleaning.row_dispositions`:

| Order | Disposition Class | Exact Predicate | `Raw Source` *(Pre-Overlap)* | `Overlap Removed` *(Rule 1)* | `Deduped` *(in `fact_invoice_lines`)* | `is_lens1_commercial` | `is_lens2_qualifying_purchase` |
|---:|:---|:---|---:|---:|---:|:---:|:---:|
| **1** | `cross_sheet_overlap_duplicate` | `source_sheet = 'Year 2010-2011'` AND `2010-12-01 <= invoice_date < 2010-12-10` | `—` *(preempts `2`–`9b`)* | **`22,523`** | **`0`** *(No; audit bucket `1`)* | False | False |
| **2** | `test_record` | `stock_code_category = 'test_records'` (`TEST001`, `TEST002`) | `17` | `0` | **`17`** *(Yes, `is_test_record = True`)* | False | False |
| **3** | `bad_debt_adjustment_A` | `STARTS_WITH(invoice, 'A')` (all `6` have `StockCode = 'B'`, `qty = 1`, `customer_id IS NULL`; `5` neg prices) | `6` | `0` | **`6`** *(Yes; accounting isolation)* | False | False |
| **4** | `cancellation_C_positive_exception` | `STARTS_WITH(invoice, 'C')` AND `quantity > 0` (`C496350`, `'M'`, `qty=1`, `price=373.57`, guest) | `1` | `0` | **`1`** *(Yes; flagged exception)* | False *(cancellation class)* | False |
| **5a** | `cancellation_C_merchandise` | `STARTS_WITH(invoice, 'C')` AND `quantity <= 0` AND `stock_code_category = 'confirmed_merchandise'` | `18,283` | `312` | **`17,971`** *(Yes; independent cancel)* | Separate `cancellation` tracking | False |
| **5b** | `cancellation_C_operational_other` | `STARTS_WITH(invoice, 'C')` AND `quantity <= 0` AND `stock_code_category != 'confirmed_merchandise'` | `1,206` | `17` | **`1,189`** *(Yes; independent cancel)* | Separate operational cancel | False |
| **6** | `inventory_writeoff_neg_qty_price0` | `NOT STARTS_WITH(invoice, ('C', 'A')) AND quantity < 0 AND price = 0 AND customer_id IS NULL` | **`3,457`** | **`64`** | **`3,393`** *(Yes; inventory adjustment)* | False | False |
| **7a** | `zero_price_pos_qty_identified` | Not `C`/`A`/`test_records`, `quantity > 0`, `price = 0`, `customer_id IS NOT NULL` (`61` merch + `7` `M` deduped) | `69` | `1` | **`68`** *(Yes; `is_zero_price = True`)* | False *(excluded from paid sales)* | **False** |
| **7b** | `zero_price_pos_qty_unidentified` | Not `C`/`A`/`test_records`, `quantity > 0`, `price = 0`, `customer_id IS NULL` | `2,673` | `113` | **`2,560`** *(Yes; `is_zero_price = True`)* | False *(excluded from paid sales)* | False |
| **8a** | `valid_paid_merchandise_identified` | `stock_code_category = 'confirmed_merchandise'`, not `C`/`A`, `quantity > 0`, `price > 0`, `customer_id IS NOT NULL` | `802,558` | `14,445` | **`788,113`** *(Yes)* | **True** | **True** *(incl. `17` `PADS`)* |
| **8b** | `valid_paid_merchandise_unidentified` | `stock_code_category = 'confirmed_merchandise'`, not `C`/`A`, `quantity > 0`, `price > 0`, `customer_id IS NULL` | `234,369` | `7,488` | **`226,881`** *(Yes)* | **True** | False |
| **9a** | `valid_paid_operational_identified` | Operational/fee/discount/voucher/sample (`!= confirmed_merchandise`, `!= test_records`, `!= unresolved_ambiguous`), not `C`/`A`, `qty > 0`, `price > 0`, `customer_id IS NOT NULL` | `2,981` | `59` | **`2,922`** *(Yes; category-tagged)* | Tracked separately *(Phase 4)* | False |
| **9b** | `valid_paid_operational_unidentified` | Same as `9a`, with `customer_id IS NULL` | `1,751` | `24` | **`1,727`** *(Yes; category-tagged)* | Tracked separately *(Phase 4)* | False |
| **Total** | **100% Conservation Check** | Exact partition across all `13` buckets (`22,523` Rule `1` + `1,044,848` `fact_invoice_lines` = **`1,067,371`** `cleaning.row_dispositions`) | **`1,067,371`** *(pre-Rule-1 `2`–`9b`)* | **`22,523`** *(Rule `1` assigned)* | **`1,044,848`** *(100% `OVERLAP_DEDUPED`, incl. `17` `test_record`)* | **`1,014,994`** deduped paid merch (`1,036,927` raw) | **`788,113`** (`788,096` excl. `PADS`) |

- **Why `test_record` Takes Precedence Over Cancellations and Zero-Price Rules:** Rule `2` (`test_record`, all `17` rows in `Year 2009-2010`, `0` in overlap) is evaluated immediately after overlap deduplication because synthetic test transactions (`TEST001`, `TEST002`) must be quarantined first so they cannot enter commercial cancellation totals, promotional zero-price counts, or paid purchase metrics.
- **Exact Subset Reconciliation Across the 13 Buckets:**
  - Inside `test_record` (`17` raw / `17` deduped): **`10`** positive-price identified lines (`TEST001`/`TEST002`), **`4`** `C`-prefixed negative `TEST001` rows (`C525272`..`C525275`, identified), **`2`** identified `price = 0` `TEST001` rows (`497819`, `497843`), and **`1`** unidentified `price = 0` `TEST002` row (`493294`).
  - **`C`-row total (`19,494` raw -> `19,165` deduped):** `[1 + 18,283 + 1,206 + 4 = 19,494]` raw minus `[0 + 312 + 17 + 0 = 329]` overlap duplicates = `1` (`cancellation_C_positive_exception`) + `17,971` (`cancellation_C_merchandise`) + `1,189` (`cancellation_C_operational_other`) + **`4`** (`C`-prefixed rows in `test_record`) = **`19,165`** deduped.
  - **Inventory write-offs (`3,457` raw -> `3,393` deduped):** `3,457` raw rows satisfying `NOT STARTS_WITH(invoice, ('C', 'A')) AND quantity < 0 AND price = 0 AND customer_id IS NULL` minus `64` cross-sheet overlap duplicates removed by Rule `1` = **`3,393`** deduplicated survivors in `cleaning.row_dispositions` and `core.fact_invoice_lines`.
  - **Identified `price = 0` total (`71` raw -> `70` deduped):** `[69 + 2 = 71]` raw minus `1` Sheet 2 overlap duplicate (Invoice `537197`) = `68` (`zero_price_pos_qty_identified`: `61` `confirmed_merchandise` + `7` `M`) + **`2`** (identified `price = 0` rows in `test_record`) = **`70`** deduped.
  - **Total zero-price rows (`6,202` raw -> `6,024` deduped):** `[69 (7a) + 2,673 (7b) + 3,457 (6) + 3 (test) = 6,202]` raw minus `[1 + 113 + 64 + 0 = 178]` overlap duplicates = `[68 (7a) + 2,560 (7b) + 3,393 (6) + 3 (test) = 6,024]` deduped (`6,021` non-test zero-price deduped + `3` test zero-price).
  - **Unresolved codes (`387` raw / `387` deduped, `0` overlap):** All `387` `unresolved_ambiguous` rows have `price = 0` and `customer_id IS NULL` (`324` in bucket `6`, `63` in bucket `7b`).
  - *Future schema safeguard note (not an observed disposition or 14th category):* On all `1,067,371` observed records, the `13` buckets above form an exact partition (`0` leftover rows). Downstream pipeline execution checks (Task `3.9`) must still assert zero unclassified rows so any hypothetical future input with `NOT STARTS_WITH(invoice, ('C', 'A')) AND quantity < 0 AND (price != 0 OR customer_id IS NOT NULL)`—alongside `quantity = 0`, `price < 0` on non-`A` rows, or `unresolved_ambiguous` with `price > 0`—fails closed via a hard validation guard rather than entering bucket `6` or silently dropping records.

### 4.2 Dual-Lens Eligibility & Customer Handling
- **Lens 1 (`Transaction Analysis`):** Covers **`1,014,994`** deduped (`1,036,927` raw) paid confirmed-merchandise lines (`788,113` identified + `226,881` unidentified deduped; `802,558` identified + `234,369` unidentified raw), always exposing `is_customer_identified`, with non-test cancellations (`19,161` deduped / `19,490` raw in buckets `4`–`5b`, plus `4` `C`-prefixed rows inside `test_record` = `19,165` deduped / `19,494` raw `C`-rows), operational/voucher/fee/discount/sample charges (`4,649` deduped [`2,922` ident + `1,727` unident] / `4,732` raw non-`C/A` paid lines), and `bad_debt_adjustment_A` (`6` raw / `6` deduped) tracked separately. Zero-price records reconcile completely across deduped non-test positive-quantity zero-price lines (**`2,628`** deduped [`68` identified + `2,560` unidentified] / `2,742` raw [`69 + 2,673`]), non-test negative-quantity zero-price inventory write-offs (**`3,393`** deduped / `3,457` raw in bucket `6`; `64` overlap duplicates removed), giving **`6,021`** non-test zero-price deduped rows (`6,199` raw), plus **`3`** zero-price `test_record` rows (`497819`, `497843` identified + `493294` unidentified), summing to **`6,024`** total deduped zero-price rows (`6,202` raw minus `178` cross-sheet overlap duplicates). All `17` `test_record` rows remain stored in `core.fact_invoice_lines` (`1,044,848`) with `is_test_record = True` and `is_lens1_commercial = False`, so they are strictly excluded from Lens 1 commercial totals, operational cancellation counts, and zero-price counts without being removed from the core fact table. Missing `Customer ID` (**`243,007`** raw missing rows [`824,364` identified raw]; **`235,287`** overlap-deduped missing rows [`809,561` identified deduped]; `7,720` missing-`Customer ID` rows removed in overlap; `0` mixed invoices) is never synthetically imputed.
- **Lens 2 (`Identified-Customer Intelligence`):** Strictly **`valid_paid_merchandise_identified`** (**`788,113`** lines across **`5,852`** identified customers out of `5,942` raw identified IDs; `90` raw IDs have `0` qualifying paid merchandise purchases).
  - **`PADS` (`0.0010`):** The **`17`** positive-price `£0.0010` `PADS` rows are **included** in Lens 2 (`is_nominal_price = True`), with sensitivity reporting showing `788,096` lines (`-17`), `5,852` customers (`0` change), and `17.20%` `>90d` intervals (`0` change) when excluded. `PADS` row `568158` (`price=0`) and `C513477` (`qty=-1, price=36.60`, net `-36.5830`) remain excluded from Lens 2.
  - **`71` Identified Zero-Price Rows (`70` deduped):** Excluded from Lens 2 paid eligibility (`2` are `TEST001` in `test_record`; `68` sit in `7a_zero_price_pos_qty_identified`: `61 confirmed_merchandise + 7 M`), preventing `13256` (`578841`, `qty=12,540`, `0` paid orders) and `4`-line free order `564651` (`14646`) from entering paid purchase counts.
  - **`M` (`1,426` raw):** Strictly `other_confirmed_operational`, never merged into Lens 2 (`5,852` vs. `5,868`).
  - **`test_record` (`17`):** Flagged `is_test_record = True` and `is_lens2_qualifying_purchase = False`; retained in `core.fact_invoice_lines` (`1,044,848`) and excluded from all Lens 2 metrics.

---

## 5. Cancellation, Adjustment & Outlier Rules

- **Independent Cancellations (`Task 3.4`):** Keep all `19,165` deduped `C`-rows (`18,446` identified negative, `718` unidentified negative, `1` positive exception `C496350`) independent. Do **not** generate synthetic foreign keys to original purchase invoices (`0 / 19,165` direct invoice matches exist after stripping `'C'`) and do **not** automatically net line amounts in Phase 3. Optional diagnostic candidate-match metadata (`has_prior_customer_sku_purchase`) may be computed strictly as non-binding audit flags in Tasks `3.4`/`3.6`, noting that `556444` (`22502`, `+£38,970.00`) is offset by `C556445` (`M`, `qty=-1`, `-£38,970.00`) via monetary value rather than `StockCode` or `Quantity`.
- **Non-Destructive Outlier Preservation (`Task 3.6`):** Retain all bulk/high-value transactions (`581483`/`C581484` `±80,995` / `±£168,469.60`, `541431`/`C541433` `±74,215` / `±£77,183.60`, `556444`/`C556445`, `15` deduped rows with `|qty| >= 10,000`, `34` deduped rows with `|line_value| >= £10,000`, `11 >= £25,000`, `5 >= £50,000`) verbatim in `core.fact_invoice_lines`. Exact boolean/tier threshold definitions remain deferred to **Task 3.6**.

---

## 6. Dimensions, Keys & Invoice Timestamp Convention (`Tasks 3.7–3.8`)

### 6.1 `core.dim_product` (`5,131` Canonical `StockCode`s; PK `stock_code_canonical`)
- Always preserve `description_raw` verbatim on `core.fact_invoice_lines` (`description_variant_count` exposed on `dim_product`; `600` multi-trimmed-description **`confirmed_merchandise`** SKUs affect `242,339` [`23.88%`] of the `1,014,994` qualifying paid merchandise lines, plus `25` trailing/leading whitespace-only SKUs).
- **`canonical_merchandise_description` selection precedence (Approved — `confirmed_merchandise` Only):** Select product display labels strictly from `confirmed_merchandise` rows in `OVERLAP_DEDUPED` satisfying `quantity > 0 AND price > 0 AND NOT STARTS_WITH(invoice, ('C', 'A')) AND TRIM(description) <> ''` (**`4,722`** of `4,736` `confirmed_merchandise` SKUs covered). Rank candidates by:
  1. Highest **`COUNT(DISTINCT invoice) DESC`** (`5` ties observed across the `600` multi-description merchandise SKUs);
  2. Tie-break 1: Latest **`MAX(invoice_date) DESC`** (`0` winner diffs vs. `MAX(invoice_event_timestamp) DESC`; resolves all `5` ties);
  3. Tie-break 2: **Lexical ascending (`TRIM(description) ASC`)** (`0` ties reach this step).
- **Strict Non-Mixing & `NULL` Coverage Breakdown (`5,131` Canonical SKUs):** Never mix cancellation-only text, inventory write-off notes (`'No Stock'`, `'damages'`, `'lost'`), or operational labels into `canonical_merchandise_description`. Any SKU without qualifying paid merchandise rows receives **`canonical_merchandise_description = NULL`** (**`409`** SKUs total = `14 + 26 + 369`):
  - **`14` `confirmed_merchandise` SKUs lacking qualifying paid rows** (`20779`, `21053`, `21254`, `21315`, `21346`, `21701`, `21766`, `22003`, `35001C`, `35631B`, `47567`, `79340P`, `79340W`, `85219` — appearing only on cancellations `C` and/or zero-price write-offs): **`canonical_merchandise_description = NULL`** (`0` `confirmed_merchandise` SKUs lack descriptions everywhere).
  - **`26` operational SKUs (`7` non-merchandise, non-unresolved categories):** **`canonical_merchandise_description = NULL`**. Where needed for operational reporting, expose a separate non-merchandise `operational_description` column ranked over each operational SKU's non-null trimmed rows (`24` populated = `22` with positive non-`C/A` rows + `2` non-qualifying text [`1` fee, `1` bad debt `'B'`]; `2` `gift_vouchers` [`GIFT_0001_60`, `GIFT_0001_90`] `NULL` everywhere).
  - **`369` `unresolved_ambiguous` SKUs:** **`canonical_merchandise_description = NULL`** (`18` carry non-null warehouse/write-off notes such as `'damages'`, `'lost'`, `'ebay'`, `'?'`; **`351`** have `NULL` descriptions everywhere: `333` standard `price=0` + `16` null `DCGS*` + `C3` + `GIFT`).
  - **Entire-Taxonomy Null-Only Count (`353` vs. `335`):** Across all `5,131` canonical SKUs, exactly **`353`** have zero non-null descriptions in **any** row (`0` `confirmed_merchandise` + `2` `gift_vouchers` + `351` `unresolved_ambiguous`). Earlier references to `335` (`333` standard `price=0` + `C3` + `GIFT`) omitted the `16` null-only `DCGS*` codes and `2` null-only `GIFT_0001_*` voucher codes (`335 + 16 + 2 = 353`).

### 6.2 `core.dim_customer` (`5,942` Identified `Customer ID`s; PK `customer_id`)
- Always preserve invoice-level `country` verbatim on every `core.fact_invoice_lines` row (`43` distinct countries; `0` missing; `0` multi-country invoices).
- Preserve all `5,942` identified `Customer ID`s in `core.dim_customer`, exposing explicit customer eligibility and multi-country booleans:
  - **`is_multi_country_customer`** (**`13`** `True`): identified customers with `> 1` distinct country across **all deduplicated transactions** (`12370`, `12394`, `12413`, `12417`, `12422`, `12423`, `12429`, `12431`, `12449`, `12455`, `12457`, `12652`, `12745`).
  - **`qualifying_paid_multi_country_customer`** (**`12`** `True`): identified customers with `> 1` distinct country strictly within **Lens 2 qualifying paid merchandise** lines (`valid_paid_merchandise_identified`). **`Customer ID = 12745`** explains the exact 1-customer difference (`is_multi_country_customer = True`, `qualifying_paid_multi_country_customer = False`): its sole non-UK `'EIRE'` row (`Invoice 495735`, `£201.56`) is an `ADJUST` operational adjustment, whereas all qualifying paid purchases are in `'United Kingdom'`.
  - **`is_lens2_qualifying_customer`** (**`5,852`** `True`, **`90`** `False`).
- **`primary_qualifying_country` selection precedence (Approved, across `OVERLAP_DEDUPED`):**
  1. **Customers With Qualifying Paid Purchases (`5,852` IDs, incl. all `12` qualifying multi-country customers + `12745`):** Derive `primary_qualifying_country` strictly over `valid_paid_merchandise_identified` lines (`non-C/A`, `quantity > 0`, `price > 0`, `confirmed_merchandise`) by:
     - Highest **`COUNT(DISTINCT qualifying_paid_invoice) DESC`** (resolves `12370` -> `'Austria'` [`4` vs `3`]);
     - Tie-break 1: Latest **`MAX(qualifying_purchase_invoice_date) DESC`** (`0` winner diffs vs. `MAX(invoice_event_timestamp) DESC`; resolves `12394` -> `'Denmark'`, `12422` -> `'Australia'`, `12652` -> `'France'`);
     - Tie-break 2: **Lexical ascending (`country ASC`)**.
  2. **Customers Without Qualifying Paid Purchases (`90` IDs):** Set **`primary_qualifying_country = NULL`**. Do **not** derive or backfill a primary qualifying country from cancellations, operational/manual (`M`), adjustment (`ADJUST`), test (`TEST001`), or zero-price activity.

### 6.3 `core.dim_date` & Invoice Timestamp Convention
- **`core.dim_date` (PK `calendar_date` DATE):** Full `739`-day calendar (`2009-12-01` .. `2011-12-09`; also exposing `date_key INTEGER` formatted `YYYYMMDD` as a surrogate attribute, with `calendar_date` as the single canonical PK / FK target for `CAST(invoice_date AS DATE)`) including `has_transactions` and closure metadata covering all `135` zero-row days (`104` Saturdays + `31` holidays/closures), noting `2011-12-09` ends at `12:50:00`.
- **Invoice-level timestamp (`83` multi-timestamp invoices):** Preserve original line-level `invoice_date` verbatim on `core.fact_invoice_lines`, and **persist** `invoice_event_timestamp = MIN(invoice_date) OVER (PARTITION BY invoice)` alongside `has_multi_timestamp_invoice` (`BOOLEAN`, `TRUE` across the `83` multi-timestamp invoices) rather than re-deriving ad hoc downstream. All `65` identified multi-timestamp invoices differ by at most `2` minutes between `MIN` and `MAX`, yielding **`0` impact** on customer counts, product/customer tie-break winners (`0` diffs), or the `17.20%` `>90d` purchase-gap rate.

### 6.4 Schema Storage, Keys, Lineage & Transaction Contract ([ADR-001](../decisions/ADR-001-architecture.md))
- **Authoritative Primary Keys:**
  - `cleaning.row_dispositions`: `PRIMARY KEY (source_sheet, excel_row)`
  - `core.fact_invoice_lines`: `PRIMARY KEY (source_sheet, excel_row)`
  - `core.dim_customer`: `PRIMARY KEY (customer_id)`
  - `core.dim_product`: `PRIMARY KEY (stock_code_canonical)`
  - `core.dim_date`: `PRIMARY KEY (calendar_date)`
- **Nullable `customer_id` FK Semantics & Full-Refresh Drop vs. Creation Order:** `core.fact_invoice_lines.customer_id` is nullable (`NULL` for all `235,287` unidentified deduped rows; paired with `is_customer_identified = FALSE`). Because DuckDB (`v2.0.1`) rejects `DROP TABLE` or `CREATE OR REPLACE TABLE` on any parent dimension while a child FK table exists (`CatalogException: Could not drop the table because this table is main key table of the table ...`) and rejects parent `DELETE` while child rows reference it (`ConstraintException`), full refreshes **must** separate teardown and build strictly inside one atomic DDL+DML transaction (`BEGIN` ... `COMMIT` / `ROLLBACK` on error, keeping append-only `cleaning.cleaning_runs` preserved):
  1. **Teardown / Drop Phase (Child-First):** Drop dependent tables in strict child-first order (`marts.*` if FK-linked -> `core.fact_invoice_lines` -> `core.dim_customer`, `core.dim_product`, `core.dim_date` -> `cleaning.row_dispositions`), or delete rows child-first (`core.fact_invoice_lines` before `core.dim_*`) if truncating in place. Never invoke `CREATE OR REPLACE TABLE` on a referenced dimension while `core.fact_invoice_lines` holds an active `FOREIGN KEY`.
  2. **Create / Populate Phase (Parent-First):** Build and populate `cleaning.row_dispositions` -> `core.dim_date`, `core.dim_product`, `core.dim_customer` -> `core.fact_invoice_lines` (declaring nullable `customer_id` FK to `core.dim_customer(customer_id)` and non-null FKs to `core.dim_product(stock_code_canonical)` and `core.dim_date(calendar_date)`), then execute Task `3.9` SQL referential-integrity and conservation assertions (verifying all `809,561` non-null `customer_id` rows match `core.dim_customer`).
- **Monetary Precision (`line_value` `DECIMAL(18,4)`):** Persist `line_value` as **`CAST(quantity * price AS DECIMAL(18,4))`**. Because DuckDB implicitly widens `BIGINT * DECIMAL(18,4)` expressions to `DECIMAL(37,4)`, explicit casting is mandatory to keep the persisted schema type fixed at `DECIMAL(18,4)` (verified lossless across all `1,067,371` raw rows whose observed `line_value` spans `[-168,469.6000, +168,469.6000]`).
- **`cleaning.cleaning_runs` Lineage & Rollback:** Record every Phase 3 execution in append-only `cleaning.cleaning_runs` (PK `cleaning_run_id`) storing `source_ingestion_run_id` linking to `staging.ingestion_runs(ingestion_run_id)`, workbook `file_sha256`, row conservation totals, `status`, and timestamps. Wrap the `cleaning.row_dispositions` + `core.*` DDL/DML rebuild inside an explicit database transaction issuing `ROLLBACK` on any failure or invariant violation so prior tables remain intact and half-built state never commits.

---

## 7. Investigated Reconciliations & Resolved Discrepancies (Audit Record)

1. **Cross-sheet overlap counts (`3,457 -> 3,393`; `19,494 -> 19,165`; `71 -> 70`; `243,007 -> 235,287`; `6,202 -> 6,024`):** Differ solely because `22,523` Sheet 2 Dec 1–9 duplicate rows contain `329` `C`-rows (`19,494 - 329 = 19,165`), `64` non-`C` negative-qty write-offs (`3,457 - 64 = 3,393`), `1` identified zero-price row (`537197` row `9304`, `71 - 1 = 70`), `7,720` missing-`Customer ID` rows (`243,007 - 7,720 = 235,287`), and `178` total zero-price rows (`6,202 - 178 = 6,024`).
2. **`PADS` `17` vs. `19`:** Reconciled completely (`19` total rows in both raw & deduped = `17` paid `£0.0010` rows + `1` `Price=0` row [`568158`] + `1` cancellation [`C513477` at `-1 * 36.60`]).
3. **Cancellation baseline (`18,446` vs. prior `18,385` typo & lag definitions):** Verified deduped identified negative `C`-rows = **`18,446`** (`18,744` raw - `298` overlap duplicates; `1,477 + 584 + 6,606 + 28 + 9,660 + 91 = 18,446`). Earlier `11.27d` median lag blended two timestamp anchors (`exact_q_cands[-1]` vs. `prior_cands[-1]`), and `1,725 / 6,606` exact-qty single-line matches were non-unique across multiple prior purchases (uniform latest-prior lag = `10.12d` median on `16,385` rows; unique exact-qty lag = `11.83d` median on `4,881` rows).
4. **SKU label denominators (`4,744` vs. `4,736` vs. `4,722`; `353` vs. `335`):** Investigation B (`601` multi-description SKUs across `4,744` positive paid non-`C/A` SKUs) mixed `4,722` `confirmed_merchandise` SKUs (`600` multi-desc) with `22` positive paid operational SKUs (`1` multi-desc `ADJUST`). Separating categories strictly across `5,131` canonical SKUs yields `4,736` `confirmed_merchandise` (`4,722` with qualifying paid merchandise descriptions + `14` without), `26` operational (`22` positive non-`C/A` + `2` non-qualifying text + `2` null voucher), and `369` `unresolved_ambiguous` (`18` non-null notes + `351` null everywhere), with `353` (`0 + 2 + 351`) having no non-null description anywhere vs. `409` (`14 + 26 + 369`) receiving `canonical_merchandise_description = NULL`.

---

## 8. Reconciliation Requirements (`Task 3.9`) & Known Limitations

- **Required Reconciliation Invariants:**
  - `COUNT(*) FROM staging.raw_transactions == COUNT(*) FROM cleaning.row_dispositions == 1,067,371`
  - `COUNT(*) FROM core.fact_invoice_lines == 1,044,848` (including all `17` flagged `test_record` rows) AND `COUNT(*) FROM core.fact_invoice_lines + COUNT(cross_sheet_overlap_duplicate) == 1,067,371` (plus explicit disposition sum equality across all `13` buckets and zero unclassified fail-closed violations)
  - Zero `NULL` primary keys in `core.dim_customer` (`5,942`; `5,852` qualifying, `90` `NULL` `primary_qualifying_country`; `13` `is_multi_country_customer` vs. `12` `qualifying_paid_multi_country_customer`), `core.dim_product` (`5,131`; `4,722` non-null vs. `409` `NULL` `canonical_merchandise_description`), `core.dim_date` (`739` rows, PK `calendar_date`), and `core.fact_invoice_lines` (`1,044,848`; `line_value` typed `DECIMAL(18,4)`; `235,287` `customer_id IS NULL`); 100% FK referential integrity; `cleaning.cleaning_runs` linked to `staging.ingestion_runs`; parity with [`backend/pipeline/audit.py`](../../backend/pipeline/audit.py) SKU counts (`5,131`) and Lens 1/Lens 2 baseline counts (`1,014,994` / `788,113` / `5,852`).
- **Deferred Beyond Task `3.1`:** Exact Task `3.6` anomaly/outlier threshold flags; Phase 4 metric dictionary (revenue & rate formulas, operational fee/shipping/voucher reporting allocation); Phase 5 ML cutoffs, prior-purchase eligibility, and wholesale buyer impact.
- **Residual Limitations:** No explicit `C`-to-original invoice FK (`0 / 19,165`); pre-`2009-12-01` left censoring; mid-day truncation on `2011-12-09 12:50`; missing currency/segment metadata (`'Unspecified'`, `'European Community'`); `600` multi-description `confirmed_merchandise` SKUs with overlapping rebrands; `data/marts/datalens.duckdb` staging load predating `_as_optional_decimal`'s strict 4-decimal rejection refinement (valid source rows unaffected).
