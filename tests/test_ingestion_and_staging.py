"""Deterministic fixture tests for Phase 2 ingestion, DuckDB staging, and observability."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from backend.core.db import duckdb_connection
from backend.pipeline.ingest import ingest_workbook
from backend.pipeline.ingest import main as ingest_main
from backend.pipeline.staging import (
    INGESTION_RUNS_TABLE,
    RAW_TRANSACTIONS_TABLE,
    qualify_staging_table,
    sanitize_error_message,
)
from backend.pipeline.verify import build_source_metadata, compute_sha256, write_metadata
from backend.pipeline.workbook import (
    EXPECTED_HEADERS,
    EXPECTED_SHEETS,
    ChecksumVerificationError,
    CorruptedWorkbookError,
    InvalidCellTypeError,
    MissingColumnError,
    MissingWorkbookError,
    MissingWorksheetError,
    _as_optional_decimal,
)


def _create_fixture_workbook(
    target_path: Path,
    *,
    sheet1_rows: list[list[object]] | None = None,
    sheet2_rows: list[list[object]] | None = None,
    sheets: tuple[str, ...] = EXPECTED_SHEETS,
    sheet1_headers: tuple[str, ...] = EXPECTED_HEADERS,
    sheet2_headers: tuple[str, ...] = EXPECTED_HEADERS,
) -> Path:
    """Create a small, controlled Excel fixture workbook in a temporary path."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    first = wb.active
    assert first is not None
    first.title = sheets[0]
    first.append(list(sheet1_headers))
    for row in sheet1_rows or []:
        first.append(row)

    if len(sheets) > 1:
        second = wb.create_sheet(title=sheets[1])
        second.append(list(sheet2_headers))
        for row in sheet2_rows or []:
            second.append(row)

    wb.save(target_path)
    wb.close()
    return target_path


def _default_fixture_rows() -> tuple[list[list[object]], list[list[object]]]:
    s1 = [
        # Preserves leading/trailing spaces & lowercase stock code, 0.001 price, numeric desc, NULLs
        [
            489434,
            " 85123a ",
            "CREAM HEART",
            6,
            datetime(2009, 12, 1, 7, 45),
            2.55,
            17850,
            "United Kingdom",
        ],
        [
            "C489435",
            "PADS",
            "PADS TO MATCH ALL CUSHIONS",
            -1,
            datetime(2009, 12, 1, 7, 50),
            0.001,
            None,
            "United Kingdom",
        ],
        [
            "A506401",
            "B",
            "Adjust bad debt",
            1,
            datetime(2010, 4, 29, 13, 36),
            -53594.36,
            None,
            "United Kingdom",
        ],
        [490007, 21494, 21494, -720, datetime(2009, 12, 3, 12, 9), 0, None, "United Kingdom"],
    ]
    s2 = [
        # Preserves Dec 1-9 overlap without premature Phase 3 deduplication, plus explicit M record
        [
            489434,
            " 85123a ",
            "CREAM HEART",
            6,
            datetime(2009, 12, 1, 7, 45),
            2.55,
            17850,
            "United Kingdom",
        ],
        [536365, "M", "Manual", 1, datetime(2010, 12, 1, 8, 26), 12.5, 13085, "United Kingdom"],
        [536366, "23444", None, 1, datetime(2010, 12, 2, 9, 15), 15.0, None, "France"],
    ]
    return s1, s2


