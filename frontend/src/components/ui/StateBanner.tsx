/** Accessible loading, sanitized error, empty-data, and analytical notice components. */

import type { ReactNode } from "react";

interface LoadingStateProps {
  readonly message?: string;
}

export function LoadingState({ message = "Loading analytical data..." }: LoadingStateProps) {
  return (
    <div className="dl-state-box" role="status" aria-live="polite">
      <p>{message}</p>
    </div>
  );
}

interface ErrorStateProps {
  readonly title?: string;
  readonly message: string;
  readonly onRetry?: () => void;
}

export function ErrorState({
  title = "Unable to load analytical view",
  message,
  onRetry,
}: ErrorStateProps) {
  return (
    <div className="dl-state-box" role="alert">
      <h2>{title}</h2>
      <p>{message}</p>
      {onRetry ? (
        <button type="button" className="dl-btn dl-btn-primary" onClick={onRetry}>
          Retry request
        </button>
      ) : null}
    </div>
  );
}

interface EmptyStateProps {
  readonly title: string;
  readonly message: string;
  readonly action?: ReactNode;
}

export function EmptyState({ title, message, action }: EmptyStateProps) {
  return (
    <div className="dl-state-box">
      <h3>{title}</h3>
      <p>{message}</p>
      {action ?? null}
    </div>
  );
}

interface NoticeBannerProps {
  readonly tone?: "info" | "warning" | "danger";
  readonly children: ReactNode;
  readonly action?: ReactNode;
}

export function NoticeBanner({ tone = "info", children, action }: NoticeBannerProps) {
  return (
    <div className={`dl-banner dl-banner-${tone}`} role={tone === "danger" ? "alert" : "status"}>
      <div>{children}</div>
      {action ? <div>{action}</div> : null}
    </div>
  );
}
