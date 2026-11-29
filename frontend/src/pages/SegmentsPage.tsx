/** Task 8.8 Validated Customer Segment Builder & Phase 4/5 Retention Watchlist. */

import { useEffect, useRef, useState } from "react";

import { SvgBarChart, type BarDatum } from "../components/charts/SvgBarChart";
import { ChartCard } from "../components/ui/ChartCard";
import { DataTable, type TableColumn } from "../components/ui/DataTable";
import { KpiCard } from "../components/ui/KpiCard";
import { PageHeader } from "../components/ui/PageHeader";
import { PaginationBar } from "../components/ui/PaginationBar";
import { EmptyState, ErrorState, LoadingState, NoticeBanner } from "../components/ui/StateBanner";
import { useApiQuery } from "../hooks/useApiQuery";
import type { NavQueryParams } from "../hooks/useAppRoute";
import { fetchRfmSummary, fetchSegmentSchema, queryCustomerSegment } from "../services/apiClient";
import type {
  CustomerListItem,
  RfmSegmentSummaryItem,
  RfmSummaryResponse,
  SegmentBuilderSchemaResponse,
  SegmentFieldSpec,
  SegmentQueryRequest,
  SegmentQueryResponse,
} from "../types/api";
import type { AppRoute } from "../types/navigation";
import { formatCompactGbp, formatGbp, formatInteger, formatPercent } from "../utils/format";
import {
  buildSearchString,
  readSearchParamPositiveInt,
  readSearchParamString,
} from "../utils/urlState";
import {
  compileSegmentDraftRules,
  resolvePagedListViewPhase,
  type DraftSegmentRule,
  type SegmentOperator,
} from "../utils/viewState";

interface SegmentsPageProps {
  readonly search: string;
  readonly onSyncSearch: (nextSearch: string, mode?: "replace" | "push") => void;
  readonly onNavigate: (route: AppRoute, params?: NavQueryParams) => void;
}

type SegmentSortField = NonNullable<SegmentQueryRequest["sort_by"]>;

interface WatchlistPreset {
  readonly id: string;
  readonly title: string;
  readonly subtitle: string;
  readonly combinator: "and" | "or";
  readonly sortBy: SegmentSortField;
  readonly sortOrder: "asc" | "desc";
  readonly rules: readonly Omit<DraftSegmentRule, "id">[];
}

const WATCHLIST_PRESETS: readonly WatchlistPreset[] = [
  {
    id: "dormant_repeat",
    title: "Dormant Repeat Buyers (Trailing 90d+)",
    subtitle: "2+ paid invoices, trailing 90d purchase-inactive at cutoff, sorted by spend",
    combinator: "and",
    sortBy: "monetary_spend",
    sortOrder: "desc",
    rules: [
      { field: "is_active_trailing_90d_at_cutoff", operator: "eq", rawValue: "false" },
      { field: "is_repeat_customer_invoice", operator: "eq", rawValue: "true" },
    ],
  },
  {
    id: "high_value_lapsed",
    title: "High-Spend Lapsed (>90d Recency, ≥£500)",
    subtitle: "Established buyers with spend ≥ £500 and recency > 90 days",
    combinator: "and",
    sortBy: "monetary_spend",
    sortOrder: "desc",
    rules: [
      { field: "recency_days", operator: "gt", rawValue: "90" },
      { field: "monetary_spend", operator: "gte", rawValue: "500" },
    ],
  },
  {
    id: "cancel_exposed_repeat",
    title: "Cancellation-Exposed Repeat Buyers",
    subtitle: "Repeat accounts carrying C-cancellation value > £0",
    combinator: "and",
    sortBy: "identified_net_merchandise_revenue",
    sortOrder: "desc",
    rules: [
      { field: "is_repeat_customer_invoice", operator: "eq", rawValue: "true" },
      { field: "merchandise_cancellation_value", operator: "gt", rawValue: "0" },
    ],
  },
];

const DEFAULT_PRESET = WATCHLIST_PRESETS[0]!;

