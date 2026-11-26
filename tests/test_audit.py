"""Tests for evidence-based StockCode classification and customer metric calculations."""

from __future__ import annotations

from datetime import datetime

import pytest

from backend.pipeline.audit import (
    ALL_CATEGORIES,
    StockCodeEvidence,
    classify_from_evidence,
    classify_stock_code,
    collect_stock_code_evidence,
    compute_customer_metrics,
    deduplicate_cross_sheet_overlap,
    normalize_stock_code,
    summarize_stock_code_categories,
)


@pytest.mark.parametrize(
    "unknown_code",
    [
        "",
        "   ",
        None,
        "UNKNOWN99",
        "FOOBAR",
        "DCGS9999",
        "DCGS0067",
        "C3",
        "GIFT",
        "X123",
    ],
)
def test_unknown_and_unverified_stockcodes_never_classify_as_merchandise(
    unknown_code: object,
) -> None:
    assert classify_stock_code(unknown_code) == "unresolved_ambiguous"
    assert classify_stock_code(unknown_code, has_priced_product_evidence=True) == (
        "unresolved_ambiguous"
    )


def test_standard_format_without_priced_product_evidence_is_unresolved() -> None:
    # Code format alone must never promote an unpriced or note-only SKU to confirmed merchandise.
    assert classify_stock_code("85123A", has_priced_product_evidence=False) == (
        "unresolved_ambiguous"
    )
    assert classify_stock_code("10124C", has_priced_product_evidence=False) == (
        "unresolved_ambiguous"
    )

    zero_price_rows = [
        (
            "500001",
            "85123A",
            "damages",
            -5,
            datetime(2010, 5, 1, 10, 0),
            0.0,
            None,
            "United Kingdom",
        ),
        ("500002", "20713", None, -12, datetime(2010, 5, 1, 10, 5), 0.0, None, "United Kingdom"),
    ]
    ev_map = collect_stock_code_evidence(zero_price_rows)
    assert classify_from_evidence(ev_map["85123A"]) == "unresolved_ambiguous"
    assert classify_from_evidence(ev_map["20713"]) == "unresolved_ambiguous"

    # Non-catalog unknown code remains unresolved even if a row happens to have a non-zero price.
    unknown_priced_ev = StockCodeEvidence(
        code="MYSTERY_ALPHA",
        row_count=1,
        positive_qty_rows=1,
        positive_price_rows=1,
        descriptions={"MYSTERY ITEM": 1},  # type: ignore[arg-type]
    )
    assert classify_from_evidence(unknown_priced_ev) == "unresolved_ambiguous"


