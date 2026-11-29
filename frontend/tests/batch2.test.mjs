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

describe("DataLens Phase 8 Batch 2 — Routing, URL State & Segment Rule Compiler", () => {
  test("navigation parses Batch 2 routes cleanly across core and intelligence groups", async () => {
    const nav = await load("/src/types/navigation.ts");
    assert.equal(nav.NAV_ITEMS.length, 6);
    assert.equal(nav.parseRouteFromPathname("/customers"), "customers");
    assert.equal(nav.parseRouteFromPathname("/customers/12345"), "customers");
    assert.equal(nav.parseRouteFromPathname("/products"), "products");
    assert.equal(nav.parseRouteFromPathname("/products/85123A"), "products");
    assert.equal(nav.parseRouteFromPathname("/segments"), "segments");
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
    assert.equal(url.buildRouteUrl("customers", { customerId: 101 }), "/customers?customerId=101");
    assert.equal(url.readSearchParamString(qs, "country", ""), "France");
    assert.equal(url.readSearchParamBool(qs, "flag", true), false);
    assert.equal(url.readSearchParamPositiveInt(qs, "page", 1), 2);
    assert.equal(url.readSearchParamPositiveInt("?page=0", "page", 1), 1);
    assert.equal(url.readSearchParamTriState("?repeat_only=true", "repeat_only"), "true");
    assert.equal(url.readSearchParamTriState("?repeat_only=bad", "repeat_only"), "");
  });

  test("compileSegmentDraftRules enforces schema types, operators, dates, and caps", async () => {
    const { compileSegmentDraftRules, resolvePagedListViewPhase } =
      await load("/src/utils/viewState.ts");

    const sampleSchema = [
      {
        field: "monetary_spend",
        value_type: "number",
        allowed_operators: ["eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in"],
      },
      {
        field: "primary_qualifying_country",
        value_type: "string",
        allowed_operators: ["eq", "neq", "in", "not_in"],
      },
      {
        field: "cohort_month",
        value_type: "date",
        allowed_operators: ["eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in"],
      },
      {
        field: "is_active_trailing_90d_at_cutoff",
        value_type: "boolean",
        allowed_operators: ["eq", "neq"],
      },
    ];

    const ok = compileSegmentDraftRules(
      [
        { id: "1", field: "monetary_spend", operator: "gte", rawValue: "500" },
        {
          id: "2",
          field: "primary_qualifying_country",
          operator: "in",
          rawValue: "France, Germany",
        },
        { id: "3", field: "cohort_month", operator: "gte", rawValue: "2010-01-01" },
        { id: "4", field: "is_active_trailing_90d_at_cutoff", operator: "eq", rawValue: "false" },
      ],
      sampleSchema,
      50,
      15,
    );
    assert.equal(ok.errors.length, 0);
    assert.deepEqual(ok.rules, [
      { field: "monetary_spend", operator: "gte", value: 500 },
      { field: "primary_qualifying_country", operator: "in", value: ["France", "Germany"] },
      { field: "cohort_month", operator: "gte", value: "2010-01-01" },
      { field: "is_active_trailing_90d_at_cutoff", operator: "eq", value: false },
    ]);

    const invalid = compileSegmentDraftRules(
      [
        { id: "a", field: "customer_id", operator: "eq", rawValue: "101" },
        { id: "b", field: "primary_qualifying_country", operator: "gt", rawValue: "France" },
        { id: "c", field: "cohort_month", operator: "gte", rawValue: "2010-02-30" },
        {
          id: "d",
          field: "monetary_spend",
          operator: "in",
          rawValue: Array.from({ length: 51 }, (_, i) => String(i)).join(","),
        },
      ],
      sampleSchema,
      50,
      15,
    );
    assert.equal(invalid.errors.length, 4);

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
  test("constructs Customer, RFM, Product, Returns & POST Segment endpoints accurately", async () => {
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
      await api.fetchCustomers(
        {
          qualifying_only: false,
          rfm_segment: "Champions",
          repeat_only: true,
          min_spend: 100,
          sort_by: "recency_days",
          sort_order: "asc",
          page: 2,
          page_size: 25,
        },
        { baseUrl: "http://example.test" },
      );
      await api.fetchCustomerDetail(14646, { baseUrl: "http://example.test" });
      await api.fetchRfmSummary({ baseUrl: "http://example.test" });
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
      await api.fetchSegmentSchema({ baseUrl: "http://example.test" });
      await api.queryCustomerSegment(
        {
          combinator: "and",
          filters: [{ field: "is_active_trailing_90d_at_cutoff", operator: "eq", value: false }],
          page: 1,
          page_size: 50,
        },
        { baseUrl: "http://example.test" },
      );
    } finally {
      globalThis.fetch = originalFetch;
    }

    assert.equal(
      recorded[0].url,
      "http://example.test/api/v1/customers?qualifying_only=false&rfm_segment=Champions&repeat_only=true&min_spend=100&sort_by=recency_days&sort_order=asc&page=2&page_size=25",
    );
    assert.equal(recorded[1].url, "http://example.test/api/v1/customers/14646");
    assert.equal(recorded[2].url, "http://example.test/api/v1/rfm/summary");
    assert.equal(
      recorded[3].url,
      "http://example.test/api/v1/products?merchandise_only=true&search=100%25&negative_net_only=true&page=1&page_size=50",
    );
    assert.equal(recorded[4].url, "http://example.test/api/v1/products/85123A%2FB");
    assert.equal(
      recorded[5].url,
      "http://example.test/api/v1/products/returns/summary?min_lines=20&min_gms=1000&include_partial_monthly=false",
    );
    assert.equal(recorded[6].url, "http://example.test/api/v1/segments/schema");
    assert.equal(recorded[7].method, "POST");
    assert.equal(recorded[7].url, "http://example.test/api/v1/segments/query");
    assert.deepEqual(recorded[7].body.filters, [
      { field: "is_active_trailing_90d_at_cutoff", operator: "eq", value: false },
    ]);
  });
});

describe("DataLens Phase 8 Batch 2 — Pages, Pagination & Invalid-Filter States", () => {
  test("PaginationBar, CustomersPage, ProductsPage, and SegmentsPage render expected controls & guards", async () => {
    const { PaginationBar } = await load("/src/components/ui/PaginationBar.tsx");
    const { CustomersPage } = await load("/src/pages/CustomersPage.tsx");
    const { ProductsPage } = await load("/src/pages/ProductsPage.tsx");
    const { SegmentsPage } = await load("/src/pages/SegmentsPage.tsx");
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

    const custInvalidHtml = renderToStaticMarkup(
      React.createElement(CustomersPage, {
        search: "?min_spend=500&max_spend=100&customerId=101",
        onSyncSearch: () => {},
        onNavigate: () => {},
      }),
    );
    assert.ok(custInvalidHtml.includes("Customers &amp; RFM Segmentation"));
    assert.ok(custInvalidHtml.includes("Customer Detail — #101"));
    assert.ok(custInvalidHtml.includes("Back to customer list"));
    assert.ok(custInvalidHtml.includes("Inspect ID"));
    assert.ok(custInvalidHtml.includes("Invalid Spend Range:"));
    assert.ok(!custInvalidHtml.includes("No customers match the selected filters"));

    const custBadIdHtml = renderToStaticMarkup(
      React.createElement(CustomersPage, {
        search: "?customerId=abc",
        onSyncSearch: () => {},
        onNavigate: () => {},
      }),
    );
    assert.ok(custBadIdHtml.includes("Customer Detail"));
    assert.ok(custBadIdHtml.includes("Invalid Customer ID"));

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

    const segHtml = renderToStaticMarkup(
      React.createElement(SegmentsPage, {
        search: "",
        onSyncSearch: () => {},
        onNavigate: () => {},
      }),
    );
    assert.ok(segHtml.includes("Segment Builder &amp; Retention Watchlist"));
    assert.ok(segHtml.includes("Dormant Repeat Buyers (Trailing 90d+)"));
    assert.ok(segHtml.includes("High-Spend Lapsed"));
    assert.ok(segHtml.includes("Showing all Lens 2 qualifying buyers (no filter rules active)"));
    assert.ok(!segHtml.includes('class="dl-watchlist-card" aria-pressed="true"'));

    const segPresetHtml = renderToStaticMarkup(
      React.createElement(SegmentsPage, {
        search: "?preset=dormant_repeat",
        onSyncSearch: () => {},
        onNavigate: () => {},
      }),
    );
    assert.ok(
      segPresetHtml.includes("Active watchlist preset: Dormant Repeat Buyers (Trailing 90d+)"),
    );
    assert.ok(segPresetHtml.includes('class="dl-watchlist-card" aria-pressed="true"'));
    assert.ok(segPresetHtml.includes("Matched Segment Summary"));

    const segBadRulesHtml = renderToStaticMarkup(
      React.createElement(SegmentsPage, {
        search: "?rules=not-valid-json",
        onSyncSearch: () => {},
        onNavigate: () => {},
      }),
    );
    assert.ok(segBadRulesHtml.includes("Invalid URL Segment Filters:"));

    const shellHtml = renderToStaticMarkup(
      React.createElement(AppShell, {
        route: "segments",
        onNavigate: () => {},
        backendStatus: "connected",
        backendVersion: "0.1.0",
        onRecheckHealth: () => {},
        children: React.createElement("div", null, "Body"),
      }),
    );
    assert.ok(shellHtml.includes('href="/customers"'));
    assert.ok(shellHtml.includes('href="/products"'));
    assert.ok(shellHtml.includes('href="/segments"'));
  });
});
