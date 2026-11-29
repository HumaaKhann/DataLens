"""Task 7.3 executive overview routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from backend.app.dependencies import get_analytics_repository
from backend.app.repositories import AnalyticsRepository
from backend.app.schemas import ErrorResponse, OverviewResponse

router = APIRouter(
    prefix="/overview",
    tags=["overview"],
    responses={
        404: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)


@router.get("", response_model=OverviewResponse)
def get_overview(
    repo: Annotated[AnalyticsRepository, Depends(get_analytics_repository)],
) -> OverviewResponse:
    """Return full-dataset executive Lens 1 & Lens 2 KPIs from mart_executive_kpi_summary."""
    return repo.get_executive_overview()
