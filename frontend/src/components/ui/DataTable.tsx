/** Reusable typed DataTable component with tabular numerals and empty-state safety. */

import type { ReactNode } from "react";

export interface TableColumn<T> {
  readonly key: string;
  readonly header: string;
  readonly align?: "left" | "right";
  readonly render: (row: T) => ReactNode;
}

interface DataTableProps<T> {
  readonly caption: string;
  readonly columns: readonly TableColumn<T>[];
  readonly rows: readonly T[];
  readonly getRowKey: (row: T, index: number) => string;
  readonly emptyMessage?: string;
}

export function DataTable<T>({
  caption,
  columns,
  rows,
  getRowKey,
  emptyMessage = "No rows match the selected filters.",
}: DataTableProps<T>) {
  if (rows.length === 0) {
    return (
      <div className="dl-state-box">
        <p>{emptyMessage}</p>
      </div>
    );
  }

  return (
    <div className="dl-table-wrap">
      <table className="dl-table">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>
            {columns.map((col) => (
              <th key={col.key} scope="col" className={col.align === "right" ? "num" : undefined}>
                {col.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, idx) => (
            <tr key={getRowKey(row, idx)}>
              {columns.map((col) => (
                <td key={col.key} className={col.align === "right" ? "num" : undefined}>
                  {col.render(row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
