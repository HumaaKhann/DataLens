/** Task 8.7 Product Performance & Return/Cancellation Exposure Explorer. */

import { useEffect, useRef, useState } from "react";

import {
  SvgTimeSeriesChart,
  type TimeSeriesPointDatum,
} from "../components/charts/SvgTimeSeriesChart";
import { ChartCard } from "../components/ui/ChartCard";
import { DataTable, type TableColumn } from "../components/ui/DataTable";
import { FilterBar } from "../components/ui/FilterBar";
import { KpiCard } from "../components/ui/KpiCard";
import { PageHeader } from "../components/ui/PageHeader";
import { PaginationBar } from "../components/ui/PaginationBar";
import { EmptyState, ErrorState, LoadingState, NoticeBanner } from "../components/ui/StateBanner";
import { useApiQuery } from "../hooks/useApiQuery";
import {
  fetchProductDetail,
  fetchProductReturnsSummary,
  fetchProducts,
  type ProductSortField,
} from "../services/apiClient";
import type {
  ProductDetailResponse,
  ProductListItem,
  ProductListResponse,
  ProductMonthlyPoint,
  ProductReturnsSummaryResponse,
  SkuCategoryAuditItem,
} from "../types/api";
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
} from "../utils/urlState";
import { resolvePagedListViewPhase } from "../utils/viewState";

interface ProductsPageProps {
  readonly search: string;
  readonly onSyncSearch: (nextSearch: string, mode?: "replace" | "push") => void;
}

const VALID_PRODUCT_SORTS: readonly ProductSortField[] = [
  "gms",
  "net_revenue",
  "cancel_value",
  "cancel_to_gross_ratio",
  "paid_units",
  "paid_lines",
  "stock_code",
];

function parseProductSort(raw: string): ProductSortField {
  return (VALID_PRODUCT_SORTS as readonly string[]).includes(raw)
    ? (raw as ProductSortField)
    : "gms";
}

function parseNonNegInt(raw: string, fallback: number): number {
  if (!raw.trim()) {
    return fallback;
  }
  const n = Number.parseInt(raw, 10);
  return Number.isFinite(n) && n >= 0 ? n : fallback;
}

function readStockCodeFromPath(): string {
  if (typeof window === "undefined") {
    return "";
  }
  const match = /^\/products\/([^/]+)$/i.exec(window.location.pathname);
  return match?.[1] ? decodeURIComponent(match[1]) : "";
}

function parseNonNegFloat(raw: string): number | undefined {
  if (!raw.trim()) {
    return undefined;
  }
  const n = Number(raw);
  return Number.isFinite(n) && n >= 0 ? n : undefined;
}

const CATEGORY_COLUMNS: readonly TableColumn<SkuCategoryAuditItem>[] = [
  { key: "cat", header: "StockCode Category", render: (c) => c.stock_code_category },
  {
    key: "skus",
    header: "SKUs",
    align: "right",
    render: (c) => formatInteger(c.sku_count),
  },
  {
    key: "merchGms",
    header: "Merch GMS",
    align: "right",
    render: (c) => formatGbp(c.merch_gms),
  },
  {
    key: "merchCancel",
    header: "Merch Cancels",
    align: "right",
    render: (c) => formatGbp(c.merch_cancel_val),
  },
  {
    key: "operVal",
    header: "Ops Paid",
    align: "right",
    render: (c) => formatGbp(c.oper_paid_val),
  },
  {
    key: "writeoffs",
    header: "Writeoffs",
    align: "right",
    render: (c) => formatInteger(c.zero_price_writeoff_lines),
  },
  {
    key: "badDebt",
    header: "Bad Debt / Test",
    align: "right",
    render: (c) => `${formatInteger(c.bad_debt_lines)} / ${formatInteger(c.test_lines)}`,
  },
];

