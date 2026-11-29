"""Task 7.5 RFM segment summary routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from backend.app.dependencies import get_analytics_repository
from backend.app.repositories import AnalyticsRepository
from backend.app.schemas import ErrorResponse, RfmSummaryResponse

router = APIRouter(
    prefix="/rfm",
    tags=["rfm"],
    responses={
        503: {"model": ErrorResponse},
    },
)


@router.get("/summary", response_model=RfmSummaryResponse)
def get_rfm_summary(
    repo: Annotated[AnalyticsRepository, Depends(get_analytics_repository)],
) -> RfmSummaryResponse:
    """Return Phase 5 Task 5.4 deterministic RFM segment summary across Lens 2 buyers."""
    return repo.get_rfm_summary()