def test_successful_ingestion_types_nulls_and_provenance(tmp_path: Path) -> None:
    s1_rows, s2_rows = _default_fixture_rows()
    wb_path = _create_fixture_workbook(
        tmp_path / "source" / "online_retail_II.xlsx",
        sheet1_rows=s1_rows,
        sheet2_rows=s2_rows,
    )
    meta_path = tmp_path / "metadata" / "online_retail_II.metadata.json"
    write_metadata(build_source_metadata(wb_path), meta_path)
    db_path = tmp_path / "marts" / "staging.duckdb"

    result = ingest_workbook(
        wb_path,
        db_path,
        metadata_path=meta_path,
        verify_checksum=True,
        batch_size=2,
    )

    assert result.total_rows_staged == 7
    assert result.rows_by_sheet == {"Year 2009-2010": 4, "Year 2010-2011": 3}
    assert result.checksum_verified is True
    assert result.source_sha256 == compute_sha256(wb_path)
    # Raw directory must contain only the untouched source workbook.
    assert [p.name for p in wb_path.parent.iterdir()] == ["online_retail_II.xlsx"]

    with duckdb_connection(db_path, read_only=True) as conn:
        raw_tbl = qualify_staging_table(conn, RAW_TRANSACTIONS_TABLE)
        runs_tbl = qualify_staging_table(conn, INGESTION_RUNS_TABLE)
        schema_types = {row[0]: row[1] for row in conn.execute(f"DESCRIBE {raw_tbl}").fetchall()}
        assert schema_types["invoice"] == "VARCHAR"
        assert schema_types["stock_code"] == "VARCHAR"
        assert schema_types["description"] == "VARCHAR"
        assert schema_types["quantity"] == "BIGINT"
        assert schema_types["invoice_date"] == "TIMESTAMP"
        assert schema_types["price"] == "DECIMAL(18,4)"
        assert schema_types["customer_id"] == "BIGINT"
        assert schema_types["country"] == "VARCHAR"

        staged = conn.execute(
            f"""
            SELECT
                source_sheet, excel_row, invoice, stock_code, description,
                quantity, invoice_date, price, customer_id, country
            FROM {raw_tbl}
            ORDER BY source_sheet, excel_row
            """
        ).fetchall()
        assert len(staged) == 7

        # Formatting, numeric Description string, negative qty/price, 0.001 price, and NULLs intact.
        assert staged[0] == (
            "Year 2009-2010",
            2,
            "489434",
            " 85123a ",
            "CREAM HEART",
            6,
            datetime(2009, 12, 1, 7, 45),
            Decimal("2.5500"),
            17850,
            "United Kingdom",
        )
        assert staged[1][2:9] == (
            "C489435",
            "PADS",
            "PADS TO MATCH ALL CUSHIONS",
            -1,
            datetime(2009, 12, 1, 7, 50),
            Decimal("0.0010"),
            None,
        )
        assert staged[2][2] == "A506401"
        assert staged[2][7] == Decimal("-53594.3600")
        assert staged[3][4] == "21494"
        assert staged[6][4] is None
        assert staged[6][8] is None

        null_cust_count = conn.execute(
            f"SELECT COUNT(*) FROM {raw_tbl} WHERE customer_id IS NULL"
        ).fetchone()
        assert null_cust_count == (4,)

        run_log = conn.execute(
            f"""
            SELECT
                status, checksum_verified, worksheets_ingested,
                rows_read_sheet1, rows_read_sheet2, rows_read_total, rows_staged_total,
                error_category, error_message
            FROM {runs_tbl}
            WHERE ingestion_run_id = ?
            """,
            [result.ingestion_run_id],
        ).fetchone()
        assert run_log == (
            "succeeded",
            True,
            "Year 2009-2010,Year 2010-2011",
            4,
            3,
            7,
            7,
            None,
            None,
        )


def test_all_null_optional_columns_preserve_sql_null(tmp_path: Path) -> None:
    s1 = [[500001, "85123A", None, 2, datetime(2010, 5, 1, 10, 0), 1.5, None, "UK"]]
    s2 = [[500002, "20713", None, 1, datetime(2010, 12, 5, 10, 0), 2.5, None, "UK"]]
    wb_path = _create_fixture_workbook(tmp_path / "all_nulls.xlsx", sheet1_rows=s1, sheet2_rows=s2)
    db_path = tmp_path / "nulls.duckdb"

    res = ingest_workbook(wb_path, db_path, verify_checksum=False)
    assert res.total_rows_staged == 2

    with duckdb_connection(db_path, read_only=True) as conn:
        rows = conn.execute(
            f"SELECT description, customer_id FROM {RAW_TRANSACTIONS_TABLE}"
        ).fetchall()
        assert rows == [(None, None), (None, None)]


def test_missing_worksheet_failure_and_logging(tmp_path: Path) -> None:
    wb_path = _create_fixture_workbook(
        tmp_path / "missing_sheet.xlsx",
        sheets=("Year 2009-2010",),
        sheet1_rows=[[489434, "85123A", "ITEM", 1, datetime(2009, 12, 1, 8, 0), 2.0, 17850, "UK"]],
    )
    db_path = tmp_path / "fail_sheet.duckdb"

    with pytest.raises(MissingWorksheetError):
        ingest_workbook(wb_path, db_path, verify_checksum=False)

    with duckdb_connection(db_path, read_only=True) as conn:
        assert conn.execute(f"SELECT COUNT(*) FROM {RAW_TRANSACTIONS_TABLE}").fetchone() == (0,)
        log_row = conn.execute(
            f"SELECT status, error_category, rows_staged_total FROM {INGESTION_RUNS_TABLE}"
        ).fetchone()
        assert log_row == ("failed", "missing_worksheet", 0)


