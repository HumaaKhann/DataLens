"""Phase 5, Batch 1 (Tasks 5.1–5.4): Reproducible EDA, seasonality, cohorts & RFM."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import duckdb

from backend.core.config import REPO_ROOT, Settings, get_settings
from backend.core.db import duckdb_connection
from backend.pipeline.cleaning import (
    ROW_DISPOSITIONS_TABLE,
    CleaningError,
    CleaningInvariantError,
    qualify_table,
)
from backend.pipeline.core import DIM_PRODUCT_TABLE, FACT_INVOICE_LINES_TABLE
from backend.pipeline.marts import (
    MART_COHORT_RETENTION_MONTHLY_TABLE,
    MART_COMMERCIAL_DAILY_TABLE,
    MART_COMMERCIAL_MONTHLY_TABLE,
    MART_CUSTOMER_LIFETIME_KPIS_TABLE,
    MART_EXECUTIVE_KPI_SUMMARY_TABLE,
    MART_REFRESH_RUNS_TABLE,
)

MARTS_SCHEMA = "marts"
MART_RFM_CUSTOMER_SEGMENTS_TABLE = f"{MARTS_SCHEMA}.mart_rfm_customer_segments"
MART_RFM_SEGMENT_SUMMARY_TABLE = f"{MARTS_SCHEMA}.mart_rfm_segment_summary"

SQL_ANALYTICS_DIR = REPO_ROOT / "sql" / "analytics"
PHASE5_BATCH1_RFM_SQL_FILES: tuple[str, ...] = (
    "01_rfm_customer_segments.sql",
    "02_rfm_segment_summary.sql",
)


class MissingPhase4MartsError(CleaningError):
    """Raised when required Phase 4 Batch 1 analytical marts are missing or stale."""

    category = "missing_phase4_marts"


@dataclass(frozen=True)
class EdaOverview:
    """Task 5.1 non-destructive EDA summary across core, cleaning, and Phase 4 marts."""

    raw_rows: int
    overlap_duplicate_rows: int
    deduped_fact_rows: int
    raw_distinct_invoices: int
    commercial_orders: int
    qualifying_orders: int
    unidentified_commercial_orders: int
    canonical_skus: int
    confirmed_merchandise_skus: int
    distinct_countries: int
    identified_customers: int
    qualifying_customers: int
    unidentified_deduped_rows: int
    min_date: date | None
    max_date: date | None
    max_timestamp: datetime | None
    top1_pct_spend_share: Decimal | None
    top10_pct_spend_share: Decimal | None
    top20_pct_spend_share: Decimal | None
    top_countries: tuple[tuple[str, int, int, Decimal, int], ...]
    top_skus: tuple[tuple[str, str | None, int, Decimal], ...]


@dataclass(frozen=True)
class SeasonalityOverview:
    """Task 5.2 revenue, cancellation & calendar patterns (separating full vs partial slices)."""

    full_months_count: int
    partial_months_count: int
    jan_nov_2010_gms: Decimal
    jan_nov_2011_gms: Decimal
    jan_nov_yoy_gms_change: Decimal
    jan_nov_yoy_gms_pct: Decimal | None
    jan_nov_2010_orders: int
    jan_nov_2011_orders: int
    q4_sep_nov_2010_gms: Decimal
    q4_sep_nov_2011_gms: Decimal
    peak_month: str | None
    peak_month_gms: Decimal | None
    trough_full_month: str | None
    trough_full_month_gms: Decimal | None
    weekday_rows: tuple[tuple[int, str, int, int, Decimal, Decimal | None, int], ...]


@dataclass(frozen=True)
class CohortHorizonSummary:
    """Task 5.3 horizon-level retention rate strictly over non-right-censored cohorts."""

    period_index: int
    cohorts_total_at_horizon: int
    cohorts_full_month_at_horizon: int
    weighted_retention_all_observed: Decimal | None
    weighted_retention_full_months_only: Decimal | None


@dataclass(frozen=True)
class RfmSegmentSummaryRow:
    """Task 5.4 aggregated RFM behavioral segment summary row."""

    rfm_segment: str
    customer_count: int
    customer_share: Decimal | None
    total_qualifying_orders: int
    order_share: Decimal | None
    total_monetary_spend: Decimal
    spend_share: Decimal | None
    median_recency_days: Decimal | None
    median_frequency_orders: Decimal | None
    median_monetary_spend: Decimal | None
    trailing_90d_active_customers: int
    single_order_customers: int


@dataclass(frozen=True)
class Phase5Batch1Report:
    """Consolidated verified output covering Tasks 5.1–5.4."""

    eda: EdaOverview
    seasonality: SeasonalityOverview
    cohort_horizons: tuple[CohortHorizonSummary, ...]
    left_censored_2009_12_size: int
    left_censored_2009_12_spend: Decimal
    rfm_customer_count: int
    rfm_total_spend: Decimal
    rfm_total_orders: int
    rfm_segments: tuple[RfmSegmentSummaryRow, ...]


def _verify_phase4_marts_ready(conn: duckdb.DuckDBPyConnection) -> None:
    runs_tbl = qualify_table(conn, MART_REFRESH_RUNS_TABLE)
    summary_tbl = qualify_table(conn, MART_EXECUTIVE_KPI_SUMMARY_TABLE)
    cust_tbl = qualify_table(conn, MART_CUSTOMER_LIFETIME_KPIS_TABLE)
    cohort_tbl = qualify_table(conn, MART_COHORT_RETENTION_MONTHLY_TABLE)
    monthly_tbl = qualify_table(conn, MART_COMMERCIAL_MONTHLY_TABLE)
    daily_tbl = qualify_table(conn, MART_COMMERCIAL_DAILY_TABLE)

    try:
        latest_run = conn.execute(
            f"""
            SELECT status, summary_rows, customer_rows, daily_rows, monthly_rows
            FROM {runs_tbl}
            ORDER BY started_at_utc DESC, mart_refresh_run_id DESC
            LIMIT 1
            """
        ).fetchone()
        summary_cnt = conn.execute(f"SELECT COUNT(*) FROM {summary_tbl}").fetchone()
        _ = conn.execute(f"SELECT COUNT(*) FROM {cust_tbl}").fetchone()
        _ = conn.execute(f"SELECT COUNT(*) FROM {cohort_tbl}").fetchone()
        _ = conn.execute(f"SELECT COUNT(*) FROM {monthly_tbl}").fetchone()
        _ = conn.execute(f"SELECT COUNT(*) FROM {daily_tbl}").fetchone()
    except duckdb.Error as exc:
        raise MissingPhase4MartsError(
            f"Required Phase 4 analytical marts are unavailable: {exc}"
        ) from exc

    if latest_run is None or str(latest_run[0]) != "succeeded":
        raise MissingPhase4MartsError(
            "No succeeded Phase 4 Batch 1 run found in marts.mart_refresh_runs."
        )
    if summary_cnt is None or int(summary_cnt[0]) != 1:
        raise MissingPhase4MartsError("marts.mart_executive_kpi_summary must contain 1 row.")


def load_phase5_rfm_sql_statements(sql_dir: Path | None = None) -> list[tuple[str, str]]:
    """Read version-controlled Task 5.4 RFM SQL scripts in deterministic order."""
    root = sql_dir or SQL_ANALYTICS_DIR
    loaded: list[tuple[str, str]] = []
    for filename in PHASE5_BATCH1_RFM_SQL_FILES:
        path = root / filename
        if not path.exists():
            raise CleaningInvariantError(f"Missing version-controlled RFM SQL script: {path}")
        sql_text = "\n".join(
            line
            for line in path.read_text(encoding="utf-8").splitlines()
            if not line.lstrip().startswith("--")
        )
        statements = [
            stmt.strip()
            for stmt in sql_text.split(";")
            if stmt.strip() and not stmt.strip().upper().startswith("CREATE SCHEMA")
        ]
        loaded.append((filename, ";\n".join(statements)))
    return loaded


def validate_rfm_marts_on_connection(conn: duckdb.DuckDBPyConnection) -> tuple[int, Decimal, int]:
    """Assert 1:1 customer conservation, zero tie contradictions, and spend parity for RFM."""
    rfm_cust_tbl = qualify_table(conn, MART_RFM_CUSTOMER_SEGMENTS_TABLE)
    rfm_seg_tbl = qualify_table(conn, MART_RFM_SEGMENT_SUMMARY_TABLE)
    summary_tbl = qualify_table(conn, MART_EXECUTIVE_KPI_SUMMARY_TABLE)

    exec_row = conn.execute(
        f"""
        SELECT qualifying_customer_count, identified_gross_merchandise_sales, qualifying_order_count
        FROM {summary_tbl}
        """
    ).fetchone()
    assert exec_row is not None
    expected_custs = int(exec_row[0])
    expected_spend = Decimal(str(exec_row[1]))
    expected_orders = int(exec_row[2])

    rfm_agg = conn.execute(
        f"""
        SELECT
            COUNT(*),
            CAST(COALESCE(SUM(monetary_spend), 0) AS DECIMAL(18, 4)),
            COALESCE(SUM(frequency_orders), 0),
            COUNT(*) FILTER (
                WHERE r_score NOT BETWEEN 1 AND 5
                   OR f_score NOT BETWEEN 1 AND 5
                   OR m_score NOT BETWEEN 1 AND 5
            )
        FROM {rfm_cust_tbl}
        """
    ).fetchone()
    seg_agg = conn.execute(
        f"""
        SELECT
            COALESCE(SUM(customer_count), 0),
            CAST(COALESCE(SUM(total_monetary_spend), 0) AS DECIMAL(18, 4)),
            COALESCE(SUM(total_qualifying_orders), 0)
        FROM {rfm_seg_tbl}
        """
    ).fetchone()
    tie_violations = conn.execute(
        f"""
        SELECT
            (SELECT COUNT(*) FROM (
                SELECT recency_days FROM {rfm_cust_tbl}
                GROUP BY recency_days HAVING COUNT(DISTINCT r_score) > 1
            )),
            (SELECT COUNT(*) FROM (
                SELECT frequency_orders FROM {rfm_cust_tbl}
                GROUP BY frequency_orders HAVING COUNT(DISTINCT f_score) > 1
            )),
            (SELECT COUNT(*) FROM (
                SELECT monetary_spend FROM {rfm_cust_tbl}
                GROUP BY monetary_spend HAVING COUNT(DISTINCT m_score) > 1
            ))
        """
    ).fetchone()

    assert rfm_agg is not None and seg_agg is not None and tie_violations is not None
    act_custs, act_spend, act_orders, bad_scores = (
        int(rfm_agg[0]),
        Decimal(str(rfm_agg[1])),
        int(rfm_agg[2]),
        int(rfm_agg[3]),
    )
    seg_custs, seg_spend, seg_orders = (
        int(seg_agg[0]),
        Decimal(str(seg_agg[1])),
        int(seg_agg[2]),
    )

    if bad_scores != 0 or any(int(v) != 0 for v in tie_violations):
        raise CleaningInvariantError(
            f"RFM scoring invariant failed: bad_scores={bad_scores}, "
            f"tie_violations={tie_violations}."
        )
    if act_custs != expected_custs or act_spend != expected_spend or act_orders != expected_orders:
        raise CleaningInvariantError(
            f"RFM customer table mismatch: got=({act_custs}, {act_spend}, {act_orders}) vs "
            f"expected=({expected_custs}, {expected_spend}, {expected_orders})."
        )
    if seg_custs != expected_custs or seg_spend != expected_spend or seg_orders != expected_orders:
        raise CleaningInvariantError(
            f"RFM segment summary mismatch: got=({seg_custs}, {seg_spend}, {seg_orders}) vs "
            f"expected=({expected_custs}, {expected_spend}, {expected_orders})."
        )
    return act_custs, act_spend, act_orders


def _compute_eda_overview(conn: duckdb.DuckDBPyConnection) -> EdaOverview:
    disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)
    fact_tbl = qualify_table(conn, FACT_INVOICE_LINES_TABLE)
    prod_tbl = qualify_table(conn, DIM_PRODUCT_TABLE)
    cust_tbl = qualify_table(conn, MART_CUSTOMER_LIFETIME_KPIS_TABLE)
    summary_tbl = qualify_table(conn, MART_EXECUTIVE_KPI_SUMMARY_TABLE)

    counts = conn.execute(
        f"""
        SELECT
            (SELECT COUNT(*) FROM {disp_tbl}),
            (SELECT COUNT(*) FROM {disp_tbl} WHERE is_overlap_duplicate),
            (SELECT COUNT(DISTINCT invoice) FROM {fact_tbl}),
            (SELECT COUNT(*) FROM {prod_tbl}),
            (SELECT COUNT(*) FROM {prod_tbl} WHERE is_confirmed_merchandise),
            (SELECT COUNT(DISTINCT country) FROM {fact_tbl}),
            (SELECT COUNT(*) FROM {fact_tbl} WHERE customer_id IS NULL)
        """
    ).fetchone()
    exec_row = conn.execute(
        f"""
        SELECT
            deduped_fact_lines, commercial_order_count, qualifying_order_count,
            unidentified_commercial_order_count, identified_customer_count,
            qualifying_customer_count, min_calendar_date, max_calendar_date, max_invoice_timestamp
        FROM {summary_tbl}
        """
    ).fetchone()
    conc = conn.execute(
        f"""
        WITH ranked AS (
            SELECT
                customer_id,
                qualifying_paid_spend,
                ROW_NUMBER() OVER (ORDER BY qualifying_paid_spend DESC, customer_id ASC) AS rn,
                COUNT(*) OVER () AS tot_c,
                SUM(qualifying_paid_spend) OVER () AS tot_s
            FROM {cust_tbl}
            WHERE is_lens2_qualifying_customer
        )
        SELECT
            CAST(
                SUM(qualifying_paid_spend) FILTER (WHERE rn <= CEIL(0.01 * tot_c))
                / NULLIF(MAX(tot_s), 0) AS DECIMAL(18, 4)
            ),
            CAST(
                SUM(qualifying_paid_spend) FILTER (WHERE rn <= CEIL(0.10 * tot_c))
                / NULLIF(MAX(tot_s), 0) AS DECIMAL(18, 4)
            ),
            CAST(
                SUM(qualifying_paid_spend) FILTER (WHERE rn <= CEIL(0.20 * tot_c))
                / NULLIF(MAX(tot_s), 0) AS DECIMAL(18, 4)
            )
        FROM ranked
        """
    ).fetchone()
    top_countries = conn.execute(
        f"""
        SELECT
            country,
            COUNT(*) FILTER (WHERE is_lens1_commercial) AS l1_lines,
            COUNT(DISTINCT invoice) FILTER (WHERE is_lens1_commercial) AS l1_orders,
            CAST(
                COALESCE(SUM(line_value) FILTER (WHERE is_lens1_commercial), 0)
                AS DECIMAL(18, 4)
            ) AS gms,
            COUNT(DISTINCT customer_id) FILTER (WHERE is_lens2_qualifying_purchase) AS q_custs
        FROM {fact_tbl}
        GROUP BY country
        HAVING COUNT(*) FILTER (WHERE is_lens1_commercial) > 0
        ORDER BY gms DESC, country ASC
        LIMIT 10
        """
    ).fetchall()
    top_skus = conn.execute(
        f"""
        SELECT
            f.stock_code_canonical,
            p.canonical_merchandise_description,
            COALESCE(SUM(f.quantity) FILTER (WHERE f.is_lens1_commercial), 0) AS units,
            CAST(
                COALESCE(SUM(f.line_value) FILTER (WHERE f.is_lens1_commercial), 0)
                AS DECIMAL(18, 4)
            ) AS gms
        FROM {fact_tbl} AS f
        INNER JOIN {prod_tbl} AS p
           ON f.stock_code_canonical = p.stock_code_canonical
        GROUP BY f.stock_code_canonical, p.canonical_merchandise_description
        HAVING COUNT(*) FILTER (WHERE f.is_lens1_commercial) > 0
        ORDER BY gms DESC, f.stock_code_canonical ASC
        LIMIT 10
        """
    ).fetchall()

    assert counts is not None and exec_row is not None and conc is not None
    return EdaOverview(
        raw_rows=int(counts[0]),
        overlap_duplicate_rows=int(counts[1]),
        deduped_fact_rows=int(exec_row[0]),
        raw_distinct_invoices=int(counts[2]),
        commercial_orders=int(exec_row[1]),
        qualifying_orders=int(exec_row[2]),
        unidentified_commercial_orders=int(exec_row[3]),
        canonical_skus=int(counts[3]),
        confirmed_merchandise_skus=int(counts[4]),
        distinct_countries=int(counts[5]),
        identified_customers=int(exec_row[4]),
        qualifying_customers=int(exec_row[5]),
        unidentified_deduped_rows=int(counts[6]),
        min_date=exec_row[6],
        max_date=exec_row[7],
        max_timestamp=exec_row[8],
        top1_pct_spend_share=None if conc[0] is None else Decimal(str(conc[0])),
        top10_pct_spend_share=None if conc[1] is None else Decimal(str(conc[1])),
        top20_pct_spend_share=None if conc[2] is None else Decimal(str(conc[2])),
        top_countries=tuple(
            (str(r[0]), int(r[1]), int(r[2]), Decimal(str(r[3])), int(r[4])) for r in top_countries
        ),
        top_skus=tuple(
            (str(r[0]), None if r[1] is None else str(r[1]), int(r[2]), Decimal(str(r[3])))
            for r in top_skus
        ),
    )


def _compute_seasonality_overview(conn: duckdb.DuckDBPyConnection) -> SeasonalityOverview:
    monthly_tbl = qualify_table(conn, MART_COMMERCIAL_MONTHLY_TABLE)
    daily_tbl = qualify_table(conn, MART_COMMERCIAL_DAILY_TABLE)

    m_stats = conn.execute(
        f"""
        SELECT
            COUNT(*) FILTER (WHERE NOT is_partial_period),
            COUNT(*) FILTER (WHERE is_partial_period),
            CAST(
                COALESCE(SUM(gross_merchandise_sales) FILTER (
                    WHERE year_month BETWEEN '2010-01' AND '2010-11' AND NOT is_partial_period
                ), 0) AS DECIMAL(18, 4)
            ),
            CAST(
                COALESCE(SUM(gross_merchandise_sales) FILTER (
                    WHERE year_month BETWEEN '2011-01' AND '2011-11' AND NOT is_partial_period
                ), 0) AS DECIMAL(18, 4)
            ),
            COALESCE(SUM(commercial_order_count) FILTER (
                WHERE year_month BETWEEN '2010-01' AND '2010-11' AND NOT is_partial_period
            ), 0),
            COALESCE(SUM(commercial_order_count) FILTER (
                WHERE year_month BETWEEN '2011-01' AND '2011-11' AND NOT is_partial_period
            ), 0),
            CAST(
                COALESCE(SUM(gross_merchandise_sales) FILTER (
                    WHERE year_month BETWEEN '2010-09' AND '2010-11' AND NOT is_partial_period
                ), 0) AS DECIMAL(18, 4)
            ),
            CAST(
                COALESCE(SUM(gross_merchandise_sales) FILTER (
                    WHERE year_month BETWEEN '2011-09' AND '2011-11' AND NOT is_partial_period
                ), 0) AS DECIMAL(18, 4)
            )
        FROM {monthly_tbl}
        """
    ).fetchone()
    peak = conn.execute(
        f"""
        SELECT year_month, gross_merchandise_sales
        FROM {monthly_tbl}
        WHERE NOT is_partial_period
        ORDER BY gross_merchandise_sales DESC, period_month ASC
        LIMIT 1
        """
    ).fetchone()
    trough = conn.execute(
        f"""
        SELECT year_month, gross_merchandise_sales
        FROM {monthly_tbl}
        WHERE NOT is_partial_period
        ORDER BY gross_merchandise_sales ASC, period_month ASC
        LIMIT 1
        """
    ).fetchone()
    weekdays = conn.execute(
        f"""
        SELECT
            day_of_week,
            day_name,
            COUNT(*) AS calendar_days,
            COUNT(*) FILTER (WHERE has_transactions) AS active_days,
            CAST(COALESCE(SUM(gross_merchandise_sales), 0) AS DECIMAL(18, 4)) AS gms,
            CAST(
                AVG(gross_merchandise_sales) FILTER (WHERE has_commercial_transactions)
                AS DECIMAL(18, 4)
            ) AS avg_gms_open_day,
            COALESCE(SUM(commercial_order_count), 0) AS orders
        FROM {daily_tbl}
        WHERE NOT is_partial_period
        GROUP BY day_of_week, day_name
        ORDER BY day_of_week
        """
    ).fetchall()

    assert m_stats is not None
    y2010 = Decimal(str(m_stats[2]))
    y2011 = Decimal(str(m_stats[3]))
    yoy_diff = y2011 - y2010
    yoy_pct = (
        None if y2010 == 0 else ((yoy_diff / y2010) * Decimal("100")).quantize(Decimal("0.01"))
    )

    return SeasonalityOverview(
        full_months_count=int(m_stats[0]),
        partial_months_count=int(m_stats[1]),
        jan_nov_2010_gms=y2010,
        jan_nov_2011_gms=y2011,
        jan_nov_yoy_gms_change=yoy_diff,
        jan_nov_yoy_gms_pct=yoy_pct,
        jan_nov_2010_orders=int(m_stats[4]),
        jan_nov_2011_orders=int(m_stats[5]),
        q4_sep_nov_2010_gms=Decimal(str(m_stats[6])),
        q4_sep_nov_2011_gms=Decimal(str(m_stats[7])),
        peak_month=None if peak is None else str(peak[0]),
        peak_month_gms=None if peak is None else Decimal(str(peak[1])),
        trough_full_month=None if trough is None else str(trough[0]),
        trough_full_month_gms=None if trough is None else Decimal(str(trough[1])),
        weekday_rows=tuple(
            (
                int(r[0]),
                str(r[1]),
                int(r[2]),
                int(r[3]),
                Decimal(str(r[4])),
                None if r[5] is None else Decimal(str(r[5])),
                int(r[6]),
            )
            for r in weekdays
        ),
    )


def _compute_cohort_summary(
    conn: duckdb.DuckDBPyConnection,
) -> tuple[tuple[CohortHorizonSummary, ...], int, Decimal]:
    cohort_tbl = qualify_table(conn, MART_COHORT_RETENTION_MONTHLY_TABLE)
    horizons = conn.execute(
        f"""
        SELECT
            period_index,
            COUNT(*) AS cohorts_all,
            COUNT(*) FILTER (WHERE NOT is_partial_period) AS cohorts_full,
            CAST(
                CAST(SUM(retained_customers) AS DECIMAL(18, 6))
                / NULLIF(CAST(SUM(cohort_size) AS DECIMAL(18, 6)), 0)
                AS DECIMAL(18, 6)
            ) AS ret_all,
            CAST(
                CAST(SUM(retained_customers) FILTER (WHERE NOT is_partial_period) AS DECIMAL(18, 6))
                / NULLIF(
                    CAST(SUM(cohort_size) FILTER (WHERE NOT is_partial_period) AS DECIMAL(18, 6)),
                    0
                ) AS DECIMAL(18, 6)
            ) AS ret_full
        FROM {cohort_tbl}
        GROUP BY period_index
        ORDER BY period_index
        """
    ).fetchall()
    dec09 = conn.execute(
        f"""
        SELECT
            COALESCE(MAX(cohort_size), 0),
            CAST(COALESCE(SUM(cohort_period_gross_merch_revenue), 0) AS DECIMAL(18, 4))
        FROM {cohort_tbl}
        WHERE cohort_year_month = '2009-12'
        """
    ).fetchone()
    assert dec09 is not None
    return (
        tuple(
            CohortHorizonSummary(
                period_index=int(r[0]),
                cohorts_total_at_horizon=int(r[1]),
                cohorts_full_month_at_horizon=int(r[2]),
                weighted_retention_all_observed=None if r[3] is None else Decimal(str(r[3])),
                weighted_retention_full_months_only=None if r[4] is None else Decimal(str(r[4])),
            )
            for r in horizons
        ),
        int(dec09[0]),
        Decimal(str(dec09[1])),
    )


def run_phase5_batch1_analytics_on_connection(
    conn: duckdb.DuckDBPyConnection,
    *,
    persist_rfm_marts: bool = True,
    sql_dir: Path | None = None,
) -> Phase5Batch1Report:
    """Execute Tasks 5.1–5.4 reproducibly without modifying Phase 3 or Phase 4 Batch 1 tables."""
    _verify_phase4_marts_ready(conn)

    if persist_rfm_marts:
        rfm_scripts = load_phase5_rfm_sql_statements(sql_dir)
        in_tx = False
        try:
            conn.begin()
            in_tx = True
            for _fname, sql_body in rfm_scripts:
                conn.execute(sql_body)
            validate_rfm_marts_on_connection(conn)
            conn.commit()
            in_tx = False
        except Exception:
            if in_tx:
                try:
                    conn.rollback()
                except duckdb.Error:
                    pass
            raise

    eda = _compute_eda_overview(conn)
    seasonality = _compute_seasonality_overview(conn)
    cohort_horizons, dec09_size, dec09_spend = _compute_cohort_summary(conn)

    rfm_cust_cnt, rfm_spend, rfm_orders = validate_rfm_marts_on_connection(conn)
    seg_tbl = qualify_table(conn, MART_RFM_SEGMENT_SUMMARY_TABLE)
    seg_rows = conn.execute(
        f"""
        SELECT
            rfm_segment, customer_count, customer_share, total_qualifying_orders,
            order_share, total_monetary_spend, spend_share, median_recency_days,
            median_frequency_orders, median_monetary_spend,
            trailing_90d_active_customers, single_order_customers
        FROM {seg_tbl}
        ORDER BY total_monetary_spend DESC, rfm_segment ASC
        """
    ).fetchall()

    return Phase5Batch1Report(
        eda=eda,
        seasonality=seasonality,
        cohort_horizons=cohort_horizons,
        left_censored_2009_12_size=dec09_size,
        left_censored_2009_12_spend=dec09_spend,
        rfm_customer_count=rfm_cust_cnt,
        rfm_total_spend=rfm_spend,
        rfm_total_orders=rfm_orders,
        rfm_segments=tuple(
            RfmSegmentSummaryRow(
                rfm_segment=str(r[0]),
                customer_count=int(r[1]),
                customer_share=None if r[2] is None else Decimal(str(r[2])),
                total_qualifying_orders=int(r[3]),
                order_share=None if r[4] is None else Decimal(str(r[4])),
                total_monetary_spend=Decimal(str(r[5])),
                spend_share=None if r[6] is None else Decimal(str(r[6])),
                median_recency_days=None if r[7] is None else Decimal(str(r[7])),
                median_frequency_orders=None if r[8] is None else Decimal(str(r[8])),
                median_monetary_spend=None if r[9] is None else Decimal(str(r[9])),
                trailing_90d_active_customers=int(r[10]),
                single_order_customers=int(r[11]),
            )
            for r in seg_rows
        ),
    )


def run_phase5_batch1_analytics(
    duckdb_path: Path | str | None = None,
    *,
    persist_rfm_marts: bool = True,
    settings: Settings | None = None,
) -> Phase5Batch1Report:
    """Open configured DuckDB connection and execute Phase 5 Batch 1 (Tasks 5.1–5.4)."""
    cfg = settings or get_settings()
    with duckdb_connection(duckdb_path, read_only=not persist_rfm_marts, settings=cfg) as conn:
        return run_phase5_batch1_analytics_on_connection(conn, persist_rfm_marts=persist_rfm_marts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.pipeline.analytics",
        description="Execute reproducible Phase 5 Batch 1 analytics (Tasks 5.1–5.4).",
    )
    parser.add_argument(
        "--read-only",
        action="store_true",
        help="Validate existing RFM marts & run EDA/seasonality/cohorts without writing.",
    )
    args = parser.parse_args(argv)
    rep = run_phase5_batch1_analytics(persist_rfm_marts=not args.read_only)
    print(
        f"[analytics] deduped_rows={rep.eda.deduped_fact_rows} "
        f"jan_nov_yoy_pct={rep.seasonality.jan_nov_yoy_gms_pct}% "
        f"rfm_customers={rep.rfm_customer_count} rfm_spend={rep.rfm_total_spend} "
        f"segments={len(rep.rfm_segments)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
