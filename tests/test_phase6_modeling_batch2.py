"""Tests for Phase 6, Batch 2 (Tasks 6.4-6.7): Baselines, models, clustered CIs & metadata."""

from __future__ import annotations

import csv
import dataclasses
import json
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from backend.core.db import duckdb_connection
from backend.pipeline.cleaning import (
    qualify_table,
    run_cleaning_dispositions_on_connection,
)
from backend.pipeline.core import (
    FACT_INVOICE_LINES_TABLE,
    refresh_core_warehouse_on_connection,
)
from backend.pipeline.features import (
    IMPLEMENTED_FEATURE_NAMES,
    Phase6Batch1Result,
    build_temporal_dataset_on_connection,
)
from backend.pipeline.modeling import (
    EmptySplitError,
    TemporalSplitLeakageError,
    build_cluster_resamples,
    main,
    run_phase6_batch2_modeling,
    run_phase6_batch2_pipeline,
)
from backend.pipeline.outliers import run_outlier_and_offset_audit_on_connection
from tests.test_core_warehouse import _row, _seed_staging


def _build_synthetic_multiyear_rows() -> list[object]:
    """Generate deterministic multi-year synthetic transactions spanning T1..T4."""
    rows: list[object] = []
    ex_row = 2
    inv_num = 600000

    # Anchor dates: T1=2010-12-10, T2=2011-03-11, T3=2011-06-10, T4=2011-09-09; end=2011-12-09 12:50
    # Group A (cust 1001..1015): loyal active repeat buyers across T1..T4
    for i in range(15):
        cid = 1001 + i
        buy_dates = [
            datetime(2009, 12, 2, 10, 0),
            datetime(2010, 6, 15, 10, 0),
            datetime(2010, 11, 20, 10, 0),
            datetime(2011, 1, 20, 10, 0),
            datetime(2011, 4, 20, 10, 0),
            datetime(2011, 7, 20, 10, 0),
            datetime(2011, 10, 20, 10, 0),
        ]
        for dt in buy_dates:
            sheet = (
                "Year 2009-2010"
                if dt.year == 2009 or (dt.year == 2010 and dt.month <= 11)
                else "Year 2010-2011"
            )
            inv_num += 1
            rows.append(
                _row(
                    sheet,
                    ex_row,
                    str(inv_num),
                    "85123A",
                    "LANTERN",
                    2 + (i % 3),
                    dt + timedelta(hours=(i % 4)),
                    "12.00",
                    cid,
                    "United Kingdom" if i % 4 != 0 else "France",
                )
            )
            ex_row += 1

    # Group B (cust 2001..2015): early buyers who turn inactive (> 90d recency)
    for i in range(15):
        cid = 2001 + i
        for dt, sheet in (
            (datetime(2010, 2, 10, 11, 0), "Year 2009-2010"),
            (datetime(2010, 5, 10, 11, 0), "Year 2009-2010"),
        ):
            inv_num += 1
            rows.append(
                _row(
                    sheet,
                    ex_row,
                    str(inv_num),
                    "84879",
                    "ORNAMENT",
                    1,
                    dt + timedelta(hours=(i % 3)),
                    "8.00",
                    cid,
                    "United Kingdom",
                )
            )
            ex_row += 1

    # Group C (cust 3001..3012): single-order buyers mostly inactive; a few active in T3/T4
    for i in range(12):
        cid = 3001 + i
        inv_num += 1
        rows.append(
            _row(
                "Year 2009-2010",
                ex_row,
                str(inv_num),
                "22423",
                "CAKESTAND",
                1,
                datetime(2010, 8, 1 + i, 14, 0),
                "15.00",
                cid,
                "Germany" if i % 3 == 0 else "United Kingdom",
            )
        )
        ex_row += 1

    # Unseen country 'Australia' appearing strictly after T2 (for T3/T4 unknown-category test)
    inv_num += 1
    rows.append(
        _row(
            "Year 2010-2011",
            ex_row,
            str(inv_num),
            "85123A",
            "LANTERN",
            2,
            datetime(2011, 5, 1, 10, 0),
            "10.00",
            4001,
            "Australia",
        )
    )
    ex_row += 1

    # Final partial day anchor at 2011-12-09 12:50:00 (distinct customer 4002 buying once)
    inv_num += 1
    rows.append(
        _row(
            "Year 2010-2011",
            ex_row,
            str(inv_num),
            "85123A",
            "LANTERN",
            1,
            datetime(2011, 12, 9, 12, 50),
            "5.00",
            4002,
            "United Kingdom",
        )
    )
    return rows


