"""Shared API error and pagination/response primitives."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class ApiBaseSchema(BaseModel):
    """Base Pydantic schema with strict attribute-mapping defaults."""

    model_config = ConfigDict(from_attributes=True)


class ErrorResponse(ApiBaseSchema):
    """Consistent error envelope returned for 4xx/5xx API failures."""

    detail: str
    error_code: str
    status_code: int
