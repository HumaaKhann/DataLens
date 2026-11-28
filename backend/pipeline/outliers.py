"""Phase 3 Task 3.6: Outlier/extreme-value flags and cross-category offset audit."""

from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import duckdb
import pandas as pd

from backend.core.config import Settings, get_settings
from backend.core.db import duckdb_connection
from backend.pipeline.cleaning import (
    CLEANING_RUNS_TABLE,
    CLEANING_SCHEMA,
    EXPECTED_PRODUCTION_DEDUPED_ROWS,
    EXPECTED_PRODUCTION_RAW_ROWS,
    ROW_DISPOSITIONS_TABLE,
    STOCK_CODE_TAXONOMY_TABLE,
    CleaningError,
    CleaningInvariantError,
    qualify_table,
)
from backend.pipeline.staging import sanitize_error_message

OUTLIER_AUDIT_RUNS_TABLE = f"{CLEANING_SCHEMA}.outlier_audit_runs"
OUTLIER_THRESHOLD_AUDIT_TABLE = f"{CLEANING_SCHEMA}.outlier_threshold_audit"
ROW_OUTLIER_FLAGS_TABLE = f"{CLEANING_SCHEMA}.row_outlier_flags"
CROSS_CATEGORY_OFFSET_AUDIT_TABLE = f"{CLEANING_SCHEMA}.cross_category_offset_audit"

# Business-interpretation wholesale quantity and line-value tiers from cleaning_policy.md & spec §5.
QTY_BULK_THRESHOLD = 1_000
QTY_EXTREME_THRESHOLD = 10_000
VALUE_HIGH_THRESHOLD = Decimal("10000.0000")
VALUE_EXTREME_THRESHOLD = Decimal("25000.0000")
VALUE_ULTRA_THRESHOLD = Decimal("50000.0000")
# Exploratory investigation heuristic for cross-category offsets (NOT an approved Task 3.1
# business policy threshold; retained explicitly labelled for audit transparency).
CROSS_CATEGORY_OFFSET_MIN_VALUE = Decimal("100.0000")

THRESHOLD_STATUS_APPROVED = "approved_tukey_and_task3_1_tiers"
THRESHOLD_STATUS_HEURISTIC = "exploratory_unapproved_heuristic"
THRESHOLD_SOURCE_APPROVED = "empirical_distribution_and_cleaning_policy"
THRESHOLD_SOURCE_HEURISTIC = "inferred_investigation_heuristic_not_in_task3_1_policy"

# Exploratory production expectations verified in phase3_cleaning_specification.md §5.
EXPECTED_PRODUCTION_ABS_QTY_GE_10000 = 15
EXPECTED_PRODUCTION_ABS_VAL_GE_10000 = 34
EXPECTED_PRODUCTION_ABS_VAL_GE_25000 = 11
EXPECTED_PRODUCTION_ABS_VAL_GE_50000 = 5

OUTLIER_CLASSIFICATIONS: tuple[str, ...] = (
    "overlap_duplicate",
    "cross_category_offset_pair",
    "legitimate_wholesale_reversal",
    "legitimate_wholesale_extreme",
    "suspicious_zero_price_bulk",
    "accounting_adjustment_extreme",
    "statistical_tail_moderate",
    "normal",
)

OFFSET_TYPES: tuple[str, ...] = (
    "cross_category_monetary_offset",
    "same_sku_reversal_offset",
    "bad_debt_adjustment_offset",
)


class MissingCleaningSnapshotError(CleaningError):
    """Raised when required Batch 2 cleaning snapshots are missing or inconsistent."""

    category = "missing_cleaning_snapshot"


@dataclass(frozen=True)
class ThresholdMetricSummary:
    """Empirical quantile and Tukey outer-fence distribution stats for an outlier axis."""

    metric_name: str
    population_scope: str
    row_count: int
    q25: Decimal
    median: Decimal
    q75: Decimal
    iqr: Decimal
    tukey_outer_fence: Decimal
    p99: Decimal
    p999: Decimal
    p9999: Decimal
    min_abs_val: Decimal
    max_abs_val: Decimal
    fence_method: str
    statistical_basis: str
    threshold_status: str = THRESHOLD_STATUS_APPROVED
    threshold_source: str = THRESHOLD_SOURCE_APPROVED


@dataclass(frozen=True)
class ExploratoryHeuristicSummary:
    """Explicitly unapproved exploratory heuristic persisted separately from policy tiers."""

    metric_name: str
    population_scope: str
    candidate_row_count: int
    heuristic_threshold: Decimal
    fence_method: str
    threshold_status: str
    threshold_source: str
    rationale: str


@dataclass(frozen=True)
class OutlierAuditResult:
    """Summary returned after a committed Task 3.6 outlier & cross-category offset audit."""

    audit_run_id: str
    source_cleaning_run_id: str
    source_ingestion_run_id: str
    source_sha256: str
    raw_rows_total: int
    deduped_rows_total: int
    abs_qty_ge_1000_rows: int
    abs_qty_ge_10000_rows: int
    abs_val_ge_10000_rows: int
    abs_val_ge_25000_rows: int
    abs_val_ge_50000_rows: int
    tukey_qty_extreme_rows: int
    tukey_val_extreme_rows: int
    cross_category_offset_pairs: int
    same_sku_reversal_pairs: int
    bad_debt_offset_pairs: int
    classification_counts: dict[str, int]
    threshold_summaries: tuple[ThresholdMetricSummary, ...]
    heuristic_summaries: tuple[ExploratoryHeuristicSummary, ...] = ()


def _sql_string_list(values: tuple[str, ...]) -> str:
    return ", ".join("'" + v.replace("'", "''") + "'" for v in values)


