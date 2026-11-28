-- Phase 4, Batch 1 (Task 4.5): Monthly Lens 2 acquisition cohort retention mart.
-- Grain: (cohort_month, period_month) for all observed periods >= cohort_month.
-- Dense cohort-period grid preserves zero-retention cells cleanly with zero join fan-out.

CREATE SCHEMA IF NOT EXISTS marts;

CREATE OR REPLACE TABLE marts.mart_cohort_retention_monthly AS
WITH observed_months AS (
    SELECT
        CAST(DATE_TRUNC('month', calendar_date) AS DATE) AS period_month,
        STRFTIME(MIN(calendar_date), '%Y-%m') AS period_year_month,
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
qualifying_cohorts AS (
    SELECT
        customer_id,
        CAST(DATE_TRUNC('month', first_qualifying_purchase_at) AS DATE) AS cohort_month
    FROM core.dim_customer
    WHERE is_lens2_qualifying_customer
      AND first_qualifying_purchase_at IS NOT NULL
),
cohort_sizes AS (
    SELECT
        cohort_month,
        STRFTIME(cohort_month, '%Y-%m') AS cohort_year_month,
        COUNT(*) AS cohort_size
    FROM qualifying_cohorts
    GROUP BY cohort_month
),
cust_period_agg AS (
    SELECT
        q.cohort_month,
        CAST(DATE_TRUNC('month', f.calendar_date) AS DATE) AS period_month,
        f.customer_id,
        COUNT(DISTINCT f.invoice) AS customer_period_orders,
        COUNT(*) AS customer_period_lines,
        CAST(SUM(f.line_value) AS DECIMAL(18, 4)) AS customer_period_revenue
    FROM core.fact_invoice_lines AS f
    INNER JOIN qualifying_cohorts AS q
       ON f.customer_id = q.customer_id
    WHERE f.is_lens2_qualifying_purchase
    GROUP BY
        q.cohort_month,
        CAST(DATE_TRUNC('month', f.calendar_date) AS DATE),
        f.customer_id
),
cohort_period_agg AS (
    SELECT
        cohort_month,
        period_month,
        COUNT(*) AS retained_customers,
        COUNT(*) FILTER (WHERE customer_period_orders >= 2) AS in_period_repeat_customers,
        SUM(customer_period_orders) AS cohort_period_orders,
        SUM(customer_period_lines) AS cohort_period_lines,
        CAST(SUM(customer_period_revenue) AS DECIMAL(18, 4)) AS cohort_period_gross_merch_revenue
    FROM cust_period_agg
    GROUP BY cohort_month, period_month
)
SELECT
    cs.cohort_month,
    cs.cohort_year_month,
    om.period_month,
    om.period_year_month,
    CAST(DATE_DIFF('month', cs.cohort_month, om.period_month) AS BIGINT) AS period_index,
    om.is_partial_period,
    cs.cohort_size,
    COALESCE(cpa.retained_customers, 0) AS retained_customers,
    COALESCE(cpa.in_period_repeat_customers, 0) AS in_period_repeat_customers,
    COALESCE(cpa.cohort_period_orders, 0) AS cohort_period_orders,
    COALESCE(cpa.cohort_period_lines, 0) AS cohort_period_lines,
    COALESCE(
        cpa.cohort_period_gross_merch_revenue, CAST(0 AS DECIMAL(18, 4))
    ) AS cohort_period_gross_merch_revenue,
    CAST(
        CAST(COALESCE(cpa.retained_customers, 0) AS DECIMAL(18, 6))
        / NULLIF(CAST(cs.cohort_size AS DECIMAL(18, 6)), 0)
        AS DECIMAL(18, 6)
    ) AS cohort_retention_rate,
    CAST(
        COALESCE(cpa.cohort_period_gross_merch_revenue, 0)
        / NULLIF(COALESCE(cpa.cohort_period_orders, 0), 0) AS DECIMAL(18, 4)
    ) AS cohort_period_aov
FROM cohort_sizes AS cs
INNER JOIN observed_months AS om
   ON om.period_month >= cs.cohort_month
LEFT JOIN cohort_period_agg AS cpa
  ON cs.cohort_month = cpa.cohort_month
 AND om.period_month = cpa.period_month
ORDER BY cs.cohort_month, om.period_month;
