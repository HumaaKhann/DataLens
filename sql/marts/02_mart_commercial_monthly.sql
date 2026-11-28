-- Phase 4, Batch 1 (Task 4.5): Monthly commercial, customer activity, AOV, and retention mart.
-- Grain: 1 row per observed calendar month in core.dim_date (period_month = YYYY-MM-01).
-- Computes distinct customers, MoM retention, and rolling 90-day active counts from deduped pairs.

CREATE SCHEMA IF NOT EXISTS marts;

CREATE OR REPLACE TABLE marts.mart_commercial_monthly AS
WITH month_calendar AS (
    SELECT
        CAST(DATE_TRUNC('month', calendar_date) AS DATE) AS period_month,
        STRFTIME(MIN(calendar_date), '%Y-%m') AS year_month,
        MIN(calendar_date) AS period_start_date,
        MAX(calendar_date) AS period_end_date,
        COUNT(*) AS calendar_days_observed,
        COUNT(*) FILTER (WHERE has_transactions) AS active_trading_days,
        (
            MIN(calendar_date) > CAST(DATE_TRUNC('month', MIN(calendar_date)) AS DATE)
            OR MAX(calendar_date) < CAST(
                DATE_TRUNC('month', MAX(calendar_date)) + INTERVAL '1 month' - INTERVAL '1 day'
                AS DATE
            )
        ) AS is_partial_period
    FROM core.dim_date
    GROUP BY CAST(DATE_TRUNC('month', calendar_date) AS DATE)
),
monthly_fact AS (
    SELECT
        CAST(DATE_TRUNC('month', calendar_date) AS DATE) AS period_month,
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
    GROUP BY CAST(DATE_TRUNC('month', calendar_date) AS DATE)
),
monthly_cust_orders AS (
    SELECT
        CAST(DATE_TRUNC('month', f.calendar_date) AS DATE) AS period_month,
        f.customer_id,
        COUNT(DISTINCT f.invoice) AS monthly_qualifying_orders,
        CAST(DATE_TRUNC('month', c.first_qualifying_purchase_at) AS DATE) AS cohort_month
    FROM core.fact_invoice_lines AS f
    INNER JOIN core.dim_customer AS c
       ON f.customer_id = c.customer_id
    WHERE f.is_lens2_qualifying_purchase
    GROUP BY
        CAST(DATE_TRUNC('month', f.calendar_date) AS DATE),
        f.customer_id,
        CAST(DATE_TRUNC('month', c.first_qualifying_purchase_at) AS DATE)
),
monthly_cust_summary AS (
    SELECT
        curr.period_month,
        COUNT(*) AS active_qualifying_customers,
        COUNT(*) FILTER (WHERE curr.cohort_month = curr.period_month) AS new_qualifying_customers,
        COUNT(*) FILTER (
            WHERE curr.cohort_month < curr.period_month
        ) AS returning_qualifying_customers,
        COUNT(*) FILTER (
            WHERE curr.monthly_qualifying_orders >= 2
        ) AS in_period_repeat_customers,
        COUNT(prev.customer_id) AS mom_retained_customers
    FROM monthly_cust_orders AS curr
    LEFT JOIN monthly_cust_orders AS prev
      ON curr.customer_id = prev.customer_id
     AND curr.period_month = CAST(prev.period_month + INTERVAL '1 month' AS DATE)
    GROUP BY curr.period_month
),
distinct_purchase_dates AS (
    SELECT DISTINCT
        customer_id,
        calendar_date
    FROM core.fact_invoice_lines
    WHERE is_lens2_qualifying_purchase
      AND customer_id IS NOT NULL
),
trailing_90d AS (
    SELECT
        m.period_month,
        COUNT(DISTINCT p.customer_id) AS trailing_90d_active_customers
    FROM month_calendar AS m
    LEFT JOIN distinct_purchase_dates AS p
      ON p.calendar_date BETWEEN CAST(m.period_end_date - INTERVAL '89 days' AS DATE)
                             AND m.period_end_date
    GROUP BY m.period_month
),
monthly_joined AS (
    SELECT
        m.period_month,
        m.year_month,
        m.period_start_date,
        m.period_end_date,
        m.calendar_days_observed,
        m.active_trading_days,
        m.is_partial_period,
        COALESCE(f.core_line_count, 0) AS core_line_count,
        COALESCE(f.commercial_line_count, 0) AS commercial_line_count,
        COALESCE(f.qualifying_line_count, 0) AS qualifying_line_count,
        COALESCE(f.unidentified_commercial_line_count, 0) AS unidentified_commercial_line_count,
        COALESCE(f.commercial_units_sold, 0) AS commercial_units_sold,
        COALESCE(f.qualifying_units_sold, 0) AS qualifying_units_sold,
        COALESCE(f.commercial_order_count, 0) AS commercial_order_count,
        COALESCE(f.qualifying_order_count, 0) AS qualifying_order_count,
        COALESCE(f.unidentified_commercial_order_count, 0) AS unidentified_commercial_order_count,
        COALESCE(f.merchandise_cancellation_line_count, 0) AS merchandise_cancellation_line_count,
        COALESCE(
            f.merchandise_cancellation_invoice_count, 0
        ) AS merchandise_cancellation_invoice_count,
        COALESCE(f.total_cancellation_invoice_count, 0) AS total_cancellation_invoice_count,
        CAST(
            COALESCE(f.gross_merchandise_sales, 0) AS DECIMAL(18, 4)
        ) AS gross_merchandise_sales,
        CAST(
            COALESCE(f.identified_gross_merchandise_sales, 0) AS DECIMAL(18, 4)
        ) AS identified_gross_merchandise_sales,
        CAST(
            COALESCE(f.unidentified_gross_merchandise_sales, 0) AS DECIMAL(18, 4)
        ) AS unidentified_gross_merchandise_sales,
        CAST(
            COALESCE(f.merchandise_cancellation_value, 0) AS DECIMAL(18, 4)
        ) AS merchandise_cancellation_value,
        CAST(
            COALESCE(f.identified_merchandise_cancellation_value, 0) AS DECIMAL(18, 4)
        ) AS identified_merchandise_cancellation_value,
        CAST(
            COALESCE(f.gross_merchandise_sales, 0)
            - COALESCE(f.merchandise_cancellation_value, 0) AS DECIMAL(18, 4)
        ) AS net_merchandise_revenue,
        CAST(
            COALESCE(f.identified_gross_merchandise_sales, 0)
            - COALESCE(f.identified_merchandise_cancellation_value, 0) AS DECIMAL(18, 4)
        ) AS identified_net_merchandise_revenue,
        CAST(
            COALESCE(f.operational_charge_value, 0) AS DECIMAL(18, 4)
        ) AS operational_charge_value,
        CAST(
            COALESCE(f.operational_cancellation_value, 0) AS DECIMAL(18, 4)
        ) AS operational_cancellation_value,
        CAST(
            COALESCE(f.positive_cancel_exception_value, 0) AS DECIMAL(18, 4)
        ) AS positive_cancel_exception_value,
        CAST(
            COALESCE(f.excluded_bad_debt_value, 0) AS DECIMAL(18, 4)
        ) AS excluded_bad_debt_value,
        CAST(COALESCE(f.excluded_test_value, 0) AS DECIMAL(18, 4)) AS excluded_test_value,
        CAST(COALESCE(f.total_fact_line_value, 0) AS DECIMAL(18, 4)) AS total_fact_line_value,
        COALESCE(c.active_qualifying_customers, 0) AS active_qualifying_customers,
        COALESCE(c.new_qualifying_customers, 0) AS new_qualifying_customers,
        COALESCE(c.returning_qualifying_customers, 0) AS returning_qualifying_customers,
        COALESCE(c.in_period_repeat_customers, 0) AS in_period_repeat_customers,
        COALESCE(c.mom_retained_customers, 0) AS mom_retained_customers,
        COALESCE(t.trailing_90d_active_customers, 0) AS trailing_90d_active_customers,
        LAG(COALESCE(c.active_qualifying_customers, 0)) OVER (
            ORDER BY m.period_month
        ) AS prev_month_active_customers
    FROM month_calendar AS m
    LEFT JOIN monthly_fact AS f
      ON m.period_month = f.period_month
    LEFT JOIN monthly_cust_summary AS c
      ON m.period_month = c.period_month
    LEFT JOIN trailing_90d AS t
      ON m.period_month = t.period_month
)
SELECT
    period_month,
    year_month,
    period_start_date,
    period_end_date,
    calendar_days_observed,
    active_trading_days,
    is_partial_period,
    core_line_count,
    commercial_line_count,
    qualifying_line_count,
    unidentified_commercial_line_count,
    commercial_units_sold,
    qualifying_units_sold,
    commercial_order_count,
    qualifying_order_count,
    unidentified_commercial_order_count,
    merchandise_cancellation_line_count,
    merchandise_cancellation_invoice_count,
    total_cancellation_invoice_count,
    gross_merchandise_sales,
    identified_gross_merchandise_sales,
    unidentified_gross_merchandise_sales,
    merchandise_cancellation_value,
    identified_merchandise_cancellation_value,
    net_merchandise_revenue,
    identified_net_merchandise_revenue,
    operational_charge_value,
    operational_cancellation_value,
    positive_cancel_exception_value,
    excluded_bad_debt_value,
    excluded_test_value,
    total_fact_line_value,
    active_qualifying_customers,
    new_qualifying_customers,
    returning_qualifying_customers,
    in_period_repeat_customers,
    mom_retained_customers,
    trailing_90d_active_customers,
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
        CAST(returning_qualifying_customers AS DECIMAL(18, 6))
        / NULLIF(CAST(active_qualifying_customers AS DECIMAL(18, 6)), 0)
        AS DECIMAL(18, 6)
    ) AS returning_customer_share,
    CAST(
        CAST(in_period_repeat_customers AS DECIMAL(18, 6))
        / NULLIF(CAST(active_qualifying_customers AS DECIMAL(18, 6)), 0)
        AS DECIMAL(18, 6)
    ) AS in_period_repeat_customer_share,
    CAST(
        CAST(mom_retained_customers AS DECIMAL(18, 6))
        / NULLIF(CAST(prev_month_active_customers AS DECIMAL(18, 6)), 0)
        AS DECIMAL(18, 6)
    ) AS mom_retention_rate,
    CAST(
        CAST(unidentified_commercial_line_count AS DECIMAL(18, 6))
        / NULLIF(CAST(commercial_line_count AS DECIMAL(18, 6)), 0)
        AS DECIMAL(18, 6)
    ) AS unidentified_commercial_line_share
FROM monthly_joined
ORDER BY period_month;
