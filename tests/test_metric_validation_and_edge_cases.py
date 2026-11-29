"""Phase 4, Batch 2 (Tasks 4.7 & 4.9): Independent validation & metric edge-case tests."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest

from backend.core.db import duckdb_connection
from backend.pipeline.cleaning import (
    CleaningInvariantError,
    run_cleaning_dispositions_on_connection,
)
from backend.pipeline.core import refresh_core_warehouse_on_connection
from backend.pipeline.marts import (
    load_batch1_sql_statements,
    refresh_batch1_marts_on_connection,
)
from backend.pipeline.outliers import run_outlier_and_offset_audit_on_connection
from backend.pipeline.validation import run_independent_mart_validation_on_connection
from backend.pipeline.workbook import StagedSourceRow
from tests.test_core_warehouse import _row, _seed_staging
from tests.test_marts_batch1 import _build_batch1_fixture_rows


def _build_full_pipeline_on_conn(
    conn: duckdb.DuckDBPyConnection,
    rows: list[StagedSourceRow],
    *,
    run_id: str,
) -> None:
    _seed_staging(conn, rows, run_id=run_id)
    run_cleaning_dispositions_on_connection(conn)
    run_outlier_and_offset_audit_on_connection(conn)
    refresh_core_warehouse_on_connection(conn)
    refresh_batch1_marts_on_connection(conn)


def test_independent_validation_passes_on_rich_fixture_and_detects_mismatches() -> None:
    rows = _build_batch1_fixture_rows()
    with duckdb_connection(":memory:") as conn:
        _build_full_pipeline_on_conn(conn, rows, run_id="ingest_indep_01")
        report = run_independent_mart_validation_on_connection(conn)
        assert report.checks_failed == 0
        assert report.checks_total == 36
        assert report.checks_passed == 36
        # Distinct commercial orders (28) < raw distinct invoices (includes C, wo, test, bad debt).
        assert report.commercial_order_count == 28
        assert report.qualifying_order_count == 27
        assert report.unidentified_commercial_order_count == 1
        assert report.raw_distinct_invoices > report.commercial_order_count

        # Verify independent validator actively catches artificial mutations on EVERY mart table!
        mutations = (
            (
                "exec.",
                "UPDATE marts.mart_executive_kpi_summary "
                "SET gross_merchandise_sales = gross_merchandise_sales + 1",
                "UPDATE marts.mart_executive_kpi_summary "
                "SET gross_merchandise_sales = gross_merchandise_sales - 1",
            ),
            (
                "daily.row_by_row_mismatch_count",
                "UPDATE marts.mart_commercial_daily "
                "SET commercial_order_count = commercial_order_count + 1 "
                "WHERE calendar_date = DATE '2010-01-05'",
                "UPDATE marts.mart_commercial_daily "
                "SET commercial_order_count = commercial_order_count - 1 "
                "WHERE calendar_date = DATE '2010-01-05'",
            ),
            (
                "monthly.row_by_row_mismatch_count",
                "UPDATE marts.mart_commercial_monthly "
                "SET returning_qualifying_customers = returning_qualifying_customers + 1 "
                "WHERE year_month = '2010-03'",
                "UPDATE marts.mart_commercial_monthly "
                "SET returning_qualifying_customers = returning_qualifying_customers - 1 "
                "WHERE year_month = '2010-03'",
            ),
            (
                "customer.row_by_row_mismatch_count",
                "UPDATE marts.mart_customer_lifetime_kpis "
                "SET identified_net_merchandise_revenue = identified_net_merchandise_revenue + 1 "
                "WHERE customer_id = 9001",
                "UPDATE marts.mart_customer_lifetime_kpis "
                "SET identified_net_merchandise_revenue = identified_net_merchandise_revenue - 1 "
                "WHERE customer_id = 9001",
            ),
            (
                "cohort.row_by_row_mismatch_count",
                "UPDATE marts.mart_cohort_retention_monthly "
                "SET retained_customers = retained_customers + 1 "
                "WHERE cohort_year_month = '2010-01' AND period_index = 1",
                "UPDATE marts.mart_cohort_retention_monthly "
                "SET retained_customers = retained_customers - 1 "
                "WHERE cohort_year_month = '2010-01' AND period_index = 1",
            ),
        )
        for expected_check, break_sql, restore_sql in mutations:
            conn.execute(break_sql)
            tamper_report = run_independent_mart_validation_on_connection(
                conn, raise_on_mismatch=False
            )
            assert tamper_report.checks_failed >= 1
            assert any(d.check_name.startswith(expected_check) for d in tamper_report.discrepancies)
            with pytest.raises(CleaningInvariantError, match="Independent SQL reconciliation"):
                run_independent_mart_validation_on_connection(conn)
            conn.execute(restore_sql)


def test_no_qualifying_purchases_zero_denominators_and_cancel_only_customers() -> None:
    # Scenario with NO qualifying Lens 2 purchases: operational-only, cancel-only customers,
    # inventory write-offs, bad debt, test records, and zero-price guest rows.
    def s1(
        excel_row: int,
        inv: str,
        sku: str,
        desc: str,
        qty: int,
        dt: datetime,
        price: str,
        cust: int | None,
    ) -> StagedSourceRow:
        return _row("Year 2009-2010", excel_row, inv, sku, desc, qty, dt, price, cust)

    rows = [
        # Operational-only invoice (POST) -> excluded from commercial_order_count & gross merch.
        s1(2, "520001", "POST", "POSTAGE", 1, datetime(2010, 2, 1, 9, 0), "15.0000", 9301),
        # Cancellation-only customer 9301 (no qualifying purchases at all).
        s1(3, "C520002", "85123A", "HEART", -2, datetime(2010, 2, 2, 10, 0), "5.0000", 9301),
        # Unidentified operational-only invoice (AMAZONFEE) & negative cancellation.
        s1(4, "520003", "AMAZONFEE", "AMAZON FEE", 1, datetime(2010, 2, 3, 11, 0), "40.0000", None),
        s1(
            5,
            "C520004",
            "AMAZONFEE",
            "AMAZON FEE",
            -1,
            datetime(2010, 2, 3, 12, 0),
            "40.0000",
            None,
        ),
        # Write-off & zero-price unidentified & TEST001 & bad debt A506401.
        s1(6, "520005", "85123A", "damages", -4, datetime(2010, 2, 4, 9, 0), "0.0000", None),
        s1(7, "520006", "85123A", "HEART", 1, datetime(2010, 2, 4, 10, 0), "0.0000", None),
        s1(
            8,
            "490001",
            "TEST001",
            "This is a test product.",
            1,
            datetime(2010, 2, 4, 11, 0),
            "9.9900",
            9302,
        ),
        s1(9, "A506401", "B", "Adjust bad debt", 1, datetime(2010, 2, 5, 14, 0), "-100.0000", None),
    ]

    with duckdb_connection(":memory:") as conn:
        _build_full_pipeline_on_conn(conn, rows, run_id="ingest_no_qual")
        report = run_independent_mart_validation_on_connection(conn)
        assert report.checks_failed == 0
        assert report.commercial_order_count == 0
        assert report.qualifying_order_count == 0
        assert report.raw_distinct_invoices == 8

        summary = conn.execute(
            """
            SELECT
                gross_merchandise_sales,
                merchandise_cancellation_value,
                net_merchandise_revenue,
                operational_charge_value,
                operational_cancellation_value,
                excluded_bad_debt_value,
                excluded_test_value,
                qualifying_customer_count,
                repeat_qualifying_customers,
                lens1_merchandise_aov,
                lens2_qualifying_aov,
                merchandise_cancellation_rate,
                lifetime_repeat_purchase_rate,
                repeat_order_share,
                unidentified_commercial_line_share
            FROM marts.mart_executive_kpi_summary
            """
        ).fetchone()
        assert summary == (
            Decimal("0.0000"),
            Decimal("10.0000"),
            Decimal("-10.0000"),
            Decimal("55.0000"),
            Decimal("40.0000"),
            Decimal("-100.0000"),
            Decimal("9.9900"),
            0,
            0,
            None,
            None,
            None,
            None,
            None,
            None,
        )

        # Cohort mart cleanly empty when zero qualifying customers exist; both identified customers
        # stay non-qualifying with NULL AOV & active_span_days.
        assert conn.execute(
            "SELECT COUNT(*) FROM marts.mart_cohort_retention_monthly"
        ).fetchone() == (0,)
        custs = {
            r[0]: r[1:]
            for r in conn.execute(
                """
                SELECT customer_id, is_lens2_qualifying_customer, qualifying_paid_spend,
                       merchandise_cancellation_value, identified_net_merchandise_revenue,
                       customer_qualifying_aov, active_span_days,
                       is_repeat_customer_invoice, is_active_trailing_90d_at_cutoff
                FROM marts.mart_customer_lifetime_kpis
                ORDER BY customer_id
                """
            ).fetchall()
        }
        assert custs[9301] == (
            False,
            Decimal("0.0000"),
            Decimal("10.0000"),
            Decimal("-10.0000"),
            None,
            None,
            False,
            False,
        )
        assert custs[9302] == (
            False,
            Decimal("0.0000"),
            Decimal("0.0000"),
            Decimal("0.0000"),
            None,
            None,
            False,
            False,
        )


def test_single_order_customer_decimal_rounding_and_sub_penny_pads_precision(
    tmp_path: Path,
) -> None:
    # Verify single-purchase customer metrics, sub-penny PADS (£0.0010 * 3 = £0.0030) rounding,
    # and clean independent validation on an empty SQL Mart failure / recovery path.
    db_path = tmp_path / "subpenny.duckdb"
    rows = [
        _row(
            "Year 2009-2010",
            2,
            "540001",
            "85123A",
            "HEART HOLDER",
            1,
            datetime(2010, 3, 1, 10, 0),
            "10.0000",
            9401,
        ),
        _row(
            "Year 2009-2010",
            3,
            "540001",
            "PADS",
            "PADS TO MATCH ALL CUSHIONS",
            3,
            datetime(2010, 3, 1, 10, 0),
            "0.0010",
            9401,
        ),
        _row(
            "Year 2009-2010",
            4,
            "540002",
            "85123A",
            "HEART HOLDER",
            1,
            datetime(2010, 3, 2, 10, 0),
            "5.0000",
            None,
        ),
    ]
    with duckdb_connection(db_path, read_only=False) as conn:
        _build_full_pipeline_on_conn(conn, rows, run_id="ingest_subpenny")
        report = run_independent_mart_validation_on_connection(conn)
        assert report.checks_failed == 0

        c9401 = conn.execute(
            """
            SELECT qualifying_paid_invoice_count, qualifying_paid_spend, customer_qualifying_aov,
                   active_span_days, is_repeat_customer_invoice
            FROM marts.mart_customer_lifetime_kpis
            WHERE customer_id = 9401
            """
        ).fetchone()
        assert c9401 == (1, Decimal("10.0030"), Decimal("10.0030"), 0, False)

        exec_row = conn.execute(
            """
            SELECT nominal_price_line_count, single_order_qualifying_customers,
                   lifetime_repeat_purchase_rate, repeat_order_share,
                   unidentified_commercial_value_share
            FROM marts.mart_executive_kpi_summary
            """
        ).fetchone()
        assert exec_row == (
            1,
            1,
            Decimal("0.000000"),
            Decimal("0.000000"),
            Decimal("0.333267"),  # 5.0000 / 15.0030 -> 0.33326668 -> 0.333267
        )


def test_independent_validation_on_empty_marts_schema_returns_zero_discrepancies() -> None:
    from backend.pipeline.cleaning import initialize_cleaning_schema
    from backend.pipeline.core import (
        _create_dimension_tables,
        _create_fact_table,
        initialize_core_schema,
    )

    with duckdb_connection(":memory:") as conn:
        initialize_cleaning_schema(conn)
        initialize_core_schema(conn)
        conn.begin()
        _create_dimension_tables(conn)
        _create_fact_table(conn)
        conn.commit()
        conn.execute("CREATE SCHEMA IF NOT EXISTS marts")
        for _name, sql_body in load_batch1_sql_statements():
            conn.execute(sql_body)

        report = run_independent_mart_validation_on_connection(conn)
        assert report.checks_failed == 0
        assert report.checks_total == 36
        assert report.raw_distinct_invoices == 0
