/** Reusable KPI summary card displaying formatted figures and analytical definitions. */

export type KpiTone = "default" | "primary" | "secondary" | "warning" | "danger";

interface KpiCardProps {
  readonly label: string;
  readonly value: string;
  readonly subtext?: string;
  readonly tone?: KpiTone;
}

export function KpiCard({ label, value, subtext, tone = "default" }: KpiCardProps) {
  return (
    <article className="dl-kpi-card" data-tone={tone}>
      <span className="dl-kpi-label">{label}</span>
      <strong className="dl-kpi-value tabular">{value}</strong>
      {subtext ? <span className="dl-kpi-sub">{subtext}</span> : null}
    </article>
  );
}
