import assert from "node:assert/strict";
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

function withMockWindow(pathname, search, fn) {
  const previousWindow = globalThis.window;
  globalThis.window = {
    location: { pathname, search },
    history: { pushState: () => {}, replaceState: () => {} },
    addEventListener: () => {},
    removeEventListener: () => {},
    matchMedia: () => ({
      matches: false,
      addEventListener: () => {},
      removeEventListener: () => {},
    }),
  };
  try {
    return fn();
  } finally {
    if (previousWindow === undefined) {
      delete globalThis.window;
    } else {
      globalThis.window = previousWindow;
    }
  }
}

describe("Phase 9 Batch 1 — App Routing & Deep-Link Integration", () => {
  test("App resolves all 6 workbench routes and passes URL/path params to views cleanly", async () => {
    const { App } = await load("/src/App.tsx");

    const cases = [
      {
        pathname: "/",
        search: "",
        expectedHeading: "Executive Overview",
        expectedActiveHref: 'href="/" class="dl-nav-link" aria-current="page"',
      },
      {
        pathname: "/revenue",
        search: "?granularity=daily&active_trading_days_only=true&include_partial=false",
        expectedHeading: "Revenue &amp; Seasonality Explorer",
        expectedActiveHref: 'href="/revenue" class="dl-nav-link" aria-current="page"',
        extraChecks: ['aria-pressed="true">Daily<', "Active trading days only (daily)"],
      },
      {
        pathname: "/cohorts",
        search: "?cohort_start=2011-06&cohort_end=2011-01",
        expectedHeading: "Cohort Retention Explorer",
        expectedActiveHref: 'href="/cohorts" class="dl-nav-link" aria-current="page"',
        extraChecks: ["Invalid Cohort Range:", "Reset filters"],
      },
      {
        pathname: "/customers/12346",
        search: "",
        expectedHeading: "Customers &amp; RFM Segmentation",
        expectedActiveHref: 'href="/customers" class="dl-nav-link" aria-current="page"',
        extraChecks: ["Customer Detail — #12346", "Back to customer list"],
      },
      {
        pathname: "/products/85123A",
        search: "",
        expectedHeading: "Products &amp; Returns Explorer",
        expectedActiveHref: 'href="/products" class="dl-nav-link" aria-current="page"',
        extraChecks: ["Product Detail — 85123A", "Back to product catalog"],
      },
      {
        pathname: "/segments",
        search: "?preset=high_value_lapsed",
        expectedHeading: "Segment Builder &amp; Retention Watchlist",
        expectedActiveHref: 'href="/segments" class="dl-nav-link" aria-current="page"',
        extraChecks: [
          "Active watchlist preset: High-Spend Lapsed",
          'class="dl-watchlist-card" aria-pressed="true"',
        ],
      },
    ];

    for (const tc of cases) {
      const html = withMockWindow(tc.pathname, tc.search, () =>
        renderToStaticMarkup(React.createElement(App)),
      );
      assert.ok(html.includes(tc.expectedHeading), `Missing heading for ${tc.pathname}`);
      assert.ok(html.includes(tc.expectedActiveHref), `Missing active nav for ${tc.pathname}`);
      for (const snippet of tc.extraChecks ?? []) {
        assert.ok(html.includes(snippet), `Missing snippet "${snippet}" for ${tc.pathname}`);
      }
    }
  });
});