def test_missing_required_column_on_second_sheet_fails_before_staging(tmp_path: Path) -> None:
    wb_path = _create_fixture_workbook(
        tmp_path / "missing_col.xlsx",
        sheet1_rows=[[489434, "85123A", "ITEM", 1, datetime(2009, 12, 1, 8, 0), 2.0, 17850, "UK"]],
        sheet2_headers=("Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price"),
    )
    db_path = tmp_path / "fail_col.duckdb"

    with pytest.raises(MissingColumnError):
        ingest_workbook(wb_path, db_path, verify_checksum=False)

    with duckdb_connection(db_path, read_only=True) as conn:
        assert conn.execute(f"SELECT COUNT(*) FROM {RAW_TRANSACTIONS_TABLE}").fetchone() == (0,)
        log_row = conn.execute(
            f"SELECT status, error_category, rows_staged_total FROM {INGESTION_RUNS_TABLE}"
        ).fetchone()
        assert log_row == ("failed", "missing_required_columns", 0)


def test_corrupted_workbook_and_missing_workbook_handling(tmp_path: Path) -> None:
    corrupt_wb = tmp_path / "corrupt.xlsx"
    corrupt_wb.write_bytes(b"not_an_excel_zip_archive")
    db_path = tmp_path / "corrupt.duckdb"

    with pytest.raises(CorruptedWorkbookError):
        ingest_workbook(corrupt_wb, db_path, verify_checksum=False)

    missing_wb = tmp_path / "does_not_exist.xlsx"
    with pytest.raises(MissingWorkbookError):
        ingest_workbook(missing_wb, db_path, verify_checksum=False)

    assert (
        ingest_main(["--workbook", str(missing_wb), "--duckdb", str(db_path), "--skip-checksum"])
        == 1
    )

    with duckdb_connection(db_path, read_only=True) as conn:
        statuses = conn.execute(
            f"SELECT status, error_category FROM {INGESTION_RUNS_TABLE} ORDER BY started_at_utc"
        ).fetchall()
        assert ("failed", "corrupted_workbook") in statuses
        assert ("failed", "missing_workbook") in statuses
        assert conn.execute(f"SELECT COUNT(*) FROM {RAW_TRANSACTIONS_TABLE}").fetchone() == (0,)


def test_checksum_mismatch_aborts_before_staging_and_preserves_file(tmp_path: Path) -> None:
    s1_rows, s2_rows = _default_fixture_rows()
    wb_path = _create_fixture_workbook(
        tmp_path / "wb.xlsx", sheet1_rows=s1_rows, sheet2_rows=s2_rows
    )
    meta_path = tmp_path / "wb.metadata.json"
    write_metadata(build_source_metadata(wb_path), meta_path)

    # Corrupt workbook bytes after recording metadata (triggers SHA-256 verification error).
    original_bytes = wb_path.read_bytes()
    wb_path.write_bytes(original_bytes + b"\x00")
    db_path = tmp_path / "checksum_fail.duckdb"

    with pytest.raises(ChecksumVerificationError):
        ingest_workbook(wb_path, db_path, metadata_path=meta_path, verify_checksum=True)

    with duckdb_connection(db_path, read_only=True) as conn:
        assert conn.execute(f"SELECT COUNT(*) FROM {RAW_TRANSACTIONS_TABLE}").fetchone() == (0,)
        row = conn.execute(
            f"SELECT status, error_category, checksum_verified FROM {INGESTION_RUNS_TABLE}"
        ).fetchone()
        assert row == ("failed", "checksum_verification_failed", False)


