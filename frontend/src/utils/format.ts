/** Deterministic display formatters for DataLens GBP currency, rates, counts, and dates. */

const CURRENCY_FULL = new Intl.NumberFormat("en-GB", {
  style: "currency",
  currency: "GBP",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

const CURRENCY_COMPACT = new Intl.NumberFormat("en-GB", {
  style: "currency",
  currency: "GBP",
  notation: "compact",
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});

const INT_FMT = new Intl.NumberFormat("en-GB", {
  maximumFractionDigits: 0,
});

const COMPACT_NUM = new Intl.NumberFormat("en-GB", {
  notation: "compact",
  maximumFractionDigits: 1,
});

export function formatGbp(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "—";
  }
  return CURRENCY_FULL.format(value);
}

export function formatCompactGbp(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "—";
  }
  if (Math.abs(value) < 1000) {
    return CURRENCY_FULL.format(value);
  }
  return CURRENCY_COMPACT.format(value);
}

export function formatInteger(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "—";
  }
  return INT_FMT.format(Math.round(value));
}

export function formatCompactNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "—";
  }
  if (Math.abs(value) < 1000) {
    return INT_FMT.format(value);
  }
  return COMPACT_NUM.format(value);
}

export function formatPercent(ratio: number | null | undefined, decimals = 1): string {
  if (ratio === null || ratio === undefined || !Number.isFinite(ratio)) {
    return "—";
  }
  return `${(ratio * 100).toFixed(decimals)}%`;
}

export function formatIsoDate(isoValue: string | null | undefined): string {
  if (!isoValue) {
    return "—";
  }
  const datePart = isoValue.slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(datePart)) {
    return isoValue;
  }
  return datePart;
}

export function formatTimestampUtc(isoValue: string | null | undefined): string {
  if (!isoValue) {
    return "—";
  }
  const parsed = new Date(isoValue);
  if (Number.isNaN(parsed.getTime())) {
    return isoValue;
  }
  return `${parsed.toISOString().slice(0, 19).replace("T", " ")} UTC`;
}
