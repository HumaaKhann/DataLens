"""Tests for Phase 6, Batch 1 (Tasks 6.1-6.3): 90d inactivity target, splits & PIT features."""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import duckdb
import pytest

from backend.core.db import duckdb_connection
from backend.pipeline.cleaning import (
    CLEANING_RUNS_TABLE,
    ROW_DISPOSITIONS_TABLE,
    STOCK_CODE_TAXONOMY_TABLE,
    qualify_table,
    run_cleaning_dispositions_on_connection,
)
from backend.pipeline.core import (
    CORE_REFRESH_RUNS_TABLE,
    DIM_CUSTOMER_TABLE,
    DIM_DATE_TABLE,
    DIM_PRODUCT_TABLE,
    FACT_INVOICE_LINES_TABLE,
    refresh_core_warehouse_on_connection,
)
from backend.pipeline.features import (
    IMPLEMENTED_FEATURE_NAMES,
    IncompleteOutcomeWindowError,
    build_snapshot_features_and_targets_on_connection,
    build_temporal_dataset_on_connection,
    design_chronological_windows,
    get_complete_date_bounds,
    main,
    run_phase6_batch1_pipeline,
    validate_snapshot_window,
)
from backend.pipeline.outliers import (
    CROSS_CATEGORY_OFFSET_AUDIT_TABLE,
    OUTLIER_AUDIT_RUNS_TABLE,
    OUTLIER_THRESHOLD_AUDIT_TABLE,
    ROW_OUTLIER_FLAGS_TABLE,
    run_outlier_and_offset_audit_on_connection,
)
from backend.pipeline.staging import INGESTION_RUNS_TABLE, RAW_TRANSACTIONS_TABLE
from tests.test_core_warehouse import _row, _seed_staging


def _build_core_from_rows(conn: duckdb.DuckDBPyConnection, rows: list[object]) -> None:
    _seed_staging(conn, rows)
    run_cleaning_dispositions_on_connection(conn)
    run_outlier_and_offset_audit_on_connection(conn)
    refresh_core_warehouse_on_connection(conn)


def _fp(conn: duckdb.DuckDBPyConnection, tbl: str) -> object:
    q = qualify_table(conn, tbl)
    return conn.execute(
        f"SELECT COUNT(*), COALESCE(BIT_XOR(HASH(src)), 0) FROM {q} AS src"
    ).fetchone()


def _feature_vector(row: object) -> dict[str, object]:
    return {name: getattr(row, name) for name in IMPLEMENTED_FEATURE_NAMES}