def test_explicit_operational_and_confirmed_merchandise_categories() -> None:
    rows = [
        ("536365", "85123A", "CREAM HEART", 6, datetime(2010, 12, 1, 8, 26), 2.55, 17850, "UK"),
        (
            "536366",
            "SP1002",
            "KID'S CHALKBOARD/EASEL",
            2,
            datetime(2010, 12, 1, 8, 30),
            2.95,
            17850,
            "UK",
        ),
        ("536367", "POST", "POSTAGE", 1, datetime(2010, 12, 1, 8, 35), 18.0, 17850, "UK"),
        (
            "554835",
            "23444",
            "Next Day Carriage",
            1,
            datetime(2011, 5, 26, 16, 11),
            15.0,
            15241,
            "UK",
        ),
        ("559131", "23574", "PACKING CHARGE", 1, datetime(2011, 7, 6, 13, 4), 7.5, 18144, "UK"),
        (
            "562113",
            "22016",
            "Dotcomgiftshop Gift Voucher",
            1,
            datetime(2011, 8, 2, 16, 11),
            83.33,
            None,
            "UK",
        ),
        (
            "500010",
            "GIFT_0001_20",
            "Dotcomgiftshop Gift Voucher",
            1,
            datetime(2010, 3, 1, 9, 0),
            17.39,
            None,
            "UK",
        ),
        (
            "C500011",
            "BANK CHARGES",
            "Bank Charges",
            -1,
            datetime(2010, 3, 2, 9, 0),
            15.0,
            17850,
            "UK",
        ),
        ("C500012", "CRUK", "CRUK Commission", -1, datetime(2010, 3, 3, 9, 0), 12.0, 17850, "UK"),
        ("C500013", "D", "Discount", -1, datetime(2010, 3, 4, 9, 0), 5.0, 17850, "UK"),
        (
            "A506401",
            "B",
            "Adjust bad debt",
            1,
            datetime(2010, 4, 29, 13, 36),
            -53594.36,
            None,
            "UK",
        ),
        ("500014", "S", "SAMPLES", 1, datetime(2010, 5, 1, 9, 0), 2.8, None, "UK"),
        (
            "500015",
            "TEST001",
            "This is a test product.",
            1,
            datetime(2010, 5, 2, 9, 0),
            4.5,
            12345,
            "UK",
        ),
        ("500016", "M", "Manual", 1, datetime(2010, 5, 3, 9, 0), 10.0, 17850, "UK"),
        ("500017", "DCGS0067", "ebay", -1, datetime(2010, 5, 4, 9, 0), 0.0, None, "UK"),
        ("518785", "C3", None, -4999, datetime(2010, 8, 11, 16, 55), 0.0, None, "UK"),
    ]
    ev_map = collect_stock_code_evidence(rows)

    assert classify_from_evidence(ev_map["85123A"]) == "confirmed_merchandise"
    assert classify_from_evidence(ev_map["SP1002"]) == "confirmed_merchandise"
    assert classify_from_evidence(ev_map["POST"]) == "postage_and_carriage"
    assert classify_from_evidence(ev_map["23444"]) == "postage_and_carriage"
    assert classify_from_evidence(ev_map["23574"]) == "postage_and_carriage"
    assert classify_from_evidence(ev_map["22016"]) == "gift_vouchers"
    assert classify_from_evidence(ev_map["GIFT_0001_20"]) == "gift_vouchers"
    assert classify_from_evidence(ev_map["BANK CHARGES"]) == "fees_and_commissions"
    assert classify_from_evidence(ev_map["CRUK"]) == "fees_and_commissions"
    assert classify_from_evidence(ev_map["D"]) == "discounts_and_adjustments"
    assert classify_from_evidence(ev_map["B"]) == "discounts_and_adjustments"
    assert classify_from_evidence(ev_map["S"]) == "samples"
    assert classify_from_evidence(ev_map["TEST001"]) == "test_records"
    assert classify_from_evidence(ev_map["M"]) == "other_confirmed_operational"
    assert classify_from_evidence(ev_map["DCGS0067"]) == "unresolved_ambiguous"
    assert classify_from_evidence(ev_map["C3"]) == "unresolved_ambiguous"


def test_customer_metrics_use_corrected_classification_and_timestamp_mode() -> None:
    s1 = [
        # Guest valid merchandise -> Lens 1 only.
        ("490001", "85123A", "CREAM HEART", 2, datetime(2010, 1, 10, 10, 0), 2.55, None, "UK"),
        # Identified customer 1001 event 1 (multi-timestamp invoice across 1 minute).
        ("490002", "85123A", "CREAM HEART", 1, datetime(2010, 1, 15, 10, 0), 2.55, 1001, "UK"),
        ("490002", "22423", "CAKESTAND", 1, datetime(2010, 1, 15, 10, 1), 12.75, 1001, "UK"),
        # Non-merchandise paid lines for 1002 and 1001 must NOT create customer purchase events.
        ("490003", "23444", "Next Day Carriage", 1, datetime(2010, 2, 1, 12, 0), 15.0, 1002, "UK"),
        ("490004", "M", "Manual", 1, datetime(2010, 2, 5, 12, 0), 20.0, 1002, "UK"),
        ("490005", "UNKNOWN_CODE", "Misc", 1, datetime(2010, 2, 6, 12, 0), 5.0, 1002, "UK"),
        # Second event for 1001 (> 90 days later).
        ("510001", "85123A", "CREAM HEART", 3, datetime(2010, 6, 1, 10, 0), 2.55, 1001, "UK"),
        # Overlap row present in both Sheet 1 and Sheet 2.
        ("536365", "85123A", "CREAM HEART", 1, datetime(2010, 12, 1, 8, 26), 2.55, 1001, "UK"),
    ]
    s2 = [
        # Exact overlap duplicate to deduplicate.
        ("536365", "85123A", "CREAM HEART", 1, datetime(2010, 12, 1, 8, 26), 2.55, 1001, "UK"),
    ]

    all_rows = s1 + s2
    ev_map = collect_stock_code_evidence(all_rows)
    classifications = {code: classify_from_evidence(ev) for code, ev in ev_map.items()}
    deduped = deduplicate_cross_sheet_overlap(s1, s2)

    min_res = compute_customer_metrics(deduped, classifications, timestamp_mode="min")
    max_res = compute_customer_metrics(deduped, classifications, timestamp_mode="max")

    assert min_res.lens1_qualifying_rows == 5
    assert min_res.lens2_qualifying_rows == 4
    assert min_res.identified_customers == 1  # 1002 has only carriage/M/unknown -> excluded
    assert min_res.multi_event_customers == 1
    assert min_res.single_event_customers == 0
    assert min_res.repeat_intervals == 2
    assert min_res.intervals_gt_90_days_pct == pytest.approx(100.0)
    # Using max timestamp shifts event 1 later by 1 minute (0.000694d), slightly shortening span.
    assert max_res.median_span_days < min_res.median_span_days
    assert (min_res.median_span_days - max_res.median_span_days) == pytest.approx(1.0 / 1440.0)


