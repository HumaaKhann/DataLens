"""Tests for FastAPI application setup and health-check endpoint."""

from fastapi.testclient import TestClient

from backend.app.main import app, create_app
from backend.core.config import Settings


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
