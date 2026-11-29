/** Shared page title, eyebrow, explanatory subtitle, and metadata pill slot. */

import type { ReactNode } from "react";

interface PageHeaderProps {
  readonly eyebrow: string;
  readonly title: string;
  readonly subtitle: string;
  readonly meta?: ReactNode;
}

export function PageHeader({ eyebrow, title, subtitle, meta }: PageHeaderProps) {
  return (
    <header className="dl-page-header">
      <div>
        <p className="dl-eyebrow">{eyebrow}</p>
        <h1>{title}</h1>
        <p className="dl-page-subtitle">{subtitle}</p>
      </div>
      {meta ? <div className="dl-header-meta">{meta}</div> : null}
    </header>
  );
}
