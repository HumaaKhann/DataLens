"""Deterministic tests for official dataset download and checksum/metadata verification."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import httpx
import openpyxl
import pytest

from backend.pipeline.download import (
    EXPECTED_HEADERS,
    EXPECTED_SHEETS,
    EXPECTED_WORKBOOK_FILENAME,
    DownloadValidationError,
    download_dataset,
)
from backend.pipeline.download import (
    main as download_main,
)
from backend.pipeline.verify import (
    build_source_metadata,
    compute_sha256,
    read_metadata,
    verify_workbook_against_metadata,
    write_metadata,
)
from backend.pipeline.verify import (
    main as verify_main,
)


def _build_valid_workbook_bytes(
    *,
    sheets: tuple[str, ...] = EXPECTED_SHEETS,
    headers: tuple[str, ...] = EXPECTED_HEADERS,
) -> bytes:
    """Create a minimal valid Excel workbook matching Online Retail II sheet/column layout."""
    wb = openpyxl.Workbook()
    first = wb.active
    assert first is not None
    first.title = sheets[0]
    first.append(list(headers))
    first.append(
        [536365, "85123A", "SAMPLE ITEM", 2, "2010-12-01 08:26:00", 2.55, 17850, "United Kingdom"]
    )
    for extra_sheet in sheets[1:]:
        ws = wb.create_sheet(title=extra_sheet)
        ws.append(list(headers))
        ws.append(
            [536366, "22633", "OTHER ITEM", 1, "2010-12-01 08:28:00", 1.85, 17850, "United Kingdom"]
        )

    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def _wrap_in_zip(member_name: str, payload: bytes) -> bytes:
    """Create an in-memory ZIP archive containing a single file entry."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(member_name, payload)
    return buf.getvalue()


def _mock_client(handler: httpx.MockTransport | object) -> httpx.Client:
    if isinstance(handler, httpx.BaseTransport):
        return httpx.Client(transport=handler)
    return httpx.Client(transport=httpx.MockTransport(handler))  # type: ignore[arg-type]


def test_compute_sha256_and_metadata_roundtrip(tmp_path: Path) -> None:
    wb_bytes = _build_valid_workbook_bytes()
    wb_path = tmp_path / "online_retail_II.xlsx"
    wb_path.write_bytes(wb_bytes)
    meta_path = tmp_path / "metadata" / "online_retail_II.metadata.json"

    meta = build_source_metadata(wb_path, retrieval_timestamp_utc="2026-11-26T12:00:00+00:00")
    written = write_metadata(meta, meta_path)
    loaded = read_metadata(written)

    assert loaded.official_source_metadata.doi == "10.24432/C5CG6D"
    assert loaded.official_source_metadata.license == "CC BY 4.0"
    assert loaded.official_source_metadata.official_checksum_published is False
    assert loaded.local_verification_metadata.file_size_bytes == len(wb_bytes)
    assert loaded.local_verification_metadata.checksum_value == compute_sha256(wb_path)
    assert loaded.local_verification_metadata.checksum_origin == "locally_calculated"

    with pytest.raises(FileExistsError):
        write_metadata(meta, meta_path, overwrite=False)

    write_metadata(meta, meta_path, overwrite=True)


def test_verify_detects_pass_size_mismatch_and_sha256_tamper(tmp_path: Path) -> None:
    wb_bytes = _build_valid_workbook_bytes()
    wb_path = tmp_path / "online_retail_II.xlsx"
    wb_path.write_bytes(wb_bytes)
    meta_path = tmp_path / "online_retail_II.metadata.json"

    meta = build_source_metadata(wb_path)
    write_metadata(meta, meta_path)

    ok_result = verify_workbook_against_metadata(wb_path, meta_path)
    assert ok_result.passed is True
    assert ok_result.actual_size_bytes == len(wb_bytes)
    assert verify_main(["--check", "--workbook", str(wb_path), "--metadata", str(meta_path)]) == 0

    # Same byte size, flipped last byte -> SHA-256 mismatch only.
    flipped = bytearray(wb_bytes)
    flipped[-1] ^= 0xFF
    wb_path.write_bytes(bytes(flipped))
    hash_fail = verify_workbook_against_metadata(wb_path, meta_path)
    assert hash_fail.passed is False
    assert "SHA-256 mismatch" in hash_fail.message
    assert verify_main(["--check", "--workbook", str(wb_path), "--metadata", str(meta_path)]) == 1

    # Different byte length -> size + SHA-256 mismatch.
    wb_path.write_bytes(wb_bytes + b"extra")
    size_fail = verify_workbook_against_metadata(wb_path, meta_path)
    assert size_fail.passed is False
    assert "size mismatch" in size_fail.message


