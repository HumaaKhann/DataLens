"""Checksum calculation, source provenance metadata, and integrity verification."""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from backend.core.config import REPO_ROOT, get_settings

OFFICIAL_DATASET_TITLE = "Online Retail II"
OFFICIAL_SOURCE_ORGANIZATION = "UCI Machine Learning Repository"
OFFICIAL_CREATOR = "Daqing Chen"
OFFICIAL_DOI = "10.24432/C5CG6D"
OFFICIAL_LICENSE = "CC BY 4.0"
OFFICIAL_SOURCE_PAGE_URL = "https://archive.ics.uci.edu/dataset/502/online+retail+ii"
OFFICIAL_ARCHIVE_URL = "https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip"


class OfficialSourceMetadata(BaseModel):
    """Authoritative dataset facts verified against the UCI repository."""

    dataset_title: str = OFFICIAL_DATASET_TITLE
    source_organization: str = OFFICIAL_SOURCE_ORGANIZATION
    creator: str = OFFICIAL_CREATOR
    doi: str = OFFICIAL_DOI
    license: str = OFFICIAL_LICENSE
    source_page_url: str = OFFICIAL_SOURCE_PAGE_URL
    archive_download_url: str = OFFICIAL_ARCHIVE_URL
    official_checksum_published: Literal[False] = False
    official_checksum_note: str = (
        "UCI Machine Learning Repository does not publish an official MD5, SHA-1, or "
        "SHA-256 checksum for this dataset."
    )


class LocalVerificationMetadata(BaseModel):
    """Locally measured file properties and SHA-256 digest."""

    filename: str
    relative_path: str
    file_size_bytes: int = Field(ge=0)
    checksum_algorithm: Literal["sha256"] = "sha256"
    checksum_value: str = Field(min_length=64, max_length=64)
    checksum_origin: Literal["locally_calculated"] = "locally_calculated"
    verification_timestamp_utc: str
    retrieval_timestamp_utc: str | None = None
    file_mtime_utc: str


class VerificationScope(BaseModel):
    """Explicit statement of what a locally calculated SHA-256 does and does not prove."""

    verifies: str = (
        "Bit-for-bit local integrity and byte-size consistency of the workbook against the "
        "locally recorded SHA-256 digest after retrieval."
    )
    does_not_verify: str = (
        "Cryptographic origin authenticity or absence of upstream tampering prior to local "
        "capture, because UCI does not publish an official checksum."
    )


class SourceMetadata(BaseModel):
    """Structured provenance and integrity metadata for the raw Online Retail II workbook."""

    schema_version: str = "1.0"
    official_source_metadata: OfficialSourceMetadata
    local_verification_metadata: LocalVerificationMetadata
    verification_scope_and_limitations: VerificationScope


class VerificationResult(BaseModel):
    """Outcome of checking a local workbook against recorded metadata."""

    passed: bool
    workbook_path: str
    metadata_path: str
    expected_size_bytes: int
    actual_size_bytes: int
    expected_sha256: str
    actual_sha256: str
    checksum_origin: str
    message: str


