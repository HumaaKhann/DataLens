"""FastAPI application factory and ASGI entry point for DataLens."""

from fastapi import FastAPI

from backend.app.routers import health
from backend.core.config import Settings, get_settings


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

    application.include_router(health.router)
    return application


app = create_app()
