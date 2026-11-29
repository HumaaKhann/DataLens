"""Phase 9 Batch 1 (Task 9.1): End-to-end backend & pipeline integration tests."""

from __future__ import annotations

import csv
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import duckdb
import openpyxl
import pytest
from fastapi.testclient import TestClient

import backend.pipeline.marts as marts_mod
from backend.app.main import create_app
from backend.core.config import Settings
from backend.core.db import duckdb_connection
from backend.pipeline.analytics import run_phase5_batch1_analytics_on_connection
from backend.pipeline.analytics_batch2 import run_phase5_batch2_analytics
from backend.pipeline.cleaning import (
    CLEANING_RUNS_TABLE,
    ROW_DISPOSITIONS_TABLE,
    STOCK_CODE_TAXONOMY_TABLE,
    CleaningInvariantError,
    qualify_table,
    run_cleaning_dispositions_on_connection,
)
from backend.pipeline.core import (
    DIM_CUSTOMER_TABLE,
    DIM_DATE_TABLE,
    DIM_PRODUCT_TABLE,
    FACT_INVOICE_LINES_TABLE,
    refresh_core_warehouse_on_connection,
)
from backend.pipeline.ingest import ingest_workbook
from backend.pipeline.marts import (
    MART_COHORT_RETENTION_MONTHLY_TABLE,
    MART_COMMERCIAL_DAILY_TABLE,
    MART_COMMERCIAL_MONTHLY_TABLE,
    MART_CUSTOMER_LIFETIME_KPIS_TABLE,
    MART_EXECUTIVE_KPI_SUMMARY_TABLE,
    refresh_batch1_marts_on_connection,
)
from backend.pipeline.modeling import run_phase6_batch2_pipeline
from backend.pipeline.outliers import run_outlier_and_offset_audit_on_connection
from backend.pipeline.staging import INGESTION_RUNS_TABLE, RAW_TRANSACTIONS_TABLE
from backend.pipeline.validation import run_independent_mart_validation_on_connection
from backend.pipeline.verify import build_source_metadata, write_metadata
from backend.pipeline.workbook import EXPECTED_HEADERS, EXPECTED_SHEETS


def _table_fingerprint(conn: duckdb.DuckDBPyConnection, table_name: str) -> tuple[int, int]:
    qualified = qualify_table(conn, table_name)
    row = conn.execute(
        f"SELECT COUNT(*), COALESCE(BIT_XOR(HASH(src)), 0) FROM {qualified} AS src"
    ).fetchone()
    assert row is not None
    return int(row[0]), int(row[1])


def _snapshot_pipeline_hashes(conn: duckdb.DuckDBPyConnection) -> dict[str, tuple[int, int]]:
    tables = (
        INGESTION_RUNS_TABLE,
        RAW_TRANSACTIONS_TABLE,
        CLEANING_RUNS_TABLE,
        STOCK_CODE_TAXONOMY_TABLE,
        ROW_DISPOSITIONS_TABLE,
        DIM_CUSTOMER_TABLE,
        DIM_DATE_TABLE,
        DIM_PRODUCT_TABLE,
        FACT_INVOICE_LINES_TABLE,
        MART_COMMERCIAL_DAILY_TABLE,
        MART_COMMERCIAL_MONTHLY_TABLE,
        MART_CUSTOMER_LIFETIME_KPIS_TABLE,
        MART_COHORT_RETENTION_MONTHLY_TABLE,
        MART_EXECUTIVE_KPI_SUMMARY_TABLE,
    )
    return {tbl: _table_fingerprint(conn, tbl) for tbl in tables}


def _sheet_for_dt(dt: datetime) -> str:
    return (
        EXPECTED_SHEETS[0]
        if (dt.year == 2009 or (dt.year == 2010 and dt.month <= 11))
        else EXPECTED_SHEETS[1]
    )


