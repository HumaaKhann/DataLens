"""Tests for Phase 7, Batch 1 (Tasks 7.1-7.4): FastAPI config, repo, overview, revenue & cohorts."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.dependencies import get_analytics_repository
from backend.app.main import create_app
from backend.app.repositories import AnalyticsRepository, ResourceNotFoundError
from backend.core.config import MAX_ALLOWED_QUERY_ROWS, REPO_ROOT, Settings
from backend.core.db import duckdb_connection
from backend.pipeline.cleaning import qualify_table, run_cleaning_dispositions_on_connection
from backend.pipeline.core import refresh_core_warehouse_on_connection
from backend.pipeline.marts import (
    MART_COHORT_RETENTION_MONTHLY_TABLE,
    MART_COMMERCIAL_DAILY_TABLE,
    MART_COMMERCIAL_MONTHLY_TABLE,
    MART_EXECUTIVE_KPI_SUMMARY_TABLE,
    refresh_batch1_marts_on_connection,
)
from backend.pipeline.outliers import run_outlier_and_offset_audit_on_connection
from tests.test_core_warehouse import _row, _seed_staging


def _build_api_fixture_db(db_path: Path) -> None:
    """Seed a small realistic multi-month DuckDB instance with Phase 4 marts built."""
    rows = [
        # 2009-12 left-censored launch cohort customer 101 + repeat in 2010-02, 2011-02
        _row(
            "Year 2009-2010",
            2,
            "489434",
            "85123A",
            "LANTERN",
            2,
            datetime(2009, 12, 1, 10, 0),
            "10.00",
            101,
        ),
        _row(
            "Year 2009-2010",
            3,
            "499100",
            "85123A",
            "LANTERN",
            3,
            datetime(2010, 2, 10, 11, 0),
            "10.00",
            101,
        ),
        # 2010-01 cohort customer 102 + guest order
        _row(
            "Year 2009-2010",
            4,
            "495001",
            "84879",
            "ORNAMENT",
            2,
            datetime(2010, 1, 15, 9, 30),
            "5.00",
            102,
        ),
        _row(
            "Year 2009-2010",
            5,
            "495002",
            "84879",
            "ORNAMENT",
            1,
            datetime(2010, 1, 16, 9, 30),
            "5.00",
            None,
        ),
        # 2010-02 repeat purchase by customer 102 + new customer 103 + merch cancellation
        _row(
            "Year 2009-2010",
            6,
            "499101",
            "84879",
            "ORNAMENT",
            4,
            datetime(2010, 2, 12, 14, 0),
            "5.00",
            102,
        ),
        _row(
            "Year 2009-2010",
            7,
            "C499101",
            "84879",
            "ORNAMENT",
            -1,
            datetime(2010, 2, 13, 10, 0),
            "5.00",
            102,
        ),
        _row(
            "Year 2009-2010",
            8,
            "499102",
            "22423",
            "CAKESTAND",
            1,
            datetime(2010, 2, 18, 12, 0),
            "12.00",
            103,
        ),
        # 2011-02 repeat purchase by customer 101 + 2011-12 partial period on 2011-12-09 12:50:00
        _row(
            "Year 2010-2011",
            9,
            "543001",
            "85123A",
            "LANTERN",
            5,
            datetime(2011, 2, 14, 15, 0),
            "10.00",
            101,
        ),
        _row(
            "Year 2010-2011",
            10,
            "581492",
            "85123A",
            "LANTERN",
            1,
            datetime(2011, 12, 9, 12, 50),
            "10.00",
            101,
        ),
    ]
    with duckdb_connection(db_path) as conn:
        _seed_staging(conn, rows)
        run_cleaning_dispositions_on_connection(conn)
        run_outlier_and_offset_audit_on_connection(conn)
        refresh_core_warehouse_on_connection(conn)
        refresh_batch1_marts_on_connection(conn)


@pytest.fixture(scope="module")
def seeded_api_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    db_path = tmp_path_factory.mktemp("phase7_api") / "api_fixture.duckdb"
    _build_api_fixture_db(db_path)
    return db_path


def test_app_architecture_custom_settings_cors_and_db_preservation(seeded_api_db: Path) -> None:
    """Verify configurable prefix, CORS headers, /health compatibility & zero DB mutation."""
    settings = Settings(
        _env_file=None,
        duckdb_path=seeded_api_db,
        api_prefix="/api/v2",
        cors_origins=["http://frontend.local:5173"],
    )
    app = create_app(settings=settings)
    client = TestClient(app)

    with duckdb_connection(seeded_api_db, read_only=True) as conn:
        before_fps = {
            tbl: conn.execute(
                f"SELECT COUNT(*), COALESCE(BIT_XOR(HASH(s)), 0) "
                f"FROM {qualify_table(conn, tbl)} AS s"
            ).fetchone()
            for tbl in (
                MART_EXECUTIVE_KPI_SUMMARY_TABLE,
                MART_COMMERCIAL_MONTHLY_TABLE,
                MART_COMMERCIAL_DAILY_TABLE,
                MART_COHORT_RETENTION_MONTHLY_TABLE,
            )
        }

    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    assert health_resp.json()["status"] == "ok"

    ov_resp = client.get("/api/v2/overview", headers={"Origin": "http://frontend.local:5173"})
    assert ov_resp.status_code == 200
    assert ov_resp.headers.get("access-control-allow-origin") == "http://frontend.local:5173"

    with duckdb_connection(seeded_api_db, read_only=True) as conn:
        after_fps = {
            tbl: conn.execute(
                f"SELECT COUNT(*), COALESCE(BIT_XOR(HASH(s)), 0) "
                f"FROM {qualify_table(conn, tbl)} AS s"
            ).fetchone()
            for tbl in (
                MART_EXECUTIVE_KPI_SUMMARY_TABLE,
                MART_COMMERCIAL_MONTHLY_TABLE,
                MART_COMMERCIAL_DAILY_TABLE,
                MART_COHORT_RETENTION_MONTHLY_TABLE,
            )
        }
    assert before_fps == after_fps


def test_overview_and_revenue_endpoints(seeded_api_db: Path) -> None:
    """Verify overview, monthly/daily revenue filters, totals parity, and seasonality."""
    client = TestClient(create_app(Settings(_env_file=None, duckdb_path=seeded_api_db)))

    ov = client.get("/api/v1/overview")
    assert ov.status_code == 200
    ov_data = ov.json()
    assert ov_data["summary_scope"] == "dataset_baseline"
    assert ov_data["partial_final_day_disclosed"] is True
    assert ov_data["qualifying_customer_count"] == 3
    assert ov_data["commercial_order_count"] == 8
    assert ov_data["qualifying_order_count"] == 7
    assert ov_data["unidentified_commercial_order_count"] == 1
    assert ov_data["gross_merchandise_sales"] == pytest.approx(157.0)
    assert ov_data["merchandise_cancellation_value"] == pytest.approx(5.0)
    assert ov_data["net_merchandise_revenue"] == pytest.approx(152.0)

    # Monthly timeseries excluding partial 2011-12
    m_full = client.get("/api/v1/revenue/timeseries?granularity=monthly&include_partial=false")
    assert m_full.status_code == 200
    m_json = m_full.json()
    assert m_json["partial_points_included"] == 0
    assert "2011-12" not in {pt["year_month"] for pt in m_json["items"]}
    assert m_json["totals"]["total_gross_merchandise_sales"] == pytest.approx(
        sum(pt["gross_merchandise_sales"] for pt in m_json["items"])
    )

    # Monthly timeseries including 2011-12 partial period
    m_all = client.get("/api/v1/revenue/timeseries?granularity=monthly&include_partial=true")
    assert m_all.status_code == 200
    m_all_json = m_all.json()
    assert m_all_json["partial_points_included"] == 1
    assert m_all_json["totals"]["total_gross_merchandise_sales"] == pytest.approx(157.0)

    # Daily timeseries with active_trading_days_only + bounded date range
    d_active = client.get(
        "/api/v1/revenue/timeseries?granularity=daily"
        "&start_date=2010-02-01&end_date=2010-02-28&active_trading_days_only=true"
    )
    assert d_active.status_code == 200
    d_json = d_active.json()
    assert d_json["total_points"] == 4
    assert all(pt["day_name"] is not None for pt in d_json["items"])
    assert d_json["totals"]["total_gross_merchandise_sales"] == pytest.approx(62.0)

    # Valid empty date range returns 200 with empty items
    empty_resp = client.get(
        "/api/v1/revenue/timeseries?granularity=monthly&start_date=2099-01-01&end_date=2099-12-31"
    )
    assert empty_resp.status_code == 200
    assert empty_resp.json()["total_points"] == 0
    assert empty_resp.json()["items"] == []

    # Seasonality endpoint
    seas_resp = client.get("/api/v1/revenue/seasonality")
    assert seas_resp.status_code == 200
    seas = seas_resp.json()
    assert seas["full_months_count"] == 24
    assert seas["partial_months_count"] == 1
    assert seas["jan_nov_2010_gms"] == pytest.approx(77.0)
    assert seas["jan_nov_2011_gms"] == pytest.approx(50.0)
    assert len(seas["weekday_breakdown"]) > 0


def test_cohort_and_retention_endpoints(seeded_api_db: Path) -> None:
    """Verify cohort retention filters, left-censor toggle, detail lookup & MoM retention."""
    client = TestClient(create_app(Settings(_env_file=None, duckdb_path=seeded_api_db)))

    # Default excludes partial 2011-12 period
    ret_default = client.get("/api/v1/cohorts/retention")
    assert ret_default.status_code == 200
    rj = ret_default.json()
    assert rj["include_partial"] is False
    assert rj["left_censored_2009_12_disclosed"] is True
    assert all(cell["is_partial_period"] is False for cell in rj["cells"])
    assert {c["cohort_year_month"] for c in rj["cohorts"]} == {"2009-12", "2010-01", "2010-02"}

    # Exclude 2009-12 launch cohort + bound horizon
    ret_no09 = client.get(
        "/api/v1/cohorts/retention?exclude_left_censored_2009_12=true"
        "&cohort_start=2010-01&cohort_end=2010-02&max_period_index=1"
    )
    assert ret_no09.status_code == 200
    rj09 = ret_no09.json()
    assert rj09["left_censored_2009_12_disclosed"] is False
    assert "2009-12" not in {c["cohort_year_month"] for c in rj09["cohorts"]}
    assert all(cell["period_index"] <= 1 for cell in rj09["cells"])

    # Cohort detail endpoint
    det = client.get("/api/v1/cohorts/2009-12?include_partial=true")
    assert det.status_code == 200
    det_j = det.json()
    assert det_j["summary"]["cohort_year_month"] == "2009-12"
    assert det_j["summary"]["is_left_censored_launch_cohort"] is True
    assert det_j["trajectory"][0]["period_index"] == 0

    # Missing cohort returns 404
    missing_c = client.get("/api/v1/cohorts/2099-01")
    assert missing_c.status_code == 404
    assert missing_c.json()["error_code"] == "resource_not_found"

    # Monthly MoM & rolling-90d retention
    mom = client.get("/api/v1/cohorts/monthly-retention?include_partial=false")
    assert mom.status_code == 200
    mom_j = mom.json()
    assert mom_j["total_months"] == 24
    for pt in mom_j["items"]:
        assert (
            pt["new_qualifying_customers"] + pt["returning_qualifying_customers"]
            == pt["active_qualifying_customers"]
        )


def test_cohort_retention_summaries_remain_complete_under_row_limit(seeded_api_db: Path) -> None:
    """Verify cohort metadata & totals remain complete even when returned cells are truncated."""
    full_client = TestClient(
        create_app(Settings(_env_file=None, duckdb_path=seeded_api_db, default_max_query_rows=5000))
    )
    trunc_client = TestClient(
        create_app(Settings(_env_file=None, duckdb_path=seeded_api_db, default_max_query_rows=5))
    )

    full_resp = full_client.get("/api/v1/cohorts/retention")
    trunc_resp = trunc_client.get("/api/v1/cohorts/retention")
    assert full_resp.status_code == 200
    assert trunc_resp.status_code == 200

    full_j = full_resp.json()
    trunc_j = trunc_resp.json()

    assert full_j["total_cells"] > 5
    assert full_j["returned_cells"] == full_j["total_cells"]
    assert full_j["truncated"] is False

    # Truncated response caps ONLY cells & returned_cells, preserving complete summaries/totals
    assert len(trunc_j["cells"]) == 5
    assert trunc_j["returned_cells"] == 5
    assert trunc_j["truncated"] is True
    assert trunc_j["distinct_cohorts"] == full_j["distinct_cohorts"] == 3
    assert trunc_j["total_cells"] == full_j["total_cells"]
    assert trunc_j["cohorts"] == full_j["cohorts"]
    assert trunc_j["horizon_summary"] == full_j["horizon_summary"]
    assert trunc_j["cells"] == full_j["cells"][:5]


def test_settings_default_max_query_rows_validation_and_env_example() -> None:
    """Verify default_max_query_rows rejects invalid values and .env.example loads cleanly."""
    default_cfg = Settings(_env_file=None)
    assert default_cfg.default_max_query_rows == 5000
    assert Settings(_env_file=None, default_max_query_rows=1).default_max_query_rows == 1
    assert (
        Settings(
            _env_file=None, default_max_query_rows=MAX_ALLOWED_QUERY_ROWS
        ).default_max_query_rows
        == MAX_ALLOWED_QUERY_ROWS
    )

    for bad_val in (0, -5, MAX_ALLOWED_QUERY_ROWS + 1):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, default_max_query_rows=bad_val)

    env_cfg = Settings(_env_file=REPO_ROOT / ".env.example")
    assert env_cfg.default_max_query_rows == 5000
    assert "http://localhost:5173" in env_cfg.cors_origins


def test_invalid_inputs_missing_db_and_sql_injection_safety(
    seeded_api_db: Path, tmp_path: Path
) -> None:
    """Verify 422 validation errors, 503 missing/broken DB errors, and SQL parameter safety."""
    client = TestClient(create_app(Settings(_env_file=None, duckdb_path=seeded_api_db)))

    # 422 cases
    assert client.get("/api/v1/revenue/timeseries?granularity=weekly").status_code == 422
    assert (
        client.get(
            "/api/v1/revenue/timeseries?start_date=2011-05-01&end_date=2011-01-01"
        ).status_code
        == 422
    )
    assert client.get("/api/v1/cohorts/retention?cohort_start=bad").status_code == 422
    assert (
        client.get("/api/v1/cohorts/retention?cohort_start=2011-02&cohort_end=2010-01").status_code
        == 422
    )
    assert client.get("/api/v1/cohorts/retention?max_period_index=-1").status_code == 422
    assert (
        client.get(
            "/api/v1/cohorts/monthly-retention?start_date=2011-05-01&end_date=2011-01-01"
        ).status_code
        == 422
    )
    assert client.get("/api/v1/cohorts/2010-13").status_code == 422

    # SQL injection attempt against API validator is rejected (422) and safe in direct repo call
    inj = "2009-12'; DROP TABLE marts.mart_commercial_monthly; --"
    assert client.get(f"/api/v1/cohorts/retention?cohort_start={inj}").status_code == 422
    with duckdb_connection(seeded_api_db, read_only=True) as conn:
        repo = AnalyticsRepository(conn)
        with pytest.raises(ResourceNotFoundError):
            repo.get_cohort_detail(inj)
        assert conn.execute("SELECT COUNT(*) FROM marts.mart_commercial_monthly").fetchone()[0] > 0

    # Missing DuckDB file -> 503 database_unavailable
    missing_db_client = TestClient(
        create_app(Settings(_env_file=None, duckdb_path=tmp_path / "does_not_exist.duckdb"))
    )
    resp_missing = missing_db_client.get("/api/v1/overview")
    assert resp_missing.status_code == 503
    assert resp_missing.json()["error_code"] == "database_unavailable"

    # Uninitialized DuckDB (no marts tables) -> 503 marts_not_ready
    empty_db = tmp_path / "empty.duckdb"
    with duckdb_connection(empty_db):
        pass
    uninit_client = TestClient(create_app(Settings(_env_file=None, duckdb_path=empty_db)))
    resp_uninit = uninit_client.get("/api/v1/cohorts/retention")
    assert resp_uninit.status_code == 503
    assert resp_uninit.json()["error_code"] == "marts_not_ready"

    # Empty executive summary table (exists & run succeeded, 0 rows) -> 404
    zero_summary_db = tmp_path / "zero_summary.duckdb"
    with duckdb_connection(zero_summary_db) as conn:
        conn.execute("CREATE SCHEMA marts")
        conn.execute(
            "CREATE TABLE marts.mart_refresh_runs "
            "(mart_refresh_run_id VARCHAR, started_at_utc TIMESTAMP, status VARCHAR)"
        )
        conn.execute(
            "INSERT INTO marts.mart_refresh_runs "
            "VALUES ('r1', TIMESTAMP '2026-11-29 00:00:00', 'succeeded')"
        )
        conn.execute(
            "CREATE TABLE marts.mart_executive_kpi_summary "
            "(summary_scope VARCHAR, min_calendar_date DATE, max_calendar_date DATE, "
            "max_invoice_timestamp TIMESTAMP, calendar_day_count BIGINT, "
            "active_trading_day_count BIGINT, deduped_fact_lines BIGINT, "
            "commercial_line_count BIGINT, qualifying_line_count BIGINT, "
            "unidentified_commercial_line_count BIGINT, nominal_price_line_count BIGINT, "
            "commercial_order_count BIGINT, qualifying_order_count BIGINT, "
            "unidentified_commercial_order_count BIGINT, "
            "merchandise_cancellation_invoice_count BIGINT, "
            "total_cancellation_invoice_count BIGINT, "
            "identified_customer_count BIGINT, qualifying_customer_count BIGINT, "
            "repeat_qualifying_customers BIGINT, single_order_qualifying_customers BIGINT, "
            "trailing_90d_active_customers_at_cutoff BIGINT, "
            "gross_merchandise_sales DECIMAL(18,4), "
            "identified_gross_merchandise_sales DECIMAL(18,4), "
            "unidentified_gross_merchandise_sales DECIMAL(18,4), "
            "merchandise_cancellation_value DECIMAL(18,4), "
            "identified_merchandise_cancellation_value DECIMAL(18,4), "
            "net_merchandise_revenue DECIMAL(18,4), "
            "identified_net_merchandise_revenue DECIMAL(18,4), "
            "operational_charge_value DECIMAL(18,4), operational_cancellation_value DECIMAL(18,4), "
            "positive_cancel_exception_value DECIMAL(18,4), excluded_bad_debt_value DECIMAL(18,4), "
            "excluded_test_value DECIMAL(18,4), total_fact_line_value DECIMAL(18,4), "
            "merchandise_cancellation_rate DECIMAL(18,6), "
            "identified_merchandise_cancellation_rate DECIMAL(18,6), "
            "lens1_merchandise_aov DECIMAL(18,4), lens2_qualifying_aov DECIMAL(18,4), "
            "lifetime_repeat_purchase_rate DECIMAL(18,6), repeat_order_share DECIMAL(18,6), "
            "unidentified_commercial_line_share DECIMAL(18,6), "
            "unidentified_commercial_value_share DECIMAL(18,6))"
        )
    zero_client = TestClient(create_app(Settings(_env_file=None, duckdb_path=zero_summary_db)))
    assert zero_client.get("/api/v1/overview").status_code == 404

    # Simulated duckdb query failure cleanly maps to 503
    broken_app = create_app(Settings(_env_file=None, duckdb_path=seeded_api_db))

    class _BrokenConn:
        def execute(self, *_args: object, **_kwargs: object) -> object:
            raise duckdb.Error("simulated read failure")

    broken_app.dependency_overrides[get_analytics_repository] = lambda: AnalyticsRepository(
        _BrokenConn()  # type: ignore[arg-type]
    )
    broken_client = TestClient(broken_app)
    resp_broken = broken_client.get("/api/v1/overview")
    assert resp_broken.status_code == 503
    assert resp_broken.json()["error_code"] == "marts_not_ready"
