/**
 * AUTO-GENERATED FROM LIVE FASTAPI / PYDANTIC OPENAPI SPECIFICATION.
 * Do not edit manually. Regenerate via:
 *   .\.venv\Scripts\python.exe -m backend.app.codegen
 */

/** Trajectory and metadata for one requested YYYY-MM acquisition cohort. */
export interface CohortDetailResponse {
  summary: CohortSummaryItem;
  include_partial: boolean;
  trajectory: CohortRetentionCell[];
}

/** Aggregate weighted retention across observed cohorts at horizon period_index. */
export interface CohortHorizonSummaryItem {
  period_index: number;
  cohorts_observed: number;
  total_cohort_size: number;
  total_retained_customers: number;
  weighted_retention_rate: number | null;
}

/** Single (cohort_month, period_month) observation from mart_cohort_retention_monthly. */
export interface CohortRetentionCell {
  cohort_month: string;
  cohort_year_month: string;
  period_month: string;
  period_year_month: string;
  period_index: number;
  is_partial_period: boolean;
  cohort_size: number;
  retained_customers: number;
  in_period_repeat_customers: number;
  cohort_period_orders: number;
  cohort_period_lines: number;
  cohort_period_gross_merch_revenue: number;
  cohort_retention_rate: number | null;
  cohort_period_aov: number | null;
}

/** Full dense acquisition cohort retention grid with horizon and cohort summaries. */
export interface CohortRetentionResponse {
  cohort_start: string | null;
  cohort_end: string | null;
  max_period_index: number | null;
  include_partial: boolean;
  exclude_left_censored_2009_12: boolean;
  left_censored_2009_12_disclosed: boolean;
  distinct_cohorts: number;
  total_cells: number;
  returned_cells: number;
  truncated: boolean;
  cohorts: CohortSummaryItem[];
  horizon_summary: CohortHorizonSummaryItem[];
  cells: CohortRetentionCell[];
}

/** Cohort-level baseline metadata and landmark horizon retention rates. */
export interface CohortSummaryItem {
  cohort_year_month: string;
  cohort_month: string;
  cohort_size: number;
  is_left_censored_launch_cohort: boolean;
  max_observed_period_index: number;
  total_gross_merch_revenue: number;
  m1_retention_rate: number | null;
  m3_retention_rate: number | null;
  m6_retention_rate: number | null;
  m12_retention_rate: number | null;
}

/** Non-PII customer lifetime summary plus optional Lens 2 RFM details. */
export interface CustomerDetailResponse {
  customer_id: number;
  is_lens2_qualifying_customer: boolean;
  primary_qualifying_country: string | null;
  is_multi_country_customer: boolean;
  qualifying_paid_multi_country_customer: boolean;
  cohort_month: string | null;
  first_any_transaction_at: string | null;
  last_any_transaction_at: string | null;
  first_qualifying_purchase_at: string | null;
  last_qualifying_purchase_at: string | null;
  first_qualifying_date: string | null;
  last_qualifying_date: string | null;
  as_of_cutoff_date: string;
  qualifying_paid_invoice_count: number;
  qualifying_event_timestamp_count: number;
  qualifying_purchase_day_count: number;
  qualifying_paid_line_count: number;
  qualifying_units_purchased: number;
  qualifying_paid_spend: number;
  customer_qualifying_aov: number | null;
  merchandise_cancellation_line_count: number;
  merchandise_cancellation_invoice_count: number;
  merchandise_cancellation_value: number;
  identified_net_merchandise_revenue: number;
  identified_operational_line_count: number;
  identified_operational_charge_value: number;
  total_deduped_line_count: number;
  cancellation_line_count: number;
  active_span_days: number | null;
  is_repeat_customer_invoice: boolean;
  is_repeat_customer_timestamp: boolean;
  is_repeat_customer_day: boolean;
  is_active_trailing_90d_at_cutoff: boolean;
  rfm?: CustomerRfmInfo | null;
}

/** Non-PII customer-level lifetime & RFM metrics row. */
export interface CustomerListItem {
  customer_id: number;
  is_lens2_qualifying_customer: boolean;
  primary_qualifying_country: string | null;
  cohort_month: string | null;
  first_qualifying_date: string | null;
  last_qualifying_date: string | null;
  recency_days: number | null;
  qualifying_paid_invoice_count: number;
  qualifying_paid_line_count: number;
  qualifying_units_purchased: number;
  qualifying_paid_spend: number;
  customer_qualifying_aov: number | null;
  merchandise_cancellation_invoice_count: number;
  merchandise_cancellation_value: number;
  identified_net_merchandise_revenue: number;
  active_span_days: number | null;
  is_repeat_customer_invoice: boolean;
  is_active_trailing_90d_at_cutoff: boolean;
  rfm_segment?: string | null;
  r_score?: number | null;
  f_score?: number | null;
  m_score?: number | null;
  rfm_score_sum?: number | null;
  rfm_code?: string | null;
}