def _build_batch1_fixture() -> Phase6Batch1Result:
    rows = _build_synthetic_multiyear_rows()
    with duckdb_connection(":memory:") as conn:
        _seed_staging(conn, rows)
        run_cleaning_dispositions_on_connection(conn)
        run_outlier_and_offset_audit_on_connection(conn)
        refresh_core_warehouse_on_connection(conn)
        return build_temporal_dataset_on_connection(conn)


def test_baselines_and_holdout_isolation() -> None:
    """Verify prevalence & recency direction/threshold derive strictly without holdout."""
    batch1 = _build_batch1_fixture()
    res_orig = run_phase6_batch2_modeling(
        batch1, n_bootstrap=50, created_at_utc="2026-11-29T00:00:00Z"
    )

    prev_cand = res_orig.metadata.candidates["baseline_prevalence"]
    rec_cand = res_orig.metadata.candidates["baseline_recency"]
    assert prev_cand.is_baseline is True
    assert rec_cand.is_baseline is True
    assert rec_cand.threshold_selection_source == "train"
    assert rec_cand.selected_hyperparams["direction"] == (
        "positive_higher_recency_higher_inactivity_risk"
    )

    # Flip EVERY holdout label (y -> 1 - y) and re-run:
    # Train prevalence, recency cutoff, selection & threshold must NOT move.
    mutated_rows = [
        dataclasses.replace(
            r,
            target_inactive_90d=(1 - r.target_inactive_90d)
            if r.split_role == "holdout_test"
            else r.target_inactive_90d,
        )
        for r in batch1.rows
    ]
    batch1_mut = dataclasses.replace(batch1, rows=tuple(mutated_rows))
    res_mut = run_phase6_batch2_modeling(
        batch1_mut, n_bootstrap=50, created_at_utc="2026-11-29T00:00:00Z"
    )

    assert res_mut.metadata.candidates["baseline_prevalence"].selected_hyperparams == (
        prev_cand.selected_hyperparams
    )
    assert res_mut.metadata.candidates["baseline_recency"].selected_hyperparams == (
        rec_cand.selected_hyperparams
    )
    assert res_mut.metadata.candidates["baseline_recency"].operating_threshold == (
        rec_cand.operating_threshold
    )
    assert res_mut.metadata.selected_model_name == res_orig.metadata.selected_model_name
    assert res_mut.metadata.operating_threshold == res_orig.metadata.operating_threshold
    assert res_mut.metadata.model_params == res_orig.metadata.model_params
    assert (
        res_mut.metadata.calibration_info["val_fitted_platt_slope"]
        == res_orig.metadata.calibration_info["val_fitted_platt_slope"]
    )
    assert (
        res_mut.metadata.calibration_info["val_fitted_platt_intercept"]
        == res_orig.metadata.calibration_info["val_fitted_platt_intercept"]
    )
    assert (
        res_mut.metadata.candidates[res_mut.metadata.selected_model_name].validation_metrics
        == res_orig.metadata.candidates[res_orig.metadata.selected_model_name].validation_metrics
    )
    # Predictions on holdout inputs stay bit-identical when holdout y flips,
    # while post-selection holdout metrics/diagnostics reflect the flipped labels.
    ho_probs_orig = [
        p.predicted_inactivity_prob for p in res_orig.predictions if p.split_role == "holdout_test"
    ]
    ho_probs_mut = [
        p.predicted_inactivity_prob for p in res_mut.predictions if p.split_role == "holdout_test"
    ]
    assert ho_probs_orig == ho_probs_mut
    assert (
        res_mut.metadata.calibration_info["holdout_raw_brier_diagnostic"]
        != res_orig.metadata.calibration_info["holdout_raw_brier_diagnostic"]
    )
    assert (
        res_mut.metadata.candidates[
            res_mut.metadata.selected_model_name
        ].holdout_metrics.overall.brier_score
        != res_orig.metadata.candidates[
            res_orig.metadata.selected_model_name
        ].holdout_metrics.overall.brier_score
    )


