"""Pydantic schemas for Task 7.6 product performance and return/cancellation endpoints."""

from __future__ import annotations

from datetime import date

from backend.app.schemas.common import ApiBaseSchema, PaginationMeta


class ProductListItem(ApiBaseSchema):
    """SKU-level commercial sales and C-cancellation exposure metrics."""

    stock_code: str
    stock_code_category: str
    is_confirmed_merchandise: bool
    description: str | None
    paid_lines: int
    paid_orders: int
    paid_units: int
    gms: float
    cancel_lines: int
    cancel_invoices: int
    cancel_units: int
    cancel_value: float
    net_revenue: float
    cancel_to_gross_ratio: float | None
    unidentified_gms_share: float | None
    writeoff_lines: int


class ProductListResponse(ApiBaseSchema):
    """Paginated SKU catalog metrics filtered cleanly by category, date & thresholds."""

    merchandise_only: bool
    search: str | None
    start_date: date | None
    end_date: date | None
    min_paid_lines: int
    min_gms: float | None
    negative_net_only: bool
    sort_by: str
    sort_order: str
    pagination: PaginationMeta
    items: list[ProductListItem]


class ProductMonthlyPoint(ApiBaseSchema):
    """Monthly commercial & cancellation trajectory for a single StockCode."""

    period_month: date
    year_month: str
    paid_lines: int
    paid_orders: int
    paid_units: int
    gms: float
    cancel_lines: int
    cancel_invoices: int
    cancel_value: float
    net_revenue: float


class ProductDetailResponse(ApiBaseSchema):
    """Detailed SKU classification, lifetime performance, and monthly trend."""

    stock_code: str
    stock_code_category: str
    is_confirmed_merchandise: bool
    description: str | None
    operational_description: str | None
    description_variant_count: int
    raw_code_variants: int
    paid_lines: int
    paid_orders: int
    paid_units: int
    gms: float
    gms_share: float | None
    cancel_lines: int
    cancel_invoices: int
    cancel_units: int
    cancel_value: float
    net_revenue: float
    cancel_to_gross_ratio: float | None
    unidentified_gms_share: float | None
    writeoff_lines: int
    first_seen_date: date | None
    last_seen_date: date | None
    terminology_note: str
    monthly_series: list[ProductMonthlyPoint]


class SkuCategoryAuditItem(ApiBaseSchema):
    """StockCode taxonomy category reconciliation isolating merchandise from non-merch."""

    stock_code_category: str
    sku_count: int
    merch_paid_lines: int
    merch_gms: float
    merch_cancel_lines: int
    merch_cancel_val: float
    oper_paid_lines: int
    oper_paid_val: float
    oper_cancel_lines: int
    oper_cancel_val: float
    zero_price_writeoff_lines: int
    bad_debt_lines: int
    test_lines: int


class ReturnTrendMonthlyPoint(ApiBaseSchema):
    """Monthly Lens 1 merchandise cancellation value & rate series."""

    period_month: date
    year_month: str
    is_partial_period: bool
    gross_merchandise_sales: float
    merchandise_cancellation_value: float
    net_merchandise_revenue: float
    merchandise_cancellation_rate: float | None
    merchandise_cancellation_invoice_count: int


class ProductReturnsSummaryResponse(ApiBaseSchema):
    """Consolidated Phase 5 Task 5.6 SKU performance & cancellation-exposure report."""

    total_canonical_skus: int
    confirmed_merchandise_skus: int
    paid_confirmed_merchandise_skus: int
    cancel_or_zero_only_merchandise_skus: int
    cancellation_exposed_merchandise_skus: int
    negative_net_merchandise_skus: int
    non_merchandise_canonical_skus: int
    merchandise_gms: float
    merchandise_cancel_value: float
    merchandise_net_revenue: float
    merchandise_cancel_to_gross_ratio: float | None
    top2_wholesale_cancel_value: float
    top2_wholesale_cancel_share: float | None
    cancel_value_excl_top2: float
    cancel_ratio_excl_top2: float | None
    sku_gms_gini: float | None
    sku_unit_gini: float | None
    top_10_sku_gms_share: float | None
    volume_filter_min_lines: int
    volume_filter_min_gms: float
    volume_filtered_sku_count: int
    terminology_limitation_note: str
    category_reconciliation: list[SkuCategoryAuditItem]
    top_revenue_skus: list[ProductListItem]
    top_cancellation_skus: list[ProductListItem]
    top_volume_filtered_cancel_ratio_skus: list[ProductListItem]
    monthly_return_trend: list[ReturnTrendMonthlyPoint]
