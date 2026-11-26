"""Safe, read-only-protecting official dataset downloader for UCI Online Retail II."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import httpx
import openpyxl

from backend.core.config import get_settings
from backend.pipeline.verify import (
    OFFICIAL_ARCHIVE_URL,
    build_source_metadata,
    write_metadata,
)

EXPECTED_WORKBOOK_FILENAME = "online_retail_II.xlsx"
EXPECTED_SHEETS = ("Year 2009-2010", "Year 2010-2011")
EXPECTED_HEADERS = (
    "Invoice",
    "StockCode",
    "Description",
    "Quantity",
    "InvoiceDate",
    "Price",
    "Customer ID",
    "Country",
)
# Conservative disk-space floor when the server uses chunked encoding without Content-Length.
MIN_FREE_BYTES_UNKNOWN_LENGTH = 100 * 1024 * 1024


class DownloadValidationError(RuntimeError):
    """Raised when a downloaded payload fails HTTP, archive, or workbook validation."""


def _ensure_sufficient_disk_space(target_dir: Path, required_bytes: int | None) -> None:
    """Verify sufficient free space exists on the target filesystem before downloading."""
    target_dir.mkdir(parents=True, exist_ok=True)
    free_bytes = shutil.disk_usage(target_dir).free
    # Account for both archive and extracted workbook (~2.2x) when Content-Length is known.
    needed = (
        int(required_bytes * 2.5) if required_bytes is not None else MIN_FREE_BYTES_UNKNOWN_LENGTH
    )
    if free_bytes < needed:
        raise OSError(
            f"Insufficient disk space in {target_dir}: "
            f"{free_bytes:,} bytes free, at least {needed:,} bytes required."
        )


def _validate_excel_workbook(xlsx_path: Path) -> None:
    """Verify the file opens as a genuine Online Retail II Excel workbook."""
    wb = None
    try:
        wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
        if not wb.sheetnames:
            raise DownloadValidationError("Downloaded workbook contains no worksheets.")
        for expected_sheet in EXPECTED_SHEETS:
            if expected_sheet not in wb.sheetnames:
                raise DownloadValidationError(
                    f"Downloaded workbook missing expected worksheet {expected_sheet!r}; "
                    f"found {wb.sheetnames}."
                )
        first_ws = wb[EXPECTED_SHEETS[0]]
        header_row = next(first_ws.iter_rows(min_row=1, max_row=1, values_only=True), None)
        if header_row is None or tuple(header_row[: len(EXPECTED_HEADERS)]) != EXPECTED_HEADERS:
            raise DownloadValidationError(
                f"Downloaded workbook header mismatch: expected {EXPECTED_HEADERS}, "
                f"got {header_row}."
            )
    except DownloadValidationError:
        raise
    except Exception as exc:
        raise DownloadValidationError(
            f"Downloaded file is not a valid Excel workbook: {exc}"
        ) from exc
    finally:
        if wb is not None:
            wb.close()


def _extract_workbook_from_zip(zip_path: Path, staging_xlsx_path: Path) -> None:
    """Safely extract online_retail_II.xlsx from the downloaded UCI ZIP archive."""
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            bad_member = zf.testzip()
            if bad_member is not None:
                raise DownloadValidationError(f"Corrupted ZIP archive member: {bad_member!r}")
            members = [info for info in zf.infolist() if not info.is_dir()]
            xlsx_members = [
                info
                for info in members
                if Path(info.filename).name.lower() == EXPECTED_WORKBOOK_FILENAME.lower()
            ]
            if not xlsx_members:
                names = [info.filename for info in members]
                raise DownloadValidationError(
                    f"Archive does not contain {EXPECTED_WORKBOOK_FILENAME!r}; found {names}."
                )
            member = xlsx_members[0]
            # Write to staging_xlsx_path directly so member.filename is never used as a target path.
            if member.file_size == 0:
                raise DownloadValidationError("Workbook entry inside ZIP archive is empty.")

            with zf.open(member, "r") as src, staging_xlsx_path.open("wb") as dst:
                shutil.copyfileobj(src, dst, length=1024 * 1024)
    except zipfile.BadZipFile as exc:
        raise DownloadValidationError(f"Downloaded file is not a valid ZIP archive: {exc}") from exc


def download_dataset(
    destination: Path | None = None,
    *,
    source_url: str = OFFICIAL_ARCHIVE_URL,
    overwrite: bool = False,
    timeout: float = 60.0,
    metadata_path: Path | None = None,
    write_metadata_file: bool = False,
    client: httpx.Client | None = None,
) -> Path:
    """Download, validate, and safely stage the official Online Retail II workbook."""
    settings = get_settings()
    dest_path = (
        settings.resolve_path(destination) if destination else settings.resolved_raw_xlsx_path
    )

    if dest_path.exists() and not overwrite:
        raise FileExistsError(
            f"Refusing to overwrite existing file at {dest_path}. "
            "Remove the target or pass --overwrite explicitly."
        )

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    _ensure_sufficient_disk_space(dest_path.parent, required_bytes=None)

    tmp_download: Path | None = None
    tmp_workbook: Path | None = None
    owns_client = client is None
    http_client = client or httpx.Client(timeout=timeout, follow_redirects=True)

    try:
        with tempfile.NamedTemporaryFile(
            dir=dest_path.parent,
            prefix=".download_",
            suffix=".tmp",
            delete=False,
        ) as dl_handle:
            tmp_download = Path(dl_handle.name)

        bytes_downloaded = 0
        with http_client.stream("GET", source_url) as response:
            response.raise_for_status()

            content_type = response.headers.get("content-type", "").lower()
            if content_type.startswith(("text/html", "text/plain", "application/json")):
                raise DownloadValidationError(
                    f"Unexpected non-binary Content-Type {content_type!r} from {source_url}."
                )

            raw_len = response.headers.get("content-length")
            expected_len = int(raw_len) if raw_len and raw_len.isdigit() else None
            if expected_len is not None:
                if expected_len == 0:
                    raise DownloadValidationError("Server returned empty Content-Length (0 bytes).")
                _ensure_sufficient_disk_space(dest_path.parent, required_bytes=expected_len)

            first_chunk_checked = False
            with tmp_download.open("wb") as out_f:
                for chunk in response.iter_bytes(chunk_size=1024 * 1024):
                    if not chunk:
                        continue
                    if not first_chunk_checked:
                        first_chunk_checked = True
                        head = chunk[:64].lstrip().lower()
                        if head.startswith((b"<!doctype", b"<html", b"{")):
                            raise DownloadValidationError(
                                "Downloaded payload looks like HTML/JSON error content, "
                                "not an archive or workbook."
                            )
                        if not chunk.startswith(b"PK\x03\x04"):
                            raise DownloadValidationError(
                                "Downloaded payload does not start with ZIP/XLSX magic bytes "
                                "(PK\\x03\\x04)."
                            )
                    out_f.write(chunk)
                    bytes_downloaded += len(chunk)

        if bytes_downloaded == 0:
            raise DownloadValidationError("Downloaded payload was empty (0 bytes).")

        if expected_len is not None and bytes_downloaded != expected_len:
            raise DownloadValidationError(
                f"Incomplete download: expected {expected_len} bytes, "
                f"received {bytes_downloaded} bytes."
            )

        with tempfile.NamedTemporaryFile(
            dir=dest_path.parent,
            prefix=".workbook_",
            suffix=".tmp.xlsx",
            delete=False,
        ) as wb_handle:
            tmp_workbook = Path(wb_handle.name)

        # UCI serves a ZIP with online_retail_II.xlsx; also allow direct .xlsx if served.
        try:
            with zipfile.ZipFile(tmp_download, "r") as zf_probe:
                names_lower = {Path(n).name.lower() for n in zf_probe.namelist()}
        except zipfile.BadZipFile as exc:
            raise DownloadValidationError(
                f"Downloaded file is not a valid ZIP archive: {exc}"
            ) from exc

        if EXPECTED_WORKBOOK_FILENAME.lower() in names_lower:
            _extract_workbook_from_zip(tmp_download, tmp_workbook)
        elif "[content_types].xml" in names_lower:
            shutil.copyfile(tmp_download, tmp_workbook)
        else:
            raise DownloadValidationError(
                f"Downloaded archive does not contain {EXPECTED_WORKBOOK_FILENAME!r}."
            )

        _validate_excel_workbook(tmp_workbook)

        if dest_path.exists() and not overwrite:
            raise FileExistsError(
                f"Destination {dest_path} appeared during download; aborting without overwrite."
            )

        os.replace(tmp_workbook, dest_path)
        tmp_workbook = None
        retrieved_at = datetime.now(tz=UTC).replace(microsecond=0).isoformat()

        if write_metadata_file:
            meta_target = (
                settings.resolve_path(metadata_path)
                if metadata_path
                else settings.resolved_metadata_path
            )
            meta = build_source_metadata(
                dest_path,
                retrieval_timestamp_utc=retrieved_at,
                archive_download_url=source_url,
            )
            write_metadata(meta, meta_target, overwrite=overwrite)

        return dest_path
    finally:
        if owns_client:
            http_client.close()
        if tmp_download is not None and tmp_download.exists():
            tmp_download.unlink(missing_ok=True)
        if tmp_workbook is not None and tmp_workbook.exists():
            tmp_workbook.unlink(missing_ok=True)


def _build_parser() -> argparse.ArgumentParser:
    settings = get_settings()
    parser = argparse.ArgumentParser(
        prog="python -m backend.pipeline.download",
        description=(
            "Download and validate the official UCI Online Retail II workbook into a staging "
            "or raw-data path without silently overwriting existing files."
        ),
    )
    parser.add_argument(
        "--destination",
        type=Path,
        default=settings.resolved_raw_xlsx_path,
        help="Destination path for online_retail_II.xlsx (default: DATALENS_RAW_XLSX_PATH).",
    )
    parser.add_argument(
        "--url",
        type=str,
        default=OFFICIAL_ARCHIVE_URL,
        help="Official UCI archive download URL.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Allow replacing an existing file at --destination after full validation.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=60.0,
        help="HTTP request/stream timeout in seconds (default: 60.0).",
    )
    parser.add_argument(
        "--write-metadata",
        action="store_true",
        help="Also write locally calculated SHA-256 and provenance JSON metadata.",
    )
    parser.add_argument(
        "--metadata-out",
        type=Path,
        default=settings.resolved_metadata_path,
        help="Destination path for metadata JSON when --write-metadata is passed.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        print(f"Downloading from verified UCI source: {args.url}")
        result_path = download_dataset(
            destination=args.destination,
            source_url=args.url,
            overwrite=args.overwrite,
            timeout=args.timeout,
            metadata_path=args.metadata_out,
            write_metadata_file=args.write_metadata,
        )
        size = result_path.stat().st_size
        print(f"Validated and saved workbook to {result_path} ({size:,} bytes).")
        return 0
    except (
        FileExistsError,
        DownloadValidationError,
        httpx.HTTPError,
        OSError,
    ) as exc:
        print(f"Download aborted: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