def test_repeat_ingestion_and_transaction_rollback_preserve_valid_state(tmp_path: Path) -> None:
    s1_rows, s2_rows = _default_fixture_rows()
    wb_path = _create_fixture_workbook(
        tmp_path / "repeat.xlsx", sheet1_rows=s1_rows, sheet2_rows=s2_rows
    )
    meta_path = tmp_path / "repeat.metadata.json"
    write_metadata(build_source_metadata(wb_path), meta_path)
    db_path = tmp_path / "repeat.duckdb"

    # Run 1 & Run 2 with different batch sizes -> deterministic identical staged records.
    res1 = ingest_workbook(wb_path, db_path, metadata_path=meta_path, batch_size=2)
    with duckdb_connection(db_path, read_only=True) as conn:
        snapshot1 = conn.execute(
            f"""
            SELECT source_sheet, excel_row, invoice, stock_code, description, quantity,
                   invoice_date, price, customer_id, country
            FROM {RAW_TRANSACTIONS_TABLE}
            ORDER BY source_sheet, excel_row
            """
        ).fetchall()

    res2 = ingest_workbook(wb_path, db_path, metadata_path=meta_path, batch_size=100)
    assert res1.ingestion_run_id != res2.ingestion_run_id
    with duckdb_connection(db_path, read_only=True) as conn:
        snapshot2 = conn.execute(
            f"""
            SELECT source_sheet, excel_row, invoice, stock_code, description, quantity,
                   invoice_date, price, customer_id, country
            FROM {RAW_TRANSACTIONS_TABLE}
            ORDER BY source_sheet, excel_row
            """
        ).fetchall()
        assert snapshot2 == snapshot1
        assert conn.execute(f"SELECT COUNT(*) FROM {RAW_TRANSACTIONS_TABLE}").fetchone() == (7,)

    # Run 3: mid-stream failure in Sheet 2 AFTER Sheet 1 batch has been inserted into transaction!
    bad_s2 = [
        [536365, "85123A", "OK", 1, datetime(2010, 12, 1, 8, 26), 1.0, 13085, "UK"],
        [536366, "85123A", "BAD QTY", "not-an-int", datetime(2010, 12, 2, 9, 0), 1.0, 13085, "UK"],
    ]
    bad_wb = _create_fixture_workbook(
        tmp_path / "mid_fail.xlsx", sheet1_rows=s1_rows, sheet2_rows=bad_s2
    )
    with pytest.raises(InvalidCellTypeError):
        ingest_workbook(bad_wb, db_path, verify_checksum=False, batch_size=2)

    # Transaction rollback must preserve Run 2's 7 rows untouched (zero partial rows from Run 3).
    with duckdb_connection(db_path, read_only=True) as conn:
        snapshot_after_fail = conn.execute(
            f"""
            SELECT source_sheet, excel_row, invoice, stock_code, description, quantity,
                   invoice_date, price, customer_id, country
            FROM {RAW_TRANSACTIONS_TABLE}
            ORDER BY source_sheet, excel_row
            """
        ).fetchall()
        assert snapshot_after_fail == snapshot2
        run_ids_in_rows = conn.execute(
            f"SELECT DISTINCT ingestion_run_id FROM {RAW_TRANSACTIONS_TABLE}"
        ).fetchall()
        assert run_ids_in_rows == [(res2.ingestion_run_id,)]

        runs = conn.execute(
            f"SELECT status, error_category FROM {INGESTION_RUNS_TABLE} ORDER BY started_at_utc"
        ).fetchall()
        assert runs == [
            ("succeeded", None),
            ("succeeded", None),
            ("failed", "invalid_cell_type"),
        ]


def test_sanitize_error_message_redacts_secrets() -> None:
    msg = "Connection failed with api_key=supersecret123 token=abc password: mypass"
    sanitized = sanitize_error_message(msg)
    assert "supersecret123" not in sanitized
    assert "abc" not in sanitized
    assert "mypass" not in sanitized
    assert "[REDACTED]" in sanitized


def test_mixed_decimal_magnitudes_in_single_batch(tmp_path: Path) -> None:
    # Ensure small early prices (e.g. 1.25) followed by large 5-digit prices (38970.00)
    # inside one batch never overflow DuckDB type sniffing.
    s1 = [
        [500001, "85123A", "SMALL", 1, datetime(2010, 5, 1, 10, 0), 1.25, 17850, "UK"],
        [500002, "85123A", "TINY", 1, datetime(2010, 5, 1, 10, 1), 0.001, 17850, "UK"],
        [500003, "M", "Manual", 1, datetime(2010, 5, 1, 10, 2), 38970.0, 17850, "UK"],
    ]
    s2 = [
        [
            "A563186",
            "B",
            "Adjust bad debt",
            1,
            datetime(2011, 8, 12, 14, 51),
            -53594.36,
            None,
            "UK",
        ],
    ]
    wb_path = _create_fixture_workbook(
        tmp_path / "mixed_price.xlsx", sheet1_rows=s1, sheet2_rows=s2
    )
    db_path = tmp_path / "mixed_price.duckdb"

    res = ingest_workbook(wb_path, db_path, verify_checksum=False, batch_size=10)
    assert res.total_rows_staged == 4

    with duckdb_connection(db_path, read_only=True) as conn:
        raw_tbl = qualify_staging_table(conn, RAW_TRANSACTIONS_TABLE)
        prices = [
            row[0]
            for row in conn.execute(
                f"SELECT price FROM {raw_tbl} ORDER BY source_sheet, excel_row"
            ).fetchall()
        ]
        assert prices == [
            Decimal("1.2500"),
            Decimal("0.0010"),
            Decimal("38970.0000"),
            Decimal("-53594.3600"),
        ]


