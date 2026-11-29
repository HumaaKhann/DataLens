/** Typed HTTP client connecting the React workbench to all Phase 7 FastAPI endpoints. */

import { APP_CONFIG } from "../config/env";
import type {
  CohortDetailResponse,
  CohortRetentionResponse,
  CustomerDetailResponse,
  CustomerListResponse,
  ErrorResponse,
  HealthResponse,
  MonthlyRetentionResponse,
  OverviewResponse,
  ProductDetailResponse,
  ProductListResponse,
  ProductReturnsSummaryResponse,
  RevenueSeasonalityResponse,
  RevenueTimeseriesResponse,
  RfmSummaryResponse,
  SegmentBuilderSchemaResponse,
  SegmentQueryRequest,
  SegmentQueryResponse,
} from "../types/api";

export class ApiClientError extends Error {
  readonly statusCode: number;
  readonly errorCode: string;

  constructor(message: string, { statusCode = 0, errorCode = "network_error" } = {}) {
    super(message);
    this.name = "ApiClientError";
    this.statusCode = statusCode;
    this.errorCode = errorCode;
  }
}

export interface RequestOptions {
  readonly signal?: AbortSignal;
  readonly baseUrl?: string;
}

export interface RevenueTimeseriesParams {
  readonly granularity?: "monthly" | "daily";
  readonly start_date?: string;
  readonly end_date?: string;
  readonly include_partial?: boolean;
  readonly active_trading_days_only?: boolean;
}

export interface CohortRetentionParams {
  readonly cohort_start?: string;
  readonly cohort_end?: string;
  readonly max_period_index?: number;
  readonly include_partial?: boolean;
  readonly exclude_left_censored_2009_12?: boolean;
}

export interface MonthlyRetentionParams {
  readonly start_date?: string;
  readonly end_date?: string;
  readonly include_partial?: boolean;
}

export type CustomerSortField =
  | "qualifying_paid_spend"
  | "qualifying_paid_invoice_count"
  | "recency_days"
  | "identified_net_merchandise_revenue"
  | "customer_id";

export interface CustomerListParams {
  readonly qualifying_only?: boolean;
  readonly country?: string;
  readonly rfm_segment?: string;
  readonly repeat_only?: boolean;
  readonly active_trailing_90d?: boolean;
  readonly min_spend?: number;
  readonly max_spend?: number;
  readonly sort_by?: CustomerSortField;
  readonly sort_order?: "asc" | "desc";
  readonly page?: number;
  readonly page_size?: number;
}

export type ProductSortField =
  | "gms"
  | "net_revenue"
  | "cancel_value"
  | "cancel_to_gross_ratio"
  | "paid_units"
  | "paid_lines"
  | "stock_code";

export interface ProductListParams {
  readonly merchandise_only?: boolean;
  readonly search?: string;
  readonly start_date?: string;
  readonly end_date?: string;
  readonly min_paid_lines?: number;
  readonly min_gms?: number;
  readonly negative_net_only?: boolean;
  readonly sort_by?: ProductSortField;
  readonly sort_order?: "asc" | "desc";
  readonly page?: number;
  readonly page_size?: number;
}

export interface ProductReturnsSummaryParams {
  readonly min_lines?: number;
  readonly min_gms?: number;
  readonly include_partial_monthly?: boolean;
}

function buildQueryString(
  params: Record<string, string | number | boolean | undefined | null>,
): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") {
      search.set(key, String(value));
    }
  }
  const encoded = search.toString();
  return encoded ? `?${encoded}` : "";
}

function isErrorEnvelope(payload: unknown): payload is ErrorResponse {
  if (!payload || typeof payload !== "object") {
    return false;
  }
  const candidate = payload as Record<string, unknown>;
  return (
    typeof candidate.detail === "string" &&
    typeof candidate.error_code === "string" &&
    typeof candidate.status_code === "number"
  );
}

interface InternalRequestInit extends RequestOptions {
  readonly method?: "GET" | "POST";
  readonly body?: unknown;
}

