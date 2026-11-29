import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { after, before, describe, test } from "node:test";
import path from "node:path";
import { fileURLToPath } from "node:url";

import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(__dirname, "..");

let viteServer;

before(async () => {
  viteServer = await createServer({
    root: frontendRoot,
    logLevel: "silent",
    server: { middlewareMode: true },
    appType: "custom",
  });
});

after(async () => {
  await viteServer?.close();
});

async function load(modPath) {
  return viteServer.ssrLoadModule(modPath);
}

describe("DataLens Phase 8 Batch 1 — Utilities, Navigation & Config", () => {
  test("formatters handle currency, percentages, counts, dates, and null values cleanly", async () => {
    const fmt = await load("/src/utils/format.ts");
    assert.equal(fmt.formatGbp(1234.5), "£1,234.50");
    assert.equal(fmt.formatGbp(null), "—");
    assert.equal(fmt.formatGbp(Number.NaN), "—");
    assert.equal(fmt.formatCompactGbp(500), "£500.00");
    assert.equal(fmt.formatInteger(5852), "5,852");
    assert.equal(fmt.formatPercent(0.2567, 1), "25.7%");
    assert.equal(fmt.formatPercent(null, 1), "—");
    assert.equal(fmt.formatIsoDate("2011-12-09T12:50:00"), "2011-12-09");
    assert.equal(fmt.formatTimestampUtc("2011-12-09T12:50:00Z"), "2011-12-09 12:50:00 UTC");
  });

  test("chart scales and polyline gap splitting behave cleanly", async () => {
    const charts = await load("/src/utils/charts.ts");
    const scale = charts.computeNiceScale(920, { minZero: true, tickCount: 5 });
    assert.equal(scale.min, 0);
    assert.ok(scale.max >= 920);
    assert.ok(scale.ticks.length >= 4);

    const segments = charts.buildPolylineSegments([
      { x: 0, y: 10 },
      { x: 10, y: 20 },
      { x: 20, y: null },
      { x: 30, y: 15 },
      { x: 40, y: 25 },
    ]);
    assert.equal(segments.length, 2);
    assert.equal(segments[0], "0.00,10.00 10.00,20.00");
  });

  test("route parser, cohort matrix indexer, and env URL normalizer match contracts", async () => {
    const nav = await load("/src/types/navigation.ts");
    const env = await load("/src/config/env.ts");
    const cohorts = await load("/src/utils/cohorts.ts");

    assert.equal(nav.parseRouteFromPathname("/"), "overview");
    assert.equal(nav.parseRouteFromPathname("/revenue"), "revenue");
    assert.equal(nav.parseRouteFromPathname("/cohorts/"), "cohorts");
    assert.equal(nav.parseRouteFromPathname("/unknown"), "overview");

    assert.equal(env.normalizeBaseUrl(undefined), "http://127.0.0.1:8000");
    assert.equal(env.normalizeBaseUrl("http://localhost:8080///"), "http://localhost:8080");
    assert.equal(env.normalizeBaseUrl("/"), "");

    const indexed = cohorts.indexCohortMatrix(
      [
        {
          cohort_year_month: "2010-01",
          cohort_month: "2010-01-01",
          cohort_size: 100,
          is_left_censored_launch_cohort: false,
          max_observed_period_index: 1,
          total_gross_merch_revenue: 5000,
          m1_retention_rate: 0.25,
          m3_retention_rate: null,
          m6_retention_rate: null,
          m12_retention_rate: null,
        },
      ],
      [
        {
          cohort_month: "2010-01-01",
          cohort_year_month: "2010-01",
          period_month: "2010-01-01",
          period_year_month: "2010-01",
          period_index: 0,
          is_partial_period: false,
          cohort_size: 100,
          retained_customers: 100,
          in_period_repeat_customers: 5,
          cohort_period_orders: 105,
          cohort_period_lines: 400,
          cohort_period_gross_merch_revenue: 3000,
          cohort_retention_rate: 1.0,
          cohort_period_aov: 28.57,
        },
        {
          cohort_month: "2010-01-01",
          cohort_year_month: "2010-01",
          period_month: "2010-02-01",
          period_year_month: "2010-02",
          period_index: 1,
          is_partial_period: false,
          cohort_size: 100,
          retained_customers: 25,
          in_period_repeat_customers: 1,
          cohort_period_orders: 26,
          cohort_period_lines: 90,
          cohort_period_gross_merch_revenue: 800,
          cohort_retention_rate: 0.25,
          cohort_period_aov: 30.77,
        },
      ],
    );
    assert.deepEqual(indexed.periodIndices, [0, 1]);
    assert.equal(indexed.cellByKey.get("2010-01::1")?.retained_customers, 25);
    assert.equal(cohorts.getRetentionCellStyle(null, 2).backgroundColor, "#f1f5f9");
    assert.equal(cohorts.getRetentionCellStyle(0.5, 1).color, "#ffffff");
  });
});

