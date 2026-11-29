# Phase 7, Batch 2 — Customers, RFM, Products, Segment Builder, Pagination & TypeScript Contracts (Tasks 7.5–7.8)

**Status:** Verified Complete (`backend/app/`, `frontend/src/types/api.ts`, `tests/test_phase7_api_batch2.py`)  
**Scope Covered:** Original Master Roadmap Tasks **7.5**, **7.6**, **7.7**, and **7.8** (extends [Phase 7 Batch 1 API Architecture](./phase7_batch1_api.md))  
**Database Mode:** Strictly read-only DuckDB queries (`read_only=True`) with bound `?` SQL parameters and compile-time allowlisted identifiers

---

## 1. Architecture Additions (Tasks 7.5–7.8)

```
backend/app/
├── codegen.py                      # Deterministic FastAPI OpenAPI -> TypeScript generator (--check parity)
├── main.py                         # Updated CORS (GET, POST, OPTIONS) & sanitized 503/500 error handlers
├── repositories/
│   ├── analytics_repo.py           # Unified AnalyticsRepository + pagination normalization helpers
│   ├── customers_repo.py           # Task 7.5: customer list/detail & Phase 5 RFM summary mixins
│   ├── products_repo.py            # Task 7.6: product catalog/detail & Phase 5 returns/cancellations mixins
│   └── segments_repo.py            # Task 7.7: allowlisted schema discovery & parameterized segment queries
├── routers/
│   ├── customers.py                # GET /api/v1/customers, GET /api/v1/customers/{customer_id}
│   ├── rfm.py                      # GET /api/v1/rfm/summary
│   ├── products.py                 # GET /api/v1/products, /returns/summary, /{stock_code}
│   └── segments.py                 # GET /api/v1/segments/schema, POST /api/v1/segments/query
└── schemas/
    ├── common.py                   # DEFAULT_PAGE_SIZE=50, MAX_PAGE_SIZE=500, PaginationMeta
    ├── customers.py                # CustomerList*, CustomerDetail*, CustomerRfmInfo, RfmSummary*
    ├── products.py                 # ProductList*, ProductDetail*, ProductReturnsSummaryResponse
    └── segments.py                 # SegmentField (19 allowlisted), SegmentOperator, SegmentFilterRule, SegmentQuery*

frontend/src/types/
└── api.ts                          # Auto-generated TypeScript interfaces & route types (npm typecheck + eslint clean)
```

---

## 2. Endpoints, Parameters & Response Contracts

### 2.1 Customer & RFM Endpoints (Task 7.5)

- **Privacy & Definition Alignment:** Strictly non-PII (`customer_id` integer surrogate only; no email, name, phone, or address columns exist or are exposed). Preserves the Phase 4/5 distinction between Lens 2 qualifying buyers (`5,852`) and all identified customer IDs (`5,924`, including `72` cancellation/writeoff-only accounts with nullable `active_span_days` and `rfm = null`).

| Method & Path | Query / Path Parameters | Response Schema & Key Fields |
| :--- | :--- | :--- |
| **`GET /api/v1/customers`** | `qualifying_only` (`bool=true`), `country` (`str`), `rfm_segment` (`str`), `repeat_only` (`bool`), `active_trailing_90d` (`bool`), `min_spend` (`>=0`), `max_spend` (`>=0`), `sort_by` (`qualifying_paid_spend` \| `qualifying_paid_invoice_count` \| `recency_days` \| `identified_net_merchandise_revenue` \| `customer_id`), `sort_order` (`asc` \| `desc`), `page` (`>=1`), `page_size` (`1..500`, default `50`) | `CustomerListResponse`: filter echo, `PaginationMeta`, `items: list[CustomerListItem]` (`customer_id`, `is_lens2_qualifying_customer`, `primary_qualifying_country`, `cohort_month`, `first_qualifying_date`, `last_qualifying_date`, `recency_days`, invoice/line/unit counts, spend/AOV/cancellations/net revenue, nullable `active_span_days`, repeat & trailing-90d flags, optional RFM scores & `rfm_segment`) |
| **`GET /api/v1/customers/{customer_id}`** | Path: `customer_id` (`int >= 1`) | `CustomerDetailResponse`: non-PII lifetime KPIs, date bounds, invoice/timestamp/day repeat indicators, operational line counts, nullable `active_span_days`, plus nested `rfm: CustomerRfmInfo \| null`; returns `404` when absent |
| **`GET /api/v1/rfm/summary`** | None | `RfmSummaryResponse`: `qualifying_customer_count`, `excluded_non_qualifying_identified_count`, `total_qualifying_orders`, `total_qualifying_spend`, `segment_count`, and deterministic `segments: list[RfmSegmentSummaryItem]` directly from `marts.mart_rfm_segment_summary` |

