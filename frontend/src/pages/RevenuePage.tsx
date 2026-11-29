/** Task 8.4 Revenue & Seasonality Explorer connected to /revenue/timeseries & /seasonality. */

import { SvgBarChart, type BarDatum } from "../components/charts/SvgBarChart";
import {
  SvgTimeSeriesChart,
  type TimeSeriesPointDatum,
  type TimeSeriesSeriesConfig,
} from "../components/charts/SvgTimeSeriesChart";
import { ChartCard } from "../components/ui/ChartCard";
import { DataTable, type TableColumn } from "../components/ui/DataTable";
import { FilterBar } from "../components/ui/FilterBar";
import { KpiCard } from "../components/ui/KpiCard";
import { PageHeader } from "../components/ui/PageHeader";
import { EmptyState, ErrorState, LoadingState, NoticeBanner } from "../components/ui/StateBanner";
import { useApiQuery } from "../hooks/useApiQuery";
import { fetchRevenueSeasonality, fetchRevenueTimeseries } from "../services/apiClient";
import type {
  RevenueSeasonalityResponse,
  RevenueTimeseriesPoint,
  RevenueTimeseriesResponse,
} from "../types/api";
import {
  formatCompactGbp,
  formatCompactNumber,
  formatGbp,
  formatInteger,
  formatIsoDate,
  formatPercent,
} from "../utils/format";
import { buildSearchString, readSearchParamBool, readSearchParamString } from "../utils/urlState";
import { resolveRevenueViewPhase } from "../utils/viewState";

type MetricViewMode = "revenue" | "cancellations" | "volume";

interface RevenuePageProps {
  readonly search?: string;
  readonly onSyncSearch?: (nextSearch: string, mode?: "replace" | "push") => void;
}

const REVENUE_COLUMNS: readonly TableColumn<RevenueTimeseriesPoint>[] = [
  {
    key: "period",
    header: "Period",
    render: (r) => (
      <span className="tabular">
        {r.day_name ? `${formatIsoDate(r.period_date)} (${r.day_name.slice(0, 3)})` : r.year_month}
      </span>
    ),
  },
  {
    key: "status",
    header: "Period Flags",
    render: (r) => {
      if (r.has_commercial_transactions === false) {
        return <span className="dl-badge">{r.closure_reason ?? "Closed / 0 Sales"}</span>;
      }
      if (r.is_partial_period) {
        return <span className="dl-badge dl-badge-warn">Partial Period</span>;
      }
      return <span className="dl-badge dl-badge-success">Full</span>;
    },
  },
  {
    key: "gms",
    header: "GMS (L1)",
    align: "right",
    render: (r) => formatGbp(r.gross_merchandise_sales),
  },
  {
    key: "cancel",
    header: "C-Cancels",
    align: "right",
    render: (r) => formatGbp(r.merchandise_cancellation_value),
  },
  {
    key: "net",
    header: "Net Rev (L1)",
    align: "right",
    render: (r) => formatGbp(r.net_merchandise_revenue),
  },
  {
    key: "orders",
    header: "Orders",
    align: "right",
    render: (r) => formatInteger(r.commercial_order_count),
  },
  {
    key: "active",
    header: "Active Buyers (L2)",
    align: "right",
    render: (r) => formatInteger(r.active_qualifying_customers),
  },
  {
    key: "aov",
    header: "AOV (L1)",
    align: "right",
    render: (r) => formatGbp(r.lens1_merchandise_aov),
  },
];

