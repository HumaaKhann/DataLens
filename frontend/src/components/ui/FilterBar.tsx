/** Shared accessible horizontal filter bar wrapper for explorer views. */

import type { ReactNode } from "react";

interface FilterBarProps {
  readonly label: string;
  readonly children: ReactNode;
  readonly onReset?: () => void;
  readonly resetDisabled?: boolean;
}

export function FilterBar({ label, children, onReset, resetDisabled = false }: FilterBarProps) {
  return (
    <section className="dl-filter-bar" aria-label={label}>
      {children}
      {onReset ? (
        <button type="button" className="dl-btn" onClick={onReset} disabled={resetDisabled}>
          Reset filters
        </button>
      ) : null}
    </section>
  );
}
