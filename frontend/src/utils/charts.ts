/** Pure SVG chart scale and polyline geometry helpers (zero DOM side effects). */

export interface LinearScaleResult {
  readonly min: number;
  readonly max: number;
  readonly ticks: number[];
}

export function computeNiceScale(
  rawMax: number,
  { minZero = true, tickCount = 5 }: { minZero?: boolean; tickCount?: number } = {},
  rawMin = 0,
): LinearScaleResult {
  const safeMax = Number.isFinite(rawMax) && rawMax > 0 ? rawMax : 1;
  const safeMin = minZero ? 0 : Number.isFinite(rawMin) ? rawMin : 0;
  const span = Math.max(1e-6, safeMax - safeMin);
  const roughStep = span / Math.max(1, tickCount - 1);
  const magnitude = Math.pow(10, Math.floor(Math.log10(roughStep)));
  const fraction = roughStep / magnitude;

  let niceFraction = 10;
  if (fraction <= 1) {
    niceFraction = 1;
  } else if (fraction <= 2) {
    niceFraction = 2;
  } else if (fraction <= 2.5) {
    niceFraction = 2.5;
  } else if (fraction <= 5) {
    niceFraction = 5;
  }

  const step = niceFraction * magnitude;
  const niceMin = minZero ? 0 : Math.floor(safeMin / step) * step;
  const niceMax = Math.max(niceMin + step, Math.ceil(safeMax / step) * step);

  const ticks: number[] = [];
  for (let val = niceMin; val <= niceMax + step * 1e-6; val += step) {
    ticks.push(Number(val.toFixed(6)));
  }
  return { min: niceMin, max: niceMax, ticks };
}

export function buildPolylineSegments(
  points: readonly { x: number; y: number | null }[],
): string[] {
  const segments: string[] = [];
  let current: string[] = [];

  for (const pt of points) {
    if (pt.y === null || !Number.isFinite(pt.y)) {
      if (current.length >= 1) {
        segments.push(current.join(" "));
        current = [];
      }
    } else {
      current.push(`${pt.x.toFixed(2)},${pt.y.toFixed(2)}`);
    }
  }
  if (current.length >= 1) {
    segments.push(current.join(" "));
  }
  return segments;
}
