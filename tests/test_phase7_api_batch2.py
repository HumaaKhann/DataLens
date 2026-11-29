"""Tests for Phase 7, Batch 2 (Tasks 7.5-7.8): Customers, RFM, products, segments & TS."""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient

from backend.app.codegen import DEFAULT_TS_OUTPUT_PATH
from backend.app.codegen import main as codegen_main
from backend.app.dependencies import get_analytics_repository
from backend.app.main import create_app
from backend.app.repositories import AnalyticsRepository
from backend.core.config import Settings
from backend.core.db import duckdb_connection
from backend.pipeline.analytics import run_phase5_batch1_analytics_on_connection
from backend.pipeline.cleaning import run_cleaning_dispositions_on_connection
from backend.pipeline.core import refresh_core_warehouse_on_connection
from backend.pipeline.marts import refresh_batch1_marts_on_connection
from backend.pipeline.outliers import run_outlier_and_offset_audit_on_connection
from tests.test_core_warehouse import _row, _seed_staging


def _build_batch2_api_fixture(db_path: Path, *, include_rfm: bool = True) -> None:
    """Seed DuckDB with Lens 2 buyers, non-qualifying account, cancellations, ops & writeoffs."""
    rows = [
        # Customer 101 (UK repeat): 2 paid purchases on 85123A & 84879
        _row(
            "Year 2009-2010",
            2,
            "500001",
            "85123A",
            "LANTERN",
            3,
            datetime(2010, 1, 10, 9, 0),
            "10.00",
            101,
            "United Kingdom",
        ),
        _row(
            "Year 2010-2011",
            3,
            "560001",
            "84879",
            "ORNAMENT",
            5,
            datetime(2011, 11, 1, 10, 0),
            "4.00",
            101,
            "United Kingdom",
        ),
        # Customer 102 (France repeat): purchases + cancellation leaving negative net on 22423
        _row(
            "Year 2009-2010",
            4,
            "500002",
            "22423",
            "CAKESTAND_100% SET",
            1,
            datetime(2010, 3, 15, 11, 0),
            "10.00",
            102,
            "France",
        ),
        _row(
            "Year 2010-2011",
            5,
            "550002",
            "85123A",
            "LANTERN",
            4,
            datetime(2011, 8, 20, 11, 0),
            "10.00",
            102,
            "France",
        ),
        _row(
            "Year 2010-2011",
            6,
            "C550002",
            "22423",
            "CAKESTAND",
            -2,
            datetime(2011, 8, 21, 11, 0),
            "10.00",
            102,
            "France",
        ),
        # Customer 103 (Germany 1-order) + operational postage charge
        _row(
            "Year 2010-2011",
            7,
            "540003",
            "84879",
            "ORNAMENT",
            2,
            datetime(2011, 5, 5, 12, 0),
            "5.00",
            103,
            "Germany",
        ),
        _row(
            "Year 2010-2011",
            8,
            "540003",
            "POST",
            "POSTAGE",
            1,
            datetime(2011, 5, 5, 12, 0),
            "18.00",
            103,
            "Germany",
        ),
        # Customer 104 (non-qualifying identified: cancellation + zero-price writeoff only)
        _row(
            "Year 2010-2011",
            9,
            "C540004",
            "85123A",
            "LANTERN",
            -1,
            datetime(2011, 6, 1, 12, 0),
            "10.00",
            104,
            "United Kingdom",
        ),
        _row(
            "Year 2010-2011",
            10,
            "540005",
            "85123A",
            "LANTERN",
            1,
            datetime(2011, 6, 2, 12, 0),
            "0.00",
            104,
            "United Kingdom",
        ),
        # Unidentified zero-price inventory writeoff on 85123A
        _row(
            "Year 2010-2011",
            12,
            "540006",
            "85123A",
            "LANTERN",
            -1,
            datetime(2011, 6, 3, 12, 0),
            "0.00",
            None,
            "United Kingdom",
        ),
        # Cancellation-only confirmed merchandise SKU with LIKE wildcard characters
        _row(
            "Year 2010-2011",
            13,
            "C540007",
            "21232",
            "BOWL_100% SET",
            -1,
            datetime(2011, 7, 10, 12, 0),
            "12.00",
            104,
            "United Kingdom",
        ),
        # Guest purchase on 85123A
        _row(
            "Year 2010-2011",
            11,
            "581492",
            "85123A",
            "LANTERN",
            2,
            datetime(2011, 12, 9, 12, 50),
            "10.00",
            None,
            "United Kingdom",
        ),
    ]
    with duckdb_connection(db_path) as conn:
        _seed_staging(conn, rows)
        run_cleaning_dispositions_on_connection(conn)
        run_outlier_and_offset_audit_on_connection(conn)
        refresh_core_warehouse_on_connection(conn)
        refresh_batch1_marts_on_connection(conn)
        if include_rfm:
            run_phase5_batch1_analytics_on_connection(conn, persist_rfm_marts=True)


