"""Phase 3 Tasks 3.7–3.8: Core dimensions, fact table, and atomic refresh orchestration."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import duckdb

from backend.core.config import Settings, get_settings
from backend.core.db import duckdb_connection
from backend.pipeline.cleaning import (
    EXPECTED_PRODUCTION_CANONICAL_SKUS,
    EXPECTED_PRODUCTION_DEDUPED_ROWS,
    EXPECTED_PRODUCTION_DEDUPED_UNIDENTIFIED_ROWS,
    EXPECTED_PRODUCTION_LENS1_COMMERCIAL_ROWS,
    EXPECTED_PRODUCTION_LENS2_QUALIFYING_ROWS,
    EXPECTED_PRODUCTION_MERCHANDISE_SKUS,
    EXPECTED_PRODUCTION_NOMINAL_PRICE_ROWS,
    EXPECTED_PRODUCTION_RAW_ROWS,
    ROW_DISPOSITIONS_TABLE,
    STOCK_CODE_TAXONOMY_TABLE,
    CleaningError,
    CleaningInvariantError,
    qualify_table,
)
from backend.pipeline.outliers import (
    OUTLIER_AUDIT_RUNS_TABLE,
    OUTLIER_CLASSIFICATIONS,
    ROW_OUTLIER_FLAGS_TABLE,
    fetch_validated_batch2_cleaning_snapshot,
)
from backend.pipeline.staging import sanitize_error_message

CORE_SCHEMA = "core"
CORE_REFRESH_RUNS_TABLE = f"{CORE_SCHEMA}.core_refresh_runs"
DIM_CUSTOMER_TABLE = f"{CORE_SCHEMA}.dim_customer"
DIM_PRODUCT_TABLE = f"{CORE_SCHEMA}.dim_product"
DIM_DATE_TABLE = f"{CORE_SCHEMA}.dim_date"
FACT_INVOICE_LINES_TABLE = f"{CORE_SCHEMA}.fact_invoice_lines"

# Production reference counts from phase3_cleaning_specification.md §6 & §8.
EXPECTED_PRODUCTION_DIM_CUSTOMERS = 5_942
EXPECTED_PRODUCTION_QUALIFYING_CUSTOMERS = 5_852
EXPECTED_PRODUCTION_MULTI_COUNTRY_CUSTOMERS = 13
EXPECTED_PRODUCTION_QUAL_MULTI_COUNTRY_CUSTOMERS = 12
EXPECTED_PRODUCTION_DIM_PRODUCTS = EXPECTED_PRODUCTION_CANONICAL_SKUS
EXPECTED_PRODUCTION_QUAL_DESC_PRODUCTS = 4_722
EXPECTED_PRODUCTION_NULL_DESC_PRODUCTS = 409
EXPECTED_PRODUCTION_DIM_DATES = 739
EXPECTED_PRODUCTION_ZERO_ROW_DATES = 135
EXPECTED_PRODUCTION_SATURDAY_CLOSURES = 104
EXPECTED_PRODUCTION_HOLIDAY_CLOSURES = 31
EXPECTED_PRODUCTION_TEST_ROWS = 17
EXPECTED_PRODUCTION_MULTI_TS_INVOICES = 83


class MissingOutlierAuditError(CleaningError):
    """Raised when required Task 3.6 outlier audit snapshots are missing or stale."""

    category = "missing_outlier_audit"


@dataclass(frozen=True)
class CoreDimensionsSummary:
    """Validated row counts and key invariants for Task 3.7 core dimensions."""

    customer_count: int
    qualifying_customer_count: int
    null_primary_country_customers: int
    multi_country_customers: int
    qualifying_multi_country_customers: int
    product_count: int
    confirmed_merchandise_products: int
    canonical_desc_populated_products: int
    canonical_desc_null_products: int
    date_count: int
    zero_row_dates: int
    saturday_closures: int
    holiday_closures: int


@dataclass(frozen=True)
class CoreFactSummary:
    """Validated row counts, conservation totals, and RI checks for Task 3.8 fact table."""

    fact_row_count: int
    lens1_commercial_rows: int
    lens2_qualifying_purchase_rows: int
    revenue_included_rows: int
    test_record_rows: int
    nominal_price_rows: int
    identified_fact_rows: int
    unidentified_fact_rows: int
    multi_timestamp_invoice_count: int
    total_line_value: Decimal
    lens1_line_value: Decimal
    lens2_line_value: Decimal


@dataclass(frozen=True)
class CoreDimensionsResult:
    """Summary returned after a committed Task 3.7 dimension build."""

    core_refresh_run_id: str
    source_cleaning_run_id: str
    source_ingestion_run_id: str
    source_sha256: str
    dimensions: CoreDimensionsSummary


@dataclass(frozen=True)
class CoreFactResult:
    """Summary returned after a committed Task 3.8 fact build."""

    core_refresh_run_id: str
    source_cleaning_run_id: str
    source_outlier_audit_run_id: str
    source_ingestion_run_id: str
    source_sha256: str
    fact: CoreFactSummary


@dataclass(frozen=True)
class CoreRefreshResult:
    """Summary returned after a committed full atomic Task 3.7 + Task 3.8 core refresh."""

    core_refresh_run_id: str
    source_cleaning_run_id: str
    source_outlier_audit_run_id: str
    source_ingestion_run_id: str
    source_sha256: str
    dimensions: CoreDimensionsSummary
    fact: CoreFactSummary


def _sql_string_list(values: tuple[str, ...]) -> str:
    return ", ".join("'" + v.replace("'", "''") + "'" for v in values)


def initialize_core_schema(conn: duckdb.DuckDBPyConnection) -> None:
    """Idempotently create core schema and refresh audit log without FK-locked table DDL."""
    runs_tbl = qualify_table(conn, CORE_REFRESH_RUNS_TABLE)
    core_schema_ident = runs_tbl.rsplit(".", 1)[0]

    conn.execute(f"CREATE SCHEMA IF NOT EXISTS {core_schema_ident}")
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {runs_tbl} (
            core_refresh_run_id VARCHAR PRIMARY KEY,
            source_cleaning_run_id VARCHAR NOT NULL,
            source_outlier_audit_run_id VARCHAR,
            source_ingestion_run_id VARCHAR NOT NULL,
            source_sha256 VARCHAR NOT NULL,
            started_at_utc TIMESTAMP NOT NULL,
            completed_at_utc TIMESTAMP,
            status VARCHAR NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
            pipeline_stage VARCHAR NOT NULL,
            dim_customer_rows BIGINT NOT NULL DEFAULT 0,
            dim_product_rows BIGINT NOT NULL DEFAULT 0,
            dim_date_rows BIGINT NOT NULL DEFAULT 0,
            fact_invoice_lines_rows BIGINT NOT NULL DEFAULT 0,
            error_category VARCHAR,
            error_message VARCHAR
        )
        """
    )


