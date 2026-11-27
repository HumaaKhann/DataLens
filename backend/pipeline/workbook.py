"""Read-only Excel workbook validation, source verification, and streaming batch reader."""

from __future__ import annotations

import math
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import openpyxl
from openpyxl.utils.exceptions import InvalidFileException

from backend.pipeline.verify import compute_sha256, verify_workbook_against_metadata

EXPECTED_WORKBOOK_FILENAME = "online_retail_II.xlsx"
EXPECTED_SHEETS: tuple[str, str] = ("Year 2009-2010", "Year 2010-2011")
EXPECTED_HEADERS: tuple[str, ...] = (
    "Invoice",
    "StockCode",
    "Description",
    "Quantity",
    "InvoiceDate",
    "Price",
    "Customer ID",
    "Country",
)


class WorkbookIngestionError(RuntimeError):
    """Base error for source workbook verification, structure, and type failures."""

    category: str = "workbook_error"

    def __init__(self, message: str, *, category: str | None = None) -> None:
        super().__init__(message)
        if category is not None:
            self.category = category


class MissingWorkbookError(WorkbookIngestionError):
    category = "missing_workbook"


class ChecksumVerificationError(WorkbookIngestionError):
    category = "checksum_verification_failed"


class CorruptedWorkbookError(WorkbookIngestionError):
    category = "corrupted_workbook"


class MissingWorksheetError(WorkbookIngestionError):
    category = "missing_worksheet"


class MissingColumnError(WorkbookIngestionError):
    category = "missing_required_columns"


class InvalidCellTypeError(WorkbookIngestionError):
    category = "invalid_cell_type"


class RowCountMismatchError(WorkbookIngestionError):
    category = "row_count_mismatch"


@dataclass(frozen=True)
class SourceVerificationSummary:
    """Verified local file identity and SHA-256 digest before ingestion."""

    workbook_path: Path
    filename: str
    sha256: str
    size_bytes: int
    checksum_verified: bool


@dataclass(frozen=True)
class StagedSourceRow:
    """Normalized-type representation of a single raw Excel row without cleaning mutations."""

    source_sheet: str
    excel_row: int
    invoice: str | None
    stock_code: str | None
    description: str | None
    quantity: int | None
    invoice_date: datetime | None
    price: Decimal | None
    customer_id: int | None
    country: str | None


def verify_source_for_ingestion(
    workbook_path: Path,
    *,
    metadata_path: Path | None = None,
    verify_checksum: bool = True,
) -> SourceVerificationSummary:
    """Verify the raw workbook exists and optionally matches recorded SHA-256 metadata."""
    if not workbook_path.is_file():
        raise MissingWorkbookError(f"Source workbook not found: {workbook_path}")

    size_bytes = workbook_path.stat().st_size
    sha256 = compute_sha256(workbook_path)
    checksum_verified = False

    if verify_checksum:
        if metadata_path is None or not metadata_path.is_file():
            raise ChecksumVerificationError(
                f"Source metadata file not found for pre-ingestion verification: {metadata_path}"
            )
        result = verify_workbook_against_metadata(workbook_path, metadata_path)
        if not result.passed:
            raise ChecksumVerificationError(result.message)
        checksum_verified = True

    return SourceVerificationSummary(
        workbook_path=workbook_path,
        filename=workbook_path.name,
        sha256=sha256,
        size_bytes=size_bytes,
        checksum_verified=checksum_verified,
    )