@pytest.fixture(scope="module")
def seeded_b2_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    db_path = tmp_path_factory.mktemp("phase7_b2") / "b2_fixture.duckdb"
    _build_batch2_api_fixture(db_path, include_rfm=True)
    return db_path


def test_customers_rfm_listing_filtering_sorting_and_detail(seeded_b2_db: Path) -> None:
    """Verify Lens 2 customer listing, filters, detail views, missing ID 404 & RFM summary."""
    client = TestClient(create_app(Settings(_env_file=None, duckdb_path=seeded_b2_db)))

    # Default qualifying_only=True returns the 3 Lens 2 buyers
    resp = client.get("/api/v1/customers?sort_by=qualifying_paid_spend&sort_order=desc")
    assert resp.status_code == 200
    data = resp.json()
    assert data["pagination"]["total_items"] == 3
    assert [c["customer_id"] for c in data["items"]] == [101, 102, 103]
    # Non-PII check: zero personal contact columns present
    for item in data["items"]:
        assert not (set(item.keys()) & {"email", "name", "phone", "address"})

    # qualifying_only=False reveals non-qualifying identified account 104
    all_resp = client.get("/api/v1/customers?qualifying_only=false")
    assert all_resp.status_code == 200
    assert all_resp.json()["pagination"]["total_items"] == 4
    c104_row = next(r for r in all_resp.json()["items"] if r["customer_id"] == 104)
    assert c104_row["is_lens2_qualifying_customer"] is False
    assert c104_row["rfm_segment"] is None

    # Country, repeat_only, spend filters & invalid range 422
    fr_resp = client.get("/api/v1/customers?country=France&repeat_only=true&min_spend=20")
    assert fr_resp.status_code == 200
    assert [c["customer_id"] for c in fr_resp.json()["items"]] == [102]
    assert client.get("/api/v1/customers?min_spend=100&max_spend=10").status_code == 422

    # Customer detail: qualifying vs non-qualifying vs missing vs invalid path
    d101 = client.get("/api/v1/customers/101")
    assert d101.status_code == 200
    assert d101.json()["rfm"] is not None
    assert d101.json()["qualifying_paid_spend"] == pytest.approx(50.0)

    d104 = client.get("/api/v1/customers/104")
    assert d104.status_code == 200
    assert d104.json()["is_lens2_qualifying_customer"] is False
    assert d104.json()["active_span_days"] is None
    assert d104.json()["rfm"] is None

    assert client.get("/api/v1/customers/999999").status_code == 404
    assert client.get("/api/v1/customers/0").status_code == 422

    # RFM segment summary preserves 3 qualifying + 1 excluded account
    rfm = client.get("/api/v1/rfm/summary")
    assert rfm.status_code == 200
    rj = rfm.json()
    assert rj["qualifying_customer_count"] == 3
    assert rj["excluded_non_qualifying_identified_count"] == 1
    assert sum(s["customer_count"] for s in rj["segments"]) == 3


