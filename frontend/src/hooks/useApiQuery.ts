/** Abort-safe React data fetching hook eliminating stale data across key/enabled changes. */

import { useCallback, useEffect, useRef, useState } from "react";

import { ApiClientError } from "../services/apiClient";

export interface QueryState<T> {
  readonly data: T | null;
  readonly loading: boolean;
  readonly error: string | null;
  readonly errorCode: string | null;
  readonly retry: () => void;
}

export interface SettledResult<T> {
  readonly settledKey: string | null;
  readonly data: T | null;
  readonly error: string | null;
  readonly errorCode: string | null;
}

/** Pure selector ensuring stale settled payloads never leak across request keys or disabled states. */
export function deriveQueryState<T>(
  enabled: boolean,
  requestKey: string,
  settled: SettledResult<T>,
  retry: () => void,
): QueryState<T> {
  if (!enabled) {
    return {
      data: null,
      loading: false,
      error: null,
      errorCode: null,
      retry,
    };
  }

  const isCurrent = settled.settledKey === requestKey;
  return {
    data: isCurrent ? settled.data : null,
    loading: !isCurrent,
    error: isCurrent ? settled.error : null,
    errorCode: isCurrent ? settled.errorCode : null,
    retry,
  };
}

/** Execute one abortable request and return its cleanup function preventing stale overwrites. */
export function runAbortableQuery<T>(
  fetcher: (signal: AbortSignal) => Promise<T>,
  requestKey: string,
  onSettle: (result: SettledResult<T>) => void,
): () => void {
  const controller = new AbortController();
  let active = true;

  fetcher(controller.signal)
    .then((result) => {
      if (!active) {
        return;
      }
      onSettle({
        settledKey: requestKey,
        data: result,
        error: null,
        errorCode: null,
      });
    })
    .catch((err: unknown) => {
      if (!active || (err instanceof DOMException && err.name === "AbortError")) {
        return;
      }
      if (err instanceof ApiClientError) {
        onSettle({
          settledKey: requestKey,
          data: null,
          error: err.message,
          errorCode: err.errorCode,
        });
      } else {
        onSettle({
          settledKey: requestKey,
          data: null,
          error: "An unexpected error occurred while loading analytical data.",
          errorCode: "unknown_error",
        });
      }
    });

  return () => {
    active = false;
    controller.abort();
  };
}

export function useApiQuery<T>(
  queryFn: (signal: AbortSignal) => Promise<T>,
  cacheKey: string,
  enabled = true,
): QueryState<T> {
  const [reloadNonce, setReloadNonce] = useState(0);
  const requestKey = `${cacheKey}::${reloadNonce}`;
  const [settled, setSettled] = useState<SettledResult<T>>({
    settledKey: null,
    data: null,
    error: null,
    errorCode: null,
  });

  const queryRef = useRef(queryFn);
  useEffect(() => {
    queryRef.current = queryFn;
  });

  const retry = useCallback(() => {
    setReloadNonce((n) => n + 1);
  }, []);

  useEffect(() => {
    if (!enabled) {
      return;
    }
    return runAbortableQuery((signal) => queryRef.current(signal), requestKey, setSettled);
  }, [requestKey, enabled]);

  return deriveQueryState(enabled, requestKey, settled, retry);
}
