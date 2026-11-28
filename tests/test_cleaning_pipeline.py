"""Synthetic in-memory DuckDB tests for Phase 3 Batch 1 cleaning foundation."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest

import backend.pipeline.cleaning as cleaning_module
from backend.core.db import duckdb_connection
from backend.pipeline.audit import ALL_CATEGORIES, classify_from_evidence
from backend.pipeline.cleaning import (
    CLEANING_RUNS_TABLE,
    DISPOSITION_CLASSES,
    ROW_DISPOSITIONS_TABLE,
    STOCK_CODE_TAXONOMY_TABLE,
    CleaningInvariantError,
    MissingStagingDataError,
    OverlapMismatchError,
    collect_stock_code_evidence_safe,
    qualify_table,
    run_cleaning_dispositions,
    run_cleaning_dispositions_on_connection,
    run_cleaning_foundation_on_connection,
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


def _seed_staging(
    conn: duckdb.DuckDBPyConnection,
    rows: list[StagedSourceRow],
    *,
    run_id: str = "ingest_synth_001",
    sha256: str = "a" * 64,
    started_at_utc: datetime | None = None,
) -> str:
    """Populate staging tables in-memory using Phase 2 ingestion primitives."""
    initialize_staging_schema(conn)
    now = started_at_utc or datetime.now(tz=UTC).replace(microsecond=0, tzinfo=None)
    s1_count = sum(1 for r in rows if r.source_sheet == "Year 2009-2010")
    s2_count = sum(1 for r in rows if r.source_sheet == "Year 2010-2011")

    record_ingestion_run_start(
        conn,
        IngestionRunStart(
            ingestion_run_id=run_id,
            source_filename="synthetic.xlsx",
            source_path="synthetic.xlsx",
            source_sha256=sha256,
            source_size_bytes=1024,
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


def test_overlap_pairing_boundaries_reversed_positions_repeated_scans_and_nulls() -> None:
    overlap_start = (
        "536360",
        "85123A",
        "CREAM HEART",
        1,
        datetime(2010, 12, 1, 0, 0, 0),
        "2.55",
        17850,
    )
    overlap_a = ("536365", "85123A", "CREAM HEART", 6, datetime(2010, 12, 1, 8, 26), "2.55", 17850)
    # Identical 8-col signature appearing twice in Dec 1-9 overlap + NULL description & customer_id
    overlap_rep = ("536999", "22423", None, 1, datetime(2010, 12, 9, 12, 0), "12.75", None)

    rows = [
        # Sheet 1 non-overlap within-sheet repeated basket scan (preserved)
        _row(
            "Year 2009-2010",
            2,
            "490001",
            "85123A",
            "CREAM HEART",
            1,
            datetime(2010, 5, 1, 9, 0),
            "2.55",
            1001,
        ),
        _row(
            "Year 2009-2010",
            3,
            "490001",
            "85123A",
            "CREAM HEART",
            1,
            datetime(2010, 5, 1, 9, 0),
            "2.55",
            1001,
        ),
        # Lower-bound exclusion: immediately before 2010-12-01 00:00:00 stays OUTSIDE overlap
        _row(
            "Year 2009-2010",
            498,
            "536359",
            "85123A",
            "CREAM HEART",
            1,
            datetime(2010, 11, 30, 23, 59, 59),
            "2.55",
            17850,
        ),
        _row(
            "Year 2010-2011",
            1,
            "536359",
            "85123A",
            "CREAM HEART",
            1,
            datetime(2010, 11, 30, 23, 59, 59),
            "2.55",
            17850,
        ),
        # Sheet 1 overlap rows in order: [start, rep#1, a, rep#2]
        _row("Year 2009-2010", 499, *overlap_start),
        _row("Year 2009-2010", 500, *overlap_rep),
        _row("Year 2009-2010", 501, *overlap_a),
        _row("Year 2009-2010", 502, *overlap_rep),
        # Sheet 2 overlap rows in REVERSED relative order: [a, rep#1, start, rep#2]
        _row("Year 2010-2011", 2, *overlap_a),
        _row("Year 2010-2011", 3, *overlap_rep),
        _row("Year 2010-2011", 4, *overlap_start),
        _row("Year 2010-2011", 5, *overlap_rep),
        # Upper-bound exclusion: 2010-12-10 00:00:00 stays OUTSIDE half-open [Dec 1, Dec 10)
        _row(
            "Year 2010-2011",
            6,
            "538000",
            "85123A",
            "CREAM HEART",
            2,
            datetime(2010, 12, 10, 0, 0, 0),
            "2.55",
            17850,
        ),
        # Sheet 2 repeated basket lines outside overlap window (must both survive)
        _row(
            "Year 2010-2011",
            7,
            "542000",
            "85123A",
            "CREAM HEART",
            1,
            datetime(2011, 2, 1, 10, 0),
            "2.55",
            1002,
        ),
        _row(
            "Year 2010-2011",
            8,
            "542000",
            "85123A",
            "CREAM HEART",
            1,
            datetime(2011, 2, 1, 10, 0),
            "2.55",
            1002,
        ),
    ]

    with duckdb_connection(":memory:") as conn:
        _seed_staging(conn, rows)
        res = run_cleaning_foundation_on_connection(conn)

        assert res.raw_rows_total == 15
        assert res.overlap_pairs_matched == 4
        assert res.overlap_duplicates_removed == 4
        assert res.deduped_rows_total == 11

        disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)
        s2_rows = conn.execute(
            f"""
            SELECT
                excel_row,
                is_overlap_duplicate,
                overlap_occurrence_idx,
                overlap_survivor_sheet,
                overlap_survivor_excel_row,
                disposition_class
            FROM {disp_tbl}
            WHERE source_sheet = 'Year 2010-2011'
            ORDER BY excel_row
            """
        ).fetchall()

        assert s2_rows == [
            (1, False, None, None, None, None),
            (2, True, 1, "Year 2009-2010", 501, "cross_sheet_overlap_duplicate"),
            (3, True, 1, "Year 2009-2010", 500, "cross_sheet_overlap_duplicate"),
            (4, True, 1, "Year 2009-2010", 499, "cross_sheet_overlap_duplicate"),
            (5, True, 2, "Year 2009-2010", 502, "cross_sheet_overlap_duplicate"),
            (6, False, None, None, None, None),
            (7, False, None, None, None, None),
            (8, False, None, None, None, None),
        ]

        # Sheet 1 non-overlap & overlap survivors must all carry is_overlap_duplicate = False.
        s1_flags = conn.execute(
            f"""
            SELECT
                excel_row, is_overlap_duplicate, overlap_occurrence_idx, overlap_survivor_excel_row
            FROM {disp_tbl}
            WHERE source_sheet = 'Year 2009-2010'
            ORDER BY excel_row
            """
        ).fetchall()
        assert s1_flags == [
            (2, False, None, None),
            (3, False, None, None),
            (498, False, None, None),
            (499, False, 1, None),
            (500, False, 1, None),
            (501, False, 1, None),
            (502, False, 2, None),
        ]


def test_overlap_pairing_fails_closed_on_unmatched_overlap_row() -> None:
    rows = [
        _row(
            "Year 2009-2010",
            10,
            "536365",
            "85123A",
            "CREAM HEART",
            6,
            datetime(2010, 12, 1, 8, 26),
            "2.55",
            17850,
        ),
        _row(
            "Year 2010-2011",
            2,
            "536365",
            "85123A",
            "CREAM HEART",
            6,
            datetime(2010, 12, 1, 8, 26),
            "2.55",
            17850,
        ),
        # Unmatched extra Sheet 2 row inside [Dec 1, Dec 10)
        _row(
            "Year 2010-2011",
            3,
            "536999",
            "85123A",
            "CREAM HEART",
            1,
            datetime(2010, 12, 5, 10, 0),
            "2.55",
            17850,
        ),
    ]

    with duckdb_connection(":memory:") as conn:
        _seed_staging(conn, rows)
        with pytest.raises(OverlapMismatchError, match="unmatched=1"):
            run_cleaning_foundation_on_connection(conn)

        disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)
        runs_tbl = qualify_table(conn, CLEANING_RUNS_TABLE)
        assert conn.execute(f"SELECT COUNT(*) FROM {disp_tbl}").fetchone() == (0,)
        assert conn.execute(f"SELECT status, error_category FROM {runs_tbl}").fetchone() == (
            "failed",
            "overlap_mismatch",
        )


def test_overlap_pairing_fails_closed_on_sheet1_unmatched_and_nullable_mismatch() -> None:
    # Case 1: Extra unmatched Sheet 1 overlap row
    rows_s1_extra = [
        _row(
            "Year 2009-2010",
            10,
            "536365",
            "85123A",
            "CREAM HEART",
            6,
            datetime(2010, 12, 1, 8, 26),
            "2.55",
            17850,
        ),
        _row(
            "Year 2009-2010",
            11,
            "536777",
            "85123A",
            "EXTRA",
            1,
            datetime(2010, 12, 3, 9, 0),
            "2.55",
            17850,
        ),
        _row(
            "Year 2010-2011",
            2,
            "536365",
            "85123A",
            "CREAM HEART",
            6,
            datetime(2010, 12, 1, 8, 26),
            "2.55",
            17850,
        ),
    ]
    with duckdb_connection(":memory:") as conn:
        _seed_staging(conn, rows_s1_extra)
        with pytest.raises(OverlapMismatchError, match="unmatched=1"):
            run_cleaning_foundation_on_connection(conn)

    # Case 2: Identical non-null cols, but nullable customer_id/description differ -> must not pair
    rows_nullable_mismatch = [
        _row(
            "Year 2009-2010",
            10,
            "536365",
            "85123A",
            "CREAM HEART",
            6,
            datetime(2010, 12, 2, 10, 0),
            "2.55",
            None,
        ),
        _row(
            "Year 2010-2011",
            2,
            "536365",
            "85123A",
            None,
            6,
            datetime(2010, 12, 2, 10, 0),
            "2.55",
            17850,
        ),
    ]
    with duckdb_connection(":memory:") as conn:
        _seed_staging(conn, rows_nullable_mismatch)
        with pytest.raises(OverlapMismatchError, match="unmatched=2"):
            run_cleaning_foundation_on_connection(conn)


def test_taxonomy_adapter_normalization_all_nine_categories_batch1_compatible() -> None:
    """Test all 9 taxonomy categories with Batch 2-compatible unpriced unresolved rows."""
    rows = [
        # Trailing/leading space + case collisions + preservation of raw strings
        _row(
            "Year 2009-2010",
            2,
            "490001",
            " 47503j ",
            "BLUE HEART ",
            2,
            datetime(2010, 1, 10, 10, 0),
            "1.9500",
            1001,
        ),
        _row(
            "Year 2009-2010",
            3,
            "490002",
            "47503J",
            "BLUE HEART",
            1,
            datetime(2010, 1, 11, 10, 0),
            "1.9500",
            1001,
        ),
        # Legacy confirmed merch (0.0010 price) + mixed descriptions on 21701-style SKU
        _row(
            "Year 2009-2010",
            4,
            "490003",
            "PADS",
            "PADS TO MATCH ALL CUSHIONS",
            1,
            datetime(2010, 1, 12, 10, 0),
            "0.0010",
            1002,
        ),
        _row(
            "Year 2009-2010",
            5,
            "C490942",
            "21701",
            "MINI SUSHI MAGNETS",
            -12,
            datetime(2010, 1, 13, 10, 0),
            "1.6900",
            1002,
        ),
        _row(
            "Year 2009-2010",
            6,
            "498144",
            "21701",
            "No Stock",
            -82,
            datetime(2010, 1, 14, 10, 0),
            "0.0000",
            None,
        ),
        # Operational categories
        _row(
            "Year 2009-2010",
            7,
            "490004",
            " dot ",
            "DOTCOM POSTAGE",
            1,
            datetime(2010, 1, 15, 10, 0),
            "15.0000",
            1003,
        ),
        _row(
            "Year 2009-2010",
            8,
            "C490005",
            "CRUK",
            "CRUK Commission",
            -1,
            datetime(2010, 1, 16, 10, 0),
            "12.0000",
            None,
        ),
        _row(
            "Year 2009-2010",
            9,
            "A506401",
            "B",
            "Adjust bad debt",
            1,
            datetime(2010, 4, 29, 13, 36),
            "-53594.3600",
            None,
        ),
        _row(
            "Year 2009-2010",
            10,
            "490006",
            "S",
            "SAMPLES",
            1,
            datetime(2010, 5, 1, 10, 0),
            "2.8000",
            None,
        ),
        _row(
            "Year 2009-2010",
            11,
            "490007",
            "GIFT_0001_20",
            "Gift Voucher",
            1,
            datetime(2010, 5, 2, 10, 0),
            "17.3900",
            None,
        ),
        _row(
            "Year 2009-2010",
            12,
            "490008",
            "TEST001",
            "This is a test product.",
            1,
            datetime(2010, 5, 3, 10, 0),
            "4.5000",
            12345,
        ),
        _row(
            "Year 2009-2010",
            13,
            "490009",
            "M",
            "Manual",
            1,
            datetime(2010, 5, 4, 10, 0),
            "10.0000",
            1004,
        ),
        # Valid unpriced unresolved_ambiguous SKUs (note-only write-off & null-desc zero-price)
        _row(
            "Year 2009-2010",
            14,
            "490010",
            "85999",
            "damages",
            -1,
            datetime(2010, 5, 5, 10, 0),
            "0.0000",
            None,
        ),
        _row(
            "Year 2010-2011",
            2,
            "540001",
            "85123B",
            None,
            -10,
            datetime(2011, 2, 1, 10, 0),
            "0.0000",
            None,
        ),
    ]

    with duckdb_connection(":memory:") as conn:
        _seed_staging(conn, rows)
        res = run_cleaning_foundation_on_connection(conn)

        assert res.canonical_skus_total == 12
        assert set(res.category_counts.keys()) == set(ALL_CATEGORIES)

        tax_tbl = qualify_table(conn, STOCK_CODE_TAXONOMY_TABLE)
        tax = {
            r[0]: r[1:]
            for r in conn.execute(
                f"""
                SELECT
                    stock_code_canonical, stock_code_category, raw_code_variants,
                    raw_row_count, has_product_description, has_qualifying_paid_merch_desc
                FROM {tax_tbl}
                """
            ).fetchall()
        }

        assert tax["47503J"] == ("confirmed_merchandise", 2, 2, True, True)
        assert tax["PADS"] == ("confirmed_merchandise", 1, 1, True, True)
        assert tax["21701"] == ("confirmed_merchandise", 1, 2, True, False)
        assert tax["DOT"][0] == "postage_and_carriage"
        assert tax["CRUK"][0] == "fees_and_commissions"
        assert tax["B"][0] == "discounts_and_adjustments"
        assert tax["S"][0] == "samples"
        assert tax["GIFT_0001_20"][0] == "gift_vouchers"
        assert tax["TEST001"][0] == "test_records"
        assert tax["M"][0] == "other_confirmed_operational"
        assert tax["85999"][0] == "unresolved_ambiguous"
        assert tax["85123B"][0] == "unresolved_ambiguous"

        disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)
        raw_pres = conn.execute(
            f"""
            SELECT stock_code_raw, description_raw, stock_code_canonical, line_value
            FROM {disp_tbl}
            WHERE source_sheet = 'Year 2009-2010' AND excel_row IN (2, 4)
            ORDER BY excel_row
            """
        ).fetchall()
        assert raw_pres == [
            (" 47503j ", "BLUE HEART ", "47503J", Decimal("3.9000")),
            ("PADS", "PADS TO MATCH ALL CUSHIONS", "PADS", Decimal("0.0010")),
        ]


def test_classifier_fails_closed_on_priced_note_only_and_non_catalog_evidence() -> None:
    """Classifier-level check kept separate from pipeline tests for Batch 2 guard compatibility."""
    rows = [
        (
            "490010",
            "85999",
            "damages",
            -1,
            datetime(2010, 5, 5, 10, 0),
            Decimal("1.0000"),
            None,
            "UK",
        ),
        (
            "490011",
            "MYSTERY_ALPHA",
            "MYSTERY ITEM",
            1,
            datetime(2010, 5, 6, 10, 0),
            Decimal("9.9900"),
            1005,
            "UK",
        ),
    ]
    ev_map = collect_stock_code_evidence_safe(rows)
    assert classify_from_evidence(ev_map["85999"]) == "unresolved_ambiguous"
    assert classify_from_evidence(ev_map["MYSTERY_ALPHA"]) == "unresolved_ambiguous"


def test_taxonomy_parity_and_counts_with_real_overlap_duplicates() -> None:
    """Verify raw, deduped, zero/negative sign counts, and parity across overlap rows."""
    dt_overlap = datetime(2010, 12, 5, 11, 0)
    rows = [
        # confirmed_merchandise: 1 overlap pair + 1 non-overlap identified + 1 zero-price unident
        _row(
            "Year 2009-2010", 2, "536500", " 85123a ", "CREAM HEART", 3, dt_overlap, "2.5500", 1001
        ),
        _row(
            "Year 2009-2010",
            3,
            "490001",
            "85123A",
            "CREAM HEART",
            0,
            datetime(2010, 5, 1, 9, 0),
            "0.0000",
            None,
        ),
        _row(
            "Year 2010-2011", 2, "536500", " 85123a ", "CREAM HEART", 3, dt_overlap, "2.5500", 1001
        ),
        # postage_and_carriage: 1 overlap pair
        _row("Year 2009-2010", 4, "536501", "POST", "POSTAGE", 1, dt_overlap, "18.0000", 1001),
        _row("Year 2010-2011", 3, "536501", "POST", "POSTAGE", 1, dt_overlap, "18.0000", 1001),
        # discounts_and_adjustments: A-prefixed negative price + overlap pair of D
        _row(
            "Year 2009-2010",
            5,
            "A506401",
            "B",
            "Adjust bad debt",
            1,
            datetime(2010, 4, 29, 13, 36),
            "-100.0000",
            None,
        ),
        _row("Year 2009-2010", 6, "C536502", "D", "Discount", -1, dt_overlap, "5.0000", 1001),
        _row("Year 2010-2011", 4, "C536502", "D", "Discount", -1, dt_overlap, "5.0000", 1001),
        # unresolved_ambiguous: 1 overlap pair at price=0 + 1 non-overlap note row
        _row("Year 2009-2010", 7, "536503", "85999", "damages", -4, dt_overlap, "0.0000", None),
        _row("Year 2010-2011", 5, "536503", "85999", "damages", -4, dt_overlap, "0.0000", None),
        _row(
            "Year 2009-2010",
            8,
            "490002",
            "85999",
            None,
            0,
            datetime(2010, 5, 2, 9, 0),
            "0.0000",
            None,
        ),
    ]

    with duckdb_connection(":memory:") as conn:
        _seed_staging(conn, rows)
        res = run_cleaning_foundation_on_connection(conn)

        assert res.raw_rows_total == 11
        assert res.overlap_pairs_matched == 4
        assert res.deduped_rows_total == 7

        tax_tbl = qualify_table(conn, STOCK_CODE_TAXONOMY_TABLE)
        rows_tax = {
            r[0]: r[1:]
            for r in conn.execute(
                f"""
                SELECT
                    stock_code_canonical, stock_code_category,
                    raw_row_count, deduped_row_count, zero_qty_rows,
                    positive_price_rows, zero_price_rows, negative_price_rows, customer_id_rows
                FROM {tax_tbl}
                """
            ).fetchall()
        }
        # Each duplicate pair contributes 2 raw rows, 1 deduped row.
        assert rows_tax["85123A"] == ("confirmed_merchandise", 3, 2, 1, 2, 1, 0, 2)
        assert rows_tax["POST"] == ("postage_and_carriage", 2, 1, 0, 2, 0, 0, 2)
        assert rows_tax["B"] == ("discounts_and_adjustments", 1, 1, 0, 0, 0, 1, 0)
        assert rows_tax["D"] == ("discounts_and_adjustments", 2, 1, 0, 2, 0, 0, 2)
        assert rows_tax["85999"] == ("unresolved_ambiguous", 3, 2, 1, 0, 3, 0, 0)


def test_collect_stock_code_evidence_safe_handles_nullable_and_exact_decimal() -> None:
    rows = [
        ("500001", "85123A", "CREAM HEART", None, datetime(2010, 5, 1, 10, 0), None, None, "UK"),
        (
            "500002",
            "85123A",
            "CREAM HEART",
            1,
            datetime(2010, 5, 1, 10, 1),
            Decimal("0.0001"),
            1001,
            "UK",
        ),
        (
            "500003",
            "85123B",
            "PLAIN ITEM",
            1,
            datetime(2010, 5, 1, 10, 2),
            Decimal("0.0000"),
            None,
            "UK",
        ),
    ]
    ev_map = collect_stock_code_evidence_safe(rows)
    assert ev_map["85123A"].row_count == 2
    assert ev_map["85123A"].positive_qty_rows == 1
    assert ev_map["85123A"].positive_price_rows == 1
    assert ev_map["85123B"].positive_price_rows == 0
    assert ev_map["85123B"].zero_price_rows == 1


def test_end_to_end_null_inputs_large_line_value_and_overflow_rollback() -> None:
    valid_rows = [
        # NULL stock_code, NULL qty, NULL price
        _row(
            "Year 2009-2010",
            2,
            "490001",
            None,
            "MISSING CODE",
            None,
            datetime(2010, 5, 1, 9, 0),
            None,
            None,
        ),
        # Whitespace-only stock_code
        _row(
            "Year 2009-2010",
            3,
            "490002",
            "   ",
            "BLANK CODE",
            1,
            datetime(2010, 5, 1, 9, 5),
            Decimal("0.0001"),
            None,
        ),
        # Large line value: 80995 * 2.0800 = 168469.6000 (DECIMAL(18,4) cast)
        _row(
            "Year 2009-2010",
            4,
            "581483",
            "23843",
            "PAPER CRAFT",
            80995,
            datetime(2011, 12, 9, 9, 15),
            Decimal("2.0800"),
            16446,
        ),
    ]

    with duckdb_connection(":memory:") as conn:
        _seed_staging(conn, valid_rows, run_id="ingest_valid")
        run_cleaning_foundation_on_connection(conn)

        disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)
        tax_tbl = qualify_table(conn, STOCK_CODE_TAXONOMY_TABLE)
        runs_tbl = qualify_table(conn, CLEANING_RUNS_TABLE)
        raw_tbl = qualify_table(conn, RAW_TRANSACTIONS_TABLE)

        schema_types = {r[0]: r[1] for r in conn.execute(f"DESCRIBE {disp_tbl}").fetchall()}
        assert schema_types["line_value"] == "DECIMAL(18,4)"

        snap_disp = conn.execute(
            f"""
            SELECT excel_row, stock_code_raw, stock_code_canonical, quantity, price, line_value
            FROM {disp_tbl}
            ORDER BY excel_row
            """
        ).fetchall()
        assert snap_disp == [
            (2, None, "", None, None, None),
            (3, "   ", "", 1, Decimal("0.0001"), Decimal("0.0001")),
            (4, "23843", "23843", 80995, Decimal("2.0800"), Decimal("168469.6000")),
        ]
        full_snap_disp = conn.execute(
            f"SELECT * FROM {disp_tbl} ORDER BY source_sheet, excel_row"
        ).fetchall()
        full_snap_tax = conn.execute(
            f"SELECT * FROM {tax_tbl} ORDER BY stock_code_canonical"
        ).fetchall()

        # Seed staging with an overflow line value (> DECIMAL(18,4) max 10^14 - 0.0001)
        overflow_rows = [
            _row(
                "Year 2009-2010",
                2,
                "599999",
                "23843",
                "OVERFLOW",
                1_000_000_000_000,
                datetime(2011, 12, 9, 9, 20),
                Decimal("1000.0000"),
                16446,
            ),
        ]
        _seed_staging(conn, overflow_rows, run_id="ingest_overflow")
        with pytest.raises(duckdb.ConversionException):
            run_cleaning_foundation_on_connection(conn)

        # Rollback preserves snapshot; raw quantity/price stay unchanged; failed run is logged
        assert (
            conn.execute(f"SELECT * FROM {disp_tbl} ORDER BY source_sheet, excel_row").fetchall()
            == full_snap_disp
        )
        assert (
            conn.execute(f"SELECT * FROM {tax_tbl} ORDER BY stock_code_canonical").fetchall()
            == full_snap_tax
        )
        assert conn.execute(f"SELECT quantity, price FROM {raw_tbl}").fetchone() == (
            1_000_000_000_000,
            Decimal("1000.0000"),
        )
        run_statuses = conn.execute(
            f"SELECT status, error_category FROM {runs_tbl} "
            "ORDER BY started_at_utc, cleaning_run_id"
        ).fetchall()
        assert ("succeeded", None) in run_statuses
        assert ("failed", "database_error") in run_statuses


def test_same_second_ingestion_runs_and_later_failed_run_preserve_exact_provenance() -> None:
    """Lineage must track actual rows in staging.raw_transactions, not timestamp ties."""
    same_ts = datetime(2026, 1, 1, 12, 0, 0)
    later_failed_ts = datetime(2026, 1, 1, 12, 5, 0)
    rows_first = [
        _row(
            "Year 2009-2010",
            2,
            "490001",
            "85123A",
            "CREAM HEART",
            1,
            datetime(2010, 5, 1, 9, 0),
            "2.55",
            1001,
        ),
    ]
    rows_second = [
        _row(
            "Year 2009-2010",
            2,
            "490002",
            "85123A",
            "CREAM HEART",
            2,
            datetime(2010, 5, 2, 9, 0),
            "2.55",
            1001,
        ),
    ]

    with duckdb_connection(":memory:") as conn:
        _seed_staging(
            conn, rows_first, run_id="ingest_z_first", sha256="1" * 64, started_at_utc=same_ts
        )
        _seed_staging(
            conn, rows_second, run_id="ingest_a_second", sha256="2" * 64, started_at_utc=same_ts
        )

        # Also add a later failed ingestion record that must NOT override active staged provenance
        record_ingestion_run_start(
            conn,
            IngestionRunStart(
                ingestion_run_id="ingest_later_failed",
                source_filename="bad.xlsx",
                source_path="bad.xlsx",
                source_sha256="9" * 64,
                source_size_bytes=999,
                checksum_verified=False,
                started_at_utc=later_failed_ts,
                worksheets_expected="Year 2009-2010,Year 2010-2011",
            ),
            initial_status="failed",
            error_category="checksum_verification_failed",
            error_message="bad hash",
        )

        res = run_cleaning_foundation_on_connection(conn)
        assert res.source_ingestion_run_id == "ingest_a_second"
        assert res.source_sha256 == "2" * 64

        runs_tbl = qualify_table(conn, CLEANING_RUNS_TABLE)
        disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)
        assert conn.execute(
            f"SELECT source_ingestion_run_id, source_sha256 FROM {runs_tbl} "
            "WHERE cleaning_run_id = ?",
            [res.cleaning_run_id],
        ).fetchone() == ("ingest_a_second", "2" * 64)
        assert conn.execute(
            f"SELECT DISTINCT source_ingestion_run_id FROM {disp_tbl}"
        ).fetchall() == [("ingest_a_second",)]


def test_provenance_fails_closed_on_multiple_run_ids_sheet_mismatch_and_failed_status() -> None:
    rows = [
        _row(
            "Year 2009-2010",
            2,
            "490001",
            "85123A",
            "CREAM HEART",
            1,
            datetime(2010, 5, 1, 9, 0),
            "2.55",
            1001,
        ),
    ]
    with duckdb_connection(":memory:") as conn:
        _seed_staging(conn, rows, run_id="ingest_r1")
        raw_tbl = qualify_table(conn, RAW_TRANSACTIONS_TABLE)
        runs_tbl = qualify_table(conn, INGESTION_RUNS_TABLE)

        # Insert a second row carrying a different ingestion_run_id -> must fail closed (never MIN)
        conn.execute(
            f"""
            INSERT INTO {raw_tbl}
            SELECT
                'ingest_r2_rogue', 'Year 2010-2011', 2, ingested_at_utc,
                invoice, stock_code, description, quantity,
                invoice_date, price, customer_id, country
            FROM {raw_tbl}
            """
        )
        with pytest.raises(MissingStagingDataError, match="exactly one ingestion_run_id"):
            run_cleaning_foundation_on_connection(conn)

        # Restore single run_id, then corrupt recorded sheet1 count -> must fail closed
        conn.execute(f"DELETE FROM {raw_tbl} WHERE ingestion_run_id = 'ingest_r2_rogue'")
        conn.execute(
            f"UPDATE {runs_tbl} SET rows_read_sheet1 = 99 WHERE ingestion_run_id = 'ingest_r1'"
        )
        with pytest.raises(MissingStagingDataError, match="per-sheet mismatch"):
            run_cleaning_foundation_on_connection(conn)

        # Restore counts, mark ingestion run 'failed' -> must fail closed
        conn.execute(
            f"UPDATE {runs_tbl} SET rows_read_sheet1 = 1, status = 'failed' "
            "WHERE ingestion_run_id = 'ingest_r1'"
        )
        with pytest.raises(MissingStagingDataError, match="expected 'succeeded'"):
            run_cleaning_foundation_on_connection(conn)


def test_failed_run_rolls_back_cleans_temp_tables_and_allows_repeat_and_reingestion() -> None:
    rows = [
        _row(
            "Year 2009-2010",
            2,
            "536365",
            "85123A",
            "CREAM HEART",
            6,
            datetime(2010, 12, 1, 8, 26),
            "2.55",
            17850,
        ),
        _row(
            "Year 2010-2011",
            2,
            "536365",
            "85123A",
            "CREAM HEART",
            6,
            datetime(2010, 12, 1, 8, 26),
            "2.55",
            17850,
        ),
    ]

    with duckdb_connection(":memory:") as conn:
        _seed_staging(conn, rows, run_id="ingest_r1")
        res1 = run_cleaning_foundation_on_connection(conn)

        # Session temp tables must be absent after committed run.
        for temp_name in ("temp_datalens_overlap_pairs", "temp_datalens_raw_to_canonical_sku"):
            with pytest.raises(duckdb.CatalogException):
                conn.execute(f"SELECT * FROM {temp_name}")

        disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)
        tax_tbl = qualify_table(conn, STOCK_CODE_TAXONOMY_TABLE)
        runs_tbl = qualify_table(conn, CLEANING_RUNS_TABLE)
        snap1_disp = conn.execute(
            f"SELECT * FROM {disp_tbl} ORDER BY source_sheet, excel_row"
        ).fetchall()
        snap1_tax = conn.execute(
            f"SELECT * FROM {tax_tbl} ORDER BY stock_code_canonical"
        ).fetchall()

        def _inject_secret_error(_c: duckdb.DuckDBPyConnection) -> None:
            raise RuntimeError("Simulated mid-tx failure api_key=topsecret123")

        with pytest.raises(RuntimeError, match="Simulated mid-tx failure"):
            run_cleaning_foundation_on_connection(
                conn, _test_hook_after_insert=_inject_secret_error
            )

        # Rollback preserves prior snapshot intact & temp tables absent after failure.
        for temp_name in ("temp_datalens_overlap_pairs", "temp_datalens_raw_to_canonical_sku"):
            with pytest.raises(duckdb.CatalogException):
                conn.execute(f"SELECT * FROM {temp_name}")
        assert (
            conn.execute(f"SELECT * FROM {disp_tbl} ORDER BY source_sheet, excel_row").fetchall()
            == snap1_disp
        )
        assert (
            conn.execute(f"SELECT * FROM {tax_tbl} ORDER BY stock_code_canonical").fetchall()
            == snap1_tax
        )

        # Repeated run on same connection after failure succeeds cleanly.
        res3 = run_cleaning_foundation_on_connection(conn)
        assert res3.cleaning_run_id != res1.cleaning_run_id

        run_rows = conn.execute(
            f"""
            SELECT status, error_category, error_message
            FROM {runs_tbl}
            ORDER BY started_at_utc, cleaning_run_id
            """
        ).fetchall()
        assert len(run_rows) == 3
        failed_rows = [r for r in run_rows if r[0] == "failed"]
        assert len(failed_rows) == 1
        assert failed_rows[0][1] == "unexpected_error"
        assert "topsecret123" not in str(failed_rows[0][2])
        assert "[REDACTED]" in str(failed_rows[0][2])

        # Verify no physical FK blocks Phase 2 clear_staged_transactions repeat ingestion.
        clear_staged_transactions(conn)
        assert conn.execute(f"SELECT COUNT(*) FROM {RAW_TRANSACTIONS_TABLE}").fetchone() == (0,)
        assert conn.execute(f"SELECT COUNT(*) FROM {INGESTION_RUNS_TABLE}").fetchone() == (1,)


def test_missing_staging_and_production_count_guards_fail_closed() -> None:
    with duckdb_connection(":memory:") as conn:
        with pytest.raises(MissingStagingDataError):
            run_cleaning_foundation_on_connection(conn)

    rows = [
        _row(
            "Year 2009-2010",
            2,
            "490001",
            "85123A",
            "CREAM HEART",
            1,
            datetime(2010, 5, 1, 9, 0),
            "2.55",
            1001,
        ),
    ]
    with duckdb_connection(":memory:") as conn:
        _seed_staging(conn, rows)
        with pytest.raises(CleaningInvariantError, match="1,067,371"):
            run_cleaning_foundation_on_connection(conn, expect_production_counts=True)

        runs_tbl = qualify_table(conn, CLEANING_RUNS_TABLE)
        assert conn.execute(f"SELECT status, error_category FROM {runs_tbl}").fetchone() == (
            "failed",
            "cleaning_invariant_violation",
        )


def test_success_finalization_failure_rolls_back_snapshot_logs_failed_and_allows_rerun(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows_v1 = [
        _row(
            "Year 2009-2010",
            2,
            "536365",
            "85123A",
            "CREAM HEART",
            6,
            datetime(2010, 12, 1, 8, 26),
            "2.55",
            17850,
        ),
        _row(
            "Year 2010-2011",
            2,
            "536365",
            "85123A",
            "CREAM HEART",
            6,
            datetime(2010, 12, 1, 8, 26),
            "2.55",
            17850,
        ),
    ]
    rows_v2 = [
        _row(
            "Year 2010-2011",
            10,
            "540001",
            "22423",
            "REGENCY CAKESTAND 3 TIER",
            2,
            datetime(2011, 2, 1, 10, 0),
            "12.75",
            13001,
        ),
    ]

    with duckdb_connection(":memory:") as conn:
        _seed_staging(conn, rows_v1, run_id="ingest_r1")
        res1 = run_cleaning_foundation_on_connection(conn)

        disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)
        tax_tbl = qualify_table(conn, STOCK_CODE_TAXONOMY_TABLE)
        runs_tbl = qualify_table(conn, CLEANING_RUNS_TABLE)
        snap1_disp = conn.execute(
            f"SELECT * FROM {disp_tbl} ORDER BY source_sheet, excel_row"
        ).fetchall()
        snap1_tax = conn.execute(
            f"SELECT * FROM {tax_tbl} ORDER BY stock_code_canonical"
        ).fetchall()

        _seed_staging(conn, rows_v2, run_id="ingest_r2")

        original_finalize = cleaning_module._finalize_cleaning_run
        saw_in_tx_replacement = False

        def _fail_on_success_finalize(
            target_conn: duckdb.DuckDBPyConnection,
            **kwargs: object,
        ) -> None:
            nonlocal saw_in_tx_replacement
            if kwargs.get("status") == "succeeded":
                original_finalize(target_conn, **kwargs)  # type: ignore[arg-type]
                in_tx_skus = target_conn.execute(
                    f"SELECT stock_code_canonical FROM {tax_tbl} ORDER BY stock_code_canonical"
                ).fetchall()
                in_tx_status = target_conn.execute(
                    f"SELECT status FROM {runs_tbl} WHERE cleaning_run_id = ?",
                    [kwargs["cleaning_run_id"]],
                ).fetchone()
                assert in_tx_skus == [("22423",)]
                assert in_tx_status == ("succeeded",)
                saw_in_tx_replacement = True
                raise RuntimeError("Simulated success-finalization failure api_key=secret456")
            original_finalize(target_conn, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(cleaning_module, "_finalize_cleaning_run", _fail_on_success_finalize)
        with pytest.raises(RuntimeError, match="Simulated success-finalization failure"):
            run_cleaning_foundation_on_connection(conn)
        monkeypatch.undo()

        assert saw_in_tx_replacement

        # Previous committed taxonomy and disposition snapshots survive rollback intact.
        assert (
            conn.execute(f"SELECT * FROM {disp_tbl} ORDER BY source_sheet, excel_row").fetchall()
            == snap1_disp
        )
        assert (
            conn.execute(f"SELECT * FROM {tax_tbl} ORDER BY stock_code_canonical").fetchall()
            == snap1_tax
        )

        # Session temp tables must be absent after rollback.
        for temp_name in ("temp_datalens_overlap_pairs", "temp_datalens_raw_to_canonical_sku"):
            with pytest.raises(duckdb.CatalogException):
                conn.execute(f"SELECT * FROM {temp_name}")

        # Failed run is audited cleanly (uncommitted 'succeeded' update was rolled back).
        failed_row = conn.execute(
            f"""
            SELECT
                source_ingestion_run_id,
                status,
                completed_at_utc,
                raw_rows_total,
                error_category,
                error_message
            FROM {runs_tbl}
            WHERE cleaning_run_id != ?
            """,
            [res1.cleaning_run_id],
        ).fetchone()
        assert failed_row is not None
        assert failed_row[0] == "ingest_r2"
        assert failed_row[1] == "failed"
        assert failed_row[2] is not None
        assert failed_row[3] == 0
        assert failed_row[4] == "unexpected_error"
        assert "secret456" not in str(failed_row[5])
        assert "[REDACTED]" in str(failed_row[5])

        # Subsequent cleaning run succeeds cleanly and persists ingest_r2 snapshot.
        res3 = run_cleaning_foundation_on_connection(conn)
        assert res3.source_ingestion_run_id == "ingest_r2"
        assert res3.raw_rows_total == 1
        assert res3.deduped_rows_total == 1
        assert conn.execute(
            f"SELECT stock_code_canonical FROM {tax_tbl} ORDER BY stock_code_canonical"
        ).fetchall() == [("22423",)]
        assert conn.execute(f"SELECT stock_code_canonical FROM {disp_tbl}").fetchall() == [
            ("22423",)
        ]

        statuses = conn.execute(
            f"""
            SELECT status
            FROM {runs_tbl}
            ORDER BY started_at_utc, cleaning_run_id
            """
        ).fetchall()
        assert [row[0] for row in statuses].count("succeeded") == 2
        assert [row[0] for row in statuses].count("failed") == 1


def test_batch2_all_13_dispositions_precedence_flags_and_null_customers(
    tmp_path: Path,
) -> None:
    """Verify all 13 mutually exclusive buckets, precedence rules, NULL IDs, and flags."""
    dt_overlap = datetime(2010, 12, 5, 11, 0)
    rows = [
        # 1. cross_sheet_overlap_duplicate (survivor on Sheet 1, dropped copy on Sheet 2)
        _row("Year 2009-2010", 2, "536500", "85123A", "CREAM HEART", 3, dt_overlap, "2.5500", 1001),
        _row("Year 2010-2011", 2, "536500", "85123A", "CREAM HEART", 3, dt_overlap, "2.5500", 1001),
        # 2. test_record: positive paid + C-row + zero-price identified + zero-price unident
        _row(
            "Year 2009-2010",
            3,
            "490001",
            "TEST001",
            "This is a test product.",
            1,
            datetime(2010, 5, 1, 9, 0),
            "4.5000",
            12345,
        ),
        _row(
            "Year 2009-2010",
            4,
            "C525272",
            "TEST001",
            "This is a test product.",
            -1,
            datetime(2010, 5, 1, 9, 5),
            "4.5000",
            12345,
        ),
        _row(
            "Year 2009-2010",
            5,
            "497819",
            "TEST001",
            "This is a test product.",
            1,
            datetime(2010, 5, 1, 9, 10),
            "0.0000",
            12345,
        ),
        _row(
            "Year 2009-2010",
            6,
            "493294",
            "TEST002",
            "This is a test product.",
            1,
            datetime(2010, 5, 1, 9, 15),
            "0.0000",
            None,
        ),
        # 3. bad_debt_adjustment_A (both negative price and positive offset)
        _row(
            "Year 2009-2010",
            7,
            "A506401",
            "B",
            "Adjust bad debt",
            1,
            datetime(2010, 4, 29, 13, 36),
            "-53594.3600",
            None,
        ),
        _row(
            "Year 2010-2011",
            10,
            "A563185",
            "B",
            "Adjust bad debt",
            1,
            datetime(2011, 8, 12, 14, 50),
            "11062.0600",
            None,
        ),
        # 4. cancellation_C_positive_exception (C496350: M with positive qty)
        _row(
            "Year 2009-2010",
            8,
            "C496350",
            "M",
            "Manual",
            1,
            datetime(2010, 2, 1, 10, 0),
            "373.5700",
            None,
        ),
        # 5a. cancellation_C_merchandise
        _row(
            "Year 2009-2010",
            9,
            "C513477",
            "PADS",
            "PADS TO MATCH ALL CUSHIONS",
            -1,
            datetime(2010, 6, 25, 14, 0),
            "36.6000",
            17850,
        ),
        # 5b. cancellation_C_operational_other (D + M negative cancellations)
        _row(
            "Year 2009-2010",
            10,
            "C536502",
            "D",
            "Discount",
            -1,
            datetime(2010, 7, 1, 10, 0),
            "5.0000",
            1001,
        ),
        # 6. inventory_writeoff_neg_qty_price0 (merchandise writeoff + unresolved writeoff)
        _row(
            "Year 2009-2010",
            11,
            "498144",
            "85123A",
            "No Stock",
            -5,
            datetime(2010, 7, 2, 10, 0),
            "0.0000",
            None,
        ),
        _row(
            "Year 2009-2010",
            12,
            "498145",
            "85999",
            "damages",
            -3,
            datetime(2010, 7, 3, 10, 0),
            "0.0000",
            None,
        ),
        # 7a. zero_price_pos_qty_identified (merchandise + M + PADS at price=0)
        _row(
            "Year 2009-2010",
            13,
            "500010",
            "85123A",
            "CREAM HEART",
            2,
            datetime(2010, 7, 4, 10, 0),
            "0.0000",
            1002,
        ),
        _row(
            "Year 2009-2010",
            14,
            "500011",
            "M",
            "Manual",
            1,
            datetime(2010, 7, 5, 10, 0),
            "0.0000",
            1002,
        ),
        _row(
            "Year 2010-2011",
            11,
            "568158",
            "PADS",
            "PADS TO MATCH ALL CUSHIONS",
            1,
            datetime(2011, 9, 25, 12, 0),
            "0.0000",
            16133,
        ),
        # 7b. zero_price_pos_qty_unidentified (merchandise + unresolved null-desc)
        _row(
            "Year 2009-2010",
            15,
            "500012",
            "85123A",
            "CREAM HEART",
            4,
            datetime(2010, 7, 6, 10, 0),
            "0.0000",
            None,
        ),
        _row(
            "Year 2010-2011",
            12,
            "540002",
            "85123B",
            None,
            2,
            datetime(2011, 2, 1, 11, 0),
            "0.0000",
            None,
        ),
        # 8a. valid_paid_merchandise_identified (standard merch + nominal 0.0010 PADS)
        _row(
            "Year 2009-2010",
            16,
            "500013",
            "PADS",
            "PADS TO MATCH ALL CUSHIONS",
            1,
            datetime(2010, 7, 7, 10, 0),
            "0.0010",
            1003,
        ),
        # 8b. valid_paid_merchandise_unidentified
        _row(
            "Year 2010-2011",
            13,
            "540003",
            "85123A",
            "CREAM HEART",
            2,
            datetime(2011, 2, 2, 10, 0),
            "2.9500",
            None,
        ),
        # 9a. valid_paid_operational_identified (M + DOT)
        _row(
            "Year 2009-2010",
            17,
            "500014",
            "M",
            "Manual",
            1,
            datetime(2010, 7, 8, 10, 0),
            "10.0000",
            1004,
        ),
        _row(
            "Year 2009-2010",
            18,
            "500015",
            "DOT",
            "DOTCOM POSTAGE",
            1,
            datetime(2010, 7, 9, 10, 0),
            "15.0000",
            1004,
        ),
        # 9b. valid_paid_operational_unidentified (CRUK + GIFT)
        _row(
            "Year 2010-2011",
            14,
            "540004",
            "CRUK",
            "CRUK Commission",
            1,
            datetime(2011, 2, 3, 10, 0),
            "12.0000",
            None,
        ),
    ]

    db_path = tmp_path / "batch2_test.duckdb"
    with duckdb_connection(db_path, read_only=False) as conn:
        _seed_staging(conn, rows, run_id="ingest_b2")

    res = run_cleaning_dispositions(db_path)

    assert set(res.disposition_counts.keys()) == set(DISPOSITION_CLASSES)
    assert res.raw_rows_total == len(rows)
    assert res.overlap_pairs_matched == 1
    assert res.deduped_rows_total == len(rows) - 1
    assert res.disposition_counts == {
        "cross_sheet_overlap_duplicate": 1,
        "test_record": 4,
        "bad_debt_adjustment_A": 2,
        "cancellation_C_positive_exception": 1,
        "cancellation_C_merchandise": 1,
        "cancellation_C_operational_other": 1,
        "inventory_writeoff_neg_qty_price0": 2,
        "zero_price_pos_qty_identified": 3,
        "zero_price_pos_qty_unidentified": 2,
        "valid_paid_merchandise_identified": 2,
        "valid_paid_merchandise_unidentified": 1,
        "valid_paid_operational_identified": 2,
        "valid_paid_operational_unidentified": 1,
    }
    assert res.lens1_commercial_rows == 3
    assert res.lens2_qualifying_purchase_rows == 2
    assert res.revenue_included_rows == 3
    assert res.operational_charge_rows == 3
    assert res.nominal_price_rows == 1
    assert res.deduped_unidentified_rows == 10

    with duckdb_connection(db_path, read_only=True) as conn:
        disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)
        rows_by_key = {
            (r[0], r[1]): r[2:]
            for r in conn.execute(
                f"""
                SELECT
                    source_sheet,
                    excel_row,
                    disposition_class,
                    customer_id,
                    is_customer_identified,
                    is_core_fact_eligible,
                    is_test_record,
                    is_cancellation,
                    is_bad_debt_adjustment,
                    is_inventory_writeoff,
                    is_zero_price,
                    is_nominal_price,
                    is_operational_charge,
                    is_lens1_commercial,
                    is_lens2_qualifying_purchase,
                    is_revenue_included
                FROM {disp_tbl}
                """
            ).fetchall()
        }

        assert len(rows_by_key) == len(rows)
        # Overlap duplicate on Sheet 2 row 2 has all analytical eligibility flags FALSE.
        assert rows_by_key[("Year 2010-2011", 2)] == (
            "cross_sheet_overlap_duplicate",
            1001,
            True,
            False,
            False,
            False,
            False,
            False,
            False,
            False,
            False,
            False,
            False,
            False,
        )
        # Overlap survivor on Sheet 1 row 2 enters Lens 1 & Lens 2.
        assert rows_by_key[("Year 2009-2010", 2)] == (
            "valid_paid_merchandise_identified",
            1001,
            True,
            True,
            False,
            False,
            False,
            False,
            False,
            False,
            False,
            True,
            True,
            True,
        )
        # TEST001 C-row stays test_record and does NOT trigger is_cancellation.
        assert rows_by_key[("Year 2009-2010", 4)] == (
            "test_record",
            12345,
            True,
            True,
            True,
            False,
            False,
            False,
            False,
            False,
            False,
            False,
            False,
            False,
        )
        # TEST002 price=0 retains is_zero_price=True and preserves NULL customer_id.
        assert rows_by_key[("Year 2009-2010", 6)] == (
            "test_record",
            None,
            False,
            True,
            True,
            False,
            False,
            False,
            True,
            False,
            False,
            False,
            False,
            False,
        )
        # PADS 0.0010 qualifies for Lens 1, Lens 2, revenue, and is_nominal_price=True.
        assert rows_by_key[("Year 2009-2010", 16)] == (
            "valid_paid_merchandise_identified",
            1003,
            True,
            True,
            False,
            False,
            False,
            False,
            False,
            True,
            False,
            True,
            True,
            True,
        )
        # PADS price=0 excluded from Lens 1/Lens 2/nominal.
        assert rows_by_key[("Year 2010-2011", 11)] == (
            "zero_price_pos_qty_identified",
            16133,
            True,
            True,
            False,
            False,
            False,
            False,
            True,
            False,
            False,
            False,
            False,
            False,
        )
        # Unidentified paid merchandise keeps NULL customer_id and is in Lens 1 + revenue only.
        assert rows_by_key[("Year 2010-2011", 13)] == (
            "valid_paid_merchandise_unidentified",
            None,
            False,
            True,
            False,
            False,
            False,
            False,
            False,
            False,
            False,
            True,
            False,
            True,
        )
        # M paid row stays operational, excluded from merchandise Lens 1/Lens 2/revenue.
        assert rows_by_key[("Year 2009-2010", 17)] == (
            "valid_paid_operational_identified",
            1004,
            True,
            True,
            False,
            False,
            False,
            False,
            False,
            False,
            True,
            False,
            False,
            False,
        )
        # Bad debt A506401 carries is_bad_debt_adjustment=True only.
        assert rows_by_key[("Year 2009-2010", 7)] == (
            "bad_debt_adjustment_A",
            None,
            False,
            True,
            False,
            False,
            True,
            False,
            False,
            False,
            False,
            False,
            False,
            False,
        )
        # Positive cancellation C496350 carries is_cancellation=True and stays out of Lens 1/2.
        assert rows_by_key[("Year 2009-2010", 8)] == (
            "cancellation_C_positive_exception",
            None,
            False,
            True,
            False,
            True,
            False,
            False,
            False,
            False,
            False,
            False,
            False,
            False,
        )
        # Inventory write-off 498144 sets is_inventory_writeoff=True and is_zero_price=True.
        assert rows_by_key[("Year 2009-2010", 11)] == (
            "inventory_writeoff_neg_qty_price0",
            None,
            False,
            True,
            False,
            False,
            False,
            True,
            True,
            False,
            False,
            False,
            False,
            False,
        )


@pytest.mark.parametrize(
    ("bad_rows", "expected_match"),
    [
        (
            [
                _row(
                    "Year 2009-2010",
                    3,
                    "500100",
                    "85123A",
                    "CREAM HEART",
                    0,
                    datetime(2010, 5, 2, 10, 0),
                    "2.5500",
                    1001,
                )
            ],
            "zero_quantity",
        ),
        (
            [
                _row(
                    "Year 2009-2010",
                    3,
                    "500101",
                    "85123A",
                    "CREAM HEART",
                    1,
                    datetime(2010, 5, 2, 10, 0),
                    "-2.5500",
                    1001,
                )
            ],
            "non_adjustment_negative_price",
        ),
        (
            [
                _row(
                    "Year 2009-2010",
                    3,
                    "C500102",
                    "85123A",
                    "CREAM HEART",
                    -1,
                    datetime(2010, 5, 2, 10, 0),
                    "-2.5500",
                    1001,
                )
            ],
            "non_adjustment_negative_price",
        ),
        (
            [
                _row(
                    "Year 2009-2010",
                    3,
                    "A500103",
                    "B",
                    "Adjust bad debt",
                    -1,
                    datetime(2010, 5, 2, 10, 0),
                    "-10.0000",
                    None,
                )
            ],
            "invalid_adjustment_A_row",
        ),
        (
            [
                _row(
                    "Year 2009-2010",
                    3,
                    "A500104",
                    "B",
                    "Adjust bad debt",
                    1,
                    datetime(2010, 5, 2, 10, 0),
                    "0.0000",
                    None,
                )
            ],
            "invalid_adjustment_A_row",
        ),
        (
            [
                _row(
                    "Year 2009-2010",
                    3,
                    "C500105",
                    "85123A",
                    "CREAM HEART",
                    -1,
                    datetime(2010, 5, 2, 10, 0),
                    "0.0000",
                    1001,
                )
            ],
            "non_positive_price_cancellation_C",
        ),
        (
            [
                _row(
                    "Year 2009-2010",
                    3,
                    "500106",
                    "85123A",
                    "CREAM HEART",
                    -2,
                    datetime(2010, 5, 2, 10, 0),
                    "2.5500",
                    None,
                )
            ],
            "non_ca_negative_quantity_outside_writeoff_exception",
        ),
        (
            [
                _row(
                    "Year 2009-2010",
                    3,
                    "500107",
                    "85123A",
                    "No Stock",
                    -2,
                    datetime(2010, 5, 2, 10, 0),
                    "0.0000",
                    1001,
                )
            ],
            "non_ca_negative_quantity_outside_writeoff_exception",
        ),
        (
            [
                _row(
                    "Year 2009-2010",
                    3,
                    "500108",
                    "85999",
                    "damages",
                    1,
                    datetime(2010, 5, 2, 10, 0),
                    "1.0000",
                    None,
                )
            ],
            "unresolved_stock_code_positive_price",
        ),
        (
            [
                _row(
                    "Year 2009-2010",
                    3,
                    "500109",
                    "MYSTERY_ALPHA",
                    "MYSTERY ITEM",
                    1,
                    datetime(2010, 5, 2, 10, 0),
                    "9.9900",
                    1001,
                )
            ],
            "unresolved_stock_code_positive_price",
        ),
        (
            [
                _row(
                    "Year 2009-2010",
                    3,
                    "500110",
                    "GIFT",
                    "Voucher",
                    1,
                    datetime(2010, 5, 2, 10, 0),
                    "10.0000",
                    None,
                )
            ],
            "unresolved_stock_code_positive_price",
        ),
        (
            [
                _row(
                    "Year 2009-2010",
                    3,
                    None,
                    "85123A",
                    "CREAM HEART",
                    1,
                    datetime(2010, 5, 2, 10, 0),
                    "2.5500",
                    1001,
                )
            ],
            "missing_required_fields",
        ),
        (
            [
                _row(
                    "Year 2009-2010",
                    3,
                    "500111",
                    "   ",
                    "BLANK",
                    1,
                    datetime(2010, 5, 2, 10, 0),
                    "0.0000",
                    None,
                )
            ],
            "missing_required_fields",
        ),
        (
            [
                _row(
                    "Year 2009-2010",
                    3,
                    "500112",
                    "85123A",
                    "CREAM HEART",
                    1,
                    datetime(2010, 5, 2, 10, 0),
                    "2.5500",
                    1001,
                ),
                _row(
                    "Year 2009-2010",
                    4,
                    "500112",
                    "85123A",
                    "CREAM HEART",
                    1,
                    datetime(2010, 5, 2, 10, 0),
                    "2.5500",
                    1002,
                ),
            ],
            "mixed-customer invoice",
        ),
        (
            [
                _row(
                    "Year 2009-2010",
                    3,
                    "500113",
                    "85123A",
                    "CREAM HEART",
                    1,
                    datetime(2010, 5, 2, 10, 0),
                    "2.5500",
                    1001,
                ),
                _row(
                    "Year 2009-2010",
                    4,
                    "500113",
                    "85123A",
                    "CREAM HEART",
                    1,
                    datetime(2010, 5, 2, 10, 0),
                    "2.5500",
                    None,
                ),
            ],
            "mixed-customer invoice",
        ),
        (
            [
                _row(
                    "Year 2009-2010",
                    3,
                    "500114",
                    "85123A",
                    "CREAM HEART",
                    1,
                    datetime(2010, 5, 2, 10, 0),
                    "2.5500",
                    1001,
                    country="United Kingdom",
                ),
                _row(
                    "Year 2009-2010",
                    4,
                    "500114",
                    "85123A",
                    "CREAM HEART",
                    1,
                    datetime(2010, 5, 2, 10, 0),
                    "2.5500",
                    1001,
                    country="France",
                ),
            ],
            "mixed-country invoice",
        ),
    ],
)
def test_batch2_anomaly_guards_fail_closed_and_preserve_prior_snapshot(
    bad_rows: list[StagedSourceRow],
    expected_match: str,
) -> None:
    baseline_rows = [
        _row(
            "Year 2009-2010",
            2,
            "490001",
            "85123A",
            "CREAM HEART",
            2,
            datetime(2010, 5, 1, 9, 0),
            "2.5500",
            1001,
        ),
    ]

    with duckdb_connection(":memory:") as conn:
        _seed_staging(conn, baseline_rows, run_id="ingest_base")
        res_base = run_cleaning_dispositions_on_connection(conn)

        disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)
        tax_tbl = qualify_table(conn, STOCK_CODE_TAXONOMY_TABLE)
        runs_tbl = qualify_table(conn, CLEANING_RUNS_TABLE)
        snap_disp = conn.execute(
            f"SELECT * FROM {disp_tbl} ORDER BY source_sheet, excel_row"
        ).fetchall()
        snap_tax = conn.execute(f"SELECT * FROM {tax_tbl} ORDER BY stock_code_canonical").fetchall()

        _seed_staging(conn, baseline_rows + bad_rows, run_id="ingest_bad")
        with pytest.raises(CleaningInvariantError, match=expected_match):
            run_cleaning_dispositions_on_connection(conn)

        # Rollback preserves prior Batch 2 snapshot intact and drops temp tables.
        assert (
            conn.execute(f"SELECT * FROM {disp_tbl} ORDER BY source_sheet, excel_row").fetchall()
            == snap_disp
        )
        assert (
            conn.execute(f"SELECT * FROM {tax_tbl} ORDER BY stock_code_canonical").fetchall()
            == snap_tax
        )
        for temp_name in ("temp_datalens_overlap_pairs", "temp_datalens_raw_to_canonical_sku"):
            with pytest.raises(duckdb.CatalogException):
                conn.execute(f"SELECT * FROM {temp_name}")

        failed_audit = conn.execute(
            f"""
            SELECT source_ingestion_run_id, status, error_category, pipeline_stage
            FROM {runs_tbl}
            WHERE cleaning_run_id != ?
            """,
            [res_base.cleaning_run_id],
        ).fetchone()
        assert failed_audit == (
            "ingest_bad",
            "failed",
            "cleaning_invariant_violation",
            "batch2_dispositions",
        )


def test_batch2_production_count_guards_and_success_finalization_rollback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows_v1 = [
        _row(
            "Year 2009-2010",
            2,
            "490001",
            "85123A",
            "CREAM HEART",
            1,
            datetime(2010, 5, 1, 9, 0),
            "2.5500",
            1001,
        ),
    ]
    rows_v2 = [
        _row(
            "Year 2010-2011",
            2,
            "540001",
            "22423",
            "REGENCY CAKESTAND 3 TIER",
            2,
            datetime(2011, 2, 1, 10, 0),
            "12.7500",
            13001,
        ),
    ]

    with duckdb_connection(":memory:") as conn:
        disp_tbl = qualify_table(conn, ROW_DISPOSITIONS_TABLE)
        tax_tbl = qualify_table(conn, STOCK_CODE_TAXONOMY_TABLE)
        runs_tbl = qualify_table(conn, CLEANING_RUNS_TABLE)

        _seed_staging(conn, rows_v1, run_id="ingest_r1")
        with pytest.raises(CleaningInvariantError, match="1,067,371"):
            run_cleaning_dispositions_on_connection(conn, expect_production_counts=True)

        guard_rows = conn.execute(
            f"""
            SELECT
                cleaning_run_id,
                source_ingestion_run_id,
                status,
                error_category,
                raw_rows_total,
                pipeline_stage
            FROM {runs_tbl}
            """
        ).fetchall()
        assert len(guard_rows) == 1
        guard_fail_id = str(guard_rows[0][0])
        assert guard_rows[0][1:] == (
            "ingest_r1",
            "failed",
            "cleaning_invariant_violation",
            0,
            "batch2_dispositions",
        )

        res1 = run_cleaning_dispositions_on_connection(conn)
        assert res1.cleaning_run_id != guard_fail_id
        assert res1.deduped_rows_total == 1

        snap1_disp = conn.execute(
            f"SELECT * FROM {disp_tbl} ORDER BY source_sheet, excel_row"
        ).fetchall()
        snap1_tax = conn.execute(
            f"SELECT * FROM {tax_tbl} ORDER BY stock_code_canonical"
        ).fetchall()

        _seed_staging(conn, rows_v2, run_id="ingest_r2")
        original_finalize = cleaning_module._finalize_cleaning_run

        def _fail_success(target_conn: duckdb.DuckDBPyConnection, **kwargs: object) -> None:
            if kwargs.get("status") == "succeeded":
                raise RuntimeError("Simulated Batch 2 finalization failure")
            original_finalize(target_conn, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(cleaning_module, "_finalize_cleaning_run", _fail_success)
        with pytest.raises(RuntimeError, match="Simulated Batch 2 finalization failure"):
            run_cleaning_dispositions_on_connection(conn)
        monkeypatch.undo()

        assert (
            conn.execute(f"SELECT * FROM {disp_tbl} ORDER BY source_sheet, excel_row").fetchall()
            == snap1_disp
        )
        assert (
            conn.execute(f"SELECT * FROM {tax_tbl} ORDER BY stock_code_canonical").fetchall()
            == snap1_tax
        )
        for temp_name in ("temp_datalens_overlap_pairs", "temp_datalens_raw_to_canonical_sku"):
            with pytest.raises(duckdb.CatalogException):
                conn.execute(f"SELECT * FROM {temp_name}")

        finalize_fail_rows = conn.execute(
            f"""
            SELECT
                cleaning_run_id,
                source_ingestion_run_id,
                status,
                error_category,
                error_message,
                raw_rows_total,
                pipeline_stage
            FROM {runs_tbl}
            WHERE source_ingestion_run_id = 'ingest_r2'
            """
        ).fetchall()
        assert len(finalize_fail_rows) == 1
        finalize_fail_id = str(finalize_fail_rows[0][0])
        assert finalize_fail_rows[0][1:] == (
            "ingest_r2",
            "failed",
            "unexpected_error",
            "Simulated Batch 2 finalization failure",
            0,
            "batch2_dispositions",
        )

        res_ok = run_cleaning_dispositions_on_connection(conn)
        assert res_ok.cleaning_run_id != finalize_fail_id
        assert res_ok.source_ingestion_run_id == "ingest_r2"
        assert res_ok.disposition_counts["valid_paid_merchandise_identified"] == 1
        assert res_ok.lens2_qualifying_purchase_rows == 1
        tax_skus = conn.execute(f"SELECT stock_code_canonical FROM {tax_tbl}").fetchall()
        assert tax_skus == [("22423",)]

        runs_by_id = {
            str(r[0]): r[1:]
            for r in conn.execute(
                f"""
                SELECT
                    cleaning_run_id,
                    source_ingestion_run_id,
                    status,
                    error_category,
                    raw_rows_total,
                    pipeline_stage
                FROM {runs_tbl}
                """
            ).fetchall()
        }
        assert runs_by_id == {
            guard_fail_id: (
                "ingest_r1",
                "failed",
                "cleaning_invariant_violation",
                0,
                "batch2_dispositions",
            ),
            res1.cleaning_run_id: (
                "ingest_r1",
                "succeeded",
                None,
                1,
                "batch2_dispositions",
            ),
            finalize_fail_id: (
                "ingest_r2",
                "failed",
                "unexpected_error",
                0,
                "batch2_dispositions",
            ),
            res_ok.cleaning_run_id: (
                "ingest_r2",
                "succeeded",
                None,
                1,
                "batch2_dispositions",
            ),
        }
