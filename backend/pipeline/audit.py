"""Reproducible evidence-based StockCode classification and customer metric audit utility."""

from __future__ import annotations

import argparse
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

import openpyxl

from backend.core.config import get_settings

StockCodeCategory = Literal[
    "confirmed_merchandise",
    "postage_and_carriage",
    "fees_and_commissions",
    "discounts_and_adjustments",
    "samples",
    "gift_vouchers",
    "test_records",
    "other_confirmed_operational",
    "unresolved_ambiguous",
]

ALL_CATEGORIES: tuple[StockCodeCategory, ...] = (
    "confirmed_merchandise",
    "postage_and_carriage",
    "fees_and_commissions",
    "discounts_and_adjustments",
    "samples",
    "gift_vouchers",
    "test_records",
    "other_confirmed_operational",
    "unresolved_ambiguous",
)

STANDARD_MERCHANDISE_PATTERN = re.compile(r"^\d{5}([A-Z]{1,3})?$")

# Non-merchandise canonical codes verified from workbook descriptions, pricing, and invoice use.
POSTAGE_AND_CARRIAGE_CODES: frozenset[str] = frozenset({"POST", "DOT", "C2", "23444", "23574"})
FEES_AND_COMMISSIONS_CODES: frozenset[str] = frozenset({"BANK CHARGES", "AMAZONFEE", "CRUK"})
DISCOUNTS_AND_ADJUSTMENTS_CODES: frozenset[str] = frozenset({"D", "B", "ADJUST", "ADJUST2"})
SAMPLES_CODES: frozenset[str] = frozenset({"S"})
EXPLICIT_GIFT_VOUCHER_CODES: frozenset[str] = frozenset({"22016"})
TEST_RECORD_CODES: frozenset[str] = frozenset({"TEST001", "TEST002"})
OTHER_CONFIRMED_OPERATIONAL_CODES: frozenset[str] = frozenset({"M"})
EXPLICIT_UNRESOLVED_CODES: frozenset[str] = frozenset({"C3", "GIFT"})

# Legacy non-standard codes confirmed via non-empty product descriptions and priced sales.
CONFIRMED_NON_STANDARD_MERCHANDISE_CODES: frozenset[str] = frozenset(
    {
        "DCGS0003",
        "DCGS0004",
        "DCGS0037",
        "DCGS0041",
        "DCGS0044",
        "DCGS0058",
        "DCGS0062",
        "DCGS0066N",
        "DCGS0068",
        "DCGS0069",
        "DCGS0070",
        "DCGS0072",
        "DCGS0075",
        "DCGS0076",
        "DCGSSBOY",
        "DCGSSGIRL",
        "PADS",
        "SP1002",
    }
)

# Descriptions observed only on zero-price operational/write-off notes rather than product titles.
NON_PRODUCT_NOTE_DESCRIPTIONS: frozenset[str] = frozenset(
    {
        "?",
        "adjust",
        "adjustment",
        "check",
        "damaged",
        "damages",
        "dotcom",
        "ebay",
        "found",
        "found by jackie",
        "given away",
        "lost",
        "re-adjustment",
        "rex use",
        "thrown away-can't sell",
        "thrown away-can't sell.",
        "thrown away-rusty",
        "update",
    }
)

DEFAULT_CUTOFFS: tuple[datetime, ...] = (
    datetime(2011, 3, 11, 12, 50),
    datetime(2011, 6, 10, 12, 50),
    datetime(2011, 8, 10, 12, 50),
    datetime(2011, 9, 9, 12, 50),
)


def normalize_stock_code(stock_code: object) -> str:
    """Return canonical trimmed uppercase StockCode string."""
    if stock_code is None:
        return ""
    return str(stock_code).strip().upper()


@dataclass
class StockCodeEvidence:
    """Observed dataset evidence used to classify a canonical StockCode."""

    code: str
    row_count: int = 0
    positive_qty_rows: int = 0
    negative_qty_rows: int = 0
    positive_price_rows: int = 0
    zero_price_rows: int = 0
    negative_price_rows: int = 0
    customer_id_rows: int = 0
    invoice_prefixes: Counter[str] = field(default_factory=Counter)
    descriptions: Counter[str] = field(default_factory=Counter)

    @property
    def has_product_description(self) -> bool:
        """True when at least one non-empty, non-note description appears alongside rows."""
        for desc in self.descriptions:
            normalized = desc.strip().lower()
            if normalized and normalized not in NON_PRODUCT_NOTE_DESCRIPTIONS:
                return True
        return False