/** Paginated customer directory with filter summary. */
export interface CustomerListResponse {
  qualifying_only: boolean;
  country: string | null;
  rfm_segment: string | null;
  repeat_only: boolean | null;
  active_trailing_90d: boolean | null;
  min_spend: number | null;
  max_spend: number | null;
  sort_by: string;
  sort_order: string;
  pagination: PaginationMeta;
  items: CustomerListItem[];
}

/** RFM behavioral scoring and segment assignment (present for Lens 2 buyers). */
export interface CustomerRfmInfo {
  recency_days: number;
  frequency_orders: number;
  frequency_timestamps: number;
  monetary_spend: number;
  r_score: number;
  f_score: number;
  m_score: number;
  rfm_score_sum: number;
  rfm_code: string;
  rfm_segment: string;
  monetary_share_of_lens2: number | null;
}

/** Consistent error envelope returned for 4xx/5xx API failures. */
export interface ErrorResponse {
  detail: string;
  error_code: string;
  status_code: number;
}

/** Predictable liveness payload confirming the API process is running. */
export interface HealthResponse {
  status: "ok";
  service: string;
  version: string;
  environment: string;
}

/** Monthly active, new, returning, MoM-retained, and trailing-90d active metrics. */
export interface MonthlyRetentionPoint {
  period_month: string;
  year_month: string;
  is_partial_period: boolean;
  active_qualifying_customers: number;
  new_qualifying_customers: number;
  returning_qualifying_customers: number;
  in_period_repeat_customers: number;
  mom_retained_customers: number | null;
  trailing_90d_active_customers: number;
  mom_retention_rate: number | null;
  returning_customer_share: number | null;
  in_period_repeat_customer_share: number | null;
}

/** Monthly customer retention and rolling 90-day active series. */
export interface MonthlyRetentionResponse {
  start_date: string | null;
  end_date: string | null;
  include_partial: boolean;
  total_months: number;
  items: MonthlyRetentionPoint[];
}

/** Executive commercial overview sourced directly from Phase 4 marts. */
export interface OverviewResponse {
  summary_scope: string;
  min_calendar_date: string;
  max_calendar_date: string;
  max_invoice_timestamp: string;
  calendar_day_count: number;
  active_trading_day_count: number;
  partial_final_day_disclosed: boolean;
  latest_mart_refresh_run_id: string | null;
  latest_mart_refresh_at_utc: string | null;
  deduped_fact_lines: number;
  commercial_line_count: number;
  qualifying_line_count: number;
  unidentified_commercial_line_count: number;
  nominal_price_line_count: number;
  commercial_order_count: number;
  qualifying_order_count: number;
  unidentified_commercial_order_count: number;
  merchandise_cancellation_invoice_count: number;
  total_cancellation_invoice_count: number;
  identified_customer_count: number;
  qualifying_customer_count: number;
  repeat_qualifying_customers: number;
  single_order_qualifying_customers: number;
  trailing_90d_active_customers_at_cutoff: number;
  gross_merchandise_sales: number;
  identified_gross_merchandise_sales: number;
  unidentified_gross_merchandise_sales: number;
  merchandise_cancellation_value: number;
  identified_merchandise_cancellation_value: number;
  net_merchandise_revenue: number;
  identified_net_merchandise_revenue: number;
  operational_charge_value: number;
  operational_cancellation_value: number;
  positive_cancel_exception_value: number;
  excluded_bad_debt_value: number;
  excluded_test_value: number;
  total_fact_line_value: number;
  merchandise_cancellation_rate: number | null;
  identified_merchandise_cancellation_rate: number | null;
  lens1_merchandise_aov: number | null;
  lens2_qualifying_aov: number | null;
  lifetime_repeat_purchase_rate: number | null;
  repeat_order_share: number | null;
  unidentified_commercial_line_share: number | null;
  unidentified_commercial_value_share: number | null;
}

/** Uniform pagination metadata shared across paginated list and query endpoints. */
export interface PaginationMeta {
  page: number;
  page_size: number;
  total_items: number;
  total_pages: number;
  has_next: boolean;
  has_previous: boolean;
}