describe("DataLens Phase 8 Batch 1 — Typed API Client", () => {
  test("builds query strings accurately and strips active_trading_days_only on monthly mode", async () => {
    const api = await load("/src/services/apiClient.ts");
    const calls = [];
    const originalFetch = globalThis.fetch;
    globalThis.fetch = async (url) => {
      calls.push(String(url));
      return new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    };

    try {
      await api.fetchRevenueTimeseries(
        {
          granularity: "monthly",
          start_date: "2011-01-01",
          include_partial: false,
          active_trading_days_only: true,
        },
        { baseUrl: "http://example.test" },
      );
      await api.fetchCohortRetention(
        {
          cohort_start: "2010-01",
          max_period_index: 12,
          exclude_left_censored_2009_12: true,
        },
        { baseUrl: "http://example.test" },
      );
      await api.fetchCohortDetail(
        "2009-12",
        { includePartial: true },
        { baseUrl: "http://example.test" },
      );
    } finally {
      globalThis.fetch = originalFetch;
    }

    assert.equal(
      calls[0],
      "http://example.test/api/v1/revenue/timeseries?granularity=monthly&start_date=2011-01-01&include_partial=false",
    );
    assert.equal(
      calls[1],
      "http://example.test/api/v1/cohorts/retention?cohort_start=2010-01&max_period_index=12&exclude_left_censored_2009_12=true",
    );
    assert.equal(calls[2], "http://example.test/api/v1/cohorts/2009-12?include_partial=true");
  });

  test("surfaces FastAPI ErrorResponse envelopes cleanly and masks network errors", async () => {
    const api = await load("/src/services/apiClient.ts");
    const originalFetch = globalThis.fetch;

    globalThis.fetch = async () =>
      new Response(
        JSON.stringify({
          detail: "Analytical marts are not ready or could not be queried.",
          error_code: "marts_not_ready",
          status_code: 503,
        }),
        { status: 503, headers: { "Content-Type": "application/json" } },
      );

    try {
      await assert.rejects(
        () => api.fetchOverview({ baseUrl: "http://example.test" }),
        (err) =>
          err instanceof api.ApiClientError &&
          err.statusCode === 503 &&
          err.errorCode === "marts_not_ready" &&
          err.message === "Analytical marts are not ready or could not be queried.",
      );

      globalThis.fetch = async () => {
        throw new TypeError("ECONNREFUSED secret internal host");
      };
      await assert.rejects(
        () => api.fetchHealth({ baseUrl: "http://example.test" }),
        (err) =>
          err instanceof api.ApiClientError &&
          err.errorCode === "network_error" &&
          !err.message.includes("secret"),
      );
    } finally {
      globalThis.fetch = originalFetch;
    }
  });
});

