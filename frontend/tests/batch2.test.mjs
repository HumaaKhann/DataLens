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

describe("DataLens active workbench routing and view state", () => {
  test("navigation exposes only the four supported workbench views", async () => {
    const nav = await load("/src/types/navigation.ts");
    assert.deepEqual(
      nav.NAV_ITEMS.map((item) => item.label),
      ["Executive Overview", "Revenue & Seasonality", "Cohort Retention", "Products & Returns"],
    );
    assert.equal(nav.parseRouteFromPathname("/customers"), "overview");
    assert.equal(nav.parseRouteFromPathname("/customers/12345"), "overview");
    assert.equal(nav.parseRouteFromPathname("/products"), "products");
    assert.equal(nav.parseRouteFromPathname("/products/85123A"), "products");
    assert.equal(nav.parseRouteFromPathname("/segments"), "overview");
  });

  test("urlState helpers serialize and parse query parameters reproducibly", async () => {
    const url = await load("/src/utils/urlState.ts");
    const qs = url.buildSearchString({
      country: "France",
      page: 2,
      empty: "",
      absent: undefined,
      flag: false,
    });
    assert.equal(qs, "?country=France&page=2&flag=false");
    assert.equal(
      url.buildRouteUrl("products", { stockCode: "85123A" }),
      "/products?stockCode=85123A",
    );
    assert.equal(url.readSearchParamString(qs, "country", ""), "France");
    assert.equal(url.readSearchParamBool(qs, "flag", true), false);
    assert.equal(url.readSearchParamPositiveInt(qs, "page", 1), 2);
    assert.equal(url.readSearchParamPositiveInt("?page=0", "page", 1), 1);
    assert.equal(url.readSearchParamTriState("?repeat_only=true", "repeat_only"), "true");
    assert.equal(url.readSearchParamTriState("?repeat_only=bad", "repeat_only"), "");
  });

  test("paged list view reports invalid filters before rendering results", async () => {
    const { resolvePagedListViewPhase } = await load("/src/utils/viewState.ts");
    assert.equal(
      resolvePagedListViewPhase({
        hasInvalidFilter: true,
        loading: false,
        error: null,
        itemCount: 25,
      }),
      "invalid_range",
    );
  });
});

describe("DataLens Phase 8 Batch 2 — API Client Requests", () => {
  test("constructs the supported product and returns endpoints accurately", async () => {
    const api = await load("/src/services/apiClient.ts");
    const recorded = [];
    const originalFetch = globalThis.fetch;
    globalThis.fetch = async (url, init) => {
      recorded.push({
        url: String(url),
        method: init?.method ?? "GET",
        body: init?.body ? JSON.parse(String(init.body)) : null,
      });
      return new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    };

    try {
      await api.fetchProducts(
        {
          merchandise_only: true,
          search: "100%",
          negative_net_only: true,
          page: 1,
          page_size: 50,
        },
        { baseUrl: "http://example.test" },
      );
      await api.fetchProductDetail("85123A/B", { baseUrl: "http://example.test" });
      await api.fetchProductReturnsSummary(
        { min_lines: 20, min_gms: 1000, include_partial_monthly: false },
        { baseUrl: "http://example.test" },
      );
    } finally {
      globalThis.fetch = originalFetch;
    }

    assert.equal(
      recorded[0].url,
      "http://example.test/api/v1/products?merchandise_only=true&search=100%25&negative_net_only=true&page=1&page_size=50",
    );
    assert.equal(recorded[1].url, "http://example.test/api/v1/products/85123A%2FB");
    assert.equal(
      recorded[2].url,
      "http://example.test/api/v1/products/returns/summary?min_lines=20&min_gms=1000&include_partial_monthly=false",
    );
    assert.equal(api.fetchCustomers, undefined);
    assert.equal(api.fetchRfmSummary, undefined);
    assert.equal(api.queryCustomerSegment, undefined);
  });
});

describe("DataLens Phase 8 Batch 2 — Pages, Pagination & Invalid-Filter States", () => {
  test("PaginationBar, ProductsPage, and AppShell render supported controls & navigation", async () => {
    const { PaginationBar } = await load("/src/components/ui/PaginationBar.tsx");
    const { ProductsPage } = await load("/src/pages/ProductsPage.tsx");
    const { AppShell } = await load("/src/layouts/AppShell.tsx");

    const pagHtml = renderToStaticMarkup(
      React.createElement(PaginationBar, {
        pagination: {
          page: 2,
          page_size: 50,
          total_items: 135,
          total_pages: 3,
          has_next: true,
          has_previous: true,
        },
        onPageChange: () => {},
        onPageSizeChange: () => {},
      }),
    );
    assert.ok(pagHtml.includes("Showing 51–100 of 135 items (Page 2 of 3)"));

    const prodInvalidHtml = renderToStaticMarkup(
      React.createElement(ProductsPage, {
        search: "?start_date=2011-09-01&end_date=2011-01-01&stockCode=85123A",
        onSyncSearch: () => {},
      }),
    );
    assert.ok(prodInvalidHtml.includes("Products &amp; Returns Explorer"));
    assert.ok(prodInvalidHtml.includes("Product Detail — 85123A"));
    assert.ok(prodInvalidHtml.includes("Back to product catalog"));
    assert.ok(prodInvalidHtml.includes("Invalid Product Filters:"));
    assert.ok(!prodInvalidHtml.includes("No products match the selected filters"));

    const prodSearchHtml = renderToStaticMarkup(
      React.createElement(ProductsPage, {
        search: "?search=48138",
        onSyncSearch: () => {},
      }),
    );
    assert.ok(prodSearchHtml.includes('value="48138"'));
    assert.ok(prodSearchHtml.includes("Clear search"));
    assert.ok(prodSearchHtml.includes("Apply search/thresholds"));

    const shellHtml = renderToStaticMarkup(
      React.createElement(AppShell, {
        route: "products",
        onNavigate: () => {},
        backendStatus: "connected",
        backendVersion: "0.1.0",
        onRecheckHealth: () => {},
        children: React.createElement("div", null, "Body"),
      }),
    );
    assert.ok(shellHtml.includes('href="/products"'));
    assert.ok(!shellHtml.includes('href="/customers"'));
    assert.ok(!shellHtml.includes('href="/segments"'));
    assert.ok(!shellHtml.includes("Retention Watchlist"));
  });
});