def test_products_and_returns_endpoints(seeded_b2_db: Path) -> None:
    """Verify SKU metrics, wildcards, date filters, cancel-only SKUs & returns summary."""
    client = TestClient(create_app(Settings(_env_file=None, duckdb_path=seeded_b2_db)))

    # Default merchandise_only=True excludes POST; includes cancel-only SKU 21232
    prods = client.get("/api/v1/products")
    assert prods.status_code == 200
    pj = prods.json()
    assert {p["stock_code"] for p in pj["items"]} == {"85123A", "84879", "22423", "21232"}

    # merchandise_only=False reveals POST operational code
    all_skus = client.get("/api/v1/products?merchandise_only=false")
    assert all_skus.status_code == 200
    assert "POST" in {p["stock_code"] for p in all_skus.json()["items"]}

    # LIKE wildcard escaping: '_' and '%' match only literal 'CAKESTAND_100% SET'
    assert [p["stock_code"] for p in client.get("/api/v1/products?search=_").json()["items"]] == [
        "22423"
    ]
    assert [
        p["stock_code"] for p in client.get("/api/v1/products?search=100%25").json()["items"]
    ] == ["22423"]
    assert client.get("/api/v1/products?search=NO%25MATCH_").json()["items"] == []

    # Inclusive date filtering, min_paid_lines filter, negative_net_only & invalid range 422
    exact_day = client.get("/api/v1/products?start_date=2011-11-01&end_date=2011-11-01")
    assert exact_day.status_code == 200
    assert len(exact_day.json()["items"]) == 1
    assert exact_day.json()["items"][0]["stock_code"] == "84879"
    assert exact_day.json()["items"][0]["gms"] == pytest.approx(20.0)
    assert (
        client.get("/api/v1/products?start_date=2011-01-01&end_date=2011-01-02").json()["items"]
        == []
    )
    neg_all = client.get(
        "/api/v1/products?negative_net_only=true&sort_by=stock_code&sort_order=asc"
    )
    assert [p["stock_code"] for p in neg_all.json()["items"]] == ["21232", "22423"]
    neg_paid = client.get("/api/v1/products?negative_net_only=true&min_paid_lines=1")
    assert [p["stock_code"] for p in neg_paid.json()["items"]] == ["22423"]
    assert (
        client.get("/api/v1/products?start_date=2011-05-01&end_date=2011-01-01").status_code == 422
    )

    # Product pagination & deterministic ordering
    pp1 = client.get("/api/v1/products?sort_by=stock_code&sort_order=asc&page=1&page_size=2")
    pp2 = client.get("/api/v1/products?sort_by=stock_code&sort_order=asc&page=2&page_size=2")
    assert pp1.status_code == pp2.status_code == 200
    assert pp1.json()["pagination"]["total_items"] == 4
    assert pp1.json()["pagination"]["total_pages"] == 2
    assert [p["stock_code"] for p in pp1.json()["items"]] == ["21232", "22423"]
    assert [p["stock_code"] for p in pp2.json()["items"]] == ["84879", "85123A"]

    # Detail lookup (case-insensitive), chronological series, cancel-only detail & 404/422
    det = client.get("/api/v1/products/85123a")
    assert det.status_code == 200
    dj = det.json()
    assert dj["stock_code"] == "85123A"
    assert dj["gms"] == pytest.approx(90.0)
    assert dj["cancel_value"] == pytest.approx(10.0)
    assert dj["writeoff_lines"] == 1
    assert len(dj["monthly_series"]) >= 3
    months = [pt["period_month"] for pt in dj["monthly_series"]]
    assert months == sorted(months)
    for pt in dj["monthly_series"]:
        assert pt["net_revenue"] == pytest.approx(pt["gms"] - pt["cancel_value"])
    assert "unlinked" in dj["terminology_note"].lower()

    c_only = client.get("/api/v1/products/21232")
    assert c_only.status_code == 200
    assert c_only.json()["gms"] == pytest.approx(0.0)
    assert c_only.json()["cancel_value"] == pytest.approx(12.0)
    assert c_only.json()["cancel_to_gross_ratio"] is None

    r404 = client.get("/api/v1/products/NO_SUCH_SKU")
    assert r404.status_code == 404
    assert ".duckdb" not in r404.text and "SELECT" not in r404.text
    assert client.get("/api/v1/products/bad;drop").status_code == 422

    # Returns summary & partial-month trend filtering
    ret_all = client.get("/api/v1/products/returns/summary?min_lines=1&min_gms=1")
    assert ret_all.status_code == 200
    ret_j = ret_all.json()
    assert ret_j["confirmed_merchandise_skus"] == 4
    assert ret_j["paid_confirmed_merchandise_skus"] == 3
    assert ret_j["cancel_or_zero_only_merchandise_skus"] == 1
    assert ret_j["negative_net_merchandise_skus"] == 2
    assert ret_j["merchandise_cancel_value"] == pytest.approx(42.0)
    assert any(m["is_partial_period"] for m in ret_j["monthly_return_trend"])

    ret_full = client.get(
        "/api/v1/products/returns/summary?min_lines=1&min_gms=1&include_partial_monthly=false"
    )
    assert ret_full.status_code == 200
    assert ret_full.json()["monthly_return_trend"]
    assert all(not m["is_partial_period"] for m in ret_full.json()["monthly_return_trend"])


