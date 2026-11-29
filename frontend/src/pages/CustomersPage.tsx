/** Task 8.6 Customer Intelligence, RFM Segment Breakdown & Non-PII Customer Detail view. */

import { useEffect, useRef, useState } from "react";

import { SvgBarChart, type BarDatum } from "../components/charts/SvgBarChart";
import { ChartCard } from "../components/ui/ChartCard";
import { DataTable, type TableColumn } from "../components/ui/DataTable";
import { FilterBar } from "../components/ui/FilterBar";
import { KpiCard } from "../components/ui/KpiCard";
import { PageHeader } from "../components/ui/PageHeader";
import { PaginationBar } from "../components/ui/PaginationBar";
import { EmptyState, ErrorState, LoadingState, NoticeBanner } from "../components/ui/StateBanner";
import { useApiQuery } from "../hooks/useApiQuery";
import type { NavQueryParams } from "../hooks/useAppRoute";
import {
  fetchCustomerDetail,
  fetchCustomers,
  fetchRfmSummary,
  type CustomerSortField,
} from "../services/apiClient";
import type {
  CustomerDetailResponse,
  CustomerListItem,
  CustomerListResponse,
  RfmSegmentSummaryItem,
  RfmSummaryResponse,
} from "../types/api";
import type { AppRoute } from "../types/navigation";
import {
  formatCompactGbp,
  formatGbp,
  formatInteger,
  formatIsoDate,
  formatPercent,
} from "../utils/format";
import {
  buildSearchString,
  readSearchParamBool,
  readSearchParamPositiveInt,
  readSearchParamString,
  readSearchParamTriState,
} from "../utils/urlState";
import { resolvePagedListViewPhase } from "../utils/viewState";

interface CustomersPageProps {
  readonly search: string;
  readonly onSyncSearch: (nextSearch: string, mode?: "replace" | "push") => void;
  readonly onNavigate: (route: AppRoute, params?: NavQueryParams) => void;
}

const VALID_CUSTOMER_SORTS: readonly CustomerSortField[] = [
  "qualifying_paid_spend",
  "qualifying_paid_invoice_count",
  "recency_days",
  "identified_net_merchandise_revenue",
  "customer_id",
];

function parseCustomerSort(raw: string): CustomerSortField {
  return (VALID_CUSTOMER_SORTS as readonly string[]).includes(raw)
    ? (raw as CustomerSortField)
    : "qualifying_paid_spend";
}

function parseOptionalNumber(raw: string): number | undefined {
  if (!raw.trim()) {
    return undefined;
  }
  const n = Number(raw);
  return Number.isFinite(n) && n >= 0 ? n : undefined;
}

function readCustomerIdFromPath(): string {
  if (typeof window === "undefined") {
    return "";
  }
  const match = /^\/customers\/([^/]+)\/?$/.exec(window.location.pathname);
  return match?.[1] ? decodeURIComponent(match[1]) : "";
}

