"""Orchestrated workbook-to-DuckDB staging ingestion pipeline and CLI."""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import duckdb

from backend.core.config import REPO_ROOT, Settings, get_settings
from backend.core.db import duckdb_connection
from backend.pipeline.staging import (
    IngestionRunStart,
    clear_staged_transactions,
    fetch_staged_counts_by_sheet,
    finalize_ingestion_run,
    initialize_staging_schema,
    insert_staging_batch,
    record_ingestion_run_start,
)
from backend.pipeline.workbook import (
    EXPECTED_SHEETS,
    RowCountMismatchError,
    WorkbookIngestionError,
    stream_workbook_batches,
    verify_source_for_ingestion,
)


@dataclass(frozen=True)
class IngestionResult:
    """Summary returned after a successful transactional staging ingestion."""

    ingestion_run_id: str
    workbook_path: Path
    duckdb_path: Path
    source_sha256: str
    source_size_bytes: int
    checksum_verified: bool
    rows_by_sheet: dict[str, int]
    total_rows_staged: int


def _format_source_path(path: Path) -> str:
    """Record portable repository-relative paths when inside REPO_ROOT, else filename."""
    resolved = path.resolve()
    try:
        return resolved.relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return resolved.name


def ingest_workbook(
    workbook_path: Path | None = None,
    duckdb_path: Path | None = None,
    *,
    metadata_path: Path | None = None,
    verify_checksum: bool = True,
    batch_size: int = 25_000,
    settings: Settings | None = None,
) -> IngestionResult:
    """Verify, stream, and atomically stage both Online Retail II worksheets into DuckDB."""
    cfg = settings or get_settings()
    resolved_wb = cfg.resolve_path(workbook_path) if workbook_path else cfg.resolved_raw_xlsx_path
    resolved_meta = cfg.resolve_path(metadata_path) if metadata_path else cfg.resolved_metadata_path
    resolved_db = cfg.resolve_path(duckdb_path) if duckdb_path else cfg.resolved_duckdb_path

    started_at = datetime.now(tz=UTC).replace(microsecond=0)
    run_id = f"ingest_{started_at.strftime('%Y%m%dT%H%M%SZ')}_{uuid4().hex[:8]}"
    started_naive = started_at.replace(tzinfo=None)

    with duckdb_connection(resolved_db, read_only=False, settings=cfg) as conn:
        initialize_staging_schema(conn)

        try:
            source_summary = verify_source_for_ingestion(
                resolved_wb,
                metadata_path=resolved_meta,
                verify_checksum=verify_checksum,
            )
        except WorkbookIngestionError as exc:
            record_ingestion_run_start(
                conn,
                IngestionRunStart(
                    ingestion_run_id=run_id,
                    source_filename=resolved_wb.name,
                    source_path=_format_source_path(resolved_wb),
                    source_sha256="",
                    source_size_bytes=resolved_wb.stat().st_size if resolved_wb.is_file() else 0,
                    checksum_verified=False,
                    started_at_utc=started_naive,
                    worksheets_expected=",".join(EXPECTED_SHEETS),
                ),
                initial_status="failed",
                error_category=exc.category,
                error_message=str(exc),
            )
            raise

        record_ingestion_run_start(
            conn,
            IngestionRunStart(
                ingestion_run_id=run_id,
                source_filename=source_summary.filename,
                source_path=_format_source_path(resolved_wb),
                source_sha256=source_summary.sha256,
                source_size_bytes=source_summary.size_bytes,
                checksum_verified=source_summary.checksum_verified,
                started_at_utc=started_naive,
                worksheets_expected=",".join(EXPECTED_SHEETS),
            ),
            initial_status="running",
        )

        rows_read_by_sheet: Counter[str] = Counter()
        in_transaction = False
        try:
            conn.begin()
            in_transaction = True
            clear_staged_transactions(conn)

            for sheet_name, batch in stream_workbook_batches(resolved_wb, batch_size=batch_size):
                rows_read_by_sheet[sheet_name] += len(batch)
                insert_staging_batch(
                    conn,
                    batch,
                    ingestion_run_id=run_id,
                    ingested_at_utc=started_naive,
                )

            staged_by_sheet = fetch_staged_counts_by_sheet(conn, ingestion_run_id=run_id)
            for sheet_name in EXPECTED_SHEETS:
                expected_cnt = rows_read_by_sheet.get(sheet_name, 0)
                staged_cnt = staged_by_sheet.get(sheet_name, 0)
                if staged_cnt != expected_cnt:
                    raise RowCountMismatchError(
                        f"Staged row count mismatch for {sheet_name!r}: "
                        f"read {expected_cnt}, staged {staged_cnt}."
                    )

            total_staged = sum(staged_by_sheet.values())
            total_read = sum(rows_read_by_sheet.values())
            if total_staged != total_read:
                raise RowCountMismatchError(
                    f"Total staged count mismatch: read {total_read}, staged {total_staged}."
                )

            conn.commit()
            in_transaction = False
        except Exception as exc:
            if in_transaction:
                try:
                    conn.rollback()
                except duckdb.Error:
                    pass
            category = (
                exc.category
                if isinstance(exc, WorkbookIngestionError)
                else ("database_error" if isinstance(exc, duckdb.Error) else "unexpected_error")
            )
            completed_naive = datetime.now(tz=UTC).replace(microsecond=0, tzinfo=None)
            finalize_ingestion_run(
                conn,
                ingestion_run_id=run_id,
                completed_at_utc=completed_naive,
                status="failed",
                worksheets_ingested=",".join(
                    sheet for sheet in EXPECTED_SHEETS if rows_read_by_sheet.get(sheet, 0) > 0
                )
                or None,
                rows_read_sheet1=rows_read_by_sheet.get(EXPECTED_SHEETS[0], 0),
                rows_read_sheet2=rows_read_by_sheet.get(EXPECTED_SHEETS[1], 0),
                rows_read_total=sum(rows_read_by_sheet.values()),
                rows_staged_total=0,
                error_category=category,
                error_message=str(exc),
            )
            raise

        completed_naive = datetime.now(tz=UTC).replace(microsecond=0, tzinfo=None)
        finalize_ingestion_run(
            conn,
            ingestion_run_id=run_id,
            completed_at_utc=completed_naive,
            status="succeeded",
            worksheets_ingested=",".join(EXPECTED_SHEETS),
            rows_read_sheet1=rows_read_by_sheet.get(EXPECTED_SHEETS[0], 0),
            rows_read_sheet2=rows_read_by_sheet.get(EXPECTED_SHEETS[1], 0),
            rows_read_total=sum(rows_read_by_sheet.values()),
            rows_staged_total=total_staged,
        )

    return IngestionResult(
        ingestion_run_id=run_id,
        workbook_path=resolved_wb,
        duckdb_path=resolved_db,
        source_sha256=source_summary.sha256,
        source_size_bytes=source_summary.size_bytes,
        checksum_verified=source_summary.checksum_verified,
        rows_by_sheet={sheet: staged_by_sheet.get(sheet, 0) for sheet in EXPECTED_SHEETS},
        total_rows_staged=total_staged,
    )