/** Detailed SKU classification, lifetime performance, and monthly trend. */
export interface ProductDetailResponse {
  stock_code: string;
  stock_code_category: string;
  is_confirmed_merchandise: boolean;
  description: string | null;
  operational_description: string | null;
  description_variant_count: number;
  raw_code_variants: number;
  paid_lines: number;
  paid_orders: number;
  paid_units: number;
  gms: number;
  gms_share: number | null;
  cancel_lines: number;
  cancel_invoices: number;
  cancel_units: number;
  cancel_value: number;
  net_revenue: number;
  cancel_to_gross_ratio: number | null;
  unidentified_gms_share: number | null;
  writeoff_lines: number;
  first_seen_date: string | null;
  last_seen_date: string | null;
  terminology_note: string;
  monthly_series: ProductMonthlyPoint[];
}

/** SKU-level commercial sales and C-cancellation exposure metrics. */
export interface ProductListItem {
  stock_code: string;
  stock_code_category: string;
  is_confirmed_merchandise: boolean;
  description: string | null;
  paid_lines: number;
  paid_orders: number;
  paid_units: number;
  gms: number;
  cancel_lines: number;
  cancel_invoices: number;
  cancel_units: number;
  cancel_value: number;
  net_revenue: number;
  cancel_to_gross_ratio: number | null;
  unidentified_gms_share: number | null;
  writeoff_lines: number;
}

/** Paginated SKU catalog metrics filtered cleanly by category, date & thresholds. */
export interface ProductListResponse {
  merchandise_only: boolean;
  search: string | null;
  start_date: string | null;
  end_date: string | null;
  min_paid_lines: number;
  min_gms: number | null;
  negative_net_only: boolean;
  sort_by: string;
  sort_order: string;
  pagination: PaginationMeta;
  items: ProductListItem[];
}

/** Monthly commercial & cancellation trajectory for a single StockCode. */
export interface ProductMonthlyPoint {
  period_month: string;
  year_month: string;
  paid_lines: number;
  paid_orders: number;
  paid_units: number;
  gms: number;
  cancel_lines: number;
  cancel_invoices: number;
  cancel_value: number;
  net_revenue: number;
}

/** Consolidated Phase 5 Task 5.6 SKU performance & cancellation-exposure report. */
export interface ProductReturnsSummaryResponse {
  total_canonical_skus: number;
  confirmed_merchandise_skus: number;
  paid_confirmed_merchandise_skus: number;
  cancel_or_zero_only_merchandise_skus: number;
  cancellation_exposed_merchandise_skus: number;
  negative_net_merchandise_skus: number;
  non_merchandise_canonical_skus: number;
  merchandise_gms: number;
  merchandise_cancel_value: number;
  merchandise_net_revenue: number;
  merchandise_cancel_to_gross_ratio: number | null;
  top2_wholesale_cancel_value: number;
  top2_wholesale_cancel_share: number | null;
  cancel_value_excl_top2: number;
  cancel_ratio_excl_top2: number | null;
  sku_gms_gini: number | null;
  sku_unit_gini: number | null;
  top_10_sku_gms_share: number | null;
  volume_filter_min_lines: number;
  volume_filter_min_gms: number;
  volume_filtered_sku_count: number;
  terminology_limitation_note: string;
  category_reconciliation: SkuCategoryAuditItem[];
  top_revenue_skus: ProductListItem[];
  top_cancellation_skus: ProductListItem[];
  top_volume_filtered_cancel_ratio_skus: ProductListItem[];
  monthly_return_trend: ReturnTrendMonthlyPoint[];
}

/** Operational readiness payload verifying read-only DuckDB & mart availability. */
export interface ReadyResponse {
  status: "ready";
  service: string;
  version: string;
  environment: string;
  duckdb_mode: "read_only";
  latest_mart_refresh_run_id: string | null;
  latest_mart_refresh_started_at_utc: string | null;
}

/** Monthly Lens 1 merchandise cancellation value & rate series. */
export interface ReturnTrendMonthlyPoint {
  period_month: string;
  year_month: string;
  is_partial_period: boolean;
  gross_merchandise_sales: number;
  merchandise_cancellation_value: number;
  net_merchandise_revenue: number;
  merchandise_cancellation_rate: number | null;
  merchandise_cancellation_invoice_count: number;
}

