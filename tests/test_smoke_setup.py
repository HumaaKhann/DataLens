"""Phase 1 smoke tests for repository layout, raw dataset presence, and environment imports."""

from importlib import import_module
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_required_directories_and_raw_workbook_exist() -> None:
    expected_paths = [
        REPO_ROOT / "backend" / "app" / "__init__.py",
        REPO_ROOT / "backend" / "app" / "main.py",
        REPO_ROOT / "backend" / "app" / "routers" / "health.py",
        REPO_ROOT / "backend" / "core" / "config.py",
        REPO_ROOT / "backend" / "core" / "db.py",
        REPO_ROOT / "backend" / "pipeline" / "__init__.py",
        REPO_ROOT / "frontend" / "README.md",
        REPO_ROOT / "frontend" / "package.json",
        REPO_ROOT / "frontend" / "tsconfig.json",
        REPO_ROOT / "frontend" / "vite.config.ts",
        REPO_ROOT / "data" / "raw" / "online_retail_II.xlsx",
        REPO_ROOT / "data" / "metadata",
        REPO_ROOT / "data" / "processed",
        REPO_ROOT / "data" / "marts",
        REPO_ROOT / "docs" / "project_charter.md",
        REPO_ROOT / "docs" / "research" / "dataset_card.md",
        REPO_ROOT / "docs" / "research" / "initial_data_quality_audit.md",
        REPO_ROOT / "docs" / "methodology" / "cleaning_policy.md",
        REPO_ROOT / "docs" / "decisions" / "ADR-001-architecture.md",
        REPO_ROOT / "docs" / "decisions" / "ADR-002-analytics-lenses.md",
        REPO_ROOT / "docs" / "roadmap_progress.md",
        REPO_ROOT / "README.md",
        REPO_ROOT / ".gitignore",
        REPO_ROOT / ".env.example",
        REPO_ROOT / "pyproject.toml",
        REPO_ROOT / "requirements.txt",
    ]
    for path in expected_paths:
        assert path.exists(), f"Expected path missing: {path}"


def test_core_dependencies_import() -> None:
    for pkg in (
        "pandas",
        "numpy",
        "duckdb",
        "openpyxl",
        "fastapi",
        "pydantic",
        "pydantic_settings",
        "uvicorn",
        "httpx",
        "sklearn",
        "pytest",
    ):
        mod = import_module(pkg)
        assert mod is not None
