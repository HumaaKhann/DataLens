"""Phase 4, Batch 1 (Task 4.5): SQL analytical marts builder and reconciliation validator."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import duckdb

from backend.core.config import REPO_ROOT, Settings, get_settings
from backend.core.db import duckdb_connection
from backend.pipeline.cleaning import (
    ROW_DISPOSITIONS_TABLE,
    CleaningError,
    CleaningInvariantError,
    qualify_table,
)
from backend.pipeline.core import (
    CORE_REFRESH_RUNS_TABLE,
    DIM_CUSTOMER_TABLE,
    DIM_DATE_TABLE,
    DIM_PRODUCT_TABLE,
    FACT_INVOICE_LINES_TABLE,
)
from backend.pipeline.staging import sanitize_error_message

MARTS_SCHEMA = "marts"
MART_REFRESH_RUNS_TABLE = f"{MARTS_SCHEMA}.mart_refresh_runs"
MART_COMMERCIAL_DAILY_TABLE = f"{MARTS_SCHEMA}.mart_commercial_daily"
MART_COMMERCIAL_MONTHLY_TABLE = f"{MARTS_SCHEMA}.mart_commercial_monthly"
MART_CUSTOMER_LIFETIME_KPIS_TABLE = f"{MARTS_SCHEMA}.mart_customer_lifetime_kpis"
MART_COHORT_RETENTION_MONTHLY_TABLE = f"{MARTS_SCHEMA}.mart_cohort_retention_monthly"
MART_EXECUTIVE_KPI_SUMMARY_TABLE = f"{MARTS_SCHEMA}.mart_executive_kpi_summary"

SQL_MARTS_DIR = REPO_ROOT / "sql" / "marts"
BATCH1_SQL_FILES: tuple[str, ...] = (
    "01_mart_commercial_daily.sql",
    "02_mart_commercial_monthly.sql",
    "03_mart_customer_lifetime_kpis.sql",
    "04_mart_cohort_retention_monthly.sql",
    "05_mart_executive_kpi_summary.sql",
)


class MissingCoreSnapshotError(CleaningError):
    """Raised when required Phase 3 core warehouse snapshots are missing or invalid."""

    category = "missing_core_snapshot"


@dataclass(frozen=True)
class Batch1MartsResult:
    """Summary returned after a committed Phase 4 Batch 1 SQL marts refresh."""

    mart_refresh_run_id: str
    source_core_refresh_run_id: str
    source_cleaning_run_id: str
    source_outlier_audit_run_id: str
    source_ingestion_run_id: str
    source_sha256: str
    daily_rows: int
    monthly_rows: int
    customer_rows: int
    cohort_rows: int
    summary_rows: int
    gross_merchandise_sales: Decimal
    merchandise_cancellation_value: Decimal
    net_merchandise_revenue: Decimal
    identified_gross_merchandise_sales: Decimal
    commercial_order_count: int
    qualifying_order_count: int
    qualifying_customer_count: int
    repeat_qualifying_customers: int
    trailing_90d_active_customers_at_cutoff: int


def initialize_marts_schema(conn: duckdb.DuckDBPyConnection) -> None:
    """Idempotently create marts schema and refresh audit log without mutating data marts."""
    runs_tbl = qualify_table(conn, MART_REFRESH_RUNS_TABLE)
    marts_schema_ident = runs_tbl.rsplit(".", 1)[0]
    conn.execute(f"CREATE SCHEMA IF NOT EXISTS {marts_schema_ident}")
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {runs_tbl} (
            mart_refresh_run_id VARCHAR PRIMARY KEY,
            source_core_refresh_run_id VARCHAR NOT NULL,
            source_cleaning_run_id VARCHAR NOT NULL,
            source_outlier_audit_run_id VARCHAR NOT NULL,
            source_ingestion_run_id VARCHAR NOT NULL,
            source_sha256 VARCHAR NOT NULL,
            started_at_utc TIMESTAMP NOT NULL,
            completed_at_utc TIMESTAMP,
            status VARCHAR NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
            pipeline_stage VARCHAR NOT NULL,
            daily_rows BIGINT NOT NULL DEFAULT 0,
            monthly_rows BIGINT NOT NULL DEFAULT 0,
            customer_rows BIGINT NOT NULL DEFAULT 0,
            cohort_rows BIGINT NOT NULL DEFAULT 0,
            summary_rows BIGINT NOT NULL DEFAULT 0,
            error_category VARCHAR,
            error_message VARCHAR
        )
        """
    )