async function requestJson<T>(path: string, options: InternalRequestInit = {}): Promise<T> {
  const baseUrl = options.baseUrl ?? APP_CONFIG.apiBaseUrl;
  const url = `${baseUrl}${path}`;
  const method = options.method ?? "GET";

  let response: Response;
  try {
    response = await fetch(url, {
      method,
      headers: {
        Accept: "application/json",
        ...(options.body !== undefined ? { "Content-Type": "application/json" } : {}),
      },
      body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
      signal: options.signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    throw new ApiClientError(
      "Unable to reach the DataLens API server. Verify the FastAPI backend is running.",
      { statusCode: 0, errorCode: "network_error" },
    );
  }

  let parsedBody: unknown;
  try {
    parsedBody = await response.json();
  } catch {
    parsedBody = null;
  }

  if (!response.ok) {
    if (isErrorEnvelope(parsedBody)) {
      throw new ApiClientError(parsedBody.detail, {
        statusCode: parsedBody.status_code,
        errorCode: parsedBody.error_code,
      });
    }
    if (response.status === 422) {
      throw new ApiClientError("One or more query filters failed server validation.", {
        statusCode: 422,
        errorCode: "validation_error",
      });
    }
    throw new ApiClientError(`API request failed with HTTP ${response.status}.`, {
      statusCode: response.status,
      errorCode: "http_error",
    });
  }

  return parsedBody as T;
}

export function fetchHealth(options?: RequestOptions): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/health", options);
}

export function fetchOverview(options?: RequestOptions): Promise<OverviewResponse> {
  return requestJson<OverviewResponse>(`${APP_CONFIG.apiPrefix}/overview`, options);
}

export function fetchRevenueTimeseries(
  params: RevenueTimeseriesParams = {},
  options?: RequestOptions,
): Promise<RevenueTimeseriesResponse> {
  const qs = buildQueryString({
    granularity: params.granularity,
    start_date: params.start_date,
    end_date: params.end_date,
    include_partial: params.include_partial,
    active_trading_days_only:
      params.granularity === "daily" ? params.active_trading_days_only : undefined,
  });
  return requestJson<RevenueTimeseriesResponse>(
    `${APP_CONFIG.apiPrefix}/revenue/timeseries${qs}`,
    options,
  );
}

export function fetchRevenueSeasonality(
  options?: RequestOptions,
): Promise<RevenueSeasonalityResponse> {
  return requestJson<RevenueSeasonalityResponse>(
    `${APP_CONFIG.apiPrefix}/revenue/seasonality`,
    options,
  );
}

export function fetchCohortRetention(
  params: CohortRetentionParams = {},
  options?: RequestOptions,
): Promise<CohortRetentionResponse> {
  const qs = buildQueryString({
    cohort_start: params.cohort_start,
    cohort_end: params.cohort_end,
    max_period_index: params.max_period_index,
    include_partial: params.include_partial,
    exclude_left_censored_2009_12: params.exclude_left_censored_2009_12,
  });
  return requestJson<CohortRetentionResponse>(
    `${APP_CONFIG.apiPrefix}/cohorts/retention${qs}`,
    options,
  );
}

export function fetchMonthlyRetention(
  params: MonthlyRetentionParams = {},
  options?: RequestOptions,
): Promise<MonthlyRetentionResponse> {
  const qs = buildQueryString({
    start_date: params.start_date,
    end_date: params.end_date,
    include_partial: params.include_partial,
  });
  return requestJson<MonthlyRetentionResponse>(
    `${APP_CONFIG.apiPrefix}/cohorts/monthly-retention${qs}`,
    options,
  );
}

export function fetchCohortDetail(
  cohortYearMonth: string,
  { includePartial = false }: { includePartial?: boolean } = {},
  options?: RequestOptions,
): Promise<CohortDetailResponse> {
  const safeCohort = encodeURIComponent(cohortYearMonth);
  const qs = buildQueryString({ include_partial: includePartial });
  return requestJson<CohortDetailResponse>(
    `${APP_CONFIG.apiPrefix}/cohorts/${safeCohort}${qs}`,
    options,
  );
}

export function fetchCustomers(
  params: CustomerListParams = {},
  options?: RequestOptions,
): Promise<CustomerListResponse> {
  const qs = buildQueryString({
    qualifying_only: params.qualifying_only,
    country: params.country,
    rfm_segment: params.rfm_segment,
    repeat_only: params.repeat_only,
    active_trailing_90d: params.active_trailing_90d,
    min_spend: params.min_spend,
    max_spend: params.max_spend,
    sort_by: params.sort_by,
    sort_order: params.sort_order,
    page: params.page,
    page_size: params.page_size,
  });
  return requestJson<CustomerListResponse>(`${APP_CONFIG.apiPrefix}/customers${qs}`, options);
}

export function fetchCustomerDetail(
  customerId: number,
  options?: RequestOptions,
): Promise<CustomerDetailResponse> {
  return requestJson<CustomerDetailResponse>(
    `${APP_CONFIG.apiPrefix}/customers/${encodeURIComponent(String(customerId))}`,
    options,
  );
}

export function fetchRfmSummary(options?: RequestOptions): Promise<RfmSummaryResponse> {
  return requestJson<RfmSummaryResponse>(`${APP_CONFIG.apiPrefix}/rfm/summary`, options);
}

export function fetchProducts(
  params: ProductListParams = {},
  options?: RequestOptions,
): Promise<ProductListResponse> {
  const qs = buildQueryString({
    merchandise_only: params.merchandise_only,
    search: params.search,
    start_date: params.start_date,
    end_date: params.end_date,
    min_paid_lines: params.min_paid_lines,
    min_gms: params.min_gms,
    negative_net_only: params.negative_net_only,
    sort_by: params.sort_by,
    sort_order: params.sort_order,
    page: params.page,
    page_size: params.page_size,
  });
  return requestJson<ProductListResponse>(`${APP_CONFIG.apiPrefix}/products${qs}`, options);
}

export function fetchProductDetail(
  stockCode: string,
  options?: RequestOptions,
): Promise<ProductDetailResponse> {
  return requestJson<ProductDetailResponse>(
    `${APP_CONFIG.apiPrefix}/products/${encodeURIComponent(stockCode)}`,
    options,
  );
}

export function fetchProductReturnsSummary(
  params: ProductReturnsSummaryParams = {},
  options?: RequestOptions,
): Promise<ProductReturnsSummaryResponse> {
  const qs = buildQueryString({
    min_lines: params.min_lines,
    min_gms: params.min_gms,
    include_partial_monthly: params.include_partial_monthly,
  });
  return requestJson<ProductReturnsSummaryResponse>(
    `${APP_CONFIG.apiPrefix}/products/returns/summary${qs}`,
    options,
  );
}

export function fetchSegmentSchema(
  options?: RequestOptions,
): Promise<SegmentBuilderSchemaResponse> {
  return requestJson<SegmentBuilderSchemaResponse>(
    `${APP_CONFIG.apiPrefix}/segments/schema`,
    options,
  );
}

export function queryCustomerSegment(
  body: SegmentQueryRequest,
  options?: RequestOptions,
): Promise<SegmentQueryResponse> {
  return requestJson<SegmentQueryResponse>(`${APP_CONFIG.apiPrefix}/segments/query`, {
    ...options,
    method: "POST",
    body,
  });
}
