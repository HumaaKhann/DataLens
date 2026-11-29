/** Lightweight client-side History API routing hook supporting browser Back/Forward. */

import { useCallback, useEffect, useState } from "react";

import { getNavItem, parseRouteFromPathname, type AppRoute } from "../types/navigation";

export interface AppRouterState {
  readonly route: AppRoute;
  readonly navigate: (target: AppRoute) => void;
}

export function useAppRoute(): AppRouterState {
  const [route, setRoute] = useState<AppRoute>(() =>
    parseRouteFromPathname(window.location.pathname),
  );

  useEffect(() => {
    const onPopState = () => {
      setRoute(parseRouteFromPathname(window.location.pathname));
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  useEffect(() => {
    const navItem = getNavItem(route);
    document.title = `${navItem.label} · DataLens Workbench`;
  }, [route]);

  const navigate = useCallback((target: AppRoute) => {
    const targetPath = getNavItem(target).path;
    if (window.location.pathname !== targetPath) {
      window.history.pushState(null, "", targetPath);
    }
    setRoute(target);
  }, []);

  return { route, navigate };
}
