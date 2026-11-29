"""Task 7.6 product performance and cancellation-exposure routes."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query

from backend.app.dependencies import get_analytics_repository
from backend.app.repositories import AnalyticsRepository
from backend.app.schemas import (
    ErrorResponse,
    ProductDetailResponse,
    ProductListResponse,
    ProductReturnsSummaryResponse,
)
from backend.app.schemas.common import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from backend.core.config import Settings, get_settings

router = APIRouter(
    prefix="/products",
    tags=["products"],
    responses={
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)


@router.get("", response_model=ProductListResponse)
def list_products(
    repo: Annotated[AnalyticsRepository, Depends(get_analytics_repository)],
    settings: Annotated[Settings, Depends(get_settings)],
    merchandise_only: Annotated[
        bool,
        Query(description="Restrict to confirmed merchandise SKUs vs all canonical StockCodes."),
    ] = True,
    search: Annotated[
        str | None,
        Query(min_length=1, max_length=60, description="Case-insensitive SKU/description search."),
    ] = None,
    start_date: Annotated[
        date | None,
        Query(description="Inclusive start transaction calendar date (YYYY-MM-DD)."),
    ] = None,
    end_date: Annotated[
        date | None,
        Query(description="Inclusive end transaction calendar date (YYYY-MM-DD)."),
    ] = None,
    min_paid_lines: Annotated[
        int,
        Query(ge=0, description="Minimum Lens 1 paid commercial line count."),
    ] = 0,
    min_gms: Annotated[
        float | None,
        Query(
            ge=0.0,
            allow_inf_nan=False,
            description="Minimum gross merchandise sales (GBP).",
        ),
    ] = None,
    negative_net_only: Annotated[
        bool,
        Query(description="Restrict to SKUs where C-cancellation value exceeds GMS."),
    ] = False,
    sort_by: Annotated[
        Literal[
            "gms",
            "net_revenue",
            "cancel_value",
            "cancel_to_gross_ratio",
            "paid_units",
            "paid_lines",
            "stock_code",
        ],
        Query(description="Allowlisted SKU sort column."),
    ] = "gms",
    sort_order: Annotated[
        Literal["asc", "desc"],
        Query(description="Sort direction ('asc' or 'desc')."),
    ] = "desc",
    page: Annotated[int, Query(ge=1, description="1-based result page index.")] = 1,
    page_size: Annotated[
        int,
        Query(ge=1, le=MAX_PAGE_SIZE, description="Page size (1..500)."),
    ] = DEFAULT_PAGE_SIZE,
) -> ProductListResponse:
    """Return paginated SKU commercial sales and C-cancellation exposure metrics."""
    return repo.get_products(
        merchandise_only=merchandise_only,
        search=search,
        start_date=start_date,
        end_date=end_date,
        min_paid_lines=min_paid_lines,
        min_gms=min_gms,
        negative_net_only=negative_net_only,
        sort_by=sort_by,
        sort_order=sort_order,
        page=page,
        page_size=page_size,
        max_rows=settings.default_max_query_rows,
    )


@router.get("/returns/summary", response_model=ProductReturnsSummaryResponse)
def get_product_returns_summary(
    repo: Annotated[AnalyticsRepository, Depends(get_analytics_repository)],
    min_lines: Annotated[
        int,
        Query(ge=1, le=10000, description="Volume-filter paid line threshold."),
    ] = 20,
    min_gms: Annotated[
        float,
        Query(
            ge=0.0,
            allow_inf_nan=False,
            description="Volume-filter GMS threshold (GBP).",
        ),
    ] = 1000.0,
    include_partial_monthly: Annotated[
        bool,
        Query(description="Include partial 2011-12 month in monthly return trend."),
    ] = True,
) -> ProductReturnsSummaryResponse:
    """Return Phase 5 Task 5.6 SKU return/cancellation exposure, category bridge & trend."""
    return repo.get_product_returns_summary(
        min_lines=min_lines,
        min_gms=min_gms,
        include_partial_monthly=include_partial_monthly,
    )


@router.get("/{stock_code}", response_model=ProductDetailResponse)
def get_product_detail(
    repo: Annotated[AnalyticsRepository, Depends(get_analytics_repository)],
    stock_code: Annotated[
        str,
        Path(
            min_length=1,
            max_length=32,
            pattern=r"^[A-Za-z0-9_.\-/]+$",
            description="Canonical StockCode identifier.",
        ),
    ],
) -> ProductDetailResponse:
    """Return SKU taxonomy metadata, lifetime metrics, and monthly performance series."""
    return repo.get_product_detail(stock_code)
