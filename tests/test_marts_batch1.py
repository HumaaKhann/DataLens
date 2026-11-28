"""Tests for Phase 4, Batch 1 (Tasks 4.1–4.5): KPI definitions and SQL analytical marts."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest

from backend.core.db import duckdb_connection
from backend.pipeline.cleaning import (
    CLEANING_RUNS_TABLE,
    ROW_DISPOSITIONS_TABLE,
    STOCK_CODE_TAXONOMY_TABLE,
    CleaningInvariantError,
    qualify_table,
    run_cleaning_dispositions,
    run_cleaning_dispositions_on_connection,
)
from backend.pipeline.core import (
    CORE_REFRESH_RUNS_TABLE,
    DIM_CUSTOMER_TABLE,
    DIM_DATE_TABLE,
    DIM_PRODUCT_TABLE,
    FACT_INVOICE_LINES_TABLE,
    _create_dimension_tables,
    _create_fact_table,
    initialize_core_schema,
    refresh_core_warehouse,
    refresh_core_warehouse_on_connection,
)
from backend.pipeline.marts import (
    MART_REFRESH_RUNS_TABLE,
    MissingCoreSnapshotError,
    load_batch1_sql_statements,
    refresh_batch1_marts,
    refresh_batch1_marts_on_connection,
    validate_batch1_marts_on_connection,
)
from backend.pipeline.outliers import (
    ROW_OUTLIER_FLAGS_TABLE,
    run_outlier_and_offset_audit,
    run_outlier_and_offset_audit_on_connection,
)
from backend.pipeline.staging import INGESTION_RUNS_TABLE, RAW_TRANSACTIONS_TABLE
from backend.pipeline.workbook import StagedSourceRow
from tests.test_core_warehouse import _row, _seed_staging


def _build_batch1_fixture_rows() -> list[StagedSourceRow]:
    """Synthetic fixture covering all Phase 4 Batch 1 metric and join edge cases."""
    rows: list[StagedSourceRow] = []
    next_s1 = 2
    next_s2 = 2

    def s1(
        invoice: str,
        sku: str,
        desc: str | None,
        qty: int,
        dt: datetime,
        price: str,
        cust: int | None,
        country: str = "United Kingdom",
    ) -> None:
        nonlocal next_s1
        rows.append(
            _row(
                "Year 2009-2010",
                next_s1,
                invoice,
                sku,
                desc,
                qty,
                dt,
                price,
                cust,
                country,
            )
        )
        next_s1 += 1

    def s2(
        invoice: str,
        sku: str,
        desc: str | None,
        qty: int,
        dt: datetime,
        price: str,
        cust: int | None,
        country: str = "United Kingdom",
    ) -> None:
        nonlocal next_s2
        rows.append(
            _row(
                "Year 2010-2011",
                next_s2,
                invoice,
                sku,
                desc,
                qty,
                dt,
                price,
                cust,
                country,
            )
        )
        next_s2 += 1

    # 20 baseline retail rows in 2010-01 so Tukey thresholds run cleanly (>=20 Lens 1 rows).
    for idx in range(20):
        s1(
            f"5001{idx:02d}",
            "85123A",
            "HEART HOLDER",
            2,
            datetime(2010, 1, 1 + (idx % 20), 10, 0) + timedelta(minutes=idx),
            "5.0000",
            9000,
        )

    # Multi-month Cohort A (Customer 9001): 2010-01 mixed merch + POST + zero-price + within-sheet
    # repeat line, followed by same-month 2nd invoice at exact same timestamp (same-min repeat),
    # then skipped 2010-02, returned in 2010-03, plus non-merch operational cancellation C500202.
    s1("500201", "22423", "CAKESTAND", 2, datetime(2010, 1, 5, 11, 0), "10.0000", 9001)
    s1("500201", "22423", "CAKESTAND", 2, datetime(2010, 1, 5, 11, 0), "10.0000", 9001)
    s1("500201", "POST", "POSTAGE", 1, datetime(2010, 1, 5, 11, 0), "15.0000", 9001)
    s1("500201", "22423", "CAKESTAND", 1, datetime(2010, 1, 5, 11, 0), "0.0000", 9001)
    s1("500202", "22423", "CAKESTAND", 1, datetime(2010, 1, 5, 11, 0), "10.0000", 9001)
    s1("C500203", "M", "Manual", -1, datetime(2010, 1, 6, 12, 0), "100.0000", 9001)
    s1("500301", "22423", "CAKESTAND", 3, datetime(2010, 3, 10, 9, 0), "10.0000", 9001)

    # Cohort B (Customer 9002): acquires in 2010-02, nominal PADS line alongside real merch,
    # multi-country non-qualifying ADJUST row (potential fan-out guard), and merch C-cancel in
    # 2010-04 exceeding day's gross sales (tests negative daily net revenue).
    s1("500401", "85123A", "HEART HOLDER", 4, datetime(2010, 2, 10, 14, 0), "5.0000", 9002, "UK")
    s1(
        "500401",
        "PADS",
        "PADS TO MATCH ALL CUSHIONS",
        1,
        datetime(2010, 2, 10, 14, 0),
        "0.0010",
        9002,
        "UK",
    )
    s1(
        "500402",
        "ADJUST",
        "Adjustment by peter",
        1,
        datetime(2010, 2, 12, 9, 0),
        "25.0000",
        9002,
        "EIRE",
    )
    s1("C500403", "85123A", "HEART HOLDER", -10, datetime(2010, 4, 15, 10, 0), "5.0000", 9002)

    # Customer 9003: Cohort A (2010-01) single-day multi-invoice buyer -> repeat_invoice=True,
    # repeat_timestamp=True, repeat_day=False, active at 2010-01 -> outside 90d of 2010-05 cutoff.
    s1("500501", "85123A", "HEART HOLDER", 1, datetime(2010, 1, 15, 9, 0), "20.0000", 9003)
    s1("500502", "85123A", "HEART HOLDER", 1, datetime(2010, 1, 15, 16, 0), "30.0000", 9003)

    # Customer 9004: non-qualifying identified customer (only C-cancel, zero qualifying spend).
    s1("C500601", "85123A", "HEART HOLDER", -1, datetime(2010, 2, 20, 11, 0), "5.0000", 9004)

    # Guest (NULL customer_id) identified vs unidentified Lens 1 separation, writeoff, zero-price,
    # test, bad debt A-rows, and exact 90-day boundary check against final date 2010-05-10 12:30:
    # 89 days before 2010-05-10 is 2010-02-10 (Cust 9002 is ON boundary -> active in trailing 90d!).
    # Final partial day 2010-05-10 ends at 12:30 (partial day & partial month 2010-05).
    s1("500701", "85123A", "HEART HOLDER", 10, datetime(2010, 3, 20, 15, 0), "5.0000", None)
    s1("500702", "85123A", "No Stock", -5, datetime(2010, 3, 21, 10, 0), "0.0000", None)
    s1(
        "490001",
        "TEST001",
        "This is a test product.",
        1,
        datetime(2010, 3, 22, 10, 0),
        "12.0000",
        9001,
    )
    s1("A506401", "B", "Adjust bad debt", 1, datetime(2010, 4, 29, 13, 36), "-500.0000", None)
    s1("500801", "85123A", "HEART HOLDER", 2, datetime(2010, 5, 10, 12, 30), "5.0000", 9005)

    # Exact cross-sheet overlap duplicate inside [2010-12-01, 2010-12-10) -> must count ONCE only!
    # Wait: keep synthetic dates <= 2010-05-10 for 90d boundary clarity and skip overlap duplicates
    # or test overlap duplicate inside [2010-12-01, 2010-12-10) in its own test. Let's add overlap
    # on 2010-12-01 here? Adding Dec makes cutoff 2010-12-01; instead test overlap explicitly too!
    _ = s2
    return rows


def test_empty_core_tables_sql_and_fail_closed_marts_refresh() -> None:
    with duckdb_connection(":memory:") as conn:
        # 1. Orchestrated refresh fails closed when core warehouse does not exist or is empty.
        with pytest.raises(MissingCoreSnapshotError):
            refresh_batch1_marts_on_connection(conn)

        initialize_core_schema(conn)
        conn.begin()
        _create_dimension_tables(conn)
        _create_fact_table(conn)
        conn.commit()

        with pytest.raises(MissingCoreSnapshotError):
            refresh_batch1_marts_on_connection(conn)

        # 2. Executing version-controlled SQL scripts directly on empty core tables handles 0 rows
        # and zero denominators safely without division errors or phantom records.
        for _filename, sql_body in load_batch1_sql_statements():
            conn.execute("CREATE SCHEMA IF NOT EXISTS marts")
            conn.execute(sql_body)

        assert conn.execute("SELECT COUNT(*) FROM marts.mart_commercial_daily").fetchone() == (0,)
        assert conn.execute("SELECT COUNT(*) FROM marts.mart_commercial_monthly").fetchone() == (0,)
        assert conn.execute(
            "SELECT COUNT(*) FROM marts.mart_customer_lifetime_kpis"
        ).fetchone() == (0,)
        assert conn.execute(
            "SELECT COUNT(*) FROM marts.mart_cohort_retention_monthly"
        ).fetchone() == (0,)
        exec_row = conn.execute(
            """
            SELECT
                deduped_fact_lines,
                gross_merchandise_sales,
                net_merchandise_revenue,
                lens1_merchandise_aov,
                lens2_qualifying_aov,
                merchandise_cancellation_rate,
                lifetime_repeat_purchase_rate
            FROM marts.mart_executive_kpi_summary
            """
        ).fetchone()
        assert exec_row == (0, Decimal("0.0000"), Decimal("0.0000"), None, None, None, None)


def test_batch1_marts_metrics_edge_cases_fanout_and_reconciliation(tmp_path: Path) -> None:
    rows = _build_batch1_fixture_rows()
    db_path = tmp_path / "batch1_marts.duckdb"

    with duckdb_connection(db_path, read_only=False) as conn:
        _seed_staging(conn, rows, run_id="ingest_b1")
        run_cleaning_dispositions_on_connection(conn)
        run_outlier_and_offset_audit_on_connection(conn)
        core_res = refresh_core_warehouse_on_connection(conn)

    def _fp(conn: duckdb.DuckDBPyConnection, tbl: str) -> object:
        q = qualify_table(conn, tbl)
        return conn.execute(
            f"SELECT COUNT(*), COALESCE(BIT_XOR(HASH(src)), 0) FROM {q} AS src"
        ).fetchone()

    # Snapshot staging, cleaning, outlier, and core before mart build (non-mutation guarantee).
    with duckdb_connection(db_path, read_only=True) as conn:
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
        ]
        pre_hashes = {t: _fp(conn, t) for t in protected}

    marts_res = refresh_batch1_marts(db_path)
    marts_res2 = refresh_batch1_marts(db_path)
    assert marts_res.mart_refresh_run_id != marts_res2.mart_refresh_run_id
    assert marts_res.source_core_refresh_run_id == core_res.core_refresh_run_id
    assert marts_res.gross_merchandise_sales == Decimal("410.0010")
    assert marts_res.identified_gross_merchandise_sales == Decimal("360.0010")
    assert marts_res.merchandise_cancellation_value == Decimal("55.0000")
    assert marts_res.net_merchandise_revenue == Decimal("355.0010")
    assert marts_res.commercial_order_count == 28
    assert marts_res.qualifying_order_count == 27
    assert marts_res.qualifying_customer_count == 5  # 9000, 9001, 9002, 9003, 9005 (excl. 9004)
    assert marts_res.repeat_qualifying_customers == 3  # 9000, 9001, 9003
    # Cutoff 2010-05-10 -> 89d back = 2010-02-10: active = 9001 (03-10), 9002 (02-10), 9005 (05-10)
    assert marts_res.trailing_90d_active_customers_at_cutoff == 3

    with duckdb_connection(db_path, read_only=True) as conn:
        # 1. Non-mutation check on all protected layers.
        for t, expected_fp in pre_hashes.items():
            assert _fp(conn, t) == expected_fp

        # 2. Daily closures (NULL AOV & 0 revenue) vs negative net revenue day (2010-04-15).
        closure_day = conn.execute(
            """
            SELECT has_transactions, gross_merchandise_sales, lens1_merchandise_aov,
                   merchandise_cancellation_rate
            FROM marts.mart_commercial_daily
            WHERE calendar_date = DATE '2010-05-01'
            """
        ).fetchone()
        assert closure_day == (False, Decimal("0.0000"), None, None)

        neg_day = conn.execute(
            """
            SELECT gross_merchandise_sales, merchandise_cancellation_value, net_merchandise_revenue,
                   merchandise_cancellation_rate, lens1_merchandise_aov
            FROM marts.mart_commercial_daily
            WHERE calendar_date = DATE '2010-04-15'
            """
        ).fetchone()
        assert neg_day == (
            Decimal("0.0000"),
            Decimal("50.0000"),
            Decimal("-50.0000"),
            None,
            None,
        )

        # Partial final day check (2010-05-10 ends at 12:30 < 23:59:59).
        final_day = conn.execute(
            """
            SELECT is_partial_period, gross_merchandise_sales, active_qualifying_customers
            FROM marts.mart_commercial_daily
            WHERE calendar_date = DATE '2010-05-10'
            """
        ).fetchone()
        assert final_day == (True, Decimal("10.0000"), 1)

        # 3. Monthly metrics: Lens 1/2, new/returning, MoM retention, trailing 90d, partial flag.
        monthly = {
            r[0]: r[1:]
            for r in conn.execute(
                """
                SELECT
                    year_month,
                    is_partial_period,
                    commercial_order_count,
                    qualifying_order_count,
                    gross_merchandise_sales,
                    identified_gross_merchandise_sales,
                    operational_charge_value,
                    operational_cancellation_value,
                    excluded_bad_debt_value,
                    excluded_test_value,
                    active_qualifying_customers,
                    new_qualifying_customers,
                    returning_qualifying_customers,
                    in_period_repeat_customers,
                    mom_retained_customers,
                    mom_retention_rate,
                    trailing_90d_active_customers
                FROM marts.mart_commercial_monthly
                ORDER BY period_month
                """
            ).fetchall()
        }
        # 2010-01: Cohort A = 9000, 9001, 9003 (3 new); 2001/9001 mixed order + same-min repeat!
        assert monthly["2010-01"][0] is False
        assert monthly["2010-01"][1] == 24  # 20 (9000) + 2 (9001) + 2 (9003)
        assert monthly["2010-01"][2] == 24
        assert monthly["2010-01"][3] == Decimal("300.0000")
        assert monthly["2010-01"][5] == Decimal("15.0000")  # POST on 500201
        assert monthly["2010-01"][6] == Decimal("100.0000")  # C500203 M cancel
        assert monthly["2010-01"][9:15] == (3, 3, 0, 3, 0, None)
        assert monthly["2010-01"][15] == 3

        # 2010-02: Cust 9002 acquires; ADJUST (£25, EIRE) separated into operational_charge_value.
        assert monthly["2010-02"][1:3] == (1, 1)
        assert monthly["2010-02"][3] == Decimal("20.0010")
        assert monthly["2010-02"][5] == Decimal("25.0000")
        assert monthly["2010-02"][9:16] == (1, 1, 0, 0, 0, Decimal("0.000000"), 4)

        # 2010-03: Cust 9001 returns (+£30), guest 500701 (+£50), TEST001 (+£12 excluded!).
        assert monthly["2010-03"][1:3] == (2, 1)  # 1 unidentified + 1 identified
        assert monthly["2010-03"][3] == Decimal("80.0000")  # 30 + 50 (excl. 12 test)
        assert monthly["2010-03"][4] == Decimal("30.0000")  # Lens 2 only
        assert monthly["2010-03"][8] == Decimal("12.0000")  # excluded_test_value
        assert monthly["2010-03"][9:13] == (1, 0, 1, 0)  # returning = 1 (9001)

        # 2010-04: A506401 bad debt (-500) & C500403 merch cancel (-50) only.
        assert monthly["2010-04"][7] == Decimal("-500.0000")

        # 2010-05: partial final month (ends 2010-05-10) -> is_partial_period=True, trailing 90d=3.
        assert monthly["2010-05"][0] is True
        assert monthly["2010-05"][15] == 3

        # 4. Customer lifetime mart: verify repeat definitions, NULLs on 9004, and anti-fanout.
        custs = {
            r[0]: r[1:]
            for r in conn.execute(
                """
                SELECT
                    customer_id,
                    is_lens2_qualifying_customer,
                    qualifying_paid_invoice_count,
                    qualifying_event_timestamp_count,
                    qualifying_purchase_day_count,
                    qualifying_paid_spend,
                    customer_qualifying_aov,
                    merchandise_cancellation_value,
                    identified_operational_charge_value,
                    is_repeat_customer_invoice,
                    is_repeat_customer_timestamp,
                    is_repeat_customer_day,
                    is_active_trailing_90d_at_cutoff
                FROM marts.mart_customer_lifetime_kpis
                ORDER BY customer_id
                """
            ).fetchall()
        }
        # 9001: 3 qualifying invoices (500201 within-sheet repeat, 500202 same ts, 500301 return).
        assert custs[9001] == (
            True,
            3,
            2,
            2,
            Decimal("80.0000"),
            Decimal("26.6667"),
            Decimal("0.0000"),
            Decimal("15.0000"),
            True,
            True,
            True,
            True,
        )
        # 9002: ADJUST did not fan out qualifying spend; 1 order on 90d boundary -> active=True.
        assert custs[9002] == (
            True,
            1,
            1,
            1,
            Decimal("20.0010"),
            Decimal("20.0010"),
            Decimal("50.0000"),
            Decimal("25.0000"),
            False,
            False,
            False,
            True,
        )
        # 9003: two invoices on the exact same day 2010-01-15 -> invoice=T, ts=T, day=F!
        assert custs[9003] == (
            True,
            2,
            2,
            1,
            Decimal("50.0000"),
            Decimal("25.0000"),
            Decimal("0.0000"),
            Decimal("0.0000"),
            True,
            True,
            False,
            False,
        )
        # 9004: non-qualifying customer -> NULL AOV, 0 spend, cancellation tracked separately.
        assert custs[9004] == (
            False,
            0,
            0,
            0,
            Decimal("0.0000"),
            None,
            Decimal("5.0000"),
            Decimal("0.0000"),
            False,
            False,
            False,
            False,
        )

        # 5. Cohort grid preserves zero-retention cells cleanly (Cohort 2010-01 at month offset 1).
        coh_cell = conn.execute(
            """
            SELECT period_index, cohort_size, retained_customers, cohort_retention_rate
            FROM marts.mart_cohort_retention_monthly
            WHERE cohort_year_month = '2010-01' AND period_year_month = '2010-02'
            """
        ).fetchone()
        assert coh_cell == (1, 3, 0, Decimal("0.000000"))

        coh_ret = conn.execute(
            """
            SELECT period_index, cohort_size, retained_customers, cohort_retention_rate,
                   cohort_period_gross_merch_revenue
            FROM marts.mart_cohort_retention_monthly
            WHERE cohort_year_month = '2010-01' AND period_year_month = '2010-03'
            """
        ).fetchone()
        assert coh_ret == (2, 3, 1, Decimal("0.333333"), Decimal("30.0000"))

        # Summary Lens 1 vs Lens 2 separation, AOV, & customer-level net revenue reconciliation.
        summary = conn.execute(
            """
            SELECT lens1_merchandise_aov, lens2_qualifying_aov,
                   unidentified_commercial_line_share, unidentified_commercial_value_share,
                   identified_merchandise_cancellation_value, identified_net_merchandise_revenue
            FROM marts.mart_executive_kpi_summary
            """
        ).fetchone()
        assert summary == (
            Decimal("14.6429"),  # 410.0010 / 28
            Decimal("13.3334"),  # 360.0010 / 27
            Decimal("0.033333"),  # 1 / 30 commercial lines
            Decimal("0.121951"),  # 50.0000 / 410.0010
            Decimal("55.0000"),
            Decimal("305.0010"),
        )
        cust_net_sums = conn.execute(
            """
            SELECT
                CAST(SUM(merchandise_cancellation_value) AS DECIMAL(18, 4)),
                CAST(SUM(identified_net_merchandise_revenue) AS DECIMAL(18, 4))
            FROM marts.mart_customer_lifetime_kpis
            """
        ).fetchone()
        assert cust_net_sums == (Decimal("55.0000"), Decimal("305.0010"))

    # Validate strict validation catches customer net revenue tamper fail-closed.
    with duckdb_connection(db_path, read_only=False) as conn:
        conn.execute(
            "UPDATE marts.mart_customer_lifetime_kpis "
            "SET identified_net_merchandise_revenue = identified_net_merchandise_revenue + 1 "
            "WHERE customer_id = 9001"
        )
        with pytest.raises(CleaningInvariantError, match="mart_customer_lifetime_kpis"):
            validate_batch1_marts_on_connection(conn)
        conn.execute(
            "UPDATE marts.mart_customer_lifetime_kpis "
            "SET identified_net_merchandise_revenue = identified_net_merchandise_revenue - 1 "
            "WHERE customer_id = 9001"
        )


def test_batch1_marts_overlap_dedup_and_atomic_rollback(tmp_path: Path) -> None:
    # Verify Dec 1-9 cross-sheet overlap rows never double-count in SQL marts & rollback works.
    rows = [
        _row(
            "Year 2009-2010",
            2 + idx,
            f"5368{idx:02d}",
            "85123A",
            "HEART HOLDER",
            2,
            datetime(2010, 12, 1, 9, idx),
            "10.0000",
            9100,
        )
        for idx in range(20)
    ]
    # Sheet 2 exact cross-sheet overlap twin for row 0 inside Dec 1-9.
    rows.extend(
        _row(
            "Year 2010-2011",
            2 + idx,
            f"5368{idx:02d}",
            "85123A",
            "HEART HOLDER",
            2,
            datetime(2010, 12, 1, 9, idx),
            "10.0000",
            9100,
        )
        for idx in range(20)
    )
    rows.append(
        _row(
            "Year 2010-2011",
            22,
            "538999",
            "85123A",
            "HEART HOLDER",
            1,
            datetime(2010, 12, 10, 10, 0),
            "15.0000",
            None,
        )
    )

    db_path = tmp_path / "marts_rollback.duckdb"
    with duckdb_connection(db_path, read_only=False) as conn:
        _seed_staging(conn, rows, run_id="ingest_ov_marts")
    run_cleaning_dispositions(db_path)
    run_outlier_and_offset_audit(db_path)
    refresh_core_warehouse(db_path)

    with duckdb_connection(db_path, read_only=False) as conn:
        ok = refresh_batch1_marts_on_connection(conn)
        assert ok.gross_merchandise_sales == Decimal("415.0000")  # 20 * 20 + 15 (no overlap 2x)
        assert ok.commercial_order_count == 21
        assert ok.qualifying_order_count == 20

        snap_daily = conn.execute(
            "SELECT * FROM marts.mart_commercial_daily ORDER BY calendar_date"
        ).fetchall()
        snap_monthly = conn.execute(
            "SELECT * FROM marts.mart_commercial_monthly ORDER BY period_month"
        ).fetchall()
        snap_customer = conn.execute(
            "SELECT * FROM marts.mart_customer_lifetime_kpis ORDER BY customer_id"
        ).fetchall()
        snap_cohort = conn.execute(
            "SELECT * FROM marts.mart_cohort_retention_monthly ORDER BY cohort_month, period_month"
        ).fetchall()
        snap_exec = conn.execute("SELECT * FROM marts.mart_executive_kpi_summary").fetchall()

        def _boom(_c: duckdb.DuckDBPyConnection) -> None:
            raise RuntimeError("Simulated mart failure secret=token123")

        with pytest.raises(RuntimeError, match="Simulated mart failure"):
            refresh_batch1_marts_on_connection(conn, _test_hook_after_build=_boom)

        assert (
            conn.execute(
                "SELECT * FROM marts.mart_commercial_daily ORDER BY calendar_date"
            ).fetchall()
            == snap_daily
        )
        assert (
            conn.execute(
                "SELECT * FROM marts.mart_commercial_monthly ORDER BY period_month"
            ).fetchall()
            == snap_monthly
        )
        assert (
            conn.execute(
                "SELECT * FROM marts.mart_customer_lifetime_kpis ORDER BY customer_id"
            ).fetchall()
            == snap_customer
        )
        assert (
            conn.execute(
                "SELECT * FROM marts.mart_cohort_retention_monthly "
                "ORDER BY cohort_month, period_month"
            ).fetchall()
            == snap_cohort
        )
        assert (
            conn.execute("SELECT * FROM marts.mart_executive_kpi_summary").fetchall() == snap_exec
        )
        runs = conn.execute(
            f"""
            SELECT status, error_category, error_message
            FROM {qualify_table(conn, MART_REFRESH_RUNS_TABLE)}
            ORDER BY started_at_utc, mart_refresh_run_id
            """
        ).fetchall()
        assert len(runs) == 2
        assert any(
            st == "failed"
            and cat == "unexpected_error"
            and "[REDACTED]" in str(err)
            and "token123" not in str(err)
            for st, cat, err in runs
        )
        assert validate_batch1_marts_on_connection(conn)["summary_rows"] == 1


def test_missing_sql_file_marks_refresh_failed_and_preserves_marts(tmp_path: Path) -> None:
    rows = _build_batch1_fixture_rows()
    db_path = tmp_path / "missing_sql.duckdb"

    with duckdb_connection(db_path, read_only=False) as conn:
        _seed_staging(conn, rows, run_id="ingest_missing_sql")
        run_cleaning_dispositions_on_connection(conn)
        run_outlier_and_offset_audit_on_connection(conn)
        refresh_core_warehouse_on_connection(conn)
        refresh_batch1_marts_on_connection(conn)

        snap_exec = conn.execute("SELECT * FROM marts.mart_executive_kpi_summary").fetchall()
        bad_sql_dir = tmp_path / "incomplete_sql"
        bad_sql_dir.mkdir()
        (bad_sql_dir / "01_mart_commercial_daily.sql").write_text("SELECT 1;", encoding="utf-8")

        with pytest.raises(CleaningInvariantError, match="Missing version-controlled SQL"):
            refresh_batch1_marts_on_connection(conn, sql_dir=bad_sql_dir)

        assert (
            conn.execute("SELECT * FROM marts.mart_executive_kpi_summary").fetchall() == snap_exec
        )
        statuses = conn.execute(
            f"""
            SELECT status, error_category, completed_at_utc IS NOT NULL, error_message
            FROM {qualify_table(conn, MART_REFRESH_RUNS_TABLE)}
            ORDER BY started_at_utc, mart_refresh_run_id
            """
        ).fetchall()
        assert len(statuses) == 2
        assert all(st != "running" for st, _, _, _ in statuses)
        assert any(
            st == "failed"
            and cat == "cleaning_invariant_violation"
            and has_done
            and "02_mart_commercial_monthly.sql" in str(err)
            for st, cat, has_done, err in statuses
        )


def test_mom_retention_consecutive_months_dense_cohorts_and_90d_window(
    tmp_path: Path,
) -> None:
    # Directly verify:
    # 1) Consecutive-month MoM retention joins M-1 -> M cleanly.
    # 2) Dense cohort grid covers consecutive period_index values incl. M0 (1.000000) and 0 cells.
    # 3) Inclusive trailing 90d window [cutoff - 89 days, cutoff] = [2010-01-31, 2010-04-30].
    rows = [
        _row(
            "Year 2009-2010",
            2 + idx,
            f"5100{idx:02d}",
            "85123A",
            "HEART HOLDER",
            2,
            datetime(2010, 1, 5, 9, idx),
            "5.0000",
            9201,
        )
        for idx in range(20)
    ]
    rows.extend(
        [
            # 9202: Jan 30 (90 days before 2010-04-30 -> 1 day BEFORE inclusive 90d lower bound).
            _row(
                "Year 2009-2010",
                22,
                "510101",
                "85123A",
                "HEART HOLDER",
                1,
                datetime(2010, 1, 30, 10, 0),
                "10.0000",
                9202,
            ),
            # 9204: Jan 31 (89 days before 2010-04-30 -> ON exact inclusive lower bound!).
            _row(
                "Year 2009-2010",
                23,
                "510102",
                "85123A",
                "HEART HOLDER",
                1,
                datetime(2010, 1, 31, 10, 0),
                "10.0000",
                9204,
            ),
            # 9201 returns consecutively in 2010-02, skips 2010-03, returns 2010-04-10.
            _row(
                "Year 2009-2010",
                24,
                "510201",
                "85123A",
                "HEART HOLDER",
                1,
                datetime(2010, 2, 5, 11, 0),
                "20.0000",
                9201,
            ),
            # 9203 acquires in 2010-02 and returns consecutively in 2010-03 (same month 2 orders).
            _row(
                "Year 2009-2010",
                25,
                "510202",
                "85123A",
                "HEART HOLDER",
                1,
                datetime(2010, 2, 10, 12, 0),
                "15.0000",
                9203,
            ),
            _row(
                "Year 2009-2010",
                26,
                "510301",
                "85123A",
                "HEART HOLDER",
                1,
                datetime(2010, 3, 10, 12, 0),
                "25.0000",
                9203,
            ),
            _row(
                "Year 2009-2010",
                27,
                "510401",
                "85123A",
                "HEART HOLDER",
                1,
                datetime(2010, 4, 30, 15, 0),
                "30.0000",
                9201,
            ),
        ]
    )

    db_path = tmp_path / "mom_cohort_90d.duckdb"
    with duckdb_connection(db_path, read_only=False) as conn:
        _seed_staging(conn, rows, run_id="ingest_mom")
        run_cleaning_dispositions_on_connection(conn)
        run_outlier_and_offset_audit_on_connection(conn)
        refresh_core_warehouse_on_connection(conn)
        res = refresh_batch1_marts_on_connection(conn)

        assert res.qualifying_customer_count == 4
        # Active in [2010-01-31, 2010-04-30]: 9204 (Jan 31), 9203 (Mar 10), 9201 (Apr 30) = 3.
        # Excluded: 9202 (Jan 30).
        assert res.trailing_90d_active_customers_at_cutoff == 3

        mom = {
            r[0]: r[1:]
            for r in conn.execute(
                """
                SELECT
                    year_month,
                    active_qualifying_customers,
                    mom_retained_customers,
                    mom_retention_rate
                FROM marts.mart_commercial_monthly
                ORDER BY period_month
                """
            ).fetchall()
        }
        assert mom["2010-01"] == (3, 0, None)
        assert mom["2010-02"] == (2, 1, Decimal("0.333333"))  # 9201 retained / 3 Jan buyers
        assert mom["2010-03"] == (1, 1, Decimal("0.500000"))  # 9203 retained / 2 Feb buyers
        assert mom["2010-04"] == (1, 0, Decimal("0.000000"))  # 9201 skipped Mar -> 0 MoM retained

        coh_rows = conn.execute(
            """
            SELECT cohort_year_month, period_index, cohort_size, retained_customers,
                   in_period_repeat_customers, cohort_retention_rate
            FROM marts.mart_cohort_retention_monthly
            ORDER BY cohort_month, period_index
            """
        ).fetchall()
        # Cohort 2010-01 (3 buyers): period_index 0..3 -> retained 3, 1 (9201), 0, 1 (9201).
        # Cohort 2010-02 (1 buyer: 9203): period_index 0..2 -> retained 1, 1, 0.
        assert coh_rows == [
            ("2010-01", 0, 3, 3, 1, Decimal("1.000000")),
            ("2010-01", 1, 3, 1, 0, Decimal("0.333333")),
            ("2010-01", 2, 3, 0, 0, Decimal("0.000000")),
            ("2010-01", 3, 3, 1, 0, Decimal("0.333333")),
            ("2010-02", 0, 1, 1, 0, Decimal("1.000000")),
            ("2010-02", 1, 1, 1, 0, Decimal("1.000000")),
            ("2010-02", 2, 1, 0, 0, Decimal("0.000000")),
        ]

        cust_flags = dict(
            conn.execute(
                "SELECT customer_id, is_active_trailing_90d_at_cutoff "
                "FROM marts.mart_customer_lifetime_kpis"
            ).fetchall()
        )
        assert cust_flags == {9201: True, 9202: False, 9203: True, 9204: True}