describe("DataLens Phase 8 Batch 1 — UI Shell, Charts & State Components", () => {
  test("AppShell renders responsive landmarks, active aria-current link, and API status pill", async () => {
    const { AppShell } = await load("/src/layouts/AppShell.tsx");
    const html = renderToStaticMarkup(
      React.createElement(AppShell, {
        route: "revenue",
        onNavigate: () => {},
        backendStatus: "connected",
        backendVersion: "0.1.0",
        onRecheckHealth: () => {},
        children: React.createElement("p", null, "Workbench Body"),
      }),
    );
    assert.ok(html.includes('href="/revenue"'));
    assert.ok(html.includes('aria-current="page"'));
    assert.ok(html.includes("API Connected (v0.1.0)"));
    assert.ok(html.includes("Lens 1:"));
    assert.ok(html.includes("Workbench Body"));
  });

  test("State banners, charts, and CohortHeatmap render empty, partial, and data states", async () => {
    const { LoadingState, ErrorState, EmptyState, NoticeBanner } = await load(
      "/src/components/ui/StateBanner.tsx",
    );
    const { SvgBarChart } = await load("/src/components/charts/SvgBarChart.tsx");
    const { SvgTimeSeriesChart } = await load("/src/components/charts/SvgTimeSeriesChart.tsx");
    const { CohortHeatmap } = await load("/src/components/charts/CohortHeatmap.tsx");

    const statesHtml = renderToStaticMarkup(
      React.createElement(
        React.Fragment,
        null,
        React.createElement(LoadingState, { message: "Loading KPIs" }),
        React.createElement(ErrorState, { message: "Database offline", onRetry: () => {} }),
        React.createElement(EmptyState, { title: "Empty", message: "No rows" }),
        React.createElement(NoticeBanner, { tone: "warning" }, "Truncated matrix"),
      ),
    );
    assert.ok(statesHtml.includes("Loading KPIs"));
    assert.ok(statesHtml.includes("Retry request"));
    assert.ok(statesHtml.includes("Truncated matrix"));

    const chartHtml = renderToStaticMarkup(
      React.createElement(
        React.Fragment,
        null,
        React.createElement(SvgBarChart, {
          ariaLabel: "Bar check",
          data: [
            { id: "a", label: "Monday", shortLabel: "Mon", value: 1000 },
            { id: "b", label: "Saturday", shortLabel: "Sat", value: 0, muted: true },
          ],
          formatValue: (v) => `£${v}`,
        }),
        React.createElement(SvgTimeSeriesChart, {
          ariaLabel: "Line check",
          points: [
            {
              id: "2011-11",
              label: "2011-11",
              axisLabel: "2011-11",
              values: { gms: 1500 },
            },
            {
              id: "2011-12",
              label: "2011-12",
              axisLabel: "2011-12",
              isPartial: true,
              values: { gms: 600 },
            },
          ],
          series: [{ key: "gms", label: "GMS", color: "#1d4ed8" }],
          formatValue: (v) => `£${v}`,
        }),
      ),
    );
    assert.ok(chartHtml.includes('role="img"'));
    assert.ok(chartHtml.includes("Partial period"));

    const heatmapHtml = renderToStaticMarkup(
      React.createElement(CohortHeatmap, {
        cohorts: [
          {
            cohort_year_month: "2009-12",
            cohort_month: "2009-12-01",
            cohort_size: 200,
            is_left_censored_launch_cohort: true,
            max_observed_period_index: 1,
            total_gross_merch_revenue: 9000,
            m1_retention_rate: 0.3,
            m3_retention_rate: null,
            m6_retention_rate: null,
            m12_retention_rate: null,
          },
        ],
        cells: [
          {
            cohort_month: "2009-12-01",
            cohort_year_month: "2009-12",
            period_month: "2009-12-01",
            period_year_month: "2009-12",
            period_index: 0,
            is_partial_period: false,
            cohort_size: 200,
            retained_customers: 200,
            in_period_repeat_customers: 10,
            cohort_period_orders: 210,
            cohort_period_lines: 500,
            cohort_period_gross_merch_revenue: 6000,
            cohort_retention_rate: 1.0,
            cohort_period_aov: 28.57,
          },
        ],
        selectedCohort: "2009-12",
        onSelectCohort: () => {},
      }),
    );
    assert.ok(heatmapHtml.includes("2009-12"));
    assert.ok(heatmapHtml.includes("LC"));
    assert.ok(heatmapHtml.includes("100%"));
  });

  test("OverviewPage, RevenuePage, and CohortsPage render initial loading and controls", async () => {
    const { OverviewPage } = await load("/src/pages/OverviewPage.tsx");
    const { RevenuePage } = await load("/src/pages/RevenuePage.tsx");
    const { CohortsPage } = await load("/src/pages/CohortsPage.tsx");

    const overviewHtml = renderToStaticMarkup(React.createElement(OverviewPage));
    assert.ok(overviewHtml.includes("Executive Overview"));
    assert.ok(overviewHtml.includes("Loading executive overview KPIs"));

    const revenueHtml = renderToStaticMarkup(React.createElement(RevenuePage));
    assert.ok(revenueHtml.includes("Revenue &amp; Seasonality Explorer"));
    assert.ok(revenueHtml.includes('id="rev-start-date"'));
    assert.ok(revenueHtml.includes("Include partial 2011-12 period"));

    const cohortsHtml = renderToStaticMarkup(React.createElement(CohortsPage));
    assert.ok(cohortsHtml.includes("Cohort Retention Explorer"));
    assert.ok(cohortsHtml.includes('id="cohort-start"'));
    assert.ok(cohortsHtml.includes("Exclude left-censored 2009-12 launch cohort"));
  });
});