def initialize_outlier_audit_schema(conn: duckdb.DuckDBPyConnection) -> None:
    """Idempotently create additive Task 3.6 audit tables without altering cleaning snapshots."""
    runs_tbl = qualify_table(conn, OUTLIER_AUDIT_RUNS_TABLE)
    thresh_tbl = qualify_table(conn, OUTLIER_THRESHOLD_AUDIT_TABLE)
    flags_tbl = qualify_table(conn, ROW_OUTLIER_FLAGS_TABLE)
    offset_tbl = qualify_table(conn, CROSS_CATEGORY_OFFSET_AUDIT_TABLE)

    class_sql = _sql_string_list(OUTLIER_CLASSIFICATIONS)
    offset_sql = _sql_string_list(OFFSET_TYPES)

    cleaning_schema_ident = qualify_table(conn, ROW_DISPOSITIONS_TABLE).rsplit(".", 1)[0]
    conn.execute(f"CREATE SCHEMA IF NOT EXISTS {cleaning_schema_ident}")
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {runs_tbl} (
            audit_run_id VARCHAR PRIMARY KEY,
            source_cleaning_run_id VARCHAR NOT NULL,
            source_ingestion_run_id VARCHAR NOT NULL,
            source_sha256 VARCHAR NOT NULL,
            started_at_utc TIMESTAMP NOT NULL,
            completed_at_utc TIMESTAMP,
            status VARCHAR NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
            raw_rows_total BIGINT NOT NULL DEFAULT 0,
            deduped_rows_total BIGINT NOT NULL DEFAULT 0,
            cross_category_offset_pairs BIGINT NOT NULL DEFAULT 0,
            same_sku_reversal_pairs BIGINT NOT NULL DEFAULT 0,
            bad_debt_offset_pairs BIGINT NOT NULL DEFAULT 0,
            error_category VARCHAR,
            error_message VARCHAR
        )
        """
    )
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {thresh_tbl} (
            audit_run_id VARCHAR NOT NULL,
            metric_name VARCHAR PRIMARY KEY,
            population_scope VARCHAR NOT NULL,
            row_count BIGINT NOT NULL,
            q25 DECIMAL(18, 4) NOT NULL,
            median DECIMAL(18, 4) NOT NULL,
            q75 DECIMAL(18, 4) NOT NULL,
            iqr DECIMAL(18, 4) NOT NULL,
            tukey_outer_fence DECIMAL(18, 4),
            p99 DECIMAL(18, 4) NOT NULL,
            p999 DECIMAL(18, 4) NOT NULL,
            p9999 DECIMAL(18, 4) NOT NULL,
            min_abs_val DECIMAL(18, 4) NOT NULL,
            max_abs_val DECIMAL(18, 4) NOT NULL,
            business_threshold_1 DECIMAL(18, 4),
            business_threshold_2 DECIMAL(18, 4),
            business_threshold_3 DECIMAL(18, 4),
            exploratory_heuristic_threshold DECIMAL(18, 4),
            fence_method VARCHAR NOT NULL,
            threshold_status VARCHAR NOT NULL,
            threshold_source VARCHAR NOT NULL,
            statistical_basis VARCHAR NOT NULL
        )
        """
    )
    for col_ddl in (
        "exploratory_heuristic_threshold DECIMAL(18, 4)",
        f"threshold_status VARCHAR DEFAULT '{THRESHOLD_STATUS_APPROVED}'",
        f"threshold_source VARCHAR DEFAULT '{THRESHOLD_SOURCE_APPROVED}'",
    ):
        conn.execute(f"ALTER TABLE {thresh_tbl} ADD COLUMN IF NOT EXISTS {col_ddl}")
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {flags_tbl} (
            audit_run_id VARCHAR NOT NULL,
            source_cleaning_run_id VARCHAR NOT NULL,
            source_sheet VARCHAR NOT NULL,
            excel_row BIGINT NOT NULL,
            is_overlap_duplicate BOOLEAN NOT NULL,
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
                outlier_classification IN ({class_sql})
            ),
            is_any_outlier_or_offset BOOLEAN NOT NULL,
            PRIMARY KEY (source_sheet, excel_row)
        )
        """
    )
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {offset_tbl} (
            audit_run_id VARCHAR NOT NULL,
            offset_type VARCHAR NOT NULL CHECK (offset_type IN ({offset_sql})),
            anchor_source_sheet VARCHAR NOT NULL,
            anchor_excel_row BIGINT NOT NULL,
            anchor_invoice VARCHAR NOT NULL,
            anchor_stock_code_canonical VARCHAR NOT NULL,
            anchor_stock_code_category VARCHAR NOT NULL,
            anchor_disposition_class VARCHAR NOT NULL,
            anchor_quantity BIGINT NOT NULL,
            anchor_line_value DECIMAL(18, 4) NOT NULL,
            anchor_invoice_date TIMESTAMP NOT NULL,
            offset_source_sheet VARCHAR NOT NULL,
            offset_excel_row BIGINT NOT NULL,
            offset_invoice VARCHAR NOT NULL,
            offset_stock_code_canonical VARCHAR NOT NULL,
            offset_stock_code_category VARCHAR NOT NULL,
            offset_disposition_class VARCHAR NOT NULL,
            offset_quantity BIGINT NOT NULL,
            offset_line_value DECIMAL(18, 4) NOT NULL,
            offset_invoice_date TIMESTAMP NOT NULL,
            customer_id BIGINT,
            net_line_value DECIMAL(18, 4) NOT NULL,
            abs_value_diff DECIMAL(18, 4) NOT NULL,
            time_delta_seconds BIGINT NOT NULL,
            audit_note VARCHAR NOT NULL,
            PRIMARY KEY (
                offset_type,
                anchor_source_sheet,
                anchor_excel_row,
                offset_source_sheet,
                offset_excel_row
            )
        )
        """
    )


def fetch_validated_batch2_cleaning_snapshot(
    conn: duckdb.DuckDBPyConnection,
) -> tuple[str, str, str, int, int, int]:
    """Validate and return active Batch 2 cleaning provenance without modifying cleaning."""
    runs_tbl = qualify_table(conn, CLEANING_RUNS_TABLE)
    disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)
    tax_tbl = qualify_table(conn, STOCK_CODE_TAXONOMY_TABLE)

    try:
        disp_stats = conn.execute(
            f"""
            SELECT
                COUNT(*) AS total_rows,
                COUNT(*) FILTER (WHERE cleaning_run_id IS NULL) AS null_run_ids,
                COUNT(DISTINCT cleaning_run_id) AS distinct_run_ids,
                MAX(cleaning_run_id) AS sole_run_id,
                COUNT(*) FILTER (WHERE disposition_class IS NULL) AS null_dispositions,
                COUNT(*) FILTER (WHERE NOT is_overlap_duplicate) AS deduped_rows,
                COUNT(*) FILTER (WHERE is_lens1_commercial IS NULL) AS null_batch2_flags
            FROM {disp_tbl}
            """
        ).fetchone()
        tax_stats = conn.execute(
            f"""
            SELECT
                COUNT(*) AS sku_count,
                COUNT(DISTINCT cleaning_run_id) AS tax_run_ids,
                MAX(cleaning_run_id) AS sole_tax_run_id
            FROM {tax_tbl}
            """
        ).fetchone()
    except duckdb.Error as exc:
        raise MissingCleaningSnapshotError(
            f"Cleaning schema/tables are unavailable: {exc}"
        ) from exc

    assert disp_stats is not None and tax_stats is not None
    (
        total_rows,
        null_run_ids,
        distinct_run_ids,
        sole_run_id,
        null_dispositions,
        deduped_rows,
        null_batch2_flags,
    ) = (
        int(disp_stats[0]),
        int(disp_stats[1]),
        int(disp_stats[2]),
        disp_stats[3],
        int(disp_stats[4]),
        int(disp_stats[5]),
        int(disp_stats[6]),
    )
    sku_count, tax_run_ids, sole_tax_run_id = (
        int(tax_stats[0]),
        int(tax_stats[1]),
        tax_stats[2],
    )

    if total_rows == 0 or sku_count == 0:
        raise MissingCleaningSnapshotError(
            "cleaning.row_dispositions or cleaning.stock_code_taxonomy is empty; "
            "run Batch 2 cleaning dispositions first."
        )
    if null_run_ids != 0 or distinct_run_ids != 1 or sole_run_id is None:
        raise MissingCleaningSnapshotError(
            f"Expected exactly 1 cleaning_run_id in cleaning.row_dispositions; found "
            f"distinct={distinct_run_ids}, null={null_run_ids}."
        )
    if tax_run_ids != 1 or str(sole_tax_run_id) != str(sole_run_id):
        raise MissingCleaningSnapshotError(
            "cleaning.stock_code_taxonomy run provenance diverges from cleaning.row_dispositions."
        )
    if null_dispositions != 0 or null_batch2_flags != 0:
        raise MissingCleaningSnapshotError(
            "cleaning.row_dispositions lacks Batch 2 dispositions/flags; run Batch 2 first."
        )

    cleaning_run_id = str(sole_run_id)
    run_row = conn.execute(
        f"""
        SELECT
            source_ingestion_run_id,
            source_sha256,
            status,
            pipeline_stage,
            raw_rows_total,
            deduped_rows_total,
            canonical_skus_total
        FROM {runs_tbl}
        WHERE cleaning_run_id = ?
        """,
        [cleaning_run_id],
    ).fetchone()
    if run_row is None:
        raise MissingCleaningSnapshotError(
            f"No cleaning.cleaning_runs record found for {cleaning_run_id!r}."
        )
    if str(run_row[2]) != "succeeded" or str(run_row[3]) != "batch2_dispositions":
        raise MissingCleaningSnapshotError(
            f"Cleaning run {cleaning_run_id!r} has status={run_row[2]!r}, "
            f"stage={run_row[3]!r}; expected ('succeeded', 'batch2_dispositions')."
        )
    if (
        int(run_row[4]) != total_rows
        or int(run_row[5]) != deduped_rows
        or int(run_row[6]) != sku_count
    ):
        raise MissingCleaningSnapshotError(
            f"Cleaning snapshot conservation mismatch against {cleaning_run_id!r}."
        )

    return (
        cleaning_run_id,
        str(run_row[0]),
        str(run_row[1]),
        total_rows,
        deduped_rows,
        sku_count,
    )