@pytest.mark.parametrize(
    ("raw_val", "expected"),
    [
        (None, None),
        (0, Decimal("0.0000")),
        (1.23000, Decimal("1.2300")),
        (Decimal("1.23000"), Decimal("1.2300")),
        (0.001, Decimal("0.0010")),
        (38970, Decimal("38970.0000")),
        (-53594.36, Decimal("-53594.3600")),
    ],
)
def test_as_optional_decimal_accepts_valid_values_without_drift(
    raw_val: object, expected: Decimal | None
) -> None:
    result = _as_optional_decimal(raw_val, sheet="Year 2009-2010", excel_row=2, column="Price")
    assert result == expected


@pytest.mark.parametrize(
    "bad_val",
    [
        1.23456,
        Decimal("1.23456"),
        0.00005,
        Decimal("0.00005"),
        1e14,
        -1e14,
        1e50,
        Decimal("1e50"),
        float("nan"),
        float("inf"),
        True,
    ],
)
def test_as_optional_decimal_rejects_excess_precision_and_overflow(bad_val: object) -> None:
    with pytest.raises(InvalidCellTypeError) as exc_info:
        _as_optional_decimal(bad_val, sheet="Year 2010-2011", excel_row=15, column="Price")
    msg = str(exc_info.value)
    assert "Year 2010-2011" in msg
    assert "row 15" in msg
    assert "'Price'" in msg


@pytest.mark.parametrize("bad_price", [1.23456, 0.00005, 1e14])
def test_invalid_price_precision_rolls_back_and_preserves_prior_dataset(
    tmp_path: Path, bad_price: float
) -> None:
    s1_valid, s2_valid = _default_fixture_rows()
    valid_wb = _create_fixture_workbook(
        tmp_path / "valid.xlsx", sheet1_rows=s1_valid, sheet2_rows=s2_valid
    )
    db_path = tmp_path / "rollback_price.duckdb"

    first_run = ingest_workbook(valid_wb, db_path, verify_checksum=False, batch_size=2)
    with duckdb_connection(db_path, read_only=True) as conn:
        raw_tbl = qualify_staging_table(conn, RAW_TRANSACTIONS_TABLE)
        prior_snapshot = conn.execute(
            f"""
            SELECT source_sheet, excel_row, price
            FROM {raw_tbl}
            ORDER BY source_sheet, excel_row
            """
        ).fetchall()

    bad_s2 = [
        [536365, "85123A", "VALID LINE", 1, datetime(2010, 12, 1, 8, 26), 1.23000, 13085, "UK"],
        [536366, "85123A", "BAD PRICE", 1, datetime(2010, 12, 2, 9, 0), bad_price, 13085, "UK"],
    ]
    bad_wb = _create_fixture_workbook(
        tmp_path / "bad_price.xlsx", sheet1_rows=s1_valid, sheet2_rows=bad_s2
    )

    with pytest.raises(InvalidCellTypeError):
        ingest_workbook(bad_wb, db_path, verify_checksum=False, batch_size=2)

    with duckdb_connection(db_path, read_only=True) as conn:
        raw_tbl = qualify_staging_table(conn, RAW_TRANSACTIONS_TABLE)
        runs_tbl = qualify_staging_table(conn, INGESTION_RUNS_TABLE)
        after_snapshot = conn.execute(
            f"""
            SELECT source_sheet, excel_row, price
            FROM {raw_tbl}
            ORDER BY source_sheet, excel_row
            """
        ).fetchall()
        assert after_snapshot == prior_snapshot
        assert conn.execute(f"SELECT DISTINCT ingestion_run_id FROM {raw_tbl}").fetchall() == [
            (first_run.ingestion_run_id,)
        ]
        assert conn.execute(
            f"SELECT status, error_category, rows_staged_total FROM {runs_tbl} "
            "ORDER BY started_at_utc"
        ).fetchall() == [
            ("succeeded", None, 7),
            ("failed", "invalid_cell_type", 0),
        ]
