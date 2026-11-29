"""Phase 4, Task 4.7: Independent SQL reconciliation against upstream cleaning snapshots."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import duckdb

from backend.core.config import Settings, get_settings
from backend.core.db import duckdb_connection
from backend.pipeline.cleaning import ROW_DISPOSITIONS_TABLE, CleaningInvariantError, qualify_table
from backend.pipeline.marts import (
    MART_COHORT_RETENTION_MONTHLY_TABLE,
    MART_COMMERCIAL_DAILY_TABLE,
    MART_COMMERCIAL_MONTHLY_TABLE,
    MART_CUSTOMER_LIFETIME_KPIS_TABLE,
    MART_EXECUTIVE_KPI_SUMMARY_TABLE,
)

# Shared raw cleaning predicates directly on cleaning.row_dispositions (independent of core flags).
_PRED_PAID_MERCH = (
    "NOT is_overlap_duplicate AND stock_code_category = 'confirmed_merchandise' "
    "AND quantity > 0 AND price > 0 AND NOT STARTS_WITH(invoice, 'C') "
    "AND NOT STARTS_WITH(invoice, 'A')"
)
_PRED_PAID_OPER = (
    "NOT is_overlap_duplicate "
    "AND stock_code_category NOT IN ('confirmed_merchandise', 'test_records', "
    "'unresolved_ambiguous') AND quantity > 0 AND price > 0 "
    "AND NOT STARTS_WITH(invoice, 'C') AND NOT STARTS_WITH(invoice, 'A')"
)
_PRED_CANCEL_MERCH = (
    "NOT is_overlap_duplicate AND STARTS_WITH(invoice, 'C') AND quantity < 0 "
    "AND stock_code_category = 'confirmed_merchandise'"
)
_PRED_CANCEL_OPER = (
    "NOT is_overlap_duplicate AND STARTS_WITH(invoice, 'C') AND quantity < 0 "
    "AND stock_code_category NOT IN ('confirmed_merchandise', 'test_records')"
)
_PRED_CANCEL_POS_EXC = (
    "NOT is_overlap_duplicate AND STARTS_WITH(invoice, 'C') AND quantity > 0 "
    "AND stock_code_category != 'test_records'"
)
_PRED_BAD_DEBT = "NOT is_overlap_duplicate AND STARTS_WITH(invoice, 'A')"
_PRED_TEST = "NOT is_overlap_duplicate AND stock_code_category = 'test_records'"


@dataclass(frozen=True)
class ValidationCheckResult:
    """Single scalar or row-set comparison between mart output and independent SQL."""

    check_name: str
    mart_value: object
    independent_value: object
    difference: object
    matched: bool
    note: str = ""


@dataclass(frozen=True)
class IndependentValidationReport:
    """Aggregate report covering all Task 4.7 independent SQL reconciliation checks."""

    checks_total: int
    checks_passed: int
    checks_failed: int
    discrepancies: tuple[ValidationCheckResult, ...]
    results: tuple[ValidationCheckResult, ...]
    raw_distinct_invoices: int
    commercial_order_count: int
    qualifying_order_count: int
    unidentified_commercial_order_count: int


def _compare_values(
    results: list[ValidationCheckResult],
    name: str,
    mart_val: object,
    indep_val: object,
    *,
    note: str = "",
) -> None:
    if isinstance(mart_val, Decimal) or isinstance(indep_val, Decimal):
        m_dec = None if mart_val is None else Decimal(str(mart_val))
        i_dec = None if indep_val is None else Decimal(str(indep_val))
        matched = m_dec == i_dec
        diff: object = (
            Decimal("0")
            if matched
            else (None if (m_dec is None or i_dec is None) else (m_dec - i_dec))
        )
    else:
        matched = mart_val == indep_val
        if matched:
            diff = 0
        elif isinstance(mart_val, int) and isinstance(indep_val, int):
            diff = mart_val - indep_val
        else:
            diff = f"mart={mart_val!r} vs indep={indep_val!r}"
    results.append(
        ValidationCheckResult(
            check_name=name,
            mart_value=mart_val,
            independent_value=indep_val,
            difference=diff,
            matched=matched,
            note=note,
        )
    )


def _fetch_executive_independent_row(
    conn: duckdb.DuckDBPyConnection,
    *,
    disp_tbl: str,
) -> tuple[object, ...]:
    """Compute baseline KPIs directly from cleaning.row_dispositions without core/mart CTEs."""
    row = conn.execute(
        f"""
        WITH deduped AS (
            SELECT
                *,
                MIN(invoice_date) OVER (PARTITION BY invoice) AS inv_min_ts,
                CAST(invoice_date AS DATE) AS tx_date
            FROM {disp_tbl}
            WHERE NOT is_overlap_duplicate
        ),
        cust_totals AS (
            SELECT
                customer_id,
                COUNT(DISTINCT invoice) FILTER (
                    WHERE stock_code_category = 'confirmed_merchandise'
                      AND quantity > 0 AND price > 0
                      AND NOT STARTS_WITH(invoice, 'C')
                      AND NOT STARTS_WITH(invoice, 'A')
                ) AS q_orders
            FROM deduped
            WHERE customer_id IS NOT NULL
            GROUP BY customer_id
        ),
        bounds AS (
            SELECT MAX(tx_date) AS max_dt FROM deduped
        )
        SELECT
            COUNT(DISTINCT invoice) AS raw_distinct_invoices,
            COUNT(*) AS deduped_lines,
            COUNT(*) FILTER (WHERE {_PRED_PAID_MERCH}) AS commercial_lines,
            COUNT(*) FILTER (WHERE {_PRED_PAID_MERCH} AND customer_id IS NOT NULL) AS qual_lines,
            COUNT(*) FILTER (WHERE {_PRED_PAID_MERCH} AND customer_id IS NULL) AS unident_lines,
            COUNT(DISTINCT invoice) FILTER (WHERE {_PRED_PAID_MERCH}) AS commercial_orders,
            COUNT(DISTINCT invoice) FILTER (
                WHERE {_PRED_PAID_MERCH} AND customer_id IS NOT NULL
            ) AS qualifying_orders,
            COUNT(DISTINCT invoice) FILTER (
                WHERE {_PRED_PAID_MERCH} AND customer_id IS NULL
            ) AS unidentified_orders,
            COUNT(DISTINCT invoice) FILTER (WHERE {_PRED_CANCEL_MERCH}) AS merch_cancel_invoices,
            COUNT(DISTINCT invoice) FILTER (
                WHERE STARTS_WITH(invoice, 'C') AND stock_code_category != 'test_records'
            ) AS total_cancel_invoices,
            CAST(COALESCE(SUM(line_value) FILTER (WHERE {_PRED_PAID_MERCH}), 0) AS DECIMAL(18, 4)),
            CAST(
                COALESCE(SUM(line_value) FILTER (
                    WHERE {_PRED_PAID_MERCH} AND customer_id IS NOT NULL
                ), 0) AS DECIMAL(18, 4)
            ),
            CAST(
                COALESCE(SUM(line_value) FILTER (
                    WHERE {_PRED_PAID_MERCH} AND customer_id IS NULL
                ), 0) AS DECIMAL(18, 4)
            ),
            CAST(
                COALESCE(-SUM(line_value) FILTER (WHERE {_PRED_CANCEL_MERCH}), 0)
                AS DECIMAL(18, 4)
            ),
            CAST(
                COALESCE(-SUM(line_value) FILTER (
                    WHERE {_PRED_CANCEL_MERCH} AND customer_id IS NOT NULL
                ), 0) AS DECIMAL(18, 4)
            ),
            CAST(COALESCE(SUM(line_value) FILTER (WHERE {_PRED_PAID_OPER}), 0) AS DECIMAL(18, 4)),
            CAST(
                COALESCE(-SUM(line_value) FILTER (WHERE {_PRED_CANCEL_OPER}), 0)
                AS DECIMAL(18, 4)
            ),
            CAST(
                COALESCE(SUM(line_value) FILTER (WHERE {_PRED_CANCEL_POS_EXC}), 0)
                AS DECIMAL(18, 4)
            ),
            CAST(COALESCE(SUM(line_value) FILTER (WHERE {_PRED_BAD_DEBT}), 0) AS DECIMAL(18, 4)),
            CAST(COALESCE(SUM(line_value) FILTER (WHERE {_PRED_TEST}), 0) AS DECIMAL(18, 4)),
            CAST(COALESCE(SUM(line_value), 0) AS DECIMAL(18, 4)),
            (SELECT COUNT(*) FILTER (WHERE q_orders >= 1) FROM cust_totals),
            (SELECT COUNT(*) FILTER (WHERE q_orders >= 2) FROM cust_totals),
            (
                SELECT COUNT(DISTINCT d2.customer_id)
                FROM deduped AS d2, bounds AS b
                WHERE {_PRED_PAID_MERCH.replace("is_overlap_duplicate", "d2.is_overlap_duplicate")}
                  AND d2.customer_id IS NOT NULL
                  AND d2.tx_date BETWEEN CAST(b.max_dt - INTERVAL '89 days' AS DATE) AND b.max_dt
            )
        FROM deduped
        """
    ).fetchone()
    assert row is not None
    return row


def run_independent_mart_validation_on_connection(
    conn: duckdb.DuckDBPyConnection,
    *,
    raise_on_mismatch: bool = True,
) -> IndependentValidationReport:
    """Validate all 5 marts independently against upstream cleaning.row_dispositions."""
    disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)
    exec_tbl = qualify_table(conn, MART_EXECUTIVE_KPI_SUMMARY_TABLE)
    daily_tbl = qualify_table(conn, MART_COMMERCIAL_DAILY_TABLE)
    monthly_tbl = qualify_table(conn, MART_COMMERCIAL_MONTHLY_TABLE)
    cust_tbl = qualify_table(conn, MART_CUSTOMER_LIFETIME_KPIS_TABLE)
    cohort_tbl = qualify_table(conn, MART_COHORT_RETENTION_MONTHLY_TABLE)

    indep_exec = _fetch_executive_independent_row(conn, disp_tbl=disp_tbl)
    mart_exec = conn.execute(
        f"""
        SELECT
            deduped_fact_lines,
            commercial_line_count,
            qualifying_line_count,
            unidentified_commercial_line_count,
            commercial_order_count,
            qualifying_order_count,
            unidentified_commercial_order_count,
            merchandise_cancellation_invoice_count,
            total_cancellation_invoice_count,
            gross_merchandise_sales,
            identified_gross_merchandise_sales,
            unidentified_gross_merchandise_sales,
            merchandise_cancellation_value,
            identified_merchandise_cancellation_value,
            operational_charge_value,
            operational_cancellation_value,
            positive_cancel_exception_value,
            excluded_bad_debt_value,
            excluded_test_value,
            total_fact_line_value,
            qualifying_customer_count,
            repeat_qualifying_customers,
            trailing_90d_active_customers_at_cutoff,
            net_merchandise_revenue,
            identified_net_merchandise_revenue,
            merchandise_cancellation_rate,
            lens1_merchandise_aov,
            lens2_qualifying_aov,
            lifetime_repeat_purchase_rate,
            repeat_order_share,
            unidentified_commercial_line_share,
            unidentified_commercial_value_share
        FROM {exec_tbl}
        """
    ).fetchone()
    assert mart_exec is not None

    results: list[ValidationCheckResult] = []
    raw_distinct_invoices = int(str(indep_exec[0]))
    scalar_names = (
        "exec.deduped_fact_lines",
        "exec.commercial_line_count",
        "exec.qualifying_line_count",
        "exec.unidentified_commercial_line_count",
        "exec.commercial_order_count",
        "exec.qualifying_order_count",
        "exec.unidentified_commercial_order_count",
        "exec.merchandise_cancellation_invoice_count",
        "exec.total_cancellation_invoice_count",
        "exec.gross_merchandise_sales",
        "exec.identified_gross_merchandise_sales",
        "exec.unidentified_gross_merchandise_sales",
        "exec.merchandise_cancellation_value",
        "exec.identified_merchandise_cancellation_value",
        "exec.operational_charge_value",
        "exec.operational_cancellation_value",
        "exec.positive_cancel_exception_value",
        "exec.excluded_bad_debt_value",
        "exec.excluded_test_value",
        "exec.total_fact_line_value",
        "exec.qualifying_customer_count",
        "exec.repeat_qualifying_customers",
        "exec.trailing_90d_active_customers_at_cutoff",
    )
    indep_map: dict[str, object] = {}
    for idx, name in enumerate(scalar_names):
        indep_val = indep_exec[idx + 1]
        indep_map[name] = indep_val
        _compare_values(results, name, mart_exec[idx], indep_val)

    # Derived financial sums & exact ratios on summary row.
    i_gross = Decimal(str(indep_map["exec.gross_merchandise_sales"]))
    i_ident_gross = Decimal(str(indep_map["exec.identified_gross_merchandise_sales"]))
    i_unident_gross = Decimal(str(indep_map["exec.unidentified_gross_merchandise_sales"]))
    i_cancel = Decimal(str(indep_map["exec.merchandise_cancellation_value"]))
    i_ident_cancel = Decimal(str(indep_map["exec.identified_merchandise_cancellation_value"]))
    i_comm_lines = int(str(indep_map["exec.commercial_line_count"]))
    i_unident_lines = int(str(indep_map["exec.unidentified_commercial_line_count"]))
    i_comm_orders = int(str(indep_map["exec.commercial_order_count"]))
    i_qual_orders = int(str(indep_map["exec.qualifying_order_count"]))
    i_qual_custs = int(str(indep_map["exec.qualifying_customer_count"]))
    i_rep_custs = int(str(indep_map["exec.repeat_qualifying_customers"]))

    def _dec_ratio(num: Decimal | int, den: Decimal | int, quant: str) -> Decimal | None:
        if Decimal(str(den)) == 0:
            return None
        return (Decimal(str(num)) / Decimal(str(den))).quantize(Decimal(quant))

    _compare_values(results, "exec.net_merchandise_revenue", mart_exec[23], i_gross - i_cancel)
    _compare_values(
        results,
        "exec.identified_net_merchandise_revenue",
        mart_exec[24],
        i_ident_gross - i_ident_cancel,
    )
    _compare_values(
        results,
        "exec.merchandise_cancellation_rate",
        mart_exec[25],
        _dec_ratio(i_cancel, i_gross, "0.000001"),
    )
    _compare_values(
        results,
        "exec.lens1_merchandise_aov",
        mart_exec[26],
        _dec_ratio(i_gross, i_comm_orders, "0.0001"),
    )
    _compare_values(
        results,
        "exec.lens2_qualifying_aov",
        mart_exec[27],
        _dec_ratio(i_ident_gross, i_qual_orders, "0.0001"),
    )
    _compare_values(
        results,
        "exec.lifetime_repeat_purchase_rate",
        mart_exec[28],
        _dec_ratio(i_rep_custs, i_qual_custs, "0.000001"),
    )
    _compare_values(
        results,
        "exec.repeat_order_share",
        mart_exec[29],
        _dec_ratio(i_qual_orders - i_qual_custs, i_qual_orders, "0.000001"),
    )
    _compare_values(
        results,
        "exec.unidentified_commercial_line_share",
        mart_exec[30],
        _dec_ratio(i_unident_lines, i_comm_lines, "0.000001"),
    )
    _compare_values(
        results,
        "exec.unidentified_commercial_value_share",
        mart_exec[31],
        _dec_ratio(i_unident_gross, i_gross, "0.000001"),
    )

    # Row-by-row independent FULL OUTER JOIN reconciliation for daily mart.
    daily_diffs = conn.execute(
        f"""
        WITH bounds AS (
            SELECT MIN(CAST(invoice_date AS DATE)) AS min_dt,
                   MAX(CAST(invoice_date AS DATE)) AS max_dt,
                   MAX(invoice_date) AS max_ts
            FROM {disp_tbl}
            WHERE NOT is_overlap_duplicate
        ),
        cal AS (
            SELECT CAST(gs.d AS DATE) AS calendar_date
            FROM bounds AS b,
                 GENERATE_SERIES(b.min_dt, b.max_dt, INTERVAL 1 DAY) AS gs(d)
            WHERE b.min_dt IS NOT NULL
        ),
        indep_daily AS (
            SELECT
                c.calendar_date,
                (
                    b.max_dt IS NOT NULL
                    AND c.calendar_date = b.max_dt
                    AND CAST(b.max_ts AS TIME) < TIME '23:59:59'
                ) AS is_partial_period,
                CAST(
                    COALESCE(SUM(d.line_value) FILTER (WHERE {_PRED_PAID_MERCH}), 0)
                    AS DECIMAL(18, 4)
                ) AS gross_merchandise_sales,
                CAST(
                    COALESCE(-SUM(d.line_value) FILTER (WHERE {_PRED_CANCEL_MERCH}), 0)
                    AS DECIMAL(18, 4)
                ) AS merchandise_cancellation_value,
                COUNT(DISTINCT d.invoice) FILTER (
                    WHERE {_PRED_PAID_MERCH}
                ) AS commercial_order_count,
                COUNT(DISTINCT d.invoice) FILTER (
                    WHERE {_PRED_PAID_MERCH} AND d.customer_id IS NOT NULL
                ) AS qualifying_order_count
            FROM cal AS c
            CROSS JOIN bounds AS b
            LEFT JOIN {disp_tbl} AS d
              ON c.calendar_date = CAST(d.invoice_date AS DATE)
             AND NOT d.is_overlap_duplicate
            GROUP BY c.calendar_date, b.max_dt, b.max_ts
        )
        SELECT COUNT(*)
        FROM indep_daily AS i
        FULL OUTER JOIN {daily_tbl} AS m
          ON i.calendar_date = m.calendar_date
        WHERE i.calendar_date IS NULL OR m.calendar_date IS NULL
           OR i.is_partial_period IS DISTINCT FROM m.is_partial_period
           OR i.gross_merchandise_sales IS DISTINCT FROM m.gross_merchandise_sales
           OR i.merchandise_cancellation_value IS DISTINCT FROM m.merchandise_cancellation_value
           OR i.commercial_order_count IS DISTINCT FROM m.commercial_order_count
           OR i.qualifying_order_count IS DISTINCT FROM m.qualifying_order_count
        """
    ).fetchone()
    _compare_values(results, "daily.row_by_row_mismatch_count", int(daily_diffs[0]), 0)  # type: ignore[index]

    # Monthly independent reconciliation using SQL INTERSECT for MoM retention.
    monthly_diffs = conn.execute(
        f"""
        WITH bounds AS (
            SELECT MIN(CAST(invoice_date AS DATE)) AS min_dt,
                   MAX(CAST(invoice_date AS DATE)) AS max_dt
            FROM {disp_tbl}
            WHERE NOT is_overlap_duplicate
        ),
        cal_months AS (
            SELECT
                CAST(DATE_TRUNC('month', CAST(gs.d AS DATE)) AS DATE) AS period_month,
                MIN(CAST(gs.d AS DATE)) AS period_start_date,
                MAX(CAST(gs.d AS DATE)) AS period_end_date,
                (
                    MIN(CAST(gs.d AS DATE))
                    > CAST(DATE_TRUNC('month', MIN(CAST(gs.d AS DATE))) AS DATE)
                    OR MAX(CAST(gs.d AS DATE)) < CAST(
                        DATE_TRUNC('month', MAX(CAST(gs.d AS DATE)))
                        + INTERVAL '1 month' - INTERVAL '1 day' AS DATE
                    )
                ) AS is_partial_period
            FROM bounds AS b,
                 GENERATE_SERIES(b.min_dt, b.max_dt, INTERVAL 1 DAY) AS gs(d)
            WHERE b.min_dt IS NOT NULL
            GROUP BY CAST(DATE_TRUNC('month', CAST(gs.d AS DATE)) AS DATE)
        ),
        qual_inv AS (
            SELECT
                customer_id,
                invoice,
                CAST(DATE_TRUNC('month', MIN(invoice_date)) AS DATE) AS inv_month
            FROM {disp_tbl}
            WHERE {_PRED_PAID_MERCH} AND customer_id IS NOT NULL
            GROUP BY customer_id, invoice
        ),
        cust_first_m AS (
            SELECT customer_id, MIN(inv_month) AS cohort_month
            FROM qual_inv
            GROUP BY customer_id
        ),
        cust_m AS (
            SELECT DISTINCT inv_month AS period_month, customer_id
            FROM qual_inv
        ),
        indep_mom AS (
            SELECT
                cm.period_month,
                (
                    SELECT COUNT(*)
                    FROM (
                        SELECT customer_id FROM cust_m WHERE period_month = cm.period_month
                        INTERSECT
                        SELECT customer_id FROM cust_m
                        WHERE period_month = CAST(cm.period_month - INTERVAL '1 month' AS DATE)
                    ) AS x
                ) AS mom_retained_customers,
                (
                    SELECT COUNT(*)
                    FROM cust_m AS prev
                    WHERE prev.period_month = CAST(cm.period_month - INTERVAL '1 month' AS DATE)
                ) AS prev_active
            FROM cal_months AS cm
        ),
        indep_monthly AS (
            SELECT
                cm.period_month,
                cm.is_partial_period,
                CAST(
                    COALESCE(SUM(d.line_value) FILTER (WHERE {_PRED_PAID_MERCH}), 0)
                    AS DECIMAL(18, 4)
                ) AS gross_merchandise_sales,
                CAST(
                    COALESCE(-SUM(d.line_value) FILTER (WHERE {_PRED_CANCEL_MERCH}), 0)
                    AS DECIMAL(18, 4)
                ) AS merchandise_cancellation_value,
                COUNT(DISTINCT d.customer_id) FILTER (
                    WHERE {_PRED_PAID_MERCH}
                ) AS active_qualifying_customers,
                (
                    SELECT COUNT(*)
                    FROM cust_first_m AS cf
                    WHERE cf.cohort_month = cm.period_month
                ) AS new_qualifying_customers,
                (
                    SELECT COUNT(DISTINCT d90.customer_id)
                    FROM {disp_tbl} AS d90
                    WHERE NOT d90.is_overlap_duplicate
                      AND d90.stock_code_category = 'confirmed_merchandise'
                      AND d90.quantity > 0 AND d90.price > 0
                      AND NOT STARTS_WITH(d90.invoice, 'C')
                      AND NOT STARTS_WITH(d90.invoice, 'A')
                      AND d90.customer_id IS NOT NULL
                      AND CAST(d90.invoice_date AS DATE)
                          BETWEEN CAST(cm.period_end_date - INTERVAL '89 days' AS DATE)
                              AND cm.period_end_date
                ) AS trailing_90d_active_customers,
                im.mom_retained_customers,
                CAST(
                    CAST(im.mom_retained_customers AS DECIMAL(18, 6))
                    / NULLIF(CAST(im.prev_active AS DECIMAL(18, 6)), 0)
                    AS DECIMAL(18, 6)
                ) AS mom_retention_rate
            FROM cal_months AS cm
            INNER JOIN indep_mom AS im ON cm.period_month = im.period_month
            LEFT JOIN {disp_tbl} AS d
              ON CAST(DATE_TRUNC('month', d.invoice_date) AS DATE) = cm.period_month
             AND NOT d.is_overlap_duplicate
            GROUP BY cm.period_month, cm.is_partial_period, cm.period_end_date,
                     im.mom_retained_customers, im.prev_active
        )
        SELECT COUNT(*)
        FROM indep_monthly AS i
        FULL OUTER JOIN {monthly_tbl} AS m
          ON i.period_month = m.period_month
        WHERE i.period_month IS NULL OR m.period_month IS NULL
           OR i.is_partial_period IS DISTINCT FROM m.is_partial_period
           OR i.gross_merchandise_sales IS DISTINCT FROM m.gross_merchandise_sales
           OR i.merchandise_cancellation_value IS DISTINCT FROM m.merchandise_cancellation_value
           OR i.active_qualifying_customers IS DISTINCT FROM m.active_qualifying_customers
           OR i.new_qualifying_customers IS DISTINCT FROM m.new_qualifying_customers
           OR (m.active_qualifying_customers - i.new_qualifying_customers)
              IS DISTINCT FROM m.returning_qualifying_customers
           OR i.trailing_90d_active_customers IS DISTINCT FROM m.trailing_90d_active_customers
           OR i.mom_retained_customers IS DISTINCT FROM m.mom_retained_customers
           OR i.mom_retention_rate IS DISTINCT FROM m.mom_retention_rate
        """
    ).fetchone()
    _compare_values(results, "monthly.row_by_row_mismatch_count", int(monthly_diffs[0]), 0)  # type: ignore[index]

    # Customer-level independent FULL OUTER JOIN reconciliation.
    cust_diffs = conn.execute(
        f"""
        WITH bounds AS (
            SELECT MAX(CAST(invoice_date AS DATE)) AS cutoff_dt
            FROM {disp_tbl}
            WHERE NOT is_overlap_duplicate
        ),
        inv_ts AS (
            SELECT
                *,
                MIN(invoice_date) OVER (PARTITION BY invoice) AS inv_min_ts
            FROM {disp_tbl}
            WHERE NOT is_overlap_duplicate AND customer_id IS NOT NULL
        ),
        indep_cust AS (
            SELECT
                customer_id,
                CAST(
                    COALESCE(SUM(line_value) FILTER (WHERE {_PRED_PAID_MERCH}), 0)
                    AS DECIMAL(18, 4)
                ) AS q_spend,
                CAST(
                    COALESCE(-SUM(line_value) FILTER (WHERE {_PRED_CANCEL_MERCH}), 0)
                    AS DECIMAL(18, 4)
                ) AS cancel_val,
                COUNT(DISTINCT invoice) FILTER (WHERE {_PRED_PAID_MERCH}) AS q_inv_cnt,
                COUNT(DISTINCT inv_min_ts) FILTER (WHERE {_PRED_PAID_MERCH}) AS q_ts_cnt,
                COUNT(DISTINCT CAST(invoice_date AS DATE)) FILTER (
                    WHERE {_PRED_PAID_MERCH}
                ) AS q_day_cnt,
                MAX(CAST(invoice_date AS DATE)) FILTER (WHERE {_PRED_PAID_MERCH}) AS last_q_dt
            FROM inv_ts
            GROUP BY customer_id
        ),
        indep_cust_final AS (
            SELECT
                i.customer_id,
                i.q_spend,
                i.cancel_val,
                CAST(i.q_spend - i.cancel_val AS DECIMAL(18, 4)) AS net_rev,
                (i.q_inv_cnt >= 2) AS rep_inv,
                (i.q_ts_cnt >= 2) AS rep_ts,
                (i.q_day_cnt >= 2) AS rep_day,
                (
                    i.last_q_dt IS NOT NULL
                    AND b.cutoff_dt IS NOT NULL
                    AND i.last_q_dt BETWEEN CAST(b.cutoff_dt - INTERVAL '89 days' AS DATE)
                                        AND b.cutoff_dt
                ) AS active_90d
            FROM indep_cust AS i, bounds AS b
        )
        SELECT COUNT(*)
        FROM indep_cust_final AS i
        FULL OUTER JOIN {cust_tbl} AS m
          ON i.customer_id = m.customer_id
        WHERE i.customer_id IS NULL OR m.customer_id IS NULL
           OR i.q_spend IS DISTINCT FROM m.qualifying_paid_spend
           OR i.cancel_val IS DISTINCT FROM m.merchandise_cancellation_value
           OR i.net_rev IS DISTINCT FROM m.identified_net_merchandise_revenue
           OR i.rep_inv IS DISTINCT FROM m.is_repeat_customer_invoice
           OR i.rep_ts IS DISTINCT FROM m.is_repeat_customer_timestamp
           OR i.rep_day IS DISTINCT FROM m.is_repeat_customer_day
           OR i.active_90d IS DISTINCT FROM m.is_active_trailing_90d_at_cutoff
        """
    ).fetchone()
    _compare_values(results, "customer.row_by_row_mismatch_count", int(cust_diffs[0]), 0)  # type: ignore[index]

    # Cohort retention independent FULL OUTER JOIN reconciliation directly from raw timestamps.
    cohort_diffs = conn.execute(
        f"""
        WITH bounds AS (
            SELECT MIN(CAST(invoice_date AS DATE)) AS min_dt,
                   MAX(CAST(invoice_date AS DATE)) AS max_dt
            FROM {disp_tbl}
            WHERE NOT is_overlap_duplicate
        ),
        obs_m AS (
            SELECT DISTINCT CAST(DATE_TRUNC('month', CAST(gs.d AS DATE)) AS DATE) AS period_month
            FROM bounds AS b,
                 GENERATE_SERIES(b.min_dt, b.max_dt, INTERVAL 1 DAY) AS gs(d)
            WHERE b.min_dt IS NOT NULL
        ),
        inv_min AS (
            SELECT
                customer_id,
                invoice,
                MIN(invoice_date) AS inv_ts
            FROM {disp_tbl}
            WHERE {_PRED_PAID_MERCH} AND customer_id IS NOT NULL
            GROUP BY customer_id, invoice
        ),
        cust_coh AS (
            SELECT customer_id, CAST(DATE_TRUNC('month', MIN(inv_ts)) AS DATE) AS cohort_month
            FROM inv_min
            GROUP BY customer_id
        ),
        coh_sizes AS (
            SELECT cohort_month, COUNT(*) AS cohort_size
            FROM cust_coh
            GROUP BY cohort_month
        ),
        cell_stats AS (
            SELECT
                cc.cohort_month,
                CAST(DATE_TRUNC('month', d.invoice_date) AS DATE) AS period_month,
                COUNT(DISTINCT d.customer_id) AS retained_customers,
                COUNT(DISTINCT d.invoice) AS orders,
                CAST(COALESCE(SUM(d.line_value), 0) AS DECIMAL(18, 4)) AS revenue
            FROM {disp_tbl} AS d
            INNER JOIN cust_coh AS cc ON d.customer_id = cc.customer_id
            WHERE {_PRED_PAID_MERCH.replace("is_overlap_duplicate", "d.is_overlap_duplicate")}
            GROUP BY cc.cohort_month, CAST(DATE_TRUNC('month', d.invoice_date) AS DATE)
        ),
        indep_coh AS (
            SELECT
                cs.cohort_month,
                om.period_month,
                CAST(DATE_DIFF('month', cs.cohort_month, om.period_month) AS BIGINT)
                    AS period_index,
                cs.cohort_size,
                COALESCE(c.retained_customers, 0) AS retained_customers,
                COALESCE(c.orders, 0) AS cohort_period_orders,
                COALESCE(c.revenue, CAST(0 AS DECIMAL(18, 4))) AS cohort_period_gross_merch_revenue,
                CAST(
                    CAST(COALESCE(c.retained_customers, 0) AS DECIMAL(18, 6))
                    / NULLIF(CAST(cs.cohort_size AS DECIMAL(18, 6)), 0)
                    AS DECIMAL(18, 6)
                ) AS cohort_retention_rate
            FROM coh_sizes AS cs
            INNER JOIN obs_m AS om ON om.period_month >= cs.cohort_month
            LEFT JOIN cell_stats AS c
              ON cs.cohort_month = c.cohort_month AND om.period_month = c.period_month
        )
        SELECT COUNT(*)
        FROM indep_coh AS i
        FULL OUTER JOIN {cohort_tbl} AS m
          ON i.cohort_month = m.cohort_month AND i.period_month = m.period_month
        WHERE i.cohort_month IS NULL OR m.cohort_month IS NULL
           OR i.period_index IS DISTINCT FROM m.period_index
           OR i.cohort_size IS DISTINCT FROM m.cohort_size
           OR i.retained_customers IS DISTINCT FROM m.retained_customers
           OR i.cohort_period_orders IS DISTINCT FROM m.cohort_period_orders
           OR i.cohort_period_gross_merch_revenue
              IS DISTINCT FROM m.cohort_period_gross_merch_revenue
           OR i.cohort_retention_rate IS DISTINCT FROM m.cohort_retention_rate
        """
    ).fetchone()
    _compare_values(results, "cohort.row_by_row_mismatch_count", int(cohort_diffs[0]), 0)  # type: ignore[index]

    discrepancies = tuple(r for r in results if not r.matched)
    report = IndependentValidationReport(
        checks_total=len(results),
        checks_passed=len(results) - len(discrepancies),
        checks_failed=len(discrepancies),
        discrepancies=discrepancies,
        results=tuple(results),
        raw_distinct_invoices=raw_distinct_invoices,
        commercial_order_count=i_comm_orders,
        qualifying_order_count=i_qual_orders,
        unidentified_commercial_order_count=int(
            str(indep_map["exec.unidentified_commercial_order_count"])
        ),
    )
    if raise_on_mismatch and discrepancies:
        summary = "; ".join(
            f"{d.check_name}: mart={d.mart_value!r}, indep={d.independent_value!r}, "
            f"diff={d.difference!r}"
            for d in discrepancies[:5]
        )
        raise CleaningInvariantError(
            f"Independent SQL reconciliation failed ({len(discrepancies)} mismatch(es)): {summary}"
        )
    return report


def run_independent_mart_validation(
    duckdb_path: Path | str | None = None,
    *,
    raise_on_mismatch: bool = True,
    settings: Settings | None = None,
) -> IndependentValidationReport:
    """Open DuckDB read-only and execute Task 4.7 independent SQL validation."""
    cfg = settings or get_settings()
    with duckdb_connection(duckdb_path, read_only=True, settings=cfg) as conn:
        return run_independent_mart_validation_on_connection(
            conn, raise_on_mismatch=raise_on_mismatch
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.pipeline.validation",
        description="Run Task 4.7 independent SQL reconciliation against batch 1 marts.",
    )
    parser.parse_args(argv)
    report = run_independent_mart_validation()
    print(
        f"[validation] checks={report.checks_passed}/{report.checks_total} passed "
        f"(raw_invoices={report.raw_distinct_invoices}, "
        f"commercial_orders={report.commercial_order_count}, "
        f"qualifying_orders={report.qualifying_order_count}, "
        f"unidentified_orders={report.unidentified_commercial_order_count})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
