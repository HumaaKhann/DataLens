/** Phase 8 route identifiers & grouped navigation metadata (Tasks 8.1-8.9). */

export type AppRoute = "overview" | "revenue" | "cohorts" | "customers" | "products" | "segments";

export interface NavItem {
  readonly route: AppRoute;
  readonly path: string;
  readonly group: "core" | "intelligence";
  readonly label: string;
  readonly description: string;
}

export const NAV_ITEMS: readonly NavItem[] = [
  {
    route: "overview",
    path: "/",
    group: "core",
    label: "Executive Overview",
    description: "Lens 1 & Lens 2 KPIs and ledger reconciliation",
  },
  {
    route: "revenue",
    path: "/revenue",
    group: "core",
    label: "Revenue & Seasonality",
    description: "Time series, YoY growth, and weekday trading",
  },
  {
    route: "cohorts",
    path: "/cohorts",
    group: "core",
    label: "Cohort Retention",
    description: "Acquisition matrix, horizon decay & monthly active",
  },
  {
    route: "customers",
    path: "/customers",
    group: "intelligence",
    label: "Customers & RFM",
    description: "Segment summary, buyer directory & non-PII profiles",
  },
  {
    route: "products",
    path: "/products",
    group: "intelligence",
    label: "Products & Returns",
    description: "SKU catalog, C-cancellation exposure & trend",
  },
  {
    route: "segments",
    path: "/segments",
    group: "intelligence",
    label: "Segments & Watchlist",
    description: "Rule-based cohorts & 90-day inactivity watchlist",
  },
];

export function parseRouteFromPathname(pathname: string): AppRoute {
  const clean = pathname.replace(/\/+$/, "") || "/";
  if (clean === "/revenue") {
    return "revenue";
  }
  if (clean === "/cohorts") {
    return "cohorts";
  }
  if (clean === "/customers" || clean.startsWith("/customers/")) {
    return "customers";
  }
  if (clean === "/products" || clean.startsWith("/products/")) {
    return "products";
  }
  if (clean === "/segments") {
    return "segments";
  }
  return "overview";
}

export function getNavItem(route: AppRoute): NavItem {
  const found = NAV_ITEMS.find((item) => item.route === route);
  return found ?? NAV_ITEMS[0]!;
}
