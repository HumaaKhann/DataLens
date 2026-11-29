/** Task 8.5 Cohort Retention Explorer using /cohorts/retention, /{cohort}, & /monthly-retention. */

import { CohortHeatmap } from "../components/charts/CohortHeatmap";
import { SvgBarChart, type BarDatum } from "../components/charts/SvgBarChart";
import {
  SvgTimeSeriesChart,
  type TimeSeriesPointDatum,
} from "../components/charts/SvgTimeSeriesChart";
import { ChartCard } from "../components/ui/ChartCard";
import { DataTable, type TableColumn } from "../components/ui/DataTable";
import { FilterBar } from "../components/ui/FilterBar";
import { KpiCard } from "../components/ui/KpiCard";
import { PageHeader } from "../components/ui/PageHeader";
import { EmptyState, ErrorState, LoadingState, NoticeBanner } from "../components/ui/StateBanner";
import { useApiQuery } from "../hooks/useApiQuery";
import {
  fetchCohortDetail,
  fetchCohortRetention,
  fetchMonthlyRetention,
} from "../services/apiClient";
import type {
  CohortDetailResponse,
  CohortRetentionCell,
  CohortRetentionResponse,
  MonthlyRetentionPoint,
  MonthlyRetentionResponse,
} from "../types/api";
import { formatCompactNumber, formatGbp, formatInteger, formatPercent } from "../utils/format";
import { buildSearchString, readSearchParamBool, readSearchParamString } from "../utils/urlState";
import { resolveCohortViewPhase } from "../utils/viewState";

interface CohortsPageProps {
  readonly search?: string;
  readonly onSyncSearch?: (nextSearch: string, mode?: "replace" | "push") => void;
}

const TRAJECTORY_COLUMNS: readonly TableColumn<CohortRetentionCell>[] = [
  {
    key: "idx",
    header: "Horizon",
    render: (c) => <span className="tabular">M{c.period_index}</span>,
  },
  {
    key: "period",
    header: "Calendar Month",
    render: (c) => (
      <span className="tabular">
        {c.period_year_month}
        {c.is_partial_period ? " (Partial)" : ""}
      </span>
    ),
  },
  {
    key: "retained",
    header: "Retained Buyers",
    align: "right",
    render: (c) => formatInteger(c.retained_customers),
  },
  {
    key: "rate",
    header: "Retention Rate",
    align: "right",
    render: (c) => formatPercent(c.cohort_retention_rate, 1),
  },
  {
    key: "orders",
    header: "Orders",
    align: "right",
    render: (c) => formatInteger(c.cohort_period_orders),
  },
  {
    key: "gms",
    header: "Cohort GMS",
    align: "right",
    render: (c) => formatGbp(c.cohort_period_gross_merch_revenue),
  },
  {
    key: "aov",
    header: "Period AOV",
    align: "right",
    render: (c) => formatGbp(c.cohort_period_aov),
  },
];

const MONTHLY_RET_COLUMNS: readonly TableColumn<MonthlyRetentionPoint>[] = [
  {
    key: "month",
    header: "Month",
    render: (m) => (
      <span className="tabular">
        {m.year_month}
        {m.is_partial_period ? " (Partial)" : ""}
      </span>
    ),
  },
  {
    key: "active",
    header: "Active Buyers (L2)",
    align: "right",
    render: (m) => formatInteger(m.active_qualifying_customers),
  },
  {
    key: "new",
    header: "New Buyers",
    align: "right",
    render: (m) => formatInteger(m.new_qualifying_customers),
  },
  {
    key: "ret",
    header: "Returning Buyers",
    align: "right",
    render: (m) => formatInteger(m.returning_qualifying_customers),
  },
  {
    key: "mom",
    header: "MoM Retention",
    align: "right",
    render: (m) => formatPercent(m.mom_retention_rate, 1),
  },
  {
    key: "share",
    header: "Returning Share",
    align: "right",
    render: (m) => formatPercent(m.returning_customer_share, 1),
  },
  {
    key: "r90",
    header: "Trailing 90d Active",
    align: "right",
    render: (m) => formatInteger(m.trailing_90d_active_customers),
  },
];