def _as_raw_text(value: object, *, sheet: str, excel_row: int, column: str) -> str | None:
    """Preserve identifier/text formatting without stripping, casing, or losing NULLs."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise InvalidCellTypeError(
            f"Invalid boolean value in {sheet} row {excel_row} column {column!r}."
        )
    if isinstance(value, str):
        return value
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise InvalidCellTypeError(
                f"Invalid non-finite float in {sheet} row {excel_row} column {column!r}."
            )
        if value.is_integer():
            return str(int(value))
        return str(value)
    return str(value)


def _as_optional_int(value: object, *, sheet: str, excel_row: int, column: str) -> int | None:
    """Convert raw Excel integer cell cleanly while preserving None -> NULL."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise InvalidCellTypeError(
            f"Invalid boolean value in {sheet} row {excel_row} column {column!r}."
        )
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value) or not value.is_integer():
            raise InvalidCellTypeError(
                f"Expected integer value in {sheet} row {excel_row} column {column!r}, "
                f"got {value!r}."
            )
        return int(value)
    raise InvalidCellTypeError(
        f"Expected integer value in {sheet} row {excel_row} column {column!r}, "
        f"got {type(value).__name__}."
    )


def _as_optional_datetime(
    value: object, *, sheet: str, excel_row: int, column: str
) -> datetime | None:
    """Validate Excel InvoiceDate timestamp while preserving NULLs."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None) if value.tzinfo is not None else value
    raise InvalidCellTypeError(
        f"Expected datetime in {sheet} row {excel_row} column {column!r}, got {value!r}."
    )


_PRICE_QUANT = Decimal("0.0001")
_DECIMAL_18_4_LIMIT = Decimal("100000000000000")


def _as_optional_decimal(
    value: object, *, sheet: str, excel_row: int, column: str
) -> Decimal | None:
    """Convert raw numeric price into exact DECIMAL(18,4) without silent rounding."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise InvalidCellTypeError(
            f"Invalid boolean value in {sheet} row {excel_row} column {column!r}."
        )

    if isinstance(value, Decimal):
        if not value.is_finite():
            raise InvalidCellTypeError(
                f"Non-finite decimal in {sheet} row {excel_row} column {column!r}."
            )
        parsed = value
    elif isinstance(value, (int, float)):
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            raise InvalidCellTypeError(
                f"Non-finite price in {sheet} row {excel_row} column {column!r}."
            )
        try:
            parsed = Decimal(str(value))
        except InvalidOperation as exc:
            raise InvalidCellTypeError(
                f"Unparseable decimal price {value!r} in {sheet} row {excel_row} column {column!r}."
            ) from exc
    else:
        raise InvalidCellTypeError(
            f"Expected numeric price in {sheet} row {excel_row} column {column!r}, "
            f"got {type(value).__name__}."
        )

    try:
        quantized = parsed.quantize(_PRICE_QUANT)
    except InvalidOperation as exc:
        raise InvalidCellTypeError(
            f"Price {value!r} cannot fit within DECIMAL(18,4) in {sheet} row {excel_row} "
            f"column {column!r}."
        ) from exc

    if quantized != parsed:
        raise InvalidCellTypeError(
            f"Price {value!r} exceeds 4 meaningful decimal places in {sheet} row {excel_row} "
            f"column {column!r}."
        )

    if abs(quantized) >= _DECIMAL_18_4_LIMIT:
        raise InvalidCellTypeError(
            f"Price {value!r} exceeds DECIMAL(18,4) magnitude limit in {sheet} row {excel_row} "
            f"column {column!r}."
        )

    return quantized


def _validate_workbook_structure(
    wb: openpyxl.Workbook,
    *,
    expected_sheets: tuple[str, ...],
    expected_headers: tuple[str, ...],
) -> None:
    """Ensure all required worksheets and exact header columns exist before reading rows."""
    for sheet_name in expected_sheets:
        if sheet_name not in wb.sheetnames:
            raise MissingWorksheetError(
                f"Required worksheet {sheet_name!r} not found; available sheets: {wb.sheetnames}."
            )

    for sheet_name in expected_sheets:
        ws = wb[sheet_name]
        header_row = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), None)
        if header_row is None:
            raise MissingColumnError(f"Worksheet {sheet_name!r} has no header row.")
        actual_prefix = tuple(header_row[: len(expected_headers)])
        if actual_prefix != expected_headers:
            raise MissingColumnError(
                f"Header mismatch in worksheet {sheet_name!r}: expected {expected_headers}, "
                f"got {header_row!r}."
            )
        extra_non_null = [cell for cell in header_row[len(expected_headers) :] if cell is not None]
        if extra_non_null:
            raise MissingColumnError(
                f"Unexpected extra columns in worksheet {sheet_name!r}: {extra_non_null!r}."
            )


