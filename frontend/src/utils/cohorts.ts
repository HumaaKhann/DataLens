/** Pure helper utilities for transforming CohortRetentionResponse cells & heatmap colors. */

import type { CohortRetentionCell, CohortSummaryItem } from "../types/api";

export interface IndexedCohortMatrix {
  readonly cohorts: CohortSummaryItem[];
  readonly periodIndices: number[];
  readonly cellByKey: ReadonlyMap<string, CohortRetentionCell>;
}

export function buildCohortCellKey(cohortYearMonth: string, periodIndex: number): string {
  return `${cohortYearMonth}::${periodIndex}`;
}

export function indexCohortMatrix(
  cohorts: readonly CohortSummaryItem[],
  cells: readonly CohortRetentionCell[],
): IndexedCohortMatrix {
  const periodSet = new Set<number>();
  const cellByKey = new Map<string, CohortRetentionCell>();

  for (const cell of cells) {
    periodSet.add(cell.period_index);
    cellByKey.set(buildCohortCellKey(cell.cohort_year_month, cell.period_index), cell);
  }

  const periodIndices = Array.from(periodSet).sort((a, b) => a - b);
  return {
    cohorts: [...cohorts],
    periodIndices,
    cellByKey,
  };
}

export interface HeatmapStyle {
  readonly backgroundColor: string;
  readonly color: string;
}

/** Map retention rate in [0, 1] to accessible cobalt-tinted background & foreground text. */
export function getRetentionCellStyle(rate: number | null, periodIndex: number): HeatmapStyle {
  if (rate === null || !Number.isFinite(rate)) {
    return { backgroundColor: "#f1f5f9", color: "#64748b" };
  }
  if (periodIndex === 0) {
    return { backgroundColor: "#1e3a8a", color: "#ffffff" };
  }
  const clamped = Math.max(0, Math.min(1, rate));
  if (clamped >= 0.45) {
    return { backgroundColor: "#1d4ed8", color: "#ffffff" };
  }
  if (clamped >= 0.35) {
    return { backgroundColor: "#2563eb", color: "#ffffff" };
  }
  if (clamped >= 0.25) {
    return { backgroundColor: "#60a5fa", color: "#0f172a" };
  }
  if (clamped >= 0.15) {
    return { backgroundColor: "#bfdbfe", color: "#0f172a" };
  }
  if (clamped > 0) {
    return { backgroundColor: "#e0edff", color: "#0f172a" };
  }
  return { backgroundColor: "#f8fafc", color: "#64748b" };
}