def _build_parser() -> argparse.ArgumentParser:
    settings = get_settings()
    parser = argparse.ArgumentParser(
        prog="python -m backend.pipeline.ingest",
        description=(
            "Verify and ingest the Online Retail II workbook into DuckDB staging tables "
            "without mutating raw data or applying Phase 3 cleaning."
        ),
    )
    parser.add_argument(
        "--workbook",
        type=Path,
        default=settings.resolved_raw_xlsx_path,
        help="Path to online_retail_II.xlsx (default: DATALENS_RAW_XLSX_PATH).",
    )
    parser.add_argument(
        "--duckdb",
        type=Path,
        default=settings.resolved_duckdb_path,
        help="Target DuckDB path (default: DATALENS_DUCKDB_PATH).",
    )
    parser.add_argument(
        "--metadata",
        type=Path,
        default=settings.resolved_metadata_path,
        help="Path to SHA-256 metadata JSON (default: DATALENS_METADATA_PATH).",
    )
    parser.add_argument(
        "--skip-checksum",
        action="store_true",
        help="Skip comparing workbook digest against recorded metadata (still computes SHA-256).",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=25_000,
        help="Rows per streamed insertion batch (default: 25000).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        result = ingest_workbook(
            workbook_path=args.workbook,
            duckdb_path=args.duckdb,
            metadata_path=args.metadata,
            verify_checksum=not args.skip_checksum,
            batch_size=args.batch_size,
        )
        print(
            f"Ingestion succeeded (run_id={result.ingestion_run_id}): "
            f"staged {result.total_rows_staged:,} rows into {result.duckdb_path} "
            f"({result.rows_by_sheet})."
        )
        print(
            f"Verified source: {result.workbook_path.name} "
            f"(size={result.source_size_bytes:,} bytes, sha256={result.source_sha256}, "
            f"checksum_verified={result.checksum_verified})."
        )
        return 0
    except (WorkbookIngestionError, duckdb.Error, ValueError, OSError) as exc:
        print(f"Ingestion failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
