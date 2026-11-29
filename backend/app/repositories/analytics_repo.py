"""Read-only analytical repository over Phase 4/5 DuckDB marts."""

from __future__ import annotations

import math
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

import duckdb

from backend.app.repositories.customers_repo import CustomerRepositoryMixin
from backend.app.repositories.products_repo import ProductRepositoryMixin
from backend.app.repositories.segments_repo import SegmentRepositoryMixin
from backend.app.schemas.cohorts import (
    CohortDetailResponse,
    CohortHorizonSummaryItem,
    CohortRetentionCell,
    CohortRetentionResponse,
    CohortSummaryItem,
    MonthlyRetentionPoint,
    MonthlyRetentionResponse,
)
from backend.app.schemas.common import MAX_PAGE_SIZE, PaginationMeta
from backend.app.schemas.overview import OverviewResponse
from backend.app.schemas.revenue import (
    RevenueSeasonalityResponse,
    RevenueTimeseriesPoint,
    RevenueTimeseriesResponse,
    RevenueTotalsSummary,
    WeekdayRevenueMetric,
)
from backend.pipeline.analytics import _compute_seasonality_overview
from backend.pipeline.cleaning import qualify_table
from backend.pipeline.marts import (
    MART_COHORT_RETENTION_MONTHLY_TABLE,
    MART_COMMERCIAL_DAILY_TABLE,
    MART_COMMERCIAL_MONTHLY_TABLE,
    MART_EXECUTIVE_KPI_SUMMARY_TABLE,
    MART_REFRESH_RUNS_TABLE,
)


class RepositoryError(RuntimeError):
    """Base error for API repository queries."""


class MartDataNotReadyError(RepositoryError):
    """Raised when required analytical marts are absent, unbuilt, or unreadable."""


class ResourceNotFoundError(RepositoryError):
    """Raised when a specific requested analytical resource does not exist."""


class InvalidQueryRangeError(ValueError):
    """Raised when user-supplied filter boundaries are logically inverted."""


def _f(val: object) -> float:
    return float(val) if val is not None else 0.0


def _opt_f(val: object) -> float | None:
    return None if val is None else float(val)


def _as_date(val: object) -> date:
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    return date.fromisoformat(str(val))


def _ratio(num: Decimal, den: Decimal, quantum: str) -> float | None:
    if den == 0:
        return None
    return float((num / den).quantize(Decimal(quantum), rounding=ROUND_HALF_UP))