def _write_synthetic_retail_workbook(workbook_path: Path) -> Path:
    """Create a deterministic multi-year workbook exercising overlap, Lens 1/2, ML & API edges."""
    sheet1_rows: list[list[object]] = []
    sheet2_rows: list[list[object]] = []
    inv_seq = 500000

    def append_row(sheet: str, row: list[object]) -> None:
        if sheet == EXPECTED_SHEETS[0]:
            sheet1_rows.append(row)
        else:
            sheet2_rows.append(row)

    # 1. Left-censored 2009-12 launch cohort loyal customer 12346 + cross-sheet overlap row
    inv_seq += 1
    append_row(
        EXPECTED_SHEETS[0],
        [
            inv_seq,
            " 85123a ",
            "CREAM HANGING HEART",
            4,
            datetime(2009, 12, 1, 9, 30),
            10.0,
            12346.0,
            "United Kingdom",
        ],
    )
    for dt in (
        datetime(2010, 6, 15, 11, 0),
        datetime(2011, 1, 18, 10, 0),
        datetime(2011, 4, 18, 10, 0),
        datetime(2011, 7, 18, 10, 0),
        datetime(2011, 10, 18, 10, 0),
    ):
        inv_seq += 1
        append_row(
            _sheet_for_dt(dt),
            [inv_seq, "85123A", "CREAM HANGING HEART", 3, dt, 10.0, 12346, "United Kingdom"],
        )

    # Identical cross-sheet Dec 2010 overlap duplicate row stored in BOTH sheets
    inv_seq += 1
    overlap_row = [
        inv_seq,
        "48138",
        "DOORMAT UNION FLAG",
        2,
        datetime(2010, 12, 3, 12, 15),
        12.5,
        12346,
        "United Kingdom",
    ]
    sheet1_rows.append(list(overlap_row))
    sheet2_rows.append(list(overlap_row))

    # 2. Active loyal cohort across UK & France (14 buyers: repeat buys spanning 2010..2011-11)
    for idx in range(14):
        cid = 13001 + idx
        country = "United Kingdom" if idx % 3 != 0 else "France"
        for dt in (
            datetime(2010, 1, 10, 10, 0) + timedelta(days=idx),
            datetime(2010, 9, 5, 10, 0) + timedelta(days=idx),
            datetime(2011, 1, 15, 10, 0) + timedelta(days=idx),
            datetime(2011, 4, 15, 10, 0) + timedelta(days=idx),
            datetime(2011, 7, 15, 10, 0) + timedelta(days=idx),
            datetime(2011, 10, 15, 10, 0) + timedelta(days=idx),
        ):
            inv_seq += 1
            append_row(
                _sheet_for_dt(dt),
                [inv_seq, "85123A", "CREAM HANGING HEART", 2 + (idx % 3), dt, 10.0, cid, country],
            )

    # 3. Dormant repeat cohort (14 buyers active early in 2010, then inactive >90d at cutoff)
    for idx in range(14):
        cid = 14001 + idx
        country = "United Kingdom" if idx % 4 != 0 else "Germany"
        for dt in (
            datetime(2010, 2, 5, 11, 0) + timedelta(days=idx),
            datetime(2010, 5, 10, 11, 0) + timedelta(days=idx),
        ):
            inv_seq += 1
            append_row(
                _sheet_for_dt(dt),
                [inv_seq, "22423", "REGENCY CAKESTAND 3 TIER", 3, dt, 15.0, cid, country],
            )

    # 4. Negative-net SKU + C-cancellation exposure + non-qualifying PADS customer + guest + ops
    inv_seq += 1
    append_row(
        EXPECTED_SHEETS[1],
        [
            inv_seq,
            "21232",
            "STRAWBERRY CERAMIC TRINKET BOX",
            1,
            datetime(2011, 2, 10, 13, 0),
            5.0,
            14001,
            "Germany",
        ],
    )
    append_row(
        EXPECTED_SHEETS[1],
        [
            f"C{inv_seq}",
            "21232",
            "STRAWBERRY CERAMIC TRINKET BOX",
            -3,
            datetime(2011, 2, 11, 13, 0),
            5.0,
            14001,
            "Germany",
        ],
    )
    # Guest (NULL customer ID), POST-only non-qualifying account 19999, operational POST, & bad debt
    inv_seq += 1
    append_row(
        EXPECTED_SHEETS[1],
        [
            inv_seq,
            "84879",
            "ASSORTED COLOUR BIRD ORNAMENT",
            5,
            datetime(2011, 5, 1, 9, 0),
            4.0,
            None,
            "United Kingdom",
        ],
    )
    inv_seq += 1
    append_row(
        EXPECTED_SHEETS[1],
        [inv_seq, "POST", "POSTAGE", 1, datetime(2011, 6, 1, 9, 0), 12.0, 19999, "United Kingdom"],
    )
    inv_seq += 1
    append_row(
        EXPECTED_SHEETS[1],
        [inv_seq, "POST", "POSTAGE", 1, datetime(2011, 6, 2, 10, 0), 18.0, 13001, "France"],
    )
    append_row(
        EXPECTED_SHEETS[0],
        [
            "A506401",
            "B",
            "Adjust bad debt",
            1,
            datetime(2010, 4, 29, 13, 36),
            -120.0,
            None,
            "United Kingdom",
        ],
    )
    # Final partial day anchor (2011-12-09 12:50:00) for partial/complete period checks
    inv_seq += 1
    append_row(
        EXPECTED_SHEETS[1],
        [
            inv_seq,
            "85123A",
            "CREAM HANGING HEART",
            1,
            datetime(2011, 12, 9, 12, 50),
            10.0,
            13001,
            "France",
        ],
    )

    workbook_path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    s1 = wb.active
    assert s1 is not None
    s1.title = EXPECTED_SHEETS[0]
    s1.append(list(EXPECTED_HEADERS))
    for r in sheet1_rows:
        s1.append(r)

    s2 = wb.create_sheet(title=EXPECTED_SHEETS[1])
    s2.append(list(EXPECTED_HEADERS))
    for r in sheet2_rows:
        s2.append(r)

    wb.save(workbook_path)
    wb.close()
    return workbook_path