describe("Phase 9 Batch 1 — Reusable UI Component Boundary Behavior", () => {
  test("DataTable, FilterBar, and PaginationBar handle empty rows, disabled bounds, and custom options", async () => {
    const { DataTable } = await load("/src/components/ui/DataTable.tsx");
    const { FilterBar } = await load("/src/components/ui/FilterBar.tsx");
    const { PaginationBar } = await load("/src/components/ui/PaginationBar.tsx");

    const emptyTableHtml = renderToStaticMarkup(
      React.createElement(DataTable, {
        caption: "Empty table",
        columns: [{ key: "id", header: "ID", render: (r) => r.id }],
        rows: [],
        getRowKey: (r) => r.id,
        emptyMessage: "Nothing found for active criteria.",
      }),
    );
    assert.ok(emptyTableHtml.includes("Nothing found for active criteria."));
    assert.ok(!emptyTableHtml.includes("<table"));

    const populatedTableHtml = renderToStaticMarkup(
      React.createElement(DataTable, {
        caption: "Metrics",
        columns: [
          { key: "code", header: "SKU", render: (r) => r.code },
          { key: "gms", header: "GMS", align: "right", render: (r) => r.gms },
        ],
        rows: [{ code: "48138", gms: "£25.00" }],
        getRowKey: (r) => r.code,
      }),
    );
    assert.ok(populatedTableHtml.includes('<th scope="col" class="num">GMS</th>'));
    assert.ok(populatedTableHtml.includes("48138"));

    const filterDisabledHtml = renderToStaticMarkup(
      React.createElement(FilterBar, {
        label: "Sample filters",
        onReset: () => {},
        resetDisabled: true,
        children: React.createElement("span", null, "Control"),
      }),
    );
    assert.ok(
      filterDisabledHtml.includes(
        '<button type="button" class="dl-btn" disabled="">Reset filters</button>',
      ),
    );

    const zeroPageHtml = renderToStaticMarkup(
      React.createElement(PaginationBar, {
        pagination: {
          page: 1,
          page_size: 25,
          total_items: 0,
          total_pages: 0,
          has_next: false,
          has_previous: false,
        },
        onPageChange: () => {},
        onPageSizeChange: () => {},
        pageSizeOptions: [10, 25],
      }),
    );
    assert.ok(zeroPageHtml.includes("Showing 0–0 of 0 items (Page 1 of 1)"));
    assert.ok(zeroPageHtml.includes('disabled="">Previous</button>'));
    assert.ok(zeroPageHtml.includes('disabled="">Next</button>'));
    assert.ok(zeroPageHtml.includes('<option value="10">10</option>'));
    assert.ok(!zeroPageHtml.includes('<option value="250">250</option>'));
  });
});

describe("Phase 9 Batch 1 — Explorer Filter Guards & API Error/Abort Semantics", () => {
  test("RevenuePage invalid date range blocks stale queries cleanly while CohortsPage preserves filter flags", async () => {
    const { RevenuePage } = await load("/src/pages/RevenuePage.tsx");
    const { CohortsPage } = await load("/src/pages/CohortsPage.tsx");

    const badRevHtml = renderToStaticMarkup(
      React.createElement(RevenuePage, {
        search: "?start_date=2011-11-01&end_date=2011-02-01",
        onSyncSearch: () => {},
      }),
    );
    assert.ok(badRevHtml.includes("Invalid Date Range:"));
    assert.ok(!badRevHtml.includes("No revenue observations match"));

    const cohortHtml = renderToStaticMarkup(
      React.createElement(CohortsPage, {
        search: "?cohort=2010-03&exclude_left_censored_2009_12=true&max_period_index=6",
        onSyncSearch: () => {},
      }),
    );
    assert.ok(cohortHtml.includes("Cohort Retention Explorer"));
    assert.ok(cohortHtml.includes("Exclude left-censored 2009-12 launch cohort"));
    assert.ok(cohortHtml.includes('option value="6" selected=""'));
  });

  test("apiClient forwards AbortSignal, encodes special SKU characters, and parses 422 ErrorResponse", async () => {
    const api = await load("/src/services/apiClient.ts");
    const seen = [];
    const originalFetch = globalThis.fetch;
    const controller = new AbortController();

    globalThis.fetch = async (url, init) => {
      seen.push({ url: String(url), signal: init?.signal });
      if (String(url).includes("/segments/query")) {
        return new Response(
          JSON.stringify({
            detail: "Filter count exceeds maximum of 15.",
            error_code: "validation_error",
            status_code: 422,
          }),
          { status: 422, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    };

    try {
      await api.fetchProductDetail("85123A/B?foo", {
        baseUrl: "http://example.test",
        signal: controller.signal,
      });
      assert.equal(seen[0].url, "http://example.test/api/v1/products/85123A%2FB%3Ffoo");
      assert.equal(seen[0].signal, controller.signal);

      await assert.rejects(
        () =>
          api.queryCustomerSegment(
            { combinator: "and", filters: [], page: 1, page_size: 50 },
            { baseUrl: "http://example.test", signal: controller.signal },
          ),
        (err) =>
          err instanceof api.ApiClientError &&
          err.statusCode === 422 &&
          err.errorCode === "validation_error" &&
          err.message.includes("maximum of 15"),
      );
    } finally {
      globalThis.fetch = originalFetch;
    }
  });
});
