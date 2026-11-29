"""Pydantic schemas for Task 7.3 revenue time-series & seasonality endpoints."""

from __future__ import annotations

from datetime import date
from typing import Literal

from backend.app.schemas.common import ApiBaseSchema


class RevenueTimeseriesPoint(ApiBaseSchema):
    """Single monthly or daily commercial KPI point from Phase 4 marts."""

    period_date: date
    year_month: str
    is_partial_period: bool
    commercial_line_count: int
    qualifying_line_count: int
    commercial_order_count: int
    qualifying_order_count: int
    unidentified_commercial_order_count: int
    merchandise_cancellation_invoice_count: int
    active_qualifying_customers: int
    gross_merchandise_sales: float
    identified_gross_merchandise_sales: float
    unidentified_gross_merchandise_sales: float
    merchandise_cancellation_value: float
    net_merchandise_revenue: float
    merchandise_cancellation_rate: float | None
    lens1_merchandise_aov: float | None
    lens2_qualifying_aov: float | None
    unidentified_commercial_line_share: float | None
    # Daily calendar metadata (populated when granularity == "daily")
    day_of_week: int | None = None
    day_name: str | None = None
    has_commercial_transactions: bool | None = None
    closure_reason: str | None = None
    # Monthly customer/retention context (populated when granularity == "monthly")
    mom_retention_rate: float | None = None
    trailing_90d_active_customers: int | None = None


class RevenueTotalsSummary(ApiBaseSchema):
    """Additive period totals reconciled across returned timeseries observations."""

    total_commercial_orders: int
    total_qualifying_orders: int
    total_unidentified_orders: int
    total_gross_merchandise_sales: float
    total_identified_gross_merchandise_sales: float
    total_unidentified_gross_merchandise_sales: float
    total_merchandise_cancellation_value: float
    total_net_merchandise_revenue: float
    period_cancellation_rate: float | None
    period_lens1_aov: float | None
    period_lens2_aov: float | None


class RevenueTimeseriesResponse(ApiBaseSchema):
    """Filtered monthly or daily revenue response."""

    granularity: Literal["monthly", "daily"]
    start_date: date | None
    end_date: date | None
    include_partial: bool
    active_trading_days_only: bool
    total_points: int
    partial_points_included: int
    totals: RevenueTotalsSummary
    items: list[RevenueTimeseriesPoint]


class WeekdayRevenueMetric(ApiBaseSchema):
    """Average open-day commercial performance by weekday across full months."""

    day_of_week: int
    day_name: str
    calendar_days: int
    active_days: int
    gross_merchandise_sales: float
    avg_gms_per_open_day: float | None
    commercial_order_count: int


class RevenueSeasonalityResponse(ApiBaseSchema):
    """Full-month YoY and weekday seasonality summary anchored to Phase 5 Task 5.2."""

    full_months_count: int
    partial_months_count: int
    jan_nov_2010_gms: float
    jan_nov_2011_gms: float
    jan_nov_yoy_gms_change: float
    jan_nov_yoy_gms_pct: float | None
    jan_nov_2010_orders: int
    jan_nov_2011_orders: int
    q4_sep_nov_2010_gms: float
    q4_sep_nov_2011_gms: float
    peak_month: str | None
    peak_month_gms: float | None
    trough_full_month: str | None
    trough_full_month_gms: float | None
    weekday_breakdown: list[WeekdayRevenueMetric]