def test_download_valid_zip_and_overwrite_protection(tmp_path: Path) -> None:
    wb_bytes = _build_valid_workbook_bytes()
    zip_bytes = _wrap_in_zip(EXPECTED_WORKBOOK_FILENAME, wb_bytes)
    dest = tmp_path / "staged" / "online_retail_II.xlsx"
    meta_out = tmp_path / "metadata" / "online_retail_II.metadata.json"

    def handler(request: httpx.Request) -> httpx.Response:
        # Simulate UCI chunked ZIP response without Content-Length or Content-Type.
        return httpx.Response(200, content=zip_bytes)

    with _mock_client(handler) as client:
        saved = download_dataset(
            dest,
            write_metadata_file=True,
            metadata_path=meta_out,
            client=client,
        )

    assert saved == dest.resolve()
    assert dest.read_bytes() == wb_bytes
    assert meta_out.is_file()
    assert verify_workbook_against_metadata(dest, meta_out).passed is True

    # Default overwrite protection must refuse before downloading.
    def fail_if_called(request: httpx.Request) -> httpx.Response:
        raise AssertionError(
            "HTTP download must not start when destination exists and overwrite=False"
        )

    with _mock_client(fail_if_called) as client:
        with pytest.raises(FileExistsError):
            download_dataset(dest, overwrite=False, client=client)

    # Explicit --overwrite replaces cleanly.
    with _mock_client(handler) as client:
        replaced = download_dataset(
            dest,
            overwrite=True,
            write_metadata_file=True,
            metadata_path=meta_out,
            client=client,
        )
    assert replaced == dest.resolve()


@pytest.mark.parametrize(
    ("response_factory", "expected_substr"),
    [
        (
            lambda req: httpx.Response(
                200,
                headers={"content-type": "text/html"},
                content=b"<html><body>Not a zip</body></html>",
            ),
            "Unexpected non-binary Content-Type",
        ),
        (
            lambda req: httpx.Response(200, content=b"<!DOCTYPE html><html>error</html>"),
            "looks like HTML/JSON error content",
        ),
        (
            lambda req: httpx.Response(200, content=b"NOTPK12345"),
            "magic bytes",
        ),
        (
            lambda req: httpx.Response(200, content=b""),
            r"empty \(0 bytes\)",
        ),
        (
            lambda req: httpx.Response(
                200, headers={"content-length": "9999"}, content=b"PK\x03\x04short"
            ),
            "Incomplete download",
        ),
        (
            lambda req: httpx.Response(
                200,
                content=_wrap_in_zip("wrong_name.txt", b"hello"),
            ),
            "does not contain 'online_retail_II.xlsx'",
        ),
        (
            lambda req: httpx.Response(
                200,
                content=_wrap_in_zip(
                    EXPECTED_WORKBOOK_FILENAME,
                    _build_valid_workbook_bytes(sheets=("SheetOnly",)),
                ),
            ),
            "missing expected worksheet",
        ),
        (
            lambda req: httpx.Response(
                200,
                content=_wrap_in_zip(
                    EXPECTED_WORKBOOK_FILENAME,
                    _build_valid_workbook_bytes(headers=("Bad1", "Bad2")),
                ),
            ),
            "header mismatch",
        ),
    ],
)
def test_download_rejects_invalid_payloads_and_cleans_temp_files(
    tmp_path: Path,
    response_factory: object,
    expected_substr: str,
) -> None:
    dest = tmp_path / "dl" / "online_retail_II.xlsx"

    with _mock_client(response_factory) as client:
        with pytest.raises(DownloadValidationError, match=expected_substr):
            download_dataset(dest, client=client)

    assert not dest.exists()
    leftover = list((tmp_path / "dl").iterdir())
    assert leftover == []


def test_download_handles_corrupt_zip_network_errors_and_low_disk_space(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    dest = tmp_path / "net" / "online_retail_II.xlsx"

    # Corrupt ZIP (valid PK header, invalid central directory).
    with _mock_client(
        lambda req: httpx.Response(200, content=b"PK\x03\x04corrupt_zip_body")
    ) as client:
        with pytest.raises(DownloadValidationError, match="not a valid ZIP archive"):
            download_dataset(dest, client=client)

    # HTTP 500 error.
    with _mock_client(lambda req: httpx.Response(500, text="Internal Server Error")) as client:
        with pytest.raises(httpx.HTTPStatusError):
            download_dataset(dest, client=client)

    # Connection timeout / network error.
    def timeout_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=req)

    with _mock_client(timeout_handler) as client:
        with pytest.raises(httpx.ReadTimeout):
            download_dataset(dest, client=client)

    # Insufficient disk space check.
    class _LowDisk:
        total = 1000
        used = 999
        free = 1024

    monkeypatch.setattr("backend.pipeline.download.shutil.disk_usage", lambda _path: _LowDisk())
    with pytest.raises(OSError, match="Insufficient disk space"):
        download_dataset(
            dest, client=_mock_client(lambda req: httpx.Response(200, content=b"PK\x03\x04"))
        )


def test_download_direct_xlsx_and_cli_overwrite_refusal(tmp_path: Path) -> None:
    wb_bytes = _build_valid_workbook_bytes()
    dest = tmp_path / "direct" / "online_retail_II.xlsx"

    with _mock_client(lambda req: httpx.Response(200, content=wb_bytes)) as client:
        saved = download_dataset(dest, client=client)

    assert saved == dest.resolve()
    assert dest.read_bytes() == wb_bytes
    assert download_main(["--destination", str(dest)]) == 1
