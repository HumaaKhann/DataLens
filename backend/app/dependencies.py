"""FastAPI dependency providers for settings, read-only DuckDB connections & repositories."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

import duckdb
from fastapi import Depends

from backend.app.repositories import AnalyticsRepository
from backend.core.config import Settings, get_settings
from backend.core.db import readonly_duckdb_connection


def get_readonly_db_connection(
    settings: Annotated[Settings, Depends(get_settings)],
) -> Iterator[duckdb.DuckDBPyConnection]:
    """Yield a short-lived read-only DuckDB connection and close it after each request."""
    with readonly_duckdb_connection(settings=settings) as conn:
        yield conn


def get_analytics_repository(
    conn: Annotated[duckdb.DuckDBPyConnection, Depends(get_readonly_db_connection)],
) -> AnalyticsRepository:
    """Provide an AnalyticsRepository bound to the request's read-only DuckDB connection."""
    return AnalyticsRepository(conn)
