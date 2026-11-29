"""Tests for Phase 5, Batch 1 (Tasks 5.1–5.4): EDA, seasonality, cohorts, & RFM."""

from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import duckdb
import pytest

from backend.core.db import duckdb_connection
from backend.pipeline.analytics import (
    MART_RFM_CUSTOMER_SEGMENTS_TABLE,
    MART_RFM_SEGMENT_SUMMARY_TABLE,
    MissingPhase4MartsError,
    load_phase5_rfm_sql_statements,
    run_phase5_batch1_analytics,
    run_phase5_batch1_analytics_on_connection,
)
from backend.pipeline.cleaning import (
    CLEANING_RUNS_TABLE,
    ROW_DISPOSITIONS_TABLE,
    STOCK_CODE_TAXONOMY_TABLE,
    CleaningInvariantError,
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
from backend.pipeline.marts import (
    MART_COHORT_RETENTION_MONTHLY_TABLE,
    MART_COMMERCIAL_DAILY_TABLE,
    MART_COMMERCIAL_MONTHLY_TABLE,
    MART_CUSTOMER_LIFETIME_KPIS_TABLE,
    MART_EXECUTIVE_KPI_SUMMARY_TABLE,
    MART_REFRESH_RUNS_TABLE,
    refresh_batch1_marts_on_connection,
)
from backend.pipeline.outliers import (
    ROW_OUTLIER_FLAGS_TABLE,
    run_outlier_and_offset_audit_on_connection,
)
from backend.pipeline.staging import INGESTION_RUNS_TABLE, RAW_TRANSACTIONS_TABLE
from tests.test_core_warehouse import _row, _seed_staging
from tests.test_marts_batch1 import _build_batch1_fixture_rows


def _fp(conn: duckdb.DuckDBPyConnection, tbl: str) -> object:
    q = qualify_table(conn, tbl)
    return conn.execute(
        f"SELECT COUNT(*), COALESCE(BIT_XOR(HASH(src)), 0) FROM {q} AS src"
    ).fetchone()


def _as_opt_decimal(value: object) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _q_decimal(value: Decimal, quantum: Decimal) -> Decimal:
    return value.quantize(quantum, rounding=ROUND_HALF_UP)


def _share_decimal(numerator: Decimal, denominator: Decimal) -> Decimal | None:
    if denominator == 0:
        return None
    return _q_decimal(numerator / denominator, Decimal("0.000001"))


def _dec_avg(values: list[Decimal | int], quantum: Decimal) -> Decimal | None:
    if not values:
        return None
    dec_values = [v if isinstance(v, Decimal) else Decimal(v) for v in values]
    return _q_decimal(sum(dec_values, Decimal("0")) / Decimal(len(dec_values)), quantum)


def _dec_median(values: list[Decimal | int], quantum: Decimal) -> Decimal | None:
    if not values:
        return None
    dec_values = [v if isinstance(v, Decimal) else Decimal(v) for v in values]
    med = statistics.median(dec_values)
    med_dec = med if isinstance(med, Decimal) else Decimal(str(med))
    return _q_decimal(med_dec, quantum)


def _assert_rfm_segment_summary_matches_customers(conn: duckdb.DuckDBPyConnection) -> None:
    """Independently compute every segment-summary metric from customer RFM rows and verify."""
    cust_rows = conn.execute(
        f"""
        SELECT
            customer_id,
            rfm_segment,
            recency_days,
            frequency_orders,
            monetary_spend,
            is_active_trailing_90d_at_cutoff
        FROM {MART_RFM_CUSTOMER_SEGMENTS_TABLE}
        ORDER BY customer_id
        """
    ).fetchall()
    assert cust_rows, "Expected non-empty marts.mart_rfm_customer_segments for reconciliation."

    by_segment: dict[str, list[tuple[int, int | None, int | None, Decimal | None, bool | None]]] = (
        defaultdict(list)
    )
    all_orders: list[int] = []
    all_spends: list[Decimal] = []
    for cid, segment, recency, freq, spend, active_90d in cust_rows:
        assert segment is not None, f"Unexpected NULL rfm_segment for customer_id={cid}"
        dec_spend = None if spend is None else Decimal(str(spend))
        by_segment[str(segment)].append(
            (
                int(cid),
                None if recency is None else int(recency),
                None if freq is None else int(freq),
                dec_spend,
                None if active_90d is None else bool(active_90d),
            )
        )
        if freq is not None:
            all_orders.append(int(freq))
        if dec_spend is not None:
            all_spends.append(dec_spend)

    total_customers = len(cust_rows)
    total_orders = sum(all_orders)
    total_spend = _q_decimal(sum(all_spends, Decimal("0")), Decimal("0.0001"))

    summary_rows = conn.execute(
        f"""
        SELECT
            rfm_segment,
            customer_count,
            customer_share,
            total_qualifying_orders,
            order_share,
            total_monetary_spend,
            spend_share,
            min_recency_days,
            avg_recency_days,
            median_recency_days,
            max_recency_days,
            min_frequency_orders,
            avg_frequency_orders,
            median_frequency_orders,
            max_frequency_orders,
            min_monetary_spend,
            avg_monetary_spend,
            median_monetary_spend,
            max_monetary_spend,
            trailing_90d_active_customers,
            single_order_customers
        FROM {MART_RFM_SEGMENT_SUMMARY_TABLE}
        """
    ).fetchall()

    segment_names = [str(r[0]) for r in summary_rows]
    assert len(segment_names) == len(set(segment_names)), (
        f"Duplicate segment rows found in {MART_RFM_SEGMENT_SUMMARY_TABLE}: {segment_names}"
    )
    actual_by_seg = {str(r[0]): r for r in summary_rows}
    assert set(actual_by_seg) == set(by_segment), (
        f"Segment set mismatch: summary={sorted(actual_by_seg)} expected={sorted(by_segment)}"
    )

    sum_customer_counts = 0
    sum_customer_shares = Decimal("0")
    sum_order_counts = 0
    sum_order_shares = Decimal("0")
    sum_segment_spend = Decimal("0")
    sum_spend_shares = Decimal("0")

    for seg, seg_rows in by_segment.items():
        row = actual_by_seg[seg]
        (
            _seg_name,
            act_cust_cnt,
            act_cust_share,
            act_orders,
            act_order_share,
            act_total_spend,
            act_spend_share,
            act_min_r,
            act_avg_r,
            act_med_r,
            act_max_r,
            act_min_f,
            act_avg_f,
            act_med_f,
            act_max_f,
            act_min_m,
            act_avg_m,
            act_med_m,
            act_max_m,
            act_90d,
            act_single,
        ) = row

        recencies = [r[1] for r in seg_rows if r[1] is not None]
        freqs = [r[2] for r in seg_rows if r[2] is not None]
        spends = [r[3] for r in seg_rows if r[3] is not None]

        exp_cust_cnt = len(seg_rows)
        exp_cust_share = _share_decimal(Decimal(exp_cust_cnt), Decimal(total_customers))
        exp_orders = sum(freqs)
        exp_order_share = _share_decimal(Decimal(exp_orders), Decimal(total_orders))
        exp_total_spend = _q_decimal(sum(spends, Decimal("0")), Decimal("0.0001"))
        exp_spend_share = _share_decimal(exp_total_spend, total_spend)

        exp_min_r = min(recencies) if recencies else None
        exp_avg_r = _dec_avg(recencies, Decimal("0.01"))
        exp_med_r = _dec_median(recencies, Decimal("0.01"))
        exp_max_r = max(recencies) if recencies else None

        exp_min_f = min(freqs) if freqs else None
        exp_avg_f = _dec_avg(freqs, Decimal("0.01"))
        exp_med_f = _dec_median(freqs, Decimal("0.01"))
        exp_max_f = max(freqs) if freqs else None

        exp_min_m = _q_decimal(min(spends), Decimal("0.0001")) if spends else None
        exp_avg_m = _dec_avg(spends, Decimal("0.0001"))
        exp_med_m = _dec_median(spends, Decimal("0.0001"))
        exp_max_m = _q_decimal(max(spends), Decimal("0.0001")) if spends else None

        exp_90d = sum(1 for r in seg_rows if r[4] is True)
        exp_single = sum(1 for r in seg_rows if r[2] == 1)

        assert act_cust_cnt == exp_cust_cnt, (
            f"{seg}: customer_count {act_cust_cnt} != {exp_cust_cnt}"
        )
        assert _as_opt_decimal(act_cust_share) == exp_cust_share, (
            f"{seg}: customer_share {act_cust_share} != {exp_cust_share}"
        )
        assert act_orders == exp_orders, (
            f"{seg}: total_qualifying_orders {act_orders} != {exp_orders}"
        )
        assert _as_opt_decimal(act_order_share) == exp_order_share, (
            f"{seg}: order_share {act_order_share} != {exp_order_share}"
        )
        assert Decimal(str(act_total_spend)) == exp_total_spend, (
            f"{seg}: total_monetary_spend {act_total_spend} != {exp_total_spend}"
        )
        assert _as_opt_decimal(act_spend_share) == exp_spend_share, (
            f"{seg}: spend_share {act_spend_share} != {exp_spend_share}"
        )

        assert act_min_r == exp_min_r, f"{seg}: min_recency_days {act_min_r} != {exp_min_r}"
        assert _as_opt_decimal(act_avg_r) == exp_avg_r, (
            f"{seg}: avg_recency_days {act_avg_r} != {exp_avg_r}"
        )
        assert _as_opt_decimal(act_med_r) == exp_med_r, (
            f"{seg}: median_recency_days {act_med_r} != {exp_med_r}"
        )
        assert act_max_r == exp_max_r, f"{seg}: max_recency_days {act_max_r} != {exp_max_r}"

        assert act_min_f == exp_min_f, f"{seg}: min_frequency_orders {act_min_f} != {exp_min_f}"
        assert _as_opt_decimal(act_avg_f) == exp_avg_f, (
            f"{seg}: avg_frequency_orders {act_avg_f} != {exp_avg_f}"
        )
        assert _as_opt_decimal(act_med_f) == exp_med_f, (
            f"{seg}: median_frequency_orders {act_med_f} != {exp_med_f}"
        )
        assert act_max_f == exp_max_f, f"{seg}: max_frequency_orders {act_max_f} != {exp_max_f}"

        assert _as_opt_decimal(act_min_m) == exp_min_m, (
            f"{seg}: min_monetary_spend {act_min_m} != {exp_min_m}"
        )
        assert _as_opt_decimal(act_avg_m) == exp_avg_m, (
            f"{seg}: avg_monetary_spend {act_avg_m} != {exp_avg_m}"
        )
        assert _as_opt_decimal(act_med_m) == exp_med_m, (
            f"{seg}: median_monetary_spend {act_med_m} != {exp_med_m}"
        )
        assert _as_opt_decimal(act_max_m) == exp_max_m, (
            f"{seg}: max_monetary_spend {act_max_m} != {exp_max_m}"
        )

        assert act_90d == exp_90d, f"{seg}: trailing_90d_active_customers {act_90d} != {exp_90d}"
        assert act_single == exp_single, (
            f"{seg}: single_order_customers {act_single} != {exp_single}"
        )

        sum_customer_counts += act_cust_cnt
        if act_cust_share is not None:
            sum_customer_shares += Decimal(str(act_cust_share))
        sum_order_counts += act_orders
        if act_order_share is not None:
            sum_order_shares += Decimal(str(act_order_share))
        sum_segment_spend += Decimal(str(act_total_spend))
        if act_spend_share is not None:
            sum_spend_shares += Decimal(str(act_spend_share))

    share_tol = Decimal("0.000001") * Decimal(len(summary_rows))
    assert sum_customer_counts == total_customers
    assert abs(sum_customer_shares - Decimal("1.000000")) <= share_tol
    assert sum_order_counts == total_orders
    if total_orders > 0:
        assert abs(sum_order_shares - Decimal("1.000000")) <= share_tol
    assert sum_segment_spend == total_spend
    if total_spend > 0:
        assert abs(sum_spend_shares - Decimal("1.000000")) <= share_tol


def test_phase5_fails_closed_without_phase4_marts() -> None:
    with duckdb_connection(":memory:") as conn:
        with pytest.raises(MissingPhase4MartsError):
            run_phase5_batch1_analytics_on_connection(conn)


def test_phase5_empty_and_zero_qualifying_rfm_edges() -> None:
    rows = [
        _row(
            "Year 2009-2010",
            2,
            "520001",
            "POST",
            "POSTAGE",
            1,
            datetime(2010, 2, 1, 9, 0),
            "15.0000",
            9501,
        ),
        _row(
            "Year 2009-2010",
            3,
            "C520002",
            "85123A",
            "HEART",
            -1,
            datetime(2010, 2, 2, 10, 0),
            "5.0000",
            9501,
        ),
    ]
    with duckdb_connection(":memory:") as conn:
        _seed_staging(conn, rows, run_id="ingest_p5_empty_q")
        run_cleaning_dispositions_on_connection(conn)
        run_outlier_and_offset_audit_on_connection(conn)
        refresh_core_warehouse_on_connection(conn)
        refresh_batch1_marts_on_connection(conn)

        rep = run_phase5_batch1_analytics_on_connection(conn)
        assert rep.rfm_customer_count == 0
        assert rep.rfm_total_spend == Decimal("0.0000")
        assert rep.rfm_total_orders == 0
        assert rep.rfm_segments == ()
        assert rep.eda.top1_pct_spend_share is None
        assert rep.cohort_horizons == ()
        assert conn.execute(
            f"SELECT COUNT(*) FROM {MART_RFM_CUSTOMER_SEGMENTS_TABLE}"
        ).fetchone() == (0,)
        assert conn.execute(
            f"SELECT COUNT(*) FROM {MART_RFM_SEGMENT_SUMMARY_TABLE}"
        ).fetchone() == (0,)

        # Also validate direct RFM SQL scripts on empty mart tables.
        conn.execute("DELETE FROM marts.mart_customer_lifetime_kpis")
        for _name, body in load_phase5_rfm_sql_statements():
            conn.execute(body)
        assert conn.execute(
            f"SELECT COUNT(*) FROM {MART_RFM_CUSTOMER_SEGMENTS_TABLE}"
        ).fetchone() == (0,)
        assert conn.execute(
            f"SELECT COUNT(*) FROM {MART_RFM_SEGMENT_SUMMARY_TABLE}"
        ).fetchone() == (0,)


def test_phase5_single_customer_and_rfm_tie_invariance(tmp_path: Path) -> None:
    # 1) Single customer edge case (N = 1).
    single_db = tmp_path / "single.duckdb"
    single_rows = [
        _row(
            "Year 2009-2010",
            2,
            "560001",
            "85123A",
            "HEART HOLDER",
            2,
            datetime(2010, 5, 1, 10, 0),
            "12.5000",
            9601,
        )
    ]
    with duckdb_connection(single_db, read_only=False) as conn:
        _seed_staging(conn, single_rows, run_id="ingest_single")
        run_cleaning_dispositions_on_connection(conn)
        run_outlier_and_offset_audit_on_connection(conn)
        refresh_core_warehouse_on_connection(conn)
        refresh_batch1_marts_on_connection(conn)

    rep_single = run_phase5_batch1_analytics(single_db)
    assert rep_single.rfm_customer_count == 1
    assert rep_single.rfm_total_spend == Decimal("25.0000")
    assert rep_single.rfm_total_orders == 1
    with duckdb_connection(single_db, read_only=True) as conn:
        _assert_rfm_segment_summary_matches_customers(conn)

    # 2) Heavy ties (>50% customers tied at F=1) + multi-year seasonality + partial final month +
    # exact non-mutation guarantee across all Phase 3 and Phase 4 tables.
    rows = _build_batch1_fixture_rows()
    # Add matched Jan 2011 vs Jan 2010 row + 3 tied single-order customers on exact same day.
    next_row = max(r.excel_row for r in rows if r.source_sheet == "Year 2009-2010") + 1
    rows.extend(
        [
            _row(
                "Year 2009-2010",
                next_row,
                "560101",
                "85123A",
                "HEART HOLDER",
                2,
                datetime(2010, 6, 1, 10, 0),
                "50.0000",
                9701,
            ),
            _row(
                "Year 2009-2010",
                next_row + 1,
                "560102",
                "85123A",
                "HEART HOLDER",
                2,
                datetime(2010, 6, 1, 10, 0),
                "50.0000",
                9702,
            ),
            _row(
                "Year 2009-2010",
                next_row + 2,
                "560103",
                "85123A",
                "HEART HOLDER",
                2,
                datetime(2010, 6, 1, 10, 0),
                "50.0000",
                9703,
            ),
        ]
    )

    rich_db = tmp_path / "rich_p5.duckdb"
    with duckdb_connection(rich_db, read_only=False) as conn:
        _seed_staging(conn, rows, run_id="ingest_p5_rich")
        run_cleaning_dispositions_on_connection(conn)
        run_outlier_and_offset_audit_on_connection(conn)
        refresh_core_warehouse_on_connection(conn)
        refresh_batch1_marts_on_connection(conn)

    protected = [
        INGESTION_RUNS_TABLE,
        RAW_TRANSACTIONS_TABLE,
        CLEANING_RUNS_TABLE,
        STOCK_CODE_TAXONOMY_TABLE,
        ROW_DISPOSITIONS_TABLE,
        ROW_OUTLIER_FLAGS_TABLE,
        CORE_REFRESH_RUNS_TABLE,
        DIM_CUSTOMER_TABLE,
        DIM_PRODUCT_TABLE,
        DIM_DATE_TABLE,
        FACT_INVOICE_LINES_TABLE,
        MART_REFRESH_RUNS_TABLE,
        MART_COMMERCIAL_DAILY_TABLE,
        MART_COMMERCIAL_MONTHLY_TABLE,
        MART_CUSTOMER_LIFETIME_KPIS_TABLE,
        MART_COHORT_RETENTION_MONTHLY_TABLE,
        MART_EXECUTIVE_KPI_SUMMARY_TABLE,
    ]
    with duckdb_connection(rich_db, read_only=True) as conn:
        pre_hashes = {t: _fp(conn, t) for t in protected}

    rep = run_phase5_batch1_analytics(rich_db)
    assert rep.rfm_customer_count == 8
    assert rep.rfm_total_spend == Decimal("660.0010")
    assert rep.rfm_total_orders == 30
    assert rep.eda.qualifying_customers == 8
    assert rep.eda.identified_customers == 9  # includes cancel-only 9004
    assert rep.seasonality.full_months_count == 5  # 2010-01..2010-05 (2010-06 is partial)
    assert rep.seasonality.partial_months_count == 1  # 2010-06-01 only -> partial
    assert rep.cohort_horizons[0].period_index == 0
    assert rep.cohort_horizons[0].weighted_retention_all_observed == Decimal("1.000000")

    # Verify tied customers (9701, 9702, 9703) got identical R/F/M scores and segments,
    # non-qualifying 9004 & NULL customers are absent, and Phase 3 + Phase 4 tables stay untouched!
    with duckdb_connection(rich_db, read_only=True) as conn:
        for t, exp_fp in pre_hashes.items():
            assert _fp(conn, t) == exp_fp

        tied = conn.execute(
            f"""
            SELECT DISTINCT r_score, f_score, m_score, rfm_code, rfm_segment, recency_days
            FROM {MART_RFM_CUSTOMER_SEGMENTS_TABLE}
            WHERE customer_id IN (9701, 9702, 9703)
            """
        ).fetchall()
        assert len(tied) == 1
        assert tied[0][5] == 0  # Purchased on cutoff date 2010-06-01 -> recency_days = 0

        excluded = conn.execute(
            f"""
            SELECT COUNT(*) FROM {MART_RFM_CUSTOMER_SEGMENTS_TABLE}
            WHERE customer_id IS NULL OR customer_id = 9004
            """
        ).fetchone()
        assert excluded == (0,)

        # Read-only re-run works cleanly without write lock.
        rep_ro = run_phase5_batch1_analytics_on_connection(conn, persist_rfm_marts=False)
        assert rep_ro.rfm_segments == rep.rfm_segments

        # Independently verify all 21 columns and share/spend reconciliations in the summary mart.
        _assert_rfm_segment_summary_matches_customers(conn)

    # Missing RFM SQL script fails closed without altering previously committed RFM tables.
    with duckdb_connection(rich_db, read_only=False) as conn:
        snap_rfm = conn.execute(
            f"SELECT * FROM {MART_RFM_CUSTOMER_SEGMENTS_TABLE} ORDER BY customer_id"
        ).fetchall()
        bad_dir = tmp_path / "bad_rfm_sql"
        bad_dir.mkdir()
        with pytest.raises(CleaningInvariantError, match="Missing version-controlled RFM SQL"):
            run_phase5_batch1_analytics_on_connection(conn, sql_dir=bad_dir)
        assert (
            conn.execute(
                f"SELECT * FROM {MART_RFM_CUSTOMER_SEGMENTS_TABLE} ORDER BY customer_id"
            ).fetchall()
            == snap_rfm
        )
