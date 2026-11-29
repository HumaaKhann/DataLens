"""Pydantic schemas for Task 7.3 executive overview endpoints."""

from __future__ import annotations

from datetime import date, datetime

from backend.app.schemas.common import ApiBaseSchema


class OverviewResponse(ApiBaseSchema):
    """Executive commercial overview sourced directly from Phase 4 marts."""

    summary_scope: str
    min_calendar_date: date
    max_calendar_date: date
    max_invoice_timestamp: datetime
    calendar_day_count: int
    active_trading_day_count: int
    partial_final_day_disclosed: bool
    latest_mart_refresh_run_id: str | None
    latest_mart_refresh_at_utc: datetime | None

    # Line & order volumes
    deduped_fact_lines: int
    commercial_line_count: int
    qualifying_line_count: int
    unidentified_commercial_line_count: int
    nominal_price_line_count: int
    commercial_order_count: int
    qualifying_order_count: int
    unidentified_commercial_order_count: int
    merchandise_cancellation_invoice_count: int
    total_cancellation_invoice_count: int

    # Customer counts
    identified_customer_count: int
    qualifying_customer_count: int
    repeat_qualifying_customers: int
    single_order_qualifying_customers: int
    trailing_90d_active_customers_at_cutoff: int

    # Revenue & cancellation attribution (GBP)
    gross_merchandise_sales: float
    identified_gross_merchandise_sales: float
    unidentified_gross_merchandise_sales: float
    merchandise_cancellation_value: float
    identified_merchandise_cancellation_value: float
    net_merchandise_revenue: float
    identified_net_merchandise_revenue: float

    # Operational & excluded ledger reconciliation (GBP)
    operational_charge_value: float
    operational_cancellation_value: float
    positive_cancel_exception_value: float
    excluded_bad_debt_value: float
    excluded_test_value: float
    total_fact_line_value: float

    # Rates & ratios
    merchandise_cancellation_rate: float | None
    identified_merchandise_cancellation_rate: float | None
    lens1_merchandise_aov: float | None
    lens2_qualifying_aov: float | None
    lifetime_repeat_purchase_rate: float | None
    repeat_order_share: float | None
    unidentified_commercial_line_share: float | None
    unidentified_commercial_value_share: float | None
