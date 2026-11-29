/** Phase 8 Batch 1 route identifiers & navigation metadata (Tasks 8.1-8.5). */

export type AppRoute = "overview" | "revenue" | "cohorts";

export interface NavItem {
  readonly route: AppRoute;
  readonly path: string;
  readonly label: string;
  readonly description: string;
}

export const NAV_ITEMS: readonly NavItem[] = [
  {
    route: "overview",
    path: "/",
    label: "Executive Overview",
    description: "Lens 1 & Lens 2 KPIs and ledger reconciliation",
  },
  {
    route: "revenue",
    path: "/revenue",
    label: "Revenue & Seasonality",
    description: "Time series, YoY growth, and weekday trading",
  },
  {
    route: "cohorts",
    path: "/cohorts",
    label: "Cohort Retention",
    description: "Acquisition matrix, horizon decay & monthly active",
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
  return "overview";
}

export function getNavItem(route: AppRoute): NavItem {
  const found = NAV_ITEMS.find((item) => item.route === route);
  return found ?? NAV_ITEMS[0]!;
}