def test_segment_builder_valid_filters_invalid_inputs_and_injection_resistance(
    seeded_b2_db: Path,
) -> None:
    """Verify segment-builder allowlists, type validation, combinators & SQLi protection."""
    client = TestClient(create_app(Settings(_env_file=None, duckdb_path=seeded_b2_db)))

    schema = client.get("/api/v1/segments/schema")
    assert schema.status_code == 200
    assert len(schema.json()["fields"]) == 19

    # Valid AND query: France + repeat buyer -> customer 102
    q_and = client.post(
        "/api/v1/segments/query",
        json={
            "combinator": "and",
            "filters": [
                {"field": "primary_qualifying_country", "operator": "eq", "value": "France"},
                {"field": "is_repeat_customer_invoice", "operator": "eq", "value": True},
                {"field": "cohort_month", "operator": "gte", "value": "2010-01-01"},
            ],
        },
    )
    assert q_and.status_code == 200
    assert q_and.json()["summary"]["total_customers"] == 1
    assert [c["customer_id"] for c in q_and.json()["items"]] == [102]

    # Valid OR query with IN list + numeric threshold -> all 3 qualifying customers
    q_or = client.post(
        "/api/v1/segments/query",
        json={
            "combinator": "or",
            "filters": [
                {"field": "primary_qualifying_country", "operator": "in", "value": ["Germany"]},
                {"field": "monetary_spend", "operator": "gte", "value": 50},
            ],
            "sort_by": "customer_id",
            "sort_order": "asc",
        },
    )
    assert q_or.status_code == 200
    assert [c["customer_id"] for c in q_or.json()["items"]] == [101, 102, 103]

    # Segment pagination, empty filters, stable ordering & not_in / lt / boolean filters
    sp1 = client.post(
        "/api/v1/segments/query",
        json={
            "filters": [],
            "sort_by": "customer_id",
            "sort_order": "asc",
            "page": 1,
            "page_size": 2,
        },
    )
    sp2 = client.post(
        "/api/v1/segments/query",
        json={
            "filters": [],
            "sort_by": "customer_id",
            "sort_order": "asc",
            "page": 2,
            "page_size": 2,
        },
    )
    assert sp1.status_code == sp2.status_code == 200
    assert sp1.json()["pagination"]["total_items"] == 3
    assert sp1.json()["pagination"]["total_pages"] == 2
    assert [c["customer_id"] for c in sp1.json()["items"]] == [101, 102]
    assert [c["customer_id"] for c in sp2.json()["items"]] == [103]

    q_num_bool = client.post(
        "/api/v1/segments/query",
        json={
            "combinator": "and",
            "filters": [
                {
                    "field": "primary_qualifying_country",
                    "operator": "not_in",
                    "value": ["France", "United Kingdom"],
                },
                {"field": "monetary_spend", "operator": "lt", "value": 25},
                {"field": "is_repeat_customer_invoice", "operator": "eq", "value": False},
            ],
            "sort_by": "rfm_score_sum",
            "sort_order": "desc",
        },
    )
    assert q_num_bool.status_code == 200
    assert [c["customer_id"] for c in q_num_bool.json()["items"]] == [103]

    # Reject invalid fields, operators, sort keys, oversized IN lists, max filters & bad types
    invalid_payloads = [
        {"filters": [{"field": "customer_id", "operator": "eq", "value": 101}]},
        {"filters": [{"field": "unknown_col; DROP TABLE x", "operator": "eq", "value": 1}]},
        {"filters": [{"field": "primary_qualifying_country", "operator": "gt", "value": "A"}]},
        {"filters": [{"field": "is_repeat_customer_invoice", "operator": "gt", "value": True}]},
        {"filters": [{"field": "is_repeat_customer_invoice", "operator": "eq", "value": "yes"}]},
        {"filters": [{"field": "monetary_spend", "operator": "eq", "value": True}]},
        {"filters": [{"field": "monetary_spend", "operator": "eq", "value": "50"}]},
        {"filters": [{"field": "cohort_month", "operator": "gte", "value": "2010-99-01"}]},
        {"filters": [{"field": "cohort_month", "operator": "gte", "value": 20100101}]},
        {"filters": [{"field": "primary_qualifying_country", "operator": "in", "value": []}]},
        {
            "filters": [
                {
                    "field": "primary_qualifying_country",
                    "operator": "in",
                    "value": [f"Country_{i}" for i in range(51)],
                }
            ]
        },
        {
            "filters": [
                {"field": "monetary_spend", "operator": "gte", "value": i} for i in range(16)
            ]
        },
        {"filters": [], "sort_by": "customer_id; DROP TABLE x"},
        {"filters": [], "sort_order": "sideways"},
        {"filters": [], "page": 0},
        {"filters": [], "page_size": 501},
    ]
    for payload in invalid_payloads:
        assert client.post("/api/v1/segments/query", json=payload).status_code == 422

    # SQL injection payloads in scalar & IN-list bind parameters execute safely
    inj_resp = client.post(
        "/api/v1/segments/query",
        json={
            "filters": [
                {
                    "field": "primary_qualifying_country",
                    "operator": "eq",
                    "value": "France' OR '1'='1; DROP TABLE marts.mart_rfm_customer_segments; --",
                }
            ]
        },
    )
    assert inj_resp.status_code == 200
    assert inj_resp.json()["summary"]["total_customers"] == 0

    inj_in = client.post(
        "/api/v1/segments/query",
        json={
            "filters": [
                {
                    "field": "primary_qualifying_country",
                    "operator": "in",
                    "value": ["France' OR '1'='1", "Germany"],
                }
            ]
        },
    )
    assert inj_in.status_code == 200
    assert [c["customer_id"] for c in inj_in.json()["items"]] == [103]
    assert client.get("/api/v1/rfm/summary").status_code == 200