def test_target_positive_negative_and_exact_day_boundaries() -> None:
    """Verify exact (as_of, as_of+90d] boundary rules and exclusion of non-qualifying events."""
    rows = [
        # Eligible anchor customer 101: buys on as_of_date only -> inactive (1)
        _row(
            "Year 2010-2011",
            2,
            "500101",
            "85123A",
            "LANTERN",
            2,
            datetime(2010, 12, 10, 9, 0),
            "5.00",
            101,
        ),
        # Eligible customer 102: buys on as_of_date and as_of_date + 1d -> active (0)
        _row(
            "Year 2010-2011",
            3,
            "500102",
            "85123A",
            "LANTERN",
            1,
            datetime(2010, 12, 10, 10, 0),
            "5.00",
            102,
        ),
        _row(
            "Year 2010-2011",
            4,
            "500103",
            "85123A",
            "LANTERN",
            1,
            datetime(2010, 12, 11, 8, 30),
            "5.00",
            102,
        ),
        # Eligible customer 103: buys on as_of_date and exact as_of_date + 90d -> active (0)
        _row(
            "Year 2010-2011",
            5,
            "500104",
            "85123A",
            "LANTERN",
            1,
            datetime(2010, 12, 10, 11, 0),
            "5.00",
            103,
        ),
        _row(
            "Year 2010-2011",
            6,
            "500105",
            "85123A",
            "LANTERN",
            1,
            datetime(2011, 3, 10, 18, 0),
            "5.00",
            103,
        ),
        # Eligible customer 104: buys on as_of_date and as_of_date + 91d -> inactive (1)
        _row(
            "Year 2010-2011",
            7,
            "500106",
            "85123A",
            "LANTERN",
            1,
            datetime(2010, 12, 10, 12, 0),
            "5.00",
            104,
        ),
        _row(
            "Year 2010-2011",
            8,
            "500107",
            "85123A",
            "LANTERN",
            1,
            datetime(2011, 3, 11, 9, 0),
            "5.00",
            104,
        ),
        # Eligible customer 105: future rows are ONLY C* cancel, POST fee, zero-price -> inactive
        _row(
            "Year 2010-2011",
            9,
            "500108",
            "85123A",
            "LANTERN",
            2,
            datetime(2010, 12, 10, 13, 0),
            "5.00",
            105,
        ),
        _row(
            "Year 2010-2011",
            10,
            "C500108",
            "85123A",
            "LANTERN",
            -1,
            datetime(2011, 1, 5, 10, 0),
            "5.00",
            105,
        ),
        _row(
            "Year 2010-2011",
            11,
            "500109",
            "POST",
            "POSTAGE",
            1,
            datetime(2011, 1, 10, 10, 0),
            "15.00",
            105,
        ),
        _row(
            "Year 2010-2011",
            12,
            "500110",
            "85123A",
            "FREE GIFT",
            1,
            datetime(2011, 1, 12, 10, 0),
            "0.00",
            105,
        ),
        # Guest order (customer_id IS NULL): must never enter panel
        _row(
            "Year 2010-2011",
            13,
            "500111",
            "85123A",
            "LANTERN",
            1,
            datetime(2010, 12, 10, 14, 0),
            "5.00",
            None,
        ),
        _row(
            "Year 2010-2011",
            14,
            "500112",
            "85123A",
            "LANTERN",
            1,
            datetime(2010, 12, 20, 14, 0),
            "5.00",
            None,
        ),
        # Complete final day marker after 2011-03-11 so 2011-03-10 is unambiguously complete
        _row(
            "Year 2010-2011",
            15,
            "500113",
            "85123A",
            "LANTERN",
            1,
            datetime(2011, 3, 12, 10, 0),
            "5.00",
            106,
        ),
    ]
    with duckdb_connection(":memory:") as conn:
        _build_core_from_rows(conn, rows)
        panel, summary = build_snapshot_features_and_targets_on_connection(conn, date(2010, 12, 10))

    by_cust = {r.customer_id: r for r in panel}
    assert set(by_cust.keys()) == {101, 102, 103, 104, 105}
    assert by_cust[101].target_inactive_90d == 1
    assert by_cust[102].target_inactive_90d == 0
    assert by_cust[103].target_inactive_90d == 0
    assert by_cust[104].target_inactive_90d == 1
    assert by_cust[105].target_inactive_90d == 1
    assert by_cust[101].recency_days == 0
    assert summary.eligible_customers == 5
    assert summary.inactive_90d_count == 3
    assert summary.active_90d_count == 2
    # Customer 106 only bought on 2011-03-12 (> as_of_date) so excluded at 2010-12-10
    assert summary.excluded_no_prior_purchase_customers == 1


def test_incomplete_future_window_and_partial_final_day_rejected() -> None:
    """Reject snapshots whose +90d window extends onto a partial final day or past bounds."""
    rows = [
        _row(
            "Year 2010-2011",
            2,
            "510001",
            "85123A",
            "LANTERN",
            1,
            datetime(2010, 12, 10, 9, 0),
            "5.00",
            111,
        ),
        _row(
            "Year 2010-2011",
            3,
            "510002",
            "85123A",
            "LANTERN",
            1,
            datetime(2010, 12, 11, 9, 0),
            "5.00",
            111,
        ),
        # Final day 2011-03-11 ends at 12:30:00 (< 23:59:59) -> partial -> complete = 2011-03-10
        _row(
            "Year 2010-2011",
            4,
            "510003",
            "85123A",
            "LANTERN",
            1,
            datetime(2011, 3, 11, 12, 30),
            "5.00",
            112,
        ),
    ]
    with duckdb_connection(":memory:") as conn:
        _build_core_from_rows(conn, rows)
        min_dt, max_dt, _max_ts, last_complete, final_partial = get_complete_date_bounds(conn)
        assert min_dt == date(2010, 12, 10)
        assert max_dt == date(2011, 3, 11)
        assert final_partial is True
        assert last_complete == date(2011, 3, 10)

        # 2010-12-10 + 90d = 2011-03-10 -> valid
        out_start, out_end = validate_snapshot_window(date(2010, 12, 10), min_dt, last_complete)
        assert (out_start, out_end) == (date(2010, 12, 11), date(2011, 3, 10))

        # 2010-12-11 + 90d = 2011-03-11 (partial final day) -> must fail closed
        with pytest.raises(IncompleteOutcomeWindowError, match="last complete dataset date"):
            build_snapshot_features_and_targets_on_connection(conn, date(2010, 12, 11))

        # Insufficient span for 365d history + 90d outcome -> must fail closed
        with pytest.raises(IncompleteOutcomeWindowError, match="span"):
            design_chronological_windows(conn, min_history_days=365, outcome_days=90, step_days=91)