def _create_dimension_tables(conn: duckdb.DuckDBPyConnection) -> None:
    """Create parent dimension tables with explicit primary keys inside active transaction."""
    dim_date_tbl = qualify_table(conn, DIM_DATE_TABLE)
    dim_prod_tbl = qualify_table(conn, DIM_PRODUCT_TABLE)
    dim_cust_tbl = qualify_table(conn, DIM_CUSTOMER_TABLE)

    conn.execute(
        f"""
        CREATE TABLE {dim_date_tbl} (
            calendar_date DATE PRIMARY KEY,
            date_key INTEGER NOT NULL UNIQUE,
            year INTEGER NOT NULL,
            quarter INTEGER NOT NULL,
            month INTEGER NOT NULL,
            month_name VARCHAR NOT NULL,
            day_of_month INTEGER NOT NULL,
            day_of_week INTEGER NOT NULL,
            day_name VARCHAR NOT NULL,
            iso_year INTEGER NOT NULL,
            iso_week INTEGER NOT NULL,
            is_weekend BOOLEAN NOT NULL,
            is_saturday BOOLEAN NOT NULL,
            has_transactions BOOLEAN NOT NULL,
            has_commercial_transactions BOOLEAN NOT NULL,
            core_row_count BIGINT NOT NULL,
            lens1_commercial_row_count BIGINT NOT NULL,
            closure_reason VARCHAR
        )
        """
    )
    conn.execute(
        f"""
        CREATE TABLE {dim_prod_tbl} (
            stock_code_canonical VARCHAR PRIMARY KEY,
            stock_code_category VARCHAR NOT NULL,
            is_confirmed_merchandise BOOLEAN NOT NULL,
            canonical_merchandise_description VARCHAR,
            operational_description VARCHAR,
            description_variant_count BIGINT NOT NULL,
            has_product_description BOOLEAN NOT NULL,
            has_qualifying_paid_merch_desc BOOLEAN NOT NULL,
            raw_code_variants BIGINT NOT NULL,
            raw_row_count BIGINT NOT NULL,
            deduped_row_count BIGINT NOT NULL,
            lens1_commercial_row_count BIGINT NOT NULL,
            lens2_qualifying_row_count BIGINT NOT NULL,
            cancellation_row_count BIGINT NOT NULL
        )
        """
    )
    conn.execute(
        f"""
        CREATE TABLE {dim_cust_tbl} (
            customer_id BIGINT PRIMARY KEY,
            is_lens2_qualifying_customer BOOLEAN NOT NULL,
            is_multi_country_customer BOOLEAN NOT NULL,
            qualifying_paid_multi_country_customer BOOLEAN NOT NULL,
            distinct_countries_all BIGINT NOT NULL,
            distinct_countries_qualifying BIGINT NOT NULL,
            primary_qualifying_country VARCHAR,
            first_any_transaction_at TIMESTAMP NOT NULL,
            last_any_transaction_at TIMESTAMP NOT NULL,
            first_qualifying_purchase_at TIMESTAMP,
            last_qualifying_purchase_at TIMESTAMP,
            qualifying_paid_invoice_count BIGINT NOT NULL,
            qualifying_paid_line_count BIGINT NOT NULL,
            qualifying_paid_spend DECIMAL(18, 4) NOT NULL,
            total_deduped_line_count BIGINT NOT NULL,
            cancellation_line_count BIGINT NOT NULL
        )
        """
    )


def _create_fact_table(conn: duckdb.DuckDBPyConnection) -> None:
    """Create core.fact_invoice_lines with PK and dimensional FKs after parent dims exist."""
    fact_tbl = qualify_table(conn, FACT_INVOICE_LINES_TABLE)
    outlier_class_sql = _sql_string_list(OUTLIER_CLASSIFICATIONS)

    conn.execute(
        f"""
        CREATE TABLE {fact_tbl} (
            core_refresh_run_id VARCHAR NOT NULL,
            cleaning_run_id VARCHAR NOT NULL,
            outlier_audit_run_id VARCHAR NOT NULL,
            source_ingestion_run_id VARCHAR NOT NULL,
            source_sheet VARCHAR NOT NULL,
            excel_row BIGINT NOT NULL,
            invoice VARCHAR NOT NULL,
            stock_code_raw VARCHAR NOT NULL,
            stock_code_canonical VARCHAR NOT NULL,
            stock_code_category VARCHAR NOT NULL,
            description_raw VARCHAR,
            quantity BIGINT NOT NULL,
            invoice_date TIMESTAMP NOT NULL,
            invoice_event_timestamp TIMESTAMP NOT NULL,
            has_multi_timestamp_invoice BOOLEAN NOT NULL,
            calendar_date DATE NOT NULL,
            price DECIMAL(18, 4) NOT NULL,
            line_value DECIMAL(18, 4) NOT NULL,
            customer_id BIGINT,
            country VARCHAR NOT NULL,
            disposition_class VARCHAR NOT NULL,
            is_customer_identified BOOLEAN NOT NULL,
            is_test_record BOOLEAN NOT NULL,
            is_cancellation BOOLEAN NOT NULL,
            is_bad_debt_adjustment BOOLEAN NOT NULL,
            is_inventory_writeoff BOOLEAN NOT NULL,
            is_zero_price BOOLEAN NOT NULL,
            is_nominal_price BOOLEAN NOT NULL,
            is_operational_charge BOOLEAN NOT NULL,
            is_lens1_commercial BOOLEAN NOT NULL,
            is_lens2_qualifying_purchase BOOLEAN NOT NULL,
            is_revenue_included BOOLEAN NOT NULL,
            is_abs_qty_ge_1000 BOOLEAN NOT NULL,
            is_abs_qty_ge_10000 BOOLEAN NOT NULL,
            is_abs_val_ge_10000 BOOLEAN NOT NULL,
            is_abs_val_ge_25000 BOOLEAN NOT NULL,
            is_abs_val_ge_50000 BOOLEAN NOT NULL,
            is_tukey_qty_extreme BOOLEAN NOT NULL,
            is_tukey_val_extreme BOOLEAN NOT NULL,
            has_cross_category_offset BOOLEAN NOT NULL,
            has_same_sku_reversal_offset BOOLEAN NOT NULL,
            has_bad_debt_offset BOOLEAN NOT NULL,
            outlier_classification VARCHAR NOT NULL CHECK (
                outlier_classification IN ({outlier_class_sql})
            ),
            is_any_outlier_or_offset BOOLEAN NOT NULL,
            PRIMARY KEY (source_sheet, excel_row),
            FOREIGN KEY (customer_id) REFERENCES {CORE_SCHEMA}.dim_customer(customer_id),
            FOREIGN KEY (stock_code_canonical)
                REFERENCES {CORE_SCHEMA}.dim_product(stock_code_canonical),
            FOREIGN KEY (calendar_date) REFERENCES {CORE_SCHEMA}.dim_date(calendar_date)
        )
        """
    )


def _fetch_validated_outlier_snapshot(
    conn: duckdb.DuckDBPyConnection,
    *,
    expected_cleaning_run_id: str,
    expected_total_rows: int,
) -> str:
    """Verify Task 3.6 outlier snapshot exists, succeeded, and matches active cleaning run."""
    runs_tbl = qualify_table(conn, OUTLIER_AUDIT_RUNS_TABLE)
    flags_tbl = qualify_table(conn, ROW_OUTLIER_FLAGS_TABLE)
    try:
        stats = conn.execute(
            f"""
            SELECT
                COUNT(*) AS cnt,
                COUNT(DISTINCT audit_run_id) AS distinct_audits,
                MAX(audit_run_id) AS sole_audit_id,
                COUNT(DISTINCT source_cleaning_run_id) AS distinct_clean_ids,
                MAX(source_cleaning_run_id) AS sole_clean_id
            FROM {flags_tbl}
            """
        ).fetchone()
    except duckdb.Error as exc:
        raise MissingOutlierAuditError(
            f"Task 3.6 outlier audit tables are unavailable: {exc}"
        ) from exc

    assert stats is not None
    cnt, distinct_audits, sole_audit_id, distinct_clean_ids, sole_clean_id = (
        int(stats[0]),
        int(stats[1]),
        stats[2],
        int(stats[3]),
        stats[4],
    )
    if cnt != expected_total_rows or cnt == 0:
        raise MissingOutlierAuditError(
            f"cleaning.row_outlier_flags row count ({cnt}) does not match "
            f"cleaning.row_dispositions ({expected_total_rows}); run Task 3.6 audit first."
        )
    if distinct_audits != 1 or sole_audit_id is None:
        raise MissingOutlierAuditError(
            f"Expected 1 audit_run_id in cleaning.row_outlier_flags, got {distinct_audits}."
        )
    if distinct_clean_ids != 1 or str(sole_clean_id) != expected_cleaning_run_id:
        raise MissingOutlierAuditError(
            "Task 3.6 outlier flags belong to cleaning run "
            f"{sole_clean_id!r}, expected active cleaning run {expected_cleaning_run_id!r}."
        )

    audit_run_id = str(sole_audit_id)
    run_row = conn.execute(
        f"""
        SELECT status, source_cleaning_run_id, raw_rows_total
        FROM {runs_tbl}
        WHERE audit_run_id = ?
        """,
        [audit_run_id],
    ).fetchone()
    if run_row is None or str(run_row[0]) != "succeeded":
        raise MissingOutlierAuditError(
            f"Outlier audit run {audit_run_id!r} is missing or did not succeed."
        )
    if str(run_row[1]) != expected_cleaning_run_id or int(run_row[2]) != expected_total_rows:
        raise MissingOutlierAuditError(f"Outlier audit run {audit_run_id!r} provenance mismatch.")
    return audit_run_id