/** Full-month YoY and weekday seasonality summary anchored to Phase 5 Task 5.2. */
export interface RevenueSeasonalityResponse {
  full_months_count: number;
  partial_months_count: number;
  jan_nov_2010_gms: number;
  jan_nov_2011_gms: number;
  jan_nov_yoy_gms_change: number;
  jan_nov_yoy_gms_pct: number | null;
  jan_nov_2010_orders: number;
  jan_nov_2011_orders: number;
  q4_sep_nov_2010_gms: number;
  q4_sep_nov_2011_gms: number;
  peak_month: string | null;
  peak_month_gms: number | null;
  trough_full_month: string | null;
  trough_full_month_gms: number | null;
  weekday_breakdown: WeekdayRevenueMetric[];
}

/** Single monthly or daily commercial KPI point from Phase 4 marts. */
export interface RevenueTimeseriesPoint {
  period_date: string;
  year_month: string;
  is_partial_period: boolean;
  commercial_line_count: number;
  qualifying_line_count: number;
  commercial_order_count: number;
  qualifying_order_count: number;
  unidentified_commercial_order_count: number;
  merchandise_cancellation_invoice_count: number;
  active_qualifying_customers: number;
  gross_merchandise_sales: number;
  identified_gross_merchandise_sales: number;
  unidentified_gross_merchandise_sales: number;
  merchandise_cancellation_value: number;
  net_merchandise_revenue: number;
  merchandise_cancellation_rate: number | null;
  lens1_merchandise_aov: number | null;
  lens2_qualifying_aov: number | null;
  unidentified_commercial_line_share: number | null;
  day_of_week?: number | null;
  day_name?: string | null;
  has_commercial_transactions?: boolean | null;
  closure_reason?: string | null;
  mom_retention_rate?: number | null;
  trailing_90d_active_customers?: number | null;
}

/** Filtered monthly or daily revenue response. */
export interface RevenueTimeseriesResponse {
  granularity: "monthly" | "daily";
  start_date: string | null;
  end_date: string | null;
  include_partial: boolean;
  active_trading_days_only: boolean;
  total_points: number;
  partial_points_included: number;
  totals: RevenueTotalsSummary;
  items: RevenueTimeseriesPoint[];
}

/** Additive period totals reconciled across returned timeseries observations. */
export interface RevenueTotalsSummary {
  total_commercial_orders: number;
  total_qualifying_orders: number;
  total_unidentified_orders: number;
  total_gross_merchandise_sales: number;
  total_identified_gross_merchandise_sales: number;
  total_unidentified_gross_merchandise_sales: number;
  total_merchandise_cancellation_value: number;
  total_net_merchandise_revenue: number;
  period_cancellation_rate: number | null;
  period_lens1_aov: number | null;
  period_lens2_aov: number | null;
}

/** Single behavioral segment summary from mart_rfm_segment_summary. */
export interface RfmSegmentSummaryItem {
  rfm_segment: string;
  customer_count: number;
  customer_share: number | null;
  total_qualifying_orders: number;
  order_share: number | null;
  total_monetary_spend: number;
  spend_share: number | null;
  min_recency_days: number;
  avg_recency_days: number | null;
  median_recency_days: number | null;
  max_recency_days: number;
  min_frequency_orders: number;
  avg_frequency_orders: number | null;
  median_frequency_orders: number | null;
  max_frequency_orders: number;
  min_monetary_spend: number;
  avg_monetary_spend: number | null;
  median_monetary_spend: number | null;
  max_monetary_spend: number;
  trailing_90d_active_customers: number;
  single_order_customers: number;
}

/** Complete Phase 5 Task 5.4 RFM segment breakdown over Lens 2 buyers. */
export interface RfmSummaryResponse {
  qualifying_customer_count: number;
  excluded_non_qualifying_identified_count: number;
  total_qualifying_orders: number;
  total_qualifying_spend: number;
  segment_count: number;
  segments: RfmSegmentSummaryItem[];
}

/** Discovery schema listing allowlisted fields, operators & filter limits. */
export interface SegmentBuilderSchemaResponse {
  max_filters: number;
  max_in_list_items: number;
  max_page_size: number;
  fields: SegmentFieldSpec[];
}

/** Top country breakdown within the matched customer segment. */
export interface SegmentCountryBreakdownItem {
  country: string;
  customer_count: number;
  total_spend: number;
}

/** Client discovery metadata for one allowlisted segment-builder field. */
export interface SegmentFieldSpec {
  field: "recency_days" | "frequency_orders" | "monetary_spend" | "customer_qualifying_aov" | "merchandise_cancellation_value" | "identified_net_merchandise_revenue" | "active_span_days" | "r_score" | "f_score" | "m_score" | "rfm_score_sum" | "primary_qualifying_country" | "rfm_segment" | "rfm_code" | "cohort_month" | "first_qualifying_date" | "last_qualifying_date" | "is_repeat_customer_invoice" | "is_active_trailing_90d_at_cutoff";
  value_type: "number" | "string" | "date" | "boolean";
  allowed_operators: ("eq" | "neq" | "gt" | "gte" | "lt" | "lte" | "in" | "not_in")[];
}