---

### 2.2 Product & Returns / Cancellations Endpoints (Task 7.6)

- **Merchandise vs Operational Isolation:** Uses `core.dim_product` (`is_confirmed_merchandise`, `stock_code_category`) and `core.fact_invoice_lines` (`is_lens1_commercial`, `disposition_class = 'cancellation_C_merchandise'`, `is_inventory_writeoff`). Static `/api/v1/products/returns/summary` is registered before `/api/v1/products/{stock_code}` so path routing never collides.
- **Returns Caveat Preservation:** Exposes C-cancellation exposure and unlinked credit-note caveats (`terminology_note`) without mislabeling unlinked `C*` rows as matched physical item returns; reuses `compute_product_performance_and_cancellation()` directly for `returns/summary`.

| Method & Path | Query / Path Parameters | Response Schema & Key Fields |
| :--- | :--- | :--- |
| **`GET /api/v1/products`** | `merchandise_only` (`bool=true`), `search` (`str`), `start_date`, `end_date` (`YYYY-MM-DD`, validated `start_date <= end_date`), `min_paid_lines` (`>=0`), `min_gms` (`>=0`), `negative_net_only` (`bool=false`), `sort_by` (`gms` \| `net_revenue` \| `cancel_value` \| `cancel_to_gross_ratio` \| `paid_units` \| `paid_lines` \| `stock_code`), `sort_order`, `page`, `page_size` | `ProductListResponse`: filter echo, `PaginationMeta`, `items: list[ProductListItem]` (`stock_code`, `stock_code_category`, `is_confirmed_merchandise`, `description`, `paid_lines`, `paid_orders`, `paid_units`, `gms`, `cancel_lines`, `cancel_invoices`, `cancel_units`, `cancel_value`, `net_revenue`, `cancel_to_gross_ratio`, `unidentified_gms_share`, `writeoff_lines`) |
| **`GET /api/v1/products/returns/summary`** | `min_lines` (`1..10000`, default `20`), `min_gms` (`>=0`, default `1000.0`), `include_partial_monthly` (`bool=true`) | `ProductReturnsSummaryResponse`: global & merchandise SKU totals, `volume_filter_min_lines`, `volume_filter_min_gms`, `volume_filtered_sku_count`, `negative_net_merchandise_skus`, `category_reconciliation: list[SkuCategoryAuditItem]`, `monthly_return_trend: list[ReturnTrendMonthlyPoint]` |
| **`GET /api/v1/products/{stock_code}`** | Path: `stock_code` (`^[A-Za-z0-9_.-/]+$`, length `1..32`) | `ProductDetailResponse`: canonical code/category, `description_variant_count`, `raw_code_variants`, lifetime commercial/cancellation/writeoff KPIs, `gms_share`, `terminology_note`, and `monthly_series: list[ProductMonthlyPoint]`; case-insensitive match returning `404` when absent |

---

### 2.3 Validated Customer Segment-Builder Endpoints (Task 7.7)

| Method & Path | Request / Parameters | Behavior & Security Controls |
| :--- | :--- | :--- |
| **`GET /api/v1/segments/schema`** | None | `SegmentBuilderSchemaResponse`: exposes `max_filters=15`, `max_in_list_items=50`, `max_page_size=500`, and `fields` (`19` allowlisted `SegmentFieldSpec` descriptors with `value_type` and `allowed_operators`) |
| **`POST /api/v1/segments/query`** | `SegmentQueryRequest`: `combinator` (`and` \| `or`), `filters` (`0..15` rules), `sort_by`, `sort_order`, `page`, `page_size` | `SegmentQueryResponse`: evaluates matched Lens 2 RFM customer cohort, returns `SegmentSummaryMetrics`, top `10` `top_countries: list[SegmentCountryBreakdownItem]`, `PaginationMeta`, and paginated `items: list[CustomerListItem]` |

**Strict Validation & SQL Injection Prevention:**
- **Allowlisted Fields Only (`19` total):**
  - *Numeric (`eq`, `neq`, `gt`, `gte`, `lt`, `lte`, `in`, `not_in`):* `recency_days`, `frequency_orders`, `monetary_spend`, `customer_qualifying_aov`, `merchandise_cancellation_value`, `identified_net_merchandise_revenue`, `active_span_days`, `r_score`, `f_score`, `m_score`, `rfm_score_sum` (rejects booleans, non-finite floats, and strings).
  - *String (`eq`, `neq`, `in`, `not_in`):* `primary_qualifying_country`, `rfm_segment`, `rfm_code`.
  - *Date (`eq`, `neq`, `gt`, `gte`, `lt`, `lte`, strictly `YYYY-MM-DD`):* `cohort_month`, `first_qualifying_date`, `last_qualifying_date`.
  - *Boolean (`eq`, `neq`):* `is_repeat_customer_invoice`, `is_active_trailing_90d_at_cutoff`.