def test_end_to_end_workbook_through_marts_analytics_ml_and_fastapi(tmp_path: Path) -> None:
    """Verify full handoff: .xlsx -> Staging -> Core -> Marts/Validation -> P5 -> P6 -> API."""
    wb_path = _write_synthetic_retail_workbook(tmp_path / "data" / "raw" / "synthetic_retail.xlsx")
    meta_path = tmp_path / "data" / "metadata" / "source.json"
    db_path = tmp_path / "data" / "warehouse" / "datalens.duckdb"
    p6_dir = tmp_path / "reports" / "phase6"

    meta = build_source_metadata(wb_path)
    write_metadata(meta, meta_path)

    settings = Settings(
        _env_file=None,
        raw_xlsx_path=wb_path,
        metadata_path=meta_path,
        duckdb_path=db_path,
    )

    # 1. Phase 2: Real Excel ingestion + checksum verification
    ingest_res = ingest_workbook(
        wb_path,
        db_path,
        metadata_path=meta_path,
        verify_checksum=True,
        settings=settings,
    )
    assert ingest_res.checksum_verified is True
    assert ingest_res.total_rows_staged > 0

    # 2. Phase 3 + Phase 4 + Phase 5.1 (write stages on DuckDB)
    with duckdb_connection(db_path, read_only=False, settings=settings) as conn:
        clean_res = run_cleaning_dispositions_on_connection(conn)
        assert (
            clean_res.overlap_duplicates_removed == 1
        )  # Cross-sheet Dec 2010 overlap row deduplicated
        run_outlier_and_offset_audit_on_connection(conn)
        core_res = refresh_core_warehouse_on_connection(conn)
        assert core_res.fact.fact_row_count == ingest_res.total_rows_staged - 1

        mart_res = refresh_batch1_marts_on_connection(conn)
        val_report = run_independent_mart_validation_on_connection(conn)
        assert val_report.checks_failed == 0
        assert val_report.discrepancies == ()

        p5_b1 = run_phase5_batch1_analytics_on_connection(conn)
        assert (
            p5_b1.rfm_customer_count == 29
        )  # 1 (12346) + 14 loyal + 14 dormant; excludes 19999 & guest
        hashes_before_ro = _snapshot_pipeline_hashes(conn)

    # 3. Phase 5 Batch 2 (read-only statistical & return analysis)
    p5_b2 = run_phase5_batch2_analytics(db_path, seed=20261129, resamples=100, settings=settings)
    assert p5_b2.customer_behavior.qualifying_customers == 29
    assert p5_b2.product_performance.confirmed_merchandise_skus == 5
    assert p5_b2.product_performance.negative_net_merchandise_skus == 1  # SKU 21232

    # 4. Phase 6 Batch 1 & Batch 2 (PIT features + ML pipeline + artifact emission)
    p6_res = run_phase6_batch2_pipeline(
        db_path,
        n_bootstrap=40,
        output_dir=p6_dir,
        write_artifacts=True,
        settings=settings,
        created_at_utc="2026-11-29T00:00:00Z",
    )
    assert p6_res.metadata_path is not None and p6_res.metadata_path.exists()
    assert p6_res.predictions_path is not None and p6_res.predictions_path.exists()
    meta_json = json.loads(p6_res.metadata_path.read_text(encoding="utf-8"))
    assert meta_json["selected_model_name"] in meta_json["candidates"]
    with p6_res.predictions_path.open("r", encoding="utf-8", newline="") as handle:
        pred_rows = list(csv.DictReader(handle))
    assert len(pred_rows) == len(p6_res.predictions) > 0

    # 5. Phase 7 FastAPI consumption & cross-stage numerical reconciliation
    client = TestClient(create_app(settings))

    ov_resp = client.get("/api/v1/overview")
    assert ov_resp.status_code == 200
    ov = ov_resp.json()
    assert ov["latest_mart_refresh_run_id"] == mart_res.mart_refresh_run_id
    assert ov["qualifying_customer_count"] == p5_b1.rfm_customer_count == 29
    assert ov["identified_customer_count"] == 30  # Includes non-qualifying PADS account 19999
    assert ov["deduped_fact_lines"] == core_res.fact.fact_row_count
    assert Decimal(str(ov["gross_merchandise_sales"])).quantize(Decimal("0.01")) == (
        p5_b2.product_performance.merchandise_gms.quantize(Decimal("0.01"))
    )

    rev_full = client.get("/api/v1/revenue/timeseries?granularity=monthly&include_partial=true")
    assert rev_full.status_code == 200
    rev_complete = client.get(
        "/api/v1/revenue/timeseries?granularity=monthly&include_partial=false"
    )
    assert rev_complete.status_code == 200
    assert any(p["is_partial_period"] for p in rev_full.json()["items"])
    assert not any(p["is_partial_period"] for p in rev_complete.json()["items"])

    coh_excl = client.get("/api/v1/cohorts/retention?exclude_left_censored_2009_12=true")
    assert coh_excl.status_code == 200
    assert all(c["cohort_year_month"] != "2009-12" for c in coh_excl.json()["cohorts"])

    cust_qual = client.get("/api/v1/customers")
    assert cust_qual.status_code == 200
    assert cust_qual.json()["pagination"]["total_items"] == 29
    cust_all = client.get("/api/v1/customers?qualifying_only=false")
    assert cust_all.status_code == 200
    assert cust_all.json()["pagination"]["total_items"] == 30
    assert any(c["customer_id"] == 19999 for c in cust_all.json()["items"])

    assert client.get("/api/v1/customers/12346").status_code == 200
    assert client.get("/api/v1/customers/3").status_code == 404
    assert client.get("/api/v1/customers?min_spend=inf").status_code == 422
    assert client.get("/api/v1/products?min_gms=inf").status_code == 422
    assert client.get("/api/v1/products/returns/summary?min_gms=nan").status_code == 422

    prod_search = client.get("/api/v1/products?search=48138")
    assert prod_search.status_code == 200
    assert prod_search.json()["pagination"]["total_items"] == 1
    assert prod_search.json()["items"][0]["gms"] == pytest.approx(
        25.0
    )  # Deduplicated from overlap!

    prod_ret = client.get("/api/v1/products/returns/summary")
    assert prod_ret.status_code == 200
    assert prod_ret.json()["negative_net_merchandise_skus"] == 1

    # Segment query for dormant repeat buyers matches Phase 5 dormant group cleanly (14 buyers)
    seg_dormant = client.post(
        "/api/v1/segments/query",
        json={
            "combinator": "and",
            "filters": [
                {"field": "is_active_trailing_90d_at_cutoff", "operator": "eq", "value": False},
                {"field": "is_repeat_customer_invoice", "operator": "eq", "value": True},
            ],
            "page": 1,
            "page_size": 50,
        },
    )
    assert seg_dormant.status_code == 200
    assert seg_dormant.json()["summary"]["total_customers"] == 14

    # 6. Strict read-only preservation check across P5.2, P6, and P7 API requests
    with duckdb_connection(db_path, read_only=True, settings=settings) as conn:
        assert _snapshot_pipeline_hashes(conn) == hashes_before_ro


