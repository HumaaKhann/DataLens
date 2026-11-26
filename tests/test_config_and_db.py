"""Tests for shared Settings configuration and DuckDB connection helpers."""

from pathlib import Path

import pytest

from backend.core.config import REPO_ROOT, Settings, get_settings
from backend.core.db import duckdb_connection


def test_settings_defaults_are_portable_and_safe() -> None:
    settings = Settings(_env_file=None)

    assert settings.env == "development"
    assert settings.api_host == "127.0.0.1"
    assert settings.api_port == 8000
    assert not settings.raw_xlsx_path.is_absolute()
    assert not settings.metadata_path.is_absolute()
    assert not settings.duckdb_path.is_absolute()
    assert settings.resolved_raw_xlsx_path == REPO_ROOT / "data" / "raw" / "online_retail_II.xlsx"
    assert (
        settings.resolved_metadata_path
        == REPO_ROOT / "data" / "metadata" / "online_retail_II.metadata.json"
    )
    assert settings.resolved_duckdb_path == REPO_ROOT / "data" / "marts" / "datalens.duckdb"


def test_settings_environment_overrides(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    custom_db = tmp_path / "custom.duckdb"
    custom_meta = tmp_path / "custom.metadata.json"
    monkeypatch.setenv("DATALENS_ENV", "staging")
    monkeypatch.setenv("DATALENS_API_PORT", "9001")
    monkeypatch.setenv("DATALENS_DUCKDB_PATH", str(custom_db))
    monkeypatch.setenv("DATALENS_METADATA_PATH", str(custom_meta))

    settings = get_settings()

    assert settings.env == "staging"
    assert settings.api_port == 9001
    assert settings.resolved_duckdb_path == custom_db
    assert settings.resolved_metadata_path == custom_meta


def test_settings_env_file_anchored_to_repo_root_independent_of_cwd(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert Settings.model_config.get("env_file") == REPO_ROOT / ".env"

    # A decoy .env in a different working directory must not be loaded by default.
    (tmp_path / ".env").write_text("DATALENS_ENV=decoy_from_cwd\n", encoding="utf-8")
    monkeypatch.delenv("DATALENS_ENV", raising=False)
    monkeypatch.chdir(tmp_path)

    settings = get_settings()
    assert settings.env == "development"


def test_env_vars_override_env_file_independent_of_cwd(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    custom_env = tmp_path / "custom.env"
    custom_env.write_text(
        "DATALENS_ENV=from_env_file\nDATALENS_API_PORT=8111\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATALENS_ENV", "from_os_env")
    monkeypatch.delenv("DATALENS_API_PORT", raising=False)

    settings = Settings(_env_file=custom_env)
    assert settings.env == "from_os_env"
    assert settings.api_port == 8111


def test_duckdb_connection_in_memory_query() -> None:
    with duckdb_connection(":memory:") as conn:
        row = conn.execute("SELECT 1 AS ok, 'datalens' AS project").fetchone()

    assert row == (1, "datalens")


def test_duckdb_connection_in_memory_from_settings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DATALENS_DUCKDB_PATH", ":memory:")
    monkeypatch.chdir(tmp_path)

    settings = get_settings()
    assert settings.resolved_duckdb_path == Path(":memory:")

    with duckdb_connection(settings=settings) as conn:
        row = conn.execute("SELECT 1 AS ok, 'from_settings' AS source").fetchone()

    assert row == (1, "from_settings")
    assert not (tmp_path / ":memory:").exists()
    assert not (REPO_ROOT / ":memory:").exists()


def test_duckdb_connection_file_backed_in_temp_dir(tmp_path: Path) -> None:
    db_file = tmp_path / "nested" / "smoke.duckdb"
    assert not db_file.exists()

    with duckdb_connection(db_file) as conn:
        result = conn.execute("SELECT 42 AS answer").fetchone()

    assert result == (42,)
    assert db_file.exists()


def test_duckdb_connection_closes_cleanly_on_error(tmp_path: Path) -> None:
    db_file = tmp_path / "locked.duckdb"
    with pytest.raises(RuntimeError, match="boom"):
        with duckdb_connection(db_file) as conn:
            conn.execute("CREATE TABLE t (x INTEGER)")
            raise RuntimeError("boom")

    # Re-opening in read_only mode proves no stale lock or unclosed connection remains.
    with duckdb_connection(db_file, read_only=True) as ro_conn:
        assert ro_conn.execute("SELECT COUNT(*) FROM t").fetchone() == (0,)
