# Data Cleaning and Classification Policy (Phase 0 Baseline)

**Last updated:** 2026-11-26  
**Project:** DataLens — Commercial & Customer Intelligence Workbench  
**Stage:** Phase 0 — Completed Baseline Policy  
**Status:** **Phase 0 Baseline Locked for Verified Rules; Unresolved Items Explicitly Open.** No production cleaning code has been executed yet.

---

## 1. Purpose and Governing Principles

This document establishes the DataLens cleaning, classification, and dual-lens routing policy for `data/raw/online_retail_II.xlsx` (`1,067,371` raw rows).

1. **Immutability of Raw Data:** `data/raw/online_retail_II.xlsx` remains untouched. All transformations execute downstream in reproducible pipeline layers.
2. **Non-Destructive Lineage:** Every raw row receives a deterministic disposition classification and retains source provenance (`source_sheet`, `excel_row`) so all `1,067,371` raw rows reconcile 100%.
3. **Dual-Lens Routing ([ADR-002](../decisions/ADR-002-analytics-lenses.md)):**
   - **Lens 1 (Transaction Analysis):** Retains valid identified and unidentified commercial transaction lines.
   - **Lens 2 (Identified-Customer Intelligence):** Restricts to qualifying purchase events from identified customers (`Customer ID` present) governed by explicitly defined and tested rules.
4. **Locked vs. Unresolved Separation:** Policies backed by completed Phase 0 evidence are **LOCKED** below; questions requiring downstream cleaning, modeling, or metric-dictionary resolution remain explicitly **UNRESOLVED**.

---

## 2. Locked Evidence-Backed Policies (Phase 0)

### 2.1 Cross-Sheet Overlap Removal (`22,523` rows) — **LOCKED**
- **Verified Evidence:** `Year 2009-2010` and `Year 2010-2011` contain identical 8-column multisets across `2010-12-01` through `2010-12-09` (`22,523` full 8-column matches; `0` differences in `Description` or `Country`; `0` unmatched rows; `0` rows on Saturday `2010-12-04`; `0` cross-sheet matches outside Dec 1–9).
- **Locked Policy:** Deduplicate the exact `22,523` cross-sheet overlap multiset when building unified analytical tables (`1,067,371 -> 1,044,848` rows) while preserving source-sheet provenance (`source_sheet`, `excel_row`) and retaining a reconciliation audit count of the `22,523` deduplicated overlap lines.

### 2.2 Within-Sheet Exact Duplicate Retention (`6,865` Sheet 1; `5,268` Sheet 2) — **LOCKED**
- **Verified Evidence:** Excess exact 8-column duplicates total `6,865` in `Year 2009-2010` (`6,418` unique duplicated signatures) and `5,268` in `Year 2010-2011` (`4,879` unique duplicated signatures; `4,947` outside Dec 1–9). `87.0%`–`88.2%` of duplicated groups appear on non-consecutive rows inside multi-item baskets, and `~71%` have `Quantity == 1`.
- **Locked Policy:** **Retain** within-sheet repeated line items in transaction and line-item marts; do not globally deduplicate within-sheet repeats.

### 2.3 `StockCode` Normalization & Evidence-Based Classification — **LOCKED**
- **Verified Evidence:** `str(StockCode).strip().upper()` resolves `174` case/whitespace collisions (`5,305` raw -> `5,304` stripped -> `5,131` canonical codes). Format alone does **not** establish merchandise status: `3` 5-digit numeric codes are confirmed operational/voucher charges (`23444` `'Next Day Carriage'`, `23574` `'PACKING CHARGE'`, `22016` `'Dotcomgiftshop Gift Voucher £100.00'`), while **`369`** canonical codes (`387` raw rows, `0` with `Price > 0`, `0` with `Customer ID`) lack any priced product sale (`349` zero-price-only standard-format codes including `333` null-`Description` codes, `14` warehouse write-off codes, and `2` unpriced named items `23001`/`49031B`; `18` zero-price-only `DCGS*` codes with empty/`'ebay'` descriptions; plus `GIFT` and `C3`). Only **`4,736`** codes (`4,718` standard-format + `18` legacy non-standard codes `DCGS*`/`DCGSSBOY`/`DCGSSGIRL`/`PADS`/`SP1002`; `1,060,972` raw rows) carry positive-price product sales and product descriptions.
- **Locked Policy:** Normalize `StockCode` via `strip().upper()` while preserving raw value provenance. Classify codes strictly by **empirical evidence** (`backend/pipeline/audit.py`), never by blind alphanumeric regex fallback; unknown, unseen, or unpriced codes default to **`unresolved_ambiguous`**. Retain all `4,736` confirmed merchandise codes (prohibiting blanket non-numeric filtering) and isolate operational/voucher/test/unresolved categories explicitly.