def test_marts_failure_locks_api_readiness_and_recovers_after_clean_refresh(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify mart refresh failure fails API closed (503) without corrupting data, then recovers."""
    wb_path = _write_synthetic_retail_workbook(tmp_path / "recovery.xlsx")
    meta_path = tmp_path / "source.json"
    db_path = tmp_path / "recovery.duckdb"
    write_metadata(build_source_metadata(wb_path), meta_path)
    settings = Settings(
        _env_file=None,
        raw_xlsx_path=wb_path,
        metadata_path=meta_path,
        duckdb_path=db_path,
    )

    base_dt = datetime(2026, 11, 29, 12, 0, 0, tzinfo=UTC)
    step = 0

    class _FixedDateTime:
        @staticmethod
        def now(*_args: object, **_kwargs: object) -> datetime:
            nonlocal step
            step += 1
            return base_dt + timedelta(seconds=step)

    monkeypatch.setattr(marts_mod, "datetime", _FixedDateTime)

    ingest_workbook(wb_path, db_path, metadata_path=meta_path, settings=settings)
    with duckdb_connection(db_path, read_only=False, settings=settings) as conn:
        run_cleaning_dispositions_on_connection(conn)
        run_outlier_and_offset_audit_on_connection(conn)
        refresh_core_warehouse_on_connection(conn)
        initial_mart = refresh_batch1_marts_on_connection(conn)
        initial_mart_hashes = _snapshot_pipeline_hashes(conn)

    client = TestClient(create_app(settings))
    first_ov = client.get("/api/v1/overview")
    assert first_ov.status_code == 200
    assert first_ov.json()["latest_mart_refresh_run_id"] == initial_mart.mart_refresh_run_id

    # Trigger an atomic failure during a subsequent marts refresh
    with duckdb_connection(db_path, read_only=False, settings=settings) as conn:
        with pytest.raises(CleaningInvariantError):
            refresh_batch1_marts_on_connection(conn, sql_dir=tmp_path / "missing_sql_dir")
        # All prior mart tables remain bit-for-bit preserved after rollback
        assert _snapshot_pipeline_hashes(conn) == initial_mart_hashes

    # Because latest mart_refresh_runs record is 'failed', API fails closed (503 marts_not_ready)
    degraded = client.get("/api/v1/overview")
    assert degraded.status_code == 503
    assert degraded.json()["error_code"] == "marts_not_ready"

    # Recovery refresh restores API availability cleanly
    with duckdb_connection(db_path, read_only=False, settings=settings) as conn:
        recovered_mart = refresh_batch1_marts_on_connection(conn)
    recovered_ov = client.get("/api/v1/overview")
    assert recovered_ov.status_code == 200
    assert recovered_ov.json()["latest_mart_refresh_run_id"] == recovered_mart.mart_refresh_run_id
