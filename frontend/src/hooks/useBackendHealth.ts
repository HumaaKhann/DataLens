/** Non-blocking FastAPI /health check hook used in the shared application top bar. */

import { useApiQuery } from "./useApiQuery";
import { fetchHealth } from "../services/apiClient";
import type { HealthResponse } from "../types/api";

export type BackendStatus = "checking" | "connected" | "unreachable";

export interface BackendHealthState {
  readonly status: BackendStatus;
  readonly version: string | null;
  readonly recheck: () => void;
}

export function useBackendHealth(): BackendHealthState {
  const { data, loading, error, retry } = useApiQuery<HealthResponse>(
    (signal) => fetchHealth({ signal }),
    "backend-health",
  );

  let status: BackendStatus = "checking";
  if (!loading) {
    status = error || data?.status !== "ok" ? "unreachable" : "connected";
  }

  return {
    status,
    version: data?.version ?? null,
    recheck: retry,
  };
}
