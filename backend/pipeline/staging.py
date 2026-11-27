"""DuckDB staging schema management, typed batch persistence, and ingestion run logging."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

import duckdb
import pandas as pd

from backend.pipeline.workbook import StagedSourceRow

STAGING_SCHEMA = "staging"
RAW_TRANSACTIONS_TABLE = f"{STAGING_SCHEMA}.raw_transactions"
INGESTION_RUNS_TABLE = f"{STAGING_SCHEMA}.ingestion_runs"

_BATCH_COLUMNS = (
    "ingestion_run_id",
    "source_sheet",
    "excel_row",
    "ingested_at_utc",
    "invoice",
    "stock_code",
    "description",
    "quantity",
    "invoice_date",
    "price",
    "customer_id",
    "country",
)

_SECRET_PATTERN = re.compile(r"(?i)(password|secret|token|api[_-]?key)\s*[:=]\s*\S+")


@dataclass(frozen=True)
class IngestionRunStart:
    """Initial observability record written before starting a staging load."""

    ingestion_run_id: str
    source_filename: str
    source_path: str
    source_sha256: str
    source_size_bytes: int
    checksum_verified: bool
    started_at_utc: datetime
    worksheets_expected: str


def sanitize_error_message(message: str, *, max_length: int = 500) -> str:
    """Truncate diagnostic errors and strip credential-like key/value pairs."""
    cleaned = _SECRET_PATTERN.sub(r"\1=[REDACTED]", message.strip())
    if len(cleaned) <= max_length:
        return cleaned
    return cleaned[: max_length - 3] + "..."


def _quoted_catalog(conn: duckdb.DuckDBPyConnection) -> str:
    """Return double-quoted current DuckDB catalog name to prevent schema/file-name ambiguity."""
    rows = conn.execute("SELECT current_database()").fetchall()
    catalog = str(rows[0][0]) if rows else "memory"
    escaped = catalog.replace('"', '""')
    return f'"{escaped}"'


def qualify_staging_table(conn: duckdb.DuckDBPyConnection, table_name: str) -> str:
    """Qualify a staging table name with the active DuckDB catalog."""
    short_name = table_name.split(".", 1)[-1]
    return f"{_quoted_catalog(conn)}.{STAGING_SCHEMA}.{short_name}"


def initialize_staging_schema(conn: duckdb.DuckDBPyConnection) -> None:
    """Idempotently create the staging schema, raw table, and ingestion log table."""
    catalog = _quoted_catalog(conn)
    raw_table = f"{catalog}.{RAW_TRANSACTIONS_TABLE}"
    runs_table = f"{catalog}.{INGESTION_RUNS_TABLE}"
    conn.execute(f"CREATE SCHEMA IF NOT EXISTS {catalog}.{STAGING_SCHEMA}")
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {raw_table} (
            ingestion_run_id VARCHAR NOT NULL,
            source_sheet VARCHAR NOT NULL,
            excel_row BIGINT NOT NULL,
            ingested_at_utc TIMESTAMP NOT NULL,
            invoice VARCHAR,
            stock_code VARCHAR,
            description VARCHAR,
            quantity BIGINT,
            invoice_date TIMESTAMP,
            price DECIMAL(18, 4),
            customer_id BIGINT,
            country VARCHAR,
            PRIMARY KEY (source_sheet, excel_row)
        )
        """
    )
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {runs_table} (
            ingestion_run_id VARCHAR PRIMARY KEY,
            source_filename VARCHAR NOT NULL,
            source_path VARCHAR NOT NULL,
            source_sha256 VARCHAR NOT NULL,
            source_size_bytes BIGINT NOT NULL,
            checksum_verified BOOLEAN NOT NULL,
            started_at_utc TIMESTAMP NOT NULL,
            completed_at_utc TIMESTAMP,
            status VARCHAR NOT NULL,
            worksheets_expected VARCHAR NOT NULL,
            worksheets_ingested VARCHAR,
            rows_read_sheet1 BIGINT NOT NULL DEFAULT 0,
            rows_read_sheet2 BIGINT NOT NULL DEFAULT 0,
            rows_read_total BIGINT NOT NULL DEFAULT 0,
            rows_staged_total BIGINT NOT NULL DEFAULT 0,
            error_category VARCHAR,
            error_message VARCHAR
        )
        """
    )


def record_ingestion_run_start(
    conn: duckdb.DuckDBPyConnection,
    run: IngestionRunStart,
    *,
    initial_status: Literal["running", "failed"] = "running",
    error_category: str | None = None,
    error_message: str | None = None,
) -> None:
    """Persist an ingestion run metadata entry in its own auto-committed statement."""
    completed_at = datetime.now(tz=UTC).replace(tzinfo=None) if initial_status == "failed" else None
    safe_err = sanitize_error_message(error_message) if error_message else None
    runs_table = qualify_staging_table(conn, INGESTION_RUNS_TABLE)
    conn.execute(
        f"""
        INSERT INTO {runs_table} (
            ingestion_run_id,
            source_filename,
            source_path,
            source_sha256,
            source_size_bytes,
            checksum_verified,
            started_at_utc,
            completed_at_utc,
            status,
            worksheets_expected,
            worksheets_ingested,
            rows_read_sheet1,
            rows_read_sheet2,
            rows_read_total,
            rows_staged_total,
            error_category,
            error_message
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, 0, 0, 0, ?, ?)
        """,
        [
            run.ingestion_run_id,
            run.source_filename,
            run.source_path,
            run.source_sha256,
            run.source_size_bytes,
            run.checksum_verified,
            run.started_at_utc,
            completed_at,
            initial_status,
            run.worksheets_expected,
            error_category,
            safe_err,
        ],
    )


def clear_staged_transactions(conn: duckdb.DuckDBPyConnection) -> None:
    """Clear staged raw transactions inside an active transaction for clean re-ingestion."""
    raw_table = qualify_staging_table(conn, RAW_TRANSACTIONS_TABLE)
    conn.execute(f"DELETE FROM {raw_table}")


def insert_staging_batch(
    conn: duckdb.DuckDBPyConnection,
    rows: list[StagedSourceRow],
    *,
    ingestion_run_id: str,
    ingested_at_utc: datetime,
) -> int:
    """Insert a batch of validated rows using explicit DuckDB SQL casts inside a transaction."""
    if not rows:
        return 0

    raw_table = qualify_staging_table(conn, RAW_TRANSACTIONS_TABLE)
    df = pd.DataFrame(
        {
            "ingestion_run_id": [ingestion_run_id] * len(rows),
            "source_sheet": [r.source_sheet for r in rows],
            "excel_row": pd.Series([r.excel_row for r in rows], dtype="int64"),
            "ingested_at_utc": pd.Series([ingested_at_utc] * len(rows), dtype="datetime64[us]"),
            "invoice": pd.Series([r.invoice for r in rows], dtype="object"),
            "stock_code": pd.Series([r.stock_code for r in rows], dtype="object"),
            "description": pd.Series([r.description for r in rows], dtype="object"),
            "quantity": pd.Series([r.quantity for r in rows], dtype="Int64"),
            "invoice_date": pd.Series([r.invoice_date for r in rows], dtype="datetime64[us]"),
            # Pass exact string decimals so DuckDB scans VARCHAR -> DECIMAL(18,4) without
            # sniffing a narrower DECIMAL(p,4) precision from early rows in the batch.
            "price": pd.Series(
                [str(r.price) if r.price is not None else None for r in rows],
                dtype="object",
            ),
            "customer_id": pd.Series([r.customer_id for r in rows], dtype="Int64"),
            "country": pd.Series([r.country for r in rows], dtype="object"),
        },
        columns=list(_BATCH_COLUMNS),
    )

    view_name = "datalens_staging_batch"
    conn.register(view_name, df)
    try:
        conn.execute(
            f"""
            INSERT INTO {raw_table} (
                ingestion_run_id,
                source_sheet,
                excel_row,
                ingested_at_utc,
                invoice,
                stock_code,
                description,
                quantity,
                invoice_date,
                price,
                customer_id,
                country
            )
            SELECT
                CAST(ingestion_run_id AS VARCHAR),
                CAST(source_sheet AS VARCHAR),
                CAST(excel_row AS BIGINT),
                CAST(ingested_at_utc AS TIMESTAMP),
                CAST(invoice AS VARCHAR),
                CAST(stock_code AS VARCHAR),
                CAST(description AS VARCHAR),
                CAST(quantity AS BIGINT),
                CAST(invoice_date AS TIMESTAMP),
                CAST(price AS DECIMAL(18, 4)),
                CAST(customer_id AS BIGINT),
                CAST(country AS VARCHAR)
            FROM {view_name}
            """
        )
    finally:
        # Guard unregister so an aborted-transaction state never masks the root SQL exception.
        try:
            conn.unregister(view_name)
        except duckdb.Error:
            pass

    return len(rows)


def fetch_staged_counts_by_sheet(
    conn: duckdb.DuckDBPyConnection,
    *,
    ingestion_run_id: str,
) -> dict[str, int]:
    """Return committed or in-transaction staged row counts grouped by source_sheet."""
    raw_table = qualify_staging_table(conn, RAW_TRANSACTIONS_TABLE)
    rows = conn.execute(
        f"""
        SELECT source_sheet, COUNT(*) AS row_count
        FROM {raw_table}
        WHERE ingestion_run_id = ?
        GROUP BY source_sheet
        """,
        [ingestion_run_id],
    ).fetchall()
    return {str(sheet): int(count) for sheet, count in rows}


def finalize_ingestion_run(
    conn: duckdb.DuckDBPyConnection,
    *,
    ingestion_run_id: str,
    completed_at_utc: datetime,
    status: Literal["succeeded", "failed"],
    worksheets_ingested: str | None,
    rows_read_sheet1: int,
    rows_read_sheet2: int,
    rows_read_total: int,
    rows_staged_total: int,
    error_category: str | None = None,
    error_message: str | None = None,
) -> None:
    """Update an ingestion_runs record with final execution counts and outcome status."""
    safe_err = sanitize_error_message(error_message) if error_message else None
    runs_table = qualify_staging_table(conn, INGESTION_RUNS_TABLE)
    conn.execute(
        f"""
        UPDATE {runs_table}
        SET
            completed_at_utc = ?,
            status = ?,
            worksheets_ingested = ?,
            rows_read_sheet1 = ?,
            rows_read_sheet2 = ?,
            rows_read_total = ?,
            rows_staged_total = ?,
            error_category = ?,
            error_message = ?
        WHERE ingestion_run_id = ?
        """,
        [
            completed_at_utc,
            status,
            worksheets_ingested,
            rows_read_sheet1,
            rows_read_sheet2,
            rows_read_total,
            rows_staged_total,
            error_category,
            safe_err,
            ingestion_run_id,
        ],
    )
