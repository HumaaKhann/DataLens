"""API routers for DataLens FastAPI backend."""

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

__all__ = [
    "cohorts",
    "customers",
    "health",
    "overview",
    "products",
    "revenue",
    "rfm",
    "segments",
]
