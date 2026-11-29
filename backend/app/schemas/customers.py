"""Pydantic schemas for Task 7.5 customer and RFM endpoints."""

from __future__ import annotations

from datetime import date, datetime

from backend.app.schemas.common import ApiBaseSchema, PaginationMeta


class CustomerListItem(ApiBaseSchema):
    """Non-PII customer-level lifetime & RFM metrics row."""

    customer_id: int
    is_lens2_qualifying_customer: bool
    primary_qualifying_country: str | None
    cohort_month: date | None
    first_qualifying_date: date | None
    last_qualifying_date: date | None
    recency_days: int | None
    qualifying_paid_invoice_count: int
    qualifying_paid_line_count: int
    qualifying_units_purchased: int
    qualifying_paid_spend: float
    customer_qualifying_aov: float | None
    merchandise_cancellation_invoice_count: int
    merchandise_cancellation_value: float
    identified_net_merchandise_revenue: float
    active_span_days: int | None
    is_repeat_customer_invoice: bool
    is_active_trailing_90d_at_cutoff: bool
    rfm_segment: str | None = None
    r_score: int | None = None
    f_score: int | None = None
    m_score: int | None = None
    rfm_score_sum: int | None = None
    rfm_code: str | None = None


class CustomerListResponse(ApiBaseSchema):
    """Paginated customer directory with filter summary."""

    qualifying_only: bool
    country: str | None
    rfm_segment: str | None
    repeat_only: bool | None
    active_trailing_90d: bool | None
    min_spend: float | None
    max_spend: float | None
    sort_by: str
    sort_order: str
    pagination: PaginationMeta
    items: list[CustomerListItem]


class CustomerRfmInfo(ApiBaseSchema):
    """RFM behavioral scoring and segment assignment (present for Lens 2 buyers)."""

    recency_days: int
    frequency_orders: int
    frequency_timestamps: int
    monetary_spend: float
    r_score: int
    f_score: int
    m_score: int
    rfm_score_sum: int
    rfm_code: str
    rfm_segment: str
    monetary_share_of_lens2: float | None


class CustomerDetailResponse(ApiBaseSchema):
    """Non-PII customer lifetime summary plus optional Lens 2 RFM details."""

    customer_id: int
    is_lens2_qualifying_customer: bool
    primary_qualifying_country: str | None
    is_multi_country_customer: bool
    qualifying_paid_multi_country_customer: bool
    cohort_month: date | None
    first_any_transaction_at: datetime | None
    last_any_transaction_at: datetime | None
    first_qualifying_purchase_at: datetime | None
    last_qualifying_purchase_at: datetime | None
    first_qualifying_date: date | None
    last_qualifying_date: date | None
    as_of_cutoff_date: date
    qualifying_paid_invoice_count: int
    qualifying_event_timestamp_count: int
    qualifying_purchase_day_count: int
    qualifying_paid_line_count: int
    qualifying_units_purchased: int
    qualifying_paid_spend: float
    customer_qualifying_aov: float | None
    merchandise_cancellation_line_count: int
    merchandise_cancellation_invoice_count: int
    merchandise_cancellation_value: float
    identified_net_merchandise_revenue: float
    identified_operational_line_count: int
    identified_operational_charge_value: float
    total_deduped_line_count: int
    cancellation_line_count: int
    active_span_days: int | None
    is_repeat_customer_invoice: bool
    is_repeat_customer_timestamp: bool
    is_repeat_customer_day: bool
    is_active_trailing_90d_at_cutoff: bool
    rfm: CustomerRfmInfo | None = None


class RfmSegmentSummaryItem(ApiBaseSchema):
    """Single behavioral segment summary from mart_rfm_segment_summary."""

    rfm_segment: str
    customer_count: int
    customer_share: float | None
    total_qualifying_orders: int
    order_share: float | None
    total_monetary_spend: float
    spend_share: float | None
    min_recency_days: int
    avg_recency_days: float | None
    median_recency_days: float | None
    max_recency_days: int
    min_frequency_orders: int
    avg_frequency_orders: float | None
    median_frequency_orders: float | None
    max_frequency_orders: int
    min_monetary_spend: float
    avg_monetary_spend: float | None
    median_monetary_spend: float | None
    max_monetary_spend: float
    trailing_90d_active_customers: int
    single_order_customers: int


class RfmSummaryResponse(ApiBaseSchema):
    """Complete Phase 5 Task 5.4 RFM segment breakdown over Lens 2 buyers."""

    qualifying_customer_count: int
    excluded_non_qualifying_identified_count: int
    total_qualifying_orders: int
    total_qualifying_spend: float
    segment_count: int
    segments: list[RfmSegmentSummaryItem]
