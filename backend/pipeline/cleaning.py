"""Phase 3 Batch 1 cleaning foundation: schema, overlap pairing, and SKU taxonomy."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import uuid4

import duckdb
import pandas as pd

from backend.core.config import Settings, get_settings
from backend.core.db import duckdb_connection
from backend.pipeline.audit import (
    ALL_CATEGORIES,
    StockCodeCategory,
    StockCodeEvidence,
    classify_from_evidence,
    normalize_stock_code,
)
from backend.pipeline.staging import (
    INGESTION_RUNS_TABLE,
    RAW_TRANSACTIONS_TABLE,
    sanitize_error_message,
)

CLEANING_SCHEMA = "cleaning"
CLEANING_RUNS_TABLE = f"{CLEANING_SCHEMA}.cleaning_runs"
STOCK_CODE_TAXONOMY_TABLE = f"{CLEANING_SCHEMA}.stock_code_taxonomy"
ROW_DISPOSITIONS_TABLE = f"{CLEANING_SCHEMA}.row_dispositions"

SHEET_OVERLAP_SURVIVOR = "Year 2009-2010"
SHEET_OVERLAP_DUPLICATE = "Year 2010-2011"
OVERLAP_START = datetime(2010, 12, 1, 0, 0, 0)
OVERLAP_END = datetime(2010, 12, 10, 0, 0, 0)

EXPECTED_PRODUCTION_RAW_ROWS = 1_067_371
EXPECTED_PRODUCTION_OVERLAP_PAIRS = 22_523
EXPECTED_PRODUCTION_DEDUPED_ROWS = 1_044_848
EXPECTED_PRODUCTION_CANONICAL_SKUS = 5_131
EXPECTED_PRODUCTION_MERCHANDISE_SKUS = 4_736
EXPECTED_PRODUCTION_OPERATIONAL_SKUS = 26
EXPECTED_PRODUCTION_UNRESOLVED_SKUS = 369

NOMINAL_PRICE_THRESHOLD = Decimal("0.0010")
EXPECTED_PRODUCTION_LENS1_COMMERCIAL_ROWS = 1_014_994
EXPECTED_PRODUCTION_LENS2_QUALIFYING_ROWS = 788_113
EXPECTED_PRODUCTION_NOMINAL_PRICE_ROWS = 17
EXPECTED_PRODUCTION_DEDUPED_UNIDENTIFIED_ROWS = 235_287

DISPOSITION_CLASSES: tuple[str, ...] = (
    "cross_sheet_overlap_duplicate",
    "test_record",
    "bad_debt_adjustment_A",
    "cancellation_C_positive_exception",
    "cancellation_C_merchandise",
    "cancellation_C_operational_other",
    "inventory_writeoff_neg_qty_price0",
    "zero_price_pos_qty_identified",
    "zero_price_pos_qty_unidentified",
    "valid_paid_merchandise_identified",
    "valid_paid_merchandise_unidentified",
    "valid_paid_operational_identified",
    "valid_paid_operational_unidentified",
)

EXPECTED_PRODUCTION_DISPOSITION_COUNTS: dict[str, int] = {
    "cross_sheet_overlap_duplicate": 22_523,
    "test_record": 17,
    "bad_debt_adjustment_A": 6,
    "cancellation_C_positive_exception": 1,
    "cancellation_C_merchandise": 17_971,
    "cancellation_C_operational_other": 1_189,
    "inventory_writeoff_neg_qty_price0": 3_393,
    "zero_price_pos_qty_identified": 68,
    "zero_price_pos_qty_unidentified": 2_560,
    "valid_paid_merchandise_identified": 788_113,
    "valid_paid_merchandise_unidentified": 226_881,
    "valid_paid_operational_identified": 2_922,
    "valid_paid_operational_unidentified": 1_727,
}

OPERATIONAL_CATEGORIES: frozenset[StockCodeCategory] = frozenset(
    cat for cat in ALL_CATEGORIES if cat not in ("confirmed_merchandise", "unresolved_ambiguous")
)


class CleaningError(RuntimeError):
    """Base error raised by Phase 3 cleaning initialization, matching, or invariants."""

    category: str = "cleaning_error"

    def __init__(self, message: str, *, category: str | None = None) -> None:
        super().__init__(message)
        if category is not None:
            self.category = category


class MissingStagingDataError(CleaningError):
    category = "missing_staging_data"


class OverlapMismatchError(CleaningError):
    category = "overlap_mismatch"


class CleaningInvariantError(CleaningError):
    category = "cleaning_invariant_violation"


@dataclass(frozen=True)
class OverlapMatchSummary:
    """Deterministic cross-sheet overlap matching statistics inside [2010-12-01, 2010-12-10)."""

    sheet1_overlap_rows: int
    sheet2_overlap_rows: int
    matched_pairs: int
    unmatched_rows: int
    repeated_occurrence_pairs: int


@dataclass(frozen=True)
class TaxonomyBuildResult:
    """Canonical StockCode classification counts verified across raw and deduped views."""

    canonical_skus_total: int
    confirmed_merchandise_skus: int
    operational_skus: int
    unresolved_skus: int
    category_counts: dict[StockCodeCategory, int]


@dataclass(frozen=True)
class CleaningFoundationResult:
    """Summary returned after a committed Batch 1 cleaning foundation execution."""

    cleaning_run_id: str
    source_ingestion_run_id: str
    source_sha256: str
    raw_rows_total: int
    overlap_pairs_matched: int
    overlap_duplicates_removed: int
    deduped_rows_total: int
    canonical_skus_total: int
    category_counts: dict[StockCodeCategory, int]


@dataclass(frozen=True)
class _DispositionSummary:
    """Validated Batch 2 disposition and analytical eligibility counts."""

    disposition_counts: dict[str, int]
    lens1_commercial_rows: int
    lens2_qualifying_purchase_rows: int
    revenue_included_rows: int
    operational_charge_rows: int
    nominal_price_rows: int
    deduped_unidentified_rows: int


@dataclass(frozen=True)
class CleaningDispositionsResult:
    """Summary returned after a committed Batch 2 disposition and flag execution."""

    cleaning_run_id: str
    source_ingestion_run_id: str
    source_sha256: str
    raw_rows_total: int
    overlap_pairs_matched: int
    overlap_duplicates_removed: int
    deduped_rows_total: int
    canonical_skus_total: int
    category_counts: dict[StockCodeCategory, int]
    disposition_counts: dict[str, int]
    lens1_commercial_rows: int
    lens2_qualifying_purchase_rows: int
    revenue_included_rows: int
    operational_charge_rows: int
    nominal_price_rows: int
    deduped_unidentified_rows: int


def _quoted_catalog(conn: duckdb.DuckDBPyConnection) -> str:
    rows = conn.execute("SELECT current_database()").fetchall()
    catalog = str(rows[0][0]) if rows else "memory"
    escaped = catalog.replace('"', '""')
    return f'"{escaped}"'


def qualify_table(conn: duckdb.DuckDBPyConnection, schema_table: str) -> str:
    """Qualify a ``schema.table`` identifier with the active DuckDB catalog."""
    schema_name, table_name = schema_table.split(".", 1)
    return f"{_quoted_catalog(conn)}.{schema_name}.{table_name}"


def _sql_string_list(values: Iterable[str]) -> str:
    quoted = ["'" + v.replace("'", "''") + "'" for v in values]
    return ", ".join(quoted)


def initialize_cleaning_schema(conn: duckdb.DuckDBPyConnection) -> None:
    """Idempotently create the cleaning schema, audit log, taxonomy, and disposition tables."""
    catalog = _quoted_catalog(conn)
    runs_tbl = f"{catalog}.{CLEANING_RUNS_TABLE}"
    tax_tbl = f"{catalog}.{STOCK_CODE_TAXONOMY_TABLE}"
    disp_tbl = f"{catalog}.{ROW_DISPOSITIONS_TABLE}"

    cat_sql = _sql_string_list(ALL_CATEGORIES)
    disp_sql = _sql_string_list(DISPOSITION_CLASSES)

    conn.execute(f"CREATE SCHEMA IF NOT EXISTS {catalog}.{CLEANING_SCHEMA}")
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {runs_tbl} (
            cleaning_run_id VARCHAR PRIMARY KEY,
            source_ingestion_run_id VARCHAR NOT NULL,
            source_sha256 VARCHAR NOT NULL,
            started_at_utc TIMESTAMP NOT NULL,
            completed_at_utc TIMESTAMP,
            status VARCHAR NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
            pipeline_stage VARCHAR NOT NULL,
            raw_rows_total BIGINT NOT NULL DEFAULT 0,
            overlap_pairs_matched BIGINT NOT NULL DEFAULT 0,
            overlap_duplicates_removed BIGINT NOT NULL DEFAULT 0,
            deduped_rows_total BIGINT NOT NULL DEFAULT 0,
            canonical_skus_total BIGINT NOT NULL DEFAULT 0,
            confirmed_merchandise_skus BIGINT NOT NULL DEFAULT 0,
            operational_skus BIGINT NOT NULL DEFAULT 0,
            unresolved_skus BIGINT NOT NULL DEFAULT 0,
            error_category VARCHAR,
            error_message VARCHAR
        )
        """
    )
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {tax_tbl} (
            cleaning_run_id VARCHAR NOT NULL,
            stock_code_canonical VARCHAR PRIMARY KEY,
            stock_code_category VARCHAR NOT NULL CHECK (stock_code_category IN ({cat_sql})),
            raw_code_variants BIGINT NOT NULL CHECK (raw_code_variants >= 1),
            raw_row_count BIGINT NOT NULL CHECK (raw_row_count >= 1),
            deduped_row_count BIGINT NOT NULL CHECK (deduped_row_count >= 0),
            positive_qty_rows BIGINT NOT NULL DEFAULT 0,
            negative_qty_rows BIGINT NOT NULL DEFAULT 0,
            zero_qty_rows BIGINT NOT NULL DEFAULT 0,
            positive_price_rows BIGINT NOT NULL DEFAULT 0,
            zero_price_rows BIGINT NOT NULL DEFAULT 0,
            negative_price_rows BIGINT NOT NULL DEFAULT 0,
            customer_id_rows BIGINT NOT NULL DEFAULT 0,
            has_product_description BOOLEAN NOT NULL,
            has_qualifying_paid_merch_desc BOOLEAN NOT NULL
        )
        """
    )
    # No physical FOREIGN KEY back to staging.raw_transactions so Phase 2 repeat ingestion stays
    # unblocked when clear_staged_transactions deletes staged rows.
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {disp_tbl} (
            cleaning_run_id VARCHAR NOT NULL,
            source_ingestion_run_id VARCHAR NOT NULL,
            source_sheet VARCHAR NOT NULL,
            excel_row BIGINT NOT NULL,
            invoice VARCHAR,
            stock_code_raw VARCHAR,
            description_raw VARCHAR,
            quantity BIGINT,
            invoice_date TIMESTAMP,
            price DECIMAL(18, 4),
            customer_id BIGINT,
            country VARCHAR,
            stock_code_canonical VARCHAR NOT NULL,
            stock_code_category VARCHAR NOT NULL CHECK (stock_code_category IN ({cat_sql})),
            is_overlap_duplicate BOOLEAN NOT NULL,
            overlap_occurrence_idx BIGINT,
            overlap_survivor_sheet VARCHAR,
            overlap_survivor_excel_row BIGINT,
            is_customer_identified BOOLEAN NOT NULL,
            line_value DECIMAL(18, 4),
            disposition_class VARCHAR CHECK (
                disposition_class IS NULL OR disposition_class IN ({disp_sql})
            ),
            is_test_record BOOLEAN,
            is_cancellation BOOLEAN,
            is_bad_debt_adjustment BOOLEAN,
            is_inventory_writeoff BOOLEAN,
            is_zero_price BOOLEAN,
            is_nominal_price BOOLEAN,
            is_operational_charge BOOLEAN,
            is_lens1_commercial BOOLEAN,
            is_lens2_qualifying_purchase BOOLEAN,
            is_revenue_included BOOLEAN,
            is_core_fact_eligible BOOLEAN,
            PRIMARY KEY (source_sheet, excel_row),
            CHECK (
                (
                    NOT is_overlap_duplicate
                    AND overlap_survivor_sheet IS NULL
                    AND overlap_survivor_excel_row IS NULL
                )
                OR (
                    is_overlap_duplicate
                    AND overlap_survivor_sheet = '{SHEET_OVERLAP_SURVIVOR}'
                    AND overlap_survivor_excel_row IS NOT NULL
                    AND overlap_occurrence_idx IS NOT NULL
                    AND overlap_occurrence_idx >= 1
                )
            )
        )
        """
    )
    for col_name in ("is_operational_charge", "is_revenue_included", "is_core_fact_eligible"):
        conn.execute(f"ALTER TABLE {disp_tbl} ADD COLUMN IF NOT EXISTS {col_name} BOOLEAN")


