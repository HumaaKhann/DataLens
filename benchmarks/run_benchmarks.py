"""Task 9.7 reproducible read-only DuckDB & FastAPI performance benchmark suite.

Measures both direct DuckDB query execution (warm in-connection) and complete
per-request FastAPI ASGI execution (including read-only DuckDB connection open/close,
query execution, Pydantic serialization, and JSON response formatting).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import statistics
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

import duckdb
from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.core.config import Settings, get_settings
from backend.core.db import readonly_duckdb_connection


@dataclass(frozen=True)
class BenchmarkMetric:
    """Distribution statistics in milliseconds across repetitions for one operation."""

    layer: str
    operation: str
    runs: int
    min_ms: float
    median_ms: float
    p95_ms: float
    max_ms: float
    mean_ms: float
    stdev_ms: float


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    rank = (pct / 100.0) * (len(sorted_vals) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (rank - lo)


def _measure(
    layer: str,
    operation: str,
    fn: Callable[[], None],
    *,
    warmup: int,
    runs: int,
) -> BenchmarkMetric:
    for _ in range(warmup):
        fn()
    samples_ms: list[float] = []
    for _ in range(runs):
        t0 = time.perf_counter()
        fn()
        samples_ms.append((time.perf_counter() - t0) * 1000.0)
    ordered = sorted(samples_ms)
    return BenchmarkMetric(
        layer=layer,
        operation=operation,
        runs=runs,
        min_ms=round(ordered[0], 3),
        median_ms=round(statistics.median(ordered), 3),
        p95_ms=round(_percentile(ordered, 95.0), 3),
        max_ms=round(ordered[-1], 3),
        mean_ms=round(statistics.fmean(ordered), 3),
        stdev_ms=round(statistics.stdev(ordered) if len(ordered) > 1 else 0.0, 3),
    )


def run_benchmark_suite(
    *,
    duckdb_path: Path | str | None = None,
    warmup: int = 3,
    runs: int = 15,
    settings: Settings | None = None,
) -> dict[str, object]:
    """Execute read-only DuckDB & FastAPI ASGI benchmarks and return structured statistics."""
    cfg = settings or get_settings()
    resolved_db = cfg.resolve_path(Path(duckdb_path)) if duckdb_path else cfg.resolved_duckdb_path
    app_settings = (
        settings
        if settings is not None
        else (Settings(_env_file=None, duckdb_path=resolved_db) if duckdb_path is not None else cfg)
    )

    metrics: list[BenchmarkMetric] = []
    with readonly_duckdb_connection(db_path=resolved_db, settings=app_settings) as conn:
        fact_count = int(conn.execute("SELECT COUNT(*) FROM core.fact_invoice_lines").fetchone()[0])
        cust_count = int(conn.execute("SELECT COUNT(*) FROM core.dim_customer").fetchone()[0])
        prod_count = int(conn.execute("SELECT COUNT(*) FROM core.dim_product").fetchone()[0])
        db_size_mb = round(resolved_db.stat().st_size / (1024 * 1024), 2)

        sql_workloads: list[tuple[str, Callable[[], None]]] = [
            (
                "mart_executive_kpi_summary (1 row)",
                lambda: conn.execute("SELECT * FROM marts.mart_executive_kpi_summary").fetchall(),
            ),
            (
                "mart_commercial_monthly (25 rows)",
                lambda: conn.execute(
                    "SELECT * FROM marts.mart_commercial_monthly ORDER BY period_month"
                ).fetchall(),
            ),
            (
                "mart_commercial_daily (739 rows)",
                lambda: conn.execute(
                    "SELECT * FROM marts.mart_commercial_daily ORDER BY calendar_date"
                ).fetchall(),
            ),
            (
                "mart_cohort_retention_monthly (325 rows)",
                lambda: conn.execute(
                    "SELECT * FROM marts.mart_cohort_retention_monthly"
                ).fetchall(),
            ),
            (
                "mart_rfm_segment_summary (7 rows)",
                lambda: conn.execute("SELECT * FROM marts.mart_rfm_segment_summary").fetchall(),
            ),
            (
                "mart_rfm_customer_segments dormant repeat slice",
                lambda: conn.execute(
                    """
                    SELECT customer_id, monetary_spend, identified_net_merchandise_revenue
                    FROM marts.mart_rfm_customer_segments
                    WHERE is_active_trailing_90d_at_cutoff = FALSE
                      AND is_repeat_customer_invoice = TRUE
                    ORDER BY monetary_spend DESC
                    LIMIT 50
                    """
                ).fetchall(),
            ),
            (
                "fact_invoice_lines -> dim_product full catalog scan (top 50)",
                lambda: conn.execute(
                    """
                    SELECT
                        d.stock_code_canonical,
                        COUNT(*) FILTER (WHERE f.is_lens1_commercial) AS paid_lines,
                        COALESCE(SUM(f.line_value) FILTER (WHERE f.is_lens1_commercial), 0) AS gms,
                        COALESCE(-SUM(f.line_value) FILTER (
                            WHERE f.disposition_class = 'cancellation_C_merchandise'
                        ), 0) AS cancel_val
                    FROM core.dim_product AS d
                    LEFT JOIN core.fact_invoice_lines AS f
                      ON d.stock_code_canonical = f.stock_code_canonical
                    WHERE d.is_confirmed_merchandise = TRUE
                    GROUP BY d.stock_code_canonical
                    ORDER BY gms DESC NULLS LAST
                    LIMIT 50
                    """
                ).fetchall(),
            ),
        ]
        for label, fn in sql_workloads:
            metrics.append(_measure("DuckDB SQL (warm)", label, fn, warmup=warmup, runs=runs))

    client = TestClient(create_app(app_settings))
    dormant_payload = {
        "combinator": "and",
        "filters": [
            {"field": "is_active_trailing_90d_at_cutoff", "operator": "eq", "value": False},
            {"field": "is_repeat_customer_invoice", "operator": "eq", "value": True},
        ],
        "page": 1,
        "page_size": 50,
    }
    api_workloads: list[tuple[str, Callable[[], None]]] = [
        ("GET /health", lambda: _assert_ok(client.get("/health"))),
        ("GET /api/v1/overview", lambda: _assert_ok(client.get("/api/v1/overview"))),
        (
            "GET /api/v1/revenue/timeseries?granularity=monthly",
            lambda: _assert_ok(client.get("/api/v1/revenue/timeseries?granularity=monthly")),
        ),
        (
            "GET /api/v1/revenue/timeseries?granularity=daily",
            lambda: _assert_ok(client.get("/api/v1/revenue/timeseries?granularity=daily")),
        ),
        (
            "GET /api/v1/revenue/seasonality",
            lambda: _assert_ok(client.get("/api/v1/revenue/seasonality")),
        ),
        (
            "GET /api/v1/cohorts/retention",
            lambda: _assert_ok(client.get("/api/v1/cohorts/retention")),
        ),
        ("GET /api/v1/rfm/summary", lambda: _assert_ok(client.get("/api/v1/rfm/summary"))),
        (
            "GET /api/v1/customers?page_size=50",
            lambda: _assert_ok(client.get("/api/v1/customers?page_size=50")),
        ),
        (
            "GET /api/v1/customers/14646",
            lambda: _assert_ok(client.get("/api/v1/customers/14646")),
        ),
        (
            "GET /api/v1/products?page_size=50",
            lambda: _assert_ok(client.get("/api/v1/products?page_size=50")),
        ),
        (
            "GET /api/v1/products?search=85123A",
            lambda: _assert_ok(client.get("/api/v1/products?search=85123A")),
        ),
        (
            "GET /api/v1/products/returns/summary",
            lambda: _assert_ok(client.get("/api/v1/products/returns/summary")),
        ),
        (
            "POST /api/v1/segments/query (dormant_repeat)",
            lambda: _assert_ok(client.post("/api/v1/segments/query", json=dormant_payload)),
        ),
    ]
    for label, fn in api_workloads:
        metrics.append(_measure("FastAPI ASGI (TestClient)", label, fn, warmup=warmup, runs=runs))

    return {
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "duckdb": duckdb.__version__,
            "cpu_count": os.cpu_count(),
        },
        "dataset": {
            "duckdb_path": str(resolved_db),
            "duckdb_size_mb": db_size_mb,
            "fact_invoice_lines": fact_count,
            "dim_customer": cust_count,
            "dim_product": prod_count,
        },
        "methodology": {"warmup_iterations": warmup, "measured_iterations": runs},
        "results": [asdict(m) for m in metrics],
    }


def _assert_ok(response: object) -> None:
    status_code = getattr(response, "status_code", 0)
    if status_code != 200:
        raise RuntimeError(f"Benchmark endpoint returned unexpected HTTP {status_code}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m benchmarks.run_benchmarks",
        description="Run reproducible read-only DuckDB and FastAPI benchmarks.",
    )
    parser.add_argument("--warmup", type=int, default=3)
    parser.add_argument("--runs", type=int, default=15)
    parser.add_argument("--json", action="store_true", help="Print full JSON report.")
    args = parser.parse_args(argv)

    report = run_benchmark_suite(warmup=args.warmup, runs=args.runs)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        ds = report["dataset"]
        print(
            f"DataLens Benchmark | fact_lines={ds['fact_invoice_lines']:,} "
            f"| db_size={ds['duckdb_size_mb']} MB | runs={args.runs}"
        )
        for row in report["results"]:  # type: ignore[union-attr]
            print(
                f"{row['layer']:26s} | {row['operation']:58s} | "
                f"med={row['median_ms']:7.2f}ms | p95={row['p95_ms']:7.2f}ms | "
                f"sd={row['stdev_ms']:6.2f}ms"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