def _record_core_refresh_start(
    conn: duckdb.DuckDBPyConnection,
    *,
    core_refresh_run_id: str,
    source_cleaning_run_id: str,
    source_outlier_audit_run_id: str | None,
    source_ingestion_run_id: str,
    source_sha256: str,
    started_at_utc: datetime,
    pipeline_stage: str,
) -> None:
    runs_tbl = qualify_table(conn, CORE_REFRESH_RUNS_TABLE)
    conn.execute(
        f"""
        INSERT INTO {runs_tbl} (
            core_refresh_run_id,
            source_cleaning_run_id,
            source_outlier_audit_run_id,
            source_ingestion_run_id,
            source_sha256,
            started_at_utc,
            status,
            pipeline_stage
        )
        VALUES (?, ?, ?, ?, ?, ?, 'running', ?)
        """,
        [
            core_refresh_run_id,
            source_cleaning_run_id,
            source_outlier_audit_run_id,
            source_ingestion_run_id,
            source_sha256,
            started_at_utc,
            pipeline_stage,
        ],
    )


def _finalize_core_refresh_run(
    conn: duckdb.DuckDBPyConnection,
    *,
    core_refresh_run_id: str,
    completed_at_utc: datetime,
    status: str,
    dim_customer_rows: int = 0,
    dim_product_rows: int = 0,
    dim_date_rows: int = 0,
    fact_invoice_lines_rows: int = 0,
    error_category: str | None = None,
    error_message: str | None = None,
) -> None:
    runs_tbl = qualify_table(conn, CORE_REFRESH_RUNS_TABLE)
    safe_err = sanitize_error_message(error_message) if error_message else None
    conn.execute(
        f"""
        UPDATE {runs_tbl}
        SET
            completed_at_utc = ?,
            status = ?,
            dim_customer_rows = ?,
            dim_product_rows = ?,
            dim_date_rows = ?,
            fact_invoice_lines_rows = ?,
            error_category = ?,
            error_message = ?
        WHERE core_refresh_run_id = ?
        """,
        [
            completed_at_utc,
            status,
            dim_customer_rows,
            dim_product_rows,
            dim_date_rows,
            fact_invoice_lines_rows,
            error_category,
            safe_err,
            core_refresh_run_id,
        ],
    )


def _populate_dim_date(
    conn: duckdb.DuckDBPyConnection,
    *,
    disp_tbl: str,
    dim_date_tbl: str,
) -> None:
    """Populate continuous daily calendar dimension across min..max deduped dates."""
    bounds = conn.execute(
        f"""
        SELECT MIN(CAST(invoice_date AS DATE)), MAX(CAST(invoice_date AS DATE))
        FROM {disp_tbl}
        WHERE NOT is_overlap_duplicate
        """
    ).fetchone()
    assert bounds is not None
    if bounds[0] is None or bounds[1] is None:
        raise CleaningInvariantError("Cannot build core.dim_date: no non-overlap invoice dates.")
    min_date, max_date = bounds[0], bounds[1]

    conn.execute(
        f"""
        INSERT INTO {dim_date_tbl}
        WITH calendar AS (
            SELECT CAST(gs.d AS DATE) AS cal_dt
            FROM GENERATE_SERIES(CAST(? AS DATE), CAST(? AS DATE), INTERVAL 1 DAY) AS gs(d)
        ),
        daily_stats AS (
            SELECT
                CAST(invoice_date AS DATE) AS cal_dt,
                COUNT(*) AS core_row_count,
                COUNT(*) FILTER (WHERE is_lens1_commercial) AS lens1_commercial_row_count
            FROM {disp_tbl}
            WHERE NOT is_overlap_duplicate
            GROUP BY 1
        )
        SELECT
            c.cal_dt AS calendar_date,
            CAST(STRFTIME(c.cal_dt, '%Y%m%d') AS INTEGER) AS date_key,
            CAST(EXTRACT(YEAR FROM c.cal_dt) AS INTEGER) AS year,
            CAST(EXTRACT(QUARTER FROM c.cal_dt) AS INTEGER) AS quarter,
            CAST(EXTRACT(MONTH FROM c.cal_dt) AS INTEGER) AS month,
            STRFTIME(c.cal_dt, '%B') AS month_name,
            CAST(EXTRACT(DAY FROM c.cal_dt) AS INTEGER) AS day_of_month,
            CAST(ISODOW(c.cal_dt) AS INTEGER) AS day_of_week,
            STRFTIME(c.cal_dt, '%A') AS day_name,
            CAST(ISOYEAR(c.cal_dt) AS INTEGER) AS iso_year,
            CAST(WEEK(c.cal_dt) AS INTEGER) AS iso_week,
            (ISODOW(c.cal_dt) IN (6, 7)) AS is_weekend,
            (ISODOW(c.cal_dt) = 6) AS is_saturday,
            (COALESCE(s.core_row_count, 0) > 0) AS has_transactions,
            (COALESCE(s.lens1_commercial_row_count, 0) > 0) AS has_commercial_transactions,
            COALESCE(s.core_row_count, 0) AS core_row_count,
            COALESCE(s.lens1_commercial_row_count, 0) AS lens1_commercial_row_count,
            CASE
                WHEN COALESCE(s.core_row_count, 0) > 0 THEN NULL
                WHEN ISODOW(c.cal_dt) = 6 THEN 'saturday'
                ELSE 'holiday_or_closure'
            END AS closure_reason
        FROM calendar AS c
        LEFT JOIN daily_stats AS s
          ON c.cal_dt = s.cal_dt
        ORDER BY c.cal_dt
        """,
        [min_date, max_date],
    )


def _populate_dim_product(
    conn: duckdb.DuckDBPyConnection,
    *,
    tax_tbl: str,
    disp_tbl: str,
    dim_prod_tbl: str,
) -> None:
    """Populate product dimension adhering strictly to confirmed_merchandise label rules."""
    conn.execute(
        f"""
        INSERT INTO {dim_prod_tbl}
        WITH merch_desc_ranked AS (
            SELECT
                stock_code_canonical,
                TRIM(description_raw) AS desc_trimmed,
                ROW_NUMBER() OVER (
                    PARTITION BY stock_code_canonical
                    ORDER BY
                        COUNT(DISTINCT invoice) DESC,
                        MAX(invoice_date) DESC,
                        TRIM(description_raw) ASC
                ) AS rn
            FROM {disp_tbl}
            WHERE NOT is_overlap_duplicate
              AND stock_code_category = 'confirmed_merchandise'
              AND quantity > 0
              AND price > 0
              AND NOT STARTS_WITH(invoice, 'C')
              AND NOT STARTS_WITH(invoice, 'A')
              AND description_raw IS NOT NULL
              AND TRIM(description_raw) <> ''
            GROUP BY stock_code_canonical, TRIM(description_raw)
        ),
        oper_desc_ranked AS (
            SELECT
                stock_code_canonical,
                TRIM(description_raw) AS desc_trimmed,
                ROW_NUMBER() OVER (
                    PARTITION BY stock_code_canonical
                    ORDER BY
                        COUNT(DISTINCT invoice) DESC,
                        MAX(invoice_date) DESC,
                        TRIM(description_raw) ASC
                ) AS rn
            FROM {disp_tbl}
            WHERE NOT is_overlap_duplicate
              AND stock_code_category NOT IN ('confirmed_merchandise', 'unresolved_ambiguous')
              AND description_raw IS NOT NULL
              AND TRIM(description_raw) <> ''
            GROUP BY stock_code_canonical, TRIM(description_raw)
        ),
        sku_stats AS (
            SELECT
                stock_code_canonical,
                COALESCE(
                    COUNT(DISTINCT TRIM(description_raw)) FILTER (
                        WHERE description_raw IS NOT NULL AND TRIM(description_raw) <> ''
                    ),
                    0
                ) AS description_variant_count,
                COUNT(*) FILTER (WHERE is_lens1_commercial) AS lens1_commercial_row_count,
                COUNT(*) FILTER (WHERE is_lens2_qualifying_purchase) AS lens2_qualifying_row_count,
                COUNT(*) FILTER (WHERE is_cancellation) AS cancellation_row_count
            FROM {disp_tbl}
            WHERE NOT is_overlap_duplicate
            GROUP BY stock_code_canonical
        )
        SELECT
            t.stock_code_canonical,
            t.stock_code_category,
            (t.stock_code_category = 'confirmed_merchandise') AS is_confirmed_merchandise,
            m.desc_trimmed AS canonical_merchandise_description,
            o.desc_trimmed AS operational_description,
            COALESCE(s.description_variant_count, 0) AS description_variant_count,
            t.has_product_description,
            t.has_qualifying_paid_merch_desc,
            t.raw_code_variants,
            t.raw_row_count,
            t.deduped_row_count,
            COALESCE(s.lens1_commercial_row_count, 0) AS lens1_commercial_row_count,
            COALESCE(s.lens2_qualifying_row_count, 0) AS lens2_qualifying_row_count,
            COALESCE(s.cancellation_row_count, 0) AS cancellation_row_count
        FROM {tax_tbl} AS t
        LEFT JOIN merch_desc_ranked AS m
          ON t.stock_code_canonical = m.stock_code_canonical
         AND m.rn = 1
        LEFT JOIN oper_desc_ranked AS o
          ON t.stock_code_canonical = o.stock_code_canonical
         AND o.rn = 1
        LEFT JOIN sku_stats AS s
          ON t.stock_code_canonical = s.stock_code_canonical
        ORDER BY t.stock_code_canonical
        """
    )


