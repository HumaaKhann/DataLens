/** Task 8.3 Executive Overview view connected directly to GET /api/v1/overview. */

import { SvgBarChart, type BarDatum } from "../components/charts/SvgBarChart";
import { ChartCard } from "../components/ui/ChartCard";
import { DataTable, type TableColumn } from "../components/ui/DataTable";
import { KpiCard } from "../components/ui/KpiCard";
import { PageHeader } from "../components/ui/PageHeader";
import { EmptyState, ErrorState, LoadingState, NoticeBanner } from "../components/ui/StateBanner";
import { useApiQuery } from "../hooks/useApiQuery";
import { fetchOverview } from "../services/apiClient";
import type { OverviewResponse } from "../types/api";
import {
  formatCompactGbp,
  formatGbp,
  formatInteger,
  formatIsoDate,
  formatPercent,
  formatTimestampUtc,
} from "../utils/format";

interface LedgerRow {
  readonly component: string;
  readonly lensOrScope: string;
  readonly amount: number;
  readonly lineOrOrderNote: string;
}

const LEDGER_COLUMNS: readonly TableColumn<LedgerRow>[] = [
  { key: "component", header: "Ledger Component", render: (r) => r.component },
  { key: "scope", header: "Analytical Scope", render: (r) => r.lensOrScope },
  {
    key: "amount",
    header: "Value (GBP)",
    align: "right",
    render: (r) => formatGbp(r.amount),
  },
  { key: "note", header: "Supporting Volume / Context", render: (r) => r.lineOrOrderNote },
];

