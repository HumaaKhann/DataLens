"""Tests for Phase 5, Batch 2 (Tasks 5.5–5.7): customer concentration, SKUs & statistics."""

from __future__ import annotations

import statistics
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import numpy as np
import pytest
from scipy import stats as scipy_stats

from backend.core.db import duckdb_connection
from backend.pipeline.analytics import (
    MART_RFM_CUSTOMER_SEGMENTS_TABLE,
    MART_RFM_SEGMENT_SUMMARY_TABLE,
    MissingPhase4MartsError,
    run_phase5_batch1_analytics_on_connection,
)
from backend.pipeline.analytics_batch2 import (
    _proportion_comparison,
    benjamini_hochberg_fdr,
    bootstrap_scalar_ci,
    compute_gini,
    compute_lorenz_deciles,
    compute_pareto_tiers,
    run_phase5_batch2_analytics,
    run_phase5_batch2_analytics_on_connection,
    wilson_interval,
)
from backend.pipeline.analytics_batch2 import (
    main as batch2_main,
)
from backend.pipeline.cleaning import (
    CLEANING_RUNS_TABLE,
    ROW_DISPOSITIONS_TABLE,
    STOCK_CODE_TAXONOMY_TABLE,
    run_cleaning_dispositions_on_connection,
)
from backend.pipeline.core import (
    CORE_REFRESH_RUNS_TABLE,
    DIM_CUSTOMER_TABLE,
    DIM_DATE_TABLE,
    DIM_PRODUCT_TABLE,
    FACT_INVOICE_LINES_TABLE,
    refresh_core_warehouse_on_connection,
)
from backend.pipeline.marts import (
    MART_COHORT_RETENTION_MONTHLY_TABLE,
    MART_COMMERCIAL_DAILY_TABLE,
    MART_COMMERCIAL_MONTHLY_TABLE,
    MART_CUSTOMER_LIFETIME_KPIS_TABLE,
    MART_EXECUTIVE_KPI_SUMMARY_TABLE,
    MART_REFRESH_RUNS_TABLE,
    refresh_batch1_marts_on_connection,
)
from backend.pipeline.outliers import (
    ROW_OUTLIER_FLAGS_TABLE,
    run_outlier_and_offset_audit_on_connection,
)
from backend.pipeline.staging import INGESTION_RUNS_TABLE, RAW_TRANSACTIONS_TABLE
from tests.test_core_warehouse import _row, _seed_staging
from tests.test_marts_batch1 import _build_batch1_fixture_rows
from tests.test_phase5_analytics_batch1 import _fp


def test_phase5_batch2_fails_closed_without_prerequisites() -> None:
    with duckdb_connection(":memory:") as conn:
        with pytest.raises(MissingPhase4MartsError):
            run_phase5_batch2_analytics_on_connection(conn)

        # Also verify fail-closed when Phase 4 exists cleanly but Phase 5 Batch 1 RFM is absent.
        _seed_staging(
            conn,
            [
                _row(
                    "Year 2009-2010",
                    2,
                    "560001",
                    "85123A",
                    "HEART",
                    1,
                    datetime(2010, 3, 1, 10, 0),
                    "10.0000",
                    9101,
                )
            ],
            run_id="ingest_p5_missing_rfm",
        )
        run_cleaning_dispositions_on_connection(conn)
        run_outlier_and_offset_audit_on_connection(conn)
        refresh_core_warehouse_on_connection(conn)
        refresh_batch1_marts_on_connection(conn)
        with pytest.raises(MissingPhase4MartsError, match="mart_rfm_customer_segments"):
            run_phase5_batch2_analytics_on_connection(conn)