def _record_outlier_run_start(
    conn: duckdb.DuckDBPyConnection,
    *,
    audit_run_id: str,
    source_cleaning_run_id: str,
    source_ingestion_run_id: str,
    source_sha256: str,
    started_at_utc: datetime,
) -> None:
    runs_tbl = qualify_table(conn, OUTLIER_AUDIT_RUNS_TABLE)
    conn.execute(
        f"""
        INSERT INTO {runs_tbl} (
            audit_run_id,
            source_cleaning_run_id,
            source_ingestion_run_id,
            source_sha256,
            started_at_utc,
            status
        )
        VALUES (?, ?, ?, ?, ?, 'running')
        """,
        [
            audit_run_id,
            source_cleaning_run_id,
            source_ingestion_run_id,
            source_sha256,
            started_at_utc,
        ],
    )


def _finalize_outlier_run(
    conn: duckdb.DuckDBPyConnection,
    *,
    audit_run_id: str,
    completed_at_utc: datetime,
    status: str,
    raw_rows_total: int = 0,
    deduped_rows_total: int = 0,
    cross_category_offset_pairs: int = 0,
    same_sku_reversal_pairs: int = 0,
    bad_debt_offset_pairs: int = 0,
    error_category: str | None = None,
    error_message: str | None = None,
) -> None:
    runs_tbl = qualify_table(conn, OUTLIER_AUDIT_RUNS_TABLE)
    safe_err = sanitize_error_message(error_message) if error_message else None
    conn.execute(
        f"""
        UPDATE {runs_tbl}
        SET
            completed_at_utc = ?,
            status = ?,
            raw_rows_total = ?,
            deduped_rows_total = ?,
            cross_category_offset_pairs = ?,
            same_sku_reversal_pairs = ?,
            bad_debt_offset_pairs = ?,
            error_category = ?,
            error_message = ?
        WHERE audit_run_id = ?
        """,
        [
            completed_at_utc,
            status,
            raw_rows_total,
            deduped_rows_total,
            cross_category_offset_pairs,
            same_sku_reversal_pairs,
            bad_debt_offset_pairs,
            error_category,
            safe_err,
            audit_run_id,
        ],
    )


def _compute_empirical_threshold_summary(
    conn: duckdb.DuckDBPyConnection,
    *,
    disp_tbl: str,
    metric_name: str,
    expr_sql: str,
    statistical_basis: str,
) -> ThresholdMetricSummary:
    """Compute nonparametric Tukey outer-fence & tail quantiles over deduped paid merch."""
    row = conn.execute(
        f"""
        SELECT
            COUNT(*) AS row_count,
            COALESCE(CAST(QUANTILE_CONT({expr_sql}, 0.25) AS DECIMAL(18, 4)), 0) AS q25,
            COALESCE(CAST(QUANTILE_CONT({expr_sql}, 0.50) AS DECIMAL(18, 4)), 0) AS med,
            COALESCE(CAST(QUANTILE_CONT({expr_sql}, 0.75) AS DECIMAL(18, 4)), 0) AS q75,
            COALESCE(CAST(QUANTILE_CONT({expr_sql}, 0.99) AS DECIMAL(18, 4)), 0) AS p99,
            COALESCE(CAST(QUANTILE_CONT({expr_sql}, 0.999) AS DECIMAL(18, 4)), 0) AS p999,
            COALESCE(CAST(QUANTILE_CONT({expr_sql}, 0.9999) AS DECIMAL(18, 4)), 0) AS p9999,
            COALESCE(CAST(MIN({expr_sql}) AS DECIMAL(18, 4)), 0) AS min_v,
            COALESCE(CAST(MAX({expr_sql}) AS DECIMAL(18, 4)), 0) AS max_v
        FROM {disp_tbl}
        WHERE NOT is_overlap_duplicate
          AND is_lens1_commercial
        """
    ).fetchone()
    # Fall back to all non-overlap rows when no commercial paid merchandise lines exist.
    assert row is not None
    if int(row[0]) == 0:
        row = conn.execute(
            f"""
            SELECT
                COUNT(*) AS row_count,
                COALESCE(CAST(QUANTILE_CONT({expr_sql}, 0.25) AS DECIMAL(18, 4)), 0) AS q25,
                COALESCE(CAST(QUANTILE_CONT({expr_sql}, 0.50) AS DECIMAL(18, 4)), 0) AS med,
                COALESCE(CAST(QUANTILE_CONT({expr_sql}, 0.75) AS DECIMAL(18, 4)), 0) AS q75,
                COALESCE(CAST(QUANTILE_CONT({expr_sql}, 0.99) AS DECIMAL(18, 4)), 0) AS p99,
                COALESCE(CAST(QUANTILE_CONT({expr_sql}, 0.999) AS DECIMAL(18, 4)), 0) AS p999,
                COALESCE(CAST(QUANTILE_CONT({expr_sql}, 0.9999) AS DECIMAL(18, 4)), 0) AS p9999,
                COALESCE(CAST(MIN({expr_sql}) AS DECIMAL(18, 4)), 0) AS min_v,
                COALESCE(CAST(MAX({expr_sql}) AS DECIMAL(18, 4)), 0) AS max_v
            FROM {disp_tbl}
            WHERE NOT is_overlap_duplicate
            """
        ).fetchone()
        scope = "deduped_all_non_overlap"
    else:
        scope = "deduped_lens1_commercial"

    assert row is not None
    cnt = int(row[0])
    q25 = Decimal(str(row[1]))
    med = Decimal(str(row[2]))
    q75 = Decimal(str(row[3]))
    iqr = (q75 - q25).quantize(Decimal("0.0001"))
    p99 = Decimal(str(row[4]))
    p999 = Decimal(str(row[5]))
    p9999 = Decimal(str(row[6]))
    min_v = Decimal(str(row[7]))
    max_v = Decimal(str(row[8]))

    if cnt < 20:
        fence = max_v
        fence_method = "small_sample_max_fallback"
    elif iqr > Decimal("0"):
        fence = (q75 + Decimal("3") * iqr).quantize(Decimal("0.0001"))
        fence_method = "tukey_q3_plus_3iqr"
    else:
        fence = p99
        fence_method = "p99_zero_iqr_fallback"

    return ThresholdMetricSummary(
        metric_name=metric_name,
        population_scope=scope,
        row_count=cnt,
        q25=q25,
        median=med,
        q75=q75,
        iqr=iqr,
        tukey_outer_fence=fence,
        p99=p99,
        p999=p999,
        p9999=p9999,
        min_abs_val=min_v,
        max_abs_val=max_v,
        fence_method=fence_method,
        statistical_basis=statistical_basis,
    )


