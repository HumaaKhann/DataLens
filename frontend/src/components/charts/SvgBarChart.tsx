/** Reusable accessible zero-anchored SVG bar chart supporting single & negative values. */

import { useState } from "react";

import { computeNiceScale } from "../../utils/charts";

export interface BarDatum {
  readonly id: string;
  readonly label: string;
  readonly shortLabel?: string;
  readonly value: number;
  readonly secondaryLabel?: string;
  readonly color?: string;
  readonly muted?: boolean;
}

interface SvgBarChartProps {
  readonly ariaLabel: string;
  readonly data: readonly BarDatum[];
  readonly formatValue: (val: number) => string;
  readonly formatTick?: (val: number) => string;
  readonly height?: number;
}

export function SvgBarChart({
  ariaLabel,
  data,
  formatValue,
  formatTick = formatValue,
  height = 250,
}: SvgBarChartProps) {
  const [activeIndex, setActiveIndex] = useState<number | null>(null);

  if (data.length === 0) {
    return (
      <div className="dl-state-box">
        <p>No bar chart observations available for the current view.</p>
      </div>
    );
  }

  const width = 680;
  const padLeft = 74;
  const padRight = 18;
  const padTop = 18;
  const padBottom = 42;
  const plotWidth = width - padLeft - padRight;
  const plotHeight = height - padTop - padBottom;

  const rawMax = Math.max(0, ...data.map((d) => d.value));
  const rawMin = Math.min(0, ...data.map((d) => d.value));
  const scale = computeNiceScale(rawMax, { minZero: rawMin >= 0, tickCount: 5 }, rawMin);
  const span = Math.max(1e-6, scale.max - scale.min);

  const valueToY = (val: number) => padTop + ((scale.max - val) / span) * plotHeight;
  const zeroY = valueToY(0);

  const slotWidth = plotWidth / data.length;
  const barWidth = Math.max(14, Math.min(54, slotWidth * 0.6));
  const activeItem =
    activeIndex !== null && activeIndex >= 0 && activeIndex < data.length
      ? data[activeIndex]
      : data[0];

  return (
    <div>
      {activeItem ? (
        <div className="dl-chart-tooltip" aria-live="polite">
          <span>
            <strong>{activeItem.label}</strong>
          </span>
          <span className="tabular">{formatValue(activeItem.value)}</span>
          {activeItem.secondaryLabel ? (
            <span style={{ color: "var(--dl-text-muted)" }}>{activeItem.secondaryLabel}</span>
          ) : null}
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
          const y = valueToY(tick);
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

        {data.map((datum, idx) => {
          const x = padLeft + idx * slotWidth + (slotWidth - barWidth) / 2;
          const valY = valueToY(datum.value);
          const rectY = datum.value >= 0 ? valY : zeroY;
          const rectH = Math.max(2, Math.abs(valY - zeroY));
          const isSelected = activeIndex === idx;
          const fillColor = datum.muted ? "#cbd5e1" : (datum.color ?? "var(--dl-chart-1)");

          return (
            <g
              key={datum.id}
              tabIndex={0}
              role="button"
              aria-label={`${datum.label}: ${formatValue(datum.value)}`}
              onMouseEnter={() => setActiveIndex(idx)}
              onFocus={() => setActiveIndex(idx)}
              onClick={() => setActiveIndex(idx)}
              style={{ cursor: "pointer" }}
            >
              <rect
                x={x}
                y={rectY}
                width={barWidth}
                height={rectH}
                rx={4}
                fill={fillColor}
                stroke={isSelected ? "var(--dl-text-primary)" : "none"}
                strokeWidth={isSelected ? 1.5 : 0}
                opacity={activeIndex !== null && !isSelected ? 0.78 : 1}
              />
              <text
                x={x + barWidth / 2}
                y={height - 14}
                textAnchor="middle"
                fontSize="11"
                fill="var(--dl-text-secondary)"
              >
                {datum.shortLabel ?? datum.label}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}
