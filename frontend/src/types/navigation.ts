/** Active workbench route identifiers & grouped navigation metadata. */

export type AppRoute = "overview" | "revenue" | "cohorts" | "products";

export interface NavItem {
  readonly route: AppRoute;
  readonly path: string;
  readonly group: "core" | "commerce";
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
    route: "products",
    path: "/products",
    group: "commerce",
    label: "Products & Returns",
    description: "SKU catalog, C-cancellation exposure & trend",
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
  if (clean === "/products" || clean.startsWith("/products/")) {
    return "products";
  }
  return "overview";
}

export function getNavItem(route: AppRoute): NavItem {
  const found = NAV_ITEMS.find((item) => item.route === route);
  return found ?? NAV_ITEMS[0]!;
}
