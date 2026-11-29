/** Lightweight client-side History API routing hook supporting query state & Back/Forward. */

import { useCallback, useEffect, useState } from "react";

import { getNavItem, parseRouteFromPathname, type AppRoute } from "../types/navigation";
import { buildRouteUrl, readLocationState, type RouteLocationState } from "../utils/urlState";

export type NavQueryParams = Readonly<Record<string, string | number | boolean | null | undefined>>;

export interface AppRouterState {
  readonly route: AppRoute;
  readonly search: string;
  readonly navigate: (target: AppRoute, params?: NavQueryParams) => void;
  readonly syncSearch: (search: string, mode?: "replace" | "push") => void;
}

export function useAppRoute(): AppRouterState {
  const [locationState, setLocationState] = useState<RouteLocationState>(() => readLocationState());

  useEffect(() => {
    const onPopState = () => {
      setLocationState(readLocationState());
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  useEffect(() => {
    const navItem = getNavItem(locationState.route);
    document.title = `${navItem.label} · DataLens Workbench`;
  }, [locationState.route]);

  const navigate = useCallback((target: AppRoute, params?: NavQueryParams) => {
    const nextUrl = buildRouteUrl(target, params);
    const currentUrl = `${window.location.pathname}${window.location.search}`;
    if (currentUrl !== nextUrl) {
      window.history.pushState(null, "", nextUrl);
    }
    setLocationState({
      route: target,
      search: nextUrl.includes("?") ? nextUrl.slice(nextUrl.indexOf("?")) : "",
    });
  }, []);

  const syncSearch = useCallback((nextSearch: string, mode: "replace" | "push" = "replace") => {
    if (typeof window === "undefined") {
      return;
    }
    const normalized = nextSearch && !nextSearch.startsWith("?") ? `?${nextSearch}` : nextSearch;
    const activeRoute = parseRouteFromPathname(window.location.pathname);
    const targetPath = getNavItem(activeRoute).path;
    const nextUrl = `${targetPath}${normalized}`;
    const currentUrl = `${window.location.pathname}${window.location.search}`;
    if (currentUrl !== nextUrl) {
      if (mode === "push") {
        window.history.pushState(null, "", nextUrl);
      } else {
        window.history.replaceState(null, "", nextUrl);
      }
    }
    setLocationState({ route: activeRoute, search: normalized });
  }, []);

  return {
    route: locationState.route,
    search: locationState.search,
    navigate,
    syncSearch,
  };
}