const VALID_SEGMENT_SORTS: readonly SegmentSortField[] = [
  "monetary_spend",
  "frequency_orders",
  "recency_days",
  "identified_net_merchandise_revenue",
  "rfm_score_sum",
  "customer_id",
];

function parseSegmentSort(raw: string): SegmentSortField {
  return (VALID_SEGMENT_SORTS as readonly string[]).includes(raw)
    ? (raw as SegmentSortField)
    : "monetary_spend";
}

function findPresetById(id: string): WatchlistPreset | undefined {
  return WATCHLIST_PRESETS.find((preset) => preset.id === id);
}

function parseSearchRules(search: string): {
  readonly drafts: DraftSegmentRule[];
  readonly invalidJson: boolean;
} {
  const raw = readSearchParamString(search, "rules", "");
  if (!raw) {
    const presetParam = readSearchParamString(search, "preset", "");
    const preset = presetParam ? findPresetById(presetParam) : undefined;
    return {
      drafts: preset
        ? preset.rules.map((r, idx) => ({ ...r, id: `preset-${preset.id}-${idx}` }))
        : [],
      invalidJson: false,
    };
  }
  try {
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) {
      return { drafts: [], invalidJson: true };
    }
    return {
      drafts: parsed
        .filter(
          (item): item is { f: string; o: string; v: string } =>
            Boolean(item) &&
            typeof item === "object" &&
            typeof (item as Record<string, unknown>).f === "string" &&
            typeof (item as Record<string, unknown>).o === "string" &&
            typeof (item as Record<string, unknown>).v === "string",
        )
        .map((item, idx) => ({
          id: `rule-${idx}`,
          field: item.f as SegmentFieldSpec["field"],
          operator: item.o as SegmentOperator,
          rawValue: item.v,
        })),
      invalidJson: false,
    };
  } catch {
    return { drafts: [], invalidJson: true };
  }
}

function encodeDraftRules(drafts: readonly DraftSegmentRule[]): string {
  return JSON.stringify(drafts.map((d) => ({ f: d.field, o: d.operator, v: d.rawValue })));
}

function defaultRawValueForSpec(spec: SegmentFieldSpec, op: SegmentOperator): string {
  if (op === "in" || op === "not_in") {
    return spec.value_type === "number" ? "1, 2" : "United Kingdom";
  }
  if (spec.value_type === "boolean") {
    return "true";
  }
  if (spec.value_type === "date") {
    return "2011-01-01";
  }
  if (spec.value_type === "number") {
    return "0";
  }
  return "United Kingdom";
}