### 2.4 Test-Code Exclusion (`TEST001`, `TEST002` — `17` rows) — **LOCKED**
- **Verified Evidence:** `TEST001` (`15` rows) and `TEST002` (`2` rows) represent explicit test records (`'This is a test product.'`, `16` with `Customer ID` present).
- **Locked Policy:** Exclude `TEST001` and `TEST002` from all analytical purchase events, commercial KPIs, and Lens 2 customer marts (accounting for them in raw reconciliation logs).

### 2.5 Cancellation Separation (`19,494` `C`-prefixed rows) — **LOCKED**
- **Verified Evidence:** `19,494` rows have `C`-prefixed `Invoice`s (`19,493` with `Quantity < 0` and `Price > 0`; `1` exceptional row `C496350` with `StockCode='M'`, `Quantity=+1`, `Price=373.57`).
- **Locked Policy:** Preserve `C`-prefixed rows as an explicit `cancellation` event class for Lens 1 tracking and reconciliation. **Exclude cancellation invoices from Lens 2 qualifying purchase events** (repeat purchasing, cohorts, RFM purchase events, and 90-day inactivity targets). Exact cancellation-rate/net-revenue formulas remain deferred to the Phase 4 metric dictionary.

### 2.6 Non-Cancellation Inventory Adjustment Separation (`3,457` rows) — **LOCKED**
- **Verified Evidence:** All `3,457` non-cancellation-prefixed negative-quantity rows (`digits_only` `Invoice`) have `Price == 0` and `Customer ID = MISSING`, with warehouse/inventory descriptions (`check`, `damages`, `missing`, `smashed`, `lost`, etc.).
- **Locked Policy:** Classify as `inventory_adjustment` and exclude from Lens 1 commercial purchase/return flows and from Lens 2 customer intelligence.

### 2.7 Negative-Price and `A`-Prefixed Bad-Debt Adjustment Separation (`6` `A`-rows / `5` negative prices) — **LOCKED**
- **Verified Evidence:** All `5` negative-price rows (`A506401`, `A516228`, `A528059`, `A563186`, `A563187`) plus `1` positive-price offset (`A563185`) are `A`-prefixed `Invoice`s with `StockCode='B'`, `Description='Adjust bad debt'`, `Quantity=1`, `Customer ID=MISSING`.
- **Locked Policy:** Classify all `6` `A`-prefixed / `StockCode='B'` records as `discounts_and_adjustments` (`bad_debt`); exclude from merchandise pricing, product analytics, and Lens 2 qualifying purchases, isolating them for Phase 4 accounting reconciliation.

### 2.8 Missing (`4,382`) and Numeric (`4`) `Description` Treatment — **LOCKED**
- **Verified Evidence:** `100%` of the `4,382` missing-`Description` rows and all `4` numeric `int` `Description` rows (`21494`, `22719`, `22467`, `20713`) have `Price == 0` and `Customer ID = MISSING`.
- **Locked Policy:** Exclude from paid commercial purchase lines and Lens 2 customer analytics; preserve in raw audit/inventory reconciliation. (Canonical description backfilling for valid `confirmed_merchandise` SKUs is not required for `Price > 0` rows because `0` `Price > 0` rows have missing `Description`.)

### 2.9 Missing `Customer ID` Routing (`243,007` rows, ~`22.77%`) — **LOCKED**
- **Verified Evidence:** `243,007 / 1,067,371` rows (`~22.77%`) lack `Customer ID`; `0` of `53,628` invoices mix populated and missing `Customer ID`s.
- **Locked Policy:** Retain valid unidentified commercial transaction lines in **Lens 1** with `is_customer_identified = False`; exclude missing-`Customer ID` rows from **Lens 2** without synthetic imputation.

---

## 3. Unresolved Policies & Analytical Assumptions (Explicitly Open)

The following policies and assumptions **must not** be silently presented as settled facts prior to targeted downstream resolution:

