-- Phase 4, Batch 1 (Task 4.5): Identified customer lifetime KPI mart.
-- Grain: 1 row per identified customer_id in core.dim_customer (excludes customer_id IS NULL).
-- Surfaces all three repeat-purchase grains (invoice, event timestamp, calendar date).

CREATE SCHEMA IF NOT EXISTS marts;

CREATE OR REPLACE TABLE marts.mart_customer_lifetime_kpis AS
WITH cutoff_bounds AS (
    SELECT MAX(calendar_date) AS as_of_cutoff_date
    FROM core.fact_invoice_lines
),
cust_fact_agg AS (
    SELECT
        customer_id,
        COUNT(DISTINCT invoice_event_timestamp) FILTER (
            WHERE is_lens2_qualifying_purchase
        ) AS qualifying_event_timestamp_count,
        COUNT(DISTINCT calendar_date) FILTER (
            WHERE is_lens2_qualifying_purchase
        ) AS qualifying_purchase_day_count,
        COALESCE(
            SUM(quantity) FILTER (WHERE is_lens2_qualifying_purchase), 0
        ) AS qualifying_units_purchased,
        MIN(calendar_date) FILTER (WHERE is_lens2_qualifying_purchase) AS first_qualifying_date,
        MAX(calendar_date) FILTER (WHERE is_lens2_qualifying_purchase) AS last_qualifying_date,
        COUNT(*) FILTER (
            WHERE disposition_class = 'cancellation_C_merchandise'
        ) AS merchandise_cancellation_line_count,
        COUNT(DISTINCT invoice) FILTER (
            WHERE disposition_class = 'cancellation_C_merchandise'
        ) AS merchandise_cancellation_invoice_count,
        CAST(
            COALESCE(
                -SUM(line_value) FILTER (
                    WHERE disposition_class = 'cancellation_C_merchandise'
                ),
                0
            ) AS DECIMAL(18, 4)
        ) AS merchandise_cancellation_value,
        COUNT(*) FILTER (WHERE is_operational_charge) AS identified_operational_line_count,
        CAST(
            COALESCE(SUM(line_value) FILTER (WHERE is_operational_charge), 0) AS DECIMAL(18, 4)
        ) AS identified_operational_charge_value
    FROM core.fact_invoice_lines
    WHERE customer_id IS NOT NULL
    GROUP BY customer_id
)
SELECT
    c.customer_id,
    c.is_lens2_qualifying_customer,
    c.primary_qualifying_country,
    c.is_multi_country_customer,
    c.qualifying_paid_multi_country_customer,
    CAST(DATE_TRUNC('month', c.first_qualifying_purchase_at) AS DATE) AS cohort_month,
    c.first_any_transaction_at,
    c.last_any_transaction_at,
    c.first_qualifying_purchase_at,
    c.last_qualifying_purchase_at,
    f.first_qualifying_date,
    f.last_qualifying_date,
    c.qualifying_paid_invoice_count,
    COALESCE(f.qualifying_event_timestamp_count, 0) AS qualifying_event_timestamp_count,
    COALESCE(f.qualifying_purchase_day_count, 0) AS qualifying_purchase_day_count,
    c.qualifying_paid_line_count,
    COALESCE(f.qualifying_units_purchased, 0) AS qualifying_units_purchased,
    c.qualifying_paid_spend,
    CAST(
        c.qualifying_paid_spend / NULLIF(c.qualifying_paid_invoice_count, 0) AS DECIMAL(18, 4)
    ) AS customer_qualifying_aov,
    COALESCE(f.merchandise_cancellation_line_count, 0) AS merchandise_cancellation_line_count,
    COALESCE(
        f.merchandise_cancellation_invoice_count, 0
    ) AS merchandise_cancellation_invoice_count,
    COALESCE(
        f.merchandise_cancellation_value, CAST(0 AS DECIMAL(18, 4))
    ) AS merchandise_cancellation_value,
    CAST(
        c.qualifying_paid_spend - COALESCE(f.merchandise_cancellation_value, 0) AS DECIMAL(18, 4)
    ) AS identified_net_merchandise_revenue,
    COALESCE(f.identified_operational_line_count, 0) AS identified_operational_line_count,
    COALESCE(
        f.identified_operational_charge_value, CAST(0 AS DECIMAL(18, 4))
    ) AS identified_operational_charge_value,
    c.total_deduped_line_count,
    c.cancellation_line_count,
    CASE
        WHEN c.is_lens2_qualifying_customer
         AND f.first_qualifying_date IS NOT NULL
         AND f.last_qualifying_date IS NOT NULL
        THEN CAST(DATE_DIFF('day', f.first_qualifying_date, f.last_qualifying_date) AS BIGINT)
        ELSE NULL
    END AS active_span_days,
    (c.qualifying_paid_invoice_count >= 2) AS is_repeat_customer_invoice,
    (COALESCE(f.qualifying_event_timestamp_count, 0) >= 2) AS is_repeat_customer_timestamp,
    (COALESCE(f.qualifying_purchase_day_count, 0) >= 2) AS is_repeat_customer_day,
    (
        c.is_lens2_qualifying_customer
        AND b.as_of_cutoff_date IS NOT NULL
        AND f.last_qualifying_date BETWEEN CAST(b.as_of_cutoff_date - INTERVAL '89 days' AS DATE)
                                       AND b.as_of_cutoff_date
    ) AS is_active_trailing_90d_at_cutoff,
    b.as_of_cutoff_date
FROM core.dim_customer AS c
LEFT JOIN cust_fact_agg AS f
  ON c.customer_id = f.customer_id
CROSS JOIN cutoff_bounds AS b
ORDER BY c.customer_id;