def _fetch_validated_core_snapshot(
    conn: duckdb.DuckDBPyConnection,
) -> tuple[str, str, str, str, str]:
    """Validate committed core warehouse snapshots before building Batch 1 SQL marts."""
    core_runs_tbl = qualify_table(conn, CORE_REFRESH_RUNS_TABLE)
    fact_tbl = qualify_table(conn, FACT_INVOICE_LINES_TABLE)
    cust_tbl = qualify_table(conn, DIM_CUSTOMER_TABLE)
    prod_tbl = qualify_table(conn, DIM_PRODUCT_TABLE)
    date_tbl = qualify_table(conn, DIM_DATE_TABLE)
    disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)

    try:
        fact_stats = conn.execute(
            f"""
            SELECT
                COUNT(*),
                COUNT(DISTINCT core_refresh_run_id),
                MAX(core_refresh_run_id)
            FROM {fact_tbl}
            """
        ).fetchone()
        dim_counts = conn.execute(
            f"""
            SELECT
                (SELECT COUNT(*) FROM {cust_tbl}),
                (SELECT COUNT(*) FROM {prod_tbl}),
                (SELECT COUNT(*) FROM {date_tbl}),
                (SELECT COUNT(*) FROM {disp_tbl} WHERE is_core_fact_eligible)
            """
        ).fetchone()
    except duckdb.Error as exc:
        raise MissingCoreSnapshotError(
            f"Required Phase 3 core/cleaning tables are unavailable: {exc}"
        ) from exc

    assert fact_stats is not None and dim_counts is not None
    fact_cnt = int(fact_stats[0])
    distinct_core_runs = int(fact_stats[1])
    sole_core_run_id = fact_stats[2]
    _cust_cnt, _prod_cnt, _date_cnt, elig_cnt = (int(v) for v in dim_counts)

    if fact_cnt == 0 or fact_cnt != elig_cnt:
        raise MissingCoreSnapshotError(
            f"core.fact_invoice_lines ({fact_cnt}) is empty or stale against "
            f"cleaning.row_dispositions ({elig_cnt}); run Phase 3 core refresh first."
        )
    if distinct_core_runs != 1 or sole_core_run_id is None:
        raise MissingCoreSnapshotError(
            f"Expected 1 core_refresh_run_id in core.fact_invoice_lines, got {distinct_core_runs}."
        )

    core_run_id = str(sole_core_run_id)
    run_row = conn.execute(
        f"""
        SELECT
            source_cleaning_run_id,
            source_outlier_audit_run_id,
            source_ingestion_run_id,
            source_sha256,
            status,
            fact_invoice_lines_rows
        FROM {core_runs_tbl}
        WHERE core_refresh_run_id = ?
        """,
        [core_run_id],
    ).fetchone()
    if run_row is None or str(run_row[4]) != "succeeded":
        raise MissingCoreSnapshotError(
            f"Core refresh run {core_run_id!r} is missing or did not succeed."
        )
    if int(run_row[5]) != fact_cnt:
        raise MissingCoreSnapshotError(
            f"Core refresh run {core_run_id!r} row count ({run_row[5]}) != fact ({fact_cnt})."
        )
    if run_row[1] is None:
        raise MissingCoreSnapshotError(
            f"Core refresh run {core_run_id!r} lacks source_outlier_audit_run_id provenance."
        )

    return (
        core_run_id,
        str(run_row[0]),
        str(run_row[1]),
        str(run_row[2]),
        str(run_row[3]),
    )


