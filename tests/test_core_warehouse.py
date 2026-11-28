"""Deterministic tests for Phase 3 Tasks 3.6–3.9: outliers, dimensions, fact, and RI."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest

from backend.core.db import duckdb_connection
from backend.pipeline.cleaning import (
    CLEANING_RUNS_TABLE,
    ROW_DISPOSITIONS_TABLE,
    STOCK_CODE_TAXONOMY_TABLE,
    CleaningInvariantError,
    qualify_table,
    run_cleaning_dispositions,
    run_cleaning_dispositions_on_connection,
)
from backend.pipeline.core import (
    CORE_REFRESH_RUNS_TABLE,
    DIM_CUSTOMER_TABLE,
    DIM_DATE_TABLE,
    DIM_PRODUCT_TABLE,
    FACT_INVOICE_LINES_TABLE,
    MissingOutlierAuditError,
    refresh_core_warehouse,
    refresh_core_warehouse_on_connection,
    run_core_dimensions_on_connection,
    run_core_fact_on_connection,
)
from backend.pipeline.outliers import (
    CROSS_CATEGORY_OFFSET_AUDIT_TABLE,
    OUTLIER_AUDIT_RUNS_TABLE,
    OUTLIER_THRESHOLD_AUDIT_TABLE,
    ROW_OUTLIER_FLAGS_TABLE,
    MissingCleaningSnapshotError,
    run_outlier_and_offset_audit,
    run_outlier_and_offset_audit_on_connection,
)
from backend.pipeline.staging import (
    INGESTION_RUNS_TABLE,
    RAW_TRANSACTIONS_TABLE,
    IngestionRunStart,
    clear_staged_transactions,
    finalize_ingestion_run,
    initialize_staging_schema,
    insert_staging_batch,
    record_ingestion_run_start,
)
from backend.pipeline.workbook import StagedSourceRow


def _row(
    sheet: str,
    excel_row: int,
    invoice: str | None,
    stock_code: str | None,
    description: str | None,
    quantity: int | None,
    invoice_date: datetime | None,
    price: str | Decimal | None,
    customer_id: int | None,
    country: str | None = "United Kingdom",
) -> StagedSourceRow:
    return StagedSourceRow(
        source_sheet=sheet,
        excel_row=excel_row,
        invoice=invoice,
        stock_code=stock_code,
        description=description,
        quantity=quantity,
        invoice_date=invoice_date,
        price=Decimal(price) if isinstance(price, str) else price,
        customer_id=customer_id,
        country=country,
    )


def _seed_staging(
    conn: duckdb.DuckDBPyConnection,
    rows: list[StagedSourceRow],
    *,
    run_id: str = "ingest_core_synth_001",
    sha256: str = "c" * 64,
) -> str:
    initialize_staging_schema(conn)
    now = datetime.now(tz=UTC).replace(microsecond=0, tzinfo=None)
    s1_count = sum(1 for r in rows if r.source_sheet == "Year 2009-2010")
    s2_count = sum(1 for r in rows if r.source_sheet == "Year 2010-2011")

    record_ingestion_run_start(
        conn,
        IngestionRunStart(
            ingestion_run_id=run_id,
            source_filename="synthetic_core.xlsx",
            source_path="synthetic_core.xlsx",
            source_sha256=sha256,
            source_size_bytes=2048,
            checksum_verified=True,
            started_at_utc=now,
            worksheets_expected="Year 2009-2010,Year 2010-2011",
        ),
        initial_status="running",
    )
    conn.begin()
    clear_staged_transactions(conn)
    insert_staging_batch(conn, rows, ingestion_run_id=run_id, ingested_at_utc=now)
    conn.commit()
    finalize_ingestion_run(
        conn,
        ingestion_run_id=run_id,
        completed_at_utc=now,
        status="succeeded",
        worksheets_ingested="Year 2009-2010,Year 2010-2011",
        rows_read_sheet1=s1_count,
        rows_read_sheet2=s2_count,
        rows_read_total=len(rows),
        rows_staged_total=len(rows),
    )
    return run_id


def _build_rich_synthetic_rows() -> list[StagedSourceRow]:
    """Deterministic multi-scenario fixture exercising Tasks 3.6–3.9 rules."""
    rows: list[StagedSourceRow] = []
    next_s1 = 2
    next_s2 = 2

    def add_s1(
        invoice: str,
        stock_code: str,
        desc: str | None,
        qty: int,
        dt: datetime,
        price: str,
        cust: int | None,
        country: str = "United Kingdom",
    ) -> None:
        nonlocal next_s1
        rows.append(
            _row(
                "Year 2009-2010", next_s1, invoice, stock_code, desc, qty, dt, price, cust, country
            )
        )
        next_s1 += 1

    def add_s2(
        invoice: str,
        stock_code: str,
        desc: str | None,
        qty: int,
        dt: datetime,
        price: str,
        cust: int | None,
        country: str = "United Kingdom",
    ) -> None:
        nonlocal next_s2
        rows.append(
            _row(
                "Year 2010-2011", next_s2, invoice, stock_code, desc, qty, dt, price, cust, country
            )
        )
        next_s2 += 1

    # Baseline 24 retail lines (>= 20 paid merch rows so Tukey Q3 + 3*IQR runs cleanly).
    # Non-overlap Sheet 1 rows stay < 2010-12-01 (Nov 26..30, skipping Sat Nov 27 & Mon Nov 29);
    # matched cross-sheet overlap sits on 2010-12-01; non-overlap Sheet 2 stays >= 2010-12-10.
    base_dt = datetime(2010, 11, 26, 9, 0, 0)
    for idx in range(24):
        qty = 1 + (idx % 4)
        price = f"{2 + (idx % 3)}.5000"
        add_s1(
            f"5370{idx:02d}",
            "85123A",
            "WHITE HANGING HEART T-LIGHT HOLDER",
            qty,
            base_dt + timedelta(minutes=idx * 5),
            price,
            1001,
        )

    # Multi-timestamp invoice (Sunday 2010-11-28, 60s span) & within-sheet repeat line.
    add_s1(
        "537100",
        "22423",
        "REGENCY CAKESTAND 3 TIER",
        2,
        datetime(2010, 11, 28, 10, 0),
        "12.7500",
        1002,
    )
    add_s1(
        "537100",
        "22423",
        "REGENCY CAKESTAND 3 TIER",
        2,
        datetime(2010, 11, 28, 10, 0),
        "12.7500",
        1002,
    )
    add_s1(
        "537100",
        "PADS",
        "PADS TO MATCH ALL CUSHIONS",
        1,
        datetime(2010, 11, 28, 10, 1),
        "0.0010",
        1002,
    )

    # Cross-sheet overlap duplicate pair inside [2010-12-01, 2010-12-10).
    add_s1(
        "537200",
        "85123A",
        "WHITE HANGING HEART T-LIGHT HOLDER",
        3,
        datetime(2010, 12, 1, 11, 0),
        "2.5500",
        1001,
    )
    add_s2(
        "537200",
        "85123A",
        "WHITE HANGING HEART T-LIGHT HOLDER",
        3,
        datetime(2010, 12, 1, 11, 0),
        "2.5500",
        1001,
    )

    # Guest unidentified paid merchandise line (must stay in fact with NULL customer_id).
    add_s2(
        "538500",
        "85123A",
        "WHITE HANGING HEART T-LIGHT HOLDER",
        4,
        datetime(2010, 12, 10, 14, 0),
        "2.5500",
        None,
    )

    # Non-qualifying customer (only a cancellation; zero qualifying paid lines).
    add_s1(
        "C537300",
        "85123A",
        "WHITE HANGING HEART T-LIGHT HOLDER",
        -1,
        datetime(2010, 11, 30, 9, 0),
        "2.5500",
        1003,
    )

    # Multi-country customer behavior:
    # Cust 1004: 2 qualifying EIRE invoices vs 2 qualifying UK -> tie-break by latest -> EIRE.
    # Cust 1005: 2 UK merch invoices + 1 ADJUST EIRE -> multi=True, qual_multi=False.
    add_s1(
        "537401",
        "85123A",
        "WHITE HANGING HEART T-LIGHT HOLDER",
        1,
        datetime(2010, 11, 28, 11, 0),
        "2.5500",
        1004,
        "United Kingdom",
    )
    add_s1(
        "537402",
        "85123A",
        "WHITE HANGING HEART T-LIGHT HOLDER",
        1,
        datetime(2010, 11, 28, 12, 0),
        "2.5500",
        1004,
        "United Kingdom",
    )
    add_s1(
        "537403",
        "85123A",
        "WHITE HANGING HEART T-LIGHT HOLDER",
        1,
        datetime(2010, 11, 30, 9, 0),
        "2.5500",
        1004,
        "EIRE",
    )
    add_s1(
        "537404",
        "85123A",
        "WHITE HANGING HEART T-LIGHT HOLDER",
        1,
        datetime(2010, 11, 30, 16, 0),
        "2.5500",
        1004,
        "EIRE",
    )
    add_s2(
        "538601",
        "85123A",
        "WHITE HANGING HEART T-LIGHT HOLDER",
        1,
        datetime(2010, 12, 10, 9, 0),
        "2.5500",
        1005,
        "United Kingdom",
    )
    add_s2(
        "538602",
        "ADJUST",
        "Adjustment by peter on Jun 25 2010",
        1,
        datetime(2010, 12, 10, 9, 30),
        "50.0000",
        1005,
        "EIRE",
    )

    # Product description precedence & non-mixing:
    # 47503J: 'BETA NAME' has 2 invoices vs 'ALPHA NAME' 1 -> 'BETA NAME'.
    # 21701: C-cancel + writeoff only -> canonical_merchandise_description=NULL.
    # 85999: unresolved writeoff only -> canonical_merchandise_description=NULL.
    add_s1("537501", "47503J", "ALPHA NAME", 1, datetime(2010, 11, 30, 9, 0), "1.9500", 1001)
    add_s1("537502", " 47503j ", "BETA NAME", 1, datetime(2010, 11, 28, 13, 0), "1.9500", 1001)
    add_s1("537503", "47503J", "BETA NAME", 1, datetime(2010, 11, 28, 14, 0), "1.9500", 1001)
    add_s1(
        "C537504",
        "21701",
        "MINI SUSHI MAGNETS",
        -2,
        datetime(2010, 11, 30, 10, 0),
        "1.6900",
        1001,
    )
    add_s1("537505", "21701", "No Stock", -10, datetime(2010, 11, 30, 10, 5), "0.0000", None)
    add_s1("537506", "85999", "damages", -5, datetime(2010, 11, 30, 10, 10), "0.0000", None)

    # Test record (retained in fact_invoice_lines, excluded from Lens 1 / Lens 2 / cancellations).
    add_s1(
        "490001",
        "TEST001",
        "This is a test product.",
        1,
        datetime(2010, 11, 30, 12, 0),
        "4.5000",
        1001,
    )

    # Task 3.6 cases:
    # (a) Cross-category monetary offset: 556444 (merch 22502 +38970.00) <-> C556445 (M -38970.00)
    add_s2(
        "556444",
        "22502",
        "PICNIC BASKET WICKER 60 PIECES",
        60,
        datetime(2010, 12, 10, 10, 0),
        "649.5000",
        1006,
    )
    add_s2("C556445", "M", "Manual", -1, datetime(2010, 12, 10, 10, 5), "38970.0000", 1006)

    # (b) Legitimate extreme wholesale reversal pair: 581483 <-> C581484 (±80995, ±168469.60)
    add_s2(
        "581483",
        "23843",
        "PAPER CRAFT , LITTLE BIRDIE",
        80995,
        datetime(2010, 12, 10, 11, 0),
        "2.0800",
        1007,
    )
    add_s2(
        "C581484",
        "23843",
        "PAPER CRAFT , LITTLE BIRDIE",
        -80995,
        datetime(2010, 12, 10, 11, 15),
        "2.0800",
        1007,
    )

    # (c) Suspicious zero-price bulk line: 578841 (qty=12540, price=0)
    add_s2(
        "578841",
        "85123A",
        "WHITE HANGING HEART T-LIGHT HOLDER",
        12540,
        datetime(2010, 12, 10, 12, 0),
        "0.0000",
        1008,
    )

    # (d) Bad-debt A-prefixed offset: A563185 (+11062.06) <-> A563186 / A563187 (-11062.06)
    add_s2("A563185", "B", "Adjust bad debt", 1, datetime(2010, 12, 10, 14, 50), "11062.0600", None)
    add_s2(
        "A563186", "B", "Adjust bad debt", 1, datetime(2010, 12, 10, 14, 51), "-11062.0600", None
    )
    add_s2(
        "A563187", "B", "Adjust bad debt", 1, datetime(2010, 12, 10, 14, 52), "-11062.0600", None
    )

    return rows


def test_task36_outliers_tukey_cross_category_offset_and_rollback() -> None:
    rows = _build_rich_synthetic_rows()
    with duckdb_connection(":memory:") as conn:
        _seed_staging(conn, rows, run_id="ingest_t36")
        run_cleaning_dispositions_on_connection(conn)

        res = run_outlier_and_offset_audit_on_connection(conn)
        assert res.raw_rows_total == len(rows)
        assert res.deduped_rows_total == len(rows) - 1
        assert res.abs_qty_ge_1000_rows == 3  # 581483, C581484, 578841
        assert res.abs_qty_ge_10000_rows == 3
        assert res.abs_val_ge_10000_rows == 7  # 556444, C556445, 581483, C581484, A563185..87
        assert res.abs_val_ge_25000_rows == 4  # 556444, C556445, 581483, C581484
        assert res.abs_val_ge_50000_rows == 2  # 581483, C581484
        assert res.cross_category_offset_pairs == 1
        assert res.same_sku_reversal_pairs == 1
        assert res.bad_debt_offset_pairs == 0

        thresh_tbl = qualify_table(conn, OUTLIER_THRESHOLD_AUDIT_TABLE)
        flags_tbl = qualify_table(conn, ROW_OUTLIER_FLAGS_TABLE)
        offset_tbl = qualify_table(conn, CROSS_CATEGORY_OFFSET_AUDIT_TABLE)
        runs_tbl = qualify_table(conn, OUTLIER_AUDIT_RUNS_TABLE)

        methods = dict(
            conn.execute(f"SELECT metric_name, fence_method FROM {thresh_tbl}").fetchall()
        )
        assert methods == {
            "abs_quantity": "tukey_q3_plus_3iqr",
            "abs_line_value": "tukey_q3_plus_3iqr",
            "cross_category_offset_min_value": "exploratory_fixed_minimum_heuristic",
        }

        thresh_meta = {
            r[0]: r[1:]
            for r in conn.execute(
                f"""
                SELECT
                    metric_name,
                    threshold_status,
                    threshold_source,
                    tukey_outer_fence IS NOT NULL,
                    business_threshold_1 IS NOT NULL,
                    exploratory_heuristic_threshold
                FROM {thresh_tbl}
                """
            ).fetchall()
        }
        assert thresh_meta["abs_quantity"] == (
            "approved_tukey_and_task3_1_tiers",
            "empirical_distribution_and_cleaning_policy",
            True,
            True,
            None,
        )
        assert thresh_meta["abs_line_value"] == (
            "approved_tukey_and_task3_1_tiers",
            "empirical_distribution_and_cleaning_policy",
            True,
            True,
            None,
        )
        assert thresh_meta["cross_category_offset_min_value"] == (
            "exploratory_unapproved_heuristic",
            "inferred_investigation_heuristic_not_in_task3_1_policy",
            False,
            False,
            Decimal("100.0000"),
        )
        assert len(res.heuristic_summaries) == 1
        assert res.heuristic_summaries[0].heuristic_threshold == Decimal("100.0000")
        assert res.heuristic_summaries[0].threshold_status == "exploratory_unapproved_heuristic"

        cross_pair = conn.execute(
            f"""
            SELECT
                anchor_invoice,
                anchor_stock_code_category,
                offset_invoice,
                offset_stock_code_category,
                net_line_value
            FROM {offset_tbl}
            WHERE offset_type = 'cross_category_monetary_offset'
            """
        ).fetchone()
        assert cross_pair == (
            "556444",
            "confirmed_merchandise",
            "C556445",
            "other_confirmed_operational",
            Decimal("0.0000"),
        )

        # Verify classifications separate suspicious zero-price bulk vs wholesale reversals.
        disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)
        cls_by_inv = {
            r[0]: r[1]
            for r in conn.execute(
                f"""
                SELECT d.invoice, f.outlier_classification
                FROM {flags_tbl} AS f
                INNER JOIN {disp_tbl} AS d
                   ON f.source_sheet = d.source_sheet
                  AND f.excel_row = d.excel_row
                WHERE NOT d.is_overlap_duplicate
                """
            ).fetchall()
        }
        assert cls_by_inv["556444"] == "cross_category_offset_pair"
        assert cls_by_inv["C556445"] == "cross_category_offset_pair"
        assert cls_by_inv["581483"] == "legitimate_wholesale_reversal"
        assert cls_by_inv["C581484"] == "legitimate_wholesale_reversal"
        assert cls_by_inv["578841"] == "suspicious_zero_price_bulk"
        assert cls_by_inv["A563185"] == "accounting_adjustment_extreme"
        assert cls_by_inv["A563186"] == "accounting_adjustment_extreme"
        assert cls_by_inv["A563187"] == "accounting_adjustment_extreme"

        bad_debt_audit_rows = conn.execute(
            f"SELECT COUNT(*) FROM {offset_tbl} WHERE offset_type = 'bad_debt_adjustment_offset'"
        ).fetchone()
        assert bad_debt_audit_rows == (0,)
        bad_debt_flags = conn.execute(
            f"""
            SELECT d.invoice, d.disposition_class, f.has_bad_debt_offset
            FROM {flags_tbl} AS f
            INNER JOIN {disp_tbl} AS d
               ON f.source_sheet = d.source_sheet
              AND f.excel_row = d.excel_row
            WHERE d.is_bad_debt_adjustment
            ORDER BY d.invoice
            """
        ).fetchall()
        assert bad_debt_flags == [
            ("A563185", "bad_debt_adjustment_A", False),
            ("A563186", "bad_debt_adjustment_A", False),
            ("A563187", "bad_debt_adjustment_A", False),
        ]

        # Overlap duplicate must stay marked 'overlap_duplicate' with zero outlier flags.
        overlap_flag = conn.execute(
            f"""
            SELECT outlier_classification, is_any_outlier_or_offset
            FROM {flags_tbl}
            WHERE is_overlap_duplicate
            """
        ).fetchone()
        assert overlap_flag == ("overlap_duplicate", False)

        # Rollback preserves prior outlier audit snapshot & logs failed audit run cleanly.
        snap_flags = conn.execute(
            f"SELECT * FROM {flags_tbl} ORDER BY source_sheet, excel_row"
        ).fetchall()
        snap_offsets = conn.execute(
            f"SELECT * FROM {offset_tbl} ORDER BY offset_type, anchor_invoice, offset_invoice"
        ).fetchall()

        def _inject_fail(_c: duckdb.DuckDBPyConnection) -> None:
            raise RuntimeError("Simulated outlier hook failure token=topsecret999")

        with pytest.raises(RuntimeError, match="Simulated outlier hook failure"):
            run_outlier_and_offset_audit_on_connection(conn, _test_hook_after_insert=_inject_fail)

        assert (
            conn.execute(f"SELECT * FROM {flags_tbl} ORDER BY source_sheet, excel_row").fetchall()
            == snap_flags
        )
        assert (
            conn.execute(
                f"SELECT * FROM {offset_tbl} ORDER BY offset_type, anchor_invoice, offset_invoice"
            ).fetchall()
            == snap_offsets
        )
        statuses = conn.execute(
            f"SELECT status, error_message FROM {runs_tbl} ORDER BY started_at_utc, audit_run_id"
        ).fetchall()
        assert len(statuses) == 2
        assert any(s == "failed" and "[REDACTED]" in str(err) for s, err in statuses)


def test_stepwise_task37_dimensions_task38_fact_and_referential_integrity(
    tmp_path: Path,
) -> None:
    rows = _build_rich_synthetic_rows()
    db_path = tmp_path / "core_stepwise.duckdb"

    with duckdb_connection(db_path, read_only=False) as conn:
        _seed_staging(conn, rows, run_id="ingest_step")
        clean_res = run_cleaning_dispositions_on_connection(conn)
        run_outlier_and_offset_audit_on_connection(conn)

        # Step 1: Task 3.7 build dimensions standalone.
        dims_res = run_core_dimensions_on_connection(conn)
        assert dims_res.dimensions.customer_count == 8  # 1001..1008
        assert dims_res.dimensions.qualifying_customer_count == 6  # excludes 1003 & 1008
        assert dims_res.dimensions.null_primary_country_customers == 2
        assert dims_res.dimensions.multi_country_customers == 2  # 1004 & 1005
        assert dims_res.dimensions.qualifying_multi_country_customers == 1  # only 1004
        assert dims_res.dimensions.product_count == 12
        assert dims_res.dimensions.date_count == 15  # 2010-11-26 .. 2010-12-10
        assert dims_res.dimensions.saturday_closures == 2  # 2010-11-27, 2010-12-04
        assert dims_res.dimensions.holiday_closures == 8  # Nov 29 + Dec 2,3,5..9

        # Step 2: Task 3.8 fact builds cleanly on top of populated dimensions.
        fact_res = run_core_fact_on_connection(conn)
        assert fact_res.source_cleaning_run_id == clean_res.cleaning_run_id
        assert fact_res.fact.fact_row_count == len(rows) - 1
        assert fact_res.fact.test_record_rows == 1
        assert fact_res.fact.nominal_price_rows == 1
        assert fact_res.fact.unidentified_fact_rows == 6  # 538500, 537505, 537506, A563185..87
        assert fact_res.fact.multi_timestamp_invoice_count == 1  # 537100

        # Standalone run_core_dimensions_on_connection fails closed when fact holds FKs.
        with pytest.raises(CleaningInvariantError, match="refresh_core_warehouse_on_connection"):
            run_core_dimensions_on_connection(conn)

        # Physical DuckDB FOREIGN KEY constraint blocks orphan customer inserts directly.
        fact_tbl = qualify_table(conn, FACT_INVOICE_LINES_TABLE)
        with pytest.raises(duckdb.ConstraintException):
            conn.execute(
                f"""
                INSERT INTO {fact_tbl} (
                    core_refresh_run_id, cleaning_run_id, outlier_audit_run_id,
                    source_ingestion_run_id, source_sheet, excel_row, invoice, stock_code_raw,
                    stock_code_canonical, stock_code_category, description_raw, quantity,
                    invoice_date, invoice_event_timestamp, has_multi_timestamp_invoice,
                    calendar_date, price, line_value, customer_id, country, disposition_class,
                    is_customer_identified, is_test_record, is_cancellation,
                    is_bad_debt_adjustment, is_inventory_writeoff, is_zero_price,
                    is_nominal_price, is_operational_charge, is_lens1_commercial,
                    is_lens2_qualifying_purchase, is_revenue_included, is_abs_qty_ge_1000,
                    is_abs_qty_ge_10000, is_abs_val_ge_10000, is_abs_val_ge_25000,
                    is_abs_val_ge_50000, is_tukey_qty_extreme, is_tukey_val_extreme,
                    has_cross_category_offset, has_same_sku_reversal_offset, has_bad_debt_offset,
                    outlier_classification, is_any_outlier_or_offset
                )
                VALUES (
                    'bad', 'bad', 'bad', 'bad', 'Year 2009-2010', 999999, '999999', '85123A',
                    '85123A', 'confirmed_merchandise', 'BAD CUST FK', 1,
                    TIMESTAMP '2010-12-03 10:00:00', TIMESTAMP '2010-12-03 10:00:00', FALSE,
                    DATE '2010-12-03', 1.0000, 1.0000, 999999, 'United Kingdom',
                    'valid_paid_merchandise_identified', TRUE, FALSE, FALSE, FALSE, FALSE,
                    FALSE, FALSE, FALSE, TRUE, TRUE, TRUE, FALSE, FALSE, FALSE, FALSE, FALSE,
                    FALSE, FALSE, FALSE, FALSE, FALSE, 'normal', FALSE
                )
                """
            )


def test_task39_semantic_rules_tie_breaks_precision_conservation_and_idempotency(
    tmp_path: Path,
) -> None:
    rows = _build_rich_synthetic_rows()
    db_path = tmp_path / "full_core.duckdb"

    with duckdb_connection(db_path, read_only=False) as conn:
        _seed_staging(conn, rows, run_id="ingest_idemp")

    run_cleaning_dispositions(db_path)
    run_outlier_and_offset_audit(db_path)

    # Snapshot staging + cleaning before refreshing core (ADR-001 non-mutation guarantee).
    with duckdb_connection(db_path, read_only=True) as conn:
        raw_tbl = qualify_table(conn, RAW_TRANSACTIONS_TABLE)
        ing_tbl = qualify_table(conn, INGESTION_RUNS_TABLE)
        disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)
        tax_tbl = qualify_table(conn, STOCK_CODE_TAXONOMY_TABLE)
        clean_runs_tbl = qualify_table(conn, CLEANING_RUNS_TABLE)
        out_flags_tbl = qualify_table(conn, ROW_OUTLIER_FLAGS_TABLE)

        snap_raw = conn.execute(
            f"SELECT * FROM {raw_tbl} ORDER BY source_sheet, excel_row"
        ).fetchall()
        snap_ing = conn.execute(f"SELECT * FROM {ing_tbl} ORDER BY ingestion_run_id").fetchall()
        snap_disp = conn.execute(
            f"SELECT * FROM {disp_tbl} ORDER BY source_sheet, excel_row"
        ).fetchall()
        snap_tax = conn.execute(f"SELECT * FROM {tax_tbl} ORDER BY stock_code_canonical").fetchall()
        snap_cruns = conn.execute(
            f"SELECT * FROM {clean_runs_tbl} ORDER BY cleaning_run_id"
        ).fetchall()
        snap_oflags = conn.execute(
            f"SELECT * FROM {out_flags_tbl} ORDER BY source_sheet, excel_row"
        ).fetchall()

    ref1 = refresh_core_warehouse(db_path)
    ref2 = refresh_core_warehouse(db_path)
    assert ref1.core_refresh_run_id != ref2.core_refresh_run_id
    assert ref1.dimensions == ref2.dimensions
    assert ref1.fact == ref2.fact

    with duckdb_connection(db_path, read_only=True) as conn:
        raw_tbl = qualify_table(conn, RAW_TRANSACTIONS_TABLE)
        ing_tbl = qualify_table(conn, INGESTION_RUNS_TABLE)
        disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)
        tax_tbl = qualify_table(conn, STOCK_CODE_TAXONOMY_TABLE)
        clean_runs_tbl = qualify_table(conn, CLEANING_RUNS_TABLE)
        out_flags_tbl = qualify_table(conn, ROW_OUTLIER_FLAGS_TABLE)
        dim_cust_tbl = qualify_table(conn, DIM_CUSTOMER_TABLE)
        dim_prod_tbl = qualify_table(conn, DIM_PRODUCT_TABLE)
        dim_date_tbl = qualify_table(conn, DIM_DATE_TABLE)
        fact_tbl = qualify_table(conn, FACT_INVOICE_LINES_TABLE)

        # ADR-001 guarantee: staging and cleaning snapshots stay untouched by core refreshes.
        assert (
            conn.execute(f"SELECT * FROM {raw_tbl} ORDER BY source_sheet, excel_row").fetchall()
            == snap_raw
        )
        assert (
            conn.execute(f"SELECT * FROM {ing_tbl} ORDER BY ingestion_run_id").fetchall()
            == snap_ing
        )
        assert (
            conn.execute(f"SELECT * FROM {disp_tbl} ORDER BY source_sheet, excel_row").fetchall()
            == snap_disp
        )
        assert (
            conn.execute(f"SELECT * FROM {tax_tbl} ORDER BY stock_code_canonical").fetchall()
            == snap_tax
        )
        assert (
            conn.execute(f"SELECT * FROM {clean_runs_tbl} ORDER BY cleaning_run_id").fetchall()
            == snap_cruns
        )
        assert (
            conn.execute(
                f"SELECT * FROM {out_flags_tbl} ORDER BY source_sheet, excel_row"
            ).fetchall()
            == snap_oflags
        )

        # Check DECIMAL(18,4) schema precision across fact & dimensions.
        fact_types = {r[0]: r[1] for r in conn.execute(f"DESCRIBE {fact_tbl}").fetchall()}
        cust_types = {r[0]: r[1] for r in conn.execute(f"DESCRIBE {dim_cust_tbl}").fetchall()}
        assert fact_types["price"] == "DECIMAL(18,4)"
        assert fact_types["line_value"] == "DECIMAL(18,4)"
        assert cust_types["qualifying_paid_spend"] == "DECIMAL(18,4)"

        # Check product description precedence & strict non-mixing.
        prods = {
            r[0]: r[1:]
            for r in conn.execute(
                f"""
                SELECT
                    stock_code_canonical, stock_code_category,
                    canonical_merchandise_description, operational_description
                FROM {dim_prod_tbl}
                """
            ).fetchall()
        }
        assert prods["47503J"] == ("confirmed_merchandise", "BETA NAME", None)
        assert prods["21701"] == ("confirmed_merchandise", None, None)
        assert prods["85999"] == ("unresolved_ambiguous", None, None)
        assert prods["M"] == ("other_confirmed_operational", None, "Manual")
        assert prods["TEST001"] == ("test_records", None, "This is a test product.")

        # Check multi-country tie-break (1004 -> EIRE) and non-qualifying NULLs.
        custs = {
            r[0]: r[1:]
            for r in conn.execute(
                f"""
                SELECT
                    customer_id, is_lens2_qualifying_customer, is_multi_country_customer,
                    qualifying_paid_multi_country_customer, primary_qualifying_country,
                    qualifying_paid_spend
                FROM {dim_cust_tbl}
                """
            ).fetchall()
        }
        assert custs[1004] == (True, True, True, "EIRE", Decimal("10.2000"))
        assert custs[1005] == (True, True, False, "United Kingdom", Decimal("2.5500"))
        assert custs[1003] == (False, False, False, None, Decimal("0.0000"))
        assert custs[1008] == (False, False, False, None, Decimal("0.0000"))

        # Check multi-timestamp invoice event assignment and calendar closures.
        ts_rows = conn.execute(
            f"""
            SELECT invoice_date, invoice_event_timestamp, has_multi_timestamp_invoice
            FROM {fact_tbl}
            WHERE invoice = '537100'
            ORDER BY excel_row
            """
        ).fetchall()
        assert len(ts_rows) == 3
        assert all(r[1] == datetime(2010, 11, 28, 10, 0) and r[2] is True for r in ts_rows)

        closures = conn.execute(
            f"""
            SELECT calendar_date, closure_reason
            FROM {dim_date_tbl}
            WHERE NOT has_transactions
            ORDER BY calendar_date
            """
        ).fetchall()
        assert len(closures) == 10
        assert [row[1] for row in closures].count("saturday") == 2
        assert [row[1] for row in closures].count("holiday_or_closure") == 8

        # Verify customer, date, and product aggregates reconcile identically to core fact totals.
        cust_spend_sum = conn.execute(
            f"SELECT CAST(SUM(qualifying_paid_spend) AS DECIMAL(18, 4)) FROM {dim_cust_tbl}"
        ).fetchone()
        assert cust_spend_sum == (ref2.fact.lens2_line_value,)
        date_sums = conn.execute(
            f"SELECT SUM(core_row_count), SUM(lens1_commercial_row_count) FROM {dim_date_tbl}"
        ).fetchone()
        assert date_sums == (ref2.fact.fact_row_count, ref2.fact.lens1_commercial_rows)
        prod_sums = conn.execute(
            f"SELECT SUM(deduped_row_count), SUM(lens2_qualifying_row_count) FROM {dim_prod_tbl}"
        ).fetchone()
        assert prod_sums == (ref2.fact.fact_row_count, ref2.fact.lens2_qualifying_purchase_rows)


def test_task39_fail_closed_preconditions_and_rollback_preserves_prior_core() -> None:
    rows = _build_rich_synthetic_rows()
    with duckdb_connection(":memory:") as conn:
        # 1. Fails closed before staging / cleaning.
        with pytest.raises(MissingCleaningSnapshotError):
            run_outlier_and_offset_audit_on_connection(conn)
        with pytest.raises(MissingCleaningSnapshotError):
            run_core_dimensions_on_connection(conn)

        _seed_staging(conn, rows, run_id="ingest_fail")
        run_cleaning_dispositions_on_connection(conn)

        # 2. Task 3.8 fails closed if Task 3.6 hasn't run yet.
        with pytest.raises(MissingOutlierAuditError):
            refresh_core_warehouse_on_connection(conn)

        run_outlier_and_offset_audit_on_connection(conn)

        # 3. Task 3.8 standalone fails closed if dimensions haven't been populated yet.
        with pytest.raises(CleaningInvariantError, match="dim_customer count"):
            run_core_fact_on_connection(conn)

        # 4. Production count guards fail closed on synthetic data across Tasks 3.6, 3.7, 3.8.
        with pytest.raises(CleaningInvariantError, match="1,067,371"):
            run_outlier_and_offset_audit_on_connection(conn, expect_production_counts=True)
        with pytest.raises(CleaningInvariantError, match="5,942"):
            refresh_core_warehouse_on_connection(conn, expect_production_counts=True)

        # 5. Successful full core build, followed by injected failure -> atomic rollback.
        ok = refresh_core_warehouse_on_connection(conn)
        fact_tbl = qualify_table(conn, FACT_INVOICE_LINES_TABLE)
        cust_tbl = qualify_table(conn, DIM_CUSTOMER_TABLE)
        prod_tbl = qualify_table(conn, DIM_PRODUCT_TABLE)
        date_tbl = qualify_table(conn, DIM_DATE_TABLE)
        runs_tbl = qualify_table(conn, CORE_REFRESH_RUNS_TABLE)

        snap_fact = conn.execute(
            f"SELECT * FROM {fact_tbl} ORDER BY source_sheet, excel_row"
        ).fetchall()
        snap_cust = conn.execute(f"SELECT * FROM {cust_tbl} ORDER BY customer_id").fetchall()
        snap_prod = conn.execute(
            f"SELECT * FROM {prod_tbl} ORDER BY stock_code_canonical"
        ).fetchall()
        snap_date = conn.execute(f"SELECT * FROM {date_tbl} ORDER BY calendar_date").fetchall()

        def _inject_core_failure(_c: duckdb.DuckDBPyConnection) -> None:
            raise RuntimeError("Simulated core failure password=supersecret")

        with pytest.raises(RuntimeError, match="Simulated core failure"):
            refresh_core_warehouse_on_connection(conn, _test_hook_after_insert=_inject_core_failure)

        assert (
            conn.execute(f"SELECT * FROM {fact_tbl} ORDER BY source_sheet, excel_row").fetchall()
            == snap_fact
        )
        assert (
            conn.execute(f"SELECT * FROM {cust_tbl} ORDER BY customer_id").fetchall() == snap_cust
        )
        assert (
            conn.execute(f"SELECT * FROM {prod_tbl} ORDER BY stock_code_canonical").fetchall()
            == snap_prod
        )
        assert (
            conn.execute(f"SELECT * FROM {date_tbl} ORDER BY calendar_date").fetchall() == snap_date
        )

        # 6. Subsequent core refresh succeeds cleanly after rollback recovery.
        ok_recovery = refresh_core_warehouse_on_connection(conn)
        assert ok_recovery.core_refresh_run_id != ok.core_refresh_run_id
        assert ok_recovery.dimensions == ok.dimensions
        assert ok_recovery.fact == ok.fact

        runs_map = {
            str(r[0]): (r[1], r[2])
            for r in conn.execute(
                f"SELECT core_refresh_run_id, status, error_message FROM {runs_tbl}"
            ).fetchall()
        }
        assert len(runs_map) == 4
        assert runs_map[ok.core_refresh_run_id] == ("succeeded", None)
        assert runs_map[ok_recovery.core_refresh_run_id] == ("succeeded", None)
        failed_entries = {rid: err for rid, (status, err) in runs_map.items() if status == "failed"}
        assert len(failed_entries) == 2

        production_guard_errors = [
            err
            for err in failed_entries.values()
            if "Production Task 3.7 dimension check failed" in str(err)
        ]
        injected_failure_errors = [
            err for err in failed_entries.values() if "Simulated core failure" in str(err)
        ]

        assert len(production_guard_errors) == 1
        assert "5,942" in str(production_guard_errors[0])

        assert len(injected_failure_errors) == 1
        assert "supersecret" not in str(injected_failure_errors[0])
        assert "[REDACTED]" in str(injected_failure_errors[0])


def test_task36_repeated_identical_offsets_and_left_censored_reversal_lifo() -> None:
    def s1(
        excel_row: int,
        invoice: str,
        sku: str,
        desc: str,
        qty: int,
        dt: datetime,
        price: str,
        cust: int,
    ) -> StagedSourceRow:
        return _row("Year 2009-2010", excel_row, invoice, sku, desc, qty, dt, price, cust)

    rows: list[StagedSourceRow] = [
        # Cust 2001: 2 identical +£500 merch purchases + 2 -£500 M cancellations + <£100 pair.
        s1(2, "560001", "22502", "PICNIC", 2, datetime(2010, 5, 1, 10, 0), "250.0000", 2001),
        s1(3, "560002", "22502", "PICNIC", 2, datetime(2010, 5, 1, 10, 10), "250.0000", 2001),
        s1(4, "C560003", "M", "Manual", -1, datetime(2010, 5, 1, 10, 15), "500.0000", 2001),
        s1(5, "C560004", "M", "Manual", -1, datetime(2010, 5, 1, 10, 20), "500.0000", 2001),
        s1(6, "560005", "85123A", "HEART", 4, datetime(2010, 5, 2, 10, 0), "5.0000", 2001),
        s1(7, "C560006", "POST", "POSTAGE", -1, datetime(2010, 5, 2, 10, 5), "20.0000", 2001),
        # Cust 2002: early left-censored reversal before two identical extreme reversals.
        s1(8, "C561000", "23843", "BIRDIE", -2000, datetime(2010, 5, 1, 8, 0), "2.0000", 2002),
        s1(9, "561001", "23843", "BIRDIE", 2000, datetime(2010, 5, 1, 9, 0), "2.0000", 2002),
        s1(10, "561002", "23843", "BIRDIE", 2000, datetime(2010, 5, 1, 9, 5), "2.0000", 2002),
        s1(11, "C561003", "23843", "BIRDIE", -2000, datetime(2010, 5, 1, 9, 10), "2.0000", 2002),
        s1(12, "C561004", "23843", "BIRDIE", -2000, datetime(2010, 5, 1, 9, 20), "2.0000", 2002),
        # Cust 2003: same-category cancel does not prevent cross-category match.
        s1(13, "562001", "22502", "PICNIC", 1, datetime(2010, 5, 3, 10, 0), "200.0000", 2003),
        s1(14, "C562002", "22502", "PICNIC", -1, datetime(2010, 5, 3, 10, 5), "200.0000", 2003),
        s1(15, "C562003", "M", "Manual", -1, datetime(2010, 5, 3, 10, 10), "200.0000", 2003),
    ]

    with duckdb_connection(":memory:") as conn:
        _seed_staging(conn, rows, run_id="ingest_lifo")
        run_cleaning_dispositions_on_connection(conn)
        res = run_outlier_and_offset_audit_on_connection(conn)

        assert res.cross_category_offset_pairs == 3
        assert res.same_sku_reversal_pairs == 2

        offset_tbl = qualify_table(conn, CROSS_CATEGORY_OFFSET_AUDIT_TABLE)
        cross_pairs = conn.execute(
            f"""
            SELECT customer_id, anchor_invoice, offset_invoice, net_line_value, time_delta_seconds
            FROM {offset_tbl}
            WHERE offset_type = 'cross_category_monetary_offset'
            ORDER BY customer_id, anchor_invoice
            """
        ).fetchall()
        assert cross_pairs == [
            (2001, "560001", "C560004", Decimal("0.0000"), 1200),
            (2001, "560002", "C560003", Decimal("0.0000"), 300),
            (2003, "562001", "C562003", Decimal("0.0000"), 600),
        ]

        rev_pairs = conn.execute(
            f"""
            SELECT anchor_invoice, offset_invoice, net_line_value, time_delta_seconds
            FROM {offset_tbl}
            WHERE offset_type = 'same_sku_reversal_offset'
            ORDER BY anchor_invoice
            """
        ).fetchall()
        assert rev_pairs == [
            ("561001", "C561004", Decimal("0.0000"), 1200),
            ("561002", "C561003", Decimal("0.0000"), 300),
        ]


def test_task36_threshold_small_sample_max_and_zero_iqr_p99_fallbacks() -> None:
    # 1. Small sample (< 20 commercial lines) -> small_sample_max_fallback.
    small_rows = [
        _row(
            "Year 2009-2010",
            idx + 2,
            f"5700{idx:02d}",
            "85123A",
            "HEART",
            qty,
            datetime(2010, 6, 1, 9, idx),
            "2.0000",
            3001,
        )
        for idx, qty in enumerate((1, 2, 5, 10, 50))
    ]
    with duckdb_connection(":memory:") as conn:
        _seed_staging(conn, small_rows, run_id="ingest_small")
        run_cleaning_dispositions_on_connection(conn)
        res_small = run_outlier_and_offset_audit_on_connection(conn)

        by_metric = {s.metric_name: s for s in res_small.threshold_summaries}
        assert by_metric["abs_quantity"].fence_method == "small_sample_max_fallback"
        assert by_metric["abs_quantity"].tukey_outer_fence == Decimal("50.0000")
        assert by_metric["abs_line_value"].fence_method == "small_sample_max_fallback"
        assert by_metric["abs_line_value"].tukey_outer_fence == Decimal("100.0000")
        assert res_small.tukey_qty_extreme_rows == 0
        assert res_small.tukey_val_extreme_rows == 0

    # 2. Zero IQR with >= 20 rows (24 identical qty=1 + 1 bulk qty=500) -> p99_zero_iqr_fallback.
    zero_iqr_rows = [
        _row(
            "Year 2009-2010",
            idx + 2,
            f"5710{idx:02d}",
            "85123A",
            "HEART",
            1,
            datetime(2010, 6, 2, 9, idx),
            "2.0000",
            3002,
        )
        for idx in range(24)
    ]
    zero_iqr_rows.append(
        _row(
            "Year 2009-2010",
            26,
            "571099",
            "85123A",
            "HEART",
            500,
            datetime(2010, 6, 2, 9, 45),
            "2.0000",
            3002,
        )
    )
    with duckdb_connection(":memory:") as conn:
        _seed_staging(conn, zero_iqr_rows, run_id="ingest_zero_iqr")
        run_cleaning_dispositions_on_connection(conn)
        res_ziqr = run_outlier_and_offset_audit_on_connection(conn)

        by_metric = {s.metric_name: s for s in res_ziqr.threshold_summaries}
        assert by_metric["abs_quantity"].iqr == Decimal("0.0000")
        assert by_metric["abs_quantity"].fence_method == "p99_zero_iqr_fallback"
        assert by_metric["abs_quantity"].tukey_outer_fence == by_metric["abs_quantity"].p99
        assert by_metric["abs_line_value"].iqr == Decimal("0.0000")
        assert by_metric["abs_line_value"].fence_method == "p99_zero_iqr_fallback"
        assert res_ziqr.tukey_qty_extreme_rows == 1
        assert res_ziqr.tukey_val_extreme_rows == 1

        flags_tbl = qualify_table(conn, ROW_OUTLIER_FLAGS_TABLE)
        disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)
        flagged = conn.execute(
            f"""
            SELECT d.invoice, f.outlier_classification
            FROM {flags_tbl} AS f
            INNER JOIN {disp_tbl} AS d
               ON f.source_sheet = d.source_sheet
              AND f.excel_row = d.excel_row
            WHERE f.is_tukey_qty_extreme
            """
        ).fetchall()
        assert flagged == [("571099", "statistical_tail_moderate")]


def test_task36_bad_debt_records_isolated_with_zero_auto_offset_pairs() -> None:
    def s1(
        excel_row: int,
        invoice: str,
        sku: str,
        desc: str,
        qty: int,
        dt: datetime,
        price: str,
        cust: int | None,
    ) -> StagedSourceRow:
        return _row("Year 2009-2010", excel_row, invoice, sku, desc, qty, dt, price, cust)

    rows: list[StagedSourceRow] = [
        s1(
            idx + 2,
            f"5800{idx:02d}",
            "85123A",
            "HEART",
            1 + (idx % 3),
            datetime(2010, 6, 10, 9, idx),
            "5.0000",
            4001,
        )
        for idx in range(20)
    ]
    rows.extend(
        [
            s1(
                22,
                "A506401",
                "B",
                "Adjust bad debt",
                1,
                datetime(2010, 3, 4, 17, 23),
                "-53594.3600",
                None,
            ),
            s1(
                23,
                "A516228",
                "B",
                "Adjust bad debt",
                1,
                datetime(2010, 7, 19, 11, 24),
                "-44031.7900",
                None,
            ),
            s1(
                24,
                "A528059",
                "B",
                "Adjust bad debt",
                1,
                datetime(2010, 10, 20, 12, 4),
                "-38925.8700",
                None,
            ),
            s1(
                25,
                "A563185",
                "B",
                "Adjust bad debt",
                1,
                datetime(2011, 8, 12, 14, 50),
                "11062.0600",
                None,
            ),
            s1(
                26,
                "A563186",
                "B",
                "Adjust bad debt",
                1,
                datetime(2011, 8, 12, 14, 51),
                "-11062.0600",
                None,
            ),
            s1(
                27,
                "A563187",
                "B",
                "Adjust bad debt",
                1,
                datetime(2011, 8, 12, 14, 52),
                "-11062.0600",
                None,
            ),
        ]
    )

    with duckdb_connection(":memory:") as conn:
        _seed_staging(conn, rows, run_id="ingest_bad_debt")
        run_cleaning_dispositions_on_connection(conn)
        out_res = run_outlier_and_offset_audit_on_connection(conn)
        core_res = refresh_core_warehouse_on_connection(conn)

        assert out_res.bad_debt_offset_pairs == 0
        assert core_res.fact.fact_row_count == len(rows)

        offset_tbl = qualify_table(conn, CROSS_CATEGORY_OFFSET_AUDIT_TABLE)
        flags_tbl = qualify_table(conn, ROW_OUTLIER_FLAGS_TABLE)
        disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)
        fact_tbl = qualify_table(conn, FACT_INVOICE_LINES_TABLE)

        bad_debt_cnt = conn.execute(
            f"SELECT COUNT(*) FROM {offset_tbl} WHERE offset_type = 'bad_debt_adjustment_offset'"
        ).fetchone()
        assert bad_debt_cnt == (0,)
        flagged_bad_debt_cnt = conn.execute(
            f"SELECT COUNT(*) FROM {flags_tbl} WHERE has_bad_debt_offset"
        ).fetchone()
        assert flagged_bad_debt_cnt == (0,)

        fact_bad_debt = conn.execute(
            f"""
            SELECT
                f.invoice,
                f.disposition_class,
                f.is_bad_debt_adjustment,
                f.has_bad_debt_offset,
                f.is_lens1_commercial,
                f.is_lens2_qualifying_purchase,
                f.is_revenue_included,
                f.outlier_classification
            FROM {fact_tbl} AS f
            INNER JOIN {disp_tbl} AS d
               ON f.source_sheet = d.source_sheet
              AND f.excel_row = d.excel_row
            WHERE d.is_bad_debt_adjustment
            ORDER BY f.invoice
            """
        ).fetchall()
        assert fact_bad_debt == [
            (
                inv,
                "bad_debt_adjustment_A",
                True,
                False,
                False,
                False,
                False,
                "accounting_adjustment_extreme",
            )
            for inv in ("A506401", "A516228", "A528059", "A563185", "A563186", "A563187")
        ]