def test_pure_concentration_and_statistical_helpers() -> None:
    # Gini edge cases
    assert compute_gini([]) is None
    assert compute_gini([Decimal("0"), Decimal("0")]) is None
    assert compute_gini([Decimal("42.50")]) == Decimal("0.000000")
    assert compute_gini([Decimal("10"), Decimal("10"), Decimal("10")]) == Decimal("0.000000")
    # Sorted [0, 0, 0, 100]: (2*(4*100))/(4*100) - 5/4 = 2 - 1.25 = 0.75
    assert compute_gini([Decimal("100"), Decimal("0"), Decimal("0"), Decimal("0")]) == Decimal(
        "0.750000"
    )
    with pytest.raises(ValueError, match="non-negative"):
        compute_gini([Decimal("-1.00"), Decimal("10.00")])

    # Pareto tie-expansion awareness & Lorenz monotonicity
    assert compute_pareto_tiers([]) == ()
    assert compute_lorenz_deciles([]) == ()
    tiers = compute_pareto_tiers(
        [
            (Decimal("100"), 5),
            (Decimal("50"), 2),
            (Decimal("50"), 2),
            (Decimal("10"), 1),
            (Decimal("10"), 1),
        ],
        percentages=(20, 40),
    )
    assert tiers[0].head_count == 1
    assert tiers[0].tie_expanded_count == 1
    assert tiers[1].head_count == 2  # ceil(0.4 * 5) = 2 -> hits cutoff=50 tied at rows 2 & 3
    assert tiers[1].tie_expanded_count == 3
    assert tiers[1].tie_expanded_share is not None
    assert tiers[1].spend_or_gms_share is not None
    assert tiers[1].tie_expanded_share > tiers[1].spend_or_gms_share

    deciles = compute_lorenz_deciles([(Decimal(i), 1) for i in range(1, 21)])
    assert len(deciles) == 10
    assert deciles[-1].cumulative_entity_share == Decimal("1.000000")
    assert deciles[-1].cumulative_value_share == Decimal("1.000000")
    assert deciles[-1].cumulative_activity_share == Decimal("1.000000")

    # Wilson score interval bounds
    assert wilson_interval(0, 0) == (None, None, None)
    p0, l0, h0 = wilson_interval(0, 20)
    assert p0 == 0.0 and l0 == 0.0 and 0.0 < (h0 or 0.0) < 0.25
    p1, l1, h1 = wilson_interval(20, 20)
    assert p1 == 1.0 and h1 == 1.0 and 0.75 < (l1 or 0.0) < 1.0
    with pytest.raises(ValueError, match="Invalid counts"):
        wilson_interval(5, 3)

    # Benjamini-Hochberg FDR
    q_vals = benjamini_hochberg_fdr([0.001, None, 0.04, 0.20])
    assert q_vals[1] is None
    assert q_vals[0] is not None and q_vals[0] >= 0.001
    assert q_vals[2] is not None and q_vals[2] >= 0.04
    assert q_vals[3] is not None and 0.20 <= q_vals[3] <= 1.0
    with pytest.raises(ValueError, match="p-values"):
        benjamini_hochberg_fdr([1.2])

    # Bootstrap deterministic seed & zero-variance handling
    assert bootstrap_scalar_ci(
        np.asarray([], dtype=np.float64), "median", seed=7, resamples=50
    ) == (
        None,
        None,
        None,
    )
    c_pt, c_lo, c_hi = bootstrap_scalar_ci(
        np.asarray([5.0, 5.0, 5.0]), "gini", seed=7, resamples=50
    )
    assert c_pt == 0.0 and c_lo == 0.0 and c_hi == 0.0
    arr = np.asarray([10.0, 20.0, 35.0, 80.0, 120.0], dtype=np.float64)
    assert bootstrap_scalar_ci(arr, "top10_share", seed=99, resamples=100) == bootstrap_scalar_ci(
        arr, "top10_share", seed=99, resamples=100
    )

    # Fisher fallback for tiny expected cells vs Chi-square for larger cells
    fisher_t, *_ = _proportion_comparison(1, 5, 4, 6)
    chi_t, *_ = _proportion_comparison(40, 100, 60, 100)
    assert fisher_t == "Fisher's exact test"
    assert chi_t == "Pearson chi-square (2x2)"