def test_chronological_split_enforcement_and_leakage_guards() -> None:
    """Reject overlapping windows, reversed chronology, and forbidden identifier columns."""
    batch1 = _build_batch1_fixture()

    # 1. Overlapping adjacent outcome windows flagged
    bad_plan_overlap = dataclasses.replace(
        batch1.evaluation_plan, max_adjacent_outcome_overlap_days=5, cross_split_leakage_free=False
    )
    with pytest.raises(TemporalSplitLeakageError, match="overlap"):
        run_phase6_batch2_modeling(dataclasses.replace(batch1, evaluation_plan=bad_plan_overlap))

    # 2. Validation outcome window overlapping holdout outcome start
    snaps = list(batch1.evaluation_plan.snapshots)
    bad_val = dataclasses.replace(snaps[2], outcome_end_date=snaps[3].outcome_start_date)
    bad_plan_dates = dataclasses.replace(
        batch1.evaluation_plan, snapshots=tuple([snaps[0], snaps[1], bad_val, snaps[3]])
    )
    with pytest.raises(TemporalSplitLeakageError, match="leaks"):
        run_phase6_batch2_modeling(dataclasses.replace(batch1, evaluation_plan=bad_plan_dates))

    # 3. Forbidden column leaked into feature_names
    with pytest.raises(TemporalSplitLeakageError, match="Forbidden"):
        run_phase6_batch2_modeling(
            dataclasses.replace(batch1, feature_names=(*IMPLEMENTED_FEATURE_NAMES, "customer_id"))
        )


def test_missing_values_unseen_countries_and_explanations() -> None:
    """Verify NaN handling, unseen country resilience, and both explanation branches."""
    batch1 = _build_batch1_fixture()
    res_lr = run_phase6_batch2_modeling(
        batch1,
        n_bootstrap=40,
        min_tree_improvement=0.50,
        created_at_utc="2026-11-29T00:00:00Z",
    )
    assert res_lr.metadata.selected_model_name == "logreg_l2"
    assert len(res_lr.metadata.global_feature_effects) == len(IMPLEMENTED_FEATURE_NAMES)
    lr_cal_reason = str(res_lr.metadata.calibration_info["reason"]).lower()
    assert "logistic regression" in lr_cal_reason
    assert "additive log-odds" in lr_cal_reason
    assert "histgradientboosting" not in lr_cal_reason
    # Single-order Australia customer (4001) enters at T3/T4 with NULL gap_std_days & unseen country
    aust_preds = [p for p in res_lr.predictions if p.customer_id == 4001]
    assert len(aust_preds) >= 1
    for p in aust_preds:
        assert 0.0 <= p.predicted_inactivity_prob <= 1.0
        assert p.explanation_method == "exact_additive_log_odds"
        assert "does not establish causal" in p.causal_disclaimer.lower()
        assert "non-causal" in p.explanation_summary.lower()
        assert "permanent churn" in p.causal_disclaimer.lower()

    # Exercise HistGBDT selection path cleanly
    res_tree = run_phase6_batch2_modeling(
        batch1,
        n_bootstrap=30,
        min_tree_improvement=-1.0,
        created_at_utc="2026-11-29T00:00:00Z",
    )
    assert res_tree.metadata.selected_model_name == "hist_gbdt"
    tree_cal_reason = str(res_tree.metadata.calibration_info["reason"]).lower()
    assert "histgradientboostingclassifier" in tree_cal_reason
    assert "logistic regression" not in tree_cal_reason
    assert "additive log-odds" not in tree_cal_reason
    assert any("local_reference_sensitivity" in p.explanation_method for p in res_tree.predictions)


def test_cluster_bootstrap_preserves_clusters_and_reproducibility() -> None:
    """Cluster resampling keeps multi-row customer clusters intact and runs identically."""
    cids = np.array([10, 10, 10, 20, 20, 30], dtype=np.int64)
    resamples = build_cluster_resamples(cids, n_bootstrap=25, seed=1234)
    assert len(resamples) == 25
    for idx in resamples:
        sampled_cids = cids[idx]
        # Cluster 10 count must be an exact multiple of 3; cluster 20 count an exact multiple of 2
        assert int(np.sum(sampled_cids == 10)) % 3 == 0
        assert int(np.sum(sampled_cids == 20)) % 2 == 0

    batch1 = _build_batch1_fixture()
    r1 = run_phase6_batch2_modeling(batch1, n_bootstrap=50, created_at_utc="2026-11-29T00:00:00Z")
    r2 = run_phase6_batch2_modeling(batch1, n_bootstrap=50, created_at_utc="2026-11-29T00:00:00Z")
    assert r1 == r2


