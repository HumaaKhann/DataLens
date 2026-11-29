"""FastAPI application factory and ASGI entry point for DataLens."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.app.repositories import (
    InvalidQueryRangeError,
    MartDataNotReadyError,
    RepositoryError,
    ResourceNotFoundError,
)
from backend.app.routers import (
    cohorts,
    customers,
    health,
    overview,
    products,
    revenue,
    rfm,
    segments,
)
from backend.app.schemas import ErrorResponse
from backend.core.config import Settings, get_settings
from backend.core.db import DatabaseUnavailableError

logger = logging.getLogger(__name__)


def _error_response(status_code: int, error_code: str, detail: str) -> JSONResponse:
    payload = ErrorResponse(detail=detail, error_code=error_code, status_code=status_code)
    return JSONResponse(status_code=status_code, content=payload.model_dump())


def create_app(settings: Settings | None = None) -> FastAPI:
    """Construct and configure the DataLens FastAPI application."""
    cfg = settings or get_settings()
    application = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        description="DataLens Commercial & Customer Intelligence Workbench API",
    )
    if settings is not None:
        application.dependency_overrides[get_settings] = lambda: settings

    application.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    @application.exception_handler(DatabaseUnavailableError)
    async def handle_db_unavailable(
        _request: Request, exc: DatabaseUnavailableError
    ) -> JSONResponse:
        # Log server-side while keeping client response free of paths or connection strings.
        logger.warning("Database unavailable error during request: %s", exc)
        return _error_response(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "database_unavailable",
            "Configured analytics database is currently unavailable.",
        )

    @application.exception_handler(MartDataNotReadyError)
    async def handle_marts_not_ready(_request: Request, exc: MartDataNotReadyError) -> JSONResponse:
        # Log server-side while keeping SQL statements and DuckDB details out of responses.
        logger.warning("Analytical marts not ready during request: %s", exc)
        return _error_response(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "marts_not_ready",
            "Analytical marts are not ready or could not be queried.",
        )

    @application.exception_handler(ResourceNotFoundError)
    async def handle_not_found(_request: Request, exc: ResourceNotFoundError) -> JSONResponse:
        return _error_response(status.HTTP_404_NOT_FOUND, "resource_not_found", str(exc))

    @application.exception_handler(InvalidQueryRangeError)
    async def handle_invalid_range(_request: Request, exc: InvalidQueryRangeError) -> JSONResponse:
        return _error_response(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_query_range", str(exc)
        )

    @application.exception_handler(RepositoryError)
    async def handle_repo_error(_request: Request, _exc: RepositoryError) -> JSONResponse:
        logger.exception("Unhandled repository error during request.")
        return _error_response(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "repository_error",
            "An internal analytical repository error occurred.",
        )

    @application.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, _exc: Exception) -> JSONResponse:
        logger.exception("Unhandled unexpected exception during request.")
        return _error_response(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "internal_server_error",
            "An unexpected internal server error occurred.",
        )

    application.include_router(health.router)
    api_prefix = cfg.api_prefix.rstrip("/")
    application.include_router(overview.router, prefix=api_prefix)
    application.include_router(revenue.router, prefix=api_prefix)
    application.include_router(cohorts.router, prefix=api_prefix)
    application.include_router(customers.router, prefix=api_prefix)
    application.include_router(rfm.router, prefix=api_prefix)
    application.include_router(products.router, prefix=api_prefix)
    application.include_router(segments.router, prefix=api_prefix)
    return application


app = create_app()
