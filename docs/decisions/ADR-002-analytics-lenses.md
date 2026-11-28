# ADR-002: Dual Analytical Lenses (Transaction vs. Identified-Customer Analytics)

- **Last updated:** 2026-11-28
- **Status:** Accepted (Phase 0 Baseline; Tasks 3.2–3.5 event rules implemented and production-validated; Task 3.1 documentation review pending; Phase 4 accounting and Phase 5 modelling decisions deferred)
- **Scope:** Data modeling, mart design, API contracts, and UI reporting across DataLens

---

## 1. Context

The Phase 0 audit of `data/raw/online_retail_II.xlsx` established the following verified facts across **1,067,371** raw rows (`1,044,848` after exact 8-column cross-sheet overlap removal):

- **Missing `Customer ID`:** **243,007** rows out of **1,067,371** combined raw rows lack a `Customer ID` (approximately **22.77%**), corresponding to **8,752** of **53,628** unique `Invoice`s (`16.32%`).
- **Identified `Customer ID`s:** **824,364** raw rows carry one of **5,942** unique raw `Customer ID`s (**44,876** unique `Invoice`s, `83.68%`).
- **Zero Mixed-Customer Invoices:** `0` invoices mix populated and missing `Customer ID`s, and `0` invoices carry multiple distinct `Customer ID`s.
- **No missing values in core transaction attributes:** `Invoice`, `StockCode`, `Quantity`, `InvoiceDate`, `Price`, and `Country` each have **0** missing values across the entire dataset.

This creates a fundamental analytical tension:
1. If rows missing `Customer ID` are dropped globally at ingestion, nearly a quarter of the workbook's records (`226,881` deduplicated paid confirmed-merchandise lines) disappear from commercial transaction volume, product demand, country activity, and seasonality reporting.
2. Conversely, if rows missing `Customer ID`—or non-purchase identified events such as cancellations, returns, or adjustments—are included inside customer-level analytics, repeat purchasing, cohort retention, RFM segmentation, and 90-day purchase-inactivity metrics become mathematically distorted.

---

## 2. Decision

DataLens formally separates all analytical marts, API endpoints, and UI views into **two explicit analytical lenses** derived from a single reconciled transaction-line foundation:

### Lens 1: Transaction Analysis Lens
- **Inclusion Scope:** Retains all **valid identified and unidentified commercial transaction lines** regardless of whether `Customer ID` is present or missing (after cross-sheet overlap deduplication, with `TEST001`/`TEST002` records retained in the cleaning audit but excluded from analytical populations, and separation of `3,393` negative-quantity zero-price inventory writeoffs, `2,628` positive-quantity zero-price records (`68` identified and `2,560` unidentified), and `6` bad-debt adjustments per [cleaning_policy.md](../methodology/cleaning_policy.md)). Under the evidence-based confirmed-merchandise baseline, Lens 1 covers **`1,014,994`** deduplicated paid lines (`788,113` identified + `226,881` unidentified), with `C`-prefixed records (`19,494` raw; `19,165` deduplicated, including `4` test records; `19,161` actual cancellation dispositions), non-merchandise operational/voucher categories (`POST`, `DOT`, `C2`, `23444`, `23574`, `M`, `D`, `AMAZONFEE`, `BANK CHARGES`, `CRUK`, `S`, `22016`, `GIFT_*`, `ADJUST*`), and `369` unresolved zero-price codes tracked separately.
- **Supported Analyses:**
  - Commercial transaction volume, line-item value breakdowns, and cancellation/return tracking (with formal definitions and accounting reconciliation for gross sales, net revenue, cancellation rate, and return rate pending the **Phase 4 metric dictionary**; `Quantity * Price` alone does not establish fully reconciled accounting revenue, and postage, fees, discounts, vouchers, and adjustments remain separately classified until verified)
  - Invoice/order-level aggregates
  - Product (`StockCode`) performance, unit volume, and cancellation activity across all `4,736` confirmed merchandise SKUs
  - Country-level transaction value and volume distribution
  - Product/geographic concentration and temporal seasonality
- **Required Transparency Attribute:** Every Transaction-Lens mart exposes `is_customer_identified` (identified vs. unidentified) so users see the exact identified vs. unidentified share.

### Lens 2: Identified-Customer Intelligence Lens
- **Inclusion Scope:** Contains **only eligible purchase events from identified customers** (rows with a valid, non-null `Customer ID` that pass an explicitly defined and tested customer purchase-eligibility business rule). Raw `Invoice` identifiers are distinct from qualifying purchase events: **`90`** of the `5,942` raw identified customers have zero qualifying paid confirmed-merchandise purchases, leaving **`5,852`** qualifying customers (`788,113` deduplicated rows; `4,234` multi-event and `1,618` single-event; invoice timestamps governed by the `MIN(invoice_date)` initiation-time assumption, with `invoice_event_timestamp` persistence in planned `core.fact_invoice_lines` awaiting Tasks `3.7–3.8`). Cancellation invoices, returns, postage/packing charges (`POST`, `DOT`, `C2`, `23444`, `23574`), fees, discounts, vouchers (`22016`, `GIFT_*`), inventory/bad-debt adjustments, unresolved codes, and test codes are **not** counted as purchases.
- **Supported Analyses:**
  - Repeat purchasing and inter-purchase interval distributions
  - Cohort retention
  - RFM segmentation
  - Customer-level concentration (e.g., Pareto / top-customer share)
  - Supporting 90-day purchase-inactivity risk model (predicting whether an eligible customer makes no qualifying purchase in the next 90 days, distinct from permanent churn)