def _as_exact_decimal(value: object) -> Decimal | None:
    """Parse exact numeric price into Decimal without float rounding."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise CleaningInvariantError(f"Unexpected boolean price value: {value!r}")
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise CleaningInvariantError(f"Non-finite decimal price value: {value!r}")
        return value
    if isinstance(value, (int, float)):
        try:
            parsed = Decimal(str(value))
        except InvalidOperation as exc:
            raise CleaningInvariantError(f"Invalid numeric price value: {value!r}") from exc
        if not parsed.is_finite():
            raise CleaningInvariantError(f"Non-finite price value: {value!r}")
        return parsed
    if isinstance(value, str):
        try:
            parsed = Decimal(value.strip())
        except InvalidOperation as exc:
            raise CleaningInvariantError(f"Invalid string price value: {value!r}") from exc
        if not parsed.is_finite():
            raise CleaningInvariantError(f"Non-finite price value: {value!r}")
        return parsed
    raise CleaningInvariantError(f"Unsupported price type {type(value).__name__}: {value!r}")


def collect_stock_code_evidence_safe(
    rows: Iterable[Sequence[object]],
) -> dict[str, StockCodeEvidence]:
    """Collect StockCodeEvidence safely with nullable inputs and exact Decimal comparisons.

    Accepts 8-column rows ``(invoice, stock_code, description, quantity, invoice_date, price,
    customer_id, country)``.
    """
    evidence_map: dict[str, StockCodeEvidence] = {}
    zero = Decimal("0")

    for row in rows:
        inv = "" if row[0] is None else str(row[0])
        code = normalize_stock_code(row[1])
        desc = "" if row[2] is None else str(row[2]).strip()
        raw_qty = row[3]
        qty = None if raw_qty is None else int(raw_qty)  # type: ignore[arg-type]
        price = _as_exact_decimal(row[5])
        customer_id = row[6]

        ev = evidence_map.get(code)
        if ev is None:
            ev = StockCodeEvidence(code=code)
            evidence_map[code] = ev

        ev.row_count += 1
        if qty is not None:
            if qty > 0:
                ev.positive_qty_rows += 1
            elif qty < 0:
                ev.negative_qty_rows += 1

        if price is not None:
            if price > zero:
                ev.positive_price_rows += 1
            elif price == zero:
                ev.zero_price_rows += 1
            else:
                ev.negative_price_rows += 1

        if customer_id is not None:
            ev.customer_id_rows += 1

        prefix = "C" if inv.startswith("C") else ("A" if inv.startswith("A") else "digits_only")
        ev.invoice_prefixes[prefix] += 1
        if desc:
            ev.descriptions[desc] += 1

    return evidence_map


def _fetch_latest_succeeded_staging_run(
    conn: duckdb.DuckDBPyConnection,
) -> tuple[str, str, int]:
    """Identify and validate the exact ingestion run that produced staging.raw_transactions."""
    runs_tbl = qualify_table(conn, INGESTION_RUNS_TABLE)
    raw_tbl = qualify_table(conn, RAW_TRANSACTIONS_TABLE)

    try:
        raw_stats = conn.execute(
            f"""
            SELECT
                COUNT(*) AS total_rows,
                COUNT(*) FILTER (WHERE ingestion_run_id IS NULL) AS null_run_ids,
                COUNT(DISTINCT ingestion_run_id) AS distinct_run_ids,
                MAX(ingestion_run_id) AS sole_run_id,
                COUNT(*) FILTER (WHERE source_sheet = ?) AS sheet1_rows,
                COUNT(*) FILTER (WHERE source_sheet = ?) AS sheet2_rows
            FROM {raw_tbl}
            """,
            [SHEET_OVERLAP_SURVIVOR, SHEET_OVERLAP_DUPLICATE],
        ).fetchone()
    except duckdb.Error as exc:
        raise MissingStagingDataError(
            f"Staging schema/tables are unavailable for cleaning: {exc}"
        ) from exc

    assert raw_stats is not None
    total_rows, null_run_ids, distinct_run_ids, sole_run_id, sheet1_rows, sheet2_rows = (
        int(raw_stats[0]),
        int(raw_stats[1]),
        int(raw_stats[2]),
        raw_stats[3],
        int(raw_stats[4]),
        int(raw_stats[5]),
    )
    if total_rows == 0:
        raise MissingStagingDataError("staging.raw_transactions is empty.")
    if null_run_ids != 0:
        raise MissingStagingDataError(
            f"staging.raw_transactions has {null_run_ids} row(s) with NULL ingestion_run_id."
        )
    if distinct_run_ids != 1 or sole_run_id is None:
        raise MissingStagingDataError(
            "staging.raw_transactions must contain rows from exactly one ingestion_run_id; "
            f"found {distinct_run_ids}."
        )

    actual_run_id = str(sole_run_id)
    try:
        run_record = conn.execute(
            f"""
            SELECT
                source_sha256,
                status,
                rows_staged_total,
                rows_read_sheet1,
                rows_read_sheet2
            FROM {runs_tbl}
            WHERE ingestion_run_id = ?
            """,
            [actual_run_id],
        ).fetchone()
    except duckdb.Error as exc:
        raise MissingStagingDataError(
            f"Unable to read staging.ingestion_runs for {actual_run_id!r}: {exc}"
        ) from exc

    if run_record is None:
        raise MissingStagingDataError(
            f"No staging.ingestion_runs record found for staged ingestion_run_id {actual_run_id!r}."
        )

    source_sha256 = str(run_record[0])
    status = str(run_record[1])
    expected_total = int(run_record[2])
    expected_sheet1 = int(run_record[3])
    expected_sheet2 = int(run_record[4])

    if status != "succeeded":
        raise MissingStagingDataError(
            f"Staging ingestion run {actual_run_id!r} has status {status!r}, expected 'succeeded'."
        )
    if total_rows != expected_total:
        raise MissingStagingDataError(
            f"staging.raw_transactions row count mismatch for {actual_run_id!r}: "
            f"actual={total_rows}, expected={expected_total}."
        )
    if sheet1_rows != expected_sheet1 or sheet2_rows != expected_sheet2:
        raise MissingStagingDataError(
            f"staging.raw_transactions per-sheet mismatch for {actual_run_id!r}: "
            f"actual=({sheet1_rows}, {sheet2_rows}), "
            f"expected=({expected_sheet1}, {expected_sheet2})."
        )
    return actual_run_id, source_sha256, total_rows


def _record_cleaning_run_start(
    conn: duckdb.DuckDBPyConnection,
    *,
    cleaning_run_id: str,
    source_ingestion_run_id: str,
    source_sha256: str,
    started_at_utc: datetime,
    pipeline_stage: str,
) -> None:
    runs_tbl = qualify_table(conn, CLEANING_RUNS_TABLE)
    conn.execute(
        f"""
        INSERT INTO {runs_tbl} (
            cleaning_run_id,
            source_ingestion_run_id,
            source_sha256,
            started_at_utc,
            status,
            pipeline_stage
        )
        VALUES (?, ?, ?, ?, 'running', ?)
        """,
        [cleaning_run_id, source_ingestion_run_id, source_sha256, started_at_utc, pipeline_stage],
    )


def _finalize_cleaning_run(
    conn: duckdb.DuckDBPyConnection,
    *,
    cleaning_run_id: str,
    completed_at_utc: datetime,
    status: str,
    raw_rows_total: int = 0,
    overlap_pairs_matched: int = 0,
    overlap_duplicates_removed: int = 0,
    deduped_rows_total: int = 0,
    canonical_skus_total: int = 0,
    confirmed_merchandise_skus: int = 0,
    operational_skus: int = 0,
    unresolved_skus: int = 0,
    error_category: str | None = None,
    error_message: str | None = None,
) -> None:
    runs_tbl = qualify_table(conn, CLEANING_RUNS_TABLE)
    safe_err = sanitize_error_message(error_message) if error_message else None
    conn.execute(
        f"""
        UPDATE {runs_tbl}
        SET
            completed_at_utc = ?,
            status = ?,
            raw_rows_total = ?,
            overlap_pairs_matched = ?,
            overlap_duplicates_removed = ?,
            deduped_rows_total = ?,
            canonical_skus_total = ?,
            confirmed_merchandise_skus = ?,
            operational_skus = ?,
            unresolved_skus = ?,
            error_category = ?,
            error_message = ?
        WHERE cleaning_run_id = ?
        """,
        [
            completed_at_utc,
            status,
            raw_rows_total,
            overlap_pairs_matched,
            overlap_duplicates_removed,
            deduped_rows_total,
            canonical_skus_total,
            confirmed_merchandise_skus,
            operational_skus,
            unresolved_skus,
            error_category,
            safe_err,
            cleaning_run_id,
        ],
    )


def _pair_cross_sheet_overlap(
    conn: duckdb.DuckDBPyConnection,
    *,
    raw_tbl: str,
    pairs_temp_table: str = "temp_datalens_overlap_pairs",
) -> OverlapMatchSummary:
    """Pair Dec 1-9 cross-sheet overlaps using 8 columns + occurrence index."""
    conn.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE {pairs_temp_table} AS
        WITH s1_overlap AS (
            SELECT
                source_sheet,
                excel_row,
                invoice,
                stock_code,
                description,
                quantity,
                invoice_date,
                price,
                customer_id,
                country,
                ROW_NUMBER() OVER (
                    PARTITION BY
                        invoice, stock_code, description, quantity,
                        invoice_date, price, customer_id, country
                    ORDER BY excel_row
                ) AS occ_idx
            FROM {raw_tbl}
            WHERE source_sheet = ?
              AND invoice_date >= ?
              AND invoice_date < ?
        ),
        s2_overlap AS (
            SELECT
                source_sheet,
                excel_row,
                invoice,
                stock_code,
                description,
                quantity,
                invoice_date,
                price,
                customer_id,
                country,
                ROW_NUMBER() OVER (
                    PARTITION BY
                        invoice, stock_code, description, quantity,
                        invoice_date, price, customer_id, country
                    ORDER BY excel_row
                ) AS occ_idx
            FROM {raw_tbl}
            WHERE source_sheet = ?
              AND invoice_date >= ?
              AND invoice_date < ?
        )
        SELECT
            s1.source_sheet AS survivor_sheet,
            s1.excel_row AS survivor_excel_row,
            s2.source_sheet AS duplicate_sheet,
            s2.excel_row AS duplicate_excel_row,
            COALESCE(s2.occ_idx, s1.occ_idx) AS occ_idx
        FROM s1_overlap AS s1
        FULL OUTER JOIN s2_overlap AS s2
          ON  s1.invoice      IS NOT DISTINCT FROM s2.invoice
          AND s1.stock_code   IS NOT DISTINCT FROM s2.stock_code
          AND s1.description  IS NOT DISTINCT FROM s2.description
          AND s1.quantity     IS NOT DISTINCT FROM s2.quantity
          AND s1.invoice_date IS NOT DISTINCT FROM s2.invoice_date
          AND s1.price        IS NOT DISTINCT FROM s2.price
          AND s1.customer_id  IS NOT DISTINCT FROM s2.customer_id
          AND s1.country      IS NOT DISTINCT FROM s2.country
          AND s1.occ_idx      = s2.occ_idx
        """,
        [
            SHEET_OVERLAP_SURVIVOR,
            OVERLAP_START,
            OVERLAP_END,
            SHEET_OVERLAP_DUPLICATE,
            OVERLAP_START,
            OVERLAP_END,
        ],
    )

    stats = conn.execute(
        f"""
        SELECT
            COUNT(*) FILTER (WHERE survivor_excel_row IS NOT NULL) AS s1_rows,
            COUNT(*) FILTER (WHERE duplicate_excel_row IS NOT NULL) AS s2_rows,
            COUNT(*) FILTER (
                WHERE survivor_excel_row IS NOT NULL AND duplicate_excel_row IS NOT NULL
            ) AS matched_pairs,
            COUNT(*) FILTER (
                WHERE survivor_excel_row IS NULL OR duplicate_excel_row IS NULL
            ) AS unmatched_rows,
            COUNT(*) FILTER (
                WHERE survivor_excel_row IS NOT NULL
                  AND duplicate_excel_row IS NOT NULL
                  AND occ_idx > 1
            ) AS repeated_occ_pairs,
            COUNT(DISTINCT survivor_excel_row) AS distinct_s1,
            COUNT(DISTINCT duplicate_excel_row) AS distinct_s2
        FROM {pairs_temp_table}
        """
    ).fetchone()
    assert stats is not None
    s1_rows, s2_rows, matched, unmatched, repeated_occ, distinct_s1, distinct_s2 = (
        int(v) for v in stats
    )

    if unmatched != 0 or s1_rows != s2_rows or matched != s1_rows:
        raise OverlapMismatchError(
            "Cross-sheet overlap window mismatch (fail-closed): "
            f"sheet1={s1_rows}, sheet2={s2_rows}, matched={matched}, unmatched={unmatched}."
        )
    if distinct_s1 != matched or distinct_s2 != matched:
        raise OverlapMismatchError(
            "Non-1:1 overlap pairing cardinality detected (possible fan-out): "
            f"matched={matched}, distinct_s1={distinct_s1}, distinct_s2={distinct_s2}."
        )

    return OverlapMatchSummary(
        sheet1_overlap_rows=s1_rows,
        sheet2_overlap_rows=s2_rows,
        matched_pairs=matched,
        unmatched_rows=unmatched,
        repeated_occurrence_pairs=repeated_occ,
    )


