/** Interactive cohort retention matrix heatmap with accessible cell readout & row inspection. */

import { useState } from "react";

import type { CohortRetentionCell, CohortSummaryItem } from "../../types/api";
import { buildCohortCellKey, getRetentionCellStyle, indexCohortMatrix } from "../../utils/cohorts";
import { formatGbp, formatInteger, formatPercent } from "../../utils/format";

interface CohortHeatmapProps {
  readonly cohorts: readonly CohortSummaryItem[];
  readonly cells: readonly CohortRetentionCell[];
  readonly selectedCohort: string | null;
  readonly onSelectCohort: (cohortYearMonth: string) => void;
}

export function CohortHeatmap({
  cohorts,
  cells,
  selectedCohort,
  onSelectCohort,
}: CohortHeatmapProps) {
  const matrix = indexCohortMatrix(cohorts, cells);
  const [inspectedCell, setInspectedCell] = useState<CohortRetentionCell | null>(
    () => cells[0] ?? null,
  );

  if (matrix.cohorts.length === 0 || matrix.periodIndices.length === 0) {
    return (
      <div className="dl-state-box">
        <p>No cohort retention cells match the current cohort window and filters.</p>
      </div>
    );
  }

  const activeCell =
    inspectedCell &&
    matrix.cellByKey.has(
      buildCohortCellKey(inspectedCell.cohort_year_month, inspectedCell.period_index),
    )
      ? inspectedCell
      : (cells[0] ?? null);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
      {activeCell ? (
        <div className="dl-chart-tooltip" aria-live="polite">
          <span>
            Cohort <strong>{activeCell.cohort_year_month}</strong> · Horizon{" "}
            <strong>M{activeCell.period_index}</strong> ({activeCell.period_year_month})
          </span>
          <span className="tabular">
            Retention: <strong>{formatPercent(activeCell.cohort_retention_rate, 1)}</strong> (
            {formatInteger(activeCell.retained_customers)} / {formatInteger(activeCell.cohort_size)}{" "}
            buyers)
          </span>
          <span className="tabular">
            Orders: <strong>{formatInteger(activeCell.cohort_period_orders)}</strong> · GMS:{" "}
            <strong>{formatGbp(activeCell.cohort_period_gross_merch_revenue)}</strong>
          </span>
          {activeCell.is_partial_period ? (
            <span className="dl-badge dl-badge-warn">Partial month</span>
          ) : null}
        </div>
      ) : null}

      <div className="dl-heatmap-wrap">
        <table className="dl-heatmap-table">
          <caption className="sr-only">
            Acquisition cohort retention percentage matrix across months since first qualifying
            purchase
          </caption>
          <thead>
            <tr>
              <th scope="col" style={{ textAlign: "left" }}>
                Cohort
              </th>
              <th scope="col">Size</th>
              {matrix.periodIndices.map((idx) => (
                <th key={idx} scope="col" className="tabular">
                  M{idx}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {matrix.cohorts.map((cohort) => {
              const isSelected = cohort.cohort_year_month === selectedCohort;
              return (
                <tr key={cohort.cohort_year_month}>
                  <td>
                    <button
                      type="button"
                      className="dl-heatmap-cohort-btn"
                      aria-pressed={isSelected}
                      onClick={() => onSelectCohort(cohort.cohort_year_month)}
                    >
                      <span className="tabular">{cohort.cohort_year_month}</span>
                      {cohort.is_left_censored_launch_cohort ? (
                        <span
                          className="dl-badge dl-badge-warn"
                          title="Left-censored launch cohort"
                        >
                          LC
                        </span>
                      ) : null}
                    </button>
                  </td>
                  <td className="tabular" style={{ textAlign: "right", paddingRight: "8px" }}>
                    {formatInteger(cohort.cohort_size)}
                  </td>
                  {matrix.periodIndices.map((periodIdx) => {
                    const cell = matrix.cellByKey.get(
                      buildCohortCellKey(cohort.cohort_year_month, periodIdx),
                    );
                    if (!cell) {
                      return (
                        <td key={periodIdx} className="dl-heatmap-empty">
                          —
                        </td>
                      );
                    }
                    const style = getRetentionCellStyle(
                      cell.cohort_retention_rate,
                      cell.period_index,
                    );
                    return (
                      <td key={periodIdx}>
                        <button
                          type="button"
                          className={`dl-heatmap-cell${cell.is_partial_period ? " dl-heatmap-cell-partial" : ""}`}
                          style={{
                            width: "100%",
                            backgroundColor: style.backgroundColor,
                            color: style.color,
                          }}
                          aria-label={`Cohort ${cell.cohort_year_month} month M${cell.period_index}: ${formatPercent(cell.cohort_retention_rate, 1)}, ${cell.retained_customers} retained`}
                          onMouseEnter={() => setInspectedCell(cell)}
                          onFocus={() => setInspectedCell(cell)}
                          onClick={() => {
                            setInspectedCell(cell);
                            onSelectCohort(cell.cohort_year_month);
                          }}
                        >
                          {formatPercent(cell.cohort_retention_rate, 0)}
                        </button>
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
