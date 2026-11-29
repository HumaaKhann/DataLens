"""Task 7.3 revenue timeseries and seasonality routes."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from backend.app.dependencies import get_analytics_repository
from backend.app.repositories import AnalyticsRepository
from backend.app.schemas import (
    ErrorResponse,
    RevenueSeasonalityResponse,
    RevenueTimeseriesResponse,
)
from backend.core.config import Settings, get_settings

router = APIRouter(
    prefix="/revenue",
    tags=["revenue"],
    responses={
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)


@router.get("/timeseries", response_model=RevenueTimeseriesResponse)
def get_revenue_timeseries(
    repo: Annotated[AnalyticsRepository, Depends(get_analytics_repository)],
    settings: Annotated[Settings, Depends(get_settings)],
    granularity: Annotated[
        Literal["monthly", "daily"],
        Query(description="Time grain: 'monthly' or 'daily'."),
    ] = "monthly",
    start_date: Annotated[
        date | None,
        Query(description="Inclusive start date filter (YYYY-MM-DD)."),
    ] = None,
    end_date: Annotated[
        date | None,
        Query(description="Inclusive end date filter (YYYY-MM-DD)."),
    ] = None,
    include_partial: Annotated[
        bool,
        Query(description="Include partial-period observations (e.g. 2011-12)."),
    ] = True,
    active_trading_days_only: Annotated[
        bool,
        Query(description="When granularity='daily', omit closed calendar days."),
    ] = False,
) -> RevenueTimeseriesResponse:
    """Return monthly or daily commercial revenue, cancellations, AOV, and active counts."""
    return repo.get_revenue_timeseries(
        granularity=granularity,
        start_date=start_date,
        end_date=end_date,
        include_partial=include_partial,
        active_trading_days_only=active_trading_days_only,
        max_rows=settings.default_max_query_rows,
    )


@router.get("/seasonality", response_model=RevenueSeasonalityResponse)
def get_revenue_seasonality(
    repo: Annotated[AnalyticsRepository, Depends(get_analytics_repository)],
) -> RevenueSeasonalityResponse:
    """Return full-month YoY and weekday commercial seasonality summary (Phase 5 Task 5.2)."""
    return repo.get_revenue_seasonality()