def test_batch2_empty_qualifying_and_writeoff_separation() -> None:
    rows = [
        _row(
            "Year 2009-2010",
            2,
            "520001",
            "POST",
            "POSTAGE",
            1,
            datetime(2010, 2, 1, 9, 0),
            "15.0000",
            9501,
        ),
        _row(
            "Year 2009-2010",
            3,
            "C520002",
            "85123A",
            "HEART",
            -1,
            datetime(2010, 2, 2, 10, 0),
            "5.0000",
            9501,
        ),
        # Zero-price inventory write-off (neg qty, price == 0) stays separate from C-cancels
        _row(
            "Year 2009-2010",
            4,
            "520003",
            "85123A",
            "damaged",
            -3,
            datetime(2010, 2, 3, 11, 0),
            "0.0000",
            None,
        ),
    ]
    with duckdb_connection(":memory:") as conn:
        _seed_staging(conn, rows, run_id="ingest_p5_b2_empty")
        run_cleaning_dispositions_on_connection(conn)
        run_outlier_and_offset_audit_on_connection(conn)
        refresh_core_warehouse_on_connection(conn)
        refresh_batch1_marts_on_connection(conn)
        run_phase5_batch1_analytics_on_connection(conn)

        rep = run_phase5_batch2_analytics_on_connection(conn, seed=42, resamples=50)
        cb = rep.customer_behavior
        pp = rep.product_performance
        assert cb.qualifying_customers == 0
        assert cb.non_qualifying_identified_customers == 1
        assert cb.non_qualifying_cancel_value == Decimal("5.0000")
        assert cb.customer_spend_gini is None
        assert cb.intervals_baseline.interval_count == 0
        assert pp.confirmed_merchandise_skus == 1
        assert pp.paid_confirmed_merchandise_skus == 0
        assert pp.cancel_or_zero_only_merchandise_skus == 1
        assert pp.merchandise_gms == Decimal("0.0000")
        assert pp.merchandise_cancel_value == Decimal("5.0000")
        assert pp.merchandise_net_revenue == Decimal("-5.0000")
        assert pp.merchandise_cancel_to_gross_ratio is None
        assert pp.top_revenue_skus[0].writeoff_lines == 1
        assert (
            "0 of 1 C-prefixed invoices (1 C-prefixed lines; 1 disposition C-invoices; "
            "1 merchandise C-invoices)" in pp.terminology_limitation_note
        )
        assert "Zero-price inventory write-offs (1 lines)" in pp.terminology_limitation_note


def test_batch2_single_customer_and_single_sku_edge_case() -> None:
    """N = 1 customer, N = 1 SKU: 0 intervals, single weekday, empty comparator groups."""
    rows = [
        _row(
            "Year 2009-2010",
            2,
            "560901",
            "85123A",
            "HEART HOLDER",
            3,
            datetime(2010, 4, 15, 11, 0),
            "10.0000",
            9801,
        )
    ]
    with duckdb_connection(":memory:") as conn:
        _seed_staging(conn, rows, run_id="ingest_p5_b2_n1")
        run_cleaning_dispositions_on_connection(conn)
        run_outlier_and_offset_audit_on_connection(conn)
        refresh_core_warehouse_on_connection(conn)
        refresh_batch1_marts_on_connection(conn)
        run_phase5_batch1_analytics_on_connection(conn)

        rep = run_phase5_batch2_analytics_on_connection(conn, seed=11, resamples=40)
        cb = rep.customer_behavior
        pp = rep.product_performance
        assert cb.qualifying_customers == 1
        assert cb.qualifying_paid_spend == Decimal("30.0000")
        assert cb.intervals_baseline.interval_count == 0
        assert cb.customer_spend_gini == Decimal("0.000000")
        assert cb.customer_order_gini == Decimal("0.000000")
        assert pp.confirmed_merchandise_skus == 1
        assert pp.paid_confirmed_merchandise_skus == 1
        assert pp.sku_gms_gini == Decimal("0.000000")
        assert "0 of 0 C-prefixed invoices (0 C-prefixed lines" in pp.terminology_limitation_note

        tests_by_id = {t.hypothesis_id: t for t in rep.statistical_tests}
        # Empty repeat group (n_a=0), <2 active weekdays, and N=1 < 3 for Spearman all yield None.
        assert tests_by_id["H-A1"].n_a == 0 and tests_by_id["H-A1"].p_value is None
        assert tests_by_id["H-B1"].p_value is None
        assert tests_by_id["H-D1"].p_value is None
        assert tests_by_id["H-D2"].p_value is None


