/** Typed HTTP client connecting the React workbench to Phase 7 FastAPI endpoints. */

import { APP_CONFIG } from "../config/env";
import type {
  CohortDetailResponse,
  CohortRetentionResponse,
  ErrorResponse,
  HealthResponse,
  MonthlyRetentionResponse,
  OverviewResponse,
  RevenueSeasonalityResponse,
  RevenueTimeseriesResponse,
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

async function requestJson<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const baseUrl = options.baseUrl ?? APP_CONFIG.apiBaseUrl;
  const url = `${baseUrl}${path}`;

  let response: Response;
  try {
    response = await fetch(url, {
      method: "GET",
      headers: { Accept: "application/json" },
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
