-- Phase 5, Batch 1 (Task 5.4): Customer-level deterministic RFM segmentation mart.
-- Grain: 1 row per Lens 2 qualifying customer in marts.mart_customer_lifetime_kpis.
-- Excludes 90 non-qualifying customers and customer_id IS NULL guest transactions.
-- Scoring uses tie-invariant integer quantile binning: equal raw metrics always get equal scores.

CREATE SCHEMA IF NOT EXISTS marts;

CREATE OR REPLACE TABLE marts.mart_rfm_customer_segments AS
WITH rfm_base AS (
    SELECT
        customer_id,
        primary_qualifying_country,
        cohort_month,
        first_qualifying_date,
        last_qualifying_date,
        as_of_cutoff_date,
        CAST(DATE_DIFF('day', last_qualifying_date, as_of_cutoff_date) AS BIGINT) AS recency_days,
        qualifying_paid_invoice_count AS frequency_orders,
        qualifying_event_timestamp_count AS frequency_timestamps,
        qualifying_paid_line_count AS qualifying_lines,
        qualifying_units_purchased AS qualifying_units,
        qualifying_paid_spend AS monetary_spend,
        customer_qualifying_aov,
        merchandise_cancellation_value,
        identified_net_merchandise_revenue,
        active_span_days,
        is_repeat_customer_invoice,
        is_active_trailing_90d_at_cutoff
    FROM marts.mart_customer_lifetime_kpis
    WHERE is_lens2_qualifying_customer
      AND last_qualifying_date IS NOT NULL
      AND as_of_cutoff_date IS NOT NULL
),
rfm_scored AS (
    SELECT
        *,
        CAST(
            1 + ((RANK() OVER (ORDER BY recency_days DESC) - 1) * 5) // COUNT(*) OVER ()
            AS INTEGER
        ) AS r_score,
        CAST(
            1 + ((RANK() OVER (ORDER BY frequency_orders ASC) - 1) * 5) // COUNT(*) OVER ()
            AS INTEGER
        ) AS f_score,
        CAST(
            1 + ((RANK() OVER (ORDER BY monetary_spend ASC) - 1) * 5) // COUNT(*) OVER ()
            AS INTEGER
        ) AS m_score,
        CAST(
            CAST(monetary_spend AS DECIMAL(18, 6))
            / NULLIF(CAST(SUM(monetary_spend) OVER () AS DECIMAL(18, 6)), 0)
            AS DECIMAL(18, 6)
        ) AS monetary_share_of_lens2
    FROM rfm_base
)
SELECT
    customer_id,
    primary_qualifying_country,
    cohort_month,
    first_qualifying_date,
    last_qualifying_date,
    as_of_cutoff_date,
    recency_days,
    frequency_orders,
    frequency_timestamps,
    qualifying_lines,
    qualifying_units,
    monetary_spend,
    customer_qualifying_aov,
    merchandise_cancellation_value,
    identified_net_merchandise_revenue,
    active_span_days,
    is_repeat_customer_invoice,
    is_active_trailing_90d_at_cutoff,
    r_score,
    f_score,
    m_score,
    (r_score + f_score + m_score) AS rfm_score_sum,
    CONCAT(CAST(r_score AS VARCHAR), CAST(f_score AS VARCHAR), CAST(m_score AS VARCHAR))
        AS rfm_code,
    CASE
        WHEN r_score >= 4 AND f_score >= 4 AND m_score >= 4
            THEN 'High-Recency, High-Frequency, High-Spend'
        WHEN r_score >= 4 AND f_score >= 2
            THEN 'High-Recency, Repeat Multi-Order'
        WHEN r_score >= 4 AND f_score = 1
            THEN 'Recent Single-Order'
        WHEN r_score = 3 AND f_score >= 2
            THEN 'Moderate-Recency Repeat'
        WHEN r_score <= 2 AND (f_score >= 4 OR m_score >= 4)
            THEN 'Lower-Recency, High-Historical-Activity'
        WHEN r_score <= 2 AND f_score BETWEEN 2 AND 3 AND m_score <= 3
            THEN 'Lower-Recency Repeat'
        ELSE 'Older / Mid-Recency Single-Order'
    END AS rfm_segment,
    monetary_share_of_lens2
FROM rfm_scored
ORDER BY monetary_spend DESC, customer_id ASC;