const SKU_MONTHLY_COLUMNS: readonly TableColumn<ProductMonthlyPoint>[] = [
  {
    key: "month",
    header: "Month",
    render: (m) => <span className="tabular">{m.year_month}</span>,
  },
  {
    key: "orders",
    header: "Paid Orders",
    align: "right",
    render: (m) => formatInteger(m.paid_orders),
  },
  {
    key: "units",
    header: "Paid Units",
    align: "right",
    render: (m) => formatInteger(m.paid_units),
  },
  {
    key: "gms",
    header: "GMS",
    align: "right",
    render: (m) => formatGbp(m.gms),
  },
  {
    key: "cancel",
    header: "C-Cancels",
    align: "right",
    render: (m) => formatGbp(m.cancel_value),
  },
  {
    key: "net",
    header: "Net Revenue",
    align: "right",
    render: (m) => formatGbp(m.net_revenue),
  },
];

export function ProductsPage({ search, onSyncSearch }: ProductsPageProps) {
  const merchandiseOnly = readSearchParamBool(search, "merchandise_only", true);
  const searchTermParam = readSearchParamString(search, "search", "");
  const startDateParam = readSearchParamString(search, "start_date", "");
  const endDateParam = readSearchParamString(search, "end_date", "");
  const minPaidLinesParam = readSearchParamString(search, "min_paid_lines", "0");
  const minGmsParam = readSearchParamString(search, "min_gms", "");
  const negativeNetOnly = readSearchParamBool(search, "negative_net_only", false);
  const sortBy = parseProductSort(readSearchParamString(search, "sort_by", "gms"));
  const sortOrder = readSearchParamString(search, "sort_order", "desc") === "asc" ? "asc" : "desc";
  const page = readSearchParamPositiveInt(search, "page", 1);
  const pageSize = readSearchParamPositiveInt(search, "page_size", 50);
  const stockCodeParam = (
    readSearchParamString(search, "stockCode", "") || readStockCodeFromPath()
  ).trim();
  const includePartialMonthly = readSearchParamBool(search, "include_partial_monthly", true);
  const retMinLines = Math.max(
    1,
    parseNonNegInt(readSearchParamString(search, "ret_min_lines", "20"), 20),
  );
  const retMinGms = parseNonNegFloat(readSearchParamString(search, "ret_min_gms", "1000")) ?? 1000;

  const [rankTab, setRankTab] = useState<"revenue" | "cancels" | "ratio">("revenue");
  const [prevSearch, setPrevSearch] = useState(search);
  const [searchDraft, setSearchDraft] = useState(searchTermParam);
  const [minLinesDraft, setMinLinesDraft] = useState(minPaidLinesParam);
  const [minGmsDraft, setMinGmsDraft] = useState(minGmsParam);
  const detailRef = useRef<HTMLElement | null>(null);
  const prevStockCodeRef = useRef(stockCodeParam);

  useEffect(() => {
    const stockCodeOpenedOrChanged =
      Boolean(stockCodeParam) && stockCodeParam !== prevStockCodeRef.current;
    prevStockCodeRef.current = stockCodeParam;
    if (stockCodeOpenedOrChanged && detailRef.current) {
      detailRef.current.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }, [stockCodeParam]);

  if (prevSearch !== search) {
    setPrevSearch(search);
    setSearchDraft(searchTermParam);
    setMinLinesDraft(minPaidLinesParam);
    setMinGmsDraft(minGmsParam);
  }

  const parsedMinPaidLines = parseNonNegInt(minPaidLinesParam, 0);
  const parsedMinGms = parseNonNegFloat(minGmsParam);
  const hasInvalidDateRange = Boolean(
    startDateParam && endDateParam && startDateParam > endDateParam,
  );
  const hasInvalidMinGms = minGmsParam.trim() !== "" && parsedMinGms === undefined;
  const hasInvalidFilter = hasInvalidDateRange || hasInvalidMinGms;

  const updateUrlParams = (
    overrides: Readonly<Record<string, string | number | boolean | undefined | null>>,
    mode: "replace" | "push" = "replace",
  ) => {
    const merged: Record<string, string | number | boolean | undefined | null> = {
      merchandise_only: merchandiseOnly ? undefined : false,
      search: searchTermParam || undefined,
      start_date: startDateParam || undefined,
      end_date: endDateParam || undefined,
      min_paid_lines: parsedMinPaidLines > 0 ? parsedMinPaidLines : undefined,
      min_gms: minGmsParam || undefined,
      negative_net_only: negativeNetOnly ? true : undefined,
      sort_by: sortBy === "gms" ? undefined : sortBy,
      sort_order: sortOrder === "desc" ? undefined : sortOrder,
      page: page > 1 ? page : undefined,
      page_size: pageSize !== 50 ? pageSize : undefined,
      stockCode: stockCodeParam || undefined,
      include_partial_monthly: includePartialMonthly ? undefined : false,
      ret_min_lines: retMinLines !== 20 ? retMinLines : undefined,
      ret_min_gms: retMinGms !== 1000 ? retMinGms : undefined,
      ...overrides,
    };
    onSyncSearch(buildSearchString(merged), mode);
  };

  const resetCatalogFilters = () => {
    setSearchDraft("");
    setMinLinesDraft("0");
    setMinGmsDraft("");
    onSyncSearch(
      buildSearchString({
        stockCode: stockCodeParam || undefined,
        include_partial_monthly: includePartialMonthly ? undefined : false,
        ret_min_lines: retMinLines !== 20 ? retMinLines : undefined,
        ret_min_gms: retMinGms !== 1000 ? retMinGms : undefined,
      }),
      "replace",
    );
  };

  const returnsQuery = useApiQuery<ProductReturnsSummaryResponse>(
    (signal) =>
      fetchProductReturnsSummary(
        {
          min_lines: retMinLines,
          min_gms: retMinGms,
          include_partial_monthly: includePartialMonthly,
        },
        { signal },
      ),
    `products-returns:${retMinLines}:${retMinGms}:${includePartialMonthly}`,
  );

  const catalogKey = JSON.stringify({
    merchandiseOnly,
    searchTermParam,
    startDateParam,
    endDateParam,
    parsedMinPaidLines,
    parsedMinGms,
    negativeNetOnly,
    sortBy,
    sortOrder,
    page,
    pageSize,
  });

  const catalogQuery = useApiQuery<ProductListResponse>(
    (signal) =>
      fetchProducts(
        {
          merchandise_only: merchandiseOnly,
          search: searchTermParam || undefined,
          start_date: startDateParam || undefined,
          end_date: endDateParam || undefined,
          min_paid_lines: parsedMinPaidLines,
          min_gms: parsedMinGms,
          negative_net_only: negativeNetOnly,
          sort_by: sortBy,
          sort_order: sortOrder,
          page,
          page_size: pageSize,
        },
        { signal },
      ),
    `products-catalog:${catalogKey}`,
    !hasInvalidFilter,
  );

  const detailQuery = useApiQuery<ProductDetailResponse>(
    (signal) => fetchProductDetail(stockCodeParam, { signal }),
    `product-detail:${stockCodeParam}`,
    Boolean(stockCodeParam),
  );

  const catalogData = !hasInvalidFilter ? catalogQuery.data : null;
  const catalogPhase = resolvePagedListViewPhase({
    hasInvalidFilter,
    loading: catalogQuery.loading,
    error: catalogQuery.error,
    itemCount: catalogData?.items.length ?? 0,
  });

  const hasCatalogFilters = Boolean(
    !merchandiseOnly ||
    searchTermParam ||
    startDateParam ||
    endDateParam ||
    parsedMinPaidLines > 0 ||
    minGmsParam ||
    negativeNetOnly ||
    sortBy !== "gms" ||
    sortOrder !== "desc",
  );

  const skuColumns: readonly TableColumn<ProductListItem>[] = [
    {
      key: "code",
      header: "StockCode",
      render: (p) => (
        <button
          type="button"
          className="dl-link-btn tabular"
          aria-pressed={stockCodeParam.toUpperCase() === p.stock_code.toUpperCase()}
          onClick={() => updateUrlParams({ stockCode: p.stock_code }, "push")}
        >
          {p.stock_code}
        </button>
      ),
    },
    {
      key: "desc",
      header: "Description / Category",
      render: (p) => (
        <span>
          {p.description ?? <em style={{ color: "var(--dl-text-muted)" }}>No paid merch desc</em>}{" "}
          {!p.is_confirmed_merchandise ? (
            <span className="dl-badge dl-badge-warn">{p.stock_code_category}</span>
          ) : null}
        </span>
      ),
    },
    {
      key: "units",
      header: "Paid Units",
      align: "right",
      render: (p) => formatInteger(p.paid_units),
    },
    {
      key: "gms",
      header: "GMS (L1)",
      align: "right",
      render: (p) => formatGbp(p.gms),
    },
    {
      key: "cancelVal",
      header: "C-Cancels",
      align: "right",
      render: (p) => formatGbp(p.cancel_value),
    },
    {
      key: "ratio",
      header: "Cancel / GMS",
      align: "right",
      render: (p) => formatPercent(p.cancel_to_gross_ratio, 1),
    },
    {
      key: "net",
      header: "Net Revenue",
      align: "right",
      render: (p) => formatGbp(p.net_revenue),
    },
    {
      key: "writeoffs",
      header: "Writeoffs",
      align: "right",
      render: (p) => formatInteger(p.writeoff_lines),
    },
  ];

  const retData = returnsQuery.data;
  const returnTrendPoints: TimeSeriesPointDatum[] = (retData?.monthly_return_trend ?? []).map(
    (m) => ({
      id: m.year_month,
      label: m.year_month,
      axisLabel: m.year_month,
      isPartial: m.is_partial_period,
      values: {
        cancelVal: m.merchandise_cancellation_value,
      },
    }),
  );

  const rankedSkus: readonly ProductListItem[] =
    rankTab === "revenue"
      ? (retData?.top_revenue_skus ?? [])
      : rankTab === "cancels"
        ? (retData?.top_cancellation_skus ?? [])
        : (retData?.top_volume_filtered_cancel_ratio_skus ?? []);

  const detailTrendPoints: TimeSeriesPointDatum[] = (detailQuery.data?.monthly_series ?? []).map(
    (m) => ({
      id: m.year_month,
      label: m.year_month,
      axisLabel: m.year_month,
      values: {
        gms: m.gms,
        net: m.net_revenue,
        cancel: m.cancel_value,
      },
    }),
  );

  const handleCatalogTextSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    updateUrlParams({
      search: searchDraft.trim() || undefined,
      min_paid_lines: parseNonNegInt(minLinesDraft, 0) || undefined,
      min_gms: minGmsDraft.trim() || undefined,
      page: 1,
    });
  };

  const productDetailSection = stockCodeParam ? (
    <section
      ref={detailRef}
      id="product-detail"
      className="dl-detail-banner"
      style={{ scrollMarginTop: "1.25rem", marginBottom: "1rem" }}
      aria-label={`Product Detail for ${stockCodeParam}`}
    >
      <div className="dl-panel-header">
        <div>
          <p className="dl-eyebrow">Canonical StockCode Profile</p>
          <h2 className="dl-panel-title tabular">
            Product Detail — {detailQuery.data?.stock_code ?? stockCodeParam}
            {detailQuery.data?.description ? ` (${detailQuery.data.description})` : ""}
          </h2>
        </div>
        <button
          type="button"
          className="dl-btn"
          onClick={() => updateUrlParams({ stockCode: undefined }, "push")}
        >
          Back to product catalog
        </button>
      </div>

      {detailQuery.loading ? (
        <LoadingState message={`Loading performance trajectory for SKU ${stockCodeParam}...`} />
      ) : detailQuery.error ? (
        <ErrorState
          title={`Product Detail unavailable — ${stockCodeParam}`}
          message={detailQuery.error}
          onRetry={detailQuery.retry}
        />
      ) : detailQuery.data ? (
        <>
          <NoticeBanner tone="info">{detailQuery.data.terminology_note}</NoticeBanner>
          <div className="dl-kpi-grid">
            <KpiCard
              tone="primary"
              label="Gross Merchandise Sales"
              value={formatGbp(detailQuery.data.gms)}
              subtext={`${formatInteger(detailQuery.data.paid_orders)} orders · ${formatInteger(detailQuery.data.paid_units)} units (${formatPercent(detailQuery.data.gms_share, 2)} of Lens 1)`}
            />
            <KpiCard
              tone="danger"
              label="C-Cancellation Exposure"
              value={formatGbp(detailQuery.data.cancel_value)}
              subtext={`${formatInteger(detailQuery.data.cancel_invoices)} C-invoices · Ratio: ${formatPercent(detailQuery.data.cancel_to_gross_ratio, 1)}`}
            />
            <KpiCard
              tone="secondary"
              label="Net Merchandise Revenue"
              value={formatGbp(detailQuery.data.net_revenue)}
              subtext={`Guest GMS share: ${formatPercent(detailQuery.data.unidentified_gms_share, 1)}`}
            />
            <KpiCard
              label="Audit Metadata"
              value={`${formatInteger(detailQuery.data.writeoff_lines)} writeoffs`}
              subtext={`${formatIsoDate(detailQuery.data.first_seen_date)} to ${formatIsoDate(detailQuery.data.last_seen_date)} · ${detailQuery.data.raw_code_variants} code / ${detailQuery.data.description_variant_count} desc variants`}
            />
          </div>

          {detailTrendPoints.length > 0 ? (
            <div className="dl-two-col">
              <ChartCard
                title="SKU Monthly Sales vs C-Cancellation Trend"
                subtitle="GMS, Net Revenue, and C-Cancellation Exposure"
              >
                <SvgTimeSeriesChart
                  ariaLabel={`Monthly GMS, net revenue, and cancellations for ${detailQuery.data.stock_code}`}
                  points={detailTrendPoints}
                  series={[
                    { key: "gms", label: "GMS", color: "var(--dl-chart-1)" },
                    {
                      key: "net",
                      label: "Net Revenue",
                      color: "var(--dl-chart-2)",
                      dashed: true,
                    },
                    { key: "cancel", label: "C-Cancels", color: "var(--dl-chart-3)" },
                  ]}
                  formatValue={formatGbp}
                  formatTick={formatCompactGbp}
                />
              </ChartCard>

              <ChartCard title="SKU Monthly Table" subtitle="Ordered chronologically">
                <DataTable
                  caption={`Monthly metrics for ${detailQuery.data.stock_code}`}
                  columns={SKU_MONTHLY_COLUMNS}
                  rows={detailQuery.data.monthly_series}
                  getRowKey={(m) => m.year_month}
                />
              </ChartCard>
            </div>
          ) : null}
        </>
      ) : null}
    </section>
  ) : null;

  return (
    <>
      <PageHeader
        eyebrow="Phase 8 · Product Performance & Cancellations"
        title="Products & Returns Explorer"
        subtitle="Lens 1 SKU commercial sales separated cleanly from unlinked C-cancellation exposure, inventory writeoffs, and operational stock codes."
        meta={
          retData ? (
            <>
              <span className="dl-badge dl-badge-info tabular">
                {formatInteger(retData.confirmed_merchandise_skus)} merchandise SKUs
              </span>
              <span className="dl-badge dl-badge-warn tabular">
                {formatInteger(retData.negative_net_merchandise_skus)} negative-net SKUs
              </span>
              <span className="dl-badge tabular">
                {formatInteger(retData.non_merchandise_canonical_skus)} non-merchandise codes
              </span>
            </>
          ) : null
        }
      />

      {returnsQuery.loading ? (
        <LoadingState message="Loading product returns & category reconciliation summary..." />
      ) : returnsQuery.error ? (
        <ErrorState
          title="Unable to load Product Returns Summary"
          message={returnsQuery.error}
          onRetry={returnsQuery.retry}
        />
      ) : retData ? (
        <>
          <NoticeBanner tone="warning">
            <strong>Return &amp; Cancellation Method Note:</strong>{" "}
            {retData.terminology_limitation_note}
          </NoticeBanner>

          <section aria-label="Product performance and cancellation KPIs" className="dl-kpi-grid">
            <KpiCard
              tone="primary"
              label="Merchandise GMS (Confirmed SKUs)"
              value={formatGbp(retData.merchandise_gms)}
              subtext={`${formatInteger(retData.paid_confirmed_merchandise_skus)} paid SKUs · Top-10 share ${formatPercent(retData.top_10_sku_gms_share, 1)}`}
            />
            <KpiCard
              tone="danger"
              label="Merchandise C-Cancellation Value"
              value={formatGbp(retData.merchandise_cancel_value)}
              subtext={`Overall ratio: ${formatPercent(retData.merchandise_cancel_to_gross_ratio, 2)} · Excl. top-2 wholesale: ${formatPercent(retData.cancel_ratio_excl_top2, 2)}`}
            />
            <KpiCard
              tone="secondary"
              label="Merchandise Net Revenue"
              value={formatGbp(retData.merchandise_net_revenue)}
              subtext={`Top-2 wholesale cancel share: ${formatPercent(retData.top2_wholesale_cancel_share, 1)} (${formatGbp(retData.top2_wholesale_cancel_value)})`}
            />
            <KpiCard
              label="Cancel-Only & Negative-Net SKUs"
              value={`${formatInteger(retData.cancel_or_zero_only_merchandise_skus)} / ${formatInteger(retData.negative_net_merchandise_skus)}`}
              subtext={`Gini GMS: ${retData.sku_gms_gini !== null ? retData.sku_gms_gini.toFixed(3) : "—"} · Volume-filtered SKUs (${retData.volume_filter_min_lines}L / ${formatGbp(retData.volume_filter_min_gms)}): ${formatInteger(retData.volume_filtered_sku_count)}`}
            />
          </section>

          <div className="dl-two-col">
            <ChartCard
              title="Monthly C-Cancellation Exposure Trend"
              subtitle="Lens 1 monthly merchandise C-cancellation value"
              actions={
                <label className="dl-check">
                  <input
                    type="checkbox"
                    checked={includePartialMonthly}
                    onChange={(e) =>
                      updateUrlParams({
                        include_partial_monthly: e.target.checked ? undefined : false,
                      })
                    }
                  />
                  <span>Include partial 2011-12</span>
                </label>
              }
              footer="Cancellations represent unlinked C* credit invoices rather than confirmed physical product defects."
            >
              <SvgTimeSeriesChart
                ariaLabel="Monthly merchandise C-cancellation value trend"
                points={returnTrendPoints}
                series={[
                  {
                    key: "cancelVal",
                    label: "Merchandise C-Cancellation Value",
                    color: "var(--dl-chart-3)",
                  },
                ]}
                formatValue={formatGbp}
                formatTick={formatCompactGbp}
              />
            </ChartCard>

            <ChartCard
              title="StockCode Taxonomy Reconciliation"
              subtitle="Isolates confirmed merchandise from operational codes, writeoffs, bad debt & tests"
            >
              <DataTable
                caption="StockCode category audit reconciliation"
                columns={CATEGORY_COLUMNS}
                rows={retData.category_reconciliation}
                getRowKey={(c) => c.stock_code_category}
              />
            </ChartCard>
          </div>

          <ChartCard
            title="Ranked SKU Spotlights"
            subtitle="Compare highest-revenue SKUs vs highest absolute cancellation & volume-filtered cancellation-ratio SKUs"
            actions={
              <div
                style={{ display: "flex", flexWrap: "wrap", gap: "0.75rem", alignItems: "center" }}
              >
                <div className="dl-segmented" role="group" aria-label="Ranked SKU list selector">
                  <button
                    type="button"
                    aria-pressed={rankTab === "revenue"}
                    onClick={() => setRankTab("revenue")}
                  >
                    Top Revenue
                  </button>
                  <button
                    type="button"
                    aria-pressed={rankTab === "cancels"}
                    onClick={() => setRankTab("cancels")}
                  >
                    Top C-Cancels
                  </button>
                  <button
                    type="button"
                    aria-pressed={rankTab === "ratio"}
                    onClick={() => setRankTab("ratio")}
                  >
                    High Cancel Ratio
                  </button>
                </div>

                {rankTab === "ratio" ? (
                  <div className="dl-field">
                    <label htmlFor="ret-threshold-select" className="sr-only">
                      Volume filter threshold
                    </label>
                    <select
                      id="ret-threshold-select"
                      className="dl-select"
                      value={`${retMinLines}:${retMinGms}`}
                      onChange={(e) => {
                        const [lines, gms] = e.target.value.split(":");
                        updateUrlParams({
                          ret_min_lines: lines === "20" ? undefined : lines,
                          ret_min_gms: gms === "1000" ? undefined : gms,
                        });
                      }}
                    >
                      <option value="20:1000">Min 20 lines &amp; £1,000 GMS</option>
                      <option value="50:5000">Min 50 lines &amp; £5,000 GMS</option>
                      <option value="10:500">Min 10 lines &amp; £500 GMS</option>
                    </select>
                  </div>
                ) : null}
              </div>
            }
          >
            <DataTable
              caption="Ranked SKU spotlight metrics"
              columns={skuColumns}
              rows={rankedSkus}
              getRowKey={(p) => p.stock_code}
            />
          </ChartCard>
        </>
      ) : null}

      <section aria-label="Product catalog explorer">
        <FilterBar
          label="Product catalog explorer filters"
          onReset={resetCatalogFilters}
          resetDisabled={!hasCatalogFilters}
        >
          <form
            onSubmit={handleCatalogTextSubmit}
            style={{
              display: "flex",
              flexWrap: "wrap",
              alignItems: "flex-end",
              gap: "0.75rem",
              flex: "1 1 100%",
            }}
          >
            <div className="dl-field">
              <label htmlFor="prod-search">Search StockCode or description</label>
              <input
                id="prod-search"
                type="text"
                placeholder="e.g. 48138, 85123A or LANTERN"
                className="dl-input"
                value={searchDraft}
                onChange={(e) => setSearchDraft(e.target.value)}
              />
            </div>
            <div className="dl-field">
              <label htmlFor="prod-min-lines">Min paid lines</label>
              <input
                id="prod-min-lines"
                type="number"
                min={0}
                step={1}
                className="dl-input"
                style={{ width: "115px" }}
                value={minLinesDraft}
                onChange={(e) => setMinLinesDraft(e.target.value)}
              />
            </div>
            <div className="dl-field">
              <label htmlFor="prod-min-gms">Min GMS (£)</label>
              <input
                id="prod-min-gms"
                type="number"
                min={0}
                step="any"
                className="dl-input"
                style={{ width: "120px" }}
                value={minGmsDraft}
                onChange={(e) => setMinGmsDraft(e.target.value)}
              />
            </div>
            <button type="submit" className="dl-btn dl-btn-primary">
              Apply search/thresholds
            </button>
            {searchTermParam ? (
              <button
                type="button"
                className="dl-btn"
                onClick={() => {
                  setSearchDraft("");
                  updateUrlParams({ search: undefined, page: 1 });
                }}
              >
                Clear search
              </button>
            ) : null}
          </form>

          <div className="dl-field">
            <label htmlFor="prod-start-date">Start date</label>
            <input
              id="prod-start-date"
              type="date"
              className="dl-input"
              value={startDateParam}
              onChange={(e) =>
                updateUrlParams({ start_date: e.target.value || undefined, page: 1 })
              }
            />
          </div>

          <div className="dl-field">
            <label htmlFor="prod-end-date">End date</label>
            <input
              id="prod-end-date"
              type="date"
              className="dl-input"
              value={endDateParam}
              onChange={(e) => updateUrlParams({ end_date: e.target.value || undefined, page: 1 })}
            />
          </div>

          <div className="dl-field">
            <label htmlFor="prod-sort-by">Sort by</label>
            <select
              id="prod-sort-by"
              className="dl-select"
              value={sortBy}
              onChange={(e) =>
                updateUrlParams({
                  sort_by: e.target.value === "gms" ? undefined : e.target.value,
                  page: 1,
                })
              }
            >
              <option value="gms">Gross Merchandise Sales</option>
              <option value="net_revenue">Net Revenue</option>
              <option value="cancel_value">C-Cancellation Value</option>
              <option value="cancel_to_gross_ratio">Cancel / GMS Ratio</option>
              <option value="paid_units">Paid Units</option>
              <option value="paid_lines">Paid Lines</option>
              <option value="stock_code">StockCode</option>
            </select>
          </div>

          <div className="dl-field">
            <label htmlFor="prod-sort-order">Direction</label>
            <select
              id="prod-sort-order"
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
              checked={merchandiseOnly}
              onChange={(e) =>
                updateUrlParams({
                  merchandise_only: e.target.checked ? undefined : false,
                  page: 1,
                })
              }
            />
            <span>Confirmed merchandise only</span>
          </label>

          <label className="dl-check">
            <input
              type="checkbox"
              checked={negativeNetOnly}
              onChange={(e) =>
                updateUrlParams({
                  negative_net_only: e.target.checked ? true : undefined,
                  page: 1,
                })
              }
            />
            <span>Negative net only</span>
          </label>
        </FilterBar>
      </section>

      {productDetailSection}

      {catalogPhase === "invalid_range" ? (
        <NoticeBanner
          tone="danger"
          action={
            <button type="button" className="dl-btn" onClick={resetCatalogFilters}>
              Reset filters
            </button>
          }
        >
          <strong>Invalid Product Filters:</strong> Start date must be on or before end date, and
          minimum GMS must be non-negative.
        </NoticeBanner>
      ) : catalogPhase === "loading" ? (
        <LoadingState message="Loading product catalog metrics..." />
      ) : catalogPhase === "error" ? (
        <ErrorState
          title="Unable to load Product Catalog"
          message={catalogQuery.error ?? "Unable to load product catalog."}
          onRetry={catalogQuery.retry}
        />
      ) : catalogPhase === "empty" ? (
        <EmptyState
          title="No products match the selected filters"
          message={
            searchTermParam
              ? `No StockCode or product description matched "${searchTermParam}" under the active filters.`
              : "Try clearing your search query, date window, or negative-net filter."
          }
          action={
            hasCatalogFilters ? (
              <button type="button" className="dl-btn" onClick={resetCatalogFilters}>
                Reset filters
              </button>
            ) : null
          }
        />
      ) : catalogData ? (
        <ChartCard
          title="Product Catalog Performance & C-Cancellation Exposure"
          subtitle="Click any StockCode to view Product Detail monthly trajectory and metadata."
          actions={
            <div
              style={{ display: "flex", flexWrap: "wrap", gap: "0.45rem", alignItems: "center" }}
            >
              {searchTermParam ? (
                <span className="dl-badge dl-badge-warn">
                  Search: &ldquo;{searchTermParam}&rdquo;
                </span>
              ) : null}
              <span className="dl-badge dl-badge-info tabular">
                {formatInteger(catalogData.pagination.total_items)} matching SKUs
              </span>
            </div>
          }
        >
          <DataTable
            caption="Filtered product catalog metrics"
            columns={skuColumns}
            rows={catalogData.items}
            getRowKey={(p) => p.stock_code}
          />
          <PaginationBar
            pagination={catalogData.pagination}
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
