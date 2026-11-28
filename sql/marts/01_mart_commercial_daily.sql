-- Phase 4, Batch 1 (Task 4.5): Daily commercial & customer summary mart.
-- Grain: 1 row per calendar_date from core.dim_date (zero-row closure days preserved).
-- Safe against join fan-out via pre-aggregated daily_agg CTE and NULLIF zero-denominator guards.

CREATE SCHEMA IF NOT EXISTS marts;

CREATE OR REPLACE TABLE marts.mart_commercial_daily AS
WITH bounds AS (
    SELECT
        MAX(calendar_date) AS max_fact_date,
        MAX(invoice_date) AS max_fact_timestamp
    FROM core.fact_invoice_lines
),
daily_agg AS (
    SELECT
        calendar_date,
        COUNT(*) AS core_line_count,
        COUNT(*) FILTER (WHERE is_lens1_commercial) AS commercial_line_count,
        COUNT(*) FILTER (WHERE is_lens2_qualifying_purchase) AS qualifying_line_count,
        COUNT(*) FILTER (
            WHERE disposition_class = 'valid_paid_merchandise_unidentified'
        ) AS unidentified_commercial_line_count,
        COALESCE(SUM(quantity) FILTER (WHERE is_lens1_commercial), 0) AS commercial_units_sold,
        COALESCE(
            SUM(quantity) FILTER (WHERE is_lens2_qualifying_purchase), 0
        ) AS qualifying_units_sold,
        COUNT(DISTINCT invoice) FILTER (WHERE is_lens1_commercial) AS commercial_order_count,
        COUNT(DISTINCT invoice) FILTER (
            WHERE is_lens2_qualifying_purchase
        ) AS qualifying_order_count,
        COUNT(DISTINCT invoice) FILTER (
            WHERE disposition_class = 'valid_paid_merchandise_unidentified'
        ) AS unidentified_commercial_order_count,
        COUNT(*) FILTER (
            WHERE disposition_class = 'cancellation_C_merchandise'
        ) AS merchandise_cancellation_line_count,
        COUNT(DISTINCT invoice) FILTER (
            WHERE disposition_class = 'cancellation_C_merchandise'
        ) AS merchandise_cancellation_invoice_count,
        COUNT(DISTINCT invoice) FILTER (WHERE is_cancellation) AS total_cancellation_invoice_count,
        COUNT(DISTINCT customer_id) FILTER (
            WHERE is_lens2_qualifying_purchase
        ) AS active_qualifying_customers,
        CAST(
            COALESCE(SUM(line_value) FILTER (WHERE is_lens1_commercial), 0) AS DECIMAL(18, 4)
        ) AS gross_merchandise_sales,
        CAST(
            COALESCE(
                SUM(line_value) FILTER (WHERE is_lens2_qualifying_purchase), 0
            ) AS DECIMAL(18, 4)
        ) AS identified_gross_merchandise_sales,
        CAST(
            COALESCE(
                SUM(line_value) FILTER (
                    WHERE disposition_class = 'valid_paid_merchandise_unidentified'
                ),
                0
            ) AS DECIMAL(18, 4)
        ) AS unidentified_gross_merchandise_sales,
        CAST(
            COALESCE(
                -SUM(line_value) FILTER (
                    WHERE disposition_class = 'cancellation_C_merchandise'
                ),
                0
            ) AS DECIMAL(18, 4)
        ) AS merchandise_cancellation_value,
        CAST(
            COALESCE(
                -SUM(line_value) FILTER (
                    WHERE disposition_class = 'cancellation_C_merchandise'
                      AND is_customer_identified
                ),
                0
            ) AS DECIMAL(18, 4)
        ) AS identified_merchandise_cancellation_value,
        CAST(
            COALESCE(SUM(line_value) FILTER (WHERE is_operational_charge), 0) AS DECIMAL(18, 4)
        ) AS operational_charge_value,
        CAST(
            COALESCE(
                -SUM(line_value) FILTER (
                    WHERE disposition_class = 'cancellation_C_operational_other'
                ),
                0
            ) AS DECIMAL(18, 4)
        ) AS operational_cancellation_value,
        CAST(
            COALESCE(
                SUM(line_value) FILTER (
                    WHERE disposition_class = 'cancellation_C_positive_exception'
                ),
                0
            ) AS DECIMAL(18, 4)
        ) AS positive_cancel_exception_value,
        CAST(
            COALESCE(
                SUM(line_value) FILTER (WHERE is_bad_debt_adjustment), 0
            ) AS DECIMAL(18, 4)
        ) AS excluded_bad_debt_value,
        CAST(
            COALESCE(SUM(line_value) FILTER (WHERE is_test_record), 0) AS DECIMAL(18, 4)
        ) AS excluded_test_value,
        CAST(COALESCE(SUM(line_value), 0) AS DECIMAL(18, 4)) AS total_fact_line_value
    FROM core.fact_invoice_lines
    GROUP BY calendar_date
),
daily_joined AS (
    SELECT
        d.calendar_date,
        d.date_key,
        d.year,
        d.quarter,
        d.month,
        d.day_of_week,
        d.day_name,
        d.is_weekend,
        d.is_saturday,
        d.has_transactions,
        d.has_commercial_transactions,
        d.closure_reason,
        (
            b.max_fact_date IS NOT NULL
            AND d.calendar_date = b.max_fact_date
            AND CAST(b.max_fact_timestamp AS TIME) < TIME '23:59:59'
        ) AS is_partial_period,
        COALESCE(a.core_line_count, 0) AS core_line_count,
        COALESCE(a.commercial_line_count, 0) AS commercial_line_count,
        COALESCE(a.qualifying_line_count, 0) AS qualifying_line_count,
        COALESCE(a.unidentified_commercial_line_count, 0) AS unidentified_commercial_line_count,
        COALESCE(a.commercial_units_sold, 0) AS commercial_units_sold,
        COALESCE(a.qualifying_units_sold, 0) AS qualifying_units_sold,
        COALESCE(a.commercial_order_count, 0) AS commercial_order_count,
        COALESCE(a.qualifying_order_count, 0) AS qualifying_order_count,
        COALESCE(a.unidentified_commercial_order_count, 0) AS unidentified_commercial_order_count,
        COALESCE(a.merchandise_cancellation_line_count, 0) AS merchandise_cancellation_line_count,
        COALESCE(
            a.merchandise_cancellation_invoice_count, 0
        ) AS merchandise_cancellation_invoice_count,
        COALESCE(a.total_cancellation_invoice_count, 0) AS total_cancellation_invoice_count,
        COALESCE(a.active_qualifying_customers, 0) AS active_qualifying_customers,
        COALESCE(a.gross_merchandise_sales, CAST(0 AS DECIMAL(18, 4))) AS gross_merchandise_sales,
        COALESCE(
            a.identified_gross_merchandise_sales, CAST(0 AS DECIMAL(18, 4))
        ) AS identified_gross_merchandise_sales,
        COALESCE(
            a.unidentified_gross_merchandise_sales, CAST(0 AS DECIMAL(18, 4))
        ) AS unidentified_gross_merchandise_sales,
        COALESCE(
            a.merchandise_cancellation_value, CAST(0 AS DECIMAL(18, 4))
        ) AS merchandise_cancellation_value,
        COALESCE(
            a.identified_merchandise_cancellation_value, CAST(0 AS DECIMAL(18, 4))
        ) AS identified_merchandise_cancellation_value,
        CAST(
            COALESCE(a.gross_merchandise_sales, 0)
            - COALESCE(a.merchandise_cancellation_value, 0) AS DECIMAL(18, 4)
        ) AS net_merchandise_revenue,
        CAST(
            COALESCE(a.identified_gross_merchandise_sales, 0)
            - COALESCE(a.identified_merchandise_cancellation_value, 0) AS DECIMAL(18, 4)
        ) AS identified_net_merchandise_revenue,
        COALESCE(
            a.operational_charge_value, CAST(0 AS DECIMAL(18, 4))
        ) AS operational_charge_value,
        COALESCE(
            a.operational_cancellation_value, CAST(0 AS DECIMAL(18, 4))
        ) AS operational_cancellation_value,
        COALESCE(
            a.positive_cancel_exception_value, CAST(0 AS DECIMAL(18, 4))
        ) AS positive_cancel_exception_value,
        COALESCE(a.excluded_bad_debt_value, CAST(0 AS DECIMAL(18, 4))) AS excluded_bad_debt_value,
        COALESCE(a.excluded_test_value, CAST(0 AS DECIMAL(18, 4))) AS excluded_test_value,
        COALESCE(a.total_fact_line_value, CAST(0 AS DECIMAL(18, 4))) AS total_fact_line_value
    FROM core.dim_date AS d
    LEFT JOIN daily_agg AS a
      ON d.calendar_date = a.calendar_date
    CROSS JOIN bounds AS b
)
SELECT
    *,
    CAST(
        merchandise_cancellation_value / NULLIF(gross_merchandise_sales, 0) AS DECIMAL(18, 6)
    ) AS merchandise_cancellation_rate,
    CAST(
        gross_merchandise_sales / NULLIF(commercial_order_count, 0) AS DECIMAL(18, 4)
    ) AS lens1_merchandise_aov,
    CAST(
        identified_gross_merchandise_sales / NULLIF(qualifying_order_count, 0) AS DECIMAL(18, 4)
    ) AS lens2_qualifying_aov,
    CAST(
        CAST(unidentified_commercial_line_count AS DECIMAL(18, 6))
        / NULLIF(CAST(commercial_line_count AS DECIMAL(18, 6)), 0)
        AS DECIMAL(18, 6)
    ) AS unidentified_commercial_line_share,
    CAST(
        unidentified_gross_merchandise_sales / NULLIF(gross_merchandise_sales, 0)
        AS DECIMAL(18, 6)
    ) AS unidentified_commercial_value_share
FROM daily_joined
ORDER BY calendar_date;