/** Single validated predicate mapping strictly to allowlisted fields and operators. */
export interface SegmentFilterRule {
  field: "recency_days" | "frequency_orders" | "monetary_spend" | "customer_qualifying_aov" | "merchandise_cancellation_value" | "identified_net_merchandise_revenue" | "active_span_days" | "r_score" | "f_score" | "m_score" | "rfm_score_sum" | "primary_qualifying_country" | "rfm_segment" | "rfm_code" | "cohort_month" | "first_qualifying_date" | "last_qualifying_date" | "is_repeat_customer_invoice" | "is_active_trailing_90d_at_cutoff";
  operator: "eq" | "neq" | "gt" | "gte" | "lt" | "lte" | "in" | "not_in";
  value: boolean | number | string | (number | string)[];
}

/** Validated segment-builder request executed over Lens 2 RFM customer records. */
export interface SegmentQueryRequest {
  combinator?: "and" | "or";
  filters?: SegmentFilterRule[];
  sort_by?: "monetary_spend" | "frequency_orders" | "recency_days" | "identified_net_merchandise_revenue" | "rfm_score_sum" | "customer_id";
  sort_order?: "asc" | "desc";
  page?: number;
  page_size?: number;
}

/** Segment-builder aggregate summary, top country split & paginated matching customers. */
export interface SegmentQueryResponse {
  combinator: "and" | "or";
  filters: SegmentFilterRule[];
  sort_by: string;
  sort_order: string;
  summary: SegmentSummaryMetrics;
  top_countries: SegmentCountryBreakdownItem[];
  pagination: PaginationMeta;
  items: CustomerListItem[];
}

/** Aggregate KPI summary across all customers matching the validated segment definition. */
export interface SegmentSummaryMetrics {
  total_customers: number;
  customer_share_of_qualifying: number | null;
  total_orders: number;
  total_spend: number;
  spend_share_of_qualifying: number | null;
  total_net_revenue: number;
  avg_recency_days: number | null;
  median_recency_days: number | null;
  avg_frequency_orders: number | null;
  avg_monetary_spend: number | null;
  trailing_90d_active_count: number;
  repeat_customer_count: number;
}

/** StockCode taxonomy category reconciliation isolating merchandise from non-merch. */
export interface SkuCategoryAuditItem {
  stock_code_category: string;
  sku_count: number;
  merch_paid_lines: number;
  merch_gms: number;
  merch_cancel_lines: number;
  merch_cancel_val: number;
  oper_paid_lines: number;
  oper_paid_val: number;
  oper_cancel_lines: number;
  oper_cancel_val: number;
  zero_price_writeoff_lines: number;
  bad_debt_lines: number;
  test_lines: number;
}

/** Average open-day commercial performance by weekday across full months. */
export interface WeekdayRevenueMetric {
  day_of_week: number;
  day_name: string;
  calendar_days: number;
  active_days: number;
  gross_merchandise_sales: number;
  avg_gms_per_open_day: number | null;
  commercial_order_count: number;
}

export const API_ENDPOINTS = {
  "/api/v1/cohorts/monthly-retention": "/api/v1/cohorts/monthly-retention",
  "/api/v1/cohorts/retention": "/api/v1/cohorts/retention",
  "/api/v1/cohorts/{cohort_year_month}": "/api/v1/cohorts/{cohort_year_month}",
  "/api/v1/customers": "/api/v1/customers",
  "/api/v1/customers/{customer_id}": "/api/v1/customers/{customer_id}",
  "/api/v1/overview": "/api/v1/overview",
  "/api/v1/products": "/api/v1/products",
  "/api/v1/products/returns/summary": "/api/v1/products/returns/summary",
  "/api/v1/products/{stock_code}": "/api/v1/products/{stock_code}",
  "/api/v1/revenue/seasonality": "/api/v1/revenue/seasonality",
  "/api/v1/revenue/timeseries": "/api/v1/revenue/timeseries",
  "/api/v1/rfm/summary": "/api/v1/rfm/summary",
  "/api/v1/segments/query": "/api/v1/segments/query",
  "/api/v1/segments/schema": "/api/v1/segments/schema",
  "/health": "/health",
  "/health/ready": "/health/ready",
} as const;