def _populate_dim_customer(
    conn: duckdb.DuckDBPyConnection,
    *,
    disp_tbl: str,
    dim_cust_tbl: str,
) -> None:
    """Populate identified-customer dimension with qualifying vs. NULL non-qualifying rules."""
    conn.execute(
        f"""
        INSERT INTO {dim_cust_tbl}
        WITH inv_events AS (
            SELECT
                *,
                MIN(invoice_date) OVER (PARTITION BY invoice) AS invoice_event_ts
            FROM {disp_tbl}
            WHERE NOT is_overlap_duplicate
        ),
        primary_country_ranked AS (
            SELECT
                customer_id,
                country,
                ROW_NUMBER() OVER (
                    PARTITION BY customer_id
                    ORDER BY
                        COUNT(DISTINCT invoice) DESC,
                        MAX(invoice_date) DESC,
                        country ASC
                ) AS rn
            FROM inv_events
            WHERE customer_id IS NOT NULL
              AND is_lens2_qualifying_purchase
            GROUP BY customer_id, country
        ),
        cust_agg AS (
            SELECT
                customer_id,
                (COUNT(*) FILTER (WHERE is_lens2_qualifying_purchase) > 0)
                    AS is_lens2_qualifying_customer,
                (COUNT(DISTINCT country) > 1) AS is_multi_country_customer,
                (COUNT(DISTINCT country) FILTER (WHERE is_lens2_qualifying_purchase) > 1)
                    AS qualifying_paid_multi_country_customer,
                COUNT(DISTINCT country) AS distinct_countries_all,
                COUNT(DISTINCT country) FILTER (WHERE is_lens2_qualifying_purchase)
                    AS distinct_countries_qualifying,
                MIN(invoice_date) AS first_any_transaction_at,
                MAX(invoice_date) AS last_any_transaction_at,
                MIN(invoice_event_ts) FILTER (WHERE is_lens2_qualifying_purchase)
                    AS first_qualifying_purchase_at,
                MAX(invoice_event_ts) FILTER (WHERE is_lens2_qualifying_purchase)
                    AS last_qualifying_purchase_at,
                COUNT(DISTINCT invoice) FILTER (WHERE is_lens2_qualifying_purchase)
                    AS qualifying_paid_invoice_count,
                COUNT(*) FILTER (WHERE is_lens2_qualifying_purchase) AS qualifying_paid_line_count,
                CAST(
                    COALESCE(
                        SUM(line_value) FILTER (WHERE is_lens2_qualifying_purchase),
                        0
                    ) AS DECIMAL(18, 4)
                ) AS qualifying_paid_spend,
                COUNT(*) AS total_deduped_line_count,
                COUNT(*) FILTER (WHERE is_cancellation) AS cancellation_line_count
            FROM inv_events
            WHERE customer_id IS NOT NULL
            GROUP BY customer_id
        )
        SELECT
            c.customer_id,
            c.is_lens2_qualifying_customer,
            c.is_multi_country_customer,
            c.qualifying_paid_multi_country_customer,
            c.distinct_countries_all,
            c.distinct_countries_qualifying,
            p.country AS primary_qualifying_country,
            c.first_any_transaction_at,
            c.last_any_transaction_at,
            c.first_qualifying_purchase_at,
            c.last_qualifying_purchase_at,
            c.qualifying_paid_invoice_count,
            c.qualifying_paid_line_count,
            c.qualifying_paid_spend,
            c.total_deduped_line_count,
            c.cancellation_line_count
        FROM cust_agg AS c
        LEFT JOIN primary_country_ranked AS p
          ON c.customer_id = p.customer_id
         AND p.rn = 1
        ORDER BY c.customer_id
        """
    )