describe("DataLens Phase 8 Batch 1 — Review Correction Regression Tests", () => {
  test("deriveQueryState prevents stale data across request key changes and disabled queries", async () => {
    const { deriveQueryState } = await load("/src/hooks/useApiQuery.ts");
    const retry = () => {};
    const settledKey1 = {
      settledKey: "rev:monthly::0",
      data: { total: 100 },
      error: null,
      errorCode: null,
    };

    const current = deriveQueryState(true, "rev:monthly::0", settledKey1, retry);
    assert.deepEqual(current.data, { total: 100 });
    assert.equal(current.loading, false);

    // Changing request key immediately drops old settled data
    const switchedKey = deriveQueryState(true, "rev:daily::0", settledKey1, retry);
    assert.equal(switchedKey.data, null);
    assert.equal(switchedKey.loading, true);
    assert.equal(switchedKey.error, null);

    // Disabling query immediately drops old settled data without claiming loading
    const disabled = deriveQueryState(false, "rev:monthly::0", settledKey1, retry);
    assert.equal(disabled.data, null);
    assert.equal(disabled.loading, false);
    assert.equal(disabled.error, null);

    // Retry increments key nonce so prior error or old payload is not displayed while refetching
    const errored = {
      settledKey: "rev:monthly::0",
      data: null,
      error: "503",
      errorCode: "marts_not_ready",
    };
    const retrying = deriveQueryState(true, "rev:monthly::1", errored, retry);
    assert.equal(retrying.loading, true);
    assert.equal(retrying.error, null);
    assert.equal(retrying.data, null);
  });

  test("runAbortableQuery aborts superseded requests, ignores out-of-order resolves, and settles retries", async () => {
    const { runAbortableQuery } = await load("/src/hooks/useApiQuery.ts");
    const settledEvents = [];

    let resolveSlow;
    let slowAborted = false;
    const cancelSlow = runAbortableQuery(
      (signal) =>
        new Promise((resolve) => {
          signal.addEventListener("abort", () => {
            slowAborted = true;
          });
          resolveSlow = resolve;
        }),
      "key-1::0",
      (res) => settledEvents.push(res),
    );

    // Cancel request 1 when switching to request 2
    cancelSlow();
    assert.equal(slowAborted, true);

    await new Promise((resolve) => {
      runAbortableQuery(
        async () => ({ gms: 42 }),
        "key-2::0",
        (res) => {
          settledEvents.push(res);
          resolve();
        },
      );
    });

    // Late resolution of superseded request 1 cannot overwrite request 2
    resolveSlow({ gms: 999 });
    await Promise.resolve();
    assert.equal(settledEvents.length, 1);
    assert.equal(settledEvents[0].settledKey, "key-2::0");
    assert.deepEqual(settledEvents[0].data, { gms: 42 });

    // Non-abort error propagates cleanly and AbortError does not emit an error state
    const cancelAbortErr = runAbortableQuery(
      (_signal) => Promise.reject(new DOMException("Aborted", "AbortError")),
      "key-3::0",
      (res) => settledEvents.push(res),
    );
    await Promise.resolve();
    cancelAbortErr();
    assert.equal(settledEvents.length, 1);

    await new Promise((resolve) => {
      runAbortableQuery(
        async () => {
          throw new Error("boom");
        },
        "key-4::1",
        (res) => {
          settledEvents.push(res);
          resolve();
        },
      );
    });
    assert.equal(settledEvents.length, 2);
    assert.equal(settledEvents[1].settledKey, "key-4::1");
    assert.equal(settledEvents[1].errorCode, "unknown_error");
  });

  test("invalid-range phase selectors block empty-data and stale-ready states for revenue and cohorts", async () => {
    const { resolveRevenueViewPhase, resolveCohortViewPhase } =
      await load("/src/utils/viewState.ts");

    assert.equal(
      resolveRevenueViewPhase({
        hasInvalidDateRange: true,
        loading: false,
        error: null,
        itemCount: 0,
      }),
      "invalid_range",
    );
    assert.equal(
      resolveRevenueViewPhase({
        hasInvalidDateRange: true,
        loading: false,
        error: null,
        itemCount: 12,
      }),
      "invalid_range",
    );
    assert.equal(
      resolveRevenueViewPhase({
        hasInvalidDateRange: false,
        loading: false,
        error: null,
        itemCount: 0,
      }),
      "empty",
    );

    assert.equal(
      resolveCohortViewPhase({
        hasInvalidCohortRange: true,
        loading: false,
        error: null,
        cohortCount: 0,
      }),
      "invalid_range",
    );
    assert.equal(
      resolveCohortViewPhase({
        hasInvalidCohortRange: true,
        loading: false,
        error: null,
        cohortCount: 24,
      }),
      "invalid_range",
    );
  });

  test("mobile drawer accessibility props, inert attribute, visibility CSS, and reduced-motion rules", async () => {
    const { getDrawerA11yState } = await load("/src/utils/viewState.ts");

    assert.deepEqual(getDrawerA11yState(false, false), {
      isDrawerHidden: false,
      ariaHidden: undefined,
      menuButtonExpanded: false,
    });
    assert.deepEqual(getDrawerA11yState(true, false), {
      isDrawerHidden: true,
      ariaHidden: true,
      menuButtonExpanded: false,
    });
    assert.deepEqual(getDrawerA11yState(true, true), {
      isDrawerHidden: false,
      ariaHidden: undefined,
      menuButtonExpanded: true,
    });

    const css = await readFile(path.join(frontendRoot, "src/styles/global.css"), "utf8");
    assert.ok(css.includes("visibility: hidden;"));
    assert.ok(css.includes("visibility: visible;"));
    assert.ok(css.includes("@media (prefers-reduced-motion: reduce)"));

    const shellSrc = await readFile(path.join(frontendRoot, "src/layouts/AppShell.tsx"), "utf8");
    assert.ok(shellSrc.includes("inert={drawerA11y.isDrawerHidden}"));
    assert.ok(shellSrc.includes('event.key === "Escape"'));
    assert.ok(shellSrc.includes("menuBtnRef.current?.focus()"));
  });
});
