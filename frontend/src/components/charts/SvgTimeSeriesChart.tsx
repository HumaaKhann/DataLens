/** Reusable responsive interactive SVG multi-series line chart with partial-period markers. */

import { useState } from "react";

import { buildPolylineSegments, computeNiceScale } from "../../utils/charts";

export interface TimeSeriesSeriesConfig {
  readonly key: string;
  readonly label: string;
  readonly color: string;
  readonly dashed?: boolean;
}

export interface TimeSeriesPointDatum {
  readonly id: string;
  readonly label: string;
  readonly axisLabel: string;
  readonly isPartial?: boolean;
  readonly note?: string | null;
  readonly values: Readonly<Record<string, number | null>>;
}

interface SvgTimeSeriesChartProps {
  readonly ariaLabel: string;
  readonly points: readonly TimeSeriesPointDatum[];
  readonly series: readonly TimeSeriesSeriesConfig[];
  readonly formatValue: (val: number) => string;
  readonly formatTick?: (val: number) => string;
  readonly height?: number;
}

export function SvgTimeSeriesChart({
  ariaLabel,
  points,
  series,
  formatValue,
  formatTick = formatValue,
  height = 290,
}: SvgTimeSeriesChartProps) {
  const [selectedIdx, setSelectedIdx] = useState<number | null>(null);

  if (points.length === 0 || series.length === 0) {
    return (
      <div className="dl-state-box">
        <p>No time-series points available for the selected range and filters.</p>
      </div>
    );
  }

  const width = 820;
  const padLeft = 74;
  const padRight = 22;
  const padTop = 18;
  const padBottom = 40;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;

  const allValues: number[] = [];
  for (const pt of points) {
    for (const s of series) {
      const v = pt.values[s.key];
      if (v !== null && v !== undefined && Number.isFinite(v)) {
        allValues.push(v);
      }
    }
  }
  const rawMax = allValues.length > 0 ? Math.max(...allValues) : 1;
  const scale = computeNiceScale(rawMax, { minZero: true, tickCount: 5 });
  const span = Math.max(1e-6, scale.max - scale.min);

  const xForIndex = (idx: number) =>
    points.length === 1 ? padLeft + plotW / 2 : padLeft + (idx / (points.length - 1)) * plotW;
  const yForValue = (val: number) => padTop + ((scale.max - val) / span) * plotH;

  const labelStep = Math.max(1, Math.ceil(points.length / 8));
  const clampedIdx =
    selectedIdx !== null && selectedIdx >= 0 && selectedIdx < points.length
      ? selectedIdx
      : points.length - 1;
  const activePoint = points[clampedIdx];
  const hitWidth = points.length <= 1 ? plotW : Math.max(8, plotW / points.length);

  return (
    <div>
      {activePoint ? (
        <div className="dl-chart-tooltip" aria-live="polite">
          <strong>{activePoint.label}</strong>
          {activePoint.isPartial ? (
            <span className="dl-badge dl-badge-warn">Partial period</span>
          ) : null}
          {activePoint.note ? <span className="dl-badge">{activePoint.note}</span> : null}
          {series.map((s) => (
            <span key={s.key} className="dl-legend-item tabular">
              <span className="dl-legend-swatch" style={{ backgroundColor: s.color }} />
              <span>
                {s.label}:{" "}
                <strong>
                  {activePoint.values[s.key] !== null && activePoint.values[s.key] !== undefined
                    ? formatValue(activePoint.values[s.key]!)
                    : "—"}
                </strong>
              </span>
            </span>
          ))}
        </div>
      ) : null}

      <svg
        viewBox={`0 0 ${width} ${height}`}
        width="100%"
        role="img"
        aria-label={ariaLabel}
        style={{ display: "block", marginTop: "0.5rem" }}
      >
        {scale.ticks.map((tick) => {
          const y = yForValue(tick);
          return (
            <g key={tick}>
              <line
                x1={padLeft}
                x2={width - padRight}
                y1={y}
                y2={y}
                stroke={tick === 0 ? "var(--dl-chart-axis)" : "var(--dl-chart-grid)"}
                strokeWidth={tick === 0 ? 1.25 : 1}
              />
              <text
                x={padLeft - 8}
                y={y + 4}
                textAnchor="end"
                fontSize="11"
                fill="var(--dl-text-muted)"
              >
                {formatTick(tick)}
              </text>
            </g>
          );
        })}

        {activePoint ? (
          <line
            x1={xForIndex(clampedIdx)}
            x2={xForIndex(clampedIdx)}
            y1={padTop}
            y2={padTop + plotH}
            stroke="var(--dl-border-strong)"
            strokeDasharray="4 4"
          />
        ) : null}

        {series.map((s) => {
          const coords = points.map((pt, idx) => {
            const v = pt.values[s.key];
            return {
              x: xForIndex(idx),
              y: v !== null && v !== undefined && Number.isFinite(v) ? yForValue(v) : null,
            };
          });
          const segments = buildPolylineSegments(coords);
          return (
            <g key={s.key}>
              {segments.map((seg, segIdx) => (
                <polyline
                  key={segIdx}
                  fill="none"
                  stroke={s.color}
                  strokeWidth={2.25}
                  strokeDasharray={s.dashed ? "6 4" : undefined}
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  points={seg}
                />
              ))}
              {coords.map((pt, idx) => {
                const datum = points[idx];
                if (pt.y === null || !datum) {
                  return null;
                }
                const showDot = points.length <= 36 || datum.isPartial || idx === clampedIdx;
                if (!showDot) {
                  return null;
                }
                return (
                  <circle
                    key={datum.id}
                    cx={pt.x}
                    cy={pt.y}
                    r={idx === clampedIdx ? 4.5 : datum.isPartial ? 4 : 2.75}
                    fill={datum.isPartial ? "#ffffff" : s.color}
                    stroke={datum.isPartial ? "var(--dl-accent-warning)" : s.color}
                    strokeWidth={datum.isPartial ? 2 : 1.25}
                  />
                );
              })}
            </g>
          );
        })}

        {points.map((pt, idx) => {
          const x = xForIndex(idx);
          const showTick = idx % labelStep === 0 || idx === points.length - 1;
          return (
            <g key={pt.id}>
              {showTick ? (
                <text
                  x={x}
                  y={height - 14}
                  textAnchor="middle"
                  fontSize="10.5"
                  fill="var(--dl-text-muted)"
                >
                  {pt.axisLabel}
                </text>
              ) : null}
              <rect
                x={x - hitWidth / 2}
                y={padTop}
                width={hitWidth}
                height={plotH}
                fill="transparent"
                tabIndex={0}
                role="button"
                aria-label={`Inspect ${pt.label}`}
                onMouseEnter={() => setSelectedIdx(idx)}
                onFocus={() => setSelectedIdx(idx)}
                onClick={() => setSelectedIdx(idx)}
                style={{ cursor: "crosshair" }}
              />
            </g>
          );
        })}
      </svg>

      <div className="dl-legend" style={{ marginTop: "0.5rem" }}>
        {series.map((s) => (
          <span key={s.key} className="dl-legend-item">
            <span className="dl-legend-swatch" style={{ backgroundColor: s.color }} />
            <span>{s.label}</span>
          </span>
        ))}
        {points.some((p) => p.isPartial) ? (
          <span className="dl-legend-item">
            <span
              className="dl-legend-swatch"
              style={{ backgroundColor: "#ffffff", border: "2px solid var(--dl-accent-warning)" }}
            />
            <span>Partial period</span>
          </span>
        ) : null}
      </div>
    </div>
  );
}