def test_subgroups_metrics_metadata_and_output_files(tmp_path: Path) -> None:
    """Verify subgroup partitions, confusion invariants, metadata fields & written artifacts."""
    batch1 = _build_batch1_fixture()
    out_dir = tmp_path / "phase6_out"
    res = run_phase6_batch2_modeling(
        batch1,
        n_bootstrap=40,
        output_dir=out_dir,
        write_artifacts=True,
        created_at_utc="2026-11-29T00:00:00Z",
    )
    assert res.metadata_path == out_dir / "model_metadata.json"
    assert res.predictions_path == out_dir / "customer_predictions.csv"
    assert res.metadata_path.exists()
    assert res.predictions_path.exists()

    meta_json = json.loads(res.metadata_path.read_text(encoding="utf-8"))
    for key in (
        "model_id",
        "training_snapshots",
        "validation_snapshots",
        "holdout_snapshots",
        "feature_names",
        "model_params",
        "random_seed",
        "calibration_info",
        "operating_threshold",
        "library_versions",
        "paired_differences_holdout",
    ):
        assert key in meta_json

    champ = res.metadata.candidates[res.metadata.selected_model_name]
    for sub_eval in (champ.validation_metrics, champ.holdout_metrics):
        ov = sub_eval.overall
        assert ov.tp + ov.fp + ov.tn + ov.fn == ov.n_rows
        assert sub_eval.eq1_prior_order is not None
        assert sub_eval.ge2_prior_orders is not None
        assert sub_eval.eq1_prior_order.n_rows + sub_eval.ge2_prior_orders.n_rows == ov.n_rows

    with res.predictions_path.open("r", encoding="utf-8") as handle:
        csv_rows = list(csv.DictReader(handle))
    assert len(csv_rows) == len(res.predictions)
    assert {"validation", "holdout_test"} <= {r["split_role"] for r in csv_rows}


def test_empty_and_degenerate_inputs_fail_closed() -> None:
    """Empty splits, single-class training targets, and <3 snapshots raise EmptySplitError."""
    batch1 = _build_batch1_fixture()

    # Empty rows
    with pytest.raises(EmptySplitError, match="zero"):
        run_phase6_batch2_modeling(dataclasses.replace(batch1, rows=()))

    # Fewer than 3 snapshots
    short_plan = dataclasses.replace(
        batch1.evaluation_plan, snapshots=batch1.evaluation_plan.snapshots[:2]
    )
    with pytest.raises(EmptySplitError, match="3"):
        run_phase6_batch2_modeling(dataclasses.replace(batch1, evaluation_plan=short_plan))

    # Degenerate single-class training target
    all_one_train = tuple(
        dataclasses.replace(r, target_inactive_90d=1) if r.split_role == "train" else r
        for r in batch1.rows
    )
    with pytest.raises(EmptySplitError, match="both active"):
        run_phase6_batch2_modeling(dataclasses.replace(batch1, rows=all_one_train))


def test_cli_pipeline_and_read_only_db_preservation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """File-backed pipeline & CLI preserve source DuckDB tables bit-for-bit."""
    db_path = tmp_path / "phase6_b2.duckdb"
    rows = _build_synthetic_multiyear_rows()
    with duckdb_connection(db_path) as conn:
        _seed_staging(conn, rows)
        run_cleaning_dispositions_on_connection(conn)
        run_outlier_and_offset_audit_on_connection(conn)
        refresh_core_warehouse_on_connection(conn)
        q_fact = qualify_table(conn, FACT_INVOICE_LINES_TABLE)
        before_fp = conn.execute(
            f"SELECT COUNT(*), COALESCE(BIT_XOR(HASH(src)), 0) FROM {q_fact} AS src"
        ).fetchone()

    res = run_phase6_batch2_pipeline(duckdb_path=db_path, n_bootstrap=30)
    assert len(res.predictions) > 0

    monkeypatch.setattr(
        "backend.pipeline.features.get_settings",
        lambda: SimpleNamespace(duckdb_path=db_path, resolved_duckdb_path=db_path),
    )
    monkeypatch.setattr(
        "backend.pipeline.modeling.get_settings",
        lambda: SimpleNamespace(duckdb_path=db_path, resolved_duckdb_path=db_path),
    )
    out_dir = tmp_path / "cli_out"
    rc = main(["--write-outputs", "--output-dir", str(out_dir), "--bootstrap-iters", "25"])
    assert rc == 0
    stdout = capsys.readouterr().out
    assert "[modeling] selected=" in stdout
    assert (out_dir / "model_metadata.json").exists()
    assert (out_dir / "customer_predictions.csv").exists()

    with duckdb_connection(db_path, read_only=True) as conn:
        q_fact = qualify_table(conn, FACT_INVOICE_LINES_TABLE)
        after_fp = conn.execute(
            f"SELECT COUNT(*), COALESCE(BIT_XOR(HASH(src)), 0) FROM {q_fact} AS src"
        ).fetchone()
    assert before_fp == after_fp