export function CustomersPage({ search, onSyncSearch, onNavigate }: CustomersPageProps) {
  const qualifyingOnly = readSearchParamBool(search, "qualifying_only", true);
  const countryParam = readSearchParamString(search, "country", "");
  const rfmSegmentParam = readSearchParamString(search, "rfm_segment", "");
  const repeatParam = readSearchParamTriState(search, "repeat_only");
  const active90dParam = readSearchParamTriState(search, "active_trailing_90d");
  const minSpendParam = readSearchParamString(search, "min_spend", "");
  const maxSpendParam = readSearchParamString(search, "max_spend", "");
  const sortBy = parseCustomerSort(
    readSearchParamString(search, "sort_by", "qualifying_paid_spend"),
  );
  const sortOrder = readSearchParamString(search, "sort_order", "desc") === "asc" ? "asc" : "desc";
  const page = readSearchParamPositiveInt(search, "page", 1);
  const pageSize = readSearchParamPositiveInt(search, "page_size", 50);
  const customerIdParam =
    readSearchParamString(search, "customerId", "") || readCustomerIdFromPath();

  const [prevSearch, setPrevSearch] = useState(search);
  const [countryDraft, setCountryDraft] = useState(countryParam);
  const [minSpendDraft, setMinSpendDraft] = useState(minSpendParam);
  const [maxSpendDraft, setMaxSpendDraft] = useState(maxSpendParam);
  const [lookupIdDraft, setLookupIdDraft] = useState(customerIdParam);
  const [lookupInputError, setLookupInputError] = useState<string | null>(null);

  const detailRef = useRef<HTMLElement>(null);
  const directoryRef = useRef<HTMLElement>(null);
  const prevCustomerParamRef = useRef(customerIdParam);

  if (prevSearch !== search) {
    setPrevSearch(search);
    setCountryDraft(countryParam);
    setMinSpendDraft(minSpendParam);
    setMaxSpendDraft(maxSpendParam);
    setLookupIdDraft(customerIdParam);
    setLookupInputError(null);
  }

  useEffect(() => {
    if (customerIdParam && prevCustomerParamRef.current !== customerIdParam) {
      detailRef.current?.scrollIntoView?.({ behavior: "smooth", block: "start" });
    }
    prevCustomerParamRef.current = customerIdParam;
  }, [customerIdParam]);

  const parsedMinSpend = parseOptionalNumber(minSpendParam);
  const parsedMaxSpend = parseOptionalNumber(maxSpendParam);
  const hasInvalidNumberSyntax =
    (minSpendParam.trim() !== "" && parsedMinSpend === undefined) ||
    (maxSpendParam.trim() !== "" && parsedMaxSpend === undefined);
  const hasInvalidSpendRange =
    hasInvalidNumberSyntax ||
    (parsedMinSpend !== undefined &&
      parsedMaxSpend !== undefined &&
      parsedMinSpend > parsedMaxSpend);

  const isValidCustomerId =
    customerIdParam !== "" &&
    /^\d+$/.test(customerIdParam) &&
    Number.isSafeInteger(Number(customerIdParam)) &&
    Number(customerIdParam) >= 1;
  const selectedCustomerId = isValidCustomerId ? Number(customerIdParam) : null;
  const hasInvalidCustomerId = customerIdParam !== "" && !isValidCustomerId;

  const updateUrlParams = (
    overrides: Readonly<Record<string, string | number | boolean | undefined | null>>,
    mode: "replace" | "push" = "replace",
  ) => {
    const merged: Record<string, string | number | boolean | undefined | null> = {
      qualifying_only: qualifyingOnly ? undefined : false,
      country: countryParam || undefined,
      rfm_segment: rfmSegmentParam || undefined,
      repeat_only: repeatParam || undefined,
      active_trailing_90d: active90dParam || undefined,
      min_spend: minSpendParam || undefined,
      max_spend: maxSpendParam || undefined,
      sort_by: sortBy === "qualifying_paid_spend" ? undefined : sortBy,
      sort_order: sortOrder === "desc" ? undefined : sortOrder,
      page: page > 1 ? page : undefined,
      page_size: pageSize !== 50 ? pageSize : undefined,
      customerId: customerIdParam || undefined,
      ...overrides,
    };
    onSyncSearch(buildSearchString(merged), mode);
  };

  const resetAllFilters = () => {
    setCountryDraft("");
    setMinSpendDraft("");
    setMaxSpendDraft("");
    onSyncSearch(buildSearchString({ customerId: customerIdParam || undefined }), "replace");
  };

  const closeCustomerDetail = () => {
    setLookupInputError(null);
    updateUrlParams({ customerId: undefined }, "push");
    directoryRef.current?.scrollIntoView?.({ behavior: "smooth", block: "nearest" });
  };

  const rfmQuery = useApiQuery<RfmSummaryResponse>(
    (signal) => fetchRfmSummary({ signal }),
    "customers-rfm-summary",
  );

  const listCacheKey = JSON.stringify({
    qualifyingOnly,
    countryParam,
    rfmSegmentParam,
    repeatParam,
    active90dParam,
    parsedMinSpend,
    parsedMaxSpend,
    sortBy,
    sortOrder,
    page,
    pageSize,
  });

  const customersQuery = useApiQuery<CustomerListResponse>(
    (signal) =>
      fetchCustomers(
        {
          qualifying_only: qualifyingOnly,
          country: countryParam || undefined,
          rfm_segment: rfmSegmentParam || undefined,
          repeat_only: repeatParam === "" ? undefined : repeatParam === "true",
          active_trailing_90d: active90dParam === "" ? undefined : active90dParam === "true",
          min_spend: parsedMinSpend,
          max_spend: parsedMaxSpend,
          sort_by: sortBy,
          sort_order: sortOrder,
          page,
          page_size: pageSize,
        },
        { signal },
      ),
    `customers-list:${listCacheKey}`,
    !hasInvalidSpendRange,
  );

  const detailQuery = useApiQuery<CustomerDetailResponse>(
    (signal) => fetchCustomerDetail(selectedCustomerId!, { signal }),
    `customer-detail:${selectedCustomerId ?? "none"}`,
    selectedCustomerId !== null,
  );

  const customerListData = !hasInvalidSpendRange ? customersQuery.data : null;
  const viewPhase = resolvePagedListViewPhase({
    hasInvalidFilter: hasInvalidSpendRange,
    loading: customersQuery.loading,
    error: customersQuery.error,
    itemCount: customerListData?.items.length ?? 0,
  });

  const hasFilters = Boolean(
    !qualifyingOnly ||
    countryParam ||
    rfmSegmentParam ||
    repeatParam ||
    active90dParam ||
    minSpendParam ||
    maxSpendParam ||
    sortBy !== "qualifying_paid_spend" ||
    sortOrder !== "desc",
  );

  const rfmBars: BarDatum[] = (rfmQuery.data?.segments ?? []).map((seg) => ({
    id: seg.rfm_segment,
    label: `${seg.rfm_segment} (${formatPercent(seg.spend_share, 1)} spend share)`,
    shortLabel: seg.rfm_segment.length > 12 ? `${seg.rfm_segment.slice(0, 11)}…` : seg.rfm_segment,
    value: seg.total_monetary_spend,
    secondaryLabel: `${formatInteger(seg.customer_count)} buyers (${formatPercent(seg.customer_share, 1)}) · Median recency ${formatInteger(seg.median_recency_days)}d`,
    color: rfmSegmentParam === seg.rfm_segment ? "#0f766e" : "var(--dl-chart-1)",
  }));

  const rfmColumns: readonly TableColumn<RfmSegmentSummaryItem>[] = [
    {
      key: "segment",
      header: "RFM Segment",
      render: (s) => (
        <button
          type="button"
          className="dl-link-btn"
          aria-pressed={rfmSegmentParam === s.rfm_segment}
          onClick={() =>
            updateUrlParams({
              rfm_segment: rfmSegmentParam === s.rfm_segment ? undefined : s.rfm_segment,
              page: 1,
            })
          }
        >
          {s.rfm_segment}
        </button>
      ),
    },
    {
      key: "customers",
      header: "Buyers",
      align: "right",
      render: (s) => `${formatInteger(s.customer_count)} (${formatPercent(s.customer_share, 1)})`,
    },
    {
      key: "spend",
      header: "Total Spend",
      align: "right",
      render: (s) => `${formatGbp(s.total_monetary_spend)} (${formatPercent(s.spend_share, 1)})`,
    },
    {
      key: "recency",
      header: "Median Recency",
      align: "right",
      render: (s) =>
        s.median_recency_days !== null ? `${formatInteger(s.median_recency_days)}d` : "—",
    },
    {
      key: "freq",
      header: "Avg Orders",
      align: "right",
      render: (s) => (s.avg_frequency_orders !== null ? s.avg_frequency_orders.toFixed(1) : "—"),
    },
    {
      key: "active90",
      header: "Active 90d",
      align: "right",
      render: (s) => formatInteger(s.trailing_90d_active_customers),
    },
  ];

  const customerColumns: readonly TableColumn<CustomerListItem>[] = [
    {
      key: "id",
      header: "Customer ID",
      render: (c) => (
        <button
          type="button"
          className="dl-link-btn tabular"
          aria-pressed={selectedCustomerId === c.customer_id}
          onClick={() => updateUrlParams({ customerId: c.customer_id }, "push")}
        >
          #{c.customer_id}
        </button>
      ),
    },
    {
      key: "country",
      header: "Primary Country",
      render: (c) => c.primary_qualifying_country ?? "—",
    },
    {
      key: "rfm",
      header: "RFM Segment",
      render: (c) =>
        c.rfm_segment ? (
          <span>
            <strong>{c.rfm_segment}</strong>{" "}
            <span className="tabular" style={{ color: "var(--dl-text-muted)" }}>
              ({c.rfm_code ?? "—"})
            </span>
          </span>
        ) : (
          <span className="dl-badge">Non-qualifying</span>
        ),
    },
    {
      key: "spend",
      header: "Paid Spend",
      align: "right",
      render: (c) => formatGbp(c.qualifying_paid_spend),
    },
    {
      key: "net",
      header: "Identified Net Rev",
      align: "right",
      render: (c) => formatGbp(c.identified_net_merchandise_revenue),
    },
    {
      key: "orders",
      header: "Paid Orders",
      align: "right",
      render: (c) => formatInteger(c.qualifying_paid_invoice_count),
    },
    {
      key: "recency",
      header: "Recency",
      align: "right",
      render: (c) => (c.recency_days !== null ? `${formatInteger(c.recency_days)}d` : "—"),
    },
    {
      key: "active90",
      header: "Trailing 90d",
      render: (c) =>
        c.is_active_trailing_90d_at_cutoff ? (
          <span className="dl-badge dl-badge-success">Active</span>
        ) : (
          <span className="dl-badge dl-badge-warn">Inactive 90d+</span>
        ),
    },
  ];

  const handleFilterFormSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    updateUrlParams({
      country: countryDraft.trim() || undefined,
      min_spend: minSpendDraft.trim() || undefined,
      max_spend: maxSpendDraft.trim() || undefined,
      page: 1,
    });
  };

  const handleCustomerLookupSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    const cleaned = lookupIdDraft.trim();
    if (!cleaned) {
      setLookupInputError(null);
      updateUrlParams({ customerId: undefined }, "push");
      return;
    }
    if (!/^\d+$/.test(cleaned) || Number(cleaned) < 1 || !Number.isSafeInteger(Number(cleaned))) {
      setLookupInputError("Enter a valid positive integer Customer ID (for example, 14646).");
      return;
    }
    setLookupInputError(null);
    updateUrlParams({ customerId: cleaned }, "push");
  };

  return (
    <>
      <PageHeader
        eyebrow="Phase 8 · Customer Intelligence & RFM"
        title="Customers & RFM Segmentation"
        subtitle="Non-PII Lens 2 buyer intelligence, Phase 5 deterministic RFM segments, spend & cancellation exposure, and individual customer profiles."
        meta={
          rfmQuery.data ? (
            <>
              <span className="dl-badge dl-badge-info tabular">
                {formatInteger(rfmQuery.data.qualifying_customer_count)} qualifying buyers
              </span>
              <span className="dl-badge tabular">
                {formatInteger(rfmQuery.data.excluded_non_qualifying_identified_count)}{" "}
                non-qualifying IDs
              </span>
            </>
          ) : null
        }
      />

      {rfmQuery.loading ? (
        <LoadingState message="Loading Phase 5 RFM segment breakdown..." />
      ) : rfmQuery.error ? (
        <ErrorState
          title="Unable to load RFM Segment Summary"
          message={rfmQuery.error}
          onRetry={rfmQuery.retry}
        />
      ) : rfmQuery.data ? (
        <div className="dl-two-col">
          <ChartCard
            title="RFM Segment Revenue Distribution"
            subtitle="Total monetary spend across Phase 5 Task 5.4 segments (Lens 2 buyers)"
            footer="Click any segment button in the table to filter the buyer directory below."
          >
            <SvgBarChart
              ariaLabel="Total qualifying spend by RFM behavioral segment"
              data={rfmBars}
              formatValue={formatGbp}
              formatTick={formatCompactGbp}
            />
          </ChartCard>

          <ChartCard
            title="RFM Segment Benchmark Summary"
            subtitle={`${formatInteger(rfmQuery.data.segment_count)} behavioral segments · Total ${formatGbp(rfmQuery.data.total_qualifying_spend)}`}
          >
            <DataTable
              caption="Phase 5 RFM segment summary metrics"
              columns={rfmColumns}
              rows={rfmQuery.data.segments}
              getRowKey={(s) => s.rfm_segment}
            />
          </ChartCard>
        </div>
      ) : null}

      <section ref={directoryRef} aria-label="Customer directory lookup and filtering">
        <div className="dl-filter-bar" style={{ marginBottom: "1rem" }}>
          <form
            onSubmit={handleCustomerLookupSubmit}
            style={{ display: "flex", alignItems: "flex-end", gap: "0.5rem" }}
          >
            <div className="dl-field">
              <label htmlFor="cust-id-lookup">Direct Customer ID lookup</label>
              <input
                id="cust-id-lookup"
                type="text"
                inputMode="numeric"
                placeholder="e.g. 14646"
                className="dl-input"
                value={lookupIdDraft}
                onChange={(e) => {
                  setLookupIdDraft(e.target.value);
                  setLookupInputError(null);
                }}
              />
            </div>
            <button type="submit" className="dl-btn dl-btn-primary">
              Inspect ID
            </button>
          </form>

          <form
            onSubmit={handleFilterFormSubmit}
            style={{ display: "flex", flexWrap: "wrap", alignItems: "flex-end", gap: "0.75rem" }}
          >
            <div className="dl-field">
              <label htmlFor="cust-country">Country (exact)</label>
              <input
                id="cust-country"
                type="text"
                placeholder="e.g. United Kingdom"
                className="dl-input"
                value={countryDraft}
                onChange={(e) => setCountryDraft(e.target.value)}
              />
            </div>

            <div className="dl-field">
              <label htmlFor="cust-min-spend">Min spend (£)</label>
              <input
                id="cust-min-spend"
                type="number"
                min={0}
                step="any"
                className="dl-input"
                style={{ width: "120px" }}
                value={minSpendDraft}
                onChange={(e) => setMinSpendDraft(e.target.value)}
              />
            </div>

            <div className="dl-field">
              <label htmlFor="cust-max-spend">Max spend (£)</label>
              <input
                id="cust-max-spend"
                type="number"
                min={0}
                step="any"
                className="dl-input"
                style={{ width: "120px" }}
                value={maxSpendDraft}
                onChange={(e) => setMaxSpendDraft(e.target.value)}
              />
            </div>

            <button type="submit" className="dl-btn">
              Apply text/spend filters
            </button>
          </form>
        </div>

        {lookupInputError ? (
          <div style={{ marginBottom: "1rem" }}>
            <NoticeBanner tone="danger">{lookupInputError}</NoticeBanner>
          </div>
        ) : null}

        <FilterBar
          label="Customer directory attribute filters"
          onReset={resetAllFilters}
          resetDisabled={!hasFilters}
        >
          <div className="dl-field">
            <label htmlFor="cust-rfm-segment">RFM segment</label>
            <select
              id="cust-rfm-segment"
              className="dl-select"
              value={rfmSegmentParam}
              onChange={(e) =>
                updateUrlParams({ rfm_segment: e.target.value || undefined, page: 1 })
              }
            >
              <option value="">All segments</option>
              {(rfmQuery.data?.segments ?? []).map((seg) => (
                <option key={seg.rfm_segment} value={seg.rfm_segment}>
                  {seg.rfm_segment} ({formatInteger(seg.customer_count)})
                </option>
              ))}
            </select>
          </div>

          <div className="dl-field">
            <label htmlFor="cust-repeat">Repeat buyer</label>
            <select
              id="cust-repeat"
              className="dl-select"
              value={repeatParam}
              onChange={(e) =>
                updateUrlParams({ repeat_only: e.target.value || undefined, page: 1 })
              }
            >
              <option value="">All buyers</option>
              <option value="true">Repeat buyers (2+ orders)</option>
              <option value="false">Single-order buyers</option>
            </select>
          </div>

          <div className="dl-field">
            <label htmlFor="cust-active90">Trailing 90d activity</label>
            <select
              id="cust-active90"
              className="dl-select"
              value={active90dParam}
              onChange={(e) =>
                updateUrlParams({ active_trailing_90d: e.target.value || undefined, page: 1 })
              }
            >
              <option value="">All activity states</option>
              <option value="true">Active trailing 90d</option>
              <option value="false">Inactive trailing 90d+</option>
            </select>
          </div>

          <div className="dl-field">
            <label htmlFor="cust-sort-by">Sort by</label>
            <select
              id="cust-sort-by"
              className="dl-select"
              value={sortBy}
              onChange={(e) =>
                updateUrlParams({
                  sort_by: e.target.value === "qualifying_paid_spend" ? undefined : e.target.value,
                  page: 1,
                })
              }
            >
              <option value="qualifying_paid_spend">Paid Spend</option>
              <option value="identified_net_merchandise_revenue">Identified Net Revenue</option>
              <option value="qualifying_paid_invoice_count">Paid Orders</option>
              <option value="recency_days">Recency (days)</option>
              <option value="customer_id">Customer ID</option>
            </select>
          </div>

          <div className="dl-field">
            <label htmlFor="cust-sort-order">Direction</label>
            <select
              id="cust-sort-order"
              className="dl-select"
              value={sortOrder}
              onChange={(e) =>
                updateUrlParams({
                  sort_order: e.target.value === "desc" ? undefined : e.target.value,
                  page: 1,
                })
              }
            >
              <option value="desc">Descending</option>
              <option value="asc">Ascending</option>
            </select>
          </div>

          <label className="dl-check">
            <input
              type="checkbox"
              checked={qualifyingOnly}
              onChange={(e) =>
                updateUrlParams({
                  qualifying_only: e.target.checked ? undefined : false,
                  page: 1,
                })
              }
            />
            <span>Lens 2 qualifying buyers only</span>
          </label>
        </FilterBar>
      </section>

      {customerIdParam !== "" ? (
        <section
          ref={detailRef}
          className="dl-detail-banner"
          aria-label={
            selectedCustomerId !== null
              ? `Customer Detail for #${selectedCustomerId}`
              : "Customer Detail"
          }
        >
          <div className="dl-panel-header">
            <div>
              <p className="dl-eyebrow">Non-PII Customer Profile</p>
              <h2 className="dl-panel-title tabular">
                {selectedCustomerId !== null
                  ? `Customer Detail — #${selectedCustomerId}`
                  : "Customer Detail"}
              </h2>
            </div>
            <div className="dl-header-meta">
              {detailQuery.data?.cohort_month ? (
                <button
                  type="button"
                  className="dl-btn"
                  onClick={() => {
                    const ym = detailQuery.data!.cohort_month!.slice(0, 7);
                    onNavigate("cohorts", { cohort_start: ym, cohort_end: ym });
                  }}
                >
                  Inspect Cohort {detailQuery.data.cohort_month.slice(0, 7)}
                </button>
              ) : null}
              <button type="button" className="dl-btn" onClick={closeCustomerDetail}>
                Back to customer list
              </button>
            </div>
          </div>

          {hasInvalidCustomerId ? (
            <ErrorState
              title="Invalid Customer ID"
              message={`'${customerIdParam}' is not a valid positive numeric Customer ID.`}
            />
          ) : detailQuery.loading ? (
            <LoadingState message={`Loading customer detail for #${selectedCustomerId}...`} />
          ) : detailQuery.error ? (
            <ErrorState
              title={`Customer #${selectedCustomerId} unavailable`}
              message={detailQuery.error}
              onRetry={detailQuery.retry}
            />
          ) : detailQuery.data ? (
            <>
              <div className="dl-header-meta">
                <span className="dl-badge dl-badge-info">
                  Country: {detailQuery.data.primary_qualifying_country ?? "Unassigned"}
                </span>
                {detailQuery.data.is_lens2_qualifying_customer ? (
                  <span className="dl-badge dl-badge-success">Lens 2 Qualifying Buyer</span>
                ) : (
                  <span className="dl-badge dl-badge-warn">
                    Non-Qualifying Account (Cancellation / Zero-Price Only)
                  </span>
                )}
                {detailQuery.data.is_active_trailing_90d_at_cutoff ? (
                  <span className="dl-badge dl-badge-success">Trailing 90d Active</span>
                ) : (
                  <span className="dl-badge dl-badge-warn">90d Purchase-Inactive at Cutoff</span>
                )}
                {detailQuery.data.qualifying_paid_multi_country_customer ? (
                  <span className="dl-badge">Multi-country paid history</span>
                ) : null}
              </div>

              <div className="dl-kpi-grid">
                <KpiCard
                  tone="primary"
                  label="Qualifying Paid Spend"
                  value={formatGbp(detailQuery.data.qualifying_paid_spend)}
                  subtext={`${formatInteger(detailQuery.data.qualifying_paid_invoice_count)} paid invoices · ${formatInteger(detailQuery.data.qualifying_units_purchased)} units`}
                />
                <KpiCard
                  tone="secondary"
                  label="Identified Net Revenue"
                  value={formatGbp(detailQuery.data.identified_net_merchandise_revenue)}
                  subtext={`C-Cancels: ${formatGbp(detailQuery.data.merchandise_cancellation_value)} (${formatInteger(detailQuery.data.merchandise_cancellation_invoice_count)} invoices)`}
                />
                <KpiCard
                  label="Order AOV & Active Span"
                  value={formatGbp(detailQuery.data.customer_qualifying_aov)}
                  subtext={
                    detailQuery.data.active_span_days !== null
                      ? `Active span: ${formatInteger(detailQuery.data.active_span_days)} days`
                      : "Active span: N/A (no qualifying paid dates)"
                  }
                />
                <KpiCard
                  tone="warning"
                  label="RFM Segment & Score"
                  value={detailQuery.data.rfm ? detailQuery.data.rfm.rfm_segment : "Excluded"}
                  subtext={
                    detailQuery.data.rfm
                      ? `Code ${detailQuery.data.rfm.rfm_code} (R${detailQuery.data.rfm.r_score}·F${detailQuery.data.rfm.f_score}·M${detailQuery.data.rfm.m_score}, sum ${detailQuery.data.rfm.rfm_score_sum}) · Recency ${detailQuery.data.rfm.recency_days}d`
                      : "Excluded from Lens 2 RFM scoring (0 paid merchandise orders)"
                  }
                />
              </div>

              <div className="dl-chart-tooltip tabular">
                <span>
                  Cohort: <strong>{detailQuery.data.cohort_month?.slice(0, 7) ?? "None"}</strong>
                </span>
                <span>
                  First qualifying:{" "}
                  <strong>{formatIsoDate(detailQuery.data.first_qualifying_date)}</strong>
                </span>
                <span>
                  Last qualifying:{" "}
                  <strong>{formatIsoDate(detailQuery.data.last_qualifying_date)}</strong>
                </span>
                <span>
                  Event timestamps:{" "}
                  <strong>
                    {formatInteger(detailQuery.data.qualifying_event_timestamp_count)}
                  </strong>
                </span>
                <span>
                  Purchase days:{" "}
                  <strong>{formatInteger(detailQuery.data.qualifying_purchase_day_count)}</strong>
                </span>
                <span>
                  Ops charges:{" "}
                  <strong>{formatGbp(detailQuery.data.identified_operational_charge_value)}</strong>{" "}
                  ({formatInteger(detailQuery.data.identified_operational_line_count)} lines)
                </span>
              </div>
            </>
          ) : null}
        </section>
      ) : null}

      {viewPhase === "invalid_range" ? (
        <NoticeBanner
          tone="danger"
          action={
            <button type="button" className="dl-btn" onClick={resetAllFilters}>
              Reset filters
            </button>
          }
        >
          <strong>Invalid Spend Range:</strong> Minimum spend must be a non-negative number less
          than or equal to maximum spend.
        </NoticeBanner>
      ) : viewPhase === "loading" ? (
        <LoadingState message="Loading customer intelligence directory..." />
      ) : viewPhase === "error" ? (
        <ErrorState
          title="Unable to load Customer Directory"
          message={customersQuery.error ?? "Unable to load customer directory."}
          onRetry={customersQuery.retry}
        />
      ) : viewPhase === "empty" ? (
        <EmptyState
          title="No customers match the selected filters"
          message="Adjust country, RFM segment, spend range, or qualifying toggle filters."
          action={
            hasFilters ? (
              <button type="button" className="dl-btn" onClick={resetAllFilters}>
                Reset filters
              </button>
            ) : null
          }
        />
      ) : customerListData ? (
        <ChartCard
          title="Customer Directory"
          subtitle="Click any #Customer ID to open Customer Detail directly above."
          actions={
            <span className="dl-badge dl-badge-info tabular">
              {formatInteger(customerListData.pagination.total_items)} matching accounts
            </span>
          }
        >
          <DataTable
            caption="Filtered non-PII customer directory"
            columns={customerColumns}
            rows={customerListData.items}
            getRowKey={(c) => String(c.customer_id)}
          />
          <PaginationBar
            pagination={customerListData.pagination}
            onPageChange={(nextPage) =>
              updateUrlParams({ page: nextPage > 1 ? nextPage : undefined })
            }
            onPageSizeChange={(nextSize) =>
              updateUrlParams({ page_size: nextSize !== 50 ? nextSize : undefined, page: 1 })
            }
          />
        </ChartCard>
      ) : null}
    </>
  );
}