class AnalyticsRepository(
    CustomerRepositoryMixin,
    ProductRepositoryMixin,
    SegmentRepositoryMixin,
):
    """Read-only parameterized repository querying DataLens DuckDB analytical marts."""

    def __init__(self, conn: duckdb.DuckDBPyConnection) -> None:
        self._conn = conn

    @staticmethod
    def _normalize_pagination(*, page: int, page_size: int, max_rows: int) -> tuple[int, int, int]:
        if page < 1:
            raise InvalidQueryRangeError("page must be >= 1.")
        effective_cap = min(MAX_PAGE_SIZE, max(1, int(max_rows)))
        if page_size < 1 or page_size > effective_cap:
            raise InvalidQueryRangeError(f"page_size must be between 1 and {effective_cap}.")
        offset = (int(page) - 1) * int(page_size)
        return int(page), int(page_size), offset

    @staticmethod
    def _build_pagination_meta(*, page: int, page_size: int, total_items: int) -> PaginationMeta:
        total_pages = math.ceil(total_items / page_size) if total_items > 0 else 0
        return PaginationMeta(
            page=page,
            page_size=page_size,
            total_items=total_items,
            total_pages=total_pages,
            has_next=(page < total_pages),
            has_previous=(page > 1 and total_pages > 0),
        )

    def _qualify(self, table_name: str) -> str:
        try:
            return qualify_table(self._conn, table_name)
        except duckdb.Error as exc:
            raise MartDataNotReadyError(
                f"Analytical mart table '{table_name}' is unavailable: {exc}"
            ) from exc

    def verify_marts_ready(self) -> tuple[str | None, datetime | None]:
        """Confirm that a succeeded mart refresh run exists in marts.mart_refresh_runs."""
        return self._verify_marts_ready()

    def _verify_marts_ready(self) -> tuple[str | None, datetime | None]:
        runs_tbl = self._qualify(MART_REFRESH_RUNS_TABLE)
        try:
            row = self._conn.execute(
                f"""
                SELECT mart_refresh_run_id, started_at_utc, status
                FROM {runs_tbl}
                ORDER BY started_at_utc DESC, mart_refresh_run_id DESC
                LIMIT 1
                """
            ).fetchone()
        except duckdb.Error as exc:
            raise MartDataNotReadyError(
                f"Analytical marts metadata table is unavailable: {exc}"
            ) from exc

        if row is None or str(row[2]) != "succeeded":
            raise MartDataNotReadyError(
                "No succeeded mart refresh run is available in marts.mart_refresh_runs."
            )
        return str(row[0]), row[1]

    def get_executive_overview(self) -> OverviewResponse:
        """Fetch the consolidated executive overview directly from mart_executive_kpi_summary."""
        run_id, run_at = self._verify_marts_ready()
        summary_tbl = self._qualify(MART_EXECUTIVE_KPI_SUMMARY_TABLE)
        try:
            row = self._conn.execute(
                f"""
                SELECT
                    summary_scope,
                    min_calendar_date,
                    max_calendar_date,
                    max_invoice_timestamp,
                    calendar_day_count,
                    active_trading_day_count,
                    deduped_fact_lines,
                    commercial_line_count,
                    qualifying_line_count,
                    unidentified_commercial_line_count,
                    nominal_price_line_count,
                    commercial_order_count,
                    qualifying_order_count,
                    unidentified_commercial_order_count,
                    merchandise_cancellation_invoice_count,
                    total_cancellation_invoice_count,
                    identified_customer_count,
                    qualifying_customer_count,
                    repeat_qualifying_customers,
                    single_order_qualifying_customers,
                    trailing_90d_active_customers_at_cutoff,
                    gross_merchandise_sales,
                    identified_gross_merchandise_sales,
                    unidentified_gross_merchandise_sales,
                    merchandise_cancellation_value,
                    identified_merchandise_cancellation_value,
                    net_merchandise_revenue,
                    identified_net_merchandise_revenue,
                    operational_charge_value,
                    operational_cancellation_value,
                    positive_cancel_exception_value,
                    excluded_bad_debt_value,
                    excluded_test_value,
                    total_fact_line_value,
                    merchandise_cancellation_rate,
                    identified_merchandise_cancellation_rate,
                    lens1_merchandise_aov,
                    lens2_qualifying_aov,
                    lifetime_repeat_purchase_rate,
                    repeat_order_share,
                    unidentified_commercial_line_share,
                    unidentified_commercial_value_share
                FROM {summary_tbl}
                LIMIT 1
                """
            ).fetchone()
        except duckdb.Error as exc:
            raise MartDataNotReadyError(f"Failed to query executive summary mart: {exc}") from exc

        if row is None:
            raise ResourceNotFoundError("Executive overview summary mart contains 0 rows.")

        max_ts: datetime = row[3]
        partial_final = max_ts.hour < 23 or max_ts.minute < 59 or max_ts.second < 59
        return OverviewResponse(
            summary_scope=str(row[0]),
            min_calendar_date=_as_date(row[1]),
            max_calendar_date=_as_date(row[2]),
            max_invoice_timestamp=max_ts,
            calendar_day_count=int(row[4]),
            active_trading_day_count=int(row[5]),
            partial_final_day_disclosed=partial_final,
            latest_mart_refresh_run_id=run_id,
            latest_mart_refresh_at_utc=run_at,
            deduped_fact_lines=int(row[6]),
            commercial_line_count=int(row[7]),
            qualifying_line_count=int(row[8]),
            unidentified_commercial_line_count=int(row[9]),
            nominal_price_line_count=int(row[10]),
            commercial_order_count=int(row[11]),
            qualifying_order_count=int(row[12]),
            unidentified_commercial_order_count=int(row[13]),
            merchandise_cancellation_invoice_count=int(row[14]),
            total_cancellation_invoice_count=int(row[15]),
            identified_customer_count=int(row[16]),
            qualifying_customer_count=int(row[17]),
            repeat_qualifying_customers=int(row[18]),
            single_order_qualifying_customers=int(row[19]),
            trailing_90d_active_customers_at_cutoff=int(row[20]),
            gross_merchandise_sales=_f(row[21]),
            identified_gross_merchandise_sales=_f(row[22]),
            unidentified_gross_merchandise_sales=_f(row[23]),
            merchandise_cancellation_value=_f(row[24]),
            identified_merchandise_cancellation_value=_f(row[25]),
            net_merchandise_revenue=_f(row[26]),
            identified_net_merchandise_revenue=_f(row[27]),
            operational_charge_value=_f(row[28]),
            operational_cancellation_value=_f(row[29]),
            positive_cancel_exception_value=_f(row[30]),
            excluded_bad_debt_value=_f(row[31]),
            excluded_test_value=_f(row[32]),
            total_fact_line_value=_f(row[33]),
            merchandise_cancellation_rate=_opt_f(row[34]),
            identified_merchandise_cancellation_rate=_opt_f(row[35]),
            lens1_merchandise_aov=_opt_f(row[36]),
            lens2_qualifying_aov=_opt_f(row[37]),
            lifetime_repeat_purchase_rate=_opt_f(row[38]),
            repeat_order_share=_opt_f(row[39]),
            unidentified_commercial_line_share=_opt_f(row[40]),
            unidentified_commercial_value_share=_opt_f(row[41]),
        )

    def get_revenue_timeseries(
        self,
        *,
        granularity: Literal["monthly", "daily"] = "monthly",
        start_date: date | None = None,
        end_date: date | None = None,
        include_partial: bool = True,
        active_trading_days_only: bool = False,
        max_rows: int = 5000,
    ) -> RevenueTimeseriesResponse:
        """Query parameterized monthly or daily revenue timeseries with additive totals."""
        if start_date is not None and end_date is not None and start_date > end_date:
            raise InvalidQueryRangeError("start_date must be on or before end_date.")
        self._verify_marts_ready()

        clauses: list[str] = []
        params: list[object] = []

        if granularity == "monthly":
            tbl = self._qualify(MART_COMMERCIAL_MONTHLY_TABLE)
            date_col = "period_month"
            sql_cols = """
                period_month,
                year_month,
                is_partial_period,
                commercial_line_count,
                qualifying_line_count,
                commercial_order_count,
                qualifying_order_count,
                unidentified_commercial_order_count,
                merchandise_cancellation_invoice_count,
                active_qualifying_customers,
                gross_merchandise_sales,
                identified_gross_merchandise_sales,
                unidentified_gross_merchandise_sales,
                merchandise_cancellation_value,
                net_merchandise_revenue,
                merchandise_cancellation_rate,
                lens1_merchandise_aov,
                lens2_qualifying_aov,
                unidentified_commercial_line_share,
                CAST(NULL AS INTEGER) AS day_of_week,
                CAST(NULL AS VARCHAR) AS day_name,
                CAST(NULL AS BOOLEAN) AS has_commercial_transactions,
                CAST(NULL AS VARCHAR) AS closure_reason,
                mom_retention_rate,
                trailing_90d_active_customers
            """
        else:
            tbl = self._qualify(MART_COMMERCIAL_DAILY_TABLE)
            date_col = "calendar_date"
            sql_cols = """
                calendar_date,
                STRFTIME(calendar_date, '%Y-%m') AS year_month,
                is_partial_period,
                commercial_line_count,
                qualifying_line_count,
                commercial_order_count,
                qualifying_order_count,
                unidentified_commercial_order_count,
                merchandise_cancellation_invoice_count,
                active_qualifying_customers,
                gross_merchandise_sales,
                identified_gross_merchandise_sales,
                unidentified_gross_merchandise_sales,
                merchandise_cancellation_value,
                net_merchandise_revenue,
                merchandise_cancellation_rate,
                lens1_merchandise_aov,
                lens2_qualifying_aov,
                unidentified_commercial_line_share,
                day_of_week,
                day_name,
                has_commercial_transactions,
                closure_reason,
                CAST(NULL AS DECIMAL(18, 6)) AS mom_retention_rate,
                CAST(NULL AS BIGINT) AS trailing_90d_active_customers
            """
            if active_trading_days_only:
                clauses.append("has_transactions = TRUE")

        if start_date is not None:
            clauses.append(f"{date_col} >= ?")
            params.append(start_date)
        if end_date is not None:
            clauses.append(f"{date_col} <= ?")
            params.append(end_date)
        if not include_partial:
            clauses.append("is_partial_period = FALSE")

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(int(max_rows))

        try:
            rows = self._conn.execute(
                f"""
                SELECT {sql_cols}
                FROM {tbl}
                {where_sql}
                ORDER BY {date_col} ASC
                LIMIT ?
                """,
                params,
            ).fetchall()
        except duckdb.Error as exc:
            raise MartDataNotReadyError(
                f"Failed to query {granularity} revenue mart: {exc}"
            ) from exc

        items: list[RevenueTimeseriesPoint] = []
        tot_comm_orders = 0
        tot_qual_orders = 0
        tot_unid_orders = 0
        tot_gms = Decimal("0")
        tot_ident_gms = Decimal("0")
        tot_unid_gms = Decimal("0")
        tot_cancel = Decimal("0")
        tot_net = Decimal("0")
        partial_cnt = 0

        for r in rows:
            is_partial = bool(r[2])
            if is_partial:
                partial_cnt += 1
            comm_ord = int(r[5])
            qual_ord = int(r[6])
            unid_ord = int(r[7])
            gms_d = Decimal(str(r[10]))
            ident_gms_d = Decimal(str(r[11]))
            unid_gms_d = Decimal(str(r[12]))
            cancel_d = Decimal(str(r[13]))
            net_d = Decimal(str(r[14]))

            tot_comm_orders += comm_ord
            tot_qual_orders += qual_ord
            tot_unid_orders += unid_ord
            tot_gms += gms_d
            tot_ident_gms += ident_gms_d
            tot_unid_gms += unid_gms_d
            tot_cancel += cancel_d
            tot_net += net_d

            items.append(
                RevenueTimeseriesPoint(
                    period_date=_as_date(r[0]),
                    year_month=str(r[1]),
                    is_partial_period=is_partial,
                    commercial_line_count=int(r[3]),
                    qualifying_line_count=int(r[4]),
                    commercial_order_count=comm_ord,
                    qualifying_order_count=qual_ord,
                    unidentified_commercial_order_count=unid_ord,
                    merchandise_cancellation_invoice_count=int(r[8]),
                    active_qualifying_customers=int(r[9]),
                    gross_merchandise_sales=float(gms_d),
                    identified_gross_merchandise_sales=float(ident_gms_d),
                    unidentified_gross_merchandise_sales=float(unid_gms_d),
                    merchandise_cancellation_value=float(cancel_d),
                    net_merchandise_revenue=float(net_d),
                    merchandise_cancellation_rate=_opt_f(r[15]),
                    lens1_merchandise_aov=_opt_f(r[16]),
                    lens2_qualifying_aov=_opt_f(r[17]),
                    unidentified_commercial_line_share=_opt_f(r[18]),
                    day_of_week=None if r[19] is None else int(r[19]),
                    day_name=None if r[20] is None else str(r[20]),
                    has_commercial_transactions=None if r[21] is None else bool(r[21]),
                    closure_reason=None if r[22] is None else str(r[22]),
                    mom_retention_rate=_opt_f(r[23]),
                    trailing_90d_active_customers=None if r[24] is None else int(r[24]),
                )
            )

        totals = RevenueTotalsSummary(
            total_commercial_orders=tot_comm_orders,
            total_qualifying_orders=tot_qual_orders,
            total_unidentified_orders=tot_unid_orders,
            total_gross_merchandise_sales=float(tot_gms),
            total_identified_gross_merchandise_sales=float(tot_ident_gms),
            total_unidentified_gross_merchandise_sales=float(tot_unid_gms),
            total_merchandise_cancellation_value=float(tot_cancel),
            total_net_merchandise_revenue=float(tot_net),
            period_cancellation_rate=_ratio(tot_cancel, tot_gms, "0.000001"),
            period_lens1_aov=_ratio(tot_gms, Decimal(tot_comm_orders), "0.0001"),
            period_lens2_aov=_ratio(tot_ident_gms, Decimal(tot_qual_orders), "0.0001"),
        )
        return RevenueTimeseriesResponse(
            granularity=granularity,
            start_date=start_date,
            end_date=end_date,
            include_partial=include_partial,
            active_trading_days_only=active_trading_days_only,
            total_points=len(items),
            partial_points_included=partial_cnt,
            totals=totals,
            items=items,
        )

    def get_revenue_seasonality(self) -> RevenueSeasonalityResponse:
        """Reuse Phase 5 full-month seasonality and weekday breakdown directly."""
        self._verify_marts_ready()
        try:
            seas = _compute_seasonality_overview(self._conn)
        except duckdb.Error as exc:
            raise MartDataNotReadyError(f"Failed to compute revenue seasonality: {exc}") from exc

        return RevenueSeasonalityResponse(
            full_months_count=seas.full_months_count,
            partial_months_count=seas.partial_months_count,
            jan_nov_2010_gms=float(seas.jan_nov_2010_gms),
            jan_nov_2011_gms=float(seas.jan_nov_2011_gms),
            jan_nov_yoy_gms_change=float(seas.jan_nov_yoy_gms_change),
            jan_nov_yoy_gms_pct=_opt_f(seas.jan_nov_yoy_gms_pct),
            jan_nov_2010_orders=seas.jan_nov_2010_orders,
            jan_nov_2011_orders=seas.jan_nov_2011_orders,
            q4_sep_nov_2010_gms=float(seas.q4_sep_nov_2010_gms),
            q4_sep_nov_2011_gms=float(seas.q4_sep_nov_2011_gms),
            peak_month=seas.peak_month,
            peak_month_gms=_opt_f(seas.peak_month_gms),
            trough_full_month=seas.trough_full_month,
            trough_full_month_gms=_opt_f(seas.trough_full_month_gms),
            weekday_breakdown=[
                WeekdayRevenueMetric(
                    day_of_week=dow,
                    day_name=name,
                    calendar_days=cal_d,
                    active_days=act_d,
                    gross_merchandise_sales=float(gms),
                    avg_gms_per_open_day=_opt_f(avg_gms),
                    commercial_order_count=orders,
                )
                for dow, name, cal_d, act_d, gms, avg_gms, orders in seas.weekday_rows
            ],
        )

    def _build_cohort_summaries(self, cells: list[CohortRetentionCell]) -> list[CohortSummaryItem]:
        by_cohort: dict[str, list[CohortRetentionCell]] = {}
        for cell in cells:
            by_cohort.setdefault(cell.cohort_year_month, []).append(cell)

        summaries: list[CohortSummaryItem] = []
        for ym in sorted(by_cohort):
            c_cells = by_cohort[ym]
            rate_by_idx = {c.period_index: c.cohort_retention_rate for c in c_cells}
            summaries.append(
                CohortSummaryItem(
                    cohort_year_month=ym,
                    cohort_month=c_cells[0].cohort_month,
                    cohort_size=c_cells[0].cohort_size,
                    is_left_censored_launch_cohort=(ym == "2009-12"),
                    max_observed_period_index=max(c.period_index for c in c_cells),
                    total_gross_merch_revenue=round(
                        sum(c.cohort_period_gross_merch_revenue for c in c_cells), 4
                    ),
                    m1_retention_rate=rate_by_idx.get(1),
                    m3_retention_rate=rate_by_idx.get(3),
                    m6_retention_rate=rate_by_idx.get(6),
                    m12_retention_rate=rate_by_idx.get(12),
                )
            )
        return summaries

    def get_cohort_retention(
        self,
        *,
        cohort_start: str | None = None,
        cohort_end: str | None = None,
        max_period_index: int | None = None,
        include_partial: bool = False,
        exclude_left_censored_2009_12: bool = False,
        max_rows: int = 5000,
    ) -> CohortRetentionResponse:
        """Query parameterized cohort retention matrix, horizon rates & summaries."""
        if cohort_start is not None and cohort_end is not None and cohort_start > cohort_end:
            raise InvalidQueryRangeError("cohort_start must be on or before cohort_end.")
        self._verify_marts_ready()

        cohort_tbl = self._qualify(MART_COHORT_RETENTION_MONTHLY_TABLE)
        clauses: list[str] = []
        params: list[object] = []

        if cohort_start is not None:
            clauses.append("cohort_year_month >= ?")
            params.append(cohort_start)
        if cohort_end is not None:
            clauses.append("cohort_year_month <= ?")
            params.append(cohort_end)
        if max_period_index is not None:
            clauses.append("period_index <= ?")
            params.append(int(max_period_index))
        if not include_partial:
            clauses.append("is_partial_period = FALSE")
        if exclude_left_censored_2009_12:
            clauses.append("cohort_year_month <> '2009-12'")

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        limit_val = max(1, int(max_rows))
        try:
            raw_cohorts = self._conn.execute(
                f"""
                SELECT
                    cohort_year_month,
                    MIN(cohort_month) AS cohort_month,
                    MAX(cohort_size) AS cohort_size,
                    MAX(period_index) AS max_observed_period_index,
                    CAST(
                        COALESCE(SUM(cohort_period_gross_merch_revenue), 0) AS DECIMAL(18, 4)
                    ) AS total_gross_merch_revenue,
                    MAX(cohort_retention_rate) FILTER (WHERE period_index = 1) AS m1_ret,
                    MAX(cohort_retention_rate) FILTER (WHERE period_index = 3) AS m3_ret,
                    MAX(cohort_retention_rate) FILTER (WHERE period_index = 6) AS m6_ret,
                    MAX(cohort_retention_rate) FILTER (WHERE period_index = 12) AS m12_ret,
                    COUNT(*) AS cohort_cell_count
                FROM {cohort_tbl}
                {where_sql}
                GROUP BY cohort_year_month
                ORDER BY cohort_year_month ASC
                """,
                params,
            ).fetchall()
            raw_cells = self._conn.execute(
                f"""
                SELECT
                    cohort_month,
                    cohort_year_month,
                    period_month,
                    period_year_month,
                    period_index,
                    is_partial_period,
                    cohort_size,
                    retained_customers,
                    in_period_repeat_customers,
                    cohort_period_orders,
                    cohort_period_lines,
                    cohort_period_gross_merch_revenue,
                    cohort_retention_rate,
                    cohort_period_aov
                FROM {cohort_tbl}
                {where_sql}
                ORDER BY cohort_month ASC, period_index ASC
                LIMIT ?
                """,
                [*params, limit_val],
            ).fetchall()
            raw_horizons = self._conn.execute(
                f"""
                SELECT
                    period_index,
                    COUNT(*) AS cohorts_observed,
                    COALESCE(SUM(cohort_size), 0) AS total_cohort_size,
                    COALESCE(SUM(retained_customers), 0) AS total_retained,
                    CAST(
                        CAST(SUM(retained_customers) AS DECIMAL(18, 6))
                        / NULLIF(CAST(SUM(cohort_size) AS DECIMAL(18, 6)), 0)
                        AS DECIMAL(18, 6)
                    ) AS weighted_retention_rate
                FROM {cohort_tbl}
                {where_sql}
                GROUP BY period_index
                ORDER BY period_index ASC
                """,
                params,
            ).fetchall()
        except duckdb.Error as exc:
            raise MartDataNotReadyError(f"Failed to query cohort retention mart: {exc}") from exc

        cohorts = [
            CohortSummaryItem(
                cohort_year_month=str(r[0]),
                cohort_month=_as_date(r[1]),
                cohort_size=int(r[2]),
                is_left_censored_launch_cohort=(str(r[0]) == "2009-12"),
                max_observed_period_index=int(r[3]),
                total_gross_merch_revenue=round(_f(r[4]), 4),
                m1_retention_rate=_opt_f(r[5]),
                m3_retention_rate=_opt_f(r[6]),
                m6_retention_rate=_opt_f(r[7]),
                m12_retention_rate=_opt_f(r[8]),
            )
            for r in raw_cohorts
        ]
        total_cells_full = sum(int(r[9]) for r in raw_cohorts)

        cells = [
            CohortRetentionCell(
                cohort_month=_as_date(r[0]),
                cohort_year_month=str(r[1]),
                period_month=_as_date(r[2]),
                period_year_month=str(r[3]),
                period_index=int(r[4]),
                is_partial_period=bool(r[5]),
                cohort_size=int(r[6]),
                retained_customers=int(r[7]),
                in_period_repeat_customers=int(r[8]),
                cohort_period_orders=int(r[9]),
                cohort_period_lines=int(r[10]),
                cohort_period_gross_merch_revenue=_f(r[11]),
                cohort_retention_rate=_opt_f(r[12]),
                cohort_period_aov=_opt_f(r[13]),
            )
            for r in raw_cells
        ]
        horizons = [
            CohortHorizonSummaryItem(
                period_index=int(r[0]),
                cohorts_observed=int(r[1]),
                total_cohort_size=int(r[2]),
                total_retained_customers=int(r[3]),
                weighted_retention_rate=_opt_f(r[4]),
            )
            for r in raw_horizons
        ]
        returned_cnt = len(cells)
        return CohortRetentionResponse(
            cohort_start=cohort_start,
            cohort_end=cohort_end,
            max_period_index=max_period_index,
            include_partial=include_partial,
            exclude_left_censored_2009_12=exclude_left_censored_2009_12,
            left_censored_2009_12_disclosed=any(c.is_left_censored_launch_cohort for c in cohorts),
            distinct_cohorts=len(cohorts),
            total_cells=total_cells_full,
            returned_cells=returned_cnt,
            truncated=(returned_cnt < total_cells_full),
            cohorts=cohorts,
            horizon_summary=horizons,
            cells=cells,
        )

    def get_cohort_detail(
        self,
        cohort_year_month: str,
        *,
        include_partial: bool = False,
    ) -> CohortDetailResponse:
        """Fetch full trajectory for one specific cohort, raising 404 when absent."""
        self._verify_marts_ready()
        cohort_tbl = self._qualify(MART_COHORT_RETENTION_MONTHLY_TABLE)
        try:
            exists_row = self._conn.execute(
                f"SELECT COUNT(*) FROM {cohort_tbl} WHERE cohort_year_month = ?",
                [cohort_year_month],
            ).fetchone()
            if exists_row is None or int(exists_row[0]) == 0:
                raise ResourceNotFoundError(
                    f"Acquisition cohort '{cohort_year_month}' was not found."
                )

            clauses = ["cohort_year_month = ?"]
            params: list[object] = [cohort_year_month]
            if not include_partial:
                clauses.append("is_partial_period = FALSE")
            where_sql = " AND ".join(clauses)
            rows = self._conn.execute(
                f"""
                SELECT
                    cohort_month,
                    cohort_year_month,
                    period_month,
                    period_year_month,
                    period_index,
                    is_partial_period,
                    cohort_size,
                    retained_customers,
                    in_period_repeat_customers,
                    cohort_period_orders,
                    cohort_period_lines,
                    cohort_period_gross_merch_revenue,
                    cohort_retention_rate,
                    cohort_period_aov
                FROM {cohort_tbl}
                WHERE {where_sql}
                ORDER BY period_index ASC
                """,
                params,
            ).fetchall()
        except duckdb.Error as exc:
            raise MartDataNotReadyError(
                f"Failed to query cohort '{cohort_year_month}': {exc}"
            ) from exc

        if not rows:
            raise ResourceNotFoundError(
                f"Acquisition cohort '{cohort_year_month}' has only partial-period observations; "
                "pass include_partial=true to inspect."
            )

        cells = [
            CohortRetentionCell(
                cohort_month=_as_date(r[0]),
                cohort_year_month=str(r[1]),
                period_month=_as_date(r[2]),
                period_year_month=str(r[3]),
                period_index=int(r[4]),
                is_partial_period=bool(r[5]),
                cohort_size=int(r[6]),
                retained_customers=int(r[7]),
                in_period_repeat_customers=int(r[8]),
                cohort_period_orders=int(r[9]),
                cohort_period_lines=int(r[10]),
                cohort_period_gross_merch_revenue=_f(r[11]),
                cohort_retention_rate=_opt_f(r[12]),
                cohort_period_aov=_opt_f(r[13]),
            )
            for r in rows
        ]
        summary = self._build_cohort_summaries(cells)[0]
        return CohortDetailResponse(
            summary=summary,
            include_partial=include_partial,
            trajectory=cells,
        )

    def get_monthly_retention(
        self,
        *,
        start_date: date | None = None,
        end_date: date | None = None,
        include_partial: bool = True,
        max_rows: int = 5000,
    ) -> MonthlyRetentionResponse:
        """Fetch monthly active, MoM retention, and rolling 90d active series."""
        if start_date is not None and end_date is not None and start_date > end_date:
            raise InvalidQueryRangeError("start_date must be on or before end_date.")
        self._verify_marts_ready()

        monthly_tbl = self._qualify(MART_COMMERCIAL_MONTHLY_TABLE)
        clauses: list[str] = []
        params: list[object] = []
        if start_date is not None:
            clauses.append("period_month >= ?")
            params.append(start_date)
        if end_date is not None:
            clauses.append("period_month <= ?")
            params.append(end_date)
        if not include_partial:
            clauses.append("is_partial_period = FALSE")

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(int(max_rows))
        try:
            rows = self._conn.execute(
                f"""
                SELECT
                    period_month,
                    year_month,
                    is_partial_period,
                    active_qualifying_customers,
                    new_qualifying_customers,
                    returning_qualifying_customers,
                    in_period_repeat_customers,
                    mom_retained_customers,
                    trailing_90d_active_customers,
                    mom_retention_rate,
                    returning_customer_share,
                    in_period_repeat_customer_share
                FROM {monthly_tbl}
                {where_sql}
                ORDER BY period_month ASC
                LIMIT ?
                """,
                params,
            ).fetchall()
        except duckdb.Error as exc:
            raise MartDataNotReadyError(f"Failed to query monthly retention mart: {exc}") from exc

        items = [
            MonthlyRetentionPoint(
                period_month=_as_date(r[0]),
                year_month=str(r[1]),
                is_partial_period=bool(r[2]),
                active_qualifying_customers=int(r[3]),
                new_qualifying_customers=int(r[4]),
                returning_qualifying_customers=int(r[5]),
                in_period_repeat_customers=int(r[6]),
                mom_retained_customers=None if r[7] is None else int(r[7]),
                trailing_90d_active_customers=int(r[8]),
                mom_retention_rate=_opt_f(r[9]),
                returning_customer_share=_opt_f(r[10]),
                in_period_repeat_customer_share=_opt_f(r[11]),
            )
            for r in rows
        ]
        return MonthlyRetentionResponse(
            start_date=start_date,
            end_date=end_date,
            include_partial=include_partial,
            total_months=len(items),
            items=items,
        )