def test_customer_eligibility_excludes_zero_prior_qualifying_history() -> None:
    """Exclude future-only and cancel/operational-only customers as of snapshot date."""
    rows = [
        _row(
            "Year 2010-2011",
            2,
            "520001",
            "85123A",
            "LANTERN",
            1,
            datetime(2010, 12, 10, 9, 0),
            "10.00",
            203,
        ),
        # Future-only customer 201
        _row(
            "Year 2010-2011",
            3,
            "520002",
            "85123A",
            "LANTERN",
            1,
            datetime(2010, 12, 20, 9, 0),
            "10.00",
            201,
        ),
        # Cancel + POST only before as_of_date, paid order later -> ineligible on 2010-12-10
        _row(
            "Year 2009-2010",
            4,
            "C520003",
            "85123A",
            "LANTERN",
            -1,
            datetime(2010, 11, 28, 9, 0),
            "10.00",
            202,
        ),
        _row(
            "Year 2009-2010",
            5,
            "520004",
            "POST",
            "POSTAGE",
            1,
            datetime(2010, 11, 29, 9, 0),
            "15.00",
            202,
        ),
        _row(
            "Year 2010-2011",
            6,
            "520005",
            "85123A",
            "LANTERN",
            1,
            datetime(2010, 12, 25, 9, 0),
            "10.00",
            202,
        ),
        # End marker
        _row(
            "Year 2010-2011",
            7,
            "520006",
            "85123A",
            "LANTERN",
            1,
            datetime(2011, 3, 20, 10, 0),
            "10.00",
            203,
        ),
    ]
    with duckdb_connection(":memory:") as conn:
        _build_core_from_rows(conn, rows)
        panel, summary = build_snapshot_features_and_targets_on_connection(conn, date(2010, 12, 10))

    assert [r.customer_id for r in panel] == [203]
    assert panel[0].target_inactive_90d == 1  # 2011-03-20 is past 2011-03-10
    assert summary.eligible_customers == 1
    assert summary.excluded_no_prior_purchase_customers == 2


def test_chronological_window_design_and_zero_overlap() -> None:
    """Verify exact 4 chronological non-overlapping windows matching Retail II bounds."""
    rows = [
        _row(
            "Year 2009-2010",
            2,
            "489434",
            "85123A",
            "LANTERN",
            2,
            datetime(2009, 12, 1, 9, 0),
            "5.00",
            301,
        ),
        _row(
            "Year 2010-2011",
            3,
            "581492",
            "85123A",
            "LANTERN",
            1,
            datetime(2011, 12, 9, 12, 50),
            "5.00",
            301,
        ),
    ]
    with duckdb_connection(":memory:") as conn:
        _build_core_from_rows(conn, rows)
        plan = design_chronological_windows(conn)

    assert plan.dataset_min_date == date(2009, 12, 1)
    assert plan.dataset_max_date == date(2011, 12, 9)
    assert plan.final_day_is_partial is True
    assert plan.last_complete_calendar_date == date(2011, 12, 8)
    assert plan.max_adjacent_outcome_overlap_days == 0
    assert plan.cross_split_leakage_free is True

    expected = [
        ("T1_2010-12-10", "train", date(2010, 12, 10), date(2010, 12, 11), date(2011, 3, 10), 375),
        ("T2_2011-03-11", "train", date(2011, 3, 11), date(2011, 3, 12), date(2011, 6, 9), 466),
        (
            "T3_2011-06-10",
            "validation",
            date(2011, 6, 10),
            date(2011, 6, 11),
            date(2011, 9, 8),
            557,
        ),
        (
            "T4_2011-09-09",
            "holdout_test",
            date(2011, 9, 9),
            date(2011, 9, 10),
            date(2011, 12, 8),
            648,
        ),
    ]
    assert len(plan.snapshots) == 4
    for snap, (sid, role, as_of, out_s, out_e, hist_days) in zip(
        plan.snapshots, expected, strict=True
    ):
        assert snap.snapshot_id == sid
        assert snap.split_role == role
        assert snap.as_of_date == as_of
        assert snap.outcome_start_date == out_s
        assert snap.outcome_end_date == out_e
        assert snap.history_days_available == hist_days


