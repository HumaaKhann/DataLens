# ADR-002: Dual Analytical Lenses (Transaction vs. Identified-Customer Analytics)

- **Last updated:** 2026-11-26
- **Status:** Accepted (Phase 0 Baseline; selected event rules open in [cleaning_policy.md](../methodology/cleaning_policy.md))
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
- **Inclusion Scope:** Retains all **valid identified and unidentified commercial transaction lines** regardless of whether `Customer ID` is present or missing (after cross-sheet overlap deduplication, `TEST001`/`TEST002` exclusion, and separation of `3,457` zero-price inventory adjustments and `6` bad-debt adjustments per [cleaning_policy.md](../methodology/cleaning_policy.md)). Under the evidence-based confirmed-merchandise baseline, Lens 1 covers **`1,014,994`** deduplicated paid lines (`788,113` identified + `226,881` unidentified), with cancellations (`19,494` raw `C`-rows), non-merchandise operational/voucher categories (`POST`, `DOT`, `C2`, `23444`, `23574`, `M`, `D`, `AMAZONFEE`, `BANK CHARGES`, `CRUK`, `S`, `22016`, `GIFT_*`, `ADJUST*`), and `369` unresolved zero-price codes tracked separately.
- **Supported Analyses:**
  - Commercial transaction volume, line-item value breakdowns, and cancellation/return tracking (with formal definitions and accounting reconciliation for gross sales, net revenue, cancellation rate, and return rate pending the **Phase 4 metric dictionary**; `Quantity * Price` alone does not establish fully reconciled accounting revenue, and postage, fees, discounts, vouchers, and adjustments remain separately classified until verified)
  - Invoice/order-level aggregates
  - Product (`StockCode`) performance, unit volume, and cancellation activity across all `4,736` confirmed merchandise SKUs
  - Country-level transaction value and volume distribution
  - Product/geographic concentration and temporal seasonality
- **Required Transparency Attribute:** Every Transaction-Lens mart exposes `is_customer_identified` (identified vs. unidentified) so users see the exact identified vs. unidentified share.

### Lens 2: Identified-Customer Intelligence Lens
- **Inclusion Scope:** Contains **only eligible purchase events from identified customers** (rows with a valid, non-null `Customer ID` that pass an explicitly defined and tested customer purchase-eligibility business rule). Raw `Invoice` identifiers are distinct from qualifying purchase events: **`90`** of the `5,942` raw identified customers have zero qualifying paid confirmed-merchandise purchases, leaving **`5,852`** qualifying customers (`788,113` deduplicated rows; `4,234` multi-event and `1,618` single-event; invoice timestamps assigned via the explicit `min(InvoiceDate)` initiation-time assumption). Cancellation invoices, returns, postage/packing charges (`POST`, `DOT`, `C2`, `23444`, `23574`), fees, discounts, vouchers (`22016`, `GIFT_*`), inventory/bad-debt adjustments, unresolved codes, and test codes are **not** counted as purchases.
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
- **Protects Customer Identity Integrity:** Excludes unattributed transactions and non-purchase identified events (e.g., `18,744` identified `C`-cancellation lines, `93` paid `23444`/`23574` carriage/packing lines, and `16` identified `TEST*` lines) from polluting customer recency, frequency, monetary distributions, cohorts, or 90-day inactivity targets.
- **Distinguishes the Two Populations Explicitly:** Not all identified transaction lines in Lens 1 appear in Lens 2. Lens 1 contains **valid identified and unidentified transaction lines**, whereas Lens 2 contains **only eligible purchase events from identified customers**. Reconciled reporting accounts for three explicit subsets of valid/audited commercial records:
  1. Valid unidentified transaction lines (Lens 1 only — e.g., `226,881` deduplicated paid confirmed-merchandise lines).
  2. Valid identified transaction lines that do not qualify as customer purchase events (Lens 1 / reconciliation only — e.g., identified `C`-cancellations, postage/packing/fee/discount/adjustment lines, and any unresolved `M`, `PADS` (`0.001`), or zero-price lines if excluded from Lens 2).
  3. Eligible purchase events from identified customers (basis for Lens 2 — e.g., `788,113` deduplicated paid confirmed-merchandise lines across `5,852` customers under the strict baseline — and part of Lens 1 commercial activity).

---

## 4. Consequences

### Positive
- Eliminates ambiguity when commercial totals differ from sum-of-customer totals.
- Gives technical reviewers and business users immediate clarity on why identified-customer cohorts cover a subset of total commercial activity.
- Simplifies downstream ML feature engineering by decoupling Lens 2 purchase-eligibility rules from Lens 1 commercial reporting.

### Trade-offs & Mitigations
- **Two Sets of Totals in the Application:** Users might confuse Lens 1 totals with Lens 2 totals. *Mitigation:* Require explicit lens badges (`Transaction Analysis` vs. `Identified-Customer Intelligence`) and coverage callouts in API metadata and UI headers.

---

## 5. Remaining Open Decisions (Deferred to Downstream Pipeline & Metric Dictionary)

1. **Inclusion of `M` (`Manual`, `1,115` identified rows), `PADS` (`0.001` nominal price), and `71` Identified `Price == 0` Rows:** Decide during analytical cleaning implementation whether any subset qualifies for Lens 2 purchase events (note: including `M` shifts strict customers from `5,852` to `5,868`; excluding `PADS` removes `17` paid rows without changing `5,852`).
2. **Treatment of Shipping/Packing (`POST`, `DOT`, `C2`, `23444`, `23574`), Discounts (`D`), Fees (`AMAZONFEE`, `BANK CHARGES`, `CRUK`), Samples (`S`), Adjustments (`ADJUST*`, `B`), and Vouchers (`22016`, `GIFT_*`):** Finalize accounting/revenue reconciliation in the **Phase 4 metric dictionary**.
3. **Wholesale Outliers, Multi-Timestamp Invoices (`83` invoices), & Cancellation Reversals:** Define outlier/reversal flags and lock event timestamp convention (`min` vs. `max` `InvoiceDate`) before locking RFM and ML feature definitions.