def test_stockcode_normalization_reconciliation_and_non_qualifying_filters() -> None:
    assert normalize_stock_code("  85123a ") == "85123A"
    assert normalize_stock_code(None) == ""

    rows = [
        ("536365", " 85123a ", "CREAM HEART", 2, datetime(2010, 12, 1, 8, 26), 2.55, 1001, "UK"),
        ("C536366", "85123A", "CREAM HEART", -1, datetime(2010, 12, 1, 8, 30), 2.55, 1001, "UK"),
        ("A506401", "B", "Adjust bad debt", 1, datetime(2010, 4, 29, 13, 36), -100.0, None, "UK"),
        ("536368", " dot ", "DOTCOM POSTAGE", 1, datetime(2010, 12, 1, 9, 0), 12.0, 1001, "UK"),
        ("536369", "C2", "CARRIAGE", 1, datetime(2010, 12, 1, 9, 5), 50.0, 1001, "UK"),
        ("C536370", "AMAZONFEE", "AMAZON FEE", -1, datetime(2010, 12, 1, 9, 10), 20.0, None, "UK"),
        (
            "536371",
            "ADJUST",
            "Adjustment by john",
            1,
            datetime(2010, 12, 1, 9, 15),
            5.0,
            1001,
            "UK",
        ),
        (
            "536372",
            "ADJUST2",
            "Adjustment by Peter",
            1,
            datetime(2010, 12, 1, 9, 20),
            5.0,
            1001,
            "UK",
        ),
        (
            "536373",
            "TEST002",
            "This is a test product.",
            1,
            datetime(2010, 12, 1, 9, 25),
            1.0,
            1001,
            "UK",
        ),
        ("536374", "GIFT", None, -1, datetime(2010, 12, 1, 9, 30), 0.0, None, "UK"),
        ("536375", "85123A", "CREAM HEART", 1, datetime(2010, 12, 1, 9, 35), 0.0, 1001, "UK"),
        ("536376", "85123A", "CREAM HEART", 1, datetime(2010, 12, 1, 9, 40), 2.55, None, "UK"),
        ("536377", "dcgssboy", "BOYS PARTY BAG", 1, datetime(2010, 12, 1, 9, 45), 1.25, None, "UK"),
    ]
    ev_map = collect_stock_code_evidence(rows)
    summary = summarize_stock_code_categories(ev_map)
    assert set(summary.keys()) == set(ALL_CATEGORIES)
    assert sum(bucket["total_rows"] for bucket in summary.values()) == len(rows)

    classifications = {code: classify_from_evidence(ev) for code, ev in ev_map.items()}
    assert classifications["85123A"] == "confirmed_merchandise"
    assert classifications["DCGSSBOY"] == "confirmed_merchandise"
    assert classifications["DOT"] == "postage_and_carriage"
    assert classifications["C2"] == "postage_and_carriage"
    assert classifications["AMAZONFEE"] == "fees_and_commissions"
    assert classifications["ADJUST"] == "discounts_and_adjustments"
    assert classifications["ADJUST2"] == "discounts_and_adjustments"
    assert classifications["TEST002"] == "test_records"
    assert classifications["GIFT"] == "unresolved_ambiguous"

    metrics = compute_customer_metrics(rows, classifications)
    # Valid paid merchandise: row 1 (ident.) + row 12 (guest) + row 13 (guest) -> 3 L1, 1 L2.
    assert metrics.lens1_qualifying_rows == 3
    assert metrics.lens2_qualifying_rows == 1
    assert metrics.identified_customers == 1
    assert metrics.single_event_customers == 1