def test_strict_point_in_time_feature_invariance_against_future_mutations() -> None:
    """Adding or altering transactions after as_of_date must leave all 37 features bit-identical."""
    base_rows = [
        _row(
            "Year 2009-2010",
            2,
            "530001",
            "85123A",
            "LANTERN",
            2,
            datetime(2010, 10, 1, 9, 0),
            "10.00",
            301,
            "United Kingdom",
        ),
        _row(
            "Year 2010-2011",
            3,
            "530002",
            "84879",
            "ORNAMENT",
            3,
            datetime(2010, 12, 10, 11, 0),
            "5.00",
            301,
            "United Kingdom",
        ),
        _row(
            "Year 2010-2011",
            4,
            "530003",
            "85123A",
            "LANTERN",
            1,
            datetime(2011, 4, 1, 10, 0),
            "5.00",
            301,
            "United Kingdom",
        ),
    ]
    mutated_rows = [
        *base_rows,
        # Future huge purchase inside (2010-12-10, 2011-03-10] -> flips target 1 -> 0
        _row(
            "Year 2010-2011",
            5,
            "530004",
            "22423",
            "CAKESTAND",
            20,
            datetime(2011, 1, 15, 14, 0),
            "50.00",
            301,
            "Germany",
        ),
        # Future cancellation inside future window
        _row(
            "Year 2010-2011",
            6,
            "C530004",
            "22423",
            "CAKESTAND",
            -5,
            datetime(2011, 1, 20, 14, 0),
            "50.00",
            301,
            "Germany",
        ),
        # Future multi-order burst
        _row(
            "Year 2010-2011",
            7,
            "530005",
            "85123A",
            "LANTERN",
            5,
            datetime(2011, 3, 25, 14, 0),
            "25.00",
            301,
            "Germany",
        ),
    ]

    with duckdb_connection(":memory:") as conn_a, duckdb_connection(":memory:") as conn_b:
        _build_core_from_rows(conn_a, base_rows)
        _build_core_from_rows(conn_b, mutated_rows)

        rows_a, _ = build_snapshot_features_and_targets_on_connection(conn_a, date(2010, 12, 10))
        rows_b, _ = build_snapshot_features_and_targets_on_connection(conn_b, date(2010, 12, 10))

    assert len(rows_a) == len(rows_b) == 1
    assert rows_a[0].target_inactive_90d == 1
    assert rows_b[0].target_inactive_90d == 0
    assert _feature_vector(rows_a[0]) == _feature_vector(rows_b[0])


def test_repeated_customers_across_snapshots_and_panel_grain() -> None:
    """Verify (customer_id, as_of_date) grain and exact repeat-customer panel tracking."""
    rows = [
        # Cust 401 buys at start and later -> appears in T1, T2, T3, T4 (4 appearances)
        _row(
            "Year 2009-2010",
            2,
            "540001",
            "85123A",
            "LANTERN",
            1,
            datetime(2009, 12, 1, 9, 0),
            "10.00",
            401,
        ),
        _row(
            "Year 2010-2011",
            3,
            "540002",
            "85123A",
            "LANTERN",
            1,
            datetime(2011, 4, 1, 9, 0),
            "10.00",
            401,
        ),
        # Cust 402 first buys on 2011-05-01 -> appears ONLY in T3 and T4 (2 appearances)
        _row(
            "Year 2010-2011",
            4,
            "540003",
            "84879",
            "ORNAMENT",
            2,
            datetime(2011, 5, 1, 9, 0),
            "8.00",
            402,
        ),
        # End marker 2011-12-09 12:50 (partial)
        _row(
            "Year 2010-2011",
            5,
            "540004",
            "84879",
            "ORNAMENT",
            1,
            datetime(2011, 12, 9, 12, 50),
            "8.00",
            402,
        ),
    ]
    with duckdb_connection(":memory:") as conn:
        _build_core_from_rows(conn, rows)
        result = build_temporal_dataset_on_connection(conn)

    assert len(result.snapshot_summaries) == 4
    # T1: {401}, T2: {401}, T3: {401, 402}, T4: {401, 402} => 6 rows, 2 unique, 2 repeated
    assert result.total_panel_rows == 6
    assert result.unique_customers_across_panel == 2
    assert result.repeated_customers_across_snapshots == 2

    keys = [(r.customer_id, r.as_of_date) for r in result.rows]
    assert len(keys) == len(set(keys))
    for summary in result.snapshot_summaries:
        assert summary.eligible_ge2_prior + summary.eligible_eq1_prior == summary.eligible_customers
        assert summary.inactive_90d_count + summary.active_90d_count == summary.eligible_customers


