/** Pure view-state, drawer-accessibility & Batch 2 rule-validation selectors. */

import type { SegmentFieldSpec, SegmentFilterRule } from "../types/api";

export type SegmentOperator = SegmentFilterRule["operator"];
export type SegmentFieldName = SegmentFieldSpec["field"];

export type ExplorerViewPhase = "invalid_range" | "loading" | "error" | "empty" | "ready";

export function resolveRevenueViewPhase(params: {
  readonly hasInvalidDateRange: boolean;
  readonly loading: boolean;
  readonly error: string | null;
  readonly itemCount: number;
}): ExplorerViewPhase {
  if (params.hasInvalidDateRange) {
    return "invalid_range";
  }
  if (params.loading) {
    return "loading";
  }
  if (params.error) {
    return "error";
  }
  if (params.itemCount === 0) {
    return "empty";
  }
  return "ready";
}

export function resolveCohortViewPhase(params: {
  readonly hasInvalidCohortRange: boolean;
  readonly loading: boolean;
  readonly error: string | null;
  readonly cohortCount: number;
}): ExplorerViewPhase {
  if (params.hasInvalidCohortRange) {
    return "invalid_range";
  }
  if (params.loading) {
    return "loading";
  }
  if (params.error) {
    return "error";
  }
  if (params.cohortCount === 0) {
    return "empty";
  }
  return "ready";
}

export function resolvePagedListViewPhase(params: {
  readonly hasInvalidFilter: boolean;
  readonly loading: boolean;
  readonly error: string | null;
  readonly itemCount: number;
}): ExplorerViewPhase {
  if (params.hasInvalidFilter) {
    return "invalid_range";
  }
  if (params.loading) {
    return "loading";
  }
  if (params.error) {
    return "error";
  }
  if (params.itemCount === 0) {
    return "empty";
  }
  return "ready";
}

export interface DrawerA11yState {
  readonly isDrawerHidden: boolean;
  readonly ariaHidden: true | undefined;
  readonly menuButtonExpanded: boolean;
}

export function getDrawerA11yState(
  isMobileViewport: boolean,
  drawerOpen: boolean,
): DrawerA11yState {
  const isDrawerHidden = isMobileViewport && !drawerOpen;
  return {
    isDrawerHidden,
    ariaHidden: isDrawerHidden ? true : undefined,
    menuButtonExpanded: isMobileViewport ? drawerOpen : false,
  };
}

export interface DraftSegmentRule {
  readonly id: string;
  readonly field: SegmentFieldSpec["field"];
  readonly operator: SegmentOperator;
  readonly rawValue: string;
}

export interface CompiledRuleResult {
  readonly rules: SegmentFilterRule[];
  readonly errors: readonly string[];
}

export function compileSegmentDraftRules(
  drafts: readonly DraftSegmentRule[],
  schemaFields: readonly SegmentFieldSpec[],
  maxInListItems: number,
  maxFilters: number,
): CompiledRuleResult {
  const errors: string[] = [];
  if (drafts.length > maxFilters) {
    errors.push(`A maximum of ${maxFilters} filter rules is supported.`);
  }

  const specByField = new Map<string, SegmentFieldSpec>();
  for (const spec of schemaFields) {
    specByField.set(spec.field, spec);
  }

  const rules: SegmentFilterRule[] = [];
  for (const [idx, draft] of drafts.entries()) {
    const label = `Rule ${idx + 1} (${draft.field})`;
    const spec = specByField.get(draft.field);
    if (!spec) {
      errors.push(`${label}: field is not in the server allowlist.`);
      continue;
    }
    if (!spec.allowed_operators.includes(draft.operator)) {
      errors.push(
        `${label}: operator '${draft.operator}' is invalid for type '${spec.value_type}'.`,
      );
      continue;
    }

    const trimmed = draft.rawValue.trim();
    if (!trimmed) {
      errors.push(`${label}: enter a value.`);
      continue;
    }

    if (draft.operator === "in" || draft.operator === "not_in") {
      const parts = trimmed
        .split(",")
        .map((s) => s.trim())
        .filter((s) => s.length > 0);
      if (parts.length === 0) {
        errors.push(`${label}: provide at least one comma-separated value.`);
        continue;
      }
      if (parts.length > maxInListItems) {
        errors.push(`${label}: at most ${maxInListItems} items allowed in a list.`);
        continue;
      }
      if (spec.value_type === "number") {
        const nums: number[] = [];
        let invalid = false;
        for (const p of parts) {
          const parsed = Number(p);
          if (!Number.isFinite(parsed)) {
            errors.push(`${label}: '${p}' is not a valid number.`);
            invalid = true;
            break;
          }
          nums.push(parsed);
        }
        if (invalid) {
          continue;
        }
        rules.push({ field: draft.field, operator: draft.operator, value: nums });
      } else {
        rules.push({ field: draft.field, operator: draft.operator, value: parts });
      }
      continue;
    }

    if (spec.value_type === "boolean") {
      if (trimmed !== "true" && trimmed !== "false") {
        errors.push(`${label}: select true or false.`);
        continue;
      }
      rules.push({ field: draft.field, operator: draft.operator, value: trimmed === "true" });
    } else if (spec.value_type === "number") {
      const parsed = Number(trimmed);
      if (!Number.isFinite(parsed)) {
        errors.push(`${label}: '${trimmed}' is not a valid finite number.`);
        continue;
      }
      rules.push({ field: draft.field, operator: draft.operator, value: parsed });
    } else if (spec.value_type === "date") {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(trimmed)) {
        errors.push(`${label}: expected ISO date YYYY-MM-DD.`);
        continue;
      }
      const parsedDate = new Date(`${trimmed}T00:00:00Z`);
      const validIso =
        !Number.isNaN(parsedDate.getTime()) && parsedDate.toISOString().slice(0, 10) === trimmed;
      if (!validIso) {
        errors.push(`${label}: '${trimmed}' is not a valid calendar date.`);
        continue;
      }
      rules.push({ field: draft.field, operator: draft.operator, value: trimmed });
    } else {
      rules.push({ field: draft.field, operator: draft.operator, value: trimmed });
    }
  }

  return { rules, errors };
}
