/** Accessible shared pagination controls consuming PaginationMeta across Batch 2 explorers. */

import type { PaginationMeta } from "../../types/api";
import { formatInteger } from "../../utils/format";

interface PaginationBarProps {
  readonly pagination: PaginationMeta;
  readonly onPageChange: (page: number) => void;
  readonly onPageSizeChange?: (pageSize: number) => void;
  readonly pageSizeOptions?: readonly number[];
}

export function PaginationBar({
  pagination,
  onPageChange,
  onPageSizeChange,
  pageSizeOptions = [25, 50, 100, 250],
}: PaginationBarProps) {
  const startItem =
    pagination.total_items === 0 ? 0 : (pagination.page - 1) * pagination.page_size + 1;
  const endItem = Math.min(pagination.total_items, pagination.page * pagination.page_size);

  return (
    <nav className="dl-pagination" aria-label="Result pagination">
      <span className="dl-pagination-info tabular">
        Showing {formatInteger(startItem)}–{formatInteger(endItem)} of{" "}
        {formatInteger(pagination.total_items)} items (Page {formatInteger(pagination.page)} of{" "}
        {formatInteger(Math.max(1, pagination.total_pages))})
      </span>

      <div className="dl-pagination-controls">
        {onPageSizeChange ? (
          <label className="dl-pagination-size">
            <span>Rows</span>
            <select
              className="dl-select"
              value={pagination.page_size}
              aria-label="Rows per page"
              onChange={(e) => onPageSizeChange(Number(e.target.value))}
            >
              {pageSizeOptions.map((size) => (
                <option key={size} value={size}>
                  {size}
                </option>
              ))}
            </select>
          </label>
        ) : null}

        <button
          type="button"
          className="dl-btn"
          disabled={!pagination.has_previous}
          onClick={() => onPageChange(pagination.page - 1)}
        >
          Previous
        </button>
        <button
          type="button"
          className="dl-btn"
          disabled={!pagination.has_next}
          onClick={() => onPageChange(pagination.page + 1)}
        >
          Next
        </button>
      </div>
    </nav>
  );
}