- **Required Transparency Attribute:** Every Customer-Lens view and endpoint must explicitly display its identified-customer qualifying-purchase scope and state both the excluded unidentified transaction share and excluded non-qualifying identified events as context.

---

## 3. Rationale and Population Reconciliation

- **Prevents Silent Commercial Loss:** Valid unidentified transaction lines (`226,881` deduplicated paid confirmed-merchandise lines) remain visible in Lens 1, preventing artificial distortion of commercial volume, product demand, geography, and seasonality.
- **Protects Customer Identity Integrity:** Excludes unattributed transactions and non-purchase identified events (e.g., `18,442` identified actual cancellation dispositions after overlap deduplication and exclusion of `4` C-prefixed test records, `93` paid `23444`/`23574` carriage/packing lines, and `16` identified `TEST*` lines) from polluting customer recency, frequency, monetary distributions, cohorts, or 90-day inactivity targets.
- **Distinguishes the Two Populations Explicitly:** Not all identified transaction lines in Lens 1 appear in Lens 2. Lens 1 contains **valid identified and unidentified transaction lines**, whereas Lens 2 contains **only eligible purchase events from identified customers**. Reconciled reporting accounts for three explicit subsets of valid/audited commercial records:
  1. Valid unidentified transaction lines (Lens 1 only — e.g., `226,881` deduplicated paid confirmed-merchandise lines).
  2. Valid identified transaction lines that do not qualify as customer purchase events (Lens 1 / reconciliation only — e.g., `18,442` identified actual `C`-cancellation dispositions, postage/packing/fee/discount/adjustment lines, excluded Manual (`M`, `1,115` raw identified rows) operational lines, `70` deduplicated identified zero-price rows [`68` non-test + `2` `TEST001`], `PADS` cancellation/zero-price rows [`C513477` and `568158`], and identified `TEST*` records).
  3. Eligible purchase events from identified customers (basis for Lens 2 — **`788,113`** deduplicated paid confirmed-merchandise lines across **`5,852`** customers, including the `17` nominal `£0.0010` `PADS` paid lines flagged `is_nominal_price = True` — and part of Lens 1 commercial activity).

---

## 4. Consequences

### Positive
- Eliminates ambiguity when commercial totals differ from sum-of-customer totals.
- Gives technical reviewers and business users immediate clarity on why identified-customer cohorts cover a subset of total commercial activity.
- Simplifies downstream ML feature engineering by decoupling Lens 2 purchase-eligibility rules from Lens 1 commercial reporting.

### Trade-offs & Mitigations
- **Two Sets of Totals in the Application:** Users might confuse Lens 1 totals with Lens 2 totals. *Mitigation:* Require explicit lens badges (`Transaction Analysis` vs. `Identified-Customer Intelligence`) and coverage callouts in API metadata and UI headers.

---

## 5. Resolved Decisions & Remaining Open Decisions (Deferred Items)

1. **Resolved: Inclusion of `M` (`Manual`, `1,115` identified rows), `PADS` (`0.001` nominal price), and `71` Raw / `70` Deduplicated Identified `Price == 0` Rows:** Resolved in Tasks `3.2–3.5`: `M` is classified as operational (`other_confirmed_operational`) and excluded from Lens 2 purchase events; the `17` paid `PADS` lines qualify in Lens 2 with `is_nominal_price = True` (sensitivity `-17` lines, `0` customers); and of the `71` raw identified zero-price rows (`1` cross-sheet overlap duplicate removed on Invoice `537197`), all **`70`** deduplicated identified zero-price rows (`68` non-test rows in `zero_price_pos_qty_identified` plus `2` `TEST001` rows in `test_record`) are excluded from Lens 2 paid purchase eligibility. The qualifying Lens 2 population remains **`788,113`** rows across **`5,852`** customers.
2. **Treatment of Shipping/Packing (`POST`, `DOT`, `C2`, `23444`, `23574`), Discounts (`D`), Fees (`AMAZONFEE`, `BANK CHARGES`, `CRUK`), Samples (`S`), Adjustments (`ADJUST*`, `B`), and Vouchers (`22016`, `GIFT_*`):** Finalize accounting/revenue reconciliation in the **Phase 4 metric dictionary**.
3. **Wholesale Outliers, Multi-Timestamp Invoices (`83` invoices), & Cancellation Reversals:** Define outlier/reversal flags (`Task 3.6`) before locking RFM and ML feature definitions. The `MIN(invoice_date)` invoice event timestamp convention is documented in [cleaning_policy.md](../methodology/cleaning_policy.md) and [phase3_cleaning_specification.md](../methodology/phase3_cleaning_specification.md), while persisting `invoice_event_timestamp` in planned `core.fact_invoice_lines` remains pending **Tasks `3.7–3.8`**.