def _convert_excel_row(
    raw_row: tuple[object, ...], *, sheet_name: str, excel_row: int
) -> StagedSourceRow:
    """Map an 8-column Excel tuple into a typed StagedSourceRow."""
    if len(raw_row) < len(EXPECTED_HEADERS):
        padded = raw_row + (None,) * (len(EXPECTED_HEADERS) - len(raw_row))
    else:
        padded = raw_row[: len(EXPECTED_HEADERS)]

    inv_v, sc_v, desc_v, qty_v, dt_v, price_v, cid_v, ctry_v = padded
    return StagedSourceRow(
        source_sheet=sheet_name,
        excel_row=excel_row,
        invoice=_as_raw_text(inv_v, sheet=sheet_name, excel_row=excel_row, column="Invoice"),
        stock_code=_as_raw_text(sc_v, sheet=sheet_name, excel_row=excel_row, column="StockCode"),
        description=_as_raw_text(
            desc_v, sheet=sheet_name, excel_row=excel_row, column="Description"
        ),
        quantity=_as_optional_int(qty_v, sheet=sheet_name, excel_row=excel_row, column="Quantity"),
        invoice_date=_as_optional_datetime(
            dt_v, sheet=sheet_name, excel_row=excel_row, column="InvoiceDate"
        ),
        price=_as_optional_decimal(price_v, sheet=sheet_name, excel_row=excel_row, column="Price"),
        customer_id=_as_optional_int(
            cid_v, sheet=sheet_name, excel_row=excel_row, column="Customer ID"
        ),
        country=_as_raw_text(ctry_v, sheet=sheet_name, excel_row=excel_row, column="Country"),
    )


def stream_workbook_batches(
    workbook_path: Path,
    *,
    expected_sheets: tuple[str, ...] = EXPECTED_SHEETS,
    expected_headers: tuple[str, ...] = EXPECTED_HEADERS,
    batch_size: int = 25_000,
) -> Iterator[tuple[str, list[StagedSourceRow]]]:
    """Validate workbook schema and stream typed row batches in read-only mode."""
    if batch_size <= 0:
        raise ValueError(f"batch_size must be positive, got {batch_size}.")
    if not workbook_path.is_file():
        raise MissingWorkbookError(f"Source workbook not found: {workbook_path}")

    wb = None
    try:
        try:
            wb = openpyxl.load_workbook(workbook_path, read_only=True, data_only=True)
        except (InvalidFileException, zipfile.BadZipFile, KeyError, ValueError, OSError) as exc:
            raise CorruptedWorkbookError(
                f"Unable to open workbook {workbook_path.name}: {exc}"
            ) from exc

        _validate_workbook_structure(
            wb, expected_sheets=expected_sheets, expected_headers=expected_headers
        )

        for sheet_name in expected_sheets:
            ws = wb[sheet_name]
            batch: list[StagedSourceRow] = []
            try:
                for excel_row, raw_row in enumerate(
                    ws.iter_rows(min_row=2, values_only=True), start=2
                ):
                    batch.append(
                        _convert_excel_row(raw_row, sheet_name=sheet_name, excel_row=excel_row)
                    )
                    if len(batch) >= batch_size:
                        yield sheet_name, batch
                        batch = []
            except WorkbookIngestionError:
                raise
            except (zipfile.BadZipFile, KeyError, ValueError, OSError) as exc:
                raise CorruptedWorkbookError(
                    f"Workbook read failed in worksheet {sheet_name!r}: {exc}"
                ) from exc
            except Exception as exc:
                raise CorruptedWorkbookError(
                    f"Corrupted XML/stream in worksheet {sheet_name!r}: {exc}"
                ) from exc

            if batch:
                yield sheet_name, batch
    finally:
        if wb is not None:
            wb.close()
