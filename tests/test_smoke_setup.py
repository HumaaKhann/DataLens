"""Repository contract and data-integrity invariant tests."""

from __future__ import annotations

import openpyxl

from backend.core.config import REPO_ROOT, Settings
from backend.pipeline.download import EXPECTED_HEADERS, EXPECTED_SHEETS
from backend.pipeline.verify import read_metadata, verify_workbook_against_metadata


def test_raw_workbook_schema_and_metadata_integrity() -> None:
    """Verify the raw workbook headers/sheets match schema and recorded SHA-256 metadata."""
    settings = Settings(_env_file=None)
    raw_path = settings.resolved_raw_xlsx_path
    meta_path = settings.resolved_metadata_path

    metadata = read_metadata(meta_path)
    assert metadata.official_source_metadata.doi == "10.24432/C5CG6D"
    assert metadata.official_source_metadata.license == "CC BY 4.0"
    assert metadata.official_source_metadata.official_checksum_published is False
    assert metadata.local_verification_metadata.file_size_bytes == 45_622_278
    assert metadata.local_verification_metadata.checksum_origin == "locally_calculated"

    result = verify_workbook_against_metadata(raw_path, meta_path)
    assert result.passed is True

    wb = openpyxl.load_workbook(raw_path, read_only=True, data_only=True)
    try:
        assert tuple(wb.sheetnames) == EXPECTED_SHEETS
        for sheet_name in EXPECTED_SHEETS:
            header = next(wb[sheet_name].iter_rows(min_row=1, max_row=1, values_only=True), None)
            assert header is not None
            assert tuple(header[: len(EXPECTED_HEADERS)]) == EXPECTED_HEADERS
    finally:
        wb.close()


def test_env_example_keys_match_settings_fields() -> None:
    """Ensure every variable documented in .env.example maps to a Settings field."""
    env_example = REPO_ROOT / ".env.example"
    declared_keys: list[str] = []
    for raw_line in env_example.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        key, _sep, _val = line.partition("=")
        declared_keys.append(key.strip())

    settings_fields = set(Settings.model_fields.keys())
    assert declared_keys, ".env.example must declare configuration keys"
    for key in declared_keys:
        assert key.startswith("DATALENS_"), f"Unexpected prefix in .env.example: {key}"
        field_name = key.removeprefix("DATALENS_").lower()
        assert field_name in settings_fields, f"{key} does not match any Settings field"
