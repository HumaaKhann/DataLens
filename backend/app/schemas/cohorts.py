"""Pydantic schemas for Task 7.4 cohort and retention endpoints."""

from __future__ import annotations

from datetime import date

from backend.app.schemas.common import ApiBaseSchema


class CohortRetentionCell(ApiBaseSchema):
    """Single (cohort_month, period_month) observation from mart_cohort_retention_monthly."""

    cohort_month: date
    cohort_year_month: str
    period_month: date
    period_year_month: str
    period_index: int
    is_partial_period: bool
    cohort_size: int
    retained_customers: int
    in_period_repeat_customers: int
    cohort_period_orders: int
    cohort_period_lines: int
    cohort_period_gross_merch_revenue: float
    cohort_retention_rate: float | None
    cohort_period_aov: float | None


class CohortSummaryItem(ApiBaseSchema):
    """Cohort-level baseline metadata and landmark horizon retention rates."""

    cohort_year_month: str
    cohort_month: date
    cohort_size: int
    is_left_censored_launch_cohort: bool
    max_observed_period_index: int
    total_gross_merch_revenue: float
    m1_retention_rate: float | None
    m3_retention_rate: float | None
    m6_retention_rate: float | None
    m12_retention_rate: float | None


class CohortHorizonSummaryItem(ApiBaseSchema):
    """Aggregate weighted retention across observed cohorts at horizon period_index."""

    period_index: int
    cohorts_observed: int
    total_cohort_size: int
    total_retained_customers: int
    weighted_retention_rate: float | None


class CohortRetentionResponse(ApiBaseSchema):
    """Full dense acquisition cohort retention grid with horizon and cohort summaries."""

    cohort_start: str | None
    cohort_end: str | None
    max_period_index: int | None
    include_partial: bool
    exclude_left_censored_2009_12: bool
    left_censored_2009_12_disclosed: bool
    distinct_cohorts: int
    total_cells: int
    returned_cells: int
    truncated: bool
    cohorts: list[CohortSummaryItem]
    horizon_summary: list[CohortHorizonSummaryItem]
    cells: list[CohortRetentionCell]


class CohortDetailResponse(ApiBaseSchema):
    """Trajectory and metadata for one requested YYYY-MM acquisition cohort."""

    summary: CohortSummaryItem
    include_partial: bool
    trajectory: list[CohortRetentionCell]


class MonthlyRetentionPoint(ApiBaseSchema):
    """Monthly active, new, returning, MoM-retained, and trailing-90d active metrics."""

    period_month: date
    year_month: str
    is_partial_period: bool
    active_qualifying_customers: int
    new_qualifying_customers: int
    returning_qualifying_customers: int
    in_period_repeat_customers: int
    mom_retained_customers: int | None
    trailing_90d_active_customers: int
    mom_retention_rate: float | None
    returning_customer_share: float | None
    in_period_repeat_customer_share: float | None


class MonthlyRetentionResponse(ApiBaseSchema):
    """Monthly customer retention and rolling 90-day active series."""

    start_date: date | None
    end_date: date | None
    include_partial: bool
    total_months: int
    items: list[MonthlyRetentionPoint]