def _validate_dimensions_invariants(
    conn: duckdb.DuckDBPyConnection,
    *,
    disp_tbl: str,
    tax_tbl: str,
    dim_date_tbl: str,
    dim_prod_tbl: str,
    dim_cust_tbl: str,
    expect_production_counts: bool,
) -> CoreDimensionsSummary:
    """Assert dimension completeness, NULL rules, and non-mixing invariants."""
    cust_row = conn.execute(
        f"""
        SELECT
            COUNT(*),
            COUNT(*) FILTER (WHERE is_lens2_qualifying_customer),
            COUNT(*) FILTER (WHERE primary_qualifying_country IS NULL),
            COUNT(*) FILTER (WHERE is_multi_country_customer),
            COUNT(*) FILTER (WHERE qualifying_paid_multi_country_customer),
            COUNT(*) FILTER (
                WHERE NOT is_lens2_qualifying_customer
                  AND (
                      primary_qualifying_country IS NOT NULL
                      OR first_qualifying_purchase_at IS NOT NULL
                      OR last_qualifying_purchase_at IS NOT NULL
                      OR qualifying_paid_line_count != 0
                  )
            ),
            COUNT(*) FILTER (
                WHERE is_lens2_qualifying_customer
                  AND (
                      primary_qualifying_country IS NULL
                      OR first_qualifying_purchase_at IS NULL
                      OR qualifying_paid_line_count = 0
                  )
            )
        FROM {dim_cust_tbl}
        """
    ).fetchone()
    prod_row = conn.execute(
        f"""
        SELECT
            COUNT(*),
            COUNT(*) FILTER (WHERE is_confirmed_merchandise),
            COUNT(*) FILTER (WHERE canonical_merchandise_description IS NOT NULL),
            COUNT(*) FILTER (WHERE canonical_merchandise_description IS NULL),
            COUNT(*) FILTER (
                WHERE NOT is_confirmed_merchandise
                  AND canonical_merchandise_description IS NOT NULL
            )
        FROM {dim_prod_tbl}
        """
    ).fetchone()
    date_row = conn.execute(
        f"""
        SELECT
            COUNT(*),
            COUNT(*) FILTER (WHERE NOT has_transactions),
            COUNT(*) FILTER (WHERE closure_reason = 'saturday'),
            COUNT(*) FILTER (WHERE closure_reason = 'holiday_or_closure')
        FROM {dim_date_tbl}
        """
    ).fetchone()
    expected_cust = conn.execute(
        f"""
        SELECT COUNT(DISTINCT customer_id)
        FROM {disp_tbl}
        WHERE NOT is_overlap_duplicate AND customer_id IS NOT NULL
        """
    ).fetchone()
    expected_prod = conn.execute(f"SELECT COUNT(*) FROM {tax_tbl}").fetchone()

    assert (
        cust_row is not None
        and prod_row is not None
        and date_row is not None
        and expected_cust is not None
        and expected_prod is not None
    )

    c_cnt, c_qual, c_null_country, c_mc, c_qmc, bad_nonqual, bad_qual = (int(v) for v in cust_row)
    p_cnt, p_merch, p_desc_pop, p_desc_null, bad_non_merch_desc = (int(v) for v in prod_row)
    d_cnt, d_zero, d_sat, d_hol = (int(v) for v in date_row)

    if bad_nonqual != 0 or bad_qual != 0:
        raise CleaningInvariantError(
            "dim_customer qualifying/NULL invariant violation: "
            f"bad_nonqual={bad_nonqual}, bad_qual={bad_qual}."
        )
    if bad_non_merch_desc != 0:
        raise CleaningInvariantError(
            "dim_product mixed non-merchandise description into "
            f"canonical_merchandise_description ({bad_non_merch_desc} rows)."
        )
    if c_cnt != int(expected_cust[0]):
        raise CleaningInvariantError(
            f"dim_customer count ({c_cnt}) != distinct identified customers ({expected_cust[0]})."
        )
    if p_cnt != int(expected_prod[0]):
        raise CleaningInvariantError(
            f"dim_product count ({p_cnt}) != cleaning.stock_code_taxonomy ({expected_prod[0]})."
        )
    if d_cnt < 1 or d_zero != d_sat + d_hol:
        raise CleaningInvariantError(
            f"dim_date calendar closure mismatch: total={d_cnt}, zero={d_zero}, "
            f"sat+hol={d_sat + d_hol}."
        )

    if expect_production_counts:
        prod_checks = (
            ("dim_customer.total", c_cnt, EXPECTED_PRODUCTION_DIM_CUSTOMERS),
            ("dim_customer.qualifying", c_qual, EXPECTED_PRODUCTION_QUALIFYING_CUSTOMERS),
            ("dim_customer.multi_country", c_mc, EXPECTED_PRODUCTION_MULTI_COUNTRY_CUSTOMERS),
            (
                "dim_customer.qual_multi_country",
                c_qmc,
                EXPECTED_PRODUCTION_QUAL_MULTI_COUNTRY_CUSTOMERS,
            ),
            ("dim_product.total", p_cnt, EXPECTED_PRODUCTION_DIM_PRODUCTS),
            ("dim_product.confirmed_merchandise", p_merch, EXPECTED_PRODUCTION_MERCHANDISE_SKUS),
            ("dim_product.qual_desc", p_desc_pop, EXPECTED_PRODUCTION_QUAL_DESC_PRODUCTS),
            ("dim_product.null_desc", p_desc_null, EXPECTED_PRODUCTION_NULL_DESC_PRODUCTS),
            ("dim_date.total", d_cnt, EXPECTED_PRODUCTION_DIM_DATES),
            ("dim_date.zero_rows", d_zero, EXPECTED_PRODUCTION_ZERO_ROW_DATES),
            ("dim_date.saturday_closures", d_sat, EXPECTED_PRODUCTION_SATURDAY_CLOSURES),
            ("dim_date.holiday_closures", d_hol, EXPECTED_PRODUCTION_HOLIDAY_CLOSURES),
        )
        failures: list[str] = []
        for name, act, exp in prod_checks:
            if act != exp:
                failures.append(f"{name}: expected {exp:,}, got {act:,}")
        if failures:
            raise CleaningInvariantError(
                "Production Task 3.7 dimension check failed: " + "; ".join(failures)
            )

    return CoreDimensionsSummary(
        customer_count=c_cnt,
        qualifying_customer_count=c_qual,
        null_primary_country_customers=c_null_country,
        multi_country_customers=c_mc,
        qualifying_multi_country_customers=c_qmc,
        product_count=p_cnt,
        confirmed_merchandise_products=p_merch,
        canonical_desc_populated_products=p_desc_pop,
        canonical_desc_null_products=p_desc_null,
        date_count=d_cnt,
        zero_row_dates=d_zero,
        saturday_closures=d_sat,
        holiday_closures=d_hol,
    )


def _populate_fact_invoice_lines(
    conn: duckdb.DuckDBPyConnection,
    *,
    core_refresh_run_id: str,
    disp_tbl: str,
    flags_tbl: str,
    fact_tbl: str,
) -> None:
    """Populate core.fact_invoice_lines from validated Batch 2 + Task 3.6 snapshots."""
    conn.execute(
        f"""
        INSERT INTO {fact_tbl}
        WITH eligible_lines AS (
            SELECT
                d.*,
                MIN(d.invoice_date) OVER (PARTITION BY d.invoice) AS invoice_event_timestamp,
                (
                    MIN(d.invoice_date) OVER (PARTITION BY d.invoice)
                    <> MAX(d.invoice_date) OVER (PARTITION BY d.invoice)
                ) AS has_multi_timestamp_invoice,
                CAST(d.invoice_date AS DATE) AS calendar_date
            FROM {disp_tbl} AS d
            WHERE d.is_core_fact_eligible
        )
        SELECT
            ? AS core_refresh_run_id,
            e.cleaning_run_id,
            f.audit_run_id AS outlier_audit_run_id,
            e.source_ingestion_run_id,
            e.source_sheet,
            e.excel_row,
            e.invoice,
            e.stock_code_raw,
            e.stock_code_canonical,
            e.stock_code_category,
            e.description_raw,
            e.quantity,
            e.invoice_date,
            e.invoice_event_timestamp,
            e.has_multi_timestamp_invoice,
            e.calendar_date,
            e.price,
            e.line_value,
            e.customer_id,
            e.country,
            e.disposition_class,
            e.is_customer_identified,
            e.is_test_record,
            e.is_cancellation,
            e.is_bad_debt_adjustment,
            e.is_inventory_writeoff,
            e.is_zero_price,
            e.is_nominal_price,
            e.is_operational_charge,
            e.is_lens1_commercial,
            e.is_lens2_qualifying_purchase,
            e.is_revenue_included,
            f.is_abs_qty_ge_1000,
            f.is_abs_qty_ge_10000,
            f.is_abs_val_ge_10000,
            f.is_abs_val_ge_25000,
            f.is_abs_val_ge_50000,
            f.is_tukey_qty_extreme,
            f.is_tukey_val_extreme,
            f.has_cross_category_offset,
            f.has_same_sku_reversal_offset,
            f.has_bad_debt_offset,
            f.outlier_classification,
            f.is_any_outlier_or_offset
        FROM eligible_lines AS e
        INNER JOIN {flags_tbl} AS f
           ON e.source_sheet = f.source_sheet
          AND e.excel_row = f.excel_row
        """,
        [core_refresh_run_id],
    )


