"""Task 7.5 customer listing and lifetime detail routes."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query

from backend.app.dependencies import get_analytics_repository
from backend.app.repositories import AnalyticsRepository
from backend.app.schemas import (
    CustomerDetailResponse,
    CustomerListResponse,
    ErrorResponse,
)
from backend.app.schemas.common import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from backend.core.config import Settings, get_settings

router = APIRouter(
    prefix="/customers",
    tags=["customers"],
    responses={
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)


@router.get("", response_model=CustomerListResponse)
def list_customers(
    repo: Annotated[AnalyticsRepository, Depends(get_analytics_repository)],
    settings: Annotated[Settings, Depends(get_settings)],
    qualifying_only: Annotated[
        bool,
        Query(
            description=(
                "Restrict to Lens 2 qualifying buyers (>= 1 paid merchandise purchase) "
                "rather than all identified customer IDs."
            )
        ),
    ] = True,
    country: Annotated[
        str | None,
        Query(min_length=1, max_length=100, description="Exact primary_qualifying_country match."),
    ] = None,
    rfm_segment: Annotated[
        str | None,
        Query(min_length=1, max_length=100, description="Exact Phase 5 RFM segment label match."),
    ] = None,
    repeat_only: Annotated[
        bool | None,
        Query(description="Filter by repeat-buyer status (distinct qualifying invoices >= 2)."),
    ] = None,
    active_trailing_90d: Annotated[
        bool | None,
        Query(description="Filter by trailing 90-day activity status at dataset cutoff."),
    ] = None,
    min_spend: Annotated[
        float | None,
        Query(
            ge=0.0,
            allow_inf_nan=False,
            description="Inclusive minimum Lens 2 qualifying spend (GBP).",
        ),
    ] = None,
    max_spend: Annotated[
        float | None,
        Query(
            ge=0.0,
            allow_inf_nan=False,
            description="Inclusive maximum Lens 2 qualifying spend (GBP).",
        ),
    ] = None,
    sort_by: Annotated[
        Literal[
            "qualifying_paid_spend",
            "qualifying_paid_invoice_count",
            "recency_days",
            "identified_net_merchandise_revenue",
            "customer_id",
        ],
        Query(description="Allowlisted customer sort column."),
    ] = "qualifying_paid_spend",
    sort_order: Annotated[
        Literal["asc", "desc"],
        Query(description="Sort direction ('asc' or 'desc')."),
    ] = "desc",
    page: Annotated[int, Query(ge=1, description="1-based result page index.")] = 1,
    page_size: Annotated[
        int,
        Query(ge=1, le=MAX_PAGE_SIZE, description="Page size (1..500)."),
    ] = DEFAULT_PAGE_SIZE,
) -> CustomerListResponse:
    """Return paginated non-PII customer analytics joined with Phase 5 RFM assignments."""
    return repo.get_customers(
        qualifying_only=qualifying_only,
        country=country,
        rfm_segment=rfm_segment,
        repeat_only=repeat_only,
        active_trailing_90d=active_trailing_90d,
        min_spend=min_spend,
        max_spend=max_spend,
        sort_by=sort_by,
        sort_order=sort_order,
        page=page,
        page_size=page_size,
        max_rows=settings.default_max_query_rows,
    )


@router.get("/{customer_id}", response_model=CustomerDetailResponse)
def get_customer_detail(
    repo: Annotated[AnalyticsRepository, Depends(get_analytics_repository)],
    customer_id: Annotated[int, Path(ge=1, description="Identified numerical Customer ID.")],
) -> CustomerDetailResponse:
    """Return non-PII lifetime KPIs and RFM scores (if qualifying) for one customer_id."""
    return repo.get_customer_detail(customer_id)