1. **Manual (`M`, `1,426` rows, `1,115` identified) and `C496350` (`C` + `Quantity=+1`):** Whether any `M` (`other_confirmed_operational`) rows represent bespoke merchandise purchases vs. manual accounting overrides (including `M` shifts Lens 2 customers from `5,852` to `5,868`).
2. **`PADS` (`19` rows, `'PADS TO MATCH ALL CUSHIONS'`) & `71` Identified Zero-Price Rows:** `PADS` carries nominal `Price == 0.001` on `17` paid rows alongside a `36.6` cancellation (`C513477`); excluding `PADS` removes `17` line items (`788,113 -> 788,096`) with zero change to customer counts or 90-day inactivity rates. Separately, whether the `71` identified `Price == 0` rows belong in Lens 1 basket counts remains open.
3. **`369` Zero-Price / Ambiguous `StockCode`s (`387` raw rows, `0` priced sales):** Includes `349` standard-format codes (`333` null-description, `14` warehouse write-off notes, `2` unpriced named codes `23001`/`49031B`), `18` unpriced `DCGS*` codes, `GIFT`, and `C3`. All default to `unresolved_ambiguous` (`0` impact on paid customer metrics because all `387` rows have `Price == 0` and `Customer ID = MISSING`).
4. **Shipping (`POST`, `DOT`, `C2`, `23444`, `23574`), Discounts (`D`), Fees (`AMAZONFEE`, `BANK CHARGES`, `CRUK`), Samples (`S`), Adjustments (`ADJUST`, `ADJUST2`, `B`), and Gift Vouchers (`22016`, `GIFT_*`):** Keep each category separately classified until verified; formal accounting revenue definitions (`Quantity * Price` alone is insufficient) and gross/net/cancellation/return formulas are deferred to the **Phase 4 metric dictionary**.
5. **Multi-Timestamp Invoice Assumption (`83` invoices):** `83` deduplicated `Invoice`s (`65` customer-identified, `18` guest; `82` digit-only + `C545569`) span two minute-level `InvoiceDate` stamps separated by `1`–`9` minutes (`1`–`2` minutes among identified invoices). Grouping by `Invoice` currently assigns `min(InvoiceDate)` (order-entry initiation time) as an explicit analytical assumption; sensitivity check (`min` vs. `max`) produces identical integer counts, median span (`223.00`d), `>90d` interval share (`17.20%`), and cutoff inactivity rates.
6. **Wholesale Outliers & 90-Day Inactivity Eligibility/Cutoffs:** Outlier flags, minimum prior purchases (`>=1` vs. `>=2`), temporal cutoffs, Q4 seasonal effects (`46.68%`–`58.88%`), and `17.20%` natural `>90`-day gaps remain pending downstream profiling and modeling phases.

---

## 4. Policy Disposition Matrix

| Category | Verified Baseline | Lens 1 (Transaction Analysis) | Lens 2 (Identified-Customer Intelligence) | Status |
| :--- | :--- | :--- | :--- | :--- |
| **Cross-Sheet Overlap** | `22,523` exact 8-col matches (Dec 1–9, 2010) | Deduplicate with provenance (`1,044,848` base) | Deduplicate with provenance | **Locked** |
| **Within-Sheet Duplicates** | `6,865` (S1); `5,268` (S2) | Retain line items | Retain line items | **Locked** |
| **Confirmed Merchandise** | `4,736` codes (`1,060,972` raw rows) | Retain valid paid lines (`1,014,994` dedup) | Retain qualifying purchase events (`788,113` dedup) | **Locked** |
| **Test Records (`TEST001`, `TEST002`)** | `17` rows | Exclude from analytical totals | Exclude | **Locked** |
| **Cancellation `Invoice`s (`C`)** | `19,494` rows (`19,493` neg, `1` pos) | Separate `cancellation` class | Exclude from qualifying purchases | **Locked** |
| **Non-Cancel Negative `Quantity`** | `3,457` rows (all `Price=0`, `Cust=MISSING`) | Separate `inventory_adjustment`; exclude from sales | Exclude | **Locked** |
| **Discounts & Adjustments (`D`, `B`, `ADJUST*`)** | `4` codes (`253` raw rows; `5` neg prices) | Keep separately classified (`discounts_and_adjustments`) | Exclude | **Locked** |
| **Missing / Numeric `Description`** | `4,382` missing / `4` `int` (all `Price=0`, `Cust=MISSING`) | Exclude from paid sales | Exclude | **Locked** |
| **Missing `Customer ID`** | `243,007 / 1,067,371` (`~22.77%`), `0` mixed invoices | Retain valid lines & flag | Exclude | **Locked** |
| **Unresolved / Ambiguous `StockCode`s** | `369` codes (`387` rows; all `Price=0`, `Cust=MISSING`) | Track in `unresolved_ambiguous` audit | Exclude | **Locked** |
| **`M` (`Manual`), `PADS` (`0.001`), `71` Ident. `Price=0`** | `1,426` `M` rows; `19` `PADS` rows; `71` ident. `Price=0` | Tagged separately | Decision pending | **Unresolved** |
| **Postage (`POST`,`DOT`,`C2`,`23444`,`23574`), Fees, Samples, Vouchers (`22016`,`GIFT_*`)** | `19` codes (`4,316` raw rows) | Keep separately classified | Excluded under confirmed merch baseline; pending Phase 4 | **Unresolved** |
| **Multi-TS Invoices, Outliers & Inactivity Cutoffs** | `83` 2-stamp invoices; `17.20%` >90d gaps; seasonal cutoffs | `min(InvoiceDate)` assumption; outlier flags pending | Eligibility & cutoff pending modeling | **Unresolved** |
