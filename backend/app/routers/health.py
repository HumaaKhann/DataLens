"""System liveness and readiness routes."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from backend.app.dependencies import get_analytics_repository
from backend.app.repositories import AnalyticsRepository
from backend.app.schemas import ErrorResponse
from backend.core.config import Settings, get_settings

router = APIRouter(tags=["system"])


class HealthResponse(BaseModel):
    """Predictable liveness payload confirming the API process is running."""

    status: Literal["ok"]
    service: str
    version: str
    environment: str


class ReadyResponse(BaseModel):
    """Operational readiness payload verifying read-only DuckDB & mart availability."""

    status: Literal["ready"]
    service: str
    version: str
    environment: str
    duckdb_mode: Literal["read_only"]
    latest_mart_refresh_run_id: str | None
    latest_mart_refresh_started_at_utc: datetime | None


@router.get("/health", response_model=HealthResponse)
def get_health(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    """Return process liveness metadata without requiring DuckDB connectivity."""
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.env,
    )


@router.get(
    "/health/ready",
    response_model=ReadyResponse,
    responses={503: {"model": ErrorResponse}},
)
def get_readiness(
    settings: Annotated[Settings, Depends(get_settings)],
    repo: Annotated[AnalyticsRepository, Depends(get_analytics_repository)],
) -> ReadyResponse:
    """Verify read-only DuckDB connectivity and a succeeded analytical mart refresh."""
    run_id, started_at = repo.verify_marts_ready()
    return ReadyResponse(
        status="ready",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.env,
        duckdb_mode="read_only",
        latest_mart_refresh_run_id=run_id,
        latest_mart_refresh_started_at_utc=started_at,
    )