def test_gap_stats_rolling_windows_spend_trend_and_cancel_ratios() -> None:
    """Verify exact numerical math and NULL rules across 1-order, 2-order, and 4-order buyers."""
    as_of = date(2010, 12, 10)
    rows = [
        # Customer 501: 1-order buyer on 2009-12-05 (left-censored 2009-12, zero prev90 spend)
        _row(
            "Year 2009-2010",
            2,
            "550001",
            "85123A",
            "LANTERN",
            2,
            datetime(2009, 12, 5, 10, 0),
            "10.00",
            501,
        ),
        # Customer 502: 2-order buyer (gap = 30 days)
        _row(
            "Year 2010-2011",
            3,
            "550002",
            "85123A",
            "LANTERN",
            1,
            datetime(2010, 10, 21, 10, 0),
            "20.00",
            502,
        ),
        _row(
            "Year 2010-2011",
            4,
            "550003",
            "85123A",
            "LANTERN",
            1,
            datetime(2010, 11, 20, 10, 0),
            "40.00",
            502,
        ),
        # Customer 503: 4-order buyer in France with gaps [10, 20, 30] and 1 merch cancellation
        _row(
            "Year 2010-2011",
            5,
            "550004",
            "85123A",
            "LANTERN",
            1,
            datetime(2010, 9, 1, 9, 0),
            "10.00",
            503,
            "France",
        ),  # prev_90d!
        _row(
            "Year 2010-2011",
            6,
            "550005",
            "85123A",
            "LANTERN",
            2,
            datetime(2010, 9, 11, 9, 0),
            "15.00",
            503,
            "France",
        ),  # prev_90d (day 91 back)
        _row(
            "Year 2010-2011",
            7,
            "550006",
            "84879",
            "ORNAMENT",
            2,
            datetime(2010, 10, 1, 9, 0),
            "10.00",
            503,
            "France",
        ),  # last_90d
        _row(
            "Year 2010-2011",
            8,
            "550007",
            "22423",
            "CAKESTAND",
            1,
            datetime(2010, 10, 31, 9, 0),
            "40.00",
            503,
            "France",
        ),  # last_90d
        # Merch cancellation for 503 before as_of_date: abs(value) = 20.00
        _row(
            "Year 2010-2011",
            9,
            "C550006",
            "84879",
            "ORNAMENT",
            -2,
            datetime(2010, 10, 2, 10, 0),
            "10.00",
            503,
            "France",
        ),
        # Complete final day marker
        _row(
            "Year 2010-2011",
            10,
            "550008",
            "85123A",
            "LANTERN",
            1,
            datetime(2011, 3, 15, 10, 0),
            "5.00",
            501,
        ),
    ]
    # Day windows for as_of = 2010-12-10:
    # last_90d starts 2010-09-12; prev_90d [2010-06-14, 2010-09-11] = 550004(10)+550005(30) = 40
    # last_90d = 550006 (20) + 550007 (40) = 60 -> ratio = 1.500000, delta = +20.00
    with duckdb_connection(":memory:") as conn:
        _build_core_from_rows(conn, rows)
        panel, _ = build_snapshot_features_and_targets_on_connection(conn, as_of)

    by_cust = {r.customer_id: r for r in panel}

    # 1-order buyer checks
    c501 = by_cust[501]
    assert c501.prior_qualifying_orders == 1
    assert c501.is_left_censored_2009_12 is True
    assert c501.is_mature_90d_history is True
    assert c501.is_repeat_customer_as_of is False
    assert c501.prior_order_frequency_per_30d == Decimal("0.080863")
    assert c501.gap_count == 0
    assert c501.gap_mean_days is None
    assert c501.gap_median_days is None
    assert c501.gap_std_days is None
    assert c501.gap_min_days is None
    assert c501.gap_max_days is None
    assert c501.recency_to_median_gap_ratio is None
    assert c501.spend_trend_90d_ratio is None  # zero prev_90d spend -> NULL

    # 2-order buyer checks (1 gap -> std NULL, mean/median = 30.0)
    c502 = by_cust[502]
    assert c502.is_mature_90d_history is False  # first order 2010-10-21 -> tenure=50 < 90
    assert c502.is_repeat_customer_as_of is True
    assert c502.gap_count == 1
    assert c502.gap_mean_days == 30.0
    assert c502.gap_median_days == 30.0
    assert c502.gap_std_days is None
    assert c502.recency_days == 20  # 2010-12-10 - 2010-11-20
    assert c502.recency_to_median_gap_ratio == 0.6667

    # 4-order buyer checks (gaps [10, 20, 30] -> mean 20, median 20, sample std 10.0)
    c503 = by_cust[503]
    assert c503.prior_qualifying_orders == 4
    assert c503.prior_qualifying_spend == Decimal("100.00")
    assert c503.prior_aov == Decimal("25.00")
    assert c503.orders_last_30d == 0
    assert c503.orders_last_90d == 2
    assert c503.spend_last_90d == Decimal("60.00")
    assert c503.orders_prev_90d == 2
    assert c503.spend_prev_90d == Decimal("40.00")
    assert c503.spend_trend_90d_delta == Decimal("20.00")
    assert c503.spend_trend_90d_ratio == Decimal("1.500000")
    assert c503.gap_count == 3
    assert c503.gap_mean_days == 20.0
    assert c503.gap_median_days == 20.0
    assert c503.gap_std_days == 10.0
    assert c503.gap_min_days == 10.0
    assert c503.gap_max_days == 30.0
    assert c503.prior_merch_cancel_invoices == 1
    assert c503.prior_merch_cancel_value == Decimal("20.00")
    assert c503.prior_cancel_to_spend_ratio == Decimal("0.200000")
    assert c503.prior_primary_country == "France"
    assert c503.is_uk_primary_as_of is False