def _record_mart_refresh_start(
    conn: duckdb.DuckDBPyConnection,
    *,
    mart_refresh_run_id: str,
    source_core_refresh_run_id: str,
    source_cleaning_run_id: str,
    source_outlier_audit_run_id: str,
    source_ingestion_run_id: str,
    source_sha256: str,
    started_at_utc: datetime,
) -> None:
    runs_tbl = qualify_table(conn, MART_REFRESH_RUNS_TABLE)
    conn.execute(
        f"""
        INSERT INTO {runs_tbl} (
            mart_refresh_run_id,
            source_core_refresh_run_id,
            source_cleaning_run_id,
            source_outlier_audit_run_id,
            source_ingestion_run_id,
            source_sha256,
            started_at_utc,
            status,
            pipeline_stage
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, 'running', 'phase4_batch1_marts')
        """,
        [
            mart_refresh_run_id,
            source_core_refresh_run_id,
            source_cleaning_run_id,
            source_outlier_audit_run_id,
            source_ingestion_run_id,
            source_sha256,
            started_at_utc,
        ],
    )


def _finalize_mart_refresh_run(
    conn: duckdb.DuckDBPyConnection,
    *,
    mart_refresh_run_id: str,
    completed_at_utc: datetime,
    status: str,
    daily_rows: int = 0,
    monthly_rows: int = 0,
    customer_rows: int = 0,
    cohort_rows: int = 0,
    summary_rows: int = 0,
    error_category: str | None = None,
    error_message: str | None = None,
) -> None:
    runs_tbl = qualify_table(conn, MART_REFRESH_RUNS_TABLE)
    safe_err = sanitize_error_message(error_message) if error_message else None
    conn.execute(
        f"""
        UPDATE {runs_tbl}
        SET
            completed_at_utc = ?,
            status = ?,
            daily_rows = ?,
            monthly_rows = ?,
            customer_rows = ?,
            cohort_rows = ?,
            summary_rows = ?,
            error_category = ?,
            error_message = ?
        WHERE mart_refresh_run_id = ?
        """,
        [
            completed_at_utc,
            status,
            daily_rows,
            monthly_rows,
            customer_rows,
            cohort_rows,
            summary_rows,
            error_category,
            safe_err,
            mart_refresh_run_id,
        ],
    )


def load_batch1_sql_statements(sql_dir: Path | None = None) -> list[tuple[str, str]]:
    """Read version-controlled Task 4.5 SQL scripts in deterministic build order."""
    root = sql_dir or SQL_MARTS_DIR
    loaded: list[tuple[str, str]] = []
    for filename in BATCH1_SQL_FILES:
        path = root / filename
        if not path.exists():
            raise CleaningInvariantError(f"Missing version-controlled SQL mart script: {path}")
        sql_text = path.read_text(encoding="utf-8")
        # Strip standalone CREATE SCHEMA IF NOT EXISTS so DDL stays clean inside active TX.
        statements = [
            stmt.strip()
            for stmt in sql_text.split(";")
            if stmt.strip() and not stmt.strip().upper().startswith("CREATE SCHEMA")
        ]
        loaded.append((filename, ";\n".join(statements)))
    return loaded


