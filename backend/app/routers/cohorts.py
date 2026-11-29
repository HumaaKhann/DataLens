"""Task 7.4 cohort and retention routes."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from backend.app.dependencies import get_analytics_repository
from backend.app.repositories import AnalyticsRepository
from backend.app.schemas import (
    CohortDetailResponse,
    CohortRetentionResponse,
    ErrorResponse,
    MonthlyRetentionResponse,
)
from backend.core.config import Settings, get_settings

_YEAR_MONTH_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"

router = APIRouter(
    prefix="/cohorts",
    tags=["cohorts"],
    responses={
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)


@router.get("/retention", response_model=CohortRetentionResponse)
def get_cohort_retention(
    repo: Annotated[AnalyticsRepository, Depends(get_analytics_repository)],
    settings: Annotated[Settings, Depends(get_settings)],
    cohort_start: Annotated[
        str | None,
        Query(pattern=_YEAR_MONTH_PATTERN, description="Inclusive start cohort (YYYY-MM)."),
    ] = None,
    cohort_end: Annotated[
        str | None,
        Query(pattern=_YEAR_MONTH_PATTERN, description="Inclusive end cohort (YYYY-MM)."),
    ] = None,
    max_period_index: Annotated[
        int | None,
        Query(ge=0, le=60, description="Maximum months since first qualifying purchase (M0..Mn)."),
    ] = None,
    include_partial: Annotated[
        bool,
        Query(description="Include right-censored partial 2011-12 period cells."),
    ] = False,
    exclude_left_censored_2009_12: Annotated[
        bool,
        Query(description="Exclude the left-censored 2009-12 launch cohort."),
    ] = False,
) -> CohortRetentionResponse:
    """Return dense cohort retention matrix, weighted horizon rates & cohort summaries."""
    return repo.get_cohort_retention(
        cohort_start=cohort_start,
        cohort_end=cohort_end,
        max_period_index=max_period_index,
        include_partial=include_partial,
        exclude_left_censored_2009_12=exclude_left_censored_2009_12,
        max_rows=settings.default_max_query_rows,
    )


@router.get("/monthly-retention", response_model=MonthlyRetentionResponse)
def get_monthly_retention(
    repo: Annotated[AnalyticsRepository, Depends(get_analytics_repository)],
    settings: Annotated[Settings, Depends(get_settings)],
    start_date: Annotated[
        date | None,
        Query(description="Inclusive start month boundary (YYYY-MM-DD)."),
    ] = None,
    end_date: Annotated[
        date | None,
        Query(description="Inclusive end month boundary (YYYY-MM-DD)."),
    ] = None,
    include_partial: Annotated[
        bool,
        Query(description="Include partial 2011-12 truncated month."),
    ] = True,
) -> MonthlyRetentionResponse:
    """Return monthly active, new, returning, MoM retention, and 90-day active counts."""
    return repo.get_monthly_retention(
        start_date=start_date,
        end_date=end_date,
        include_partial=include_partial,
        max_rows=settings.default_max_query_rows,
    )


@router.get("/{cohort_year_month}", response_model=CohortDetailResponse)
def get_cohort_detail(
    repo: Annotated[AnalyticsRepository, Depends(get_analytics_repository)],
    cohort_year_month: Annotated[
        str,
        Path(pattern=_YEAR_MONTH_PATTERN, description="Acquisition cohort month (YYYY-MM)."),
    ],
    include_partial: Annotated[
        bool,
        Query(description="Include partial 2011-12 observation in trajectory."),
    ] = False,
) -> CohortDetailResponse:
    """Return retention trajectory and metadata for a specific YYYY-MM acquisition cohort."""
    return repo.get_cohort_detail(
        cohort_year_month=cohort_year_month,
        include_partial=include_partial,
    )
