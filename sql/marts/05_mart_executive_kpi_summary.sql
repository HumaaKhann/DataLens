-- Phase 4, Batch 1 (Task 4.5): Single-row executive baseline KPI & reconciliation summary.
-- Grain: 1 baseline summary row across the entire core warehouse window.
-- Uses independent scalar aggregations per table to eliminate join fan-out and handles 0 rows cleanly.

CREATE SCHEMA IF NOT EXISTS marts;

CREATE OR REPLACE TABLE marts.mart_executive_kpi_summary AS
WITH fact_agg AS (
    SELECT
        MIN(calendar_date) AS min_calendar_date,
        MAX(calendar_date) AS max_calendar_date,
        MAX(invoice_date) AS max_invoice_timestamp,
        COUNT(*) AS deduped_fact_lines,
        COUNT(*) FILTER (WHERE is_lens1_commercial) AS commercial_line_count,
        COUNT(*) FILTER (WHERE is_lens2_qualifying_purchase) AS qualifying_line_count,
        COUNT(*) FILTER (
            WHERE disposition_class = 'valid_paid_merchandise_unidentified'
        ) AS unidentified_commercial_line_count,
        COUNT(*) FILTER (WHERE is_nominal_price) AS nominal_price_line_count,
        COUNT(*) FILTER (WHERE is_test_record) AS excluded_test_line_count,
        COUNT(*) FILTER (WHERE is_bad_debt_adjustment) AS excluded_bad_debt_line_count,
        COUNT(DISTINCT invoice) FILTER (WHERE is_lens1_commercial) AS commercial_order_count,
        COUNT(DISTINCT invoice) FILTER (
            WHERE is_lens2_qualifying_purchase
        ) AS qualifying_order_count,
        COUNT(DISTINCT invoice) FILTER (
            WHERE disposition_class = 'valid_paid_merchandise_unidentified'
        ) AS unidentified_commercial_order_count,
        COUNT(DISTINCT invoice) FILTER (
            WHERE disposition_class = 'cancellation_C_merchandise'
        ) AS merchandise_cancellation_invoice_count,
        COUNT(DISTINCT invoice) FILTER (WHERE is_cancellation) AS total_cancellation_invoice_count,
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
),
cust_agg AS (
    SELECT
        COUNT(*) AS identified_customer_count,
        COUNT(*) FILTER (WHERE is_lens2_qualifying_customer) AS qualifying_customer_count,
        COUNT(*) FILTER (
            WHERE is_lens2_qualifying_customer AND qualifying_paid_invoice_count >= 2
        ) AS repeat_qualifying_customers,
        COUNT(*) FILTER (
            WHERE is_lens2_qualifying_customer AND qualifying_paid_invoice_count = 1
        ) AS single_order_qualifying_customers
    FROM core.dim_customer
),
trailing_90d_cutoff AS (
    SELECT COUNT(DISTINCT p.customer_id) AS trailing_90d_active_customers_at_cutoff
    FROM (
        SELECT DISTINCT customer_id, calendar_date
        FROM core.fact_invoice_lines
        WHERE is_lens2_qualifying_purchase
          AND customer_id IS NOT NULL
    ) AS p
    CROSS JOIN (
        SELECT MAX(calendar_date) AS max_dt
        FROM core.fact_invoice_lines
    ) AS b
    WHERE b.max_dt IS NOT NULL
      AND p.calendar_date BETWEEN CAST(b.max_dt - INTERVAL '89 days' AS DATE)
                              AND b.max_dt
),
date_agg AS (
    SELECT
        COUNT(*) AS calendar_day_count,
        COUNT(*) FILTER (WHERE has_transactions) AS active_trading_day_count
    FROM core.dim_date
)
SELECT
    'dataset_baseline' AS summary_scope,
    f.min_calendar_date,
    f.max_calendar_date,
    f.max_invoice_timestamp,
    d.calendar_day_count,
    d.active_trading_day_count,
    f.deduped_fact_lines,
    f.commercial_line_count,
    f.qualifying_line_count,
    f.unidentified_commercial_line_count,
    f.nominal_price_line_count,
    f.excluded_test_line_count,
    f.excluded_bad_debt_line_count,
    f.commercial_order_count,
    f.qualifying_order_count,
    f.unidentified_commercial_order_count,
    f.merchandise_cancellation_invoice_count,
    f.total_cancellation_invoice_count,
    c.identified_customer_count,
    c.qualifying_customer_count,
    c.repeat_qualifying_customers,
    c.single_order_qualifying_customers,
    t.trailing_90d_active_customers_at_cutoff,
    f.gross_merchandise_sales,
    f.identified_gross_merchandise_sales,
    f.unidentified_gross_merchandise_sales,
    f.merchandise_cancellation_value,
    f.identified_merchandise_cancellation_value,
    CAST(f.gross_merchandise_sales - f.merchandise_cancellation_value AS DECIMAL(18, 4))
        AS net_merchandise_revenue,
    CAST(
        f.identified_gross_merchandise_sales - f.identified_merchandise_cancellation_value
        AS DECIMAL(18, 4)
    ) AS identified_net_merchandise_revenue,
    f.operational_charge_value,
    f.operational_cancellation_value,
    f.positive_cancel_exception_value,
    f.excluded_bad_debt_value,
    f.excluded_test_value,
    f.total_fact_line_value,
    CAST(
        f.merchandise_cancellation_value / NULLIF(f.gross_merchandise_sales, 0) AS DECIMAL(18, 6)
    ) AS merchandise_cancellation_rate,
    CAST(
        f.identified_merchandise_cancellation_value
        / NULLIF(f.identified_gross_merchandise_sales, 0) AS DECIMAL(18, 6)
    ) AS identified_merchandise_cancellation_rate,
    CAST(
        f.gross_merchandise_sales / NULLIF(f.commercial_order_count, 0) AS DECIMAL(18, 4)
    ) AS lens1_merchandise_aov,
    CAST(
        f.identified_gross_merchandise_sales / NULLIF(f.qualifying_order_count, 0)
        AS DECIMAL(18, 4)
    ) AS lens2_qualifying_aov,
    CAST(
        CAST(c.repeat_qualifying_customers AS DECIMAL(18, 6))
        / NULLIF(CAST(c.qualifying_customer_count AS DECIMAL(18, 6)), 0)
        AS DECIMAL(18, 6)
    ) AS lifetime_repeat_purchase_rate,
    CAST(
        CAST(f.qualifying_order_count - c.qualifying_customer_count AS DECIMAL(18, 6))
        / NULLIF(CAST(f.qualifying_order_count AS DECIMAL(18, 6)), 0)
        AS DECIMAL(18, 6)
    ) AS repeat_order_share,
    CAST(
        CAST(f.unidentified_commercial_line_count AS DECIMAL(18, 6))
        / NULLIF(CAST(f.commercial_line_count AS DECIMAL(18, 6)), 0)
        AS DECIMAL(18, 6)
    ) AS unidentified_commercial_line_share,
    CAST(
        f.unidentified_gross_merchandise_sales / NULLIF(f.gross_merchandise_sales, 0)
        AS DECIMAL(18, 6)
    ) AS unidentified_commercial_value_share
FROM fact_agg AS f
CROSS JOIN cust_agg AS c
CROSS JOIN trailing_90d_cutoff AS t
CROSS JOIN date_agg AS d;