export function SegmentsPage({ search, onSyncSearch, onNavigate }: SegmentsPageProps) {
  const combinator = readSearchParamString(search, "combinator", "and") === "or" ? "or" : "and";
  const sortBy = parseSegmentSort(readSearchParamString(search, "sort_by", "monetary_spend"));
  const sortOrder = readSearchParamString(search, "sort_order", "desc") === "asc" ? "asc" : "desc";
  const page = readSearchParamPositiveInt(search, "page", 1);
  const pageSize = readSearchParamPositiveInt(search, "page_size", 50);
  const activePresetParam = readSearchParamString(search, "preset", "");
  const activePresetObj = activePresetParam ? findPresetById(activePresetParam) : undefined;
  const { drafts: committedDrafts, invalidJson: hasInvalidRulesJson } = parseSearchRules(search);

  const [prevSearch, setPrevSearch] = useState(search);
  const [draftRules, setDraftRules] = useState<DraftSegmentRule[]>(committedDrafts);
  const [draftCombinator, setDraftCombinator] = useState<"and" | "or">(combinator);
  const resultsRef = useRef<HTMLElement | null>(null);
  const shouldScrollResultsRef = useRef(false);

  if (prevSearch !== search) {
    setPrevSearch(search);
    setDraftRules(committedDrafts);
    setDraftCombinator(combinator);
  }

  const schemaQuery = useApiQuery<SegmentBuilderSchemaResponse>(
    (signal) => fetchSegmentSchema({ signal }),
    "segments-schema",
  );
  const rfmQuery = useApiQuery<RfmSummaryResponse>(
    (signal) => fetchRfmSummary({ signal }),
    "segments-rfm-watchlist",
  );

  const schema = schemaQuery.data;
  const specByField = new Map<string, SegmentFieldSpec>();
  for (const fieldSpec of schema?.fields ?? []) {
    specByField.set(fieldSpec.field, fieldSpec);
  }

  // Compile BOTH committed URL rules (drives query) & draft form rules (shows inline validation)
  const compiledCommitted = schema
    ? compileSegmentDraftRules(
        committedDrafts,
        schema.fields,
        schema.max_in_list_items,
        schema.max_filters,
      )
    : { rules: [], errors: [] };

  const compiledDraft = schema
    ? compileSegmentDraftRules(
        draftRules,
        schema.fields,
        schema.max_in_list_items,
        schema.max_filters,
      )
    : { rules: [], errors: [] };

  const hasCommittedValidationError = hasInvalidRulesJson || compiledCommitted.errors.length > 0;
  const committedValidationMessages = hasInvalidRulesJson
    ? ["The URL rules parameter could not be parsed as valid JSON filter rules."]
    : compiledCommitted.errors;
  const requestPayload: SegmentQueryRequest = {
    combinator,
    filters: compiledCommitted.rules,
    sort_by: sortBy,
    sort_order: sortOrder,
    page,
    page_size: pageSize,
  };

  const segmentQuery = useApiQuery<SegmentQueryResponse>(
    (signal) => queryCustomerSegment(requestPayload, { signal }),
    `segments-query:${JSON.stringify(requestPayload)}`,
    Boolean(schema) && !hasCommittedValidationError,
  );

  const syncSegmentUrl = (
    overrides: Readonly<Record<string, string | number | boolean | undefined | null>>,
    mode: "replace" | "push" = "replace",
  ) => {
    const merged: Record<string, string | number | boolean | undefined | null> = {
      preset: activePresetParam || undefined,
      combinator: combinator === "and" ? undefined : combinator,
      rules: readSearchParamString(search, "rules", "") || undefined,
      sort_by: sortBy === "monetary_spend" ? undefined : sortBy,
      sort_order: sortOrder === "desc" ? undefined : sortOrder,
      page: page > 1 ? page : undefined,
      page_size: pageSize !== 50 ? pageSize : undefined,
      ...overrides,
    };
    onSyncSearch(buildSearchString(merged), mode);
  };

  const resetToAllBuyers = () => {
    shouldScrollResultsRef.current = true;
    setDraftRules([]);
    setDraftCombinator("and");
    syncSegmentUrl(
      {
        preset: undefined,
        combinator: undefined,
        rules: undefined,
        sort_by: undefined,
        sort_order: undefined,
        page: 1,
      },
      "push",
    );
  };

  const applyPreset = (preset: WatchlistPreset) => {
    const nextDrafts: DraftSegmentRule[] = preset.rules.map((r, i) => ({
      ...r,
      id: `preset-${preset.id}-${i}`,
    }));
    shouldScrollResultsRef.current = true;
    setDraftRules(nextDrafts);
    setDraftCombinator(preset.combinator);
    syncSegmentUrl(
      {
        preset: preset.id,
        combinator: preset.combinator === "and" ? undefined : preset.combinator,
        rules: encodeDraftRules(nextDrafts),
        sort_by: preset.sortBy === "monetary_spend" ? undefined : preset.sortBy,
        sort_order: preset.sortOrder === "desc" ? undefined : preset.sortOrder,
        page: 1,
      },
      "push",
    );
  };

  const applySegmentWatchlist = (seg: RfmSegmentSummaryItem) => {
    const nextDrafts: DraftSegmentRule[] = [
      {
        id: "seg-1",
        field: "rfm_segment",
        operator: "eq",
        rawValue: seg.rfm_segment,
      },
      {
        id: "seg-2",
        field: "is_active_trailing_90d_at_cutoff",
        operator: "eq",
        rawValue: "false",
      },
    ];
    shouldScrollResultsRef.current = true;
    setDraftRules(nextDrafts);
    setDraftCombinator("and");
    syncSegmentUrl(
      {
        preset: `rfm:${seg.rfm_segment}`,
        combinator: undefined,
        rules: encodeDraftRules(nextDrafts),
        sort_by: "monetary_spend",
        sort_order: "desc",
        page: 1,
      },
      "push",
    );
  };

  const handleRunBuilderSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    if (compiledDraft.errors.length > 0) {
      return;
    }
    shouldScrollResultsRef.current = true;
    syncSegmentUrl(
      {
        preset: undefined,
        combinator: draftCombinator === "and" ? undefined : draftCombinator,
        rules: draftRules.length > 0 ? encodeDraftRules(draftRules) : undefined,
        page: 1,
      },
      "push",
    );
  };

  const addDraftRule = () => {
    if (!schema || draftRules.length >= schema.max_filters) {
      return;
    }
    const defaultSpec = schema.fields[0];
    if (!defaultSpec) {
      return;
    }
    const defaultOp = defaultSpec.allowed_operators[0] ?? "eq";
    setDraftRules((prev) => [
      ...prev,
      {
        id: `rule-${Date.now()}-${prev.length}`,
        field: defaultSpec.field,
        operator: defaultOp,
        rawValue: defaultRawValueForSpec(defaultSpec, defaultOp),
      },
    ]);
  };

  const updateDraftRule = (
    idx: number,
    patch: Partial<Pick<DraftSegmentRule, "field" | "operator" | "rawValue">>,
  ) => {
    setDraftRules((prev) =>
      prev.map((rule, i) => {
        if (i !== idx) {
          return rule;
        }
        const nextField = patch.field ?? rule.field;
        const spec = specByField.get(nextField);
        let nextOp = patch.operator ?? rule.operator;
        let nextVal = patch.rawValue ?? rule.rawValue;
        if (patch.field && spec) {
          if (!spec.allowed_operators.includes(nextOp)) {
            nextOp = spec.allowed_operators[0] ?? "eq";
          }
          nextVal = defaultRawValueForSpec(spec, nextOp);
        } else if (patch.operator && spec) {
          const wasList = rule.operator === "in" || rule.operator === "not_in";
          const isList = patch.operator === "in" || patch.operator === "not_in";
          if (wasList !== isList) {
            nextVal = defaultRawValueForSpec(spec, patch.operator);
          }
        }
        return { ...rule, field: nextField, operator: nextOp, rawValue: nextVal };
      }),
    );
  };

  const segmentData = !hasCommittedValidationError ? segmentQuery.data : null;
  const resultPhase = resolvePagedListViewPhase({
    hasInvalidFilter: hasCommittedValidationError,
    loading: schemaQuery.loading || segmentQuery.loading,
    error: schemaQuery.error ?? segmentQuery.error,
    itemCount: segmentData?.items.length ?? 0,
  });

  useEffect(() => {
    if (
      shouldScrollResultsRef.current &&
      resultsRef.current &&
      (segmentData || resultPhase === "error" || resultPhase === "invalid_range")
    ) {
      shouldScrollResultsRef.current = false;
      resultsRef.current.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }, [segmentData, resultPhase, search]);

  const countryBars: BarDatum[] = (segmentData?.top_countries ?? []).map((c) => ({
    id: c.country,
    label: `${c.country} (${formatInteger(c.customer_count)} buyers)`,
    shortLabel: c.country.length > 12 ? `${c.country.slice(0, 11)}…` : c.country,
    value: c.total_spend,
    secondaryLabel: `${formatInteger(c.customer_count)} matched buyers`,
    color: "var(--dl-chart-1)",
  }));

  const watchlistColumns: readonly TableColumn<RfmSegmentSummaryItem>[] = [
    { key: "seg", header: "RFM Segment", render: (s) => <strong>{s.rfm_segment}</strong> },
    {
      key: "total",
      header: "Buyers",
      align: "right",
      render: (s) => formatInteger(s.customer_count),
    },
    {
      key: "inactive",
      header: "Inactive 90d+",
      align: "right",
      render: (s) => formatInteger(s.customer_count - s.trailing_90d_active_customers),
    },
    {
      key: "inactiveShare",
      header: "Inactive Share",
      align: "right",
      render: (s) =>
        formatPercent(
          s.customer_count > 0
            ? (s.customer_count - s.trailing_90d_active_customers) / s.customer_count
            : null,
          1,
        ),
    },
    {
      key: "medianRecency",
      header: "Median Recency",
      align: "right",
      render: (s) =>
        s.median_recency_days !== null ? `${formatInteger(s.median_recency_days)}d` : "—",
    },
    {
      key: "action",
      header: "Investigate",
      render: (s) => (
        <button
          type="button"
          className="dl-link-btn"
          aria-pressed={activePresetParam === `rfm:${s.rfm_segment}`}
          onClick={() => applySegmentWatchlist(s)}
        >
          Inspect 90d-inactive
        </button>
      ),
    },
  ];

  const matchColumns: readonly TableColumn<CustomerListItem>[] = [
    {
      key: "id",
      header: "Customer ID",
      render: (c) => (
        <button
          type="button"
          className="dl-link-btn tabular"
          onClick={() => onNavigate("customers", { customerId: c.customer_id })}
        >
          Inspect #{c.customer_id}
        </button>
      ),
    },
    {
      key: "country",
      header: "Country",
      render: (c) => c.primary_qualifying_country ?? "—",
    },
    {
      key: "rfm",
      header: "RFM Segment",
      render: (c) => c.rfm_segment ?? "—",
    },
    {
      key: "spend",
      header: "Monetary Spend",
      align: "right",
      render: (c) => formatGbp(c.qualifying_paid_spend),
    },
    {
      key: "orders",
      header: "Orders",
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

  return (
    <>
      <PageHeader
        eyebrow="Phase 8 · Cohorts, Rules & Retention Watchlist"
        title="Segment Builder & Retention Watchlist"
        subtitle="Build server-validated Lens 2 customer cohorts over allowlisted attributes or inspect trailing-90d purchase-inactivity watchlists."
        meta={
          schema ? (
            <>
              <span className="dl-badge dl-badge-info tabular">
                {schema.fields.length} allowlisted fields
              </span>
              <span className="dl-badge tabular">Max {schema.max_filters} rules</span>
            </>
          ) : null
        }
      />

      <NoticeBanner tone="info">
        <strong>Analytical Definition:</strong> Watchlist cohorts isolate Lens 2 buyers based on
        Phase 4/5 trailing-90d purchase inactivity and RFM attributes—90-day inactivity is an
        engagement threshold, not permanent churn.
      </NoticeBanner>

      <ChartCard
        title="Retention Watchlist Presets"
        subtitle="Select a cohort preset to populate the segment builder and inspect matching accounts"
        actions={
          activePresetParam || committedDrafts.length > 0 ? (
            <button type="button" className="dl-btn" onClick={resetToAllBuyers}>
              View all Lens 2 buyers
            </button>
          ) : null
        }
      >
        <div className="dl-watchlist-grid">
          {WATCHLIST_PRESETS.map((preset) => (
            <button
              key={preset.id}
              type="button"
              className="dl-watchlist-card"
              aria-pressed={activePresetParam === preset.id}
              onClick={() => applyPreset(preset)}
            >
              <strong>{preset.title}</strong>
              <span style={{ fontSize: "var(--dl-text-xs)", color: "var(--dl-text-muted)" }}>
                {preset.subtitle}
              </span>
            </button>
          ))}
        </div>

        {rfmQuery.data ? (
          <DataTable
            caption="Per-RFM segment trailing 90-day inactivity watchlist"
            columns={watchlistColumns}
            rows={rfmQuery.data.segments}
            getRowKey={(s) => s.rfm_segment}
          />
        ) : rfmQuery.error ? (
          <ErrorState
            title="Unable to load RFM watchlist breakdown"
            message={rfmQuery.error}
            onRetry={rfmQuery.retry}
          />
        ) : null}
      </ChartCard>

      {schemaQuery.loading ? (
        <LoadingState message="Loading validated segment builder schema..." />
      ) : schemaQuery.error ? (
        <ErrorState
          title="Unable to load Segment Builder Schema"
          message={schemaQuery.error}
          onRetry={schemaQuery.retry}
        />
      ) : schema ? (
        <ChartCard
          title="Interactive Segment Rule Builder"
          subtitle="All filters are type-checked client-side and executed server-side using bound SQL parameters."
        >
          <form
            onSubmit={handleRunBuilderSubmit}
            style={{ display: "flex", flexDirection: "column", gap: "1rem" }}
          >
            <div style={{ display: "flex", flexWrap: "wrap", gap: "1rem", alignItems: "flex-end" }}>
              <div className="dl-field">
                <span style={{ fontSize: "var(--dl-text-xs)", fontWeight: 600 }}>Combinator</span>
                <div className="dl-segmented" role="group" aria-label="Rule combinator">
                  <button
                    type="button"
                    aria-pressed={draftCombinator === "and"}
                    onClick={() => setDraftCombinator("and")}
                  >
                    Match ALL (AND)
                  </button>
                  <button
                    type="button"
                    aria-pressed={draftCombinator === "or"}
                    onClick={() => setDraftCombinator("or")}
                  >
                    Match ANY (OR)
                  </button>
                </div>
              </div>

              <button
                type="button"
                className="dl-btn"
                disabled={draftRules.length >= schema.max_filters}
                onClick={addDraftRule}
              >
                + Add filter rule ({draftRules.length}/{schema.max_filters})
              </button>

              <button
                type="button"
                className="dl-btn"
                disabled={draftRules.length === 0}
                onClick={() => setDraftRules([])}
              >
                Clear all rules
              </button>

              <button
                type="submit"
                className="dl-btn dl-btn-primary"
                disabled={compiledDraft.errors.length > 0}
              >
                Run segment query
              </button>
            </div>

            {draftRules.length === 0 ? (
              <p style={{ fontSize: "var(--dl-text-sm)", color: "var(--dl-text-muted)" }}>
                Zero rules selected: querying all Lens 2 qualifying buyers in the RFM mart.
              </p>
            ) : (
              <div className="dl-rule-list">
                {draftRules.map((rule, idx) => {
                  const spec = specByField.get(rule.field);
                  const ops = spec?.allowed_operators ?? ["eq"];
                  const isListOp = rule.operator === "in" || rule.operator === "not_in";
                  return (
                    <div key={rule.id} className="dl-rule-row">
                      <div className="dl-field">
                        <label htmlFor={`rule-field-${rule.id}`}>Field #{idx + 1}</label>
                        <select
                          id={`rule-field-${rule.id}`}
                          className="dl-select"
                          value={rule.field}
                          onChange={(e) =>
                            updateDraftRule(idx, {
                              field: e.target.value as SegmentFieldSpec["field"],
                            })
                          }
                        >
                          {schema.fields.map((f) => (
                            <option key={f.field} value={f.field}>
                              {f.field} ({f.value_type})
                            </option>
                          ))}
                        </select>
                      </div>

                      <div className="dl-field">
                        <label htmlFor={`rule-op-${rule.id}`}>Operator</label>
                        <select
                          id={`rule-op-${rule.id}`}
                          className="dl-select"
                          value={rule.operator}
                          onChange={(e) =>
                            updateDraftRule(idx, {
                              operator: e.target.value as SegmentOperator,
                            })
                          }
                        >
                          {ops.map((op) => (
                            <option key={op} value={op}>
                              {op}
                            </option>
                          ))}
                        </select>
                      </div>

                      <div className="dl-field">
                        <label htmlFor={`rule-val-${rule.id}`}>
                          {isListOp ? "Values (comma-separated)" : "Value"}
                        </label>
                        {spec?.value_type === "boolean" && !isListOp ? (
                          <select
                            id={`rule-val-${rule.id}`}
                            className="dl-select"
                            value={rule.rawValue}
                            onChange={(e) => updateDraftRule(idx, { rawValue: e.target.value })}
                          >
                            <option value="true">true</option>
                            <option value="false">false</option>
                          </select>
                        ) : (
                          <input
                            id={`rule-val-${rule.id}`}
                            type={spec?.value_type === "date" && !isListOp ? "date" : "text"}
                            className="dl-input"
                            value={rule.rawValue}
                            onChange={(e) => updateDraftRule(idx, { rawValue: e.target.value })}
                          />
                        )}
                      </div>

                      <button
                        type="button"
                        className="dl-btn"
                        aria-label={`Remove rule ${idx + 1}`}
                        onClick={() =>
                          setDraftRules((prev) => prev.filter((_, ruleIdx) => ruleIdx !== idx))
                        }
                      >
                        Remove
                      </button>
                    </div>
                  );
                })}
              </div>
            )}

            {compiledDraft.errors.length > 0 ? (
              <NoticeBanner tone="danger">
                <strong>Fix rule validation issues before running:</strong>
                <ul style={{ margin: "4px 0 0 18px", padding: 0 }}>
                  {compiledDraft.errors.map((msg) => (
                    <li key={msg}>{msg}</li>
                  ))}
                </ul>
              </NoticeBanner>
            ) : null}
          </form>
        </ChartCard>
      ) : null}

      <section
        ref={resultsRef}
        id="matched-segment-results"
        aria-label="Matched segment analytics summary"
        style={{
          scrollMarginTop: "1.25rem",
          display: "flex",
          flexDirection: "column",
          gap: "1rem",
        }}
      >
        <div className="dl-panel-header">
          <div>
            <h2 className="dl-panel-title">Matched Segment Summary</h2>
            <p className="dl-panel-subtitle">
              {activePresetObj
                ? `Active watchlist preset: ${activePresetObj.title}`
                : activePresetParam.startsWith("rfm:")
                  ? `Active RFM watchlist: ${activePresetParam.slice(4)} (trailing 90d inactive)`
                  : compiledCommitted.rules.length > 0
                    ? `${compiledCommitted.rules.length} active rule${compiledCommitted.rules.length === 1 ? "" : "s"} (${combinator.toUpperCase()})`
                    : "Showing all Lens 2 qualifying buyers (no filter rules active)"}
            </p>
          </div>
          {activePresetParam || committedDrafts.length > 0 ? (
            <button type="button" className="dl-btn" onClick={resetToAllBuyers}>
              Clear preset / all buyers
            </button>
          ) : null}
        </div>

        {resultPhase === "invalid_range" ? (
          <NoticeBanner
            tone="danger"
            action={
              <button type="button" className="dl-btn" onClick={resetToAllBuyers}>
                Reset to all buyers
              </button>
            }
          >
            <strong>Invalid URL Segment Filters:</strong> {committedValidationMessages.join(" ")}
          </NoticeBanner>
        ) : resultPhase === "loading" ? (
          <LoadingState message="Evaluating segment filters against Lens 2 RFM records..." />
        ) : resultPhase === "error" ? (
          <ErrorState
            title="Segment Query Failed"
            message={segmentQuery.error ?? schemaQuery.error ?? "Unable to evaluate segment query."}
            onRetry={segmentQuery.retry}
          />
        ) : segmentData ? (
          <>
            <section aria-label="Matched segment summary KPIs" className="dl-kpi-grid">
              <KpiCard
                tone="primary"
                label="Matched Segment Size"
                value={formatInteger(segmentData.summary.total_customers)}
                subtext={`${formatPercent(segmentData.summary.customer_share_of_qualifying, 1)} of Lens 2 qualifying buyers`}
              />
              <KpiCard
                tone="secondary"
                label="Segment Paid Spend & Net Rev"
                value={formatGbp(segmentData.summary.total_spend)}
                subtext={`${formatPercent(segmentData.summary.spend_share_of_qualifying, 1)} spend share · Net: ${formatGbp(segmentData.summary.total_net_revenue)}`}
              />
              <KpiCard
                label="Segment Recency & Orders"
                value={
                  segmentData.summary.median_recency_days !== null
                    ? `${formatInteger(segmentData.summary.median_recency_days)}d median`
                    : "—"
                }
                subtext={`Mean recency: ${segmentData.summary.avg_recency_days !== null ? `${segmentData.summary.avg_recency_days.toFixed(1)}d` : "—"} · ${formatInteger(segmentData.summary.total_orders)} orders`}
              />
              <KpiCard
                tone="warning"
                label="Repeat & Trailing 90d Active"
                value={`${formatInteger(segmentData.summary.repeat_customer_count)} / ${formatInteger(segmentData.summary.trailing_90d_active_count)}`}
                subtext={`Avg spend: ${formatGbp(segmentData.summary.avg_monetary_spend)} · Avg orders: ${segmentData.summary.avg_frequency_orders !== null ? segmentData.summary.avg_frequency_orders.toFixed(1) : "—"}`}
              />
            </section>

            {segmentData.items.length === 0 ? (
              <EmptyState
                title="0 customers match this segment definition"
                message="Try switching from AND to OR, relaxing thresholds, or loading one of the watchlist presets above."
                action={
                  <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
                    <button
                      type="button"
                      className="dl-btn"
                      onClick={() => applyPreset(DEFAULT_PRESET)}
                    >
                      Load Dormant Repeat Watchlist
                    </button>
                    <button type="button" className="dl-btn" onClick={resetToAllBuyers}>
                      View all buyers
                    </button>
                  </div>
                }
              />
            ) : (
              <>
                {countryBars.length > 0 ? (
                  <ChartCard
                    title="Top Countries in Matched Segment"
                    subtitle="Geographic concentration of spend among matched buyers"
                  >
                    <SvgBarChart
                      ariaLabel="Matched segment top countries by total spend"
                      data={countryBars}
                      formatValue={formatGbp}
                      formatTick={formatCompactGbp}
                    />
                  </ChartCard>
                ) : null}

                <ChartCard
                  title="Matched Segment Customers"
                  subtitle="Click Inspect on any customer to open their full non-PII profile."
                  actions={
                    <div
                      style={{
                        display: "flex",
                        gap: "0.75rem",
                        alignItems: "center",
                        flexWrap: "wrap",
                      }}
                    >
                      <div className="dl-field">
                        <label htmlFor="seg-sort-by" className="sr-only">
                          Sort matched customers
                        </label>
                        <select
                          id="seg-sort-by"
                          className="dl-select"
                          value={sortBy}
                          onChange={(e) =>
                            syncSegmentUrl({
                              sort_by:
                                e.target.value === "monetary_spend" ? undefined : e.target.value,
                              page: 1,
                            })
                          }
                        >
                          <option value="monetary_spend">Sort: Monetary Spend</option>
                          <option value="identified_net_merchandise_revenue">
                            Sort: Net Revenue
                          </option>
                          <option value="frequency_orders">Sort: Orders</option>
                          <option value="recency_days">Sort: Recency (days)</option>
                          <option value="rfm_score_sum">Sort: RFM Score Sum</option>
                          <option value="customer_id">Sort: Customer ID</option>
                        </select>
                      </div>

                      <div className="dl-field">
                        <label htmlFor="seg-sort-order" className="sr-only">
                          Sort direction
                        </label>
                        <select
                          id="seg-sort-order"
                          className="dl-select"
                          value={sortOrder}
                          onChange={(e) =>
                            syncSegmentUrl({
                              sort_order: e.target.value === "desc" ? undefined : e.target.value,
                              page: 1,
                            })
                          }
                        >
                          <option value="desc">Descending</option>
                          <option value="asc">Ascending</option>
                        </select>
                      </div>
                    </div>
                  }
                >
                  <DataTable
                    caption="Matched segment customer results"
                    columns={matchColumns}
                    rows={segmentData.items}
                    getRowKey={(c) => String(c.customer_id)}
                  />
                  <PaginationBar
                    pagination={segmentData.pagination}
                    onPageChange={(nextPage) =>
                      syncSegmentUrl({ page: nextPage > 1 ? nextPage : undefined })
                    }
                    onPageSizeChange={(nextSize) =>
                      syncSegmentUrl({ page_size: nextSize !== 50 ? nextSize : undefined, page: 1 })
                    }
                  />
                </ChartCard>
              </>
            )}
          </>
        ) : null}
      </section>
    </>
  );
}