def _validate_fact_invariants(
    conn: duckdb.DuckDBPyConnection,
    *,
    disp_tbl: str,
    dim_date_tbl: str,
    dim_prod_tbl: str,
    dim_cust_tbl: str,
    fact_tbl: str,
    expected_raw_rows: int,
    expected_deduped_rows: int,
    expect_production_counts: bool,
) -> CoreFactSummary:
    """Assert Task 3.8 fact RI, 100% conservation, NULL customers, and monetary equality."""
    ri_row = conn.execute(
        f"""
        SELECT
            (
                SELECT COUNT(*)
                FROM {fact_tbl} AS f
                LEFT JOIN {dim_cust_tbl} AS c ON f.customer_id = c.customer_id
                WHERE f.customer_id IS NOT NULL AND c.customer_id IS NULL
            ) AS orphan_cust,
            (
                SELECT COUNT(*)
                FROM {fact_tbl} AS f
                LEFT JOIN {dim_prod_tbl} AS p ON f.stock_code_canonical = p.stock_code_canonical
                WHERE p.stock_code_canonical IS NULL
            ) AS orphan_prod,
            (
                SELECT COUNT(*)
                FROM {fact_tbl} AS f
                LEFT JOIN {dim_date_tbl} AS d ON f.calendar_date = d.calendar_date
                WHERE d.calendar_date IS NULL
            ) AS orphan_date
        """
    ).fetchone()
    assert ri_row is not None
    if any(int(v) != 0 for v in ri_row):
        raise CleaningInvariantError(
            "Core referential integrity failure: "
            f"orphan_cust={ri_row[0]}, orphan_prod={ri_row[1]}, orphan_date={ri_row[2]}."
        )

    fact_stats = conn.execute(
        f"""
        SELECT
            COUNT(*),
            COUNT(*) FILTER (WHERE is_lens1_commercial),
            COUNT(*) FILTER (WHERE is_lens2_qualifying_purchase),
            COUNT(*) FILTER (WHERE is_revenue_included),
            COUNT(*) FILTER (WHERE is_test_record),
            COUNT(*) FILTER (WHERE is_nominal_price),
            COUNT(*) FILTER (WHERE customer_id IS NOT NULL),
            COUNT(*) FILTER (WHERE customer_id IS NULL),
            COUNT(DISTINCT invoice) FILTER (WHERE has_multi_timestamp_invoice),
            CAST(COALESCE(SUM(line_value), 0) AS DECIMAL(18, 4)),
            CAST(
                COALESCE(SUM(line_value) FILTER (WHERE is_lens1_commercial), 0) AS DECIMAL(18, 4)
            ),
            CAST(
                COALESCE(
                    SUM(line_value) FILTER (WHERE is_lens2_qualifying_purchase), 0
                ) AS DECIMAL(18, 4)
            )
        FROM {fact_tbl}
        """
    ).fetchone()
    src_stats = conn.execute(
        f"""
        SELECT
            COUNT(*) FILTER (WHERE is_core_fact_eligible),
            COUNT(*) FILTER (WHERE is_overlap_duplicate),
            CAST(
                COALESCE(SUM(line_value) FILTER (WHERE is_core_fact_eligible), 0)
                AS DECIMAL(18, 4)
            ),
            CAST(
                COALESCE(SUM(line_value) FILTER (WHERE is_lens1_commercial), 0)
                AS DECIMAL(18, 4)
            ),
            CAST(
                COALESCE(SUM(line_value) FILTER (WHERE is_lens2_qualifying_purchase), 0)
                AS DECIMAL(18, 4)
            )
        FROM {disp_tbl}
        """
    ).fetchone()

    assert fact_stats is not None and src_stats is not None
    (
        f_cnt,
        l1_cnt,
        l2_cnt,
        rev_cnt,
        test_cnt,
        nom_cnt,
        ident_cnt,
        unident_cnt,
        multi_ts_cnt,
        total_val,
        l1_val,
        l2_val,
    ) = (
        int(fact_stats[0]),
        int(fact_stats[1]),
        int(fact_stats[2]),
        int(fact_stats[3]),
        int(fact_stats[4]),
        int(fact_stats[5]),
        int(fact_stats[6]),
        int(fact_stats[7]),
        int(fact_stats[8]),
        Decimal(str(fact_stats[9])),
        Decimal(str(fact_stats[10])),
        Decimal(str(fact_stats[11])),
    )
    src_elig, src_overlap, src_total_val, src_l1_val, src_l2_val = (
        int(src_stats[0]),
        int(src_stats[1]),
        Decimal(str(src_stats[2])),
        Decimal(str(src_stats[3])),
        Decimal(str(src_stats[4])),
    )

    if f_cnt != expected_deduped_rows or f_cnt != src_elig:
        raise CleaningInvariantError(
            f"Fact row conservation mismatch: fact={f_cnt}, cleaning_eligible={src_elig}."
        )
    if f_cnt + src_overlap != expected_raw_rows:
        raise CleaningInvariantError(
            f"100% raw conservation failed: fact({f_cnt}) + overlap({src_overlap}) != "
            f"raw({expected_raw_rows})."
        )
    if total_val != src_total_val or l1_val != src_l1_val or l2_val != src_l2_val:
        raise CleaningInvariantError(
            "Monetary sum conservation mismatch between cleaning.row_dispositions and "
            "core.fact_invoice_lines."
        )

    dim_recon = conn.execute(
        f"""
        SELECT
            (SELECT CAST(COALESCE(SUM(qualifying_paid_spend), 0) AS DECIMAL(18, 4))
             FROM {dim_cust_tbl}),
            (SELECT COALESCE(SUM(qualifying_paid_line_count), 0) FROM {dim_cust_tbl}),
            (SELECT COALESCE(SUM(core_row_count), 0) FROM {dim_date_tbl}),
            (SELECT COALESCE(SUM(lens1_commercial_row_count), 0) FROM {dim_date_tbl}),
            (SELECT COALESCE(SUM(deduped_row_count), 0) FROM {dim_prod_tbl}),
            (SELECT COALESCE(SUM(lens2_qualifying_row_count), 0) FROM {dim_prod_tbl})
        """
    ).fetchone()
    assert dim_recon is not None
    if (
        Decimal(str(dim_recon[0])) != l2_val
        or int(dim_recon[1]) != l2_cnt
        or int(dim_recon[2]) != f_cnt
        or int(dim_recon[3]) != l1_cnt
        or int(dim_recon[4]) != f_cnt
        or int(dim_recon[5]) != l2_cnt
    ):
        raise CleaningInvariantError(
            "Dimension-to-fact aggregate reconciliation mismatch across core tables."
        )

    if expect_production_counts:
        prod_checks = (
            ("fact.raw_reconciled", f_cnt + src_overlap, EXPECTED_PRODUCTION_RAW_ROWS),
            ("fact.total", f_cnt, EXPECTED_PRODUCTION_DEDUPED_ROWS),
            ("fact.lens1_commercial", l1_cnt, EXPECTED_PRODUCTION_LENS1_COMMERCIAL_ROWS),
            ("fact.lens2_qualifying", l2_cnt, EXPECTED_PRODUCTION_LENS2_QUALIFYING_ROWS),
            ("fact.test_records", test_cnt, EXPECTED_PRODUCTION_TEST_ROWS),
            ("fact.nominal_price", nom_cnt, EXPECTED_PRODUCTION_NOMINAL_PRICE_ROWS),
            ("fact.unidentified", unident_cnt, EXPECTED_PRODUCTION_DEDUPED_UNIDENTIFIED_ROWS),
            ("fact.multi_ts_invoices", multi_ts_cnt, EXPECTED_PRODUCTION_MULTI_TS_INVOICES),
        )
        failures: list[str] = []
        for name, act, exp in prod_checks:
            if act != exp:
                failures.append(f"{name}: expected {exp:,}, got {act:,}")
        if failures:
            raise CleaningInvariantError(
                "Production Task 3.8 fact check failed: " + "; ".join(failures)
            )

    return CoreFactSummary(
        fact_row_count=f_cnt,
        lens1_commercial_rows=l1_cnt,
        lens2_qualifying_purchase_rows=l2_cnt,
        revenue_included_rows=rev_cnt,
        test_record_rows=test_cnt,
        nominal_price_rows=nom_cnt,
        identified_fact_rows=ident_cnt,
        unidentified_fact_rows=unident_cnt,
        multi_timestamp_invoice_count=multi_ts_cnt,
        total_line_value=total_val,
        lens1_line_value=l1_val,
        lens2_line_value=l2_val,
    )


def _table_exists(conn: duckdb.DuckDBPyConnection, schema_table: str) -> bool:
    schema_name, table_name = schema_table.split(".", 1)
    row = conn.execute(
        """
        SELECT COUNT(*)
        FROM information_schema.tables
        WHERE table_catalog = current_database()
          AND table_schema = ?
          AND table_name = ?
        """,
        [schema_name, table_name],
    ).fetchone()
    return row is not None and int(row[0]) > 0