def _match_chronological_lifo(
    events: list[tuple[tuple[object, ...], bool, str, int, datetime]],
) -> list[tuple[str, int, str, int]]:
    """Pair positives and subsequent negatives 1:1 in maximum-cardinality LIFO order.

    Events in each partition are sorted by ``(invoice_date, is_neg, source_sheet, excel_row)``.
    Left-censored negatives arriving with an empty positive stack are skipped cleanly without
    consuming later purchases' slots. Multiple eligible prior positives break ties deterministically
    toward the latest prior transaction (LIFO top-of-stack = closest in time, then highest row key).
    """
    grouped: dict[tuple[object, ...], list[tuple[datetime, int, str, int]]] = defaultdict(list)
    for part_key, is_neg, sheet, excel_row, inv_dt in events:
        grouped[part_key].append((inv_dt, 1 if is_neg else 0, sheet, excel_row))

    pairs: list[tuple[str, int, str, int]] = []
    for part_key in sorted(grouped):
        bucket = grouped[part_key]
        bucket.sort()
        pos_stack: list[tuple[str, int]] = []
        for _inv_dt, polarity, sheet, excel_row in bucket:
            if polarity == 0:
                pos_stack.append((sheet, excel_row))
            elif pos_stack:
                pos_sheet, pos_row = pos_stack.pop()
                pairs.append((pos_sheet, pos_row, sheet, excel_row))
    return pairs


def _insert_matched_offset_pairs(
    conn: duckdb.DuckDBPyConnection,
    *,
    audit_run_id: str,
    offset_type: str,
    pairs: list[tuple[str, int, str, int]],
    disp_tbl: str,
    offset_tbl: str,
    audit_note_sql: str,
) -> None:
    """Persist matched 1:1 (anchor, offset) key pairs back into offset audit table via SQL join."""
    if not pairs:
        return
    pairs_df = pd.DataFrame(
        {
            "anchor_source_sheet": pd.Series([p[0] for p in pairs], dtype="object"),
            "anchor_excel_row": pd.Series([p[1] for p in pairs], dtype="int64"),
            "offset_source_sheet": pd.Series([p[2] for p in pairs], dtype="object"),
            "offset_excel_row": pd.Series([p[3] for p in pairs], dtype="int64"),
        }
    )
    view_name = f"temp_datalens_pairs_{offset_type}"
    conn.register(view_name, pairs_df)
    try:
        conn.execute(
            f"""
            INSERT INTO {offset_tbl}
            SELECT
                ? AS audit_run_id,
                ? AS offset_type,
                pos.source_sheet,
                pos.excel_row,
                pos.invoice,
                pos.stock_code_canonical,
                pos.stock_code_category,
                pos.disposition_class,
                pos.quantity,
                pos.line_value,
                pos.invoice_date,
                neg.source_sheet,
                neg.excel_row,
                neg.invoice,
                neg.stock_code_canonical,
                neg.stock_code_category,
                neg.disposition_class,
                neg.quantity,
                neg.line_value,
                neg.invoice_date,
                pos.customer_id,
                CAST(pos.line_value + neg.line_value AS DECIMAL(18, 4)) AS net_line_value,
                CAST(ABS(pos.line_value + neg.line_value) AS DECIMAL(18, 4)) AS abs_value_diff,
                DATE_DIFF('second', pos.invoice_date, neg.invoice_date) AS time_delta_seconds,
                {audit_note_sql} AS audit_note
            FROM {view_name} AS m
            INNER JOIN {disp_tbl} AS pos
               ON m.anchor_source_sheet = pos.source_sheet
              AND m.anchor_excel_row = pos.excel_row
            INNER JOIN {disp_tbl} AS neg
               ON m.offset_source_sheet = neg.source_sheet
              AND m.offset_excel_row = neg.excel_row
            """,
            [audit_run_id, offset_type],
        )
    finally:
        try:
            conn.unregister(view_name)
        except duckdb.Error:
            pass


