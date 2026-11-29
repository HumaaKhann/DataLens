"""Product performance and return/cancellation repository queries."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

import duckdb

from backend.app.schemas.products import (
    ProductDetailResponse,
    ProductListItem,
    ProductListResponse,
    ProductMonthlyPoint,
    ProductReturnsSummaryResponse,
    ReturnTrendMonthlyPoint,
    SkuCategoryAuditItem,
)
from backend.pipeline.analytics_batch2 import compute_product_performance_and_cancellation
from backend.pipeline.core import DIM_PRODUCT_TABLE, FACT_INVOICE_LINES_TABLE
from backend.pipeline.marts import (
    MART_COMMERCIAL_MONTHLY_TABLE,
    MART_EXECUTIVE_KPI_SUMMARY_TABLE,
)

_PRODUCT_SORT_MAP: dict[str, str] = {
    "gms": "gms",
    "net_revenue": "net_revenue",
    "cancel_value": "cancel_value",
    "cancel_to_gross_ratio": "cancel_to_gross_ratio",
    "paid_units": "paid_units",
    "paid_lines": "paid_lines",
    "stock_code": "stock_code",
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


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class ProductRepositoryMixin:
    """Task 7.6 read-only SKU and cancellation analytics methods."""

    _conn: duckdb.DuckDBPyConnection

    def _qualify(self, table_name: str) -> str: ...
    def _verify_marts_ready(self) -> tuple[str | None, datetime | None]: ...
    def _build_pagination_meta(self, *, page: int, page_size: int, total_items: int) -> Any: ...
    def _normalize_pagination(
        self, *, page: int, page_size: int, max_rows: int
    ) -> tuple[int, int, int]: ...

    def get_products(
        self,
        *,
        merchandise_only: bool = True,
        search: str | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        min_paid_lines: int = 0,
        min_gms: float | None = None,
        negative_net_only: bool = False,
        sort_by: Literal[
            "gms",
            "net_revenue",
            "cancel_value",
            "cancel_to_gross_ratio",
            "paid_units",
            "paid_lines",
            "stock_code",
        ] = "gms",
        sort_order: Literal["asc", "desc"] = "desc",
        page: int = 1,
        page_size: int = 50,
        max_rows: int = 5000,
    ) -> ProductListResponse:
        """Query paginated SKU performance & C-cancellation exposure over core facts & dims."""
        from backend.app.repositories.analytics_repo import (
            InvalidQueryRangeError,
            MartDataNotReadyError,
        )

        if start_date is not None and end_date is not None and start_date > end_date:
            raise InvalidQueryRangeError("start_date must be on or before end_date.")

        self._verify_marts_ready()
        dim_prod = self._qualify(DIM_PRODUCT_TABLE)
        fact_tbl = self._qualify(FACT_INVOICE_LINES_TABLE)
        page_num, effective_size, offset = self._normalize_pagination(
            page=page, page_size=page_size, max_rows=max_rows
        )

        date_clauses: list[str] = []
        date_params: list[object] = []
        if start_date is not None:
            date_clauses.append("f.calendar_date >= ?")
            date_params.append(start_date)
        if end_date is not None:
            date_clauses.append("f.calendar_date <= ?")
            date_params.append(end_date)
        date_where = f"WHERE {' AND '.join(date_clauses)}" if date_clauses else ""

        outer_clauses: list[str] = []
        outer_params: list[object] = []
        if merchandise_only:
            outer_clauses.append("is_confirmed_merchandise = TRUE")
        if search is not None and search.strip():
            like_pat = f"%{_escape_like(search.strip())}%"
            outer_clauses.append(
                "(stock_code ILIKE ? ESCAPE '\\' OR COALESCE(description, '') ILIKE ? ESCAPE '\\')"
            )
            outer_params.extend([like_pat, like_pat])
        if start_date is not None or end_date is not None:
            outer_clauses.append("(paid_lines > 0 OR cancel_lines > 0 OR writeoff_lines > 0)")
        if min_paid_lines > 0:
            outer_clauses.append("paid_lines >= ?")
            outer_params.append(int(min_paid_lines))
        if min_gms is not None:
            outer_clauses.append("gms >= ?")
            outer_params.append(float(min_gms))
        if negative_net_only:
            outer_clauses.append("net_revenue < 0")

        outer_where = f"WHERE {' AND '.join(outer_clauses)}" if outer_clauses else ""
        order_col = _PRODUCT_SORT_MAP[sort_by]
        order_dir = _SORT_DIR_MAP[sort_order]
        order_sql = (
            f"ORDER BY {order_col} {order_dir}, stock_code ASC"
            if sort_by != "stock_code"
            else f"ORDER BY stock_code {order_dir}"
        )

        base_cte = f"""
            WITH sku_agg AS (
                SELECT
                    d.stock_code_canonical AS stock_code,
                    d.stock_code_category,
                    d.is_confirmed_merchandise,
                    COALESCE(
                        d.canonical_merchandise_description,
                        d.operational_description
                    ) AS description,
                    COUNT(*) FILTER (WHERE f.is_lens1_commercial) AS paid_lines,
                    COUNT(DISTINCT f.invoice) FILTER (WHERE f.is_lens1_commercial) AS paid_orders,
                    COALESCE(SUM(f.quantity) FILTER (WHERE f.is_lens1_commercial), 0) AS paid_units,
                    CAST(
                        COALESCE(SUM(f.line_value) FILTER (WHERE f.is_lens1_commercial), 0)
                        AS DECIMAL(18, 4)
                    ) AS gms,
                    COUNT(*) FILTER (
                        WHERE f.disposition_class = 'cancellation_C_merchandise'
                    ) AS cancel_lines,
                    COUNT(DISTINCT f.invoice) FILTER (
                        WHERE f.disposition_class = 'cancellation_C_merchandise'
                    ) AS cancel_invoices,
                    COALESCE(
                        -SUM(f.quantity) FILTER (
                            WHERE f.disposition_class = 'cancellation_C_merchandise'
                        ),
                        0
                    ) AS cancel_units,
                    CAST(
                        COALESCE(
                            -SUM(f.line_value) FILTER (
                                WHERE f.disposition_class = 'cancellation_C_merchandise'
                            ),
                            0
                        ) AS DECIMAL(18, 4)
                    ) AS cancel_value,
                    CAST(
                        COALESCE(SUM(f.line_value) FILTER (WHERE f.is_lens1_commercial), 0)
                        - COALESCE(
                            -SUM(f.line_value) FILTER (
                                WHERE f.disposition_class = 'cancellation_C_merchandise'
                            ),
                            0
                        ) AS DECIMAL(18, 4)
                    ) AS net_revenue,
                    CAST(
                        COALESCE(
                            -SUM(f.line_value) FILTER (
                                WHERE f.disposition_class = 'cancellation_C_merchandise'
                            ),
                            0
                        ) / NULLIF(
                            COALESCE(SUM(f.line_value) FILTER (WHERE f.is_lens1_commercial), 0),
                            0
                        ) AS DECIMAL(18, 6)
                    ) AS cancel_to_gross_ratio,
                    CAST(
                        COALESCE(
                            SUM(f.line_value) FILTER (
                                WHERE f.is_lens1_commercial AND f.customer_id IS NULL
                            ),
                            0
                        ) / NULLIF(
                            COALESCE(SUM(f.line_value) FILTER (WHERE f.is_lens1_commercial), 0),
                            0
                        ) AS DECIMAL(18, 6)
                    ) AS unidentified_gms_share,
                    COUNT(*) FILTER (
                        WHERE f.is_inventory_writeoff
                    ) AS writeoff_lines
                FROM {dim_prod} AS d
                LEFT JOIN (
                    SELECT
                        stock_code_canonical,
                        invoice,
                        quantity,
                        line_value,
                        customer_id,
                        is_lens1_commercial,
                        is_inventory_writeoff,
                        disposition_class
                    FROM {fact_tbl} AS f
                    {date_where}
                ) AS f
                  ON d.stock_code_canonical = f.stock_code_canonical
                GROUP BY
                    d.stock_code_canonical,
                    d.stock_code_category,
                    d.is_confirmed_merchandise,
                    d.canonical_merchandise_description,
                    d.operational_description
            )
        """
        all_params = [*date_params, *outer_params]
        try:
            count_row = self._conn.execute(
                f"{base_cte} SELECT COUNT(*) FROM sku_agg {outer_where}",
                all_params,
            ).fetchone()
            total_items = int(count_row[0]) if count_row else 0
            rows = self._conn.execute(
                f"""
                {base_cte}
                SELECT
                    stock_code,
                    stock_code_category,
                    is_confirmed_merchandise,
                    description,
                    paid_lines,
                    paid_orders,
                    paid_units,
                    gms,
                    cancel_lines,
                    cancel_invoices,
                    cancel_units,
                    cancel_value,
                    net_revenue,
                    cancel_to_gross_ratio,
                    unidentified_gms_share,
                    writeoff_lines
                FROM sku_agg
                {outer_where}
                {order_sql}
                LIMIT ? OFFSET ?
                """,
                [*all_params, effective_size, offset],
            ).fetchall()
        except duckdb.Error as exc:
            raise MartDataNotReadyError(f"Failed to query products catalog: {exc}") from exc

        items = [
            ProductListItem(
                stock_code=str(r[0]),
                stock_code_category=str(r[1]),
                is_confirmed_merchandise=bool(r[2]),
                description=None if r[3] is None else str(r[3]),
                paid_lines=int(r[4]),
                paid_orders=int(r[5]),
                paid_units=int(r[6]),
                gms=_f(r[7]),
                cancel_lines=int(r[8]),
                cancel_invoices=int(r[9]),
                cancel_units=int(r[10]),
                cancel_value=_f(r[11]),
                net_revenue=_f(r[12]),
                cancel_to_gross_ratio=_opt_f(r[13]),
                unidentified_gms_share=_opt_f(r[14]),
                writeoff_lines=int(r[15]),
            )
            for r in rows
        ]
        return ProductListResponse(
            merchandise_only=merchandise_only,
            search=search,
            start_date=start_date,
            end_date=end_date,
            min_paid_lines=min_paid_lines,
            min_gms=min_gms,
            negative_net_only=negative_net_only,
            sort_by=sort_by,
            sort_order=sort_order,
            pagination=self._build_pagination_meta(
                page=page_num, page_size=effective_size, total_items=total_items
            ),
            items=items,
        )

    def get_product_detail(self, stock_code: str) -> ProductDetailResponse:
        """Fetch SKU metadata, lifetime metrics, and monthly trajectory."""
        from backend.app.repositories.analytics_repo import (
            MartDataNotReadyError,
            ResourceNotFoundError,
        )

        self._verify_marts_ready()
        dim_prod = self._qualify(DIM_PRODUCT_TABLE)
        fact_tbl = self._qualify(FACT_INVOICE_LINES_TABLE)
        summary_tbl = self._qualify(MART_EXECUTIVE_KPI_SUMMARY_TABLE)
        try:
            meta_row = self._conn.execute(
                f"""
                SELECT
                    stock_code_canonical,
                    stock_code_category,
                    is_confirmed_merchandise,
                    canonical_merchandise_description,
                    operational_description,
                    description_variant_count,
                    raw_code_variants
                FROM {dim_prod}
                WHERE UPPER(stock_code_canonical) = UPPER(?)
                LIMIT 1
                """,
                [stock_code],
            ).fetchone()
            if meta_row is None:
                raise ResourceNotFoundError(f"StockCode '{stock_code}' was not found.")

            canon_code = str(meta_row[0])
            tot_gms_row = self._conn.execute(
                f"SELECT gross_merchandise_sales FROM {summary_tbl} LIMIT 1"
            ).fetchone()
            total_lens1_gms = float(tot_gms_row[0]) if tot_gms_row and tot_gms_row[0] else 0.0

            agg_row = self._conn.execute(
                f"""
                SELECT
                    COUNT(*) FILTER (WHERE is_lens1_commercial),
                    COUNT(DISTINCT invoice) FILTER (WHERE is_lens1_commercial),
                    COALESCE(SUM(quantity) FILTER (WHERE is_lens1_commercial), 0),
                    CAST(
                        COALESCE(SUM(line_value) FILTER (WHERE is_lens1_commercial), 0)
                        AS DECIMAL(18, 4)
                    ),
                    COUNT(*) FILTER (WHERE disposition_class = 'cancellation_C_merchandise'),
                    COUNT(DISTINCT invoice) FILTER (
                        WHERE disposition_class = 'cancellation_C_merchandise'
                    ),
                    COALESCE(
                        -SUM(quantity) FILTER (
                            WHERE disposition_class = 'cancellation_C_merchandise'
                        ),
                        0
                    ),
                    CAST(
                        COALESCE(
                            -SUM(line_value) FILTER (
                                WHERE disposition_class = 'cancellation_C_merchandise'
                            ),
                            0
                        ) AS DECIMAL(18, 4)
                    ),
                    CAST(
                        COALESCE(
                            SUM(line_value) FILTER (
                                WHERE is_lens1_commercial AND customer_id IS NULL
                            ),
                            0
                        ) / NULLIF(
                            COALESCE(SUM(line_value) FILTER (WHERE is_lens1_commercial), 0),
                            0
                        ) AS DECIMAL(18, 6)
                    ),
                    COUNT(*) FILTER (WHERE is_inventory_writeoff),
                    MIN(calendar_date),
                    MAX(calendar_date)
                FROM {fact_tbl}
                WHERE stock_code_canonical = ?
                """,
                [canon_code],
            ).fetchone()
            month_rows = self._conn.execute(
                f"""
                SELECT
                    CAST(DATE_TRUNC('month', calendar_date) AS DATE) AS period_month,
                    STRFTIME(calendar_date, '%Y-%m') AS year_month,
                    COUNT(*) FILTER (WHERE is_lens1_commercial) AS paid_lines,
                    COUNT(DISTINCT invoice) FILTER (WHERE is_lens1_commercial) AS paid_orders,
                    COALESCE(SUM(quantity) FILTER (WHERE is_lens1_commercial), 0) AS paid_units,
                    CAST(
                        COALESCE(SUM(line_value) FILTER (WHERE is_lens1_commercial), 0)
                        AS DECIMAL(18, 4)
                    ) AS gms,
                    COUNT(*) FILTER (
                        WHERE disposition_class = 'cancellation_C_merchandise'
                    ) AS cancel_lines,
                    COUNT(DISTINCT invoice) FILTER (
                        WHERE disposition_class = 'cancellation_C_merchandise'
                    ) AS cancel_invoices,
                    CAST(
                        COALESCE(
                            -SUM(line_value) FILTER (
                                WHERE disposition_class = 'cancellation_C_merchandise'
                            ),
                            0
                        ) AS DECIMAL(18, 4)
                    ) AS cancel_value
                FROM {fact_tbl}
                WHERE stock_code_canonical = ?
                GROUP BY period_month, year_month
                HAVING COUNT(*) FILTER (
                    WHERE is_lens1_commercial
                       OR disposition_class = 'cancellation_C_merchandise'
                ) > 0
                ORDER BY period_month ASC
                """,
                [canon_code],
            ).fetchall()
        except duckdb.Error as exc:
            raise MartDataNotReadyError(f"Failed to query product detail: {exc}") from exc

        assert agg_row is not None
        gms_val = _f(agg_row[3])
        cancel_val = _f(agg_row[7])
        net_val = round(gms_val - cancel_val, 4)
        return ProductDetailResponse(
            stock_code=canon_code,
            stock_code_category=str(meta_row[1]),
            is_confirmed_merchandise=bool(meta_row[2]),
            description=None if meta_row[3] is None else str(meta_row[3]),
            operational_description=None if meta_row[4] is None else str(meta_row[4]),
            description_variant_count=int(meta_row[5]),
            raw_code_variants=int(meta_row[6]),
            paid_lines=int(agg_row[0]),
            paid_orders=int(agg_row[1]),
            paid_units=int(agg_row[2]),
            gms=gms_val,
            gms_share=round(gms_val / total_lens1_gms, 6) if total_lens1_gms > 0 else None,
            cancel_lines=int(agg_row[4]),
            cancel_invoices=int(agg_row[5]),
            cancel_units=int(agg_row[6]),
            cancel_value=cancel_val,
            net_revenue=net_val,
            cancel_to_gross_ratio=round(cancel_val / gms_val, 6) if gms_val > 0 else None,
            unidentified_gms_share=_opt_f(agg_row[8]),
            writeoff_lines=int(agg_row[9]),
            first_seen_date=_as_opt_date(agg_row[10]),
            last_seen_date=_as_opt_date(agg_row[11]),
            terminology_note=(
                "C-prefixed invoices represent unlinked merchandise cancellation exposure; "
                "original order invoice linkage is absent in Online Retail II."
            ),
            monthly_series=[
                ProductMonthlyPoint(
                    period_month=_as_opt_date(mr[0]) or date(1970, 1, 1),
                    year_month=str(mr[1]),
                    paid_lines=int(mr[2]),
                    paid_orders=int(mr[3]),
                    paid_units=int(mr[4]),
                    gms=_f(mr[5]),
                    cancel_lines=int(mr[6]),
                    cancel_invoices=int(mr[7]),
                    cancel_value=_f(mr[8]),
                    net_revenue=round(_f(mr[5]) - _f(mr[8]), 4),
                )
                for mr in month_rows
            ],
        )

    def get_product_returns_summary(
        self,
        *,
        min_lines: int = 20,
        min_gms: float = 1000.0,
        include_partial_monthly: bool = True,
    ) -> ProductReturnsSummaryResponse:
        """Reuse Phase 5 Task 5.6 SKU & cancellation analytics plus monthly trend."""
        from backend.app.repositories.analytics_repo import MartDataNotReadyError

        self._verify_marts_ready()
        monthly_tbl = self._qualify(MART_COMMERCIAL_MONTHLY_TABLE)
        try:
            report = compute_product_performance_and_cancellation(
                self._conn,
                min_lines=int(min_lines),
                min_gms=Decimal(str(min_gms)),
            )
            where_sql = "" if include_partial_monthly else "WHERE is_partial_period = FALSE"
            trend_rows = self._conn.execute(
                f"""
                SELECT
                    period_month,
                    year_month,
                    is_partial_period,
                    gross_merchandise_sales,
                    merchandise_cancellation_value,
                    net_merchandise_revenue,
                    merchandise_cancellation_rate,
                    merchandise_cancellation_invoice_count
                FROM {monthly_tbl}
                {where_sql}
                ORDER BY period_month ASC
                """
            ).fetchall()
        except duckdb.Error as exc:
            raise MartDataNotReadyError(
                f"Failed to compute product returns summary: {exc}"
            ) from exc

        def _sku_item(row: Any, *, category: str = "confirmed_merchandise") -> ProductListItem:
            return ProductListItem(
                stock_code=row.stock_code,
                stock_code_category=category,
                is_confirmed_merchandise=True,
                description=row.description,
                paid_lines=row.paid_lines,
                paid_orders=row.paid_orders,
                paid_units=row.paid_units,
                gms=float(row.gms),
                cancel_lines=row.cancel_lines,
                cancel_invoices=row.cancel_invoices,
                cancel_units=row.cancel_units,
                cancel_value=float(row.cancel_value),
                net_revenue=float(row.net_revenue),
                cancel_to_gross_ratio=_opt_f(row.cancel_to_gross_ratio),
                unidentified_gms_share=_opt_f(row.unidentified_gms_share),
                writeoff_lines=row.writeoff_lines,
            )

        return ProductReturnsSummaryResponse(
            total_canonical_skus=report.total_canonical_skus,
            confirmed_merchandise_skus=report.confirmed_merchandise_skus,
            paid_confirmed_merchandise_skus=report.paid_confirmed_merchandise_skus,
            cancel_or_zero_only_merchandise_skus=report.cancel_or_zero_only_merchandise_skus,
            cancellation_exposed_merchandise_skus=report.cancellation_exposed_merchandise_skus,
            negative_net_merchandise_skus=report.negative_net_merchandise_skus,
            non_merchandise_canonical_skus=report.non_merchandise_canonical_skus,
            merchandise_gms=float(report.merchandise_gms),
            merchandise_cancel_value=float(report.merchandise_cancel_value),
            merchandise_net_revenue=float(report.merchandise_net_revenue),
            merchandise_cancel_to_gross_ratio=_opt_f(report.merchandise_cancel_to_gross_ratio),
            top2_wholesale_cancel_value=float(report.top2_wholesale_cancel_value),
            top2_wholesale_cancel_share=_opt_f(report.top2_wholesale_cancel_share),
            cancel_value_excl_top2=float(report.cancel_value_excl_top2),
            cancel_ratio_excl_top2=_opt_f(report.cancel_ratio_excl_top2),
            sku_gms_gini=_opt_f(report.sku_gms_gini),
            sku_unit_gini=_opt_f(report.sku_unit_gini),
            top_10_sku_gms_share=_opt_f(report.top_10_sku_gms_share),
            volume_filter_min_lines=report.volume_filter_min_lines,
            volume_filter_min_gms=float(report.volume_filter_min_gms),
            volume_filtered_sku_count=report.volume_filtered_sku_count,
            terminology_limitation_note=report.terminology_limitation_note,
            category_reconciliation=[
                SkuCategoryAuditItem(
                    stock_code_category=c.stock_code_category,
                    sku_count=c.sku_count,
                    merch_paid_lines=c.merch_paid_lines,
                    merch_gms=float(c.merch_gms),
                    merch_cancel_lines=c.merch_cancel_lines,
                    merch_cancel_val=float(c.merch_cancel_val),
                    oper_paid_lines=c.oper_paid_lines,
                    oper_paid_val=float(c.oper_paid_val),
                    oper_cancel_lines=c.oper_cancel_lines,
                    oper_cancel_val=float(c.oper_cancel_val),
                    zero_price_writeoff_lines=c.zero_price_writeoff_lines,
                    bad_debt_lines=c.bad_debt_lines,
                    test_lines=c.test_lines,
                )
                for c in report.category_reconciliation
            ],
            top_revenue_skus=[_sku_item(r) for r in report.top_revenue_skus],
            top_cancellation_skus=[_sku_item(r) for r in report.top_cancellation_skus],
            top_volume_filtered_cancel_ratio_skus=[
                _sku_item(r) for r in report.top_volume_filtered_cancel_ratio_skus
            ],
            monthly_return_trend=[
                ReturnTrendMonthlyPoint(
                    period_month=_as_opt_date(r[0]) or date(1970, 1, 1),
                    year_month=str(r[1]),
                    is_partial_period=bool(r[2]),
                    gross_merchandise_sales=_f(r[3]),
                    merchandise_cancellation_value=_f(r[4]),
                    net_merchandise_revenue=_f(r[5]),
                    merchandise_cancellation_rate=_opt_f(r[6]),
                    merchandise_cancellation_invoice_count=int(r[7]),
                )
                for r in trend_rows
            ],
        )
