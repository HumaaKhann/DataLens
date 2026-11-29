"""Shared API error and pagination response primitives."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 500


class ApiBaseSchema(BaseModel):
    """Base Pydantic schema with strict attribute-mapping defaults."""

    model_config = ConfigDict(from_attributes=True)


class ErrorResponse(ApiBaseSchema):
    """Consistent error envelope returned for 4xx/5xx API failures."""

    detail: str
    error_code: str
    status_code: int


class PaginationMeta(ApiBaseSchema):
    """Uniform pagination metadata shared across paginated list and query endpoints."""

    page: int
    page_size: int
    total_items: int
    total_pages: int
    has_next: bool
    has_previous: bool
