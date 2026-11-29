"""Pydantic request and response schemas for Task 7.7 validated segment-builder."""

from __future__ import annotations

import math
from datetime import date
from typing import Literal

from pydantic import Field, model_validator

from backend.app.schemas.common import MAX_PAGE_SIZE, ApiBaseSchema, PaginationMeta
from backend.app.schemas.customers import CustomerListItem

MAX_SEGMENT_FILTERS = 15
MAX_IN_LIST_ITEMS = 50

SegmentField = Literal[
    "recency_days",
    "frequency_orders",
    "monetary_spend",
    "customer_qualifying_aov",
    "merchandise_cancellation_value",
    "identified_net_merchandise_revenue",
    "active_span_days",
    "r_score",
    "f_score",
    "m_score",
    "rfm_score_sum",
    "primary_qualifying_country",
    "rfm_segment",
    "rfm_code",
    "cohort_month",
    "first_qualifying_date",
    "last_qualifying_date",
    "is_repeat_customer_invoice",
    "is_active_trailing_90d_at_cutoff",
]

SegmentOperator = Literal["eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in"]

SegmentValue = bool | int | float | str | list[int | float | str]

NUMERIC_SEGMENT_FIELDS = frozenset(
    {
        "recency_days",
        "frequency_orders",
        "monetary_spend",
        "customer_qualifying_aov",
        "merchandise_cancellation_value",
        "identified_net_merchandise_revenue",
        "active_span_days",
        "r_score",
        "f_score",
        "m_score",
        "rfm_score_sum",
    }
)
STRING_SEGMENT_FIELDS = frozenset({"primary_qualifying_country", "rfm_segment", "rfm_code"})
DATE_SEGMENT_FIELDS = frozenset({"cohort_month", "first_qualifying_date", "last_qualifying_date"})
BOOLEAN_SEGMENT_FIELDS = frozenset(
    {"is_repeat_customer_invoice", "is_active_trailing_90d_at_cutoff"}
)


def _validate_scalar_number(val: object, field: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"Field '{field}' requires a numeric value (not boolean or text).")
    fval = float(val)
    if not math.isfinite(fval):
        raise ValueError(f"Field '{field}' requires a finite number.")
    return fval


def _validate_iso_date(val: object, field: str) -> date:
    if not isinstance(val, str):
        raise ValueError(f"Field '{field}' requires an ISO date string (YYYY-MM-DD).")
    try:
        return date.fromisoformat(val)
    except ValueError as exc:
        raise ValueError(
            f"Field '{field}' received invalid ISO date '{val}'; expected YYYY-MM-DD."
        ) from exc


class SegmentFilterRule(ApiBaseSchema):
    """Single validated predicate mapping strictly to allowlisted fields and operators."""

    field: SegmentField
    operator: SegmentOperator
    value: SegmentValue

    @model_validator(mode="after")
    def validate_field_operator_and_value(self) -> SegmentFilterRule:
        """Validate operator compatibility and value types strictly by field kind."""
        f = self.field
        op = self.operator
        v = self.value

        if f in BOOLEAN_SEGMENT_FIELDS:
            if op not in ("eq", "neq"):
                raise ValueError(f"Boolean field '{f}' supports only 'eq' or 'neq'.")
            if not isinstance(v, bool):
                raise ValueError(f"Boolean field '{f}' requires a JSON boolean true/false value.")
            return self

        if f in STRING_SEGMENT_FIELDS:
            if op not in ("eq", "neq", "in", "not_in"):
                raise ValueError(
                    f"String field '{f}' supports only 'eq', 'neq', 'in', or 'not_in'."
                )
            if op in ("in", "not_in"):
                if not isinstance(v, list) or not (1 <= len(v) <= MAX_IN_LIST_ITEMS):
                    raise ValueError(
                        f"Operator '{op}' on '{f}' requires 1..{MAX_IN_LIST_ITEMS} strings."
                    )
                if not all(isinstance(item, str) and len(item.strip()) > 0 for item in v):
                    raise ValueError(f"All items in list for '{f}' must be non-empty strings.")
            else:
                if not isinstance(v, str) or len(v.strip()) == 0:
                    raise ValueError(f"Operator '{op}' on '{f}' requires a non-empty string.")
            return self

        if f in DATE_SEGMENT_FIELDS:
            if op in ("in", "not_in"):
                if not isinstance(v, list) or not (1 <= len(v) <= MAX_IN_LIST_ITEMS):
                    raise ValueError(
                        f"Operator '{op}' on '{f}' requires a list of 1..{MAX_IN_LIST_ITEMS} dates."
                    )
                for item in v:
                    _validate_iso_date(item, f)
            else:
                _validate_iso_date(v, f)
            return self

        # Numeric field validation
        if op in ("in", "not_in"):
            if not isinstance(v, list) or not (1 <= len(v) <= MAX_IN_LIST_ITEMS):
                raise ValueError(
                    f"Operator '{op}' on '{f}' requires a list of 1..{MAX_IN_LIST_ITEMS} numbers."
                )
            for item in v:
                _validate_scalar_number(item, f)
        else:
            _validate_scalar_number(v, f)
        return self


class SegmentQueryRequest(ApiBaseSchema):
    """Validated segment-builder request executed over Lens 2 RFM customer records."""

    combinator: Literal["and", "or"] = "and"
    filters: list[SegmentFilterRule] = Field(default_factory=list, max_length=MAX_SEGMENT_FILTERS)
    sort_by: Literal[
        "monetary_spend",
        "frequency_orders",
        "recency_days",
        "identified_net_merchandise_revenue",
        "rfm_score_sum",
        "customer_id",
    ] = "monetary_spend"
    sort_order: Literal["asc", "desc"] = "desc"
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=50, ge=1, le=MAX_PAGE_SIZE)


class SegmentSummaryMetrics(ApiBaseSchema):
    """Aggregate KPI summary across all customers matching the validated segment definition."""

    total_customers: int
    customer_share_of_qualifying: float | None
    total_orders: int
    total_spend: float
    spend_share_of_qualifying: float | None
    total_net_revenue: float
    avg_recency_days: float | None
    median_recency_days: float | None
    avg_frequency_orders: float | None
    avg_monetary_spend: float | None
    trailing_90d_active_count: int
    repeat_customer_count: int


class SegmentCountryBreakdownItem(ApiBaseSchema):
    """Top country breakdown within the matched customer segment."""

    country: str
    customer_count: int
    total_spend: float


class SegmentQueryResponse(ApiBaseSchema):
    """Segment-builder aggregate summary, top country split & paginated matching customers."""

    combinator: Literal["and", "or"]
    filters: list[SegmentFilterRule]
    sort_by: str
    sort_order: str
    summary: SegmentSummaryMetrics
    top_countries: list[SegmentCountryBreakdownItem]
    pagination: PaginationMeta
    items: list[CustomerListItem]


class SegmentFieldSpec(ApiBaseSchema):
    """Client discovery metadata for one allowlisted segment-builder field."""

    field: SegmentField
    value_type: Literal["number", "string", "date", "boolean"]
    allowed_operators: list[SegmentOperator]


class SegmentBuilderSchemaResponse(ApiBaseSchema):
    """Discovery schema listing allowlisted fields, operators & filter limits."""

    max_filters: int
    max_in_list_items: int
    max_page_size: int
    fields: list[SegmentFieldSpec]