export function RevenuePage({ search = "", onSyncSearch = () => {} }: RevenuePageProps) {
  const granularity =
    readSearchParamString(search, "granularity", "monthly") === "daily" ? "daily" : "monthly";
  const startDate = readSearchParamString(search, "start_date", "");
  const endDate = readSearchParamString(search, "end_date", "");
  const includePartial = readSearchParamBool(search, "include_partial", true);
  const activeTradingOnly = readSearchParamBool(search, "active_trading_days_only", false);
  const rawMetricView = readSearchParamString(search, "view", "revenue");
  const metricView: MetricViewMode =
    rawMetricView === "cancellations" || rawMetricView === "volume" ? rawMetricView : "revenue";

  const updateRevenueUrl = (
    overrides: Readonly<Record<string, string | number | boolean | undefined | null>>,
  ) => {
    const merged: Record<string, string | number | boolean | undefined | null> = {
      granularity: granularity === "monthly" ? undefined : granularity,
      start_date: startDate || undefined,
      end_date: endDate || undefined,
      include_partial: includePartial ? undefined : false,
      active_trading_days_only: granularity === "daily" && activeTradingOnly ? true : undefined,
      view: metricView === "revenue" ? undefined : metricView,
      ...overrides,
    };
    onSyncSearch(buildSearchString(merged), "replace");
  };

  const hasInvalidDateRange = Boolean(startDate && endDate && startDate > endDate);
  const hasFilters = Boolean(
    granularity !== "monthly" || startDate || endDate || !includePartial || activeTradingOnly,
  );

  const tsKey = JSON.stringify({
    granularity,
    startDate,
    endDate,
    includePartial,
    activeTradingOnly: granularity === "daily" ? activeTradingOnly : false,
  });

  const tsQuery = useApiQuery<RevenueTimeseriesResponse>(
    (signal) =>
      fetchRevenueTimeseries(
        {
          granularity,
          start_date: startDate || undefined,
          end_date: endDate || undefined,
          include_partial: includePartial,
          active_trading_days_only: granularity === "daily" ? activeTradingOnly : undefined,
        },
        { signal },
      ),
    `revenue-ts:${tsKey}`,
    !hasInvalidDateRange,
  );

  const seasonalityQuery = useApiQuery<RevenueSeasonalityResponse>(
    (signal) => fetchRevenueSeasonality({ signal }),
    "revenue-seasonality",
  );

  const resetFilters = () => {
    onSyncSearch(
      buildSearchString({ view: metricView === "revenue" ? undefined : metricView }),
      "replace",
    );
  };

  const tsData = !hasInvalidDateRange ? tsQuery.data : null;
  const seasData = seasonalityQuery.data;
  const viewPhase = resolveRevenueViewPhase({
    hasInvalidDateRange,
    loading: tsQuery.loading,
    error: tsQuery.error,
    itemCount: tsData?.items.length ?? 0,
  });

  const seriesConfig: readonly TimeSeriesSeriesConfig[] =
    metricView === "revenue"
      ? [
          { key: "gms", label: "Gross Merchandise Sales (L1)", color: "var(--dl-chart-1)" },
          {
            key: "net",
            label: "Net Merchandise Revenue (L1)",
            color: "var(--dl-chart-2)",
            dashed: true,
          },
        ]
      : metricView === "cancellations"
        ? [
            {
              key: "cancel",
              label: "Merchandise C-Cancellation Value",
              color: "var(--dl-chart-3)",
            },
          ]
        : [
            { key: "orders", label: "Commercial Orders (L1)", color: "var(--dl-chart-1)" },
            {
              key: "active",
              label: "Active Qualifying Buyers (L2)",
              color: "var(--dl-chart-4)",
              dashed: true,
            },
          ];

  const chartPoints: TimeSeriesPointDatum[] = (tsData?.items ?? []).map((item) => ({
    id: `${item.period_date}-${item.year_month}`,
    label: item.day_name
      ? `${formatIsoDate(item.period_date)} (${item.day_name})`
      : item.year_month,
    axisLabel: granularity === "daily" ? item.period_date.slice(5, 10) : item.year_month,
    isPartial: item.is_partial_period,
    note:
      item.has_commercial_transactions === false
        ? (item.closure_reason ?? "No commercial activity")
        : null,
    values: {
      gms: item.gross_merchandise_sales,
      net: item.net_merchandise_revenue,
      cancel: item.merchandise_cancellation_value,
      orders: item.commercial_order_count,
      active: item.active_qualifying_customers,
    },
  }));

  const weekdayBars: BarDatum[] = (seasData?.weekday_breakdown ?? []).map((w) => ({
    id: String(w.day_of_week),
    label: w.day_name,
    shortLabel: w.day_name.slice(0, 3),
    value: w.avg_gms_per_open_day ?? 0,
    secondaryLabel:
      w.active_days === 0
        ? `Closed (${formatInteger(w.calendar_days)} calendar days · 0 open days)`
        : `${formatInteger(w.active_days)} open / ${formatInteger(w.calendar_days)} days · ${formatInteger(w.commercial_order_count)} orders`,
    muted: w.active_days === 0,
    color: "var(--dl-chart-1)",
  }));

  const formatChartVal = metricView === "volume" ? formatInteger : formatGbp;
  const formatChartTick = metricView === "volume" ? formatCompactNumber : formatCompactGbp;

  return (
    <>
      <PageHeader
        eyebrow="Phase 8 · Revenue & Calendar Dynamics"
        title="Revenue & Seasonality Explorer"
        subtitle="Inspect Lens 1 Gross/Net Merchandise Revenue, unlinked C-cancellation exposure, YoY full-month growth, and open-day weekday patterns."
        meta={
          tsData ? (
            <>
              <span className="dl-badge dl-badge-info tabular">
                {formatInteger(tsData.total_points)}{" "}
                {tsData.granularity === "monthly" ? "months" : "days"} shown
              </span>
              {tsData.partial_points_included > 0 ? (
                <span className="dl-badge dl-badge-warn tabular">
                  {tsData.partial_points_included} partial period included
                </span>
              ) : (
                <span className="dl-badge dl-badge-success">Complete periods only</span>
              )}
            </>
          ) : null
        }
      />

      <FilterBar
        label="Revenue timeseries filters"
        onReset={resetFilters}
        resetDisabled={!hasFilters}
      >
        <div className="dl-field">
          <span style={{ fontSize: "var(--dl-text-xs)", fontWeight: 600 }}>Granularity</span>
          <div className="dl-segmented" role="group" aria-label="Time series granularity">
            <button
              type="button"
              aria-pressed={granularity === "monthly"}
              onClick={() =>
                updateRevenueUrl({ granularity: undefined, active_trading_days_only: undefined })
              }
            >
              Monthly
            </button>
            <button
              type="button"
              aria-pressed={granularity === "daily"}
              onClick={() => updateRevenueUrl({ granularity: "daily" })}
            >
              Daily
            </button>
          </div>
        </div>

        <div className="dl-field">
          <label htmlFor="rev-start-date">Start date</label>
          <input
            id="rev-start-date"
            type="date"
            className="dl-input"
            value={startDate}
            onChange={(e) => updateRevenueUrl({ start_date: e.target.value || undefined })}
          />
        </div>

        <div className="dl-field">
          <label htmlFor="rev-end-date">End date</label>
          <input
            id="rev-end-date"
            type="date"
            className="dl-input"
            value={endDate}
            onChange={(e) => updateRevenueUrl({ end_date: e.target.value || undefined })}
          />
        </div>

        <label className="dl-check">
          <input
            type="checkbox"
            checked={includePartial}
            onChange={(e) =>
              updateRevenueUrl({ include_partial: e.target.checked ? undefined : false })
            }
          />
          <span>Include partial 2011-12 period</span>
        </label>

        <label className="dl-check" style={{ opacity: granularity === "daily" ? 1 : 0.55 }}>
          <input
            type="checkbox"
            checked={granularity === "daily" && activeTradingOnly}
            disabled={granularity !== "daily"}
            onChange={(e) =>
              updateRevenueUrl({
                active_trading_days_only: e.target.checked ? true : undefined,
              })
            }
          />
          <span>Active trading days only (daily)</span>
        </label>
      </FilterBar>

      {viewPhase === "invalid_range" ? (
        <NoticeBanner
          tone="danger"
          action={
            <button type="button" className="dl-btn" onClick={resetFilters}>
              Reset filters
            </button>
          }
        >
          <strong>Invalid Date Range:</strong> Start date ({startDate}) must be on or before end
          date ({endDate}). Clear or correct the date bounds to query commercial revenue.
        </NoticeBanner>
      ) : viewPhase === "loading" ? (
        <LoadingState message="Loading commercial revenue time series..." />
      ) : viewPhase === "error" ? (
        <ErrorState
          title="Unable to load Revenue Timeseries"
          message={tsQuery.error ?? "Unable to load commercial revenue time series."}
          onRetry={tsQuery.retry}
        />
      ) : viewPhase === "empty" ? (
        <EmptyState
          title="No revenue observations match the current filter range"
          message="Try widening start/end dates or enabling partial periods."
          action={
            hasFilters ? (
              <button type="button" className="dl-btn" onClick={resetFilters}>
                Reset filters
              </button>
            ) : null
          }
        />
      ) : tsData ? (
        <>
          <section aria-label="Filtered period totals" className="dl-kpi-grid">
            <KpiCard
              tone="primary"
              label="Period Gross Merchandise Sales"
              value={formatGbp(tsData.totals.total_gross_merchandise_sales)}
              subtext={`${formatInteger(tsData.totals.total_commercial_orders)} commercial paid orders`}
            />
            <KpiCard
              tone="secondary"
              label="Period Net Merchandise Revenue"
              value={formatGbp(tsData.totals.total_net_merchandise_revenue)}
              subtext={`Lens 1 AOV: ${formatGbp(tsData.totals.period_lens1_aov)} · Lens 2 AOV: ${formatGbp(tsData.totals.period_lens2_aov)}`}
            />
            <KpiCard
              tone="danger"
              label="Period C-Cancellation Exposure"
              value={formatGbp(tsData.totals.total_merchandise_cancellation_value)}
              subtext={`Period cancellation rate: ${formatPercent(tsData.totals.period_cancellation_rate, 2)}`}
            />
            <KpiCard
              label="Identified vs Guest Orders (Period)"
              value={`${formatInteger(tsData.totals.total_qualifying_orders)} / ${formatInteger(tsData.totals.total_unidentified_orders)}`}
              subtext={`ID GMS: ${formatGbp(tsData.totals.total_identified_gross_merchandise_sales)}`}
            />
          </section>

          <ChartCard
            title="Commercial Revenue & Activity Trend"
            subtitle={
              granularity === "monthly"
                ? "Monthly Lens 1 GMS/Net Revenue and Lens 2 active customer trend"
                : "Daily commercial performance (closed calendar days retained unless filtered)"
            }
            actions={
              <div className="dl-segmented" role="group" aria-label="Chart metric selector">
                <button
                  type="button"
                  aria-pressed={metricView === "revenue"}
                  onClick={() => updateRevenueUrl({ view: undefined })}
                >
                  Revenue (£)
                </button>
                <button
                  type="button"
                  aria-pressed={metricView === "cancellations"}
                  onClick={() => updateRevenueUrl({ view: "cancellations" })}
                >
                  C-Cancels (£)
                </button>
                <button
                  type="button"
                  aria-pressed={metricView === "volume"}
                  onClick={() => updateRevenueUrl({ view: "volume" })}
                >
                  Orders &amp; Buyers
                </button>
              </div>
            }
            footer="Scales anchor at zero. Dashed/hollow circle markers denote partial truncated periods (e.g. 2011-12 ending 2011-12-09 12:50 UTC)."
          >
            <SvgTimeSeriesChart
              ariaLabel="Commercial time series chart"
              points={chartPoints}
              series={seriesConfig}
              formatValue={formatChartVal}
              formatTick={formatChartTick}
            />
          </ChartCard>
        </>
      ) : null}

      {seasonalityQuery.loading ? (
        <LoadingState message="Loading YoY and weekday seasonality benchmarks..." />
      ) : seasonalityQuery.error ? (
        <ErrorState
          title="Unable to load Seasonality Summary"
          message={seasonalityQuery.error}
          onRetry={seasonalityQuery.retry}
        />
      ) : seasData ? (
        <div className="dl-two-col">
          <ChartCard
            title="Weekday Open-Day Commercial Seasonality"
            subtitle="Average Gross Merchandise Sales per open trading day across full months"
            footer="Closed days (0 active days, e.g. Saturdays in Online Retail II) are explicitly shown muted at £0 rather than omitted."
          >
            <SvgBarChart
              ariaLabel="Average GMS per open day across weekdays"
              data={weekdayBars}
              formatValue={formatGbp}
              formatTick={formatCompactGbp}
            />
          </ChartCard>

          <ChartCard
            title="Full-Month YoY & Peak/Trough Summary"
            subtitle={`Comparable Jan–Nov full months (${formatInteger(seasData.full_months_count)} full, ${formatInteger(seasData.partial_months_count)} partial excluded from YoY comparisons)`}
          >
            <div className="dl-kpi-grid">
              <KpiCard
                tone="primary"
                label="Jan–Nov YoY GMS Change"
                value={
                  seasData.jan_nov_yoy_gms_pct !== null
                    ? `${seasData.jan_nov_yoy_gms_pct > 0 ? "+" : ""}${formatPercent(seasData.jan_nov_yoy_gms_pct, 1)}`
                    : "—"
                }
                subtext={`2010: ${formatGbp(seasData.jan_nov_2010_gms)} -> 2011: ${formatGbp(seasData.jan_nov_2011_gms)} (${formatGbp(seasData.jan_nov_yoy_gms_change)})`}
              />
              <KpiCard
                tone="secondary"
                label="Q4 (Sep–Nov) Surge Comparison"
                value={formatGbp(seasData.q4_sep_nov_2011_gms)}
                subtext={`2011 Q4 Sep–Nov vs 2010 Q4 Sep–Nov: ${formatGbp(seasData.q4_sep_nov_2010_gms)}`}
              />
              <KpiCard
                label="Peak Full Month"
                value={seasData.peak_month ?? "—"}
                subtext={`GMS: ${formatGbp(seasData.peak_month_gms)}`}
              />
              <KpiCard
                label="Trough Full Month"
                value={seasData.trough_full_month ?? "—"}
                subtext={`GMS: ${formatGbp(seasData.trough_full_month_gms)} · Jan–Nov orders ${formatInteger(seasData.jan_nov_2010_orders)} -> ${formatInteger(seasData.jan_nov_2011_orders)}`}
              />
            </div>
          </ChartCard>
        </div>
      ) : null}

      {tsData && tsData.items.length > 0 ? (
        <ChartCard
          title="Period Ledger Breakdown"
          subtitle={`Showing ${formatInteger(tsData.items.length)} returned ${tsData.granularity} rows`}
        >
          <DataTable
            caption="Filtered commercial revenue period breakdown"
            columns={REVENUE_COLUMNS}
            rows={tsData.items}
            getRowKey={(r) => `${r.period_date}-${r.year_month}`}
          />
        </ChartCard>
      ) : null}
    </>
  );
}