def _populate_cross_category_offset_audit(
    conn: duckdb.DuckDBPyConnection,
    *,
    audit_run_id: str,
    disp_tbl: str,
    offset_tbl: str,
) -> tuple[int, int, int]:
    """Identify cross-category monetary offsets and wholesale reversals cleanly.

    A-prefixed bad-debt records remain separately classified as ``bad_debt_adjustment_A``
    and isolated for Phase 4 accounting reconciliation without auto-pairing ambiguous 1:N matches.
    """
    conn.execute(f"DELETE FROM {offset_tbl}")

    # 1. Cross-category monetary offsets (e.g., Invoice 556444 merch <-> C556445 Manual 'M').
    # Disjoint category directions (merch -> non-merch, and non-merch -> merch) make every
    # positive and negative candidate inside a direction partition mutually compatible.
    cross_rows = conn.execute(
        f"""
        WITH pos AS (
            SELECT
                customer_id,
                CAST(line_value AS VARCHAR) AS abs_val_key,
                (stock_code_category = 'confirmed_merchandise') AS pos_is_merch,
                source_sheet,
                excel_row,
                invoice_date
            FROM {disp_tbl}
            WHERE NOT is_overlap_duplicate
              AND customer_id IS NOT NULL
              AND disposition_class IN (
                  'valid_paid_merchandise_identified',
                  'valid_paid_operational_identified'
              )
              AND line_value >= CAST(? AS DECIMAL(18, 4))
        ),
        neg AS (
            SELECT
                customer_id,
                CAST(ABS(line_value) AS VARCHAR) AS abs_val_key,
                (stock_code_category = 'confirmed_merchandise') AS neg_is_merch,
                source_sheet,
                excel_row,
                invoice_date
            FROM {disp_tbl}
            WHERE NOT is_overlap_duplicate
              AND customer_id IS NOT NULL
              AND is_cancellation
              AND line_value < 0
              AND ABS(line_value) >= CAST(? AS DECIMAL(18, 4))
        ),
        dir1_keys AS (
            SELECT customer_id, abs_val_key FROM pos WHERE pos_is_merch
            INTERSECT
            SELECT customer_id, abs_val_key FROM neg WHERE NOT neg_is_merch
        ),
        dir2_keys AS (
            SELECT customer_id, abs_val_key FROM pos WHERE NOT pos_is_merch
            INTERSECT
            SELECT customer_id, abs_val_key FROM neg WHERE neg_is_merch
        )
        SELECT 'd1' AS dir, p.customer_id, p.abs_val_key, FALSE AS is_neg,
               p.source_sheet, p.excel_row, p.invoice_date
        FROM pos AS p
        INNER JOIN dir1_keys AS k
           ON p.customer_id = k.customer_id AND p.abs_val_key = k.abs_val_key
        WHERE p.pos_is_merch
        UNION ALL
        SELECT 'd1' AS dir, n.customer_id, n.abs_val_key, TRUE AS is_neg,
               n.source_sheet, n.excel_row, n.invoice_date
        FROM neg AS n
        INNER JOIN dir1_keys AS k
           ON n.customer_id = k.customer_id AND n.abs_val_key = k.abs_val_key
        WHERE NOT n.neg_is_merch
        UNION ALL
        SELECT 'd2' AS dir, p.customer_id, p.abs_val_key, FALSE AS is_neg,
               p.source_sheet, p.excel_row, p.invoice_date
        FROM pos AS p
        INNER JOIN dir2_keys AS k
           ON p.customer_id = k.customer_id AND p.abs_val_key = k.abs_val_key
        WHERE NOT p.pos_is_merch
        UNION ALL
        SELECT 'd2' AS dir, n.customer_id, n.abs_val_key, TRUE AS is_neg,
               n.source_sheet, n.excel_row, n.invoice_date
        FROM neg AS n
        INNER JOIN dir2_keys AS k
           ON n.customer_id = k.customer_id AND n.abs_val_key = k.abs_val_key
        WHERE n.neg_is_merch
        """,
        [
            str(CROSS_CATEGORY_OFFSET_MIN_VALUE),
            str(CROSS_CATEGORY_OFFSET_MIN_VALUE),
        ],
    ).fetchall()
    cross_pairs = _match_chronological_lifo(
        [
            ((str(r[0]), int(r[1]), str(r[2])), bool(r[3]), str(r[4]), int(r[5]), r[6])
            for r in cross_rows
        ]
    )
    _insert_matched_offset_pairs(
        conn,
        audit_run_id=audit_run_id,
        offset_type="cross_category_monetary_offset",
        pairs=cross_pairs,
        disp_tbl=disp_tbl,
        offset_tbl=offset_tbl,
        audit_note_sql=(
            "'Same customer & exact offsetting value across distinct StockCode categories (' "
            "|| pos.stock_code_category || ' -> ' || neg.stock_code_category || ')'"
        ),
    )

    # 2. Same-SKU extreme wholesale reversal pairs (e.g., 581483/C581484, 541431/C541433).
    # Chronological LIFO skips left-censored cancellations preceding any purchase and pairs all
    # repeated identical extreme purchases cleanly with their subsequent cancellations.
    reversal_rows = conn.execute(
        f"""
        WITH pos AS (
            SELECT
                customer_id,
                stock_code_canonical,
                ABS(quantity) AS abs_qty,
                CAST(ABS(line_value) AS VARCHAR) AS abs_val_key,
                source_sheet,
                excel_row,
                invoice_date
            FROM {disp_tbl}
            WHERE NOT is_overlap_duplicate
              AND customer_id IS NOT NULL
              AND disposition_class = 'valid_paid_merchandise_identified'
              AND (ABS(quantity) >= ? OR ABS(line_value) >= CAST(? AS DECIMAL(18, 4)))
        ),
        neg AS (
            SELECT
                customer_id,
                stock_code_canonical,
                ABS(quantity) AS abs_qty,
                CAST(ABS(line_value) AS VARCHAR) AS abs_val_key,
                source_sheet,
                excel_row,
                invoice_date
            FROM {disp_tbl}
            WHERE NOT is_overlap_duplicate
              AND customer_id IS NOT NULL
              AND disposition_class = 'cancellation_C_merchandise'
              AND (ABS(quantity) >= ? OR ABS(line_value) >= CAST(? AS DECIMAL(18, 4)))
        ),
        matched_keys AS (
            SELECT customer_id, stock_code_canonical, abs_qty, abs_val_key FROM pos
            INTERSECT
            SELECT customer_id, stock_code_canonical, abs_qty, abs_val_key FROM neg
        )
        SELECT p.customer_id, p.stock_code_canonical, p.abs_qty, p.abs_val_key,
               FALSE AS is_neg, p.source_sheet, p.excel_row, p.invoice_date
        FROM pos AS p
        INNER JOIN matched_keys AS k
           ON p.customer_id = k.customer_id
          AND p.stock_code_canonical = k.stock_code_canonical
          AND p.abs_qty = k.abs_qty
          AND p.abs_val_key = k.abs_val_key
        UNION ALL
        SELECT n.customer_id, n.stock_code_canonical, n.abs_qty, n.abs_val_key,
               TRUE AS is_neg, n.source_sheet, n.excel_row, n.invoice_date
        FROM neg AS n
        INNER JOIN matched_keys AS k
           ON n.customer_id = k.customer_id
          AND n.stock_code_canonical = k.stock_code_canonical
          AND n.abs_qty = k.abs_qty
          AND n.abs_val_key = k.abs_val_key
        """,
        [
            QTY_BULK_THRESHOLD,
            str(VALUE_HIGH_THRESHOLD),
            QTY_BULK_THRESHOLD,
            str(VALUE_HIGH_THRESHOLD),
        ],
    ).fetchall()
    reversal_pairs = _match_chronological_lifo(
        [
            (
                (int(r[0]), str(r[1]), int(r[2]), str(r[3])),
                bool(r[4]),
                str(r[5]),
                int(r[6]),
                r[7],
            )
            for r in reversal_rows
        ]
    )
    _insert_matched_offset_pairs(
        conn,
        audit_run_id=audit_run_id,
        offset_type="same_sku_reversal_offset",
        pairs=reversal_pairs,
        disp_tbl=disp_tbl,
        offset_tbl=offset_tbl,
        audit_note_sql=(
            "'Legitimate wholesale purchase reversed identically on same SKU & customer'"
        ),
    )

    # 3. A-prefixed bad-debt records (A563185 +£11,062.06 vs A563186/A563187 -£11,062.06, plus
    # A506401/A516228/A528059) are preserved as bad_debt_adjustment_A for Phase 4 accounting
    # reconciliation; never auto-pair 1:N ambiguous entries into confirmed offset pairs.

    counts = conn.execute(
        f"""
        SELECT
            COUNT(*) FILTER (WHERE offset_type = 'cross_category_monetary_offset'),
            COUNT(*) FILTER (WHERE offset_type = 'same_sku_reversal_offset'),
            COUNT(*) FILTER (WHERE offset_type = 'bad_debt_adjustment_offset')
        FROM {offset_tbl}
        """
    ).fetchone()
    assert counts is not None
    return int(counts[0]), int(counts[1]), int(counts[2])