def classify_stock_code(
    stock_code: object,
    *,
    has_priced_product_evidence: bool = False,
) -> StockCodeCategory:
    """Classify a StockCode using explicit evidence rules without a merchandise fallback.

    Unknown, unseen, or unpriced codes default strictly to ``unresolved_ambiguous``.
    """
    code = normalize_stock_code(stock_code)
    if not code:
        return "unresolved_ambiguous"
    if code in POSTAGE_AND_CARRIAGE_CODES:
        return "postage_and_carriage"
    if code in FEES_AND_COMMISSIONS_CODES:
        return "fees_and_commissions"
    if code in DISCOUNTS_AND_ADJUSTMENTS_CODES:
        return "discounts_and_adjustments"
    if code in SAMPLES_CODES:
        return "samples"
    if code in EXPLICIT_GIFT_VOUCHER_CODES or code.startswith("GIFT_"):
        return "gift_vouchers"
    if code in TEST_RECORD_CODES:
        return "test_records"
    if code in OTHER_CONFIRMED_OPERATIONAL_CODES:
        return "other_confirmed_operational"
    if code in EXPLICIT_UNRESOLVED_CODES:
        return "unresolved_ambiguous"

    is_catalog_format = bool(STANDARD_MERCHANDISE_PATTERN.fullmatch(code)) or (
        code in CONFIRMED_NON_STANDARD_MERCHANDISE_CODES
    )
    if is_catalog_format and has_priced_product_evidence:
        return "confirmed_merchandise"
    return "unresolved_ambiguous"


def classify_from_evidence(evidence: StockCodeEvidence) -> StockCodeCategory:
    """Classify a StockCode strictly from accumulated row evidence."""
    has_priced_product = evidence.positive_price_rows > 0 and evidence.has_product_description
    return classify_stock_code(evidence.code, has_priced_product_evidence=has_priced_product)


def collect_stock_code_evidence(rows: Iterable[Sequence[object]]) -> dict[str, StockCodeEvidence]:
    """Accumulate per-code behavioral, pricing, quantity, and description evidence."""
    evidence_map: dict[str, StockCodeEvidence] = {}
    for row in rows:
        inv = str(row[0])
        code = normalize_stock_code(row[1])
        desc = "" if row[2] is None else str(row[2]).strip()
        qty = int(row[3])  # type: ignore[arg-type]
        price = float(row[5])  # type: ignore[arg-type]
        customer_id = row[6]

        ev = evidence_map.get(code)
        if ev is None:
            ev = StockCodeEvidence(code=code)
            evidence_map[code] = ev

        ev.row_count += 1
        if qty > 0:
            ev.positive_qty_rows += 1
        elif qty < 0:
            ev.negative_qty_rows += 1

        if price > 0:
            ev.positive_price_rows += 1
        elif price == 0:
            ev.zero_price_rows += 1
        else:
            ev.negative_price_rows += 1

        if customer_id is not None:
            ev.customer_id_rows += 1

        prefix = "C" if inv.startswith("C") else ("A" if inv.startswith("A") else "digits_only")
        ev.invoice_prefixes[prefix] += 1
        if desc:
            ev.descriptions[desc] += 1

    return evidence_map


def summarize_stock_code_categories(
    evidence_map: dict[str, StockCodeEvidence],
) -> dict[StockCodeCategory, dict[str, int]]:
    """Aggregate distinct codes and row counts by explicit StockCodeCategory."""
    summary: dict[StockCodeCategory, dict[str, int]] = {
        cat: {
            "distinct_codes": 0,
            "total_rows": 0,
            "qty_pos": 0,
            "qty_neg": 0,
            "price_pos": 0,
            "price_zero": 0,
            "price_neg": 0,
            "customer_present": 0,
        }
        for cat in ALL_CATEGORIES
    }
    for ev in evidence_map.values():
        cat = classify_from_evidence(ev)
        bucket = summary[cat]
        bucket["distinct_codes"] += 1
        bucket["total_rows"] += ev.row_count
        bucket["qty_pos"] += ev.positive_qty_rows
        bucket["qty_neg"] += ev.negative_qty_rows
        bucket["price_pos"] += ev.positive_price_rows
        bucket["price_zero"] += ev.zero_price_rows
        bucket["price_neg"] += ev.negative_price_rows
        bucket["customer_present"] += ev.customer_id_rows
    return summary


