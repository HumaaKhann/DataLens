"""Shared application settings for DataLens backend and pipeline."""

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
MAX_ALLOWED_QUERY_ROWS = 50_000


class Settings(BaseSettings):
    """Environment-driven configuration with safe local defaults."""

    model_config = SettingsConfigDict(
        env_prefix="DATALENS_",
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "DataLens API"
    app_version: str = "0.1.0"
    env: str = "development"

    api_host: str = "127.0.0.1"
    api_port: int = 8000
    api_prefix: str = "/api/v1"
    cors_origins: list[str] = ["http://127.0.0.1:5173", "http://localhost:5173"]
    default_max_query_rows: int = Field(
        default=5000,
        ge=1,
        le=MAX_ALLOWED_QUERY_ROWS,
        description="Upper row cap applied to list/timeseries API repository queries (1..50000).",
    )

    raw_xlsx_path: Path = Path("data/raw/online_retail_II.xlsx")
    metadata_path: Path = Path("data/metadata/online_retail_II.metadata.json")
    processed_dir: Path = Path("data/processed")
    marts_dir: Path = Path("data/marts")
    duckdb_path: Path = Path("data/marts/datalens.duckdb")

    def resolve_path(self, path: Path) -> Path:
        """Resolve repository-relative paths without hard-coding user directories."""
        if str(path) == ":memory:" or path.is_absolute():
            return path
        return REPO_ROOT / path

    @property
    def resolved_raw_xlsx_path(self) -> Path:
        return self.resolve_path(self.raw_xlsx_path)

    @property
    def resolved_metadata_path(self) -> Path:
        return self.resolve_path(self.metadata_path)

    @property
    def resolved_duckdb_path(self) -> Path:
        return self.resolve_path(self.duckdb_path)


def get_settings() -> Settings:
    """Return a fresh Settings instance reflecting current environment variables."""
    return Settings()