def test_segment_builder_nullable_active_span_days(seeded_b2_db: Path, tmp_path: Path) -> None:
    """Ensure NULL active_span_days in segment results serializes as null without TypeError."""
    isolated_db = tmp_path / "null_span_segment.duckdb"
    shutil.copy2(seeded_b2_db, isolated_db)
    with duckdb_connection(isolated_db) as conn:
        conn.execute(
            "UPDATE marts.mart_rfm_customer_segments "
            "SET active_span_days = NULL WHERE customer_id = 103"
        )

    client = TestClient(create_app(Settings(_env_file=None, duckdb_path=isolated_db)))
    resp = client.post(
        "/api/v1/segments/query",
        json={"filters": [], "sort_by": "customer_id", "sort_order": "asc"},
    )
    assert resp.status_code == 200
    by_id = {row["customer_id"]: row for row in resp.json()["items"]}
    assert by_id[103]["active_span_days"] is None
    assert isinstance(by_id[101]["active_span_days"], int)


def test_pagination_error_sanitization_and_ts_contracts(seeded_b2_db: Path, tmp_path: Path) -> None:
    """Verify stable page traversal, missing-RFM 503, sanitized errors & TS schema parity."""
    client = TestClient(create_app(Settings(_env_file=None, duckdb_path=seeded_b2_db)))

    # Multi-page deterministic ordering without overlaps
    p1 = client.get("/api/v1/customers?sort_by=customer_id&sort_order=asc&page=1&page_size=2")
    p2 = client.get("/api/v1/customers?sort_by=customer_id&sort_order=asc&page=2&page_size=2")
    p3 = client.get("/api/v1/customers?sort_by=customer_id&sort_order=asc&page=3&page_size=2")
    assert p1.status_code == p2.status_code == p3.status_code == 200
    j1, j2, j3 = p1.json(), p2.json(), p3.json()
    assert j1["pagination"] == {
        "page": 1,
        "page_size": 2,
        "total_items": 3,
        "total_pages": 2,
        "has_next": True,
        "has_previous": False,
    }
    assert j2["pagination"]["has_next"] is False
    assert j2["pagination"]["has_previous"] is True
    assert [r["customer_id"] for r in j1["items"]] == [101, 102]
    assert [r["customer_id"] for r in j2["items"]] == [103]
    assert j3["items"] == []
    assert client.get("/api/v1/customers?page=0").status_code == 422
    assert client.get("/api/v1/customers?page_size=501").status_code == 422

    # Unbuilt RFM tables return 503 cleanly
    no_rfm_db = tmp_path / "no_rfm.duckdb"
    _build_batch2_api_fixture(no_rfm_db, include_rfm=False)
    no_rfm_client = TestClient(create_app(Settings(_env_file=None, duckdb_path=no_rfm_db)))
    assert no_rfm_client.get("/api/v1/rfm/summary").status_code == 503

    # Error responses never leak filesystem paths, SQL strings, or tracebacks
    secret_missing = tmp_path / "secret_dir_marker" / "hidden.duckdb"
    missing_client = TestClient(create_app(Settings(_env_file=None, duckdb_path=secret_missing)))
    err_503 = missing_client.get("/api/v1/customers").json()
    assert err_503["error_code"] == "database_unavailable"
    assert "secret_dir_marker" not in err_503["detail"]
    assert "hidden.duckdb" not in err_503["detail"]

    app_err = create_app(Settings(_env_file=None, duckdb_path=seeded_b2_db))

    class _ExplodingConn:
        def execute(self, *_a: object, **_k: object) -> object:
            raise duckdb.Error("SELECT secret_col FROM private_table C:/secret/path")

    app_err.dependency_overrides[get_analytics_repository] = lambda: AnalyticsRepository(
        _ExplodingConn()  # type: ignore[arg-type]
    )
    err_db = TestClient(app_err).get("/api/v1/customers").json()
    assert err_db["error_code"] == "marts_not_ready"
    assert "SELECT" not in err_db["detail"]
    assert "private_table" not in err_db["detail"]
    assert "secret" not in err_db["detail"]

    app_unhandled = create_app(Settings(_env_file=None, duckdb_path=seeded_b2_db))

    class _UnexpectedBoomRepo:
        def get_rfm_summary(self) -> object:
            raise RuntimeError("boom SELECT * FROM secret_path")

    app_unhandled.dependency_overrides[get_analytics_repository] = lambda: _UnexpectedBoomRepo()
    err_500_resp = TestClient(app_unhandled, raise_server_exceptions=False).get(
        "/api/v1/rfm/summary"
    )
    assert err_500_resp.status_code == 500
    assert err_500_resp.json()["error_code"] == "internal_server_error"
    assert "secret_path" not in err_500_resp.text
    assert "SELECT" not in err_500_resp.text

    # Generated TypeScript contracts exist and match live OpenAPI schema cleanly
    assert DEFAULT_TS_OUTPUT_PATH.exists()
    assert codegen_main(["--check"]) == 0
