/** Reusable chart panel container providing title, scope tags, legend, and footer notes. */

import type { ReactNode } from "react";

interface ChartCardProps {
  readonly title: string;
  readonly subtitle?: string;
  readonly actions?: ReactNode;
  readonly footer?: ReactNode;
  readonly children: ReactNode;
}

export function ChartCard({ title, subtitle, actions, footer, children }: ChartCardProps) {
  return (
    <section className="dl-panel">
      <div className="dl-panel-header">
        <div>
          <h2 className="dl-panel-title">{title}</h2>
          {subtitle ? <p className="dl-panel-subtitle">{subtitle}</p> : null}
        </div>
        {actions ? <div className="dl-header-meta">{actions}</div> : null}
      </div>
      <div>{children}</div>
      {footer ? <footer className="dl-panel-footer">{footer}</footer> : null}
    </section>
  );
}
