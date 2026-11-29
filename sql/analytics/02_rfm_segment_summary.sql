-- Phase 5, Batch 1 (Task 5.4): Aggregated RFM segment summary mart.
-- Grain: 1 row per rfm_segment derived from marts.mart_rfm_customer_segments.
-- Uses explicit DECIMAL casting and NULLIF zero-denominator protection and handles empty tables cleanly.

CREATE SCHEMA IF NOT EXISTS marts;

CREATE OR REPLACE TABLE marts.mart_rfm_segment_summary AS
WITH totals AS (
    SELECT
        COUNT(*) AS total_customers,
        CAST(COALESCE(SUM(monetary_spend), 0) AS DECIMAL(18, 4)) AS total_spend,
        COALESCE(SUM(frequency_orders), 0) AS total_orders
    FROM marts.mart_rfm_customer_segments
)
SELECT
    s.rfm_segment,
    COUNT(*) AS customer_count,
    CAST(
        CAST(COUNT(*) AS DECIMAL(18, 6))
        / NULLIF(CAST(MAX(t.total_customers) AS DECIMAL(18, 6)), 0)
        AS DECIMAL(18, 6)
    ) AS customer_share,
    COALESCE(SUM(s.frequency_orders), 0) AS total_qualifying_orders,
    CAST(
        CAST(COALESCE(SUM(s.frequency_orders), 0) AS DECIMAL(18, 6))
        / NULLIF(CAST(MAX(t.total_orders) AS DECIMAL(18, 6)), 0)
        AS DECIMAL(18, 6)
    ) AS order_share,
    CAST(COALESCE(SUM(s.monetary_spend), 0) AS DECIMAL(18, 4)) AS total_monetary_spend,
    CAST(
        CAST(COALESCE(SUM(s.monetary_spend), 0) AS DECIMAL(18, 6))
        / NULLIF(CAST(MAX(t.total_spend) AS DECIMAL(18, 6)), 0)
        AS DECIMAL(18, 6)
    ) AS spend_share,
    MIN(s.recency_days) AS min_recency_days,
    CAST(AVG(s.recency_days) AS DECIMAL(18, 2)) AS avg_recency_days,
    CAST(MEDIAN(s.recency_days) AS DECIMAL(18, 2)) AS median_recency_days,
    MAX(s.recency_days) AS max_recency_days,
    MIN(s.frequency_orders) AS min_frequency_orders,
    CAST(AVG(s.frequency_orders) AS DECIMAL(18, 2)) AS avg_frequency_orders,
    CAST(MEDIAN(s.frequency_orders) AS DECIMAL(18, 2)) AS median_frequency_orders,
    MAX(s.frequency_orders) AS max_frequency_orders,
    CAST(MIN(s.monetary_spend) AS DECIMAL(18, 4)) AS min_monetary_spend,
    CAST(AVG(s.monetary_spend) AS DECIMAL(18, 4)) AS avg_monetary_spend,
    CAST(MEDIAN(s.monetary_spend) AS DECIMAL(18, 4)) AS median_monetary_spend,
    CAST(MAX(s.monetary_spend) AS DECIMAL(18, 4)) AS max_monetary_spend,
    COUNT(*) FILTER (WHERE s.is_active_trailing_90d_at_cutoff) AS trailing_90d_active_customers,
    COUNT(*) FILTER (WHERE s.frequency_orders = 1) AS single_order_customers
FROM marts.mart_rfm_customer_segments AS s
CROSS JOIN totals AS t
GROUP BY s.rfm_segment
ORDER BY total_monetary_spend DESC, s.rfm_segment ASC;