def validate_batch1_marts_on_connection(
    conn: duckdb.DuckDBPyConnection,
) -> dict[str, object]:
    """Assert mathematical conservation and zero join fan-out across all 5 Batch 1 marts."""
    daily_tbl = qualify_table(conn, MART_COMMERCIAL_DAILY_TABLE)
    monthly_tbl = qualify_table(conn, MART_COMMERCIAL_MONTHLY_TABLE)
    cust_tbl = qualify_table(conn, MART_CUSTOMER_LIFETIME_KPIS_TABLE)
    cohort_tbl = qualify_table(conn, MART_COHORT_RETENTION_MONTHLY_TABLE)
    summary_tbl = qualify_table(conn, MART_EXECUTIVE_KPI_SUMMARY_TABLE)
    dim_date_tbl = qualify_table(conn, DIM_DATE_TABLE)
    dim_cust_tbl = qualify_table(conn, DIM_CUSTOMER_TABLE)

    counts = conn.execute(
        f"""
        SELECT
            (SELECT COUNT(*) FROM {daily_tbl}),
            (SELECT COUNT(*) FROM {monthly_tbl}),
            (SELECT COUNT(*) FROM {cust_tbl}),
            (SELECT COUNT(*) FROM {cohort_tbl}),
            (SELECT COUNT(*) FROM {summary_tbl}),
            (SELECT COUNT(*) FROM {dim_date_tbl}),
            (SELECT COUNT(*) FROM {dim_cust_tbl})
        """
    ).fetchone()
    assert counts is not None
    daily_cnt, monthly_cnt, cust_cnt, cohort_cnt, summary_cnt, dim_date_cnt, dim_cust_cnt = (
        int(v) for v in counts
    )

    if daily_cnt != dim_date_cnt:
        raise CleaningInvariantError(
            f"mart_commercial_daily rows ({daily_cnt}) != core.dim_date ({dim_date_cnt})."
        )
    if cust_cnt != dim_cust_cnt:
        raise CleaningInvariantError(
            f"mart_customer_lifetime_kpis rows ({cust_cnt}) != core.dim_customer ({dim_cust_cnt})."
        )
    if summary_cnt != 1:
        raise CleaningInvariantError(
            f"mart_executive_kpi_summary expected 1 row, got {summary_cnt}."
        )

    exec_row = conn.execute(
        f"""
        SELECT
            gross_merchandise_sales,
            merchandise_cancellation_value,
            net_merchandise_revenue,
            identified_gross_merchandise_sales,
            identified_merchandise_cancellation_value,
            identified_net_merchandise_revenue,
            unidentified_gross_merchandise_sales,
            operational_charge_value,
            operational_cancellation_value,
            positive_cancel_exception_value,
            excluded_bad_debt_value,
            excluded_test_value,
            total_fact_line_value,
            commercial_order_count,
            qualifying_order_count,
            qualifying_customer_count,
            repeat_qualifying_customers,
            trailing_90d_active_customers_at_cutoff
        FROM {summary_tbl}
        """
    ).fetchone()
    assert exec_row is not None
    (
        gross,
        cancel_val,
        net_rev,
        ident_gross,
        ident_cancel_val,
        ident_net_rev,
        unident_gross,
        oper_val,
        oper_cancel,
        pos_exc,
        bad_debt_val,
        test_val,
        total_fact_val,
        comm_orders,
        qual_orders,
        qual_custs,
        repeat_custs,
        t90_custs,
    ) = (
        Decimal(str(exec_row[0])),
        Decimal(str(exec_row[1])),
        Decimal(str(exec_row[2])),
        Decimal(str(exec_row[3])),
        Decimal(str(exec_row[4])),
        Decimal(str(exec_row[5])),
        Decimal(str(exec_row[6])),
        Decimal(str(exec_row[7])),
        Decimal(str(exec_row[8])),
        Decimal(str(exec_row[9])),
        Decimal(str(exec_row[10])),
        Decimal(str(exec_row[11])),
        Decimal(str(exec_row[12])),
        int(exec_row[13]),
        int(exec_row[14]),
        int(exec_row[15]),
        int(exec_row[16]),
        int(exec_row[17]),
    )

    if gross != ident_gross + unident_gross:
        raise CleaningInvariantError(
            f"Lens 1 gross ({gross}) != identified ({ident_gross}) + "
            f"unidentified ({unident_gross})."
        )
    if net_rev != gross - cancel_val:
        raise CleaningInvariantError(
            f"net_merchandise_revenue ({net_rev}) != gross ({gross}) - cancel ({cancel_val})."
        )
    if ident_net_rev != ident_gross - ident_cancel_val:
        raise CleaningInvariantError(
            f"identified_net_merchandise_revenue ({ident_net_rev}) != "
            f"identified gross ({ident_gross}) - identified cancel ({ident_cancel_val})."
        )
    reconciled_total = (
        net_rev + oper_val - oper_cancel + pos_exc + bad_debt_val + test_val
    ).quantize(Decimal("0.0001"))
    if reconciled_total != total_fact_val:
        raise CleaningInvariantError(
            f"Summary bridge ({reconciled_total}) != total_fact_line_value ({total_fact_val})."
        )

    daily_sums = conn.execute(
        f"""
        SELECT
            CAST(COALESCE(SUM(gross_merchandise_sales), 0) AS DECIMAL(18, 4)),
            CAST(COALESCE(SUM(net_merchandise_revenue), 0) AS DECIMAL(18, 4)),
            COALESCE(SUM(commercial_order_count), 0),
            COALESCE(SUM(qualifying_order_count), 0)
        FROM {daily_tbl}
        """
    ).fetchone()
    monthly_sums = conn.execute(
        f"""
        SELECT
            CAST(COALESCE(SUM(gross_merchandise_sales), 0) AS DECIMAL(18, 4)),
            CAST(COALESCE(SUM(net_merchandise_revenue), 0) AS DECIMAL(18, 4)),
            COALESCE(SUM(commercial_order_count), 0),
            COALESCE(SUM(qualifying_order_count), 0),
            COALESCE(SUM(new_qualifying_customers), 0),
            COUNT(*) FILTER (
                WHERE active_qualifying_customers
                      != new_qualifying_customers + returning_qualifying_customers
            )
        FROM {monthly_tbl}
        """
    ).fetchone()
    cust_sums = conn.execute(
        f"""
        SELECT
            CAST(COALESCE(SUM(qualifying_paid_spend), 0) AS DECIMAL(18, 4)),
            COALESCE(SUM(qualifying_paid_invoice_count), 0),
            COUNT(*) FILTER (WHERE is_lens2_qualifying_customer),
            COUNT(*) FILTER (WHERE is_lens2_qualifying_customer AND is_repeat_customer_invoice),
            COUNT(*) FILTER (WHERE is_active_trailing_90d_at_cutoff),
            CAST(COALESCE(SUM(merchandise_cancellation_value), 0) AS DECIMAL(18, 4)),
            CAST(COALESCE(SUM(identified_net_merchandise_revenue), 0) AS DECIMAL(18, 4))
        FROM {cust_tbl}
        """
    ).fetchone()
    cohort_sums = conn.execute(
        f"""
        WITH observed_months AS (
            SELECT DISTINCT CAST(DATE_TRUNC('month', calendar_date) AS DATE) AS period_month
            FROM {dim_date_tbl}
        ),
        cohort_spans AS (
            SELECT
                cohort_month,
                COUNT(*) AS row_cnt,
                COUNT(DISTINCT period_index) AS distinct_idx_cnt,
                MIN(period_index) AS min_idx,
                MAX(period_index) AS max_idx,
                COUNT(*) FILTER (WHERE period_index = 0) AS m0_cnt,
                (
                    SELECT COUNT(*)
                    FROM observed_months AS om
                    WHERE om.period_month >= c.cohort_month
                ) AS expected_cnt
            FROM {cohort_tbl} AS c
            GROUP BY cohort_month
        )
        SELECT
            COALESCE(SUM(cohort_size) FILTER (WHERE period_index = 0), 0),
            COALESCE(SUM(retained_customers) FILTER (WHERE period_index = 0), 0),
            CAST(
                COALESCE(SUM(cohort_period_gross_merch_revenue), 0) AS DECIMAL(18, 4)
            ),
            COALESCE(SUM(cohort_period_orders), 0),
            COUNT(*) FILTER (
                WHERE period_index = 0
                  AND (
                      retained_customers != cohort_size
                      OR cohort_retention_rate != CAST(1 AS DECIMAL(18, 6))
                  )
            ),
            (
                SELECT COALESCE(
                    COUNT(*) FILTER (
                        WHERE m0_cnt != 1
                           OR min_idx != 0
                           OR max_idx != row_cnt - 1
                           OR distinct_idx_cnt != row_cnt
                           OR row_cnt != expected_cnt
                    ),
                    0
                )
                FROM cohort_spans
            ),
            COALESCE((SELECT COUNT(*) FROM cohort_spans), 0)
        FROM {cohort_tbl}
        """
    ).fetchone()

    assert (
        daily_sums is not None
        and monthly_sums is not None
        and cust_sums is not None
        and cohort_sums is not None
    )

    if (
        Decimal(str(daily_sums[0])) != gross
        or Decimal(str(daily_sums[1])) != net_rev
        or int(daily_sums[2]) != comm_orders
        or int(daily_sums[3]) != qual_orders
    ):
        raise CleaningInvariantError("mart_commercial_daily sums diverge from executive summary.")
    if (
        Decimal(str(monthly_sums[0])) != gross
        or Decimal(str(monthly_sums[1])) != net_rev
        or int(monthly_sums[2]) != comm_orders
        or int(monthly_sums[3]) != qual_orders
        or int(monthly_sums[4]) != qual_custs
        or int(monthly_sums[5]) != 0
    ):
        raise CleaningInvariantError("mart_commercial_monthly sums or active partition failed.")
    if (
        Decimal(str(cust_sums[0])) != ident_gross
        or int(cust_sums[1]) != qual_orders
        or int(cust_sums[2]) != qual_custs
        or int(cust_sums[3]) != repeat_custs
        or int(cust_sums[4]) != t90_custs
        or Decimal(str(cust_sums[5])) != ident_cancel_val
        or Decimal(str(cust_sums[6])) != ident_net_rev
    ):
        raise CleaningInvariantError("mart_customer_lifetime_kpis totals diverge from summary.")
    if (
        int(cohort_sums[0]) != qual_custs
        or int(cohort_sums[1]) != qual_custs
        or Decimal(str(cohort_sums[2])) != ident_gross
        or int(cohort_sums[3]) != qual_orders
        or int(cohort_sums[4]) != 0
        or int(cohort_sums[5]) != 0
        or (qual_custs > 0 and int(cohort_sums[6]) == 0)
    ):
        raise CleaningInvariantError(
            "mart_cohort_retention_monthly invariants or dense grid check failed."
        )

    return {
        "daily_rows": daily_cnt,
        "monthly_rows": monthly_cnt,
        "customer_rows": cust_cnt,
        "cohort_rows": cohort_cnt,
        "summary_rows": summary_cnt,
        "gross_merchandise_sales": gross,
        "merchandise_cancellation_value": cancel_val,
        "net_merchandise_revenue": net_rev,
        "identified_gross_merchandise_sales": ident_gross,
        "commercial_order_count": comm_orders,
        "qualifying_order_count": qual_orders,
        "qualifying_customer_count": qual_custs,
        "repeat_qualifying_customers": repeat_custs,
        "trailing_90d_active_customers_at_cutoff": t90_custs,
    }