def _build_and_store_taxonomy(
    conn: duckdb.DuckDBPyConnection,
    *,
    cleaning_run_id: str,
    raw_tbl: str,
    pairs_temp_table: str,
    tax_tbl: str,
    raw_map_temp_table: str = "temp_datalens_raw_to_canonical_sku",
) -> TaxonomyBuildResult:
    """Aggregate exact DuckDB evidence per raw StockCode, classify via audit.py, and persist."""
    grouped_rows = conn.execute(
        f"""
        WITH flagged AS (
            SELECT
                r.stock_code,
                r.description,
                r.invoice,
                r.quantity,
                r.price,
                r.customer_id,
                (p.duplicate_excel_row IS NOT NULL) AS is_overlap_dup
            FROM {raw_tbl} AS r
            LEFT JOIN {pairs_temp_table} AS p
              ON r.source_sheet = p.duplicate_sheet
             AND r.excel_row    = p.duplicate_excel_row
        )
        SELECT
            stock_code,
            description,
            CASE
                WHEN invoice IS NOT NULL AND STARTS_WITH(invoice, 'C') THEN 'C'
                WHEN invoice IS NOT NULL AND STARTS_WITH(invoice, 'A') THEN 'A'
                ELSE 'digits_only'
            END AS invoice_prefix,
            COUNT(*) AS raw_cnt,
            COUNT(*) FILTER (WHERE NOT is_overlap_dup) AS dedup_cnt,
            COUNT(*) FILTER (WHERE quantity > 0) AS qty_pos,
            COUNT(*) FILTER (WHERE quantity < 0) AS qty_neg,
            COUNT(*) FILTER (WHERE quantity = 0) AS qty_zero,
            COUNT(*) FILTER (WHERE price > 0) AS price_pos,
            COUNT(*) FILTER (WHERE price = 0) AS price_zero,
            COUNT(*) FILTER (WHERE price < 0) AS price_neg,
            COUNT(*) FILTER (WHERE customer_id IS NOT NULL) AS cust_present,
            COUNT(*) FILTER (
                WHERE NOT is_overlap_dup
                  AND quantity > 0
                  AND price > 0
                  AND invoice IS NOT NULL
                  AND NOT STARTS_WITH(invoice, 'C')
                  AND NOT STARTS_WITH(invoice, 'A')
                  AND description IS NOT NULL
                  AND TRIM(description) <> ''
            ) AS qual_paid_non_ca_desc_cnt
        FROM flagged
        GROUP BY 1, 2, 3
        """
    ).fetchall()

    raw_evidence: dict[str, StockCodeEvidence] = {}
    dedup_descriptions_by_canon: dict[str, Counter[str]] = {}
    raw_variants_by_canon: dict[str, set[str | None]] = {}
    raw_to_canon: dict[str | None, str] = {}
    dedup_counts_by_canon: Counter[str] = Counter()
    zero_qty_by_canon: Counter[str] = Counter()
    qual_desc_by_canon: Counter[str] = Counter()

    for (
        raw_sc,
        raw_desc,
        inv_prefix,
        raw_cnt,
        dedup_cnt,
        qty_pos,
        qty_neg,
        qty_zero,
        price_pos,
        price_zero,
        price_neg,
        cust_present,
        qual_paid_cnt,
    ) in grouped_rows:
        raw_key = None if raw_sc is None else str(raw_sc)
        canon = normalize_stock_code(raw_key)
        raw_to_canon[raw_key] = canon
        raw_variants_by_canon.setdefault(canon, set()).add(raw_key)

        trimmed_desc = "" if raw_desc is None else str(raw_desc).strip()

        ev_raw = raw_evidence.setdefault(canon, StockCodeEvidence(code=canon))
        ev_raw.row_count += int(raw_cnt)
        ev_raw.positive_qty_rows += int(qty_pos)
        ev_raw.negative_qty_rows += int(qty_neg)
        ev_raw.positive_price_rows += int(price_pos)
        ev_raw.zero_price_rows += int(price_zero)
        ev_raw.negative_price_rows += int(price_neg)
        ev_raw.customer_id_rows += int(cust_present)
        ev_raw.invoice_prefixes[str(inv_prefix)] += int(raw_cnt)
        if trimmed_desc:
            ev_raw.descriptions[trimmed_desc] += int(raw_cnt)
            if int(dedup_cnt) > 0:
                dedup_descriptions_by_canon.setdefault(canon, Counter())[trimmed_desc] += int(
                    dedup_cnt
                )

        dedup_counts_by_canon[canon] += int(dedup_cnt)
        zero_qty_by_canon[canon] += int(qty_zero)
        qual_desc_by_canon[canon] += int(qual_paid_cnt)

    # Compute exact DECIMAL(18,4) positive-price counts over overlap-deduped rows for parity check.
    dedup_price_rows = conn.execute(
        f"""
        SELECT r.stock_code, COUNT(*) AS pos_price_dedup
        FROM {raw_tbl} AS r
        LEFT JOIN {pairs_temp_table} AS p
          ON r.source_sheet = p.duplicate_sheet
         AND r.excel_row    = p.duplicate_excel_row
        WHERE p.duplicate_excel_row IS NULL
          AND r.price > 0
        GROUP BY 1
        """
    ).fetchall()
    dedup_pos_price_by_canon: Counter[str] = Counter()
    for raw_sc, cnt in dedup_price_rows:
        dedup_pos_price_by_canon[normalize_stock_code(raw_sc)] += int(cnt)

    records: list[dict[str, object]] = []
    category_counts: dict[StockCodeCategory, int] = {cat: 0 for cat in ALL_CATEGORIES}
    canon_to_category: dict[str, StockCodeCategory] = {}

    for canon, ev_raw in sorted(raw_evidence.items()):
        cat_raw = classify_from_evidence(ev_raw)
        ev_ded_check = StockCodeEvidence(
            code=canon,
            row_count=int(dedup_counts_by_canon[canon]),
            positive_price_rows=int(dedup_pos_price_by_canon[canon]),
            descriptions=dedup_descriptions_by_canon.get(canon, Counter()),
        )
        cat_ded = classify_from_evidence(ev_ded_check)
        if cat_raw != cat_ded:
            raise CleaningInvariantError(
                f"StockCode {canon!r} classification differs between raw ({cat_raw}) and "
                f"overlap-deduped ({cat_ded}) populations."
            )

        canon_to_category[canon] = cat_raw
        category_counts[cat_raw] += 1
        has_qual_paid_merch = cat_raw == "confirmed_merchandise" and qual_desc_by_canon[canon] > 0
        records.append(
            {
                "cleaning_run_id": cleaning_run_id,
                "stock_code_canonical": canon,
                "stock_code_category": cat_raw,
                "raw_code_variants": len(raw_variants_by_canon[canon]),
                "raw_row_count": ev_raw.row_count,
                "deduped_row_count": int(dedup_counts_by_canon[canon]),
                "positive_qty_rows": ev_raw.positive_qty_rows,
                "negative_qty_rows": ev_raw.negative_qty_rows,
                "zero_qty_rows": int(zero_qty_by_canon[canon]),
                "positive_price_rows": ev_raw.positive_price_rows,
                "zero_price_rows": ev_raw.zero_price_rows,
                "negative_price_rows": ev_raw.negative_price_rows,
                "customer_id_rows": ev_raw.customer_id_rows,
                "has_product_description": ev_raw.has_product_description,
                "has_qualifying_paid_merch_desc": has_qual_paid_merch,
            }
        )

    conn.execute(f"DELETE FROM {tax_tbl}")
    if records:
        tax_df = pd.DataFrame(records)
        view_name = "temp_datalens_tax_view"
        conn.register(view_name, tax_df)
        try:
            conn.execute(
                f"""
                INSERT INTO {tax_tbl} (
                    cleaning_run_id, stock_code_canonical, stock_code_category,
                    raw_code_variants, raw_row_count, deduped_row_count,
                    positive_qty_rows, negative_qty_rows, zero_qty_rows,
                    positive_price_rows, zero_price_rows, negative_price_rows,
                    customer_id_rows, has_product_description, has_qualifying_paid_merch_desc
                )
                SELECT
                    CAST(cleaning_run_id AS VARCHAR),
                    CAST(stock_code_canonical AS VARCHAR),
                    CAST(stock_code_category AS VARCHAR),
                    CAST(raw_code_variants AS BIGINT),
                    CAST(raw_row_count AS BIGINT),
                    CAST(deduped_row_count AS BIGINT),
                    CAST(positive_qty_rows AS BIGINT),
                    CAST(negative_qty_rows AS BIGINT),
                    CAST(zero_qty_rows AS BIGINT),
                    CAST(positive_price_rows AS BIGINT),
                    CAST(zero_price_rows AS BIGINT),
                    CAST(negative_price_rows AS BIGINT),
                    CAST(customer_id_rows AS BIGINT),
                    CAST(has_product_description AS BOOLEAN),
                    CAST(has_qualifying_paid_merch_desc AS BOOLEAN)
                FROM {view_name}
                """
            )
        finally:
            try:
                conn.unregister(view_name)
            except duckdb.Error:
                pass

    raw_map_df = pd.DataFrame(
        [
            {
                "stock_code_raw": raw_k,
                "stock_code_canonical": canon,
                "stock_code_category": canon_to_category[canon],
            }
            for raw_k, canon in raw_to_canon.items()
        ]
    )
    map_view = "temp_datalens_raw_map_view"
    conn.register(map_view, raw_map_df)
    try:
        conn.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE {raw_map_temp_table} AS
            SELECT
                CAST(stock_code_raw AS VARCHAR) AS stock_code_raw,
                CAST(stock_code_canonical AS VARCHAR) AS stock_code_canonical,
                CAST(stock_code_category AS VARCHAR) AS stock_code_category
            FROM {map_view}
            """
        )
    finally:
        try:
            conn.unregister(map_view)
        except duckdb.Error:
            pass

    merch_skus = category_counts["confirmed_merchandise"]
    oper_skus = sum(category_counts[c] for c in OPERATIONAL_CATEGORIES)
    unres_skus = category_counts["unresolved_ambiguous"]

    return TaxonomyBuildResult(
        canonical_skus_total=len(raw_evidence),
        confirmed_merchandise_skus=merch_skus,
        operational_skus=oper_skus,
        unresolved_skus=unres_skus,
        category_counts=category_counts,
    )


def _populate_foundation_row_dispositions(
    conn: duckdb.DuckDBPyConnection,
    *,
    cleaning_run_id: str,
    raw_tbl: str,
    disp_tbl: str,
    pairs_temp_table: str,
    raw_map_temp_table: str,
) -> tuple[int, int]:
    """Insert 1:1 staging rows with overlap pairing, SKU taxonomy, and null-customer flags."""
    conn.execute(f"DELETE FROM {disp_tbl}")
    conn.execute(
        f"""
        INSERT INTO {disp_tbl} (
            cleaning_run_id,
            source_ingestion_run_id,
            source_sheet,
            excel_row,
            invoice,
            stock_code_raw,
            description_raw,
            quantity,
            invoice_date,
            price,
            customer_id,
            country,
            stock_code_canonical,
            stock_code_category,
            is_overlap_duplicate,
            overlap_occurrence_idx,
            overlap_survivor_sheet,
            overlap_survivor_excel_row,
            is_customer_identified,
            line_value,
            disposition_class
        )
        SELECT
            ? AS cleaning_run_id,
            r.ingestion_run_id AS source_ingestion_run_id,
            r.source_sheet,
            r.excel_row,
            r.invoice,
            r.stock_code AS stock_code_raw,
            r.description AS description_raw,
            r.quantity,
            r.invoice_date,
            r.price,
            r.customer_id,
            r.country,
            m.stock_code_canonical,
            m.stock_code_category,
            (dup_p.duplicate_excel_row IS NOT NULL) AS is_overlap_duplicate,
            COALESCE(dup_p.occ_idx, surv_p.occ_idx) AS overlap_occurrence_idx,
            dup_p.survivor_sheet AS overlap_survivor_sheet,
            dup_p.survivor_excel_row AS overlap_survivor_excel_row,
            (r.customer_id IS NOT NULL) AS is_customer_identified,
            CAST(r.quantity * r.price AS DECIMAL(18, 4)) AS line_value,
            CASE
                WHEN dup_p.duplicate_excel_row IS NOT NULL THEN 'cross_sheet_overlap_duplicate'
                ELSE NULL
            END AS disposition_class
        FROM {raw_tbl} AS r
        INNER JOIN {raw_map_temp_table} AS m
           ON r.stock_code IS NOT DISTINCT FROM m.stock_code_raw
        LEFT JOIN {pairs_temp_table} AS dup_p
          ON r.source_sheet = dup_p.duplicate_sheet
         AND r.excel_row    = dup_p.duplicate_excel_row
        LEFT JOIN (
            SELECT DISTINCT survivor_sheet, survivor_excel_row, occ_idx
            FROM {pairs_temp_table}
        ) AS surv_p
          ON r.source_sheet = surv_p.survivor_sheet
         AND r.excel_row    = surv_p.survivor_excel_row
        """,
        [cleaning_run_id],
    )

    counts = conn.execute(
        f"""
        SELECT
            COUNT(*) AS total_rows,
            COUNT(*) FILTER (WHERE is_overlap_duplicate) AS overlap_rows,
            COUNT(*) FILTER (WHERE NOT is_overlap_duplicate) AS deduped_rows
        FROM {disp_tbl}
        """
    ).fetchone()
    assert counts is not None
    total_rows, overlap_rows, deduped_rows = int(counts[0]), int(counts[1]), int(counts[2])
    if overlap_rows + deduped_rows != total_rows:
        raise CleaningInvariantError(
            f"Disposition row partition mismatch: total={total_rows}, "
            f"overlap={overlap_rows}, deduped={deduped_rows}."
        )
    return total_rows, deduped_rows


def _sample_offending_rows(
    conn: duckdb.DuckDBPyConnection,
    disp_tbl: str,
    predicate_sql: str,
    *,
    limit: int = 3,
) -> str:
    rows = conn.execute(
        f"""
        SELECT source_sheet, excel_row, invoice, stock_code_canonical, quantity, price
        FROM {disp_tbl}
        WHERE {predicate_sql}
        ORDER BY source_sheet, excel_row
        LIMIT ?
        """,
        [limit],
    ).fetchall()
    return "; ".join(
        f"({r[0]}, row={r[1]}, invoice={r[2]!r}, sku={r[3]!r}, qty={r[4]}, price={r[5]})"
        for r in rows
    )


def _validate_row_anomalies(conn: duckdb.DuckDBPyConnection, *, disp_tbl: str) -> None:
    """Fail closed on invalid combinations, unpriced-override anomalies, or mixed invoices."""
    row_checks: tuple[tuple[str, str], ...] = (
        (
            "missing_required_fields",
            "invoice IS NULL OR TRIM(invoice) = '' "
            "OR stock_code_raw IS NULL OR TRIM(stock_code_raw) = '' "
            "OR quantity IS NULL OR invoice_date IS NULL OR price IS NULL "
            "OR country IS NULL OR TRIM(country) = ''",
        ),
        ("zero_quantity", "quantity = 0"),
        ("non_adjustment_negative_price", "NOT STARTS_WITH(invoice, 'A') AND price < 0"),
        ("invalid_adjustment_A_row", "STARTS_WITH(invoice, 'A') AND (quantity <= 0 OR price = 0)"),
        ("non_positive_price_cancellation_C", "STARTS_WITH(invoice, 'C') AND price <= 0"),
        (
            "non_ca_negative_quantity_outside_writeoff_exception",
            "NOT STARTS_WITH(invoice, 'C') AND NOT STARTS_WITH(invoice, 'A') "
            "AND quantity < 0 AND (price != 0 OR customer_id IS NOT NULL)",
        ),
        (
            "unresolved_stock_code_positive_price",
            "stock_code_category = 'unresolved_ambiguous' AND price > 0",
        ),
    )

    for anomaly_name, predicate_sql in row_checks:
        cnt_row = conn.execute(f"SELECT COUNT(*) FROM {disp_tbl} WHERE {predicate_sql}").fetchone()
        assert cnt_row is not None
        cnt = int(cnt_row[0])
        if cnt > 0:
            samples = _sample_offending_rows(conn, disp_tbl, predicate_sql)
            raise CleaningInvariantError(
                f"Fail-closed row anomaly detected ({anomaly_name}): "
                f"{cnt} offending row(s): {samples}."
            )

    mixed_customer_rows = conn.execute(
        f"""
        SELECT
            invoice,
            COUNT(DISTINCT customer_id) AS distinct_customers,
            COUNT(*) FILTER (WHERE customer_id IS NULL) AS null_cust_rows
        FROM {disp_tbl}
        GROUP BY invoice
        HAVING COUNT(DISTINCT customer_id) > 1
            OR (
                COUNT(*) FILTER (WHERE customer_id IS NOT NULL) > 0
                AND COUNT(*) FILTER (WHERE customer_id IS NULL) > 0
            )
        ORDER BY invoice
        LIMIT 3
        """
    ).fetchall()
    if mixed_customer_rows:
        sample_txt = "; ".join(
            f"(invoice={r[0]!r}, distinct_customers={r[1]}, null_customer_rows={r[2]})"
            for r in mixed_customer_rows
        )
        raise CleaningInvariantError(
            f"Fail-closed mixed-customer invoice detected (sample up to 3): {sample_txt}."
        )

    mixed_country_rows = conn.execute(
        f"""
        SELECT invoice, COUNT(DISTINCT country) AS distinct_countries
        FROM {disp_tbl}
        GROUP BY invoice
        HAVING COUNT(DISTINCT country) > 1
        ORDER BY invoice
        LIMIT 3
        """
    ).fetchall()
    if mixed_country_rows:
        sample_txt = "; ".join(
            f"(invoice={r[0]!r}, distinct_countries={r[1]})" for r in mixed_country_rows
        )
        raise CleaningInvariantError(
            f"Fail-closed mixed-country invoice detected (sample up to 3): {sample_txt}."
        )


def _apply_row_dispositions_and_flags(conn: duckdb.DuckDBPyConnection, *, disp_tbl: str) -> None:
    """Assign 13 mutually exclusive dispositions (spec Section 4.1) and analytical flags."""
    conn.execute(
        f"""
        UPDATE {disp_tbl}
        SET disposition_class = CASE
            WHEN is_overlap_duplicate THEN 'cross_sheet_overlap_duplicate'
            WHEN stock_code_category = 'test_records' THEN 'test_record'
            WHEN STARTS_WITH(invoice, 'A') THEN 'bad_debt_adjustment_A'
            WHEN STARTS_WITH(invoice, 'C') AND quantity > 0
                THEN 'cancellation_C_positive_exception'
            WHEN STARTS_WITH(invoice, 'C') AND quantity < 0
                 AND stock_code_category = 'confirmed_merchandise'
                THEN 'cancellation_C_merchandise'
            WHEN STARTS_WITH(invoice, 'C') AND quantity < 0
                THEN 'cancellation_C_operational_other'
            WHEN quantity < 0 AND price = 0 AND customer_id IS NULL
                THEN 'inventory_writeoff_neg_qty_price0'
            WHEN quantity > 0 AND price = 0 AND customer_id IS NOT NULL
                THEN 'zero_price_pos_qty_identified'
            WHEN quantity > 0 AND price = 0 AND customer_id IS NULL
                THEN 'zero_price_pos_qty_unidentified'
            WHEN stock_code_category = 'confirmed_merchandise'
                 AND quantity > 0 AND price > 0 AND customer_id IS NOT NULL
                THEN 'valid_paid_merchandise_identified'
            WHEN stock_code_category = 'confirmed_merchandise'
                 AND quantity > 0 AND price > 0 AND customer_id IS NULL
                THEN 'valid_paid_merchandise_unidentified'
            WHEN stock_code_category NOT IN (
                    'confirmed_merchandise', 'test_records', 'unresolved_ambiguous'
                 )
                 AND quantity > 0 AND price > 0 AND customer_id IS NOT NULL
                THEN 'valid_paid_operational_identified'
            WHEN stock_code_category NOT IN (
                    'confirmed_merchandise', 'test_records', 'unresolved_ambiguous'
                 )
                 AND quantity > 0 AND price > 0 AND customer_id IS NULL
                THEN 'valid_paid_operational_unidentified'
            ELSE NULL
        END
        """
    )

    conn.execute(
        f"""
        UPDATE {disp_tbl}
        SET
            is_core_fact_eligible = (NOT is_overlap_duplicate),
            is_test_record = (disposition_class = 'test_record'),
            is_cancellation = (
                disposition_class IN (
                    'cancellation_C_positive_exception',
                    'cancellation_C_merchandise',
                    'cancellation_C_operational_other'
                )
            ),
            is_bad_debt_adjustment = (disposition_class = 'bad_debt_adjustment_A'),
            is_inventory_writeoff = (disposition_class = 'inventory_writeoff_neg_qty_price0'),
            is_zero_price = (NOT is_overlap_duplicate AND price = 0),
            is_nominal_price = (
                disposition_class IN (
                    'valid_paid_merchandise_identified',
                    'valid_paid_merchandise_unidentified'
                )
                AND stock_code_canonical = 'PADS'
                AND price > 0
                AND price <= CAST(? AS DECIMAL(18, 4))
            ),
            is_operational_charge = (
                disposition_class IN (
                    'valid_paid_operational_identified',
                    'valid_paid_operational_unidentified'
                )
            ),
            is_lens1_commercial = (
                disposition_class IN (
                    'valid_paid_merchandise_identified',
                    'valid_paid_merchandise_unidentified'
                )
            ),
            is_lens2_qualifying_purchase = (
                disposition_class = 'valid_paid_merchandise_identified'
            ),
            is_revenue_included = (
                disposition_class IN (
                    'valid_paid_merchandise_identified',
                    'valid_paid_merchandise_unidentified'
                )
            )
        """,
        [str(NOMINAL_PRICE_THRESHOLD)],
    )


def _validate_disposition_invariants(
    conn: duckdb.DuckDBPyConnection,
    *,
    disp_tbl: str,
    expected_total: int,
    expected_overlap: int,
    expected_deduped: int,
) -> _DispositionSummary:
    """Assert 100% disposition conservation, mutual exclusion, and analytical flag invariants."""
    audit_row = conn.execute(
        f"""
        SELECT
            COUNT(*) FILTER (WHERE disposition_class IS NULL) AS unclassified_rows,
            COUNT(*) FILTER (
                WHERE is_core_fact_eligible IS NULL
                   OR is_test_record IS NULL
                   OR is_cancellation IS NULL
                   OR is_bad_debt_adjustment IS NULL
                   OR is_inventory_writeoff IS NULL
                   OR is_zero_price IS NULL
                   OR is_nominal_price IS NULL
                   OR is_operational_charge IS NULL
                   OR is_lens1_commercial IS NULL
                   OR is_lens2_qualifying_purchase IS NULL
                   OR is_revenue_included IS NULL
            ) AS null_flag_rows,
            COUNT(*) FILTER (
                WHERE is_overlap_duplicate AND (
                    disposition_class != 'cross_sheet_overlap_duplicate'
                    OR is_core_fact_eligible
                    OR is_test_record
                    OR is_cancellation
                    OR is_bad_debt_adjustment
                    OR is_inventory_writeoff
                    OR is_zero_price
                    OR is_nominal_price
                    OR is_operational_charge
                    OR is_lens1_commercial
                    OR is_lens2_qualifying_purchase
                    OR is_revenue_included
                )
            ) AS bad_overlap_flag_rows,
            COUNT(*) FILTER (
                WHERE NOT is_overlap_duplicate AND (
                    disposition_class = 'cross_sheet_overlap_duplicate'
                    OR NOT is_core_fact_eligible
                )
            ) AS bad_dedup_flag_rows,
            COUNT(*) FILTER (
                WHERE is_lens2_qualifying_purchase AND NOT (
                    is_lens1_commercial
                    AND is_revenue_included
                    AND is_customer_identified
                    AND NOT is_test_record
                    AND NOT is_cancellation
                    AND NOT is_zero_price
                )
            ) AS bad_lens2_flag_rows,
            COUNT(*) FILTER (
                WHERE is_revenue_included != is_lens1_commercial
            ) AS revenue_lens1_mismatch_rows,
            COUNT(*) FILTER (
                WHERE is_operational_charge AND (
                    is_lens1_commercial OR is_lens2_qualifying_purchase OR is_revenue_included
                )
            ) AS bad_operational_flag_rows,
            COUNT(*) FILTER (WHERE is_lens1_commercial) AS lens1_rows,
            COUNT(*) FILTER (WHERE is_lens2_qualifying_purchase) AS lens2_rows,
            COUNT(*) FILTER (WHERE is_revenue_included) AS rev_rows,
            COUNT(*) FILTER (WHERE is_operational_charge) AS oper_rows,
            COUNT(*) FILTER (WHERE is_nominal_price) AS nominal_rows,
            COUNT(*) FILTER (
                WHERE NOT is_overlap_duplicate AND NOT is_customer_identified
            ) AS dedup_unident_rows
        FROM {disp_tbl}
        """
    ).fetchone()
    assert audit_row is not None
    (
        unclassified_rows,
        null_flag_rows,
        bad_overlap_flag_rows,
        bad_dedup_flag_rows,
        bad_lens2_flag_rows,
        revenue_lens1_mismatch_rows,
        bad_operational_flag_rows,
        lens1_rows,
        lens2_rows,
        rev_rows,
        oper_rows,
        nominal_rows,
        dedup_unident_rows,
    ) = (int(v) for v in audit_row)

    if unclassified_rows > 0:
        samples = _sample_offending_rows(conn, disp_tbl, "disposition_class IS NULL")
        raise CleaningInvariantError(
            f"Unclassified rows detected ({unclassified_rows}): {samples}."
        )
    flag_failures: list[str] = []
    for name, val in (
        ("null_flag_rows", null_flag_rows),
        ("bad_overlap_flag_rows", bad_overlap_flag_rows),
        ("bad_dedup_flag_rows", bad_dedup_flag_rows),
        ("bad_lens2_flag_rows", bad_lens2_flag_rows),
        ("revenue_lens1_mismatch_rows", revenue_lens1_mismatch_rows),
        ("bad_operational_flag_rows", bad_operational_flag_rows),
    ):
        if val != 0:
            flag_failures.append(f"{name}={val}")
    if flag_failures:
        raise CleaningInvariantError(
            "Analytical flag invariant violation(s): " + ", ".join(flag_failures)
        )

    grouped = conn.execute(
        f"""
        SELECT disposition_class, COUNT(*) AS cnt
        FROM {disp_tbl}
        GROUP BY disposition_class
        """
    ).fetchall()
    disposition_counts: dict[str, int] = {bucket: 0 for bucket in DISPOSITION_CLASSES}
    for bucket, cnt in grouped:
        bucket_name = str(bucket)
        if bucket_name not in disposition_counts:
            raise CleaningInvariantError(f"Unexpected disposition_class value: {bucket_name!r}")
        disposition_counts[bucket_name] = int(cnt)

    overlap_cnt = disposition_counts["cross_sheet_overlap_duplicate"]
    non_overlap_sum = sum(
        cnt for name, cnt in disposition_counts.items() if name != "cross_sheet_overlap_duplicate"
    )
    total_cnt = overlap_cnt + non_overlap_sum
    if (
        overlap_cnt != expected_overlap
        or non_overlap_sum != expected_deduped
        or total_cnt != expected_total
    ):
        raise CleaningInvariantError(
            f"Disposition sum conservation failed: overlap={overlap_cnt} (exp {expected_overlap}), "
            f"deduped={non_overlap_sum} (exp {expected_deduped}), "
            f"total={total_cnt} (exp {expected_total})."
        )

    return _DispositionSummary(
        disposition_counts=disposition_counts,
        lens1_commercial_rows=lens1_rows,
        lens2_qualifying_purchase_rows=lens2_rows,
        revenue_included_rows=rev_rows,
        operational_charge_rows=oper_rows,
        nominal_price_rows=nominal_rows,
        deduped_unidentified_rows=dedup_unident_rows,
    )


def _validate_production_expectations(
    *,
    raw_rows: int,
    overlap: OverlapMatchSummary,
    deduped_rows: int,
    taxonomy: TaxonomyBuildResult,
) -> None:
    """Enforce exact production dataset invariants documented in Phase 3 Task 3.1."""
    checks: list[tuple[str, int, int]] = [
        ("raw_rows_total", raw_rows, EXPECTED_PRODUCTION_RAW_ROWS),
        ("overlap_pairs_matched", overlap.matched_pairs, EXPECTED_PRODUCTION_OVERLAP_PAIRS),
        ("deduped_rows_total", deduped_rows, EXPECTED_PRODUCTION_DEDUPED_ROWS),
        ("canonical_skus_total", taxonomy.canonical_skus_total, EXPECTED_PRODUCTION_CANONICAL_SKUS),
        (
            "confirmed_merchandise_skus",
            taxonomy.confirmed_merchandise_skus,
            EXPECTED_PRODUCTION_MERCHANDISE_SKUS,
        ),
        ("operational_skus", taxonomy.operational_skus, EXPECTED_PRODUCTION_OPERATIONAL_SKUS),
        ("unresolved_skus", taxonomy.unresolved_skus, EXPECTED_PRODUCTION_UNRESOLVED_SKUS),
    ]
    failures = [f"{name}: expected {exp:,}, got {act:,}" for name, act, exp in checks if act != exp]
    if failures:
        raise CleaningInvariantError(
            "Production expectation invariant check failed: " + "; ".join(failures)
        )


def _validate_production_disposition_expectations(summary: _DispositionSummary) -> None:
    """Enforce exact 13-bucket and dual-lens production counts from specification Section 4.1."""
    checks: list[tuple[str, int, int]] = [
        (f"disposition[{name}]", summary.disposition_counts[name], expected)
        for name, expected in EXPECTED_PRODUCTION_DISPOSITION_COUNTS.items()
    ]
    checks.extend(
        [
            (
                "lens1_commercial_rows",
                summary.lens1_commercial_rows,
                EXPECTED_PRODUCTION_LENS1_COMMERCIAL_ROWS,
            ),
            (
                "lens2_qualifying_purchase_rows",
                summary.lens2_qualifying_purchase_rows,
                EXPECTED_PRODUCTION_LENS2_QUALIFYING_ROWS,
            ),
            (
                "nominal_price_rows",
                summary.nominal_price_rows,
                EXPECTED_PRODUCTION_NOMINAL_PRICE_ROWS,
            ),
            (
                "deduped_unidentified_rows",
                summary.deduped_unidentified_rows,
                EXPECTED_PRODUCTION_DEDUPED_UNIDENTIFIED_ROWS,
            ),
        ]
    )
    failures = [f"{name}: expected {exp:,}, got {act:,}" for name, act, exp in checks if act != exp]
    if failures:
        raise CleaningInvariantError(
            "Production disposition expectation check failed: " + "; ".join(failures)
        )


def _execute_cleaning_transaction(
    conn: duckdb.DuckDBPyConnection,
    *,
    pipeline_stage: str,
    run_prefix: str,
    apply_dispositions: bool,
    expect_production_counts: bool,
    _test_hook_after_insert: object | None = None,
) -> tuple[CleaningFoundationResult, _DispositionSummary | None]:
    """Execute transactional Batch 1 foundation and optional Batch 2 classification."""
    initialize_cleaning_schema(conn)
    started_at = datetime.now(tz=UTC).replace(microsecond=0)
    cleaning_run_id = f"{run_prefix}_{started_at.strftime('%Y%m%dT%H%M%SZ')}_{uuid4().hex[:8]}"
    started_naive = started_at.replace(tzinfo=None)

    source_run_id, source_sha256, staging_rows = _fetch_latest_succeeded_staging_run(conn)
    _record_cleaning_run_start(
        conn,
        cleaning_run_id=cleaning_run_id,
        source_ingestion_run_id=source_run_id,
        source_sha256=source_sha256,
        started_at_utc=started_naive,
        pipeline_stage=pipeline_stage,
    )

    raw_tbl = qualify_table(conn, RAW_TRANSACTIONS_TABLE)
    tax_tbl = qualify_table(conn, STOCK_CODE_TAXONOMY_TABLE)
    disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)
    pairs_temp = "temp_datalens_overlap_pairs"
    raw_map_temp = "temp_datalens_raw_to_canonical_sku"

    in_tx = False
    disposition_summary: _DispositionSummary | None = None
    try:
        conn.begin()
        in_tx = True

        overlap = _pair_cross_sheet_overlap(conn, raw_tbl=raw_tbl, pairs_temp_table=pairs_temp)
        taxonomy = _build_and_store_taxonomy(
            conn,
            cleaning_run_id=cleaning_run_id,
            raw_tbl=raw_tbl,
            pairs_temp_table=pairs_temp,
            tax_tbl=tax_tbl,
            raw_map_temp_table=raw_map_temp,
        )
        total_rows, deduped_rows = _populate_foundation_row_dispositions(
            conn,
            cleaning_run_id=cleaning_run_id,
            raw_tbl=raw_tbl,
            disp_tbl=disp_tbl,
            pairs_temp_table=pairs_temp,
            raw_map_temp_table=raw_map_temp,
        )
        if total_rows != staging_rows:
            raise CleaningInvariantError(
                f"1:1 conservation failed: staging={staging_rows}, dispositions={total_rows}."
            )
        if total_rows - overlap.matched_pairs != deduped_rows:
            raise CleaningInvariantError(
                f"Deduplicated conservation failed: {total_rows} - {overlap.matched_pairs} "
                f"!= {deduped_rows}."
            )

        if apply_dispositions:
            _validate_row_anomalies(conn, disp_tbl=disp_tbl)
            _apply_row_dispositions_and_flags(conn, disp_tbl=disp_tbl)
            disposition_summary = _validate_disposition_invariants(
                conn,
                disp_tbl=disp_tbl,
                expected_total=total_rows,
                expected_overlap=overlap.matched_pairs,
                expected_deduped=deduped_rows,
            )

        if expect_production_counts:
            _validate_production_expectations(
                raw_rows=total_rows,
                overlap=overlap,
                deduped_rows=deduped_rows,
                taxonomy=taxonomy,
            )
            if disposition_summary is not None:
                _validate_production_disposition_expectations(disposition_summary)

        if callable(_test_hook_after_insert):
            _test_hook_after_insert(conn)

        for temp_tbl in (raw_map_temp, pairs_temp):
            conn.execute(f"DROP TABLE IF EXISTS {temp_tbl}")

        completed_naive = datetime.now(tz=UTC).replace(microsecond=0, tzinfo=None)
        _finalize_cleaning_run(
            conn,
            cleaning_run_id=cleaning_run_id,
            completed_at_utc=completed_naive,
            status="succeeded",
            raw_rows_total=total_rows,
            overlap_pairs_matched=overlap.matched_pairs,
            overlap_duplicates_removed=overlap.matched_pairs,
            deduped_rows_total=deduped_rows,
            canonical_skus_total=taxonomy.canonical_skus_total,
            confirmed_merchandise_skus=taxonomy.confirmed_merchandise_skus,
            operational_skus=taxonomy.operational_skus,
            unresolved_skus=taxonomy.unresolved_skus,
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
        _finalize_cleaning_run(
            conn,
            cleaning_run_id=cleaning_run_id,
            completed_at_utc=completed_naive,
            status="failed",
            error_category=category,
            error_message=str(exc),
        )
        raise
    finally:
        for temp_tbl in (raw_map_temp, pairs_temp):
            try:
                conn.execute(f"DROP TABLE IF EXISTS {temp_tbl}")
            except duckdb.Error:
                pass

    foundation = CleaningFoundationResult(
        cleaning_run_id=cleaning_run_id,
        source_ingestion_run_id=source_run_id,
        source_sha256=source_sha256,
        raw_rows_total=total_rows,
        overlap_pairs_matched=overlap.matched_pairs,
        overlap_duplicates_removed=overlap.matched_pairs,
        deduped_rows_total=deduped_rows,
        canonical_skus_total=taxonomy.canonical_skus_total,
        category_counts=dict(taxonomy.category_counts),
    )
    return foundation, disposition_summary


def run_cleaning_foundation_on_connection(
    conn: duckdb.DuckDBPyConnection,
    *,
    expect_production_counts: bool = False,
    _test_hook_after_insert: object | None = None,
) -> CleaningFoundationResult:
    """Execute Batch 1 cleaning foundation (schema, Task 3.3 overlap, Task 3.5 taxonomy)."""
    foundation, _ = _execute_cleaning_transaction(
        conn,
        pipeline_stage="batch1_foundation",
        run_prefix="clean_b1",
        apply_dispositions=False,
        expect_production_counts=expect_production_counts,
        _test_hook_after_insert=_test_hook_after_insert,
    )
    return foundation


def run_cleaning_foundation(
    duckdb_path: Path | str | None = None,
    *,
    expect_production_counts: bool = False,
    settings: Settings | None = None,
) -> CleaningFoundationResult:
    """Open configured DuckDB write connection cleanly and execute Batch 1 foundation."""
    cfg = settings or get_settings()
    with duckdb_connection(duckdb_path, read_only=False, settings=cfg) as conn:
        return run_cleaning_foundation_on_connection(
            conn,
            expect_production_counts=expect_production_counts,
        )


def run_cleaning_dispositions_on_connection(
    conn: duckdb.DuckDBPyConnection,
    *,
    expect_production_counts: bool = False,
    _test_hook_after_insert: object | None = None,
) -> CleaningDispositionsResult:
    """Execute full Batch 2 cleaning: Batch 1 foundation, guards, dispositions, and flags."""
    foundation, summary = _execute_cleaning_transaction(
        conn,
        pipeline_stage="batch2_dispositions",
        run_prefix="clean_b2",
        apply_dispositions=True,
        expect_production_counts=expect_production_counts,
        _test_hook_after_insert=_test_hook_after_insert,
    )
    assert summary is not None
    return CleaningDispositionsResult(
        cleaning_run_id=foundation.cleaning_run_id,
        source_ingestion_run_id=foundation.source_ingestion_run_id,
        source_sha256=foundation.source_sha256,
        raw_rows_total=foundation.raw_rows_total,
        overlap_pairs_matched=foundation.overlap_pairs_matched,
        overlap_duplicates_removed=foundation.overlap_duplicates_removed,
        deduped_rows_total=foundation.deduped_rows_total,
        canonical_skus_total=foundation.canonical_skus_total,
        category_counts=foundation.category_counts,
        disposition_counts=summary.disposition_counts,
        lens1_commercial_rows=summary.lens1_commercial_rows,
        lens2_qualifying_purchase_rows=summary.lens2_qualifying_purchase_rows,
        revenue_included_rows=summary.revenue_included_rows,
        operational_charge_rows=summary.operational_charge_rows,
        nominal_price_rows=summary.nominal_price_rows,
        deduped_unidentified_rows=summary.deduped_unidentified_rows,
    )


def run_cleaning_dispositions(
    duckdb_path: Path | str | None = None,
    *,
    expect_production_counts: bool = False,
    settings: Settings | None = None,
) -> CleaningDispositionsResult:
    """Open configured DuckDB write connection cleanly and execute Batch 2 dispositions."""
    cfg = settings or get_settings()
    with duckdb_connection(duckdb_path, read_only=False, settings=cfg) as conn:
        return run_cleaning_dispositions_on_connection(
            conn,
            expect_production_counts=expect_production_counts,
        )