def run_core_dimensions_on_connection(
    conn: duckdb.DuckDBPyConnection,
    *,
    expect_production_counts: bool = False,
    _test_hook_after_build: object | None = None,
) -> CoreDimensionsResult:
    """Task 3.7: Build/refresh core dimensions without touching staging or cleaning."""
    initialize_core_schema(conn)
    (
        cleaning_run_id,
        ingestion_run_id,
        source_sha256,
        _raw_rows,
        _deduped_rows,
        _sku_cnt,
    ) = fetch_validated_batch2_cleaning_snapshot(conn)

    fact_tbl = qualify_table(conn, FACT_INVOICE_LINES_TABLE)
    if _table_exists(conn, FACT_INVOICE_LINES_TABLE):
        existing_fact_rows = conn.execute(f"SELECT COUNT(*) FROM {fact_tbl}").fetchone()
        if existing_fact_rows is not None and int(existing_fact_rows[0]) > 0:
            raise CleaningInvariantError(
                "core.fact_invoice_lines already contains rows holding FK references to "
                "dimensions; use refresh_core_warehouse_on_connection for child-first teardown "
                "and parent-first rebuild."
            )

    started_at = datetime.now(tz=UTC).replace(microsecond=0)
    core_run_id = f"core_dims_{started_at.strftime('%Y%m%dT%H%M%SZ')}_{uuid4().hex[:8]}"
    started_naive = started_at.replace(tzinfo=None)

    _record_core_refresh_start(
        conn,
        core_refresh_run_id=core_run_id,
        source_cleaning_run_id=cleaning_run_id,
        source_outlier_audit_run_id=None,
        source_ingestion_run_id=ingestion_run_id,
        source_sha256=source_sha256,
        started_at_utc=started_naive,
        pipeline_stage="task3_7_dimensions",
    )

    disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)
    tax_tbl = qualify_table(conn, STOCK_CODE_TAXONOMY_TABLE)
    dim_date_tbl = qualify_table(conn, DIM_DATE_TABLE)
    dim_prod_tbl = qualify_table(conn, DIM_PRODUCT_TABLE)
    dim_cust_tbl = qualify_table(conn, DIM_CUSTOMER_TABLE)

    in_tx = False
    try:
        conn.begin()
        in_tx = True

        # Drop child fact first (if empty table exists) before dropping/recreating parent dims.
        conn.execute(f"DROP TABLE IF EXISTS {fact_tbl}")
        conn.execute(f"DROP TABLE IF EXISTS {dim_cust_tbl}")
        conn.execute(f"DROP TABLE IF EXISTS {dim_prod_tbl}")
        conn.execute(f"DROP TABLE IF EXISTS {dim_date_tbl}")

        _create_dimension_tables(conn)
        _populate_dim_date(conn, disp_tbl=disp_tbl, dim_date_tbl=dim_date_tbl)
        _populate_dim_product(conn, tax_tbl=tax_tbl, disp_tbl=disp_tbl, dim_prod_tbl=dim_prod_tbl)
        _populate_dim_customer(conn, disp_tbl=disp_tbl, dim_cust_tbl=dim_cust_tbl)

        summary = _validate_dimensions_invariants(
            conn,
            disp_tbl=disp_tbl,
            tax_tbl=tax_tbl,
            dim_date_tbl=dim_date_tbl,
            dim_prod_tbl=dim_prod_tbl,
            dim_cust_tbl=dim_cust_tbl,
            expect_production_counts=expect_production_counts,
        )

        if callable(_test_hook_after_build):
            _test_hook_after_build(conn)

        completed_naive = datetime.now(tz=UTC).replace(microsecond=0, tzinfo=None)
        _finalize_core_refresh_run(
            conn,
            core_refresh_run_id=core_run_id,
            completed_at_utc=completed_naive,
            status="succeeded",
            dim_customer_rows=summary.customer_count,
            dim_product_rows=summary.product_count,
            dim_date_rows=summary.date_count,
        )
        conn.commit()
        in_tx = False
    except Exception as exc:
        if in_tx:
            try:
                conn.rollback()
            except duckdb.Error:
                pass
        category = (
            exc.category
            if isinstance(exc, CleaningError)
            else ("database_error" if isinstance(exc, duckdb.Error) else "unexpected_error")
        )
        completed_naive = datetime.now(tz=UTC).replace(microsecond=0, tzinfo=None)
        _finalize_core_refresh_run(
            conn,
            core_refresh_run_id=core_run_id,
            completed_at_utc=completed_naive,
            status="failed",
            error_category=category,
            error_message=str(exc),
        )
        raise

    return CoreDimensionsResult(
        core_refresh_run_id=core_run_id,
        source_cleaning_run_id=cleaning_run_id,
        source_ingestion_run_id=ingestion_run_id,
        source_sha256=source_sha256,
        dimensions=summary,
    )


def run_core_fact_on_connection(
    conn: duckdb.DuckDBPyConnection,
    *,
    expect_production_counts: bool = False,
    _test_hook_after_insert: object | None = None,
) -> CoreFactResult:
    """Task 3.8: Build/refresh core.fact_invoice_lines on top of populated core dimensions."""
    initialize_core_schema(conn)
    (
        cleaning_run_id,
        ingestion_run_id,
        source_sha256,
        raw_rows,
        deduped_rows,
        _sku_cnt,
    ) = fetch_validated_batch2_cleaning_snapshot(conn)
    outlier_audit_run_id = _fetch_validated_outlier_snapshot(
        conn,
        expected_cleaning_run_id=cleaning_run_id,
        expected_total_rows=raw_rows,
    )

    disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)
    tax_tbl = qualify_table(conn, STOCK_CODE_TAXONOMY_TABLE)
    flags_tbl = qualify_table(conn, ROW_OUTLIER_FLAGS_TABLE)
    dim_date_tbl = qualify_table(conn, DIM_DATE_TABLE)
    dim_prod_tbl = qualify_table(conn, DIM_PRODUCT_TABLE)
    dim_cust_tbl = qualify_table(conn, DIM_CUSTOMER_TABLE)
    fact_tbl = qualify_table(conn, FACT_INVOICE_LINES_TABLE)

    for req_tbl in (DIM_CUSTOMER_TABLE, DIM_PRODUCT_TABLE, DIM_DATE_TABLE):
        if not _table_exists(conn, req_tbl):
            raise CleaningInvariantError(
                f"Required dimension table missing ({req_tbl}; dim_customer count = 0); "
                "run Task 3.7 dimensions build first."
            )

    # Validate dimensions are present before building fact (fail closed on missing Task 3.7).
    dim_summary = _validate_dimensions_invariants(
        conn,
        disp_tbl=disp_tbl,
        tax_tbl=tax_tbl,
        dim_date_tbl=dim_date_tbl,
        dim_prod_tbl=dim_prod_tbl,
        dim_cust_tbl=dim_cust_tbl,
        expect_production_counts=expect_production_counts,
    )

    started_at = datetime.now(tz=UTC).replace(microsecond=0)
    core_run_id = f"core_fact_{started_at.strftime('%Y%m%dT%H%M%SZ')}_{uuid4().hex[:8]}"
    started_naive = started_at.replace(tzinfo=None)

    _record_core_refresh_start(
        conn,
        core_refresh_run_id=core_run_id,
        source_cleaning_run_id=cleaning_run_id,
        source_outlier_audit_run_id=outlier_audit_run_id,
        source_ingestion_run_id=ingestion_run_id,
        source_sha256=source_sha256,
        started_at_utc=started_naive,
        pipeline_stage="task3_8_fact",
    )

    in_tx = False
    try:
        conn.begin()
        in_tx = True

        conn.execute(f"DROP TABLE IF EXISTS {fact_tbl}")
        _create_fact_table(conn)
        _populate_fact_invoice_lines(
            conn,
            core_refresh_run_id=core_run_id,
            disp_tbl=disp_tbl,
            flags_tbl=flags_tbl,
            fact_tbl=fact_tbl,
        )
        fact_summary = _validate_fact_invariants(
            conn,
            disp_tbl=disp_tbl,
            dim_date_tbl=dim_date_tbl,
            dim_prod_tbl=dim_prod_tbl,
            dim_cust_tbl=dim_cust_tbl,
            fact_tbl=fact_tbl,
            expected_raw_rows=raw_rows,
            expected_deduped_rows=deduped_rows,
            expect_production_counts=expect_production_counts,
        )

        if callable(_test_hook_after_insert):
            _test_hook_after_insert(conn)

        completed_naive = datetime.now(tz=UTC).replace(microsecond=0, tzinfo=None)
        _finalize_core_refresh_run(
            conn,
            core_refresh_run_id=core_run_id,
            completed_at_utc=completed_naive,
            status="succeeded",
            dim_customer_rows=dim_summary.customer_count,
            dim_product_rows=dim_summary.product_count,
            dim_date_rows=dim_summary.date_count,
            fact_invoice_lines_rows=fact_summary.fact_row_count,
        )
        conn.commit()
        in_tx = False
    except Exception as exc:
        if in_tx:
            try:
                conn.rollback()
            except duckdb.Error:
                pass
        category = (
            exc.category
            if isinstance(exc, CleaningError)
            else ("database_error" if isinstance(exc, duckdb.Error) else "unexpected_error")
        )
        completed_naive = datetime.now(tz=UTC).replace(microsecond=0, tzinfo=None)
        _finalize_core_refresh_run(
            conn,
            core_refresh_run_id=core_run_id,
            completed_at_utc=completed_naive,
            status="failed",
            error_category=category,
            error_message=str(exc),
        )
        raise

    return CoreFactResult(
        core_refresh_run_id=core_run_id,
        source_cleaning_run_id=cleaning_run_id,
        source_outlier_audit_run_id=outlier_audit_run_id,
        source_ingestion_run_id=ingestion_run_id,
        source_sha256=source_sha256,
        fact=fact_summary,
    )