export function CohortsPage({ search = "", onSyncSearch = () => {} }: CohortsPageProps) {
  const cohortStart = readSearchParamString(search, "cohort_start", "");
  const cohortEnd = readSearchParamString(search, "cohort_end", "");
  const maxPeriodIndex = readSearchParamString(search, "max_period_index", "12");
  const includePartial = readSearchParamBool(search, "include_partial", false);
  const excludeLaunchCohort = readSearchParamBool(search, "exclude_left_censored_2009_12", false);
  const selectedCohortParam = readSearchParamString(search, "cohort", "");
  const selectedCohort = selectedCohortParam || null;

  const updateCohortUrl = (
    overrides: Readonly<Record<string, string | number | boolean | undefined | null>>,
    mode: "replace" | "push" = "replace",
  ) => {
    const merged: Record<string, string | number | boolean | undefined | null> = {
      cohort_start: cohortStart || undefined,
      cohort_end: cohortEnd || undefined,
      max_period_index: maxPeriodIndex === "12" ? undefined : maxPeriodIndex,
      include_partial: includePartial ? true : undefined,
      exclude_left_censored_2009_12: excludeLaunchCohort ? true : undefined,
      cohort: selectedCohort || undefined,
      ...overrides,
    };
    onSyncSearch(buildSearchString(merged), mode);
  };

  const hasInvalidCohortRange = Boolean(cohortStart && cohortEnd && cohortStart > cohortEnd);
  const parsedMaxPeriod = maxPeriodIndex === "all" ? undefined : Number(maxPeriodIndex);
  const hasFilters = Boolean(
    cohortStart || cohortEnd || maxPeriodIndex !== "12" || includePartial || excludeLaunchCohort,
  );

  const retentionKey = JSON.stringify({
    cohortStart,
    cohortEnd,
    maxPeriodIndex,
    includePartial,
    excludeLaunchCohort,
  });

  const retentionQuery = useApiQuery<CohortRetentionResponse>(
    (signal) =>
      fetchCohortRetention(
        {
          cohort_start: cohortStart || undefined,
          cohort_end: cohortEnd || undefined,
          max_period_index: parsedMaxPeriod,
          include_partial: includePartial,
          exclude_left_censored_2009_12: excludeLaunchCohort,
        },
        { signal },
      ),
    `cohort-retention:${retentionKey}`,
    !hasInvalidCohortRange,
  );

  const monthlyQuery = useApiQuery<MonthlyRetentionResponse>(
    (signal) => fetchMonthlyRetention({ include_partial: includePartial }, { signal }),
    `monthly-retention:${includePartial}`,
  );

  const retentionData = !hasInvalidCohortRange ? retentionQuery.data : null;
  const viewPhase = resolveCohortViewPhase({
    hasInvalidCohortRange,
    loading: retentionQuery.loading,
    error: retentionQuery.error,
    cohortCount: retentionData?.cohorts.length ?? 0,
  });
  const availableCohorts = viewPhase === "ready" && retentionData ? retentionData.cohorts : [];
  const effectiveSelectedCohort =
    viewPhase === "ready" && availableCohorts.length > 0
      ? selectedCohort && availableCohorts.some((c) => c.cohort_year_month === selectedCohort)
        ? selectedCohort
        : (availableCohorts[0]?.cohort_year_month ?? null)
      : null;

  const detailQuery = useApiQuery<CohortDetailResponse>(
    (signal) => fetchCohortDetail(effectiveSelectedCohort!, { includePartial }, { signal }),
    `cohort-detail:${effectiveSelectedCohort ?? "none"}:${includePartial}`,
    Boolean(effectiveSelectedCohort) && viewPhase === "ready",
  );

  const resetFilters = () => {
    onSyncSearch(buildSearchString({ cohort: selectedCohort || undefined }), "replace");
  };

  const horizonBars: BarDatum[] = (retentionData?.horizon_summary ?? []).map((h) => ({
    id: `M${h.period_index}`,
    label: `Month M${h.period_index} (${h.cohorts_observed} cohorts observed)`,
    shortLabel: `M${h.period_index}`,
    value: (h.weighted_retention_rate ?? 0) * 100,
    secondaryLabel: `${formatInteger(h.total_retained_customers)} / ${formatInteger(h.total_cohort_size)} buyers retained`,
    color: h.period_index === 0 ? "#1e3a8a" : "var(--dl-chart-1)",
  }));

  const monthlySeriesPoints: TimeSeriesPointDatum[] = (monthlyQuery.data?.items ?? []).map((m) => ({
    id: m.year_month,
    label: m.year_month,
    axisLabel: m.year_month,
    isPartial: m.is_partial_period,
    values: {
      active: m.active_qualifying_customers,
      returning: m.returning_qualifying_customers,
      newBuyers: m.new_qualifying_customers,
      r90: m.trailing_90d_active_customers,
    },
  }));

  return (
    <>
      <PageHeader
        eyebrow="Phase 8 · Acquisition Cohorts & Retention"
        title="Cohort Retention Explorer"
        subtitle="Lens 2 identified-buyer acquisition cohorts tracked monthly from initial paid purchase (M0) through M+n retention horizons."
        meta={
          retentionData ? (
            <>
              <span className="dl-badge dl-badge-info tabular">
                {formatInteger(retentionData.distinct_cohorts)} cohorts
              </span>
              <span className="dl-badge tabular">
                {formatInteger(retentionData.returned_cells)} /{" "}
                {formatInteger(retentionData.total_cells)} matrix cells
              </span>
              {retentionData.truncated ? (
                <span className="dl-badge dl-badge-danger">Truncated at row limit</span>
              ) : null}
            </>
          ) : null
        }
      />

      <FilterBar
        label="Cohort retention filters"
        onReset={resetFilters}
        resetDisabled={!hasFilters}
      >
        <div className="dl-field">
          <label htmlFor="cohort-start">Cohort start (YYYY-MM)</label>
          <input
            id="cohort-start"
            type="month"
            className="dl-input"
            value={cohortStart}
            onChange={(e) => updateCohortUrl({ cohort_start: e.target.value || undefined })}
          />
        </div>

        <div className="dl-field">
          <label htmlFor="cohort-end">Cohort end (YYYY-MM)</label>
          <input
            id="cohort-end"
            type="month"
            className="dl-input"
            value={cohortEnd}
            onChange={(e) => updateCohortUrl({ cohort_end: e.target.value || undefined })}
          />
        </div>

        <div className="dl-field">
          <label htmlFor="cohort-max-horizon">Max horizon (M0..Mn)</label>
          <select
            id="cohort-max-horizon"
            className="dl-select"
            value={maxPeriodIndex}
            onChange={(e) =>
              updateCohortUrl({
                max_period_index: e.target.value === "12" ? undefined : e.target.value,
              })
            }
          >
            <option value="3">Up to M3</option>
            <option value="6">Up to M6</option>
            <option value="12">Up to M12</option>
            <option value="18">Up to M18</option>
            <option value="24">Up to M24</option>
            <option value="all">All observed horizons</option>
          </select>
        </div>

        <label className="dl-check">
          <input
            type="checkbox"
            checked={includePartial}
            onChange={(e) =>
              updateCohortUrl({ include_partial: e.target.checked ? true : undefined })
            }
          />
          <span>Include partial 2011-12 observations</span>
        </label>

        <label className="dl-check">
          <input
            type="checkbox"
            checked={excludeLaunchCohort}
            onChange={(e) =>
              updateCohortUrl({
                exclude_left_censored_2009_12: e.target.checked ? true : undefined,
              })
            }
          />
          <span>Exclude left-censored 2009-12 launch cohort</span>
        </label>
      </FilterBar>

      {viewPhase === "ready" && retentionData?.left_censored_2009_12_disclosed ? (
        <NoticeBanner tone="info">
          <strong>Left-Censoring Disclosure:</strong> Cohort <code>2009-12</code> is tagged
          left-censored (<code>LC</code>) because buyers ordering in December 2009 may have prior
          history before the dataset start date. Toggle &ldquo;Exclude left-censored 2009-12&rdquo;
          to isolate post-launch acquisitions.
        </NoticeBanner>
      ) : null}

      {viewPhase === "ready" && retentionData?.truncated ? (
        <NoticeBanner tone="warning">
          <strong>Matrix Truncated at Query Cap:</strong> Showing{" "}
          <span className="tabular">{formatInteger(retentionData.returned_cells)}</span> of{" "}
          <span className="tabular">{formatInteger(retentionData.total_cells)}</span> total cells
          across <span className="tabular">{formatInteger(retentionData.distinct_cohorts)}</span>{" "}
          cohorts. Narrow <code>cohort_start..cohort_end</code> or reduce Max Horizon to inspect
          every cell.
        </NoticeBanner>
      ) : null}

      {viewPhase === "invalid_range" ? (
        <NoticeBanner
          tone="danger"
          action={
            <button type="button" className="dl-btn" onClick={resetFilters}>
              Reset filters
            </button>
          }
        >
          <strong>Invalid Cohort Range:</strong> Start cohort ({cohortStart}) must be on or before
          end cohort ({cohortEnd}). Clear or correct the cohort bounds to view retention data.
        </NoticeBanner>
      ) : viewPhase === "loading" ? (
        <LoadingState message="Loading acquisition cohort retention matrix..." />
      ) : viewPhase === "error" ? (
        <ErrorState
          title="Unable to load Cohort Retention Matrix"
          message={retentionQuery.error ?? "Unable to load acquisition cohort retention matrix."}
          onRetry={retentionQuery.retry}
        />
      ) : viewPhase === "empty" ? (
        <EmptyState
          title="No cohorts match the selected filters"
          message="Adjust the cohort month window or re-include the 2009-12 cohort."
          action={
            hasFilters ? (
              <button type="button" className="dl-btn" onClick={resetFilters}>
                Reset filters
              </button>
            ) : null
          }
        />
      ) : retentionData ? (
        <>
          <ChartCard
            title="Cohort Retention Matrix Heatmap"
            subtitle="Percentage of cohort_size active at M+n months after initial qualifying purchase. Dash (—) indicates future unobserved months; dashed border indicates partial 2011-12."
            footer="Hover or focus any cell for exact buyer counts and GMS; click any cohort row or cell to inspect its full retention trajectory below."
          >
            <CohortHeatmap
              cohorts={retentionData.cohorts}
              cells={retentionData.cells}
              selectedCohort={effectiveSelectedCohort}
              onSelectCohort={(cohortYm) => updateCohortUrl({ cohort: cohortYm }, "push")}
            />
          </ChartCard>

          <div className="dl-two-col">
            <ChartCard
              title="Weighted Horizon Retention Curve"
              subtitle="Pooled retained buyers divided by observed baseline cohort sizes at each M+n horizon"
              footer="Weighted rates avoid equal-weighting tiny cohorts and strictly exclude unobserved right-censored future horizons."
            >
              <SvgBarChart
                ariaLabel="Weighted retention percentage across cohort month horizons"
                data={horizonBars}
                formatValue={(pct) => `${pct.toFixed(1)}%`}
                formatTick={(pct) => `${pct.toFixed(0)}%`}
              />
            </ChartCard>

            <ChartCard
              title={
                effectiveSelectedCohort
                  ? `Cohort Drilldown: ${effectiveSelectedCohort}`
                  : "Cohort Drilldown"
              }
              subtitle="Single-cohort trajectory from GET /api/v1/cohorts/{cohort_year_month}"
              actions={
                availableCohorts.length > 0 ? (
                  <div className="dl-field">
                    <label htmlFor="cohort-detail-select" className="sr-only">
                      Select cohort for detail inspection
                    </label>
                    <select
                      id="cohort-detail-select"
                      className="dl-select"
                      value={effectiveSelectedCohort ?? ""}
                      onChange={(e) =>
                        updateCohortUrl({ cohort: e.target.value || undefined }, "push")
                      }
                    >
                      {availableCohorts.map((c) => (
                        <option key={c.cohort_year_month} value={c.cohort_year_month}>
                          {c.cohort_year_month} ({formatInteger(c.cohort_size)} buyers)
                        </option>
                      ))}
                    </select>
                  </div>
                ) : null
              }
            >
              {detailQuery.loading ? (
                <LoadingState message={`Loading trajectory for ${effectiveSelectedCohort}...`} />
              ) : detailQuery.error ? (
                <ErrorState
                  title="Failed to load cohort detail"
                  message={detailQuery.error}
                  onRetry={detailQuery.retry}
                />
              ) : detailQuery.data ? (
                <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
                  <div className="dl-kpi-grid">
                    <KpiCard
                      tone="primary"
                      label="Baseline Size (M0)"
                      value={formatInteger(detailQuery.data.summary.cohort_size)}
                      subtext={`Lifetime GMS: ${formatGbp(detailQuery.data.summary.total_gross_merch_revenue)}`}
                    />
                    <KpiCard
                      label="M1 / M3 / M6 / M12 Retention"
                      value={`${formatPercent(detailQuery.data.summary.m1_retention_rate, 1)} / ${formatPercent(detailQuery.data.summary.m3_retention_rate, 1)}`}
                      subtext={`M6: ${formatPercent(detailQuery.data.summary.m6_retention_rate, 1)} · M12: ${formatPercent(detailQuery.data.summary.m12_retention_rate, 1)}`}
                    />
                  </div>
                  <DataTable
                    caption={`Trajectory for cohort ${detailQuery.data.summary.cohort_year_month}`}
                    columns={TRAJECTORY_COLUMNS}
                    rows={detailQuery.data.trajectory}
                    getRowKey={(c) => `${c.cohort_year_month}-${c.period_index}`}
                  />
                </div>
              ) : null}
            </ChartCard>
          </div>
        </>
      ) : null}

      {monthlyQuery.loading ? (
        <LoadingState message="Loading monthly active and rolling 90-day retention series..." />
      ) : monthlyQuery.error ? (
        <ErrorState
          title="Unable to load Monthly Retention"
          message={monthlyQuery.error}
          onRetry={monthlyQuery.retry}
        />
      ) : monthlyQuery.data && monthlyQuery.data.items.length > 0 ? (
        <>
          <ChartCard
            title="Monthly Active, Returning & Trailing 90-Day Buyers"
            subtitle="Calendar-month Lens 2 customer composition synced with the Partial Period toggle"
            footer="Trailing 90-day active count tracks recent purchasing recency and does not redefine permanent churn."
          >
            <SvgTimeSeriesChart
              ariaLabel="Monthly active, returning, new, and trailing 90-day qualifying customers"
              points={monthlySeriesPoints}
              series={[
                { key: "r90", label: "Trailing 90d Active", color: "var(--dl-chart-1)" },
                {
                  key: "active",
                  label: "Monthly Active Buyers",
                  color: "var(--dl-chart-2)",
                },
                {
                  key: "returning",
                  label: "Returning Buyers",
                  color: "var(--dl-chart-4)",
                  dashed: true,
                },
                {
                  key: "newBuyers",
                  label: "New Cohort Buyers",
                  color: "var(--dl-chart-5)",
                  dashed: true,
                },
              ]}
              formatValue={formatInteger}
              formatTick={formatCompactNumber}
            />
          </ChartCard>

          <ChartCard
            title="Monthly Retention & Returning Share Ledger"
            subtitle={`${formatInteger(monthlyQuery.data.total_months)} calendar months returned from GET /api/v1/cohorts/monthly-retention`}
          >
            <DataTable
              caption="Monthly customer retention and trailing 90-day active breakdown"
              columns={MONTHLY_RET_COLUMNS}
              rows={monthlyQuery.data.items}
              getRowKey={(m) => m.year_month}
            />
          </ChartCard>
        </>
      ) : null}
    </>
  );
}
