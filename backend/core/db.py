"""DuckDB connection management for DataLens."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import duckdb

from backend.core.config import Settings, get_settings


def connect_duckdb(
    db_path: Path | str | None = None,
    *,
    read_only: bool = False,
    settings: Settings | None = None,
) -> duckdb.DuckDBPyConnection:
    """Open a DuckDB connection on demand without holding import-time state."""
    if db_path is None:
        cfg = settings or get_settings()
        resolved = cfg.resolved_duckdb_path
        target: Path | str = ":memory:" if str(resolved) == ":memory:" else resolved
    elif str(db_path) == ":memory:":
        target = ":memory:"
    else:
        cfg = settings or get_settings()
        target = cfg.resolve_path(Path(db_path))

    if isinstance(target, Path) and str(target) != ":memory:" and not read_only:
        target.parent.mkdir(parents=True, exist_ok=True)

    return duckdb.connect(database=str(target), read_only=read_only)


@contextmanager
def duckdb_connection(
    db_path: Path | str | None = None,
    *,
    read_only: bool = False,
    settings: Settings | None = None,
) -> Iterator[duckdb.DuckDBPyConnection]:
    """Context manager guaranteeing clean DuckDB connection closure."""
    conn = connect_duckdb(db_path=db_path, read_only=read_only, settings=settings)
    try:
        yield conn
    finally:
        conn.close()