@dataclass(frozen=True)
class CustomerMetricsSummary:
    """Customer coverage, purchase-event history, and 90-day cutoff sensitivity."""

    lens1_qualifying_rows: int
    lens2_qualifying_rows: int
    identified_customers: int
    multi_event_customers: int
    single_event_customers: int
    median_span_days: float
    repeat_intervals: int
    intervals_gt_90_days_pct: float
    cutoff_stats: tuple[tuple[str, int, int, float, int, int, float], ...]


def compute_customer_metrics(
    deduped_rows: Iterable[Sequence[object]],
    classifications: dict[str, StockCodeCategory],
    *,
    allowed_categories: frozenset[StockCodeCategory] = frozenset({"confirmed_merchandise"}),
    excluded_codes: frozenset[str] = frozenset(),
    timestamp_mode: Literal["min", "max"] = "min",
    cutoffs: tuple[datetime, ...] = DEFAULT_CUTOFFS,
) -> CustomerMetricsSummary:
    """Compute Lens 1 / Lens 2 paid-event counts and identified-customer metrics."""
    lens1_rows = 0
    lens2_rows = 0
    cust_invs: dict[object, dict[str, list[datetime]]] = defaultdict(lambda: defaultdict(list))

    for row in deduped_rows:
        inv = str(row[0])
        if inv.startswith(("C", "A")):
            continue
        qty = int(row[3])  # type: ignore[arg-type]
        price = float(row[5])  # type: ignore[arg-type]
        if qty <= 0 or price <= 0:
            continue
        code = normalize_stock_code(row[1])
        if code in excluded_codes:
            continue
        if classifications.get(code, "unresolved_ambiguous") not in allowed_categories:
            continue

        lens1_rows += 1
        customer_id = row[6]
        if customer_id is not None:
            lens2_rows += 1
            dt = row[4]
            assert isinstance(dt, datetime)
            cust_invs[customer_id][inv].append(dt)

    events_by_customer: dict[object, list[datetime]] = {}
    for customer_id, inv_map in cust_invs.items():
        if timestamp_mode == "min":
            event_times = [min(dts) for dts in inv_map.values()]
        else:
            event_times = [max(dts) for dts in inv_map.values()]
        events_by_customer[customer_id] = sorted(event_times)

    spans = sorted(
        (evs[-1] - evs[0]).total_seconds() / 86400.0 for evs in events_by_customer.values()
    )
    if not spans:
        median_span = 0.0
    elif len(spans) % 2 == 1:
        median_span = spans[len(spans) // 2]
    else:
        mid = len(spans) // 2
        median_span = (spans[mid - 1] + spans[mid]) / 2.0

    gaps = [
        (later - earlier).total_seconds() / 86400.0
        for evs in events_by_customer.values()
        for earlier, later in zip(evs, evs[1:], strict=False)
    ]
    gt90_pct = (sum(1 for g in gaps if g > 90.0) / len(gaps) * 100.0) if gaps else 0.0

    cutoff_results: list[tuple[str, int, int, float, int, int, float]] = []
    for cutoff in cutoffs:
        end = cutoff + timedelta(days=90)
        elig_1 = [evs for evs in events_by_customer.values() if any(t <= cutoff for t in evs)]
        inact_1 = sum(1 for evs in elig_1 if not any(cutoff < t <= end for t in evs))
        elig_2 = [
            evs for evs in events_by_customer.values() if sum(1 for t in evs if t <= cutoff) >= 2
        ]
        inact_2 = sum(1 for evs in elig_2 if not any(cutoff < t <= end for t in evs))
        pct_1 = (inact_1 / len(elig_1) * 100.0) if elig_1 else 0.0
        pct_2 = (inact_2 / len(elig_2) * 100.0) if elig_2 else 0.0
        cutoff_results.append(
            (
                cutoff.strftime("%Y-%m-%d %H:%M"),
                len(elig_1),
                inact_1,
                pct_1,
                len(elig_2),
                inact_2,
                pct_2,
            )
        )

    multi = sum(1 for evs in events_by_customer.values() if len(evs) >= 2)
    single = sum(1 for evs in events_by_customer.values() if len(evs) == 1)
    return CustomerMetricsSummary(
        lens1_qualifying_rows=lens1_rows,
        lens2_qualifying_rows=lens2_rows,
        identified_customers=len(events_by_customer),
        multi_event_customers=multi,
        single_event_customers=single,
        median_span_days=median_span,
        repeat_intervals=len(gaps),
        intervals_gt_90_days_pct=gt90_pct,
        cutoff_stats=tuple(cutoff_results),
    )


def deduplicate_cross_sheet_overlap(
    sheet1_rows: Sequence[Sequence[object]],
    sheet2_rows: Sequence[Sequence[object]],
) -> list[Sequence[object]]:
    """Remove exact Dec 1-9, 2010 Sheet 2 overlap rows while preserving within-sheet repeats."""
    overlap_start = datetime(2010, 12, 1)
    overlap_end = datetime(2010, 12, 10)
    return list(sheet1_rows) + [
        row
        for row in sheet2_rows
        if not (isinstance(row[4], datetime) and overlap_start <= row[4] < overlap_end)
    ]


def run_workbook_audit(workbook_path: Path) -> None:
    """Execute read-only StockCode, customer metrics, and timestamp sensitivity audit."""
    wb = openpyxl.load_workbook(workbook_path, read_only=True, data_only=True)
    try:
        s1 = list(wb["Year 2009-2010"].iter_rows(min_row=2, values_only=True))
        s2 = list(wb["Year 2010-2011"].iter_rows(min_row=2, values_only=True))
    finally:
        wb.close()

    all_rows = s1 + s2
    deduped = deduplicate_cross_sheet_overlap(s1, s2)
    evidence_map = collect_stock_code_evidence(all_rows)
    classifications = {code: classify_from_evidence(ev) for code, ev in evidence_map.items()}
    summary = summarize_stock_code_categories(evidence_map)

    print("=== StockCode Evidence Classification (5,131 canonical codes) ===")
    for cat in ALL_CATEGORIES:
        b = summary[cat]
        print(
            f"{cat:28s} | codes={b['distinct_codes']:4d} | rows={b['total_rows']:7d} | "
            f"q+/-={b['qty_pos']}/{b['qty_neg']} | p+/0/-={b['price_pos']}/{b['price_zero']}/"
            f"{b['price_neg']} | cust={b['customer_present']}"
        )

    for label, allowed, excl, ts in (
        ("corrected_min_ts", frozenset({"confirmed_merchandise"}), frozenset(), "min"),
        ("corrected_max_ts", frozenset({"confirmed_merchandise"}), frozenset(), "max"),
        ("corrected_excl_PADS", frozenset({"confirmed_merchandise"}), frozenset({"PADS"}), "min"),
        (
            "sensitivity_plus_M",
            frozenset({"confirmed_merchandise", "other_confirmed_operational"}),
            frozenset(),
            "min",
        ),
    ):
        res = compute_customer_metrics(
            deduped,
            classifications,
            allowed_categories=allowed,
            excluded_codes=excl,
            timestamp_mode=ts,  # type: ignore[arg-type]
        )
        print(
            f"\n[{label}] L1={res.lens1_qualifying_rows} L2={res.lens2_qualifying_rows} "
            f"cust={res.identified_customers} multi={res.multi_event_customers} "
            f"single={res.single_event_customers} med_span={res.median_span_days:.2f}d "
            f"gaps={res.repeat_intervals} gt90={res.intervals_gt_90_days_pct:.2f}%"
        )
        for c_dt, e1, i1, p1, e2, i2, p2 in res.cutoff_stats:
            print(f"  cutoff {c_dt}: >=1 {i1}/{e1} ({p1:.2f}%) | >=2 {i2}/{e2} ({p2:.2f}%)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.pipeline.audit",
        description="Run read-only StockCode classification and customer metric validation.",
    )
    settings = get_settings()
    parser.add_argument(
        "--workbook",
        type=Path,
        default=settings.resolved_raw_xlsx_path,
        help="Path to online_retail_II.xlsx (default: DATALENS_RAW_XLSX_PATH).",
    )
    args = parser.parse_args(argv)
    run_workbook_audit(settings.resolve_path(args.workbook))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