def refresh_batch1_marts_on_connection(
    conn: duckdb.DuckDBPyConnection,
    *,
    sql_dir: Path | None = None,
    _test_hook_after_build: object | None = None,
) -> Batch1MartsResult:
    """Atomically execute version-controlled Task 4.5 SQL marts without mutating source layers."""
    initialize_marts_schema(conn)
    (
        core_run_id,
        cleaning_run_id,
        outlier_run_id,
        ingestion_run_id,
        source_sha256,
    ) = _fetch_validated_core_snapshot(conn)

    started_at = datetime.now(tz=UTC).replace(microsecond=0)
    mart_run_id = f"marts_b1_{started_at.strftime('%Y%m%dT%H%M%SZ')}_{uuid4().hex[:8]}"
    started_naive = started_at.replace(tzinfo=None)

    _record_mart_refresh_start(
        conn,
        mart_refresh_run_id=mart_run_id,
        source_core_refresh_run_id=core_run_id,
        source_cleaning_run_id=cleaning_run_id,
        source_outlier_audit_run_id=outlier_run_id,
        source_ingestion_run_id=ingestion_run_id,
        source_sha256=source_sha256,
        started_at_utc=started_naive,
    )

    in_tx = False
    try:
        sql_scripts = load_batch1_sql_statements(sql_dir)
        conn.begin()
        in_tx = True

        for _filename, sql_body in sql_scripts:
            conn.execute(sql_body)

        metrics = validate_batch1_marts_on_connection(conn)

        if callable(_test_hook_after_build):
            _test_hook_after_build(conn)

        completed_naive = datetime.now(tz=UTC).replace(microsecond=0, tzinfo=None)
        _finalize_mart_refresh_run(
            conn,
            mart_refresh_run_id=mart_run_id,
            completed_at_utc=completed_naive,
            status="succeeded",
            daily_rows=int(metrics["daily_rows"]),
            monthly_rows=int(metrics["monthly_rows"]),
            customer_rows=int(metrics["customer_rows"]),
            cohort_rows=int(metrics["cohort_rows"]),
            summary_rows=int(metrics["summary_rows"]),
        )
        conn.commit()
        in_tx = False
    except Exception as exc:
        if in_tx:
            try:
                conn.rollback()
            except duckdb.Error:
                pass
        category = (
            exc.category
            if isinstance(exc, CleaningError)
            else ("database_error" if isinstance(exc, duckdb.Error) else "unexpected_error")
        )
        completed_naive = datetime.now(tz=UTC).replace(microsecond=0, tzinfo=None)
        _finalize_mart_refresh_run(
            conn,
            mart_refresh_run_id=mart_run_id,
            completed_at_utc=completed_naive,
            status="failed",
            error_category=category,
            error_message=str(exc),
        )
        raise

    return Batch1MartsResult(
        mart_refresh_run_id=mart_run_id,
        source_core_refresh_run_id=core_run_id,
        source_cleaning_run_id=cleaning_run_id,
        source_outlier_audit_run_id=outlier_run_id,
        source_ingestion_run_id=ingestion_run_id,
        source_sha256=source_sha256,
        daily_rows=int(metrics["daily_rows"]),
        monthly_rows=int(metrics["monthly_rows"]),
        customer_rows=int(metrics["customer_rows"]),
        cohort_rows=int(metrics["cohort_rows"]),
        summary_rows=int(metrics["summary_rows"]),
        gross_merchandise_sales=Decimal(str(metrics["gross_merchandise_sales"])),
        merchandise_cancellation_value=Decimal(str(metrics["merchandise_cancellation_value"])),
        net_merchandise_revenue=Decimal(str(metrics["net_merchandise_revenue"])),
        identified_gross_merchandise_sales=Decimal(
            str(metrics["identified_gross_merchandise_sales"])
        ),
        commercial_order_count=int(metrics["commercial_order_count"]),
        qualifying_order_count=int(metrics["qualifying_order_count"]),
        qualifying_customer_count=int(metrics["qualifying_customer_count"]),
        repeat_qualifying_customers=int(metrics["repeat_qualifying_customers"]),
        trailing_90d_active_customers_at_cutoff=int(
            metrics["trailing_90d_active_customers_at_cutoff"]
        ),
    )


def refresh_batch1_marts(
    duckdb_path: Path | str | None = None,
    *,
    settings: Settings | None = None,
) -> Batch1MartsResult:
    """Open configured DuckDB write connection cleanly and execute Phase 4 Batch 1 SQL marts."""
    cfg = settings or get_settings()
    with duckdb_connection(duckdb_path, read_only=False, settings=cfg) as conn:
        return refresh_batch1_marts_on_connection(conn)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.pipeline.marts",
        description="Run Phase 4 Batch 1 SQL analytical marts from committed core warehouse.",
    )
    parser.parse_args(argv)
    res = refresh_batch1_marts()
    print(
        f"[marts] run={res.mart_refresh_run_id} daily={res.daily_rows} "
        f"monthly={res.monthly_rows} customers={res.customer_rows} "
        f"cohorts={res.cohort_rows} gross_merch={res.gross_merchandise_sales} "
        f"net_merch={res.net_merchandise_revenue}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