def test_repeatability_cli_and_read_only_db_preservation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Running pipeline twice on file-backed DB is identical and preserves all tables read-only."""
    db_path = tmp_path / "phase6_test.duckdb"
    rows = [
        _row(
            "Year 2009-2010",
            2,
            "560001",
            "85123A",
            "LANTERN",
            1,
            datetime(2009, 12, 1, 9, 0),
            "10.00",
            601,
        ),
        _row(
            "Year 2010-2011",
            3,
            "560002",
            "85123A",
            "LANTERN",
            2,
            datetime(2011, 2, 1, 10, 0),
            "15.00",
            601,
        ),
        _row(
            "Year 2010-2011",
            4,
            "560003",
            "84879",
            "ORNAMENT",
            1,
            datetime(2011, 12, 9, 12, 50),
            "5.00",
            602,
        ),
    ]
    tables_to_check = [
        INGESTION_RUNS_TABLE,
        RAW_TRANSACTIONS_TABLE,
        CLEANING_RUNS_TABLE,
        ROW_DISPOSITIONS_TABLE,
        STOCK_CODE_TAXONOMY_TABLE,
        OUTLIER_AUDIT_RUNS_TABLE,
        ROW_OUTLIER_FLAGS_TABLE,
        OUTLIER_THRESHOLD_AUDIT_TABLE,
        CROSS_CATEGORY_OFFSET_AUDIT_TABLE,
        CORE_REFRESH_RUNS_TABLE,
        DIM_CUSTOMER_TABLE,
        DIM_DATE_TABLE,
        DIM_PRODUCT_TABLE,
        FACT_INVOICE_LINES_TABLE,
    ]
    with duckdb_connection(db_path) as conn:
        _build_core_from_rows(conn, rows)
        before_fps = {tbl: _fp(conn, tbl) for tbl in tables_to_check}

    res1 = run_phase6_batch1_pipeline(duckdb_path=db_path)
    res2 = run_phase6_batch1_pipeline(duckdb_path=db_path)
    assert res1 == res2

    with duckdb_connection(db_path, read_only=True) as conn:
        after_fps = {tbl: _fp(conn, tbl) for tbl in tables_to_check}
    assert before_fps == after_fps

    # Test CLI entrypoint (--json + summary)
    monkeypatch.setattr(
        "backend.pipeline.features.get_settings",
        lambda: SimpleNamespace(duckdb_path=db_path, resolved_duckdb_path=db_path),
    )
    rc_json = main(["--json"])
    assert rc_json == 0
    payload = json.loads(capsys.readouterr().out)
    assert len(payload["evaluation_plan"]["snapshots"]) == 4
    assert len(payload["feature_names"]) == len(IMPLEMENTED_FEATURE_NAMES)

    rc_text = main([])
    assert rc_text == 0
    assert "[features] snapshots=4 panel_rows=4" in capsys.readouterr().out
