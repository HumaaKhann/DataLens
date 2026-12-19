/** Pure view-state and drawer-accessibility selectors. */

export type ExplorerViewPhase = "invalid_range" | "loading" | "error" | "empty" | "ready";

export function resolveRevenueViewPhase(params: {
  readonly hasInvalidDateRange: boolean;
  readonly loading: boolean;
  readonly error: string | null;
  readonly itemCount: number;
}): ExplorerViewPhase {
  if (params.hasInvalidDateRange) {
    return "invalid_range";
  }
  if (params.loading) {
    return "loading";
  }
  if (params.error) {
    return "error";
  }
  if (params.itemCount === 0) {
    return "empty";
  }
  return "ready";
}

export function resolveCohortViewPhase(params: {
  readonly hasInvalidCohortRange: boolean;
  readonly loading: boolean;
  readonly error: string | null;
  readonly cohortCount: number;
}): ExplorerViewPhase {
  if (params.hasInvalidCohortRange) {
    return "invalid_range";
  }
  if (params.loading) {
    return "loading";
  }
  if (params.error) {
    return "error";
  }
  if (params.cohortCount === 0) {
    return "empty";
  }
  return "ready";
}

export function resolvePagedListViewPhase(params: {
  readonly hasInvalidFilter: boolean;
  readonly loading: boolean;
  readonly error: string | null;
  readonly itemCount: number;
}): ExplorerViewPhase {
  if (params.hasInvalidFilter) {
    return "invalid_range";
  }
  if (params.loading) {
    return "loading";
  }
  if (params.error) {
    return "error";
  }
  if (params.itemCount === 0) {
    return "empty";
  }
  return "ready";
}

export interface DrawerA11yState {
  readonly isDrawerHidden: boolean;
  readonly ariaHidden: true | undefined;
  readonly menuButtonExpanded: boolean;
}

export function getDrawerA11yState(
  isMobileViewport: boolean,
  drawerOpen: boolean,
): DrawerA11yState {
  const isDrawerHidden = isMobileViewport && !drawerOpen;
  return {
    isDrawerHidden,
    ariaHidden: isDrawerHidden ? true : undefined,
    menuButtonExpanded: isMobileViewport ? drawerOpen : false,
  };
}
