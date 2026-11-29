"""Validated segment-builder repository queries using strict field/operator allowlists."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import duckdb

from backend.app.schemas.common import MAX_PAGE_SIZE
from backend.app.schemas.customers import CustomerListItem
from backend.app.schemas.segments import (
    BOOLEAN_SEGMENT_FIELDS,
    DATE_SEGMENT_FIELDS,
    MAX_IN_LIST_ITEMS,
    MAX_SEGMENT_FILTERS,
    STRING_SEGMENT_FIELDS,
    SegmentBuilderSchemaResponse,
    SegmentCountryBreakdownItem,
    SegmentFieldSpec,
    SegmentFilterRule,
    SegmentOperator,
    SegmentQueryRequest,
    SegmentQueryResponse,
    SegmentSummaryMetrics,
)
from backend.pipeline.marts import (
    MART_CUSTOMER_LIFETIME_KPIS_TABLE,
    MART_EXECUTIVE_KPI_SUMMARY_TABLE,
)

# Exhaustive mapping from allowlisted SegmentField to fixed SQL expressions.
# Client strings NEVER enter SQL column names directly.
_SEGMENT_FIELD_SQL: dict[str, str] = {
    "recency_days": "r.recency_days",
    "frequency_orders": "r.frequency_orders",
    "monetary_spend": "r.monetary_spend",
    "customer_qualifying_aov": "r.customer_qualifying_aov",
    "merchandise_cancellation_value": "r.merchandise_cancellation_value",
    "identified_net_merchandise_revenue": "r.identified_net_merchandise_revenue",
    "active_span_days": "r.active_span_days",
    "r_score": "r.r_score",
    "f_score": "r.f_score",
    "m_score": "r.m_score",
    "rfm_score_sum": "r.rfm_score_sum",
    "primary_qualifying_country": "r.primary_qualifying_country",
    "rfm_segment": "r.rfm_segment",
    "rfm_code": "r.rfm_code",
    "cohort_month": "r.cohort_month",
    "first_qualifying_date": "r.first_qualifying_date",
    "last_qualifying_date": "r.last_qualifying_date",
    "is_repeat_customer_invoice": "r.is_repeat_customer_invoice",
    "is_active_trailing_90d_at_cutoff": "r.is_active_trailing_90d_at_cutoff",
}

_BINARY_OP_SQL: dict[str, str] = {
    "eq": "=",
    "neq": "<>",
    "gt": ">",
    "gte": ">=",
    "lt": "<",
    "lte": "<=",
}

_SEGMENT_SORT_MAP: dict[str, str] = {
    "monetary_spend": "r.monetary_spend",
    "frequency_orders": "r.frequency_orders",
    "recency_days": "r.recency_days",
    "identified_net_merchandise_revenue": "r.identified_net_merchandise_revenue",
    "rfm_score_sum": "r.rfm_score_sum",
    "customer_id": "r.customer_id",
}
_SORT_DIR_MAP: dict[str, str] = {"asc": "ASC NULLS LAST", "desc": "DESC NULLS LAST"}
_COMBINATOR_SQL: dict[str, str] = {"and": " AND ", "or": " OR "}


def _f(val: object) -> float:
    return float(val) if val is not None else 0.0


def _opt_f(val: object) -> float | None:
    return None if val is None else float(val)


def _as_opt_date(val: object) -> date | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    return date.fromisoformat(str(val))


def _coerce_param(field: str, raw: object) -> object:
    if field in BOOLEAN_SEGMENT_FIELDS:
        return bool(raw)
    if field in STRING_SEGMENT_FIELDS:
        return str(raw)
    if field in DATE_SEGMENT_FIELDS:
        return date.fromisoformat(str(raw))
    return float(raw)


def _compile_rule(rule: SegmentFilterRule) -> tuple[str, list[object]]:
    col_sql = _SEGMENT_FIELD_SQL[rule.field]
    if rule.operator in ("in", "not_in"):
        raw_list = rule.value
        assert isinstance(raw_list, list)
        placeholders = ", ".join("?" for _ in raw_list)
        kw = "IN" if rule.operator == "in" else "NOT IN"
        return f"{col_sql} {kw} ({placeholders})", [
            _coerce_param(rule.field, item) for item in raw_list
        ]

    op_sql = _BINARY_OP_SQL[rule.operator]
    return f"{col_sql} {op_sql} ?", [_coerce_param(rule.field, rule.value)]


class SegmentRepositoryMixin:
    """Task 7.7 validated segment-builder execution mixed into AnalyticsRepository."""

    _conn: duckdb.DuckDBPyConnection

    def _qualify(self, table_name: str) -> str: ...
    def _verify_rfm_ready(self) -> tuple[str, str]: ...
    def _build_pagination_meta(self, *, page: int, page_size: int, total_items: int) -> Any: ...
    def _normalize_pagination(
        self, *, page: int, page_size: int, max_rows: int
    ) -> tuple[int, int, int]: ...

    @staticmethod
    def get_segment_builder_schema() -> SegmentBuilderSchemaResponse:
        """Return allowlisted fields, types, and operator rules for client discovery."""
        num_ops: list[SegmentOperator] = ["eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in"]
        str_ops: list[SegmentOperator] = ["eq", "neq", "in", "not_in"]
        bool_ops: list[SegmentOperator] = ["eq", "neq"]

        specs: list[SegmentFieldSpec] = []
        for fname in _SEGMENT_FIELD_SQL:
            if fname in BOOLEAN_SEGMENT_FIELDS:
                specs.append(
                    SegmentFieldSpec(
                        field=fname,  # type: ignore[arg-type]
                        value_type="boolean",
                        allowed_operators=bool_ops,
                    )
                )
            elif fname in STRING_SEGMENT_FIELDS:
                specs.append(
                    SegmentFieldSpec(
                        field=fname,  # type: ignore[arg-type]
                        value_type="string",
                        allowed_operators=str_ops,
                    )
                )
            elif fname in DATE_SEGMENT_FIELDS:
                specs.append(
                    SegmentFieldSpec(
                        field=fname,  # type: ignore[arg-type]
                        value_type="date",
                        allowed_operators=num_ops,
                    )
                )
            else:
                specs.append(
                    SegmentFieldSpec(
                        field=fname,  # type: ignore[arg-type]
                        value_type="number",
                        allowed_operators=num_ops,
                    )
                )

        return SegmentBuilderSchemaResponse(
            max_filters=MAX_SEGMENT_FILTERS,
            max_in_list_items=MAX_IN_LIST_ITEMS,
            max_page_size=MAX_PAGE_SIZE,
            fields=specs,
        )

    def query_customer_segment(
        self, request: SegmentQueryRequest, *, max_rows: int = 5000
    ) -> SegmentQueryResponse:
        """Evaluate allowlisted segment filters strictly with bound SQL parameters."""
        from backend.app.repositories.analytics_repo import MartDataNotReadyError

        rfm_cust_tbl, _ = self._verify_rfm_ready()
        cust_tbl = self._qualify(MART_CUSTOMER_LIFETIME_KPIS_TABLE)
        summary_tbl = self._qualify(MART_EXECUTIVE_KPI_SUMMARY_TABLE)
        page_num, effective_size, offset = self._normalize_pagination(
            page=request.page, page_size=request.page_size, max_rows=max_rows
        )

        clauses: list[str] = []
        params: list[object] = []
        for rule in request.filters:
            frag, rule_params = _compile_rule(rule)
            clauses.append(frag)
            params.extend(rule_params)

        joiner = _COMBINATOR_SQL[request.combinator]
        where_sql = f"WHERE ({joiner.join(clauses)})" if clauses else ""
        order_col = _SEGMENT_SORT_MAP[request.sort_by]
        order_dir = _SORT_DIR_MAP[request.sort_order]
        order_sql = (
            f"ORDER BY {order_col} {order_dir}, r.customer_id ASC"
            if request.sort_by != "customer_id"
            else f"ORDER BY r.customer_id {order_dir}"
        )

        try:
            baseline_row = self._conn.execute(
                f"""
                SELECT qualifying_customer_count, identified_gross_merchandise_sales
                FROM {summary_tbl}
                LIMIT 1
                """
            ).fetchone()
            base_custs = int(baseline_row[0]) if baseline_row and baseline_row[0] else 0
            base_spend = float(baseline_row[1]) if baseline_row and baseline_row[1] else 0.0

            agg_row = self._conn.execute(
                f"""
                SELECT
                    COUNT(*),
                    COALESCE(SUM(r.frequency_orders), 0),
                    CAST(COALESCE(SUM(r.monetary_spend), 0) AS DECIMAL(18, 4)),
                    CAST(
                        COALESCE(SUM(r.identified_net_merchandise_revenue), 0) AS DECIMAL(18, 4)
                    ),
                    CAST(AVG(r.recency_days) AS DECIMAL(18, 2)),
                    CAST(MEDIAN(r.recency_days) AS DECIMAL(18, 2)),
                    CAST(AVG(r.frequency_orders) AS DECIMAL(18, 2)),
                    CAST(AVG(r.monetary_spend) AS DECIMAL(18, 4)),
                    COUNT(*) FILTER (WHERE r.is_active_trailing_90d_at_cutoff),
                    COUNT(*) FILTER (WHERE r.is_repeat_customer_invoice)
                FROM {rfm_cust_tbl} AS r
                {where_sql}
                """,
                params,
            ).fetchone()
            country_rows = self._conn.execute(
                f"""
                SELECT
                    COALESCE(r.primary_qualifying_country, 'UNKNOWN') AS country,
                    COUNT(*) AS customer_count,
                    CAST(COALESCE(SUM(r.monetary_spend), 0) AS DECIMAL(18, 4)) AS total_spend
                FROM {rfm_cust_tbl} AS r
                {where_sql}
                GROUP BY country
                ORDER BY total_spend DESC, country ASC
                LIMIT 10
                """,
                params,
            ).fetchall()
            item_rows = self._conn.execute(
                f"""
                SELECT
                    r.customer_id,
                    r.primary_qualifying_country,
                    r.cohort_month,
                    r.first_qualifying_date,
                    r.last_qualifying_date,
                    r.recency_days,
                    r.frequency_orders,
                    r.qualifying_lines,
                    r.qualifying_units,
                    r.monetary_spend,
                    r.customer_qualifying_aov,
                    COALESCE(k.merchandise_cancellation_invoice_count, 0),
                    r.merchandise_cancellation_value,
                    r.identified_net_merchandise_revenue,
                    r.active_span_days,
                    r.is_repeat_customer_invoice,
                    r.is_active_trailing_90d_at_cutoff,
                    r.rfm_segment,
                    r.r_score,
                    r.f_score,
                    r.m_score,
                    r.rfm_score_sum,
                    r.rfm_code
                FROM {rfm_cust_tbl} AS r
                LEFT JOIN {cust_tbl} AS k
                  ON r.customer_id = k.customer_id
                {where_sql}
                {order_sql}
                LIMIT ? OFFSET ?
                """,
                [*params, effective_size, offset],
            ).fetchall()
        except duckdb.Error as exc:
            raise MartDataNotReadyError(f"Failed to execute segment builder query: {exc}") from exc

        assert agg_row is not None
        tot_custs = int(agg_row[0])
        tot_spend = _f(agg_row[2])
        summary = SegmentSummaryMetrics(
            total_customers=tot_custs,
            customer_share_of_qualifying=(
                round(tot_custs / base_custs, 6) if base_custs > 0 else None
            ),
            total_orders=int(agg_row[1]),
            total_spend=tot_spend,
            spend_share_of_qualifying=(
                round(tot_spend / base_spend, 6) if base_spend > 0 else None
            ),
            total_net_revenue=_f(agg_row[3]),
            avg_recency_days=_opt_f(agg_row[4]),
            median_recency_days=_opt_f(agg_row[5]),
            avg_frequency_orders=_opt_f(agg_row[6]),
            avg_monetary_spend=_opt_f(agg_row[7]),
            trailing_90d_active_count=int(agg_row[8]),
            repeat_customer_count=int(agg_row[9]),
        )
        items = [
            CustomerListItem(
                customer_id=int(row[0]),
                is_lens2_qualifying_customer=True,
                primary_qualifying_country=None if row[1] is None else str(row[1]),
                cohort_month=_as_opt_date(row[2]),
                first_qualifying_date=_as_opt_date(row[3]),
                last_qualifying_date=_as_opt_date(row[4]),
                recency_days=None if row[5] is None else int(row[5]),
                qualifying_paid_invoice_count=int(row[6]),
                qualifying_paid_line_count=int(row[7]),
                qualifying_units_purchased=int(row[8]),
                qualifying_paid_spend=_f(row[9]),
                customer_qualifying_aov=_opt_f(row[10]),
                merchandise_cancellation_invoice_count=int(row[11]),
                merchandise_cancellation_value=_f(row[12]),
                identified_net_merchandise_revenue=_f(row[13]),
                active_span_days=None if row[14] is None else int(row[14]),
                is_repeat_customer_invoice=bool(row[15]),
                is_active_trailing_90d_at_cutoff=bool(row[16]),
                rfm_segment=None if row[17] is None else str(row[17]),
                r_score=None if row[18] is None else int(row[18]),
                f_score=None if row[19] is None else int(row[19]),
                m_score=None if row[20] is None else int(row[20]),
                rfm_score_sum=None if row[21] is None else int(row[21]),
                rfm_code=None if row[22] is None else str(row[22]),
            )
            for row in item_rows
        ]
        return SegmentQueryResponse(
            combinator=request.combinator,
            filters=request.filters,
            sort_by=request.sort_by,
            sort_order=request.sort_order,
            summary=summary,
            top_countries=[
                SegmentCountryBreakdownItem(
                    country=str(c[0]),
                    customer_count=int(c[1]),
                    total_spend=_f(c[2]),
                )
                for c in country_rows
            ],
            pagination=self._build_pagination_meta(
                page=page_num, page_size=effective_size, total_items=tot_custs
            ),
            items=items,
        )