def run_outlier_and_offset_audit_on_connection(
    conn: duckdb.DuckDBPyConnection,
    *,
    expect_production_counts: bool = False,
    _test_hook_after_insert: object | None = None,
) -> OutlierAuditResult:
    """Execute Task 3.6 non-destructive outlier & cross-category offset audit cleanly."""
    initialize_outlier_audit_schema(conn)
    (
        source_cleaning_run_id,
        source_ingestion_run_id,
        source_sha256,
        total_rows,
        deduped_rows,
        _sku_count,
    ) = fetch_validated_batch2_cleaning_snapshot(conn)

    started_at = datetime.now(tz=UTC).replace(microsecond=0)
    audit_run_id = f"outlier_{started_at.strftime('%Y%m%dT%H%M%SZ')}_{uuid4().hex[:8]}"
    started_naive = started_at.replace(tzinfo=None)

    _record_outlier_run_start(
        conn,
        audit_run_id=audit_run_id,
        source_cleaning_run_id=source_cleaning_run_id,
        source_ingestion_run_id=source_ingestion_run_id,
        source_sha256=source_sha256,
        started_at_utc=started_naive,
    )

    disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)
    thresh_tbl = qualify_table(conn, OUTLIER_THRESHOLD_AUDIT_TABLE)
    flags_tbl = qualify_table(conn, ROW_OUTLIER_FLAGS_TABLE)
    offset_tbl = qualify_table(conn, CROSS_CATEGORY_OFFSET_AUDIT_TABLE)

    in_tx = False
    try:
        conn.begin()
        in_tx = True

        qty_summary = _compute_empirical_threshold_summary(
            conn,
            disp_tbl=disp_tbl,
            metric_name="abs_quantity",
            expr_sql="CAST(ABS(quantity) AS DECIMAL(18, 4))",
            statistical_basis=(
                "Nonparametric Tukey outer fence (Q3 + 3*IQR) over right-skewed deduped "
                "commercial lines, paired with cleaning_policy.md wholesale carton (>=1,000) "
                "and extreme wholesale (>=10,000) investigation tiers."
            ),
        )
        val_summary = _compute_empirical_threshold_summary(
            conn,
            disp_tbl=disp_tbl,
            metric_name="abs_line_value",
            expr_sql="CAST(ABS(line_value) AS DECIMAL(18, 4))",
            statistical_basis=(
                "Nonparametric Tukey outer fence (Q3 + 3*IQR) over right-skewed deduped "
                "commercial lines, paired with cleaning_policy.md monetary tiers "
                "(£10,000 / £25,000 / £50,000)."
            ),
        )

        heuristic_row = conn.execute(
            f"""
            SELECT
                COUNT(*) AS row_count,
                COALESCE(CAST(QUANTILE_CONT(ABS(line_value), 0.25) AS DECIMAL(18, 4)), 0),
                COALESCE(CAST(QUANTILE_CONT(ABS(line_value), 0.50) AS DECIMAL(18, 4)), 0),
                COALESCE(CAST(QUANTILE_CONT(ABS(line_value), 0.75) AS DECIMAL(18, 4)), 0),
                COALESCE(CAST(QUANTILE_CONT(ABS(line_value), 0.99) AS DECIMAL(18, 4)), 0),
                COALESCE(CAST(QUANTILE_CONT(ABS(line_value), 0.999) AS DECIMAL(18, 4)), 0),
                COALESCE(CAST(QUANTILE_CONT(ABS(line_value), 0.9999) AS DECIMAL(18, 4)), 0),
                COALESCE(CAST(MIN(ABS(line_value)) AS DECIMAL(18, 4)), 0),
                COALESCE(CAST(MAX(ABS(line_value)) AS DECIMAL(18, 4)), 0)
            FROM {disp_tbl}
            WHERE NOT is_overlap_duplicate
              AND customer_id IS NOT NULL
              AND (
                  disposition_class IN (
                      'valid_paid_merchandise_identified',
                      'valid_paid_operational_identified'
                  )
                  OR is_cancellation
              )
            """
        ).fetchone()
        assert heuristic_row is not None
        h_cnt = int(heuristic_row[0])
        h_q25 = Decimal(str(heuristic_row[1]))
        h_med = Decimal(str(heuristic_row[2]))
        h_q75 = Decimal(str(heuristic_row[3]))
        h_iqr = (h_q75 - h_q25).quantize(Decimal("0.0001"))
        h_summary = ExploratoryHeuristicSummary(
            metric_name="cross_category_offset_min_value",
            population_scope="deduped_identified_paid_or_cancel_candidates",
            candidate_row_count=h_cnt,
            heuristic_threshold=CROSS_CATEGORY_OFFSET_MIN_VALUE,
            fence_method="exploratory_fixed_minimum_heuristic",
            threshold_status=THRESHOLD_STATUS_HEURISTIC,
            threshold_source=THRESHOLD_SOURCE_HEURISTIC,
            rationale=(
                "Author-inferred £100.0000 investigation minimum (NOT an approved Task 3.1 "
                "business policy threshold); isolates material cross-category monetary offsets "
                "such as 556444/C556445 above routine parcel shipping amounts (£15-£40)."
            ),
        )

        conn.execute(f"DELETE FROM {thresh_tbl}")
        for summary, t1, t2, t3 in (
            (qty_summary, Decimal(QTY_BULK_THRESHOLD), Decimal(QTY_EXTREME_THRESHOLD), None),
            (val_summary, VALUE_HIGH_THRESHOLD, VALUE_EXTREME_THRESHOLD, VALUE_ULTRA_THRESHOLD),
        ):
            conn.execute(
                f"""
                INSERT INTO {thresh_tbl} (
                    audit_run_id, metric_name, population_scope, row_count,
                    q25, median, q75, iqr, tukey_outer_fence,
                    p99, p999, p9999, min_abs_val, max_abs_val,
                    business_threshold_1, business_threshold_2, business_threshold_3,
                    exploratory_heuristic_threshold, fence_method,
                    threshold_status, threshold_source, statistical_basis
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    audit_run_id,
                    summary.metric_name,
                    summary.population_scope,
                    summary.row_count,
                    summary.q25,
                    summary.median,
                    summary.q75,
                    summary.iqr,
                    summary.tukey_outer_fence,
                    summary.p99,
                    summary.p999,
                    summary.p9999,
                    summary.min_abs_val,
                    summary.max_abs_val,
                    t1,
                    t2,
                    t3,
                    None,
                    summary.fence_method,
                    summary.threshold_status,
                    summary.threshold_source,
                    summary.statistical_basis,
                ],
            )
        conn.execute(
            f"""
            INSERT INTO {thresh_tbl} (
                audit_run_id, metric_name, population_scope, row_count,
                q25, median, q75, iqr, tukey_outer_fence,
                p99, p999, p9999, min_abs_val, max_abs_val,
                business_threshold_1, business_threshold_2, business_threshold_3,
                exploratory_heuristic_threshold, fence_method,
                threshold_status, threshold_source, statistical_basis
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                audit_run_id,
                h_summary.metric_name,
                h_summary.population_scope,
                h_summary.candidate_row_count,
                h_q25,
                h_med,
                h_q75,
                h_iqr,
                None,
                Decimal(str(heuristic_row[4])),
                Decimal(str(heuristic_row[5])),
                Decimal(str(heuristic_row[6])),
                Decimal(str(heuristic_row[7])),
                Decimal(str(heuristic_row[8])),
                None,
                None,
                None,
                h_summary.heuristic_threshold,
                h_summary.fence_method,
                h_summary.threshold_status,
                h_summary.threshold_source,
                h_summary.rationale,
            ],
        )

        cross_cnt, rev_cnt, bad_cnt = _populate_cross_category_offset_audit(
            conn,
            audit_run_id=audit_run_id,
            disp_tbl=disp_tbl,
            offset_tbl=offset_tbl,
        )

        conn.execute(f"DELETE FROM {flags_tbl}")
        conn.execute(
            f"""
            INSERT INTO {flags_tbl}
            WITH offset_links AS (
                SELECT anchor_source_sheet AS source_sheet, anchor_excel_row AS excel_row,
                       offset_type
                FROM {offset_tbl}
                UNION
                SELECT offset_source_sheet AS source_sheet, offset_excel_row AS excel_row,
                       offset_type
                FROM {offset_tbl}
            ),
            row_offset_flags AS (
                SELECT
                    source_sheet,
                    excel_row,
                    BOOL_OR(offset_type = 'cross_category_monetary_offset') AS has_cross,
                    BOOL_OR(offset_type = 'same_sku_reversal_offset') AS has_reversal,
                    BOOL_OR(offset_type = 'bad_debt_adjustment_offset') AS has_bad_debt
                FROM offset_links
                GROUP BY source_sheet, excel_row
            ),
            evaluated AS (
                SELECT
                    d.source_sheet,
                    d.excel_row,
                    d.is_overlap_duplicate,
                    d.disposition_class,
                    d.stock_code_category,
                    d.is_cancellation,
                    d.is_bad_debt_adjustment,
                    d.is_inventory_writeoff,
                    d.is_zero_price,
                    d.is_test_record,
                    d.is_operational_charge,
                    (NOT d.is_overlap_duplicate AND ABS(d.quantity) >= ?) AS q_1000,
                    (NOT d.is_overlap_duplicate AND ABS(d.quantity) >= ?) AS q_10000,
                    (
                        NOT d.is_overlap_duplicate
                        AND ABS(d.line_value) >= CAST(? AS DECIMAL(18, 4))
                    ) AS v_10000,
                    (
                        NOT d.is_overlap_duplicate
                        AND ABS(d.line_value) >= CAST(? AS DECIMAL(18, 4))
                    ) AS v_25000,
                    (
                        NOT d.is_overlap_duplicate
                        AND ABS(d.line_value) >= CAST(? AS DECIMAL(18, 4))
                    ) AS v_50000,
                    (
                        NOT d.is_overlap_duplicate
                        AND CAST(ABS(d.quantity) AS DECIMAL(18, 4)) > CAST(? AS DECIMAL(18, 4))
                    ) AS tukey_q,
                    (
                        NOT d.is_overlap_duplicate
                        AND ABS(d.line_value) > CAST(? AS DECIMAL(18, 4))
                    ) AS tukey_v,
                    COALESCE(o.has_cross, FALSE) AS has_cross,
                    COALESCE(o.has_reversal, FALSE) AS has_reversal,
                    COALESCE(o.has_bad_debt, FALSE) AS has_bad_debt
                FROM {disp_tbl} AS d
                LEFT JOIN row_offset_flags AS o
                  ON d.source_sheet = o.source_sheet
                 AND d.excel_row = o.excel_row
            ),
            classified AS (
                SELECT
                    *,
                    CASE
                        WHEN is_overlap_duplicate THEN 'overlap_duplicate'
                        WHEN has_cross THEN 'cross_category_offset_pair'
                        WHEN has_reversal THEN 'legitimate_wholesale_reversal'
                        WHEN is_bad_debt_adjustment
                          OR is_operational_charge
                          OR (is_cancellation AND stock_code_category != 'confirmed_merchandise')
                            THEN CASE
                                WHEN q_1000 OR v_10000 OR tukey_q OR tukey_v OR has_bad_debt
                                    THEN 'accounting_adjustment_extreme'
                                ELSE 'normal'
                            END
                        WHEN (is_inventory_writeoff OR (is_zero_price AND NOT is_test_record))
                             AND (q_1000 OR tukey_q)
                            THEN 'suspicious_zero_price_bulk'
                        WHEN disposition_class IN (
                                'valid_paid_merchandise_identified',
                                'valid_paid_merchandise_unidentified',
                                'cancellation_C_merchandise'
                             )
                             AND (q_1000 OR v_10000)
                            THEN 'legitimate_wholesale_extreme'
                        WHEN tukey_q OR tukey_v THEN 'statistical_tail_moderate'
                        ELSE 'normal'
                    END AS outlier_classification
                FROM evaluated
            )
            SELECT
                ? AS audit_run_id,
                ? AS source_cleaning_run_id,
                source_sheet,
                excel_row,
                is_overlap_duplicate,
                q_1000,
                q_10000,
                v_10000,
                v_25000,
                v_50000,
                tukey_q,
                tukey_v,
                has_cross,
                has_reversal,
                has_bad_debt,
                outlier_classification,
                (
                    outlier_classification NOT IN ('normal', 'overlap_duplicate')
                    OR q_1000 OR q_10000 OR v_10000 OR v_25000 OR v_50000
                    OR tukey_q OR tukey_v
                    OR has_cross OR has_reversal OR has_bad_debt
                ) AS is_any_outlier_or_offset
            FROM classified
            """,
            [
                QTY_BULK_THRESHOLD,
                QTY_EXTREME_THRESHOLD,
                str(VALUE_HIGH_THRESHOLD),
                str(VALUE_EXTREME_THRESHOLD),
                str(VALUE_ULTRA_THRESHOLD),
                str(qty_summary.tukey_outer_fence),
                str(val_summary.tukey_outer_fence),
                audit_run_id,
                source_cleaning_run_id,
            ],
        )

        flag_stats = conn.execute(
            f"""
            SELECT
                COUNT(*),
                COUNT(*) FILTER (WHERE is_abs_qty_ge_1000),
                COUNT(*) FILTER (WHERE is_abs_qty_ge_10000),
                COUNT(*) FILTER (WHERE is_abs_val_ge_10000),
                COUNT(*) FILTER (WHERE is_abs_val_ge_25000),
                COUNT(*) FILTER (WHERE is_abs_val_ge_50000),
                COUNT(*) FILTER (WHERE is_tukey_qty_extreme),
                COUNT(*) FILTER (WHERE is_tukey_val_extreme),
                COUNT(*) FILTER (WHERE is_overlap_duplicate AND is_any_outlier_or_offset)
            FROM {flags_tbl}
            """
        ).fetchone()
        assert flag_stats is not None
        (
            flag_total,
            q1000_cnt,
            q10000_cnt,
            v10000_cnt,
            v25000_cnt,
            v50000_cnt,
            tq_cnt,
            tv_cnt,
            bad_overlap_outlier,
        ) = (int(v) for v in flag_stats)

        if flag_total != total_rows:
            raise CleaningInvariantError(
                f"Outlier row flags 1:1 count mismatch: flags={flag_total}, cleaning={total_rows}."
            )
        if bad_overlap_outlier != 0:
            raise CleaningInvariantError(
                f"Overlap duplicates leaked into outlier flags: {bad_overlap_outlier} row(s)."
            )

        grouped_classes = conn.execute(
            f"""
            SELECT outlier_classification, COUNT(*)
            FROM {flags_tbl}
            GROUP BY outlier_classification
            """
        ).fetchall()
        classification_counts: dict[str, int] = {cls: 0 for cls in OUTLIER_CLASSIFICATIONS}
        for cls_name, cnt in grouped_classes:
            classification_counts[str(cls_name)] = int(cnt)

        if expect_production_counts:
            prod_checks = (
                ("raw_rows_total", total_rows, EXPECTED_PRODUCTION_RAW_ROWS),
                ("deduped_rows_total", deduped_rows, EXPECTED_PRODUCTION_DEDUPED_ROWS),
                ("abs_qty_ge_10000", q10000_cnt, EXPECTED_PRODUCTION_ABS_QTY_GE_10000),
                ("abs_val_ge_10000", v10000_cnt, EXPECTED_PRODUCTION_ABS_VAL_GE_10000),
                ("abs_val_ge_25000", v25000_cnt, EXPECTED_PRODUCTION_ABS_VAL_GE_25000),
                ("abs_val_ge_50000", v50000_cnt, EXPECTED_PRODUCTION_ABS_VAL_GE_50000),
            )
            failures = [
                f"{name}: expected {exp:,}, got {act:,}"
                for name, act, exp in prod_checks
                if act != exp
            ]
            if cross_cnt < 1 or rev_cnt < 2 or bad_cnt != 0:
                failures.append(
                    f"offset pairs invalid (cross={cross_cnt}, reversal={rev_cnt}, "
                    f"bad_debt={bad_cnt})"
                )
            if failures:
                raise CleaningInvariantError(
                    "Production Task 3.6 expectation check failed: " + "; ".join(failures)
                )

        if callable(_test_hook_after_insert):
            _test_hook_after_insert(conn)

        completed_naive = datetime.now(tz=UTC).replace(microsecond=0, tzinfo=None)
        _finalize_outlier_run(
            conn,
            audit_run_id=audit_run_id,
            completed_at_utc=completed_naive,
            status="succeeded",
            raw_rows_total=total_rows,
            deduped_rows_total=deduped_rows,
            cross_category_offset_pairs=cross_cnt,
            same_sku_reversal_pairs=rev_cnt,
            bad_debt_offset_pairs=bad_cnt,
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
        _finalize_outlier_run(
            conn,
            audit_run_id=audit_run_id,
            completed_at_utc=completed_naive,
            status="failed",
            error_category=category,
            error_message=str(exc),
        )
        raise

    return OutlierAuditResult(
        audit_run_id=audit_run_id,
        source_cleaning_run_id=source_cleaning_run_id,
        source_ingestion_run_id=source_ingestion_run_id,
        source_sha256=source_sha256,
        raw_rows_total=total_rows,
        deduped_rows_total=deduped_rows,
        abs_qty_ge_1000_rows=q1000_cnt,
        abs_qty_ge_10000_rows=q10000_cnt,
        abs_val_ge_10000_rows=v10000_cnt,
        abs_val_ge_25000_rows=v25000_cnt,
        abs_val_ge_50000_rows=v50000_cnt,
        tukey_qty_extreme_rows=tq_cnt,
        tukey_val_extreme_rows=tv_cnt,
        cross_category_offset_pairs=cross_cnt,
        same_sku_reversal_pairs=rev_cnt,
        bad_debt_offset_pairs=bad_cnt,
        classification_counts=classification_counts,
        threshold_summaries=(qty_summary, val_summary),
        heuristic_summaries=(h_summary,),
    )


def run_outlier_and_offset_audit(
    duckdb_path: Path | str | None = None,
    *,
    expect_production_counts: bool = False,
    settings: Settings | None = None,
) -> OutlierAuditResult:
    """Open configured DuckDB write connection cleanly and execute Task 3.6 audit."""
    cfg = settings or get_settings()
    with duckdb_connection(duckdb_path, read_only=False, settings=cfg) as conn:
        return run_outlier_and_offset_audit_on_connection(
            conn,
            expect_production_counts=expect_production_counts,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.pipeline.outliers",
        description="Run Task 3.6 non-destructive outlier & cross-category offset audit.",
    )
    parser.add_argument(
        "--expect-production-counts",
        action="store_true",
        help="Assert Online Retail II production dataset outlier counts.",
    )
    args = parser.parse_args(argv)
    res = run_outlier_and_offset_audit(expect_production_counts=args.expect_production_counts)
    print(
        f"[outliers] audit_run_id={res.audit_run_id} raw={res.raw_rows_total} "
        f"deduped={res.deduped_rows_total} cross_offset={res.cross_category_offset_pairs} "
        f"same_sku_reversal={res.same_sku_reversal_pairs} bad_debt={res.bad_debt_offset_pairs}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
