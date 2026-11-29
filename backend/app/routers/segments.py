"""Task 7.7 validated customer segment-builder routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from backend.app.dependencies import get_analytics_repository
from backend.app.repositories import AnalyticsRepository
from backend.app.schemas import (
    ErrorResponse,
    SegmentBuilderSchemaResponse,
    SegmentQueryRequest,
    SegmentQueryResponse,
)
from backend.core.config import Settings, get_settings

router = APIRouter(
    prefix="/segments",
    tags=["segments"],
    responses={
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)


@router.get("/schema", response_model=SegmentBuilderSchemaResponse)
def get_segment_builder_schema(
    repo: Annotated[AnalyticsRepository, Depends(get_analytics_repository)],
) -> SegmentBuilderSchemaResponse:
    """Return allowlisted fields, operators, and complexity limits for segment queries."""
    return repo.get_segment_builder_schema()


@router.post("/query", response_model=SegmentQueryResponse)
def query_segment(
    request: SegmentQueryRequest,
    repo: Annotated[AnalyticsRepository, Depends(get_analytics_repository)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> SegmentQueryResponse:
    """Evaluate validated allowlisted segment filters using strictly parameterized SQL."""
    return repo.query_customer_segment(request, max_rows=settings.default_max_query_rows)