- **Complexity Limits:** Max `15` filter rules per query (`MAX_SEGMENT_FILTERS`), non-empty `in`/`not_in` lists capped at `50` items (`MAX_IN_LIST_ITEMS`), `page_size` capped at `500`, and `page_size` / offset bounded by `settings.default_max_query_rows`.
- **SQL Compilation:** Field names map strictly through a server-side lookup dict (`_SEGMENT_FIELD_SQL`) to fixed `k.*` / `r.*` SQL column references, and every scalar or `in`/`not_in` list item is passed exclusively as DuckDB `?` bound parameters. Unknown fields (including `customer_id`) or mismatched operator/value combinations fail fast with HTTP `422`.

---

## 3. Pagination, Error Sanitization & TypeScript Contracts (Task 7.8)

### 3.1 Consistent Pagination (`PaginationMeta`)
All paginated collection endpoints (`/api/v1/customers`, `/api/v1/products`, `/api/v1/segments/query`) share `PaginationMeta`:
- `page` (`1`-based), `page_size` (`default=50`, `max=500`, clipped at `default_max_query_rows`), `total_items`, `total_pages`, `has_next`, `has_previous`.

### 3.2 Sanitized Error Responses
In [`backend/app/main.py`](../../backend/app/main.py), exception handlers for `DatabaseUnavailableError` (`503`), `MartDataNotReadyError` (`503`), `RepositoryError` (`500`), and catch-all `Exception` (`500`) log diagnostics server-side while returning fixed generic `ErrorResponse` payloads (`detail`, `error_code`, `status_code`) so internal filesystem paths, SQL fragments, and Python tracebacks never leak to API consumers. `ResourceNotFoundError` (`404`) and `InvalidQueryRangeError` (`422`) emit safe domain messages.

### 3.3 Reproducible TypeScript API Contracts
- **Generator:** [`backend/app/codegen.py`](../../backend/app/codegen.py) inspects the live FastAPI `create_app().openapi()` JSON Schema (no running server required) and deterministically writes [`frontend/src/types/api.ts`](../../frontend/src/types/api.ts).
- **Commands (run from repo root):**
  ```powershell
  .\.venv\Scripts\python.exe -m backend.app.codegen          # Regenerate frontend/src/types/api.ts
  .\.venv\Scripts\python.exe -m backend.app.codegen --check  # Verify parity (exits non-zero on drift)
  ```
- Verified clean via `npm run typecheck` (`tsc -b --noEmit`) and `npm run lint` (`eslint .`) inside `frontend/`.

---

## 4. Verification Summary

- [`tests/test_phase7_api_batch2.py`](../../tests/test_phase7_api_batch2.py) verifies:
  1. Customer directory filtering, sorting, non-PII schema, Lens 2 vs non-qualifying account handling (`active_span_days: null`), `404`/`422` errors, and RFM summary parity.
  2. Product catalog merchandise/operational separation, escaped SQL `LIKE` wildcard search (`_` / `%`), inclusive date filtering, cancellation-only SKU handling (`cancel_to_gross_ratio: null`), pagination/ordering, `writeoff_lines` attribution (`is_inventory_writeoff`), case-insensitive `stock_code` detail with chronological series, `404`/`422`, and `returns/summary` partial-month toggle.
  3. Segment-builder schema discovery, valid empty/`AND`/`OR`/`IN`/`NOT IN`/date/boolean/numeric queries, segment pagination & stable sorting, NULL-safe `active_span_days` mapping, `422` rejection of non-allowlisted fields/sort options, invalid operator/type pairs, complexity cap (`16` filters), empty/oversized `in` lists (`51` items), and SQL-injection payloads.
  4. Pagination consistency (`PaginationMeta`), CORS preflight (`POST`), sanitized `503`/`500` responses hiding file paths & SQL text, and exact OpenAPI <-> `frontend/src/types/api.ts` codegen parity.
- **Known Limitations:** Segment-builder queries operate exclusively over Lens 2 qualifying buyers (`marts.mart_rfm_customer_segments`), and product cancellation figures reflect unlinked `C*` invoice exposure rather than matched item-level returns.