def test_batch2_rich_fixture_reconciliation_concentration_and_immutability(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rows = _build_batch1_fixture_rows()
    next_row = max(r.excel_row for r in rows if r.source_sheet == "Year 2009-2010") + 1
    # Add write-off on 85123A and a heavy guest + identified cancellation test case
    rows.extend(
        [
            _row(
                "Year 2009-2010",
                next_row,
                "560201",
                "85123A",
                "damaged",
                -5,
                datetime(2010, 5, 10, 12, 0),
                "0.0000",
                None,
            ),
            _row(
                "Year 2009-2010",
                next_row + 1,
                "560202",
                "22423",
                "CAKESTAND",
                10,
                datetime(2010, 6, 1, 10, 0),
                "10.0000",
                None,
            ),
        ]
    )

    rich_db = tmp_path / "rich_b2.duckdb"
    with duckdb_connection(rich_db, read_only=False) as conn:
        _seed_staging(conn, rows, run_id="ingest_p5_b2_rich")
        run_cleaning_dispositions_on_connection(conn)
        run_outlier_and_offset_audit_on_connection(conn)
        refresh_core_warehouse_on_connection(conn)
        refresh_batch1_marts_on_connection(conn)
        run_phase5_batch1_analytics_on_connection(conn)

    protected = [
        INGESTION_RUNS_TABLE,
        RAW_TRANSACTIONS_TABLE,
        CLEANING_RUNS_TABLE,
        STOCK_CODE_TAXONOMY_TABLE,
        ROW_DISPOSITIONS_TABLE,
        ROW_OUTLIER_FLAGS_TABLE,
        CORE_REFRESH_RUNS_TABLE,
        DIM_CUSTOMER_TABLE,
        DIM_PRODUCT_TABLE,
        DIM_DATE_TABLE,
        FACT_INVOICE_LINES_TABLE,
        MART_REFRESH_RUNS_TABLE,
        MART_COMMERCIAL_DAILY_TABLE,
        MART_COMMERCIAL_MONTHLY_TABLE,
        MART_CUSTOMER_LIFETIME_KPIS_TABLE,
        MART_COHORT_RETENTION_MONTHLY_TABLE,
        MART_EXECUTIVE_KPI_SUMMARY_TABLE,
        MART_RFM_CUSTOMER_SEGMENTS_TABLE,
        MART_RFM_SEGMENT_SUMMARY_TABLE,
    ]
    with duckdb_connection(rich_db, read_only=True) as conn:
        pre_hashes = {t: _fp(conn, t) for t in protected}

    rep1 = run_phase5_batch2_analytics(
        rich_db, seed=1234, resamples=200, min_sku_lines=1, min_sku_gms=Decimal("1.0000")
    )
    rep2 = run_phase5_batch2_analytics(
        rich_db, seed=1234, resamples=200, min_sku_lines=1, min_sku_gms=Decimal("1.0000")
    )
    assert rep1 == rep2

    with duckdb_connection(rich_db, read_only=True) as conn:
        for t, exp_fp in pre_hashes.items():
            assert _fp(conn, t) == exp_fp

    cb = rep1.customer_behavior
    assert cb.qualifying_customers == 5
    assert sum(b.customer_count for b in cb.frequency_buckets) == cb.qualifying_customers
    assert sum(b.order_count for b in cb.frequency_buckets) == cb.qualifying_orders
    assert (
        sum((b.qualifying_spend for b in cb.frequency_buckets), Decimal("0"))
        == cb.qualifying_paid_spend
    )
    assert cb.intervals_baseline.interval_count >= cb.intervals_excl_partial_dec2011.interval_count
    assert cb.customer_spend_gini is not None and Decimal("0") <= cb.customer_spend_gini <= Decimal(
        "1"
    )
    shares = [t.spend_or_gms_share for t in cb.pareto_tiers if t.spend_or_gms_share is not None]
    assert shares == sorted(shares)
    assert cb.lorenz_deciles[-1].cumulative_value_share == Decimal("1.000000")

    pp = rep1.product_performance
    assert sum(c.sku_count for c in pp.category_reconciliation) == pp.total_canonical_skus
    assert pp.merchandise_net_revenue == pp.merchandise_gms - pp.merchandise_cancel_value
    assert sum(c.zero_price_writeoff_lines for c in pp.category_reconciliation) == 2
    assert pp.volume_filtered_sku_count >= 1

    # Statistical & FDR validation
    assert len(rep1.statistical_tests) >= 8
    for st in rep1.statistical_tests:
        if st.p_value is not None and st.fdr_q_value is not None:
            assert 0.0 <= st.p_value <= st.fdr_q_value <= 1.0
    for ue in rep1.uncertainty_estimates:
        if ue.point_estimate is not None and ue.ci_low is not None and ue.ci_high is not None:
            assert ue.ci_low <= ue.point_estimate <= ue.ci_high

    # Independent numerical assertions computed directly from warehouse tables in Python.
    with duckdb_connection(rich_db, read_only=True) as conn:
        cust_raw = conn.execute(
            f"""
            SELECT qualifying_paid_spend, qualifying_paid_invoice_count,
                   customer_qualifying_aov, merchandise_cancellation_value
            FROM {MART_CUSTOMER_LIFETIME_KPIS_TABLE}
            WHERE is_lens2_qualifying_customer
            ORDER BY customer_id
            """
        ).fetchall()
        spends_asc = sorted(Decimal(str(r[0])) for r in cust_raw)
        n_c = len(spends_asc)
        tot_s = sum(spends_asc, Decimal("0"))
        exp_gini = (
            Decimal(2) * sum((Decimal(i + 1) * v for i, v in enumerate(spends_asc)), Decimal("0"))
        ) / (Decimal(n_c) * tot_s) - Decimal(n_c + 1) / Decimal(n_c)
        assert cb.customer_spend_gini == exp_gini.quantize(
            Decimal("0.000001"), rounding=ROUND_HALF_UP
        )

        top1_amt = max(spends_asc)
        assert cb.pareto_tiers[2].top_pct == 10
        assert cb.pareto_tiers[2].head_count == 1
        assert cb.pareto_tiers[2].spend_or_gms_amount == top1_amt.quantize(Decimal("0.0001"))
        assert cb.pareto_tiers[2].spend_or_gms_share == (top1_amt / tot_s).quantize(
            Decimal("0.000001"), rounding=ROUND_HALF_UP
        )

        # Independent inter-purchase intervals calculation
        inv_ts = conn.execute(
            f"""
            SELECT DISTINCT customer_id, invoice, invoice_event_timestamp
            FROM {FACT_INVOICE_LINES_TABLE}
            WHERE is_lens2_qualifying_purchase AND customer_id IS NOT NULL
            ORDER BY customer_id, invoice_event_timestamp, invoice
            """
        ).fetchall()
        by_cust: dict[int, list[datetime]] = {}
        for cid, _inv, ts in inv_ts:
            by_cust.setdefault(int(cid), []).append(ts)
        indep_gaps = [
            (ts_list[i] - ts_list[i - 1]).total_seconds() / 86400.0
            for ts_list in by_cust.values()
            for i in range(1, len(ts_list))
        ]
        assert cb.intervals_baseline.interval_count == len(indep_gaps)
        assert cb.intervals_baseline.median_days == round(statistics.median(indep_gaps), 4)
        assert cb.intervals_baseline.gt_90d_count == sum(1 for g in indep_gaps if g > 90.0)

        # Independent H-A1 Mann-Whitney U and H-D1 Spearman rho
        tests_map = {t.hypothesis_id: t for t in rep1.statistical_tests}
        rep_aovs = np.asarray([float(r[2]) for r in cust_raw if int(r[1]) >= 2], dtype=np.float64)
        sgl_aovs = np.asarray([float(r[2]) for r in cust_raw if int(r[1]) == 1], dtype=np.float64)
        mwu = scipy_stats.mannwhitneyu(
            rep_aovs, sgl_aovs, alternative="two-sided", method="asymptotic"
        )
        assert tests_map["H-A1"].statistic == pytest.approx(float(mwu.statistic))
        assert tests_map["H-A1"].p_value == pytest.approx(float(mwu.pvalue))

        freq_v = np.asarray([float(r[1]) for r in cust_raw], dtype=np.float64)
        cr_v = np.asarray([float(r[3]) / float(r[0]) for r in cust_raw], dtype=np.float64)
        sp_res = scipy_stats.spearmanr(freq_v, cr_v)
        assert tests_map["H-D1"].statistic == pytest.approx(float(sp_res.statistic))
        assert tests_map["H-D1"].p_value == pytest.approx(float(sp_res.pvalue))

        # Independent P95/P99 and dynamic C-invoice limitation count verification
        assert cb.ident_order_p95_gms is not None and cb.guest_order_p95_gms is not None
        assert (
            "0 of 3 C-prefixed invoices (3 C-prefixed lines; 3 disposition C-invoices; "
            "2 merchandise C-invoices)" in pp.terminology_limitation_note
        )

    # CLI main() smoke test against rich_db with controlled seed & resamples
    monkeypatch.setenv("DATALENS_DUCKDB_PATH", str(rich_db))
    rc = batch2_main(["--seed", "77", "--resamples", "40"])
    out = capsys.readouterr().out.strip()
    assert rc == 0
    assert out.startswith("[analytics_batch2] qual_custs=5 ")
    assert "tests=10 unc=6" in out
