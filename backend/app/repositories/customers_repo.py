"""Customer and RFM repository queries over Phase 4/5 DuckDB marts."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

import duckdb

from backend.app.schemas.customers import (
    CustomerDetailResponse,
    CustomerListItem,
    CustomerListResponse,
    CustomerRfmInfo,
    RfmSegmentSummaryItem,
    RfmSummaryResponse,
)
from backend.pipeline.analytics import (
    MART_RFM_CUSTOMER_SEGMENTS_TABLE,
    MART_RFM_SEGMENT_SUMMARY_TABLE,
)
from backend.pipeline.marts import (
    MART_CUSTOMER_LIFETIME_KPIS_TABLE,
    MART_EXECUTIVE_KPI_SUMMARY_TABLE,
)

_CUSTOMER_SORT_MAP: dict[str, str] = {
    "qualifying_paid_spend": "k.qualifying_paid_spend",
    "qualifying_paid_invoice_count": "k.qualifying_paid_invoice_count",
    "recency_days": "r.recency_days",
    "identified_net_merchandise_revenue": "k.identified_net_merchandise_revenue",
    "customer_id": "k.customer_id",
}
_SORT_DIR_MAP: dict[str, str] = {"asc": "ASC NULLS LAST", "desc": "DESC NULLS LAST"}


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


class CustomerRepositoryMixin:
    """Task 7.5 read-only customer and RFM query methods mixed into AnalyticsRepository."""

    _conn: duckdb.DuckDBPyConnection

    def _qualify(self, table_name: str) -> str: ...  # provided by AnalyticsRepository
    def _verify_marts_ready(self) -> tuple[str | None, datetime | None]: ...
    def _build_pagination_meta(self, *, page: int, page_size: int, total_items: int) -> Any: ...
    def _normalize_pagination(
        self, *, page: int, page_size: int, max_rows: int
    ) -> tuple[int, int, int]: ...

    def _verify_rfm_ready(self) -> tuple[str, str]:
        self._verify_marts_ready()
        rfm_cust_tbl = self._qualify(MART_RFM_CUSTOMER_SEGMENTS_TABLE)
        rfm_seg_tbl = self._qualify(MART_RFM_SEGMENT_SUMMARY_TABLE)
        from backend.app.repositories.analytics_repo import MartDataNotReadyError

        try:
            _ = self._conn.execute(f"SELECT COUNT(*) FROM {rfm_cust_tbl}").fetchone()
            _ = self._conn.execute(f"SELECT COUNT(*) FROM {rfm_seg_tbl}").fetchone()
        except duckdb.Error as exc:
            raise MartDataNotReadyError(f"RFM analytical marts are unavailable: {exc}") from exc
        return rfm_cust_tbl, rfm_seg_tbl

    def get_customers(
        self,
        *,
        qualifying_only: bool = True,
        country: str | None = None,
        rfm_segment: str | None = None,
        repeat_only: bool | None = None,
        active_trailing_90d: bool | None = None,
        min_spend: float | None = None,
        max_spend: float | None = None,
        sort_by: Literal[
            "qualifying_paid_spend",
            "qualifying_paid_invoice_count",
            "recency_days",
            "identified_net_merchandise_revenue",
            "customer_id",
        ] = "qualifying_paid_spend",
        sort_order: Literal["asc", "desc"] = "desc",
        page: int = 1,
        page_size: int = 50,
        max_rows: int = 5000,
    ) -> CustomerListResponse:
        """Query paginated non-PII customer analytics & optional RFM assignments."""
        from backend.app.repositories.analytics_repo import (
            InvalidQueryRangeError,
            MartDataNotReadyError,
        )

        if min_spend is not None and max_spend is not None and min_spend > max_spend:
            raise InvalidQueryRangeError("min_spend must be <= max_spend.")

        rfm_cust_tbl, _ = self._verify_rfm_ready()
        cust_tbl = self._qualify(MART_CUSTOMER_LIFETIME_KPIS_TABLE)
        page_num, effective_size, offset = self._normalize_pagination(
            page=page, page_size=page_size, max_rows=max_rows
        )

        clauses: list[str] = []
        params: list[object] = []
        if qualifying_only:
            clauses.append("k.is_lens2_qualifying_customer = TRUE")
        if country is not None:
            clauses.append("k.primary_qualifying_country = ?")
            params.append(country)
        if rfm_segment is not None:
            clauses.append("r.rfm_segment = ?")
            params.append(rfm_segment)
        if repeat_only is not None:
            clauses.append("k.is_repeat_customer_invoice = ?")
            params.append(bool(repeat_only))
        if active_trailing_90d is not None:
            clauses.append("k.is_active_trailing_90d_at_cutoff = ?")
            params.append(bool(active_trailing_90d))
        if min_spend is not None:
            clauses.append("k.qualifying_paid_spend >= ?")
            params.append(float(min_spend))
        if max_spend is not None:
            clauses.append("k.qualifying_paid_spend <= ?")
            params.append(float(max_spend))

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        order_col = _CUSTOMER_SORT_MAP[sort_by]
        order_dir = _SORT_DIR_MAP[sort_order]
        order_sql = (
            f"ORDER BY {order_col} {order_dir}, k.customer_id ASC"
            if sort_by != "customer_id"
            else f"ORDER BY k.customer_id {order_dir}"
        )

        try:
            count_row = self._conn.execute(
                f"""
                SELECT COUNT(*)
                FROM {cust_tbl} AS k
                LEFT JOIN {rfm_cust_tbl} AS r
                  ON k.customer_id = r.customer_id
                {where_sql}
                """,
                params,
            ).fetchone()
            total_items = int(count_row[0]) if count_row else 0
            rows = self._conn.execute(
                f"""
                SELECT
                    k.customer_id,
                    k.is_lens2_qualifying_customer,
                    k.primary_qualifying_country,
                    k.cohort_month,
                    k.first_qualifying_date,
                    k.last_qualifying_date,
                    r.recency_days,
                    k.qualifying_paid_invoice_count,
                    k.qualifying_paid_line_count,
                    k.qualifying_units_purchased,
                    k.qualifying_paid_spend,
                    k.customer_qualifying_aov,
                    k.merchandise_cancellation_invoice_count,
                    k.merchandise_cancellation_value,
                    k.identified_net_merchandise_revenue,
                    k.active_span_days,
                    k.is_repeat_customer_invoice,
                    k.is_active_trailing_90d_at_cutoff,
                    r.rfm_segment,
                    r.r_score,
                    r.f_score,
                    r.m_score,
                    r.rfm_score_sum,
                    r.rfm_code
                FROM {cust_tbl} AS k
                LEFT JOIN {rfm_cust_tbl} AS r
                  ON k.customer_id = r.customer_id
                {where_sql}
                {order_sql}
                LIMIT ? OFFSET ?
                """,
                [*params, effective_size, offset],
            ).fetchall()
        except duckdb.Error as exc:
            raise MartDataNotReadyError(f"Failed to query customer list: {exc}") from exc

        items = [
            CustomerListItem(
                customer_id=int(row[0]),
                is_lens2_qualifying_customer=bool(row[1]),
                primary_qualifying_country=None if row[2] is None else str(row[2]),
                cohort_month=_as_opt_date(row[3]),
                first_qualifying_date=_as_opt_date(row[4]),
                last_qualifying_date=_as_opt_date(row[5]),
                recency_days=None if row[6] is None else int(row[6]),
                qualifying_paid_invoice_count=int(row[7]),
                qualifying_paid_line_count=int(row[8]),
                qualifying_units_purchased=int(row[9]),
                qualifying_paid_spend=_f(row[10]),
                customer_qualifying_aov=_opt_f(row[11]),
                merchandise_cancellation_invoice_count=int(row[12]),
                merchandise_cancellation_value=_f(row[13]),
                identified_net_merchandise_revenue=_f(row[14]),
                active_span_days=None if row[15] is None else int(row[15]),
                is_repeat_customer_invoice=bool(row[16]),
                is_active_trailing_90d_at_cutoff=bool(row[17]),
                rfm_segment=None if row[18] is None else str(row[18]),
                r_score=None if row[19] is None else int(row[19]),
                f_score=None if row[20] is None else int(row[20]),
                m_score=None if row[21] is None else int(row[21]),
                rfm_score_sum=None if row[22] is None else int(row[22]),
                rfm_code=None if row[23] is None else str(row[23]),
            )
            for row in rows
        ]
        return CustomerListResponse(
            qualifying_only=qualifying_only,
            country=country,
            rfm_segment=rfm_segment,
            repeat_only=repeat_only,
            active_trailing_90d=active_trailing_90d,
            min_spend=min_spend,
            max_spend=max_spend,
            sort_by=sort_by,
            sort_order=sort_order,
            pagination=self._build_pagination_meta(
                page=page_num, page_size=effective_size, total_items=total_items
            ),
            items=items,
        )

    def get_customer_detail(self, customer_id: int) -> CustomerDetailResponse:
        """Fetch non-PII lifetime KPIs and optional RFM details for a single customer_id."""
        from backend.app.repositories.analytics_repo import (
            MartDataNotReadyError,
            ResourceNotFoundError,
        )

        rfm_cust_tbl, _ = self._verify_rfm_ready()
        cust_tbl = self._qualify(MART_CUSTOMER_LIFETIME_KPIS_TABLE)
        try:
            row = self._conn.execute(
                f"""
                SELECT
                    k.customer_id,
                    k.is_lens2_qualifying_customer,
                    k.primary_qualifying_country,
                    k.is_multi_country_customer,
                    k.qualifying_paid_multi_country_customer,
                    k.cohort_month,
                    k.first_any_transaction_at,
                    k.last_any_transaction_at,
                    k.first_qualifying_purchase_at,
                    k.last_qualifying_purchase_at,
                    k.first_qualifying_date,
                    k.last_qualifying_date,
                    k.as_of_cutoff_date,
                    k.qualifying_paid_invoice_count,
                    k.qualifying_event_timestamp_count,
                    k.qualifying_purchase_day_count,
                    k.qualifying_paid_line_count,
                    k.qualifying_units_purchased,
                    k.qualifying_paid_spend,
                    k.customer_qualifying_aov,
                    k.merchandise_cancellation_line_count,
                    k.merchandise_cancellation_invoice_count,
                    k.merchandise_cancellation_value,
                    k.identified_net_merchandise_revenue,
                    k.identified_operational_line_count,
                    k.identified_operational_charge_value,
                    k.total_deduped_line_count,
                    k.cancellation_line_count,
                    k.active_span_days,
                    k.is_repeat_customer_invoice,
                    k.is_repeat_customer_timestamp,
                    k.is_repeat_customer_day,
                    k.is_active_trailing_90d_at_cutoff,
                    r.recency_days,
                    r.frequency_orders,
                    r.frequency_timestamps,
                    r.monetary_spend,
                    r.r_score,
                    r.f_score,
                    r.m_score,
                    r.rfm_score_sum,
                    r.rfm_code,
                    r.rfm_segment,
                    r.monetary_share_of_lens2
                FROM {cust_tbl} AS k
                LEFT JOIN {rfm_cust_tbl} AS r
                  ON k.customer_id = r.customer_id
                WHERE k.customer_id = ?
                """,
                [int(customer_id)],
            ).fetchone()
        except duckdb.Error as exc:
            raise MartDataNotReadyError(
                f"Failed to query customer detail for {customer_id}: {exc}"
            ) from exc

        if row is None:
            raise ResourceNotFoundError(f"Customer '{customer_id}' was not found.")

        rfm_block = (
            CustomerRfmInfo(
                recency_days=int(row[33]),
                frequency_orders=int(row[34]),
                frequency_timestamps=int(row[35]),
                monetary_spend=_f(row[36]),
                r_score=int(row[37]),
                f_score=int(row[38]),
                m_score=int(row[39]),
                rfm_score_sum=int(row[40]),
                rfm_code=str(row[41]),
                rfm_segment=str(row[42]),
                monetary_share_of_lens2=_opt_f(row[43]),
            )
            if row[42] is not None
            else None
        )

        cutoff_dt = _as_opt_date(row[12])
        assert cutoff_dt is not None
        return CustomerDetailResponse(
            customer_id=int(row[0]),
            is_lens2_qualifying_customer=bool(row[1]),
            primary_qualifying_country=None if row[2] is None else str(row[2]),
            is_multi_country_customer=bool(row[3]),
            qualifying_paid_multi_country_customer=bool(row[4]),
            cohort_month=_as_opt_date(row[5]),
            first_any_transaction_at=row[6],
            last_any_transaction_at=row[7],
            first_qualifying_purchase_at=row[8],
            last_qualifying_purchase_at=row[9],
            first_qualifying_date=_as_opt_date(row[10]),
            last_qualifying_date=_as_opt_date(row[11]),
            as_of_cutoff_date=cutoff_dt,
            qualifying_paid_invoice_count=int(row[13]),
            qualifying_event_timestamp_count=int(row[14]),
            qualifying_purchase_day_count=int(row[15]),
            qualifying_paid_line_count=int(row[16]),
            qualifying_units_purchased=int(row[17]),
            qualifying_paid_spend=_f(row[18]),
            customer_qualifying_aov=_opt_f(row[19]),
            merchandise_cancellation_line_count=int(row[20]),
            merchandise_cancellation_invoice_count=int(row[21]),
            merchandise_cancellation_value=_f(row[22]),
            identified_net_merchandise_revenue=_f(row[23]),
            identified_operational_line_count=int(row[24]),
            identified_operational_charge_value=_f(row[25]),
            total_deduped_line_count=int(row[26]),
            cancellation_line_count=int(row[27]),
            active_span_days=None if row[28] is None else int(row[28]),
            is_repeat_customer_invoice=bool(row[29]),
            is_repeat_customer_timestamp=bool(row[30]),
            is_repeat_customer_day=bool(row[31]),
            is_active_trailing_90d_at_cutoff=bool(row[32]),
            rfm=rfm_block,
        )

    def get_rfm_summary(self) -> RfmSummaryResponse:
        """Return Phase 5 Task 5.4 segment summary directly from mart_rfm_segment_summary."""
        from backend.app.repositories.analytics_repo import MartDataNotReadyError

        _, rfm_seg_tbl = self._verify_rfm_ready()
        summary_tbl = self._qualify(MART_EXECUTIVE_KPI_SUMMARY_TABLE)
        try:
            exec_row = self._conn.execute(
                f"""
                SELECT
                    qualifying_customer_count,
                    identified_customer_count,
                    qualifying_order_count,
                    identified_gross_merchandise_sales
                FROM {summary_tbl}
                LIMIT 1
                """
            ).fetchone()
            seg_rows = self._conn.execute(
                f"""
                SELECT
                    rfm_segment,
                    customer_count,
                    customer_share,
                    total_qualifying_orders,
                    order_share,
                    total_monetary_spend,
                    spend_share,
                    min_recency_days,
                    avg_recency_days,
                    median_recency_days,
                    max_recency_days,
                    min_frequency_orders,
                    avg_frequency_orders,
                    median_frequency_orders,
                    max_frequency_orders,
                    min_monetary_spend,
                    avg_monetary_spend,
                    median_monetary_spend,
                    max_monetary_spend,
                    trailing_90d_active_customers,
                    single_order_customers
                FROM {rfm_seg_tbl}
                ORDER BY total_monetary_spend DESC, rfm_segment ASC
                """
            ).fetchall()
        except duckdb.Error as exc:
            raise MartDataNotReadyError(f"Failed to query RFM segment summary: {exc}") from exc

        qual_custs = int(exec_row[0]) if exec_row else 0
        ident_custs = int(exec_row[1]) if exec_row else 0
        qual_orders = int(exec_row[2]) if exec_row else 0
        qual_spend = _f(exec_row[3]) if exec_row else 0.0

        segments = [
            RfmSegmentSummaryItem(
                rfm_segment=str(r[0]),
                customer_count=int(r[1]),
                customer_share=_opt_f(r[2]),
                total_qualifying_orders=int(r[3]),
                order_share=_opt_f(r[4]),
                total_monetary_spend=_f(r[5]),
                spend_share=_opt_f(r[6]),
                min_recency_days=int(r[7]),
                avg_recency_days=_opt_f(r[8]),
                median_recency_days=_opt_f(r[9]),
                max_recency_days=int(r[10]),
                min_frequency_orders=int(r[11]),
                avg_frequency_orders=_opt_f(r[12]),
                median_frequency_orders=_opt_f(r[13]),
                max_frequency_orders=int(r[14]),
                min_monetary_spend=_f(r[15]),
                avg_monetary_spend=_opt_f(r[16]),
                median_monetary_spend=_opt_f(r[17]),
                max_monetary_spend=_f(r[18]),
                trailing_90d_active_customers=int(r[19]),
                single_order_customers=int(r[20]),
            )
            for r in seg_rows
        ]
        return RfmSummaryResponse(
            qualifying_customer_count=qual_custs,
            excluded_non_qualifying_identified_count=max(0, ident_custs - qual_custs),
            total_qualifying_orders=qual_orders,
            total_qualifying_spend=qual_spend,
            segment_count=len(segments),
            segments=segments,
        )
