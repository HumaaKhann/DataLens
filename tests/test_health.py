"""Tests for FastAPI application setup and health/readiness endpoints."""

from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.main import app, create_app
from backend.core.config import Settings
from backend.core.db import duckdb_connection


def test_default_app_health_endpoint() -> None:
    client = TestClient(app)
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "DataLens API",
        "version": "0.1.0",
        "environment": "development",
    }


def test_create_app_with_custom_settings() -> None:
    custom = Settings(app_name="DataLens Test API", app_version="0.1.0-test", env="test")
    test_app = create_app(settings=custom)
    client = TestClient(test_app)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "DataLens Test API",
        "version": "0.1.0-test",
        "environment": "test",
    }


def test_readiness_endpoint_reports_db_unavailable_marts_not_ready_and_ready(
    tmp_path: Path,
) -> None:
    missing_db = tmp_path / "missing.duckdb"
    cfg_missing = Settings(_env_file=None, duckdb_path=missing_db)
    client_missing = TestClient(create_app(settings=cfg_missing))

    resp_missing = client_missing.get("/health/ready")
    assert resp_missing.status_code == 503
    assert resp_missing.json()["error_code"] == "database_unavailable"

    db_path = tmp_path / "ready_test.duckdb"
    cfg = Settings(_env_file=None, duckdb_path=db_path)
    with duckdb_connection(db_path, read_only=False, settings=cfg) as conn:
        conn.execute("CREATE SCHEMA marts")
        conn.execute(
            """
            CREATE TABLE marts.mart_refresh_runs (
                mart_refresh_run_id VARCHAR,
                started_at_utc TIMESTAMP,
                status VARCHAR
            )
            """
        )
        conn.execute(
            "INSERT INTO marts.mart_refresh_runs VALUES ('run_failed', ?, 'failed')",
            [datetime(2026, 11, 29, 10, 0, tzinfo=UTC).replace(tzinfo=None)],
        )

    client = TestClient(create_app(settings=cfg))
    resp_failed = client.get("/health/ready")
    assert resp_failed.status_code == 503
    assert resp_failed.json()["error_code"] == "marts_not_ready"

    with duckdb_connection(db_path, read_only=False, settings=cfg) as conn:
        conn.execute(
            "INSERT INTO marts.mart_refresh_runs VALUES ('run_ok', ?, 'succeeded')",
            [datetime(2026, 11, 29, 10, 5, tzinfo=UTC).replace(tzinfo=None)],
        )

    resp_ok = client.get("/health/ready")
    assert resp_ok.status_code == 200
    payload = resp_ok.json()
    assert payload["status"] == "ready"
    assert payload["duckdb_mode"] == "read_only"
    assert payload["latest_mart_refresh_run_id"] == "run_ok"
    assert payload["latest_mart_refresh_started_at_utc"] is not None
