/** Centralized frontend runtime configuration backed by Vite environment variables. */

const DEFAULT_API_BASE_URL = "http://127.0.0.1:8000";

export function normalizeBaseUrl(rawUrl: string | undefined): string {
  const trimmed = rawUrl?.trim();
  if (!trimmed) {
    return DEFAULT_API_BASE_URL;
  }
  return trimmed.replace(/\/+$/, "");
}

export interface AppConfig {
  readonly apiBaseUrl: string;
  readonly apiPrefix: string;
  readonly appTitle: string;
}

export function getAppConfig(): AppConfig {
  const metaEnv = (import.meta as { env?: Record<string, string | undefined> }).env;
  return {
    apiBaseUrl: normalizeBaseUrl(metaEnv?.VITE_API_BASE_URL),
    apiPrefix: "/api/v1",
    appTitle: "DataLens",
  };
}

export const APP_CONFIG: AppConfig = getAppConfig();
