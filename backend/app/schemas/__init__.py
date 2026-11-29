"""Pydantic request and response schemas for DataLens Phase 7 API."""

from backend.app.schemas.cohorts import (
    CohortDetailResponse,
    CohortHorizonSummaryItem,
    CohortRetentionCell,
    CohortRetentionResponse,
    CohortSummaryItem,
    MonthlyRetentionPoint,
    MonthlyRetentionResponse,
)
from backend.app.schemas.common import ErrorResponse, PaginationMeta
from backend.app.schemas.customers import (
    CustomerDetailResponse,
    CustomerListItem,
    CustomerListResponse,
    CustomerRfmInfo,
    RfmSegmentSummaryItem,
    RfmSummaryResponse,
)
from backend.app.schemas.overview import OverviewResponse
from backend.app.schemas.products import (
    ProductDetailResponse,
    ProductListItem,
    ProductListResponse,
    ProductMonthlyPoint,
    ProductReturnsSummaryResponse,
    ReturnTrendMonthlyPoint,
    SkuCategoryAuditItem,
)
from backend.app.schemas.revenue import (
    RevenueSeasonalityResponse,
    RevenueTimeseriesPoint,
    RevenueTimeseriesResponse,
    RevenueTotalsSummary,
    WeekdayRevenueMetric,
)
from backend.app.schemas.segments import (
    SegmentBuilderSchemaResponse,
    SegmentCountryBreakdownItem,
    SegmentFieldSpec,
    SegmentFilterRule,
    SegmentQueryRequest,
    SegmentQueryResponse,
    SegmentSummaryMetrics,
)

__all__ = [
    "CohortDetailResponse",
    "CohortHorizonSummaryItem",
    "CohortRetentionCell",
    "CohortRetentionResponse",
    "CohortSummaryItem",
    "CustomerDetailResponse",
    "CustomerListItem",
    "CustomerListResponse",
    "CustomerRfmInfo",
    "ErrorResponse",
    "MonthlyRetentionPoint",
    "MonthlyRetentionResponse",
    "OverviewResponse",
    "PaginationMeta",
    "ProductDetailResponse",
    "ProductListItem",
    "ProductListResponse",
    "ProductMonthlyPoint",
    "ProductReturnsSummaryResponse",
    "ReturnTrendMonthlyPoint",
    "RevenueSeasonalityResponse",
    "RevenueTimeseriesPoint",
    "RevenueTimeseriesResponse",
    "RevenueTotalsSummary",
    "RfmSegmentSummaryItem",
    "RfmSummaryResponse",
    "SegmentBuilderSchemaResponse",
    "SegmentCountryBreakdownItem",
    "SegmentFieldSpec",
    "SegmentFilterRule",
    "SegmentQueryRequest",
    "SegmentQueryResponse",
    "SegmentSummaryMetrics",
    "SkuCategoryAuditItem",
    "WeekdayRevenueMetric",
]