def compute_sha256(file_path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Calculate the SHA-256 hex digest of a file in streaming chunks."""
    if not file_path.is_file():
        raise FileNotFoundError(f"Workbook file not found: {file_path}")
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def _format_relative_path(path: Path) -> str:
    """Return a POSIX repository-relative path when inside REPO_ROOT, else filename."""
    resolved = path.resolve()
    try:
        return resolved.relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return resolved.name


def build_source_metadata(
    workbook_path: Path,
    *,
    retrieval_timestamp_utc: str | None = None,
    source_page_url: str = OFFICIAL_SOURCE_PAGE_URL,
    archive_download_url: str = OFFICIAL_ARCHIVE_URL,
) -> SourceMetadata:
    """Build structured provenance metadata by inspecting an existing local workbook."""
    if not workbook_path.is_file():
        raise FileNotFoundError(f"Workbook file not found: {workbook_path}")

    stat = workbook_path.stat()
    sha256_hex = compute_sha256(workbook_path)
    now_utc = datetime.now(tz=UTC).replace(microsecond=0).isoformat()
    mtime_utc = datetime.fromtimestamp(stat.st_mtime, tz=UTC).replace(microsecond=0).isoformat()

    return SourceMetadata(
        official_source_metadata=OfficialSourceMetadata(
            source_page_url=source_page_url,
            archive_download_url=archive_download_url,
        ),
        local_verification_metadata=LocalVerificationMetadata(
            filename=workbook_path.name,
            relative_path=_format_relative_path(workbook_path),
            file_size_bytes=stat.st_size,
            checksum_value=sha256_hex,
            verification_timestamp_utc=now_utc,
            retrieval_timestamp_utc=retrieval_timestamp_utc,
            file_mtime_utc=mtime_utc,
        ),
        verification_scope_and_limitations=VerificationScope(),
    )


def write_metadata(
    metadata: SourceMetadata,
    output_path: Path,
    *,
    overwrite: bool = False,
) -> Path:
    """Atomically write structured metadata JSON without overwriting unless requested."""
    if output_path.exists() and not overwrite:
        raise FileExistsError(
            f"Metadata file already exists at {output_path}. Pass --overwrite to replace it."
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = metadata.model_dump_json(indent=2) + "\n"
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=output_path.parent,
            prefix=f".{output_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp_file:
            tmp_path = Path(tmp_file.name)
            tmp_file.write(payload)
        os.replace(tmp_path, output_path)
        tmp_path = None
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

    return output_path


def read_metadata(metadata_path: Path) -> SourceMetadata:
    """Read and validate source metadata JSON from disk."""
    if not metadata_path.is_file():
        raise FileNotFoundError(f"Metadata file not found: {metadata_path}")
    return SourceMetadata.model_validate_json(metadata_path.read_text(encoding="utf-8"))


def verify_workbook_against_metadata(
    workbook_path: Path,
    metadata_path: Path,
) -> VerificationResult:
    """Check local workbook size and SHA-256 against stored metadata."""
    meta = read_metadata(metadata_path)
    if not workbook_path.is_file():
        raise FileNotFoundError(f"Workbook file not found: {workbook_path}")

    actual_size = workbook_path.stat().st_size
    actual_sha256 = compute_sha256(workbook_path)
    expected_size = meta.local_verification_metadata.file_size_bytes
    expected_sha256 = meta.local_verification_metadata.checksum_value

    size_ok = actual_size == expected_size
    hash_ok = actual_sha256.lower() == expected_sha256.lower()
    passed = size_ok and hash_ok

    if passed:
        msg = (
            f"Integrity check PASSED: {workbook_path.name} matches locally calculated SHA-256 "
            f"({actual_sha256}) and size ({actual_size} bytes)."
        )
    else:
        diffs: list[str] = []
        if not size_ok:
            diffs.append(f"size mismatch (expected {expected_size}, got {actual_size})")
        if not hash_ok:
            diffs.append(f"SHA-256 mismatch (expected {expected_sha256}, got {actual_sha256})")
        msg = f"Integrity check FAILED for {workbook_path.name}: {'; '.join(diffs)}."

    return VerificationResult(
        passed=passed,
        workbook_path=str(workbook_path),
        metadata_path=str(metadata_path),
        expected_size_bytes=expected_size,
        actual_size_bytes=actual_size,
        expected_sha256=expected_sha256,
        actual_sha256=actual_sha256,
        checksum_origin=meta.local_verification_metadata.checksum_origin,
        message=msg,
    )


def _build_parser() -> argparse.ArgumentParser:
    settings = get_settings()
    parser = argparse.ArgumentParser(
        prog="python -m backend.pipeline.verify",
        description=(
            "Calculate locally verified SHA-256/size metadata or verify the Online Retail II "
            "workbook against recorded metadata under data/metadata/."
        ),
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check",
        action="store_true",
        help="Verify the workbook against existing metadata (default).",
    )
    mode.add_argument(
        "--record",
        action="store_true",
        help="Calculate SHA-256 and file size and write structured metadata JSON.",
    )
    parser.add_argument(
        "--workbook",
        type=Path,
        default=settings.resolved_raw_xlsx_path,
        help="Path to the Excel workbook (default: DATALENS_RAW_XLSX_PATH).",
    )
    parser.add_argument(
        "--metadata",
        type=Path,
        default=settings.resolved_metadata_path,
        help=(
            "Path to the metadata JSON file "
            "(default: data/metadata/online_retail_II.metadata.json)."
        ),
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Allow replacing an existing metadata file when used with --record.",
    )
    parser.add_argument(
        "--retrieval-timestamp",
        type=str,
        default=None,
        help="Optional UTC ISO-8601 retrieval timestamp when recording a newly downloaded file.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    settings = get_settings()
    workbook_path = settings.resolve_path(args.workbook)
    metadata_path = settings.resolve_path(args.metadata)

    try:
        if args.record:
            meta = build_source_metadata(
                workbook_path,
                retrieval_timestamp_utc=args.retrieval_timestamp,
            )
            written = write_metadata(meta, metadata_path, overwrite=args.overwrite)
            print(
                f"Recorded locally calculated metadata at {written} "
                f"(size={meta.local_verification_metadata.file_size_bytes} bytes, "
                f"sha256={meta.local_verification_metadata.checksum_value})."
            )
            print(f"Note: {meta.official_source_metadata.official_checksum_note}")
            return 0

        result = verify_workbook_against_metadata(workbook_path, metadata_path)
        print(result.message)
        print(f"Checksum origin: {result.checksum_origin} (not publisher-signed).")
        return 0 if result.passed else 1
    except (FileNotFoundError, FileExistsError, ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