export function OverviewPage() {
  const { data, loading, error, retry } = useApiQuery<OverviewResponse>(
    (signal) => fetchOverview({ signal }),
    "executive-overview",
  );

  if (loading) {
    return (
      <>
        <PageHeader
          eyebrow="Phase 8 · Executive Summary"
          title="Executive Overview"
          subtitle="Consolidated Lens 1 transaction reporting and Lens 2 identified-customer performance."
        />
        <LoadingState message="Loading executive overview KPIs from Phase 4 analytical marts..." />
      </>
    );
  }

  if (error) {
    return (
      <>
        <PageHeader
          eyebrow="Phase 8 · Executive Summary"
          title="Executive Overview"
          subtitle="Consolidated Lens 1 transaction reporting and Lens 2 identified-customer performance."
        />
        <ErrorState title="Failed to load Executive Overview" message={error} onRetry={retry} />
      </>
    );
  }

  if (!data) {
    return (
      <>
        <PageHeader
          eyebrow="Phase 8 · Executive Summary"
          title="Executive Overview"
          subtitle="Consolidated Lens 1 transaction reporting and Lens 2 identified-customer performance."
        />
        <EmptyState
          title="No executive overview summary available"
          message="Verify that analytical marts have completed a refresh run."
        />
      </>
    );
  }

  const bridgeBars: BarDatum[] = [
    {
      id: "gms",
      label: "Lens 1 Gross Merchandise Sales",
      shortLabel: "Gross (L1)",
      value: data.gross_merchandise_sales,
      secondaryLabel: `${formatInteger(data.commercial_order_count)} paid invoices`,
      color: "var(--dl-chart-1)",
    },
    {
      id: "cancel",
      label: "C-Cancellation Exposure (Negative Offset)",
      shortLabel: "C-Cancels",
      value: -data.merchandise_cancellation_value,
      secondaryLabel: `${formatPercent(data.merchandise_cancellation_rate, 2)} of GMS across ${formatInteger(data.merchandise_cancellation_invoice_count)} C-invoices`,
      color: "var(--dl-chart-3)",
    },
    {
      id: "net",
      label: "Lens 1 Net Merchandise Revenue",
      shortLabel: "Net Rev (L1)",
      value: data.net_merchandise_revenue,
      secondaryLabel: "Gross merchandise sales minus C-cancellation exposure",
      color: "var(--dl-chart-2)",
    },
    {
      id: "id-net",
      label: "Identified Net Merchandise Revenue (Lens 2 Scope)",
      shortLabel: "ID Net (L2)",
      value: data.identified_net_merchandise_revenue,
      secondaryLabel: `${formatInteger(data.qualifying_customer_count)} qualifying buyers`,
      color: "#2563eb",
    },
    {
      id: "guest",
      label: "Guest / Unidentified Gross Sales",
      shortLabel: "Guest GMS",
      value: data.unidentified_gross_merchandise_sales,
      secondaryLabel: `${formatPercent(data.unidentified_commercial_value_share, 1)} of Lens 1 GMS`,
      color: "var(--dl-chart-5)",
    },
  ];

  const identifiedGmsShare =
    data.gross_merchandise_sales > 0
      ? data.identified_gross_merchandise_sales / data.gross_merchandise_sales
      : null;

  const ledgerRows: LedgerRow[] = [
    {
      component: "Gross Merchandise Sales (GMS)",
      lensOrScope: "Lens 1 Commercial Paid",
      amount: data.gross_merchandise_sales,
      lineOrOrderNote: `${formatInteger(data.commercial_line_count)} lines across ${formatInteger(data.commercial_order_count)} orders`,
    },
    {
      component: "Merchandise C-Cancellation Value",
      lensOrScope: "Lens 1 C* Invoices (shown negative)",
      amount: -data.merchandise_cancellation_value,
      lineOrOrderNote: `${formatInteger(data.merchandise_cancellation_invoice_count)} C-invoices (${formatPercent(data.merchandise_cancellation_rate, 2)})`,
    },
    {
      component: "Net Merchandise Revenue",
      lensOrScope: "Lens 1 Commercial Net",
      amount: data.net_merchandise_revenue,
      lineOrOrderNote: "GMS minus unlinked C-cancellation exposure",
    },
    {
      component: "Operational Charges (Net of Ops Cancels)",
      lensOrScope: "Non-Merchandise (POST / DOT / M)",
      amount: data.operational_charge_value - data.operational_cancellation_value,
      lineOrOrderNote: `Paid ${formatGbp(data.operational_charge_value)} · Cancels ${formatGbp(data.operational_cancellation_value)}`,
    },
    {
      component: "Positive Cancellation Exceptions",
      lensOrScope: "C* Positive Value Anomalies",
      amount: data.positive_cancel_exception_value,
      lineOrOrderNote: "Explicitly isolated from commercial GMS",
    },
    {
      component: "Excluded Bad-Debt Adjustments",
      lensOrScope: "Invoice Prefix A*",
      amount: data.excluded_bad_debt_value,
      lineOrOrderNote: "Audit-excluded without automatic revenue offset",
    },
    {
      component: "Excluded Test Records",
      lensOrScope: "Non-Commercial Test Lines",
      amount: data.excluded_test_value,
      lineOrOrderNote: "Excluded from Lens 1 and Lens 2 reporting",
    },
    {
      component: "Total Deduped Fact Ledger Value",
      lensOrScope: "Full Core Fact Audit Sum",
      amount: data.total_fact_line_value,
      lineOrOrderNote: `${formatInteger(data.deduped_fact_lines)} deduped rows (${formatInteger(data.nominal_price_line_count)} nominal/sub-penny lines)`,
    },
  ];

  return (
    <>
      <PageHeader
        eyebrow="Phase 8 · Executive Summary"
        title="Executive Overview"
        subtitle="Audit-reconciled commercial performance separating Lens 1 all-transaction GMS from Lens 2 identified buyer behavior."
        meta={
          <>
            <span className="dl-badge dl-badge-info tabular">
              Window: {formatIsoDate(data.min_calendar_date)} to{" "}
              {formatIsoDate(data.max_calendar_date)}
            </span>
            <span className="dl-badge tabular">
              {formatInteger(data.active_trading_day_count)} /{" "}
              {formatInteger(data.calendar_day_count)} active trading days
            </span>
            {data.partial_final_day_disclosed ? (
              <span className="dl-badge dl-badge-warn tabular">
                Cutoff: {formatTimestampUtc(data.max_invoice_timestamp)}
              </span>
            ) : null}
          </>
        }
      />

      {data.partial_final_day_disclosed ? (
        <NoticeBanner tone="warning">
          <strong>Partial Final Day Disclosed:</strong> Dataset stops at{" "}
          <span className="tabular">{formatTimestampUtc(data.max_invoice_timestamp)}</span>.
          Full-period revenue and cohort filters can isolate complete months via the explorer tabs.
        </NoticeBanner>
      ) : null}

      <section aria-label="Primary executive key performance indicators" className="dl-kpi-grid">
        <KpiCard
          tone="primary"
          label="Gross Merchandise Sales (Lens 1)"
          value={formatGbp(data.gross_merchandise_sales)}
          subtext={`${formatInteger(data.commercial_order_count)} commercial orders · ${formatInteger(data.commercial_line_count)} lines`}
        />
        <KpiCard
          tone="secondary"
          label="Net Merchandise Revenue (Lens 1)"
          value={formatGbp(data.net_merchandise_revenue)}
          subtext={`C-Cancels: ${formatGbp(data.merchandise_cancellation_value)} (${formatPercent(data.merchandise_cancellation_rate, 2)})`}
        />
        <KpiCard
          tone="primary"
          label="Qualifying Buyers (Lens 2)"
          value={formatInteger(data.qualifying_customer_count)}
          subtext={`${formatInteger(data.repeat_qualifying_customers)} repeat (${formatPercent(data.lifetime_repeat_purchase_rate, 1)}) · ${formatInteger(data.identified_customer_count)} total IDs`}
        />
        <KpiCard
          label="Order AOV (Lens 1 vs Lens 2)"
          value={`${formatGbp(data.lens1_merchandise_aov)} / ${formatGbp(data.lens2_qualifying_aov)}`}
          subtext={`Lens 1 all paid vs Lens 2 qualifying (${formatInteger(data.qualifying_order_count)} ID orders)`}
        />
        <KpiCard
          tone="warning"
          label="Trailing 90-Day Active Buyers"
          value={formatInteger(data.trailing_90d_active_customers_at_cutoff)}
          subtext="Lens 2 buyers ordering within 90 days of cutoff (distinct from permanent churn)"
        />
        <KpiCard
          label="Unidentified Guest Sales (Lens 1)"
          value={formatGbp(data.unidentified_gross_merchandise_sales)}
          subtext={`${formatPercent(data.unidentified_commercial_value_share, 1)} of GMS · ${formatPercent(data.unidentified_commercial_line_share, 1)} of lines`}
        />
      </section>

      <div className="dl-two-col">
        <ChartCard
          title="Merchandise Value Bridge & Lens Scope"
          subtitle="Lens 1 Gross -> C-Cancellation Offset -> Net Revenue vs Lens 2 Identified & Guest GMS"
          footer="C-prefixed invoices capture unlinked merchandise credit exposure rather than matched order-line returns."
        >
          <SvgBarChart
            ariaLabel="Executive revenue bridge comparing GMS, cancellation offset, net revenue, identified net revenue, and guest GMS"
            data={bridgeBars}
            formatValue={formatGbp}
            formatTick={formatCompactGbp}
          />
        </ChartCard>

        <ChartCard
          title="Customer & Channel Concentration Splits"
          subtitle="Direct shares reported from mart_executive_kpi_summary"
          footer={
            data.latest_mart_refresh_at_utc
              ? `Latest mart refresh: ${formatTimestampUtc(data.latest_mart_refresh_at_utc)} (${data.latest_mart_refresh_run_id ?? "run verified"})`
              : "Validated against active mart_refresh_runs snapshot."
          }
        >
          <div style={{ display: "flex", flexDirection: "column", gap: "1.15rem" }}>
            <div className="dl-prop-row">
              <div className="dl-prop-meta">
                <span>
                  <strong>GMS Identification Split</strong> (Identified vs Unidentified Guest)
                </span>
                <span className="tabular">
                  {formatPercent(identifiedGmsShare, 1)} ID ·{" "}
                  {formatPercent(data.unidentified_commercial_value_share, 1)} Guest
                </span>
              </div>
              <div className="dl-prop-track" aria-hidden="true">
                <div
                  style={{
                    width: `${Math.max(0, Math.min(100, (identifiedGmsShare ?? 0) * 100))}%`,
                    backgroundColor: "var(--dl-chart-1)",
                  }}
                />
                <div
                  style={{
                    width: `${Math.max(0, Math.min(100, (data.unidentified_commercial_value_share ?? 0) * 100))}%`,
                    backgroundColor: "var(--dl-chart-5)",
                  }}
                />
              </div>
              <span className="dl-kpi-sub tabular">
                Identified GMS: {formatGbp(data.identified_gross_merchandise_sales)} · Guest GMS:{" "}
                {formatGbp(data.unidentified_gross_merchandise_sales)}
              </span>
            </div>

            <div className="dl-prop-row">
              <div className="dl-prop-meta">
                <span>
                  <strong>Lens 2 Buyer Repeat Rate</strong> (2+ Paid Invoices vs Single-Order)
                </span>
                <span className="tabular">
                  {formatPercent(data.lifetime_repeat_purchase_rate, 1)} Repeat Buyers
                </span>
              </div>
              <div className="dl-prop-track" aria-hidden="true">
                <div
                  style={{
                    width: `${Math.max(0, Math.min(100, (data.lifetime_repeat_purchase_rate ?? 0) * 100))}%`,
                    backgroundColor: "var(--dl-chart-2)",
                  }}
                />
              </div>
              <span className="dl-kpi-sub tabular">
                {formatInteger(data.repeat_qualifying_customers)} repeat buyers generate{" "}
                {formatPercent(data.repeat_order_share, 1)} of Lens 2 qualifying orders vs{" "}
                {formatInteger(data.single_order_qualifying_customers)} single-order buyers.
              </span>
            </div>

            <div className="dl-prop-row">
              <div className="dl-prop-meta">
                <span>
                  <strong>Cancellation Exposure Rate</strong> (Lens 1 All vs Lens 2 Identified)
                </span>
                <span className="tabular">
                  {formatPercent(data.merchandise_cancellation_rate, 2)} Lens 1 ·{" "}
                  {formatPercent(data.identified_merchandise_cancellation_rate, 2)} Lens 2
                </span>
              </div>
              <span className="dl-kpi-sub tabular">
                Total cancellation invoices across all classes:{" "}
                {formatInteger(data.total_cancellation_invoice_count)} (Identified merch cancel
                value: {formatGbp(data.identified_merchandise_cancellation_value)}).
              </span>
            </div>
          </div>
        </ChartCard>
      </div>

      <ChartCard
        title="Audit Ledger Reconciliation Table"
        subtitle="Complete reconciliation across commercial merchandise, operational codes, bad debt, and test exclusions"
      >
        <DataTable
          caption="Audit ledger reconciliation"
          columns={LEDGER_COLUMNS}
          rows={ledgerRows}
          getRowKey={(r) => r.component}
        />
      </ChartCard>
    </>
  );
}
