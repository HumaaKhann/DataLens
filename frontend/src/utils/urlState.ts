/** URL query-string helpers & navigation state serialization for Task 8.9. */

import { getNavItem, parseRouteFromPathname, type AppRoute } from "../types/navigation";

export interface RouteLocationState {
  readonly route: AppRoute;
  readonly search: string;
}

export function readLocationState(): RouteLocationState {
  if (typeof window === "undefined") {
    return { route: "overview", search: "" };
  }
  return {
    route: parseRouteFromPathname(window.location.pathname),
    search: window.location.search,
  };
}

export function buildSearchString(
  entries: Readonly<Record<string, string | number | boolean | null | undefined>>,
): string {
  const params = new URLSearchParams();
  for (const [key, val] of Object.entries(entries)) {
    if (val !== undefined && val !== null && val !== "") {
      params.set(key, String(val));
    }
  }
  const str = params.toString();
  return str ? `?${str}` : "";
}

export function buildRouteUrl(
  route: AppRoute,
  params?: Readonly<Record<string, string | number | boolean | null | undefined>>,
): string {
  const path = getNavItem(route).path;
  if (!params) {
    return path;
  }
  return `${path}${buildSearchString(params)}`;
}

export function readSearchParamString(search: string, key: string, fallback = ""): string {
  const params = new URLSearchParams(search);
  return params.get(key) ?? fallback;
}

export function readSearchParamBool(search: string, key: string, fallback: boolean): boolean {
  const params = new URLSearchParams(search);
  const raw = params.get(key);
  if (raw === "true") {
    return true;
  }
  if (raw === "false") {
    return false;
  }
  return fallback;
}

export function readSearchParamTriState(search: string, key: string): "" | "true" | "false" {
  const params = new URLSearchParams(search);
  const raw = params.get(key);
  if (raw === "true" || raw === "false") {
    return raw;
  }
  return "";
}

export function readSearchParamPositiveInt(search: string, key: string, fallback: number): number {
  const params = new URLSearchParams(search);
  const raw = params.get(key);
  if (!raw) {
    return fallback;
  }
  const parsed = Number.parseInt(raw, 10);
  if (!Number.isFinite(parsed) || parsed < 1) {
    return fallback;
  }
  return parsed;
}