def refresh_core_warehouse_on_connection(
    conn: duckdb.DuckDBPyConnection,
    *,
    expect_production_counts: bool = False,
    _test_hook_after_insert: object | None = None,
) -> CoreRefreshResult:
    """Execute atomic ADR-001 core refresh leaving staging and cleaning untouched."""
    initialize_core_schema(conn)
    (
        cleaning_run_id,
        ingestion_run_id,
        source_sha256,
        raw_rows,
        deduped_rows,
        _sku_cnt,
    ) = fetch_validated_batch2_cleaning_snapshot(conn)
    outlier_audit_run_id = _fetch_validated_outlier_snapshot(
        conn,
        expected_cleaning_run_id=cleaning_run_id,
        expected_total_rows=raw_rows,
    )

    started_at = datetime.now(tz=UTC).replace(microsecond=0)
    core_run_id = f"core_ref_{started_at.strftime('%Y%m%dT%H%M%SZ')}_{uuid4().hex[:8]}"
    started_naive = started_at.replace(tzinfo=None)

    _record_core_refresh_start(
        conn,
        core_refresh_run_id=core_run_id,
        source_cleaning_run_id=cleaning_run_id,
        source_outlier_audit_run_id=outlier_audit_run_id,
        source_ingestion_run_id=ingestion_run_id,
        source_sha256=source_sha256,
        started_at_utc=started_naive,
        pipeline_stage="task3_7_3_8_core_refresh",
    )

    disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)
    tax_tbl = qualify_table(conn, STOCK_CODE_TAXONOMY_TABLE)
    flags_tbl = qualify_table(conn, ROW_OUTLIER_FLAGS_TABLE)
    dim_date_tbl = qualify_table(conn, DIM_DATE_TABLE)
    dim_prod_tbl = qualify_table(conn, DIM_PRODUCT_TABLE)
    dim_cust_tbl = qualify_table(conn, DIM_CUSTOMER_TABLE)
    fact_tbl = qualify_table(conn, FACT_INVOICE_LINES_TABLE)

    in_tx = False
    try:
        conn.begin()
        in_tx = True

        # Strict ADR-001 child-first DDL teardown so FK ART indexes never block parent rebuild.
        conn.execute(f"DROP TABLE IF EXISTS {fact_tbl}")
        conn.execute(f"DROP TABLE IF EXISTS {dim_cust_tbl}")
        conn.execute(f"DROP TABLE IF EXISTS {dim_prod_tbl}")
        conn.execute(f"DROP TABLE IF EXISTS {dim_date_tbl}")

        # Strict ADR-001 parent-first creation & population: dimensions first, then fact table.
        _create_dimension_tables(conn)
        _populate_dim_date(conn, disp_tbl=disp_tbl, dim_date_tbl=dim_date_tbl)
        _populate_dim_product(conn, tax_tbl=tax_tbl, disp_tbl=disp_tbl, dim_prod_tbl=dim_prod_tbl)
        _populate_dim_customer(conn, disp_tbl=disp_tbl, dim_cust_tbl=dim_cust_tbl)
        dim_summary = _validate_dimensions_invariants(
            conn,
            disp_tbl=disp_tbl,
            tax_tbl=tax_tbl,
            dim_date_tbl=dim_date_tbl,
            dim_prod_tbl=dim_prod_tbl,
            dim_cust_tbl=dim_cust_tbl,
            expect_production_counts=expect_production_counts,
        )

        _create_fact_table(conn)
        _populate_fact_invoice_lines(
            conn,
            core_refresh_run_id=core_run_id,
            disp_tbl=disp_tbl,
            flags_tbl=flags_tbl,
            fact_tbl=fact_tbl,
        )
        fact_summary = _validate_fact_invariants(
            conn,
            disp_tbl=disp_tbl,
            dim_date_tbl=dim_date_tbl,
            dim_prod_tbl=dim_prod_tbl,
            dim_cust_tbl=dim_cust_tbl,
            fact_tbl=fact_tbl,
            expected_raw_rows=raw_rows,
            expected_deduped_rows=deduped_rows,
            expect_production_counts=expect_production_counts,
        )

        if callable(_test_hook_after_insert):
            _test_hook_after_insert(conn)

        completed_naive = datetime.now(tz=UTC).replace(microsecond=0, tzinfo=None)
        _finalize_core_refresh_run(
            conn,
            core_refresh_run_id=core_run_id,
            completed_at_utc=completed_naive,
            status="succeeded",
            dim_customer_rows=dim_summary.customer_count,
            dim_product_rows=dim_summary.product_count,
            dim_date_rows=dim_summary.date_count,
            fact_invoice_lines_rows=fact_summary.fact_row_count,
        )
        conn.commit()
        in_tx = False
    except Exception as exc:
        if in_tx:
            try:
                conn.rollback()
            except duckdb.Error:
                pass
        category = (
            exc.category
            if isinstance(exc, CleaningError)
            else ("database_error" if isinstance(exc, duckdb.Error) else "unexpected_error")
        )
        completed_naive = datetime.now(tz=UTC).replace(microsecond=0, tzinfo=None)
        _finalize_core_refresh_run(
            conn,
            core_refresh_run_id=core_run_id,
            completed_at_utc=completed_naive,
            status="failed",
            error_category=category,
            error_message=str(exc),
        )
        raise

    return CoreRefreshResult(
        core_refresh_run_id=core_run_id,
        source_cleaning_run_id=cleaning_run_id,
        source_outlier_audit_run_id=outlier_audit_run_id,
        source_ingestion_run_id=ingestion_run_id,
        source_sha256=source_sha256,
        dimensions=dim_summary,
        fact=fact_summary,
    )


def run_core_dimensions(
    duckdb_path: Path | str | None = None,
    *,
    expect_production_counts: bool = False,
    settings: Settings | None = None,
) -> CoreDimensionsResult:
    """Open configured DuckDB write connection cleanly and execute Task 3.7 dimension build."""
    cfg = settings or get_settings()
    with duckdb_connection(duckdb_path, read_only=False, settings=cfg) as conn:
        return run_core_dimensions_on_connection(
            conn,
            expect_production_counts=expect_production_counts,
        )


def refresh_core_warehouse(
    duckdb_path: Path | str | None = None,
    *,
    expect_production_counts: bool = False,
    settings: Settings | None = None,
) -> CoreRefreshResult:
    """Open configured DuckDB write connection cleanly and execute full atomic core refresh."""
    cfg = settings or get_settings()
    with duckdb_connection(duckdb_path, read_only=False, settings=cfg) as conn:
        return refresh_core_warehouse_on_connection(
            conn,
            expect_production_counts=expect_production_counts,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.pipeline.core",
        description="Run Task 3.7–3.8 atomic core star-schema refresh from cleaning snapshots.",
    )
    parser.add_argument(
        "--expect-production-counts",
        action="store_true",
        help="Assert Online Retail II production dimension & fact counts.",
    )
    args = parser.parse_args(argv)
    res = refresh_core_warehouse(expect_production_counts=args.expect_production_counts)
    print(
        f"[core] core_refresh_run_id={res.core_refresh_run_id} "
        f"dim_customer={res.dimensions.customer_count} "
        f"dim_product={res.dimensions.product_count} "
        f"dim_date={res.dimensions.date_count} "
        f"fact_invoice_lines={res.fact.fact_row_count}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
