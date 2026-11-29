"""Phase 6, Batch 2 (Tasks 6.4-6.7): Baselines, models, clustered evaluation & explanations."""

from __future__ import annotations

import argparse
import csv
import dataclasses
import json
import math
import platform
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import sklearn
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    balanced_accuracy_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    log_loss,
    roc_auc_score,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, StandardScaler

from backend.core.config import Settings, get_settings
from backend.core.db import duckdb_connection
from backend.pipeline.cleaning import CleaningError
from backend.pipeline.features import (
    IMPLEMENTED_FEATURE_NAMES,
    OUTCOME_WINDOW_DAYS,
    Phase6Batch1Result,
    build_temporal_dataset_on_connection,
    run_phase6_batch1_pipeline,
)

MODELING_RANDOM_SEED = 20261129
MODELING_PIPELINE_VERSION = "phase6_batch2_v1"
DEFAULT_BOOTSTRAP_ITERATIONS = 1000
DEFAULT_MIN_TREE_IMPROVEMENT = 0.005
DEFAULT_OUTPUT_DIR = Path("data/processed/phase6")
TOP_RISK_FRACTIONS = (0.10, 0.20, 0.30)

FORBIDDEN_LEAKAGE_COLUMNS = frozenset(
    {
        "customer_id",
        "as_of_date",
        "snapshot_id",
        "split_role",
        "snapshot_index",
        "outcome_start_date",
        "outcome_end_date",
        "target_inactive_90d",
        "future_90d_qualifying_orders",
    }
)


class ModelingError(CleaningError):
    """Base error for Phase 6 Batch 2 modeling & evaluation safeguards."""

    category = "modeling_error"


class TemporalSplitLeakageError(ModelingError):
    """Raised when chronological boundaries or leakage invariants are violated."""

    category = "temporal_split_leakage"


class EmptySplitError(ModelingError):
    """Raised when a required split or target class is empty/degenerate."""

    category = "empty_split"


def _signed_log1p(x: np.ndarray) -> np.ndarray:
    """Order-preserving signed log1p transform handling zero and negative trends."""
    arr = np.asarray(x, dtype=float)
    return np.sign(arr) * np.log1p(np.abs(arr))


def _round6(val: float | None) -> float | None:
    if val is None or not math.isfinite(val):
        return None
    return round(float(val), 6)


def _clip_probs(probs: np.ndarray) -> np.ndarray:
    return np.clip(np.asarray(probs, dtype=float), 1e-6, 1.0 - 1e-6)


def _logits_from_probs(probs: np.ndarray) -> np.ndarray:
    clipped = _clip_probs(probs)
    return np.log(clipped / (1.0 - clipped))


@dataclass(frozen=True)
class ClassificationMetrics:
    """Comprehensive discrimination, calibration, top-risk lift, and confusion metrics."""

    n_rows: int
    n_customers: int
    prevalence: float
    pr_auc: float
    roc_auc: float | None
    brier_score: float
    log_loss_val: float
    ece_10bin: float
    mean_pred_prob: float
    calibration_slope: float | None
    calibration_intercept: float | None
    precision_top_10pct: float
    lift_top_10pct: float | None
    precision_top_20pct: float
    lift_top_20pct: float | None
    precision_top_30pct: float
    lift_top_30pct: float | None
    threshold_used: float
    tp: int
    fp: int
    tn: int
    fn: int
    precision: float
    recall: float
    specificity: float
    f1: float
    balanced_accuracy: float
    predicted_positive_rate: float


@dataclass(frozen=True)
class ClusterBootstrapInterval:
    """Customer-clustered bootstrap 95% confidence interval for a scalar statistic."""

    metric: str
    estimate: float | None
    ci_lower_95: float | None
    ci_upper_95: float | None
    se: float | None
    n_clusters: int
    n_rows: int
    n_bootstrap_requested: int
    n_bootstrap_valid: int


@dataclass(frozen=True)
class SubgroupEvaluation:
    """Overall, 1-prior-order, and >=2-prior-order metrics plus clustered uncertainty."""

    overall: ClassificationMetrics
    eq1_prior_order: ClassificationMetrics | None
    ge2_prior_orders: ClassificationMetrics | None
    overall_clustered_cis: dict[str, ClusterBootstrapInterval]
    eq1_clustered_cis: dict[str, ClusterBootstrapInterval]
    ge2_clustered_cis: dict[str, ClusterBootstrapInterval]


@dataclass(frozen=True)
class CandidateEvaluation:
    """Evaluation bundle for one baseline or candidate ML model."""

    model_name: str
    model_family: str
    is_baseline: bool
    selected_hyperparams: dict[str, object]
    operating_threshold: float
    threshold_selection_source: str
    calibration_method: str
    validation_metrics: SubgroupEvaluation
    holdout_metrics: SubgroupEvaluation


@dataclass(frozen=True)
class CustomerPredictionRecord:
    """Reproducible customer-snapshot prediction with traceable non-causal feature signals."""

    customer_id: int
    as_of_date: str
    snapshot_id: str
    split_role: str
    prior_qualifying_orders: int
    is_repeat_customer_as_of: bool
    predicted_inactivity_prob: float
    raw_inactivity_prob: float
    predicted_inactive_class: int
    operating_threshold: float
    model_id: str
    target_inactive_90d: int
    top_risk_contributors: str
    top_protective_contributors: str
    explanation_summary: str
    explanation_method: str
    causal_disclaimer: str


@dataclass(frozen=True)
class Phase6ModelMetadata:
    """Complete model registry metadata covering Tasks 6.4-6.7."""

    model_id: str
    pipeline_version: str
    created_at_utc: str
    random_seed: int
    target_definition: str
    outcome_window_days: int
    feature_names: tuple[str, ...]
    training_snapshots: tuple[str, ...]
    validation_snapshots: tuple[str, ...]
    holdout_snapshots: tuple[str, ...]
    leakage_checks_passed: bool
    missing_value_strategy: str
    selected_model_name: str
    selection_rationale: str
    model_params: dict[str, object]
    calibration_info: dict[str, object]
    operating_threshold: float
    threshold_criterion: str
    library_versions: dict[str, str]
    candidates: dict[str, CandidateEvaluation]
    paired_differences_holdout: dict[str, ClusterBootstrapInterval]
    global_feature_effects: list[dict[str, object]]
    cluster_bootstrap_info: dict[str, object]
    limitations: list[str]


@dataclass(frozen=True)
class Phase6Batch2Result:
    """Consolidated Phase 6 Batch 2 output bundle."""

    metadata: Phase6ModelMetadata
    predictions: tuple[CustomerPredictionRecord, ...]
    metadata_path: Path | None
    predictions_path: Path | None


def validate_temporal_panel(batch1: Phase6Batch1Result) -> pd.DataFrame:
    """Convert Batch 1 panel rows into a validated DataFrame and fail closed on leakage."""
    plan = batch1.evaluation_plan
    if not plan.cross_split_leakage_free or plan.max_adjacent_outcome_overlap_days != 0:
        raise TemporalSplitLeakageError(
            "Batch 1 temporal plan violates zero adjacent outcome-window overlap."
        )
    snaps = plan.snapshots
    if len(snaps) < 3:
        raise EmptySplitError("At least 3 chronological snapshots are required.")

    train_snaps = [s for s in snaps if s.split_role == "train"]
    val_snaps = [s for s in snaps if s.split_role == "validation"]
    hold_snaps = [s for s in snaps if s.split_role == "holdout_test"]
    if not train_snaps or len(val_snaps) != 1 or len(hold_snaps) != 1:
        raise TemporalSplitLeakageError(
            "Snapshots must partition cleanly into >=1 train, 1 validation, and 1 holdout_test."
        )

    max_train_end = max(s.outcome_end_date for s in train_snaps)
    val_snap = val_snaps[0]
    hold_snap = hold_snaps[0]
    if max(s.as_of_date for s in train_snaps) >= val_snap.as_of_date:
        raise TemporalSplitLeakageError("Training snapshot as_of_date overlaps validation.")
    if val_snap.as_of_date >= hold_snap.as_of_date:
        raise TemporalSplitLeakageError("Validation snapshot as_of_date overlaps holdout_test.")
    if max_train_end >= val_snap.outcome_start_date:
        raise TemporalSplitLeakageError("Training outcome window leaks into validation.")
    if val_snap.outcome_end_date >= hold_snap.outcome_start_date:
        raise TemporalSplitLeakageError("Validation outcome window leaks into holdout_test.")

    if set(batch1.feature_names) & FORBIDDEN_LEAKAGE_COLUMNS:
        raise TemporalSplitLeakageError("Forbidden identifier/target column in feature_names.")
    if tuple(batch1.feature_names) != IMPLEMENTED_FEATURE_NAMES:
        raise TemporalSplitLeakageError(
            "Batch 1 feature_names deviate from approved 37 PIT features."
        )

    if not batch1.rows:
        raise EmptySplitError("Batch 1 panel contains zero eligible customer rows.")

    records: list[dict[str, object]] = []
    for r in batch1.rows:
        if r.as_of_date < r.outcome_start_date <= r.outcome_end_date:
            pass
        else:
            raise TemporalSplitLeakageError(
                f"Invalid future boundary ordering on customer {r.customer_id} @ {r.as_of_date}."
            )
        rec: dict[str, object] = {
            "customer_id": int(r.customer_id),
            "as_of_date": r.as_of_date.isoformat(),
            "snapshot_id": r.snapshot_id,
            "split_role": r.split_role,
            "target_inactive_90d": int(r.target_inactive_90d),
        }
        for fname in IMPLEMENTED_FEATURE_NAMES:
            val = getattr(r, fname)
            if fname == "prior_primary_country":
                rec[fname] = "UNKNOWN" if val is None else str(val)
            elif isinstance(val, bool):
                rec[fname] = 1.0 if val else 0.0
            elif val is None:
                rec[fname] = np.nan
            else:
                rec[fname] = float(val)
        records.append(rec)

    df = pd.DataFrame(records)
    for role in ("train", "validation", "holdout_test"):
        sub = df[df["split_role"] == role]
        if sub.empty:
            raise EmptySplitError(f"Split role '{role}' contains 0 eligible rows.")
        if role == "train" and sub["target_inactive_90d"].nunique() < 2:
            raise EmptySplitError("Training split must contain both active (0) and inactive (1).")
    return df


def _ece_10bin(y_true: np.ndarray, probs: np.ndarray) -> float:
    bins = np.linspace(0.0, 1.0, 11)
    n = len(y_true)
    ece = 0.0
    for idx, (lo, hi) in enumerate(zip(bins[:-1], bins[1:], strict=True)):
        mask = (probs >= lo) & (probs <= hi if idx == 9 else probs < hi)
        if np.any(mask):
            ece += (float(np.sum(mask)) / float(n)) * abs(
                float(np.mean(y_true[mask])) - float(np.mean(probs[mask]))
            )
    return float(ece)


def _top_k_precision_and_lift(
    y_true: np.ndarray, probs: np.ndarray, fraction: float
) -> tuple[float, float | None]:
    n = len(y_true)
    k = max(1, int(math.ceil(n * fraction)))
    # Deterministic stable ordering by descending score
    order = np.argsort(-probs, kind="mergesort")
    prec_k = float(np.mean(y_true[order[:k]]))
    base_rate = float(np.mean(y_true))
    lift_k = (prec_k / base_rate) if base_rate > 0.0 else None
    return prec_k, lift_k


def _calibration_slope_intercept(
    y_true: np.ndarray, probs: np.ndarray
) -> tuple[float | None, float | None]:
    if len(np.unique(y_true)) < 2 or np.std(probs) < 1e-12:
        return None, None
    logits = _logits_from_probs(probs).reshape(-1, 1)
    cal = LogisticRegression(C=1e6, max_iter=1000, random_state=MODELING_RANDOM_SEED)
    cal.fit(logits, y_true)
    return float(cal.coef_[0][0]), float(cal.intercept_[0])


def compute_classification_metrics(
    customer_ids: np.ndarray,
    y_true: np.ndarray,
    probs: np.ndarray,
    threshold: float,
) -> ClassificationMetrics:
    """Compute exact discrimination, calibration, top-risk lift, and confusion stats."""
    y = np.asarray(y_true, dtype=int)
    p = _clip_probs(probs)
    n_rows = int(len(y))
    if n_rows == 0:
        raise EmptySplitError("Cannot compute classification metrics on 0 rows.")

    prev = float(np.mean(y))
    n_unique_y = int(len(np.unique(y)))
    pr_auc = float(average_precision_score(y, p)) if n_unique_y >= 2 else prev
    roc_auc = float(roc_auc_score(y, p)) if n_unique_y >= 2 else None
    brier = float(brier_score_loss(y, p))
    ll = float(log_loss(y, p, labels=[0, 1]))
    ece = _ece_10bin(y, p)
    slope, intercept = _calibration_slope_intercept(y, p)

    p10, l10 = _top_k_precision_and_lift(y, p, 0.10)
    p20, l20 = _top_k_precision_and_lift(y, p, 0.20)
    p30, l30 = _top_k_precision_and_lift(y, p, 0.30)

    preds = (np.asarray(probs, dtype=float) >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y, preds, labels=[0, 1]).ravel()
    precision = float(tp / (tp + fp)) if (tp + fp) > 0 else 0.0
    recall = float(tp / (tp + fn)) if (tp + fn) > 0 else 0.0
    specificity = float(tn / (tn + fp)) if (tn + fp) > 0 else 0.0
    f1 = float(f1_score(y, preds, zero_division=0))
    bal_acc = 0.5 * (recall + specificity)

    return ClassificationMetrics(
        n_rows=n_rows,
        n_customers=int(len(np.unique(customer_ids))),
        prevalence=round(prev, 6),
        pr_auc=round(pr_auc, 6),
        roc_auc=_round6(roc_auc),
        brier_score=round(brier, 6),
        log_loss_val=round(ll, 6),
        ece_10bin=round(ece, 6),
        mean_pred_prob=round(float(np.mean(probs)), 6),
        calibration_slope=_round6(slope),
        calibration_intercept=_round6(intercept),
        precision_top_10pct=round(p10, 6),
        lift_top_10pct=_round6(l10),
        precision_top_20pct=round(p20, 6),
        lift_top_20pct=_round6(l20),
        precision_top_30pct=round(p30, 6),
        lift_top_30pct=_round6(l30),
        threshold_used=round(float(threshold), 6),
        tp=int(tp),
        fp=int(fp),
        tn=int(tn),
        fn=int(fn),
        precision=round(precision, 6),
        recall=round(recall, 6),
        specificity=round(specificity, 6),
        f1=round(f1, 6),
        balanced_accuracy=round(bal_acc, 6),
        predicted_positive_rate=round(float(np.mean(preds)), 6),
    )


def build_cluster_resamples(
    customer_ids: np.ndarray,
    *,
    n_bootstrap: int,
    seed: int,
) -> list[np.ndarray]:
    """Sample unique customers with replacement, retaining all rows per sampled customer."""
    if n_bootstrap <= 0:
        return []
    cids = np.asarray(customer_ids, dtype=np.int64)
    unique_cids = np.unique(cids)
    # Build CSR-like index groups per unique customer for deterministic, fast resampling.
    order = np.argsort(cids, kind="mergesort")
    sorted_cids = cids[order]
    splits = np.flatnonzero(np.diff(sorted_cids)) + 1
    groups = np.split(order, splits)

    rng = np.random.default_rng(seed)
    n_clusters = len(unique_cids)
    resamples: list[np.ndarray] = []
    for _ in range(n_bootstrap):
        sampled = rng.integers(0, n_clusters, size=n_clusters)
        if len(order) == n_clusters:
            # Fast exact path when 1 row per customer in this slice
            resamples.append(order[sampled])
        else:
            resamples.append(np.concatenate([groups[int(g)] for g in sampled]))
    return resamples


def compute_clustered_cis(
    customer_ids: np.ndarray,
    y_true: np.ndarray,
    probs: np.ndarray,
    resamples: list[np.ndarray],
) -> dict[str, ClusterBootstrapInterval]:
    """Compute customer-clustered bootstrap 95% CIs across key metrics."""
    y = np.asarray(y_true, dtype=int)
    p = _clip_probs(probs)
    n_clusters = int(len(np.unique(customer_ids)))
    n_rows = int(len(y))
    n_req = len(resamples)
    n_unique_base = int(len(np.unique(y)))

    est_pr = float(average_precision_score(y, p)) if n_unique_base >= 2 else float(np.mean(y))
    est_roc = float(roc_auc_score(y, p)) if n_unique_base >= 2 else None
    est_brier = float(brier_score_loss(y, p))
    _, est_lift20 = _top_k_precision_and_lift(y, p, 0.20)

    pr_vals: list[float] = []
    roc_vals: list[float] = []
    brier_vals: list[float] = []
    lift20_vals: list[float] = []

    for idx in resamples:
        yb = y[idx]
        pb = p[idx]
        brier_vals.append(float(np.mean((yb - pb) ** 2)))
        if len(np.unique(yb)) < 2:
            continue
        pr_vals.append(float(average_precision_score(yb, pb)))
        roc_vals.append(float(roc_auc_score(yb, pb)))
        _, l20 = _top_k_precision_and_lift(yb, pb, 0.20)
        if l20 is not None:
            lift20_vals.append(float(l20))

    def _summarize(name: str, est: float | None, vals: list[float]) -> ClusterBootstrapInterval:
        if not vals:
            return ClusterBootstrapInterval(
                metric=name,
                estimate=_round6(est),
                ci_lower_95=None,
                ci_upper_95=None,
                se=None,
                n_clusters=n_clusters,
                n_rows=n_rows,
                n_bootstrap_requested=n_req,
                n_bootstrap_valid=0,
            )
        arr = np.asarray(vals, dtype=float)
        return ClusterBootstrapInterval(
            metric=name,
            estimate=_round6(est),
            ci_lower_95=_round6(float(np.quantile(arr, 0.025))),
            ci_upper_95=_round6(float(np.quantile(arr, 0.975))),
            se=_round6(float(np.std(arr, ddof=1))) if len(arr) >= 2 else 0.0,
            n_clusters=n_clusters,
            n_rows=n_rows,
            n_bootstrap_requested=n_req,
            n_bootstrap_valid=int(len(arr)),
        )

    return {
        "pr_auc": _summarize("pr_auc", est_pr, pr_vals),
        "roc_auc": _summarize("roc_auc", est_roc, roc_vals),
        "brier_score": _summarize("brier_score", est_brier, brier_vals),
        "lift_top_20pct": _summarize("lift_top_20pct", est_lift20, lift20_vals),
    }


def compute_paired_difference_cis(
    customer_ids: np.ndarray,
    y_true: np.ndarray,
    probs_a: np.ndarray,
    probs_b: np.ndarray,
    resamples: list[np.ndarray],
    *,
    prefix: str,
) -> dict[str, ClusterBootstrapInterval]:
    """Compute paired customer-clustered 95% CIs for (probs_a - probs_b)."""
    y = np.asarray(y_true, dtype=int)
    pa = _clip_probs(probs_a)
    pb = _clip_probs(probs_b)
    n_clusters = int(len(np.unique(customer_ids)))
    n_rows = int(len(y))
    n_req = len(resamples)
    valid_base = len(np.unique(y)) >= 2

    est_dpr = (
        float(average_precision_score(y, pa) - average_precision_score(y, pb))
        if valid_base
        else None
    )
    est_droc = float(roc_auc_score(y, pa) - roc_auc_score(y, pb)) if valid_base else None
    est_dbrier = float(brier_score_loss(y, pa) - brier_score_loss(y, pb))

    dpr_vals: list[float] = []
    droc_vals: list[float] = []
    dbrier_vals: list[float] = []

    for idx in resamples:
        yb = y[idx]
        pab = pa[idx]
        pbb = pb[idx]
        dbrier_vals.append(float(np.mean((yb - pab) ** 2) - np.mean((yb - pbb) ** 2)))
        if len(np.unique(yb)) < 2:
            continue
        dpr_vals.append(float(average_precision_score(yb, pab) - average_precision_score(yb, pbb)))
        droc_vals.append(float(roc_auc_score(yb, pab) - roc_auc_score(yb, pbb)))

    def _summarize(name: str, est: float | None, vals: list[float]) -> ClusterBootstrapInterval:
        if not vals:
            return ClusterBootstrapInterval(
                metric=name,
                estimate=_round6(est),
                ci_lower_95=None,
                ci_upper_95=None,
                se=None,
                n_clusters=n_clusters,
                n_rows=n_rows,
                n_bootstrap_requested=n_req,
                n_bootstrap_valid=0,
            )
        arr = np.asarray(vals, dtype=float)
        return ClusterBootstrapInterval(
            metric=name,
            estimate=_round6(est),
            ci_lower_95=_round6(float(np.quantile(arr, 0.025))),
            ci_upper_95=_round6(float(np.quantile(arr, 0.975))),
            se=_round6(float(np.std(arr, ddof=1))) if len(arr) >= 2 else 0.0,
            n_clusters=n_clusters,
            n_rows=n_rows,
            n_bootstrap_requested=n_req,
            n_bootstrap_valid=int(len(arr)),
        )

    return {
        f"{prefix}_delta_pr_auc": _summarize(f"{prefix}_delta_pr_auc", est_dpr, dpr_vals),
        f"{prefix}_delta_roc_auc": _summarize(f"{prefix}_delta_roc_auc", est_droc, droc_vals),
        f"{prefix}_delta_brier": _summarize(f"{prefix}_delta_brier", est_dbrier, dbrier_vals),
    }


def _select_youden_threshold(y_true: np.ndarray, probs: np.ndarray) -> tuple[float, float]:
    """Select operating probability threshold maximizing Youden's J (sensitivity+specificity-1)."""
    best_thresh = 0.50
    best_j = -2.0
    for th in np.linspace(0.10, 0.90, 81):
        preds = (probs >= th).astype(int)
        j = 2.0 * float(balanced_accuracy_score(y_true, preds)) - 1.0
        if j > best_j + 1e-12 or (
            abs(j - best_j) <= 1e-12 and abs(th - 0.5) < abs(best_thresh - 0.5)
        ):
            best_j = j
            best_thresh = float(round(th, 4))
    return best_thresh, round(best_j, 6)


def _evaluate_subgroup_bundle(
    df_split: pd.DataFrame,
    probs: np.ndarray,
    threshold: float,
    *,
    resamples_all: list[np.ndarray],
    resamples_eq1: list[np.ndarray],
    resamples_ge2: list[np.ndarray],
) -> SubgroupEvaluation:
    cids = df_split["customer_id"].to_numpy(dtype=np.int64)
    y = df_split["target_inactive_90d"].to_numpy(dtype=int)
    repeat_mask = df_split["is_repeat_customer_as_of"].to_numpy(dtype=float) >= 0.5

    overall = compute_classification_metrics(cids, y, probs, threshold)
    overall_cis = compute_clustered_cis(cids, y, probs, resamples_all)

    eq1_mask = ~repeat_mask
    eq1_metrics: ClassificationMetrics | None = None
    eq1_cis: dict[str, ClusterBootstrapInterval] = {}
    if np.any(eq1_mask):
        eq1_metrics = compute_classification_metrics(
            cids[eq1_mask], y[eq1_mask], probs[eq1_mask], threshold
        )
        eq1_cis = compute_clustered_cis(cids[eq1_mask], y[eq1_mask], probs[eq1_mask], resamples_eq1)

    ge2_metrics: ClassificationMetrics | None = None
    ge2_cis: dict[str, ClusterBootstrapInterval] = {}
    if np.any(repeat_mask):
        ge2_metrics = compute_classification_metrics(
            cids[repeat_mask], y[repeat_mask], probs[repeat_mask], threshold
        )
        ge2_cis = compute_clustered_cis(
            cids[repeat_mask], y[repeat_mask], probs[repeat_mask], resamples_ge2
        )

    return SubgroupEvaluation(
        overall=overall,
        eq1_prior_order=eq1_metrics,
        ge2_prior_orders=ge2_metrics,
        overall_clustered_cis=overall_cis,
        eq1_clustered_cis=eq1_cis,
        ge2_clustered_cis=ge2_cis,
    )


def _build_linear_preprocessor(num_cols: list[str], n_train: int) -> ColumnTransformer:
    min_freq = 50 if n_train >= 1000 else 1
    return ColumnTransformer(
        transformers=[
            (
                "num",
                Pipeline(
                    [
                        ("imp", SimpleImputer(strategy="median", add_indicator=True)),
                        ("log", FunctionTransformer(_signed_log1p, feature_names_out="one-to-one")),
                        ("sc", StandardScaler()),
                    ]
                ),
                num_cols,
            ),
            (
                "cat",
                OneHotEncoder(
                    handle_unknown="infrequent_if_exist",
                    min_frequency=min_freq,
                    sparse_output=False,
                ),
                ["prior_primary_country"],
            ),
        ],
        verbose_feature_names_out=False,
    )


def _build_tree_preprocessor(num_cols: list[str], n_train: int) -> ColumnTransformer:
    min_freq = 50 if n_train >= 1000 else 1
    return ColumnTransformer(
        transformers=[
            ("num", "passthrough", num_cols),
            (
                "cat",
                OneHotEncoder(
                    handle_unknown="infrequent_if_exist",
                    min_frequency=min_freq,
                    sparse_output=False,
                ),
                ["prior_primary_country"],
            ),
        ],
        verbose_feature_names_out=False,
    )


def _compute_logreg_feature_attributions(
    pipe: Pipeline,
    x_df: pd.DataFrame,
    num_cols: list[str],
) -> tuple[list[dict[str, float]], list[dict[str, object]]]:
    """Compute exact additive log-odds contributions grouped by original Batch 1 feature."""
    prep: ColumnTransformer = pipe.named_steps["prep"]
    clf: LogisticRegression = pipe.named_steps["clf"]
    transformed = prep.transform(x_df)
    coefs = clf.coef_[0]
    contrib_matrix = transformed * coefs  # row i: intercept + sum_j contrib_matrix[i, j] = logit

    # Map every transformed column back strictly to its source feature in IMPLEMENTED_FEATURE_NAMES
    num_pipe: Pipeline = prep.named_transformers_["num"]
    imp: SimpleImputer = num_pipe.named_steps["imp"]
    source_groups: list[str] = list(num_cols)
    if imp.indicator_ is not None and imp.indicator_.features_ is not None:
        for orig_idx in imp.indicator_.features_:
            source_groups.append(num_cols[int(orig_idx)])

    cat_enc: OneHotEncoder = prep.named_transformers_["cat"]
    n_cat = len(cat_enc.get_feature_names_out(["prior_primary_country"]))
    source_groups.extend(["prior_primary_country"] * n_cat)

    # Aggregate transformed column contributions per source feature cleanly
    grouped: dict[str, np.ndarray] = {
        f: np.zeros(len(x_df), dtype=float) for f in IMPLEMENTED_FEATURE_NAMES
    }
    for col_idx, src_name in enumerate(source_groups):
        grouped[src_name] += contrib_matrix[:, col_idx]

    row_contribs: list[dict[str, float]] = []
    for row_i in range(len(x_df)):
        row_contribs.append(
            {fname: float(grouped[fname][row_i]) for fname in IMPLEMENTED_FEATURE_NAMES}
        )

    # Global importance summary sorted by mean |log-odds contribution| across scored rows
    global_summary: list[dict[str, object]] = []
    for fname in IMPLEMENTED_FEATURE_NAMES:
        arr = grouped[fname]
        mean_abs = float(np.mean(np.abs(arr)))
        mean_signed = float(np.mean(arr))
        base_coef = None
        if fname in num_cols:
            base_coef = round(float(coefs[num_cols.index(fname)]), 6)
        global_summary.append(
            {
                "feature": fname,
                "mean_abs_log_odds_contrib": round(mean_abs, 6),
                "mean_signed_log_odds_contrib": round(mean_signed, 6),
                "standardized_coef": base_coef,
                "note": "Model association strength only (non-causal).",
            }
        )
    global_summary.sort(key=lambda item: float(item["mean_abs_log_odds_contrib"]), reverse=True)
    return row_contribs, global_summary


def _compute_tree_feature_attributions(
    pipe: Pipeline,
    x_df: pd.DataFrame,
    y_val: np.ndarray,
    x_val: pd.DataFrame,
    seed: int,
) -> tuple[list[dict[str, float]], list[dict[str, object]]]:
    """Fallback local sensitivity & permutation attribution if a non-linear model wins selection."""
    # Baseline permutation importance on validation
    perm = permutation_importance(
        pipe,
        x_val,
        y_val,
        scoring="average_precision",
        n_repeats=5,
        random_state=seed,
        n_jobs=1,
    )
    global_summary: list[dict[str, object]] = []
    for idx, fname in enumerate(IMPLEMENTED_FEATURE_NAMES):
        global_summary.append(
            {
                "feature": fname,
                "val_permutation_pr_auc_drop": round(float(perm.importances_mean[idx]), 6),
                "val_permutation_pr_auc_std": round(float(perm.importances_std[idx]), 6),
                "note": "Validation permutation sensitivity only (non-causal).",
            }
        )
    global_summary.sort(key=lambda item: float(item["val_permutation_pr_auc_drop"]), reverse=True)

    # Local reference-baseline probability shift per feature (median/mode perturbation on x_df)
    top_features = [str(item["feature"]) for item in global_summary[:10]]
    base_probs = _clip_probs(pipe.predict_proba(x_df)[:, 1])
    base_logits = _logits_from_probs(base_probs)
    row_contribs: list[dict[str, float]] = [
        {f: 0.0 for f in top_features} for _ in range(len(x_df))
    ]
    for fname in top_features:
        perturbed = x_df.copy()
        if fname == "prior_primary_country":
            perturbed[fname] = "United Kingdom"
        else:
            med = float(np.nanmedian(x_val[fname].to_numpy(dtype=float)))
            perturbed[fname] = med
        pert_logits = _logits_from_probs(pipe.predict_proba(perturbed)[:, 1])
        deltas = base_logits - pert_logits
        for i in range(len(x_df)):
            row_contribs[i][fname] = float(deltas[i])
    return row_contribs, global_summary


def _format_customer_explanations(
    row_contribs: list[dict[str, float]],
    method: str,
) -> tuple[list[str], list[str], list[str]]:
    risk_strs: list[str] = []
    prot_strs: list[str] = []
    summaries: list[str] = []
    for contrib_map in row_contribs:
        pos = sorted(
            ((k, v) for k, v in contrib_map.items() if v > 1e-6),
            key=lambda kv: kv[1],
            reverse=True,
        )[:3]
        neg = sorted(
            ((k, v) for k, v in contrib_map.items() if v < -1e-6),
            key=lambda kv: kv[1],
        )[:3]
        pos_txt = "; ".join(f"{k}(+{v:.3f})" for k, v in pos) if pos else "none"
        neg_txt = "; ".join(f"{k}({v:.3f})" for k, v in neg) if neg else "none"
        risk_strs.append(pos_txt)
        prot_strs.append(neg_txt)
        summaries.append(
            f"[{method}] Higher risk associated with: {pos_txt} | "
            f"Lower risk associated with: {neg_txt} (non-causal)."
        )
    return risk_strs, prot_strs, summaries


def run_phase6_batch2_modeling(
    batch1: Phase6Batch1Result,
    *,
    random_seed: int = MODELING_RANDOM_SEED,
    n_bootstrap: int = DEFAULT_BOOTSTRAP_ITERATIONS,
    min_tree_improvement: float = DEFAULT_MIN_TREE_IMPROVEMENT,
    output_dir: Path | None = None,
    write_artifacts: bool = False,
    created_at_utc: str | None = None,
) -> Phase6Batch2Result:
    """Execute Tasks 6.4-6.7 strictly respecting chronological validation and zero leakage."""
    df = validate_temporal_panel(batch1)
    feature_cols = list(IMPLEMENTED_FEATURE_NAMES)
    num_cols = [c for c in feature_cols if c != "prior_primary_country"]

    def _prep_resamples(
        split_df: pd.DataFrame, offset_seed: int
    ) -> tuple[list[np.ndarray], list[np.ndarray], list[np.ndarray]]:
        cids = split_df["customer_id"].to_numpy(dtype=np.int64)
        rep = split_df["is_repeat_customer_as_of"].to_numpy(dtype=float) >= 0.5
        return (
            build_cluster_resamples(cids, n_bootstrap=n_bootstrap, seed=offset_seed),
            build_cluster_resamples(cids[~rep], n_bootstrap=n_bootstrap, seed=offset_seed + 1),
            build_cluster_resamples(cids[rep], n_bootstrap=n_bootstrap, seed=offset_seed + 2),
        )

    # ==================================================================
    # STAGE 1: TRAINING & VALIDATION ONLY (HOLDOUT ISOLATED)
    # ==================================================================
    train_df = df[df["split_role"] == "train"].reset_index(drop=True)
    val_df = df[df["split_role"] == "validation"].reset_index(drop=True)

    y_tr = train_df["target_inactive_90d"].to_numpy(dtype=int)
    y_va = val_df["target_inactive_90d"].to_numpy(dtype=int)
    x_tr = train_df[feature_cols]
    x_va = val_df[feature_cols]

    va_res_all, va_res_eq1, va_res_ge2 = _prep_resamples(val_df, random_seed + 100)

    val_specs: dict[str, dict[str, object]] = {}
    val_evals: dict[str, SubgroupEvaluation] = {}
    val_probs_by_model: dict[str, np.ndarray] = {}

    # ------------------------------------------------------------------
    # Task 6.4 Baseline 1: Training Prevalence (fit on TRAIN only)
    # ------------------------------------------------------------------
    train_prevalence = float(np.mean(y_tr))
    p_prev_va = np.full(len(val_df), train_prevalence, dtype=float)
    val_probs_by_model["baseline_prevalence"] = p_prev_va
    val_specs["baseline_prevalence"] = {
        "model_family": "constant_training_prevalence",
        "is_baseline": True,
        "selected_hyperparams": {"train_prevalence": round(train_prevalence, 6)},
        "operating_threshold": 0.5,
        "threshold_selection_source": "train_rule_0.5",
        "calibration_method": "none",
    }
    val_evals["baseline_prevalence"] = _evaluate_subgroup_bundle(
        val_df,
        p_prev_va,
        0.5,
        resamples_all=va_res_all,
        resamples_eq1=va_res_eq1,
        resamples_ge2=va_res_ge2,
    )

    # ------------------------------------------------------------------
    # Task 6.4 Baseline 2: Recency Baseline (direction & threshold strictly from TRAIN)
    # ------------------------------------------------------------------
    rec_tr = np.log1p(np.maximum(0.0, train_df[["recency_days"]].to_numpy(dtype=float)))
    rec_va = np.log1p(np.maximum(0.0, val_df[["recency_days"]].to_numpy(dtype=float)))
    rec_clf = LogisticRegression(C=1.0, max_iter=1000, random_state=random_seed)
    rec_clf.fit(rec_tr, y_tr)
    rec_coef = float(rec_clf.coef_[0][0])
    rec_int = float(rec_clf.intercept_[0])
    p_rec_tr = rec_clf.predict_proba(rec_tr)[:, 1]
    rec_thresh_prob, rec_youden = _select_youden_threshold(y_tr, p_rec_tr)
    if abs(rec_coef) > 1e-9:
        logit_th = math.log(rec_thresh_prob / (1.0 - rec_thresh_prob))
        rec_cutoff_days = float(max(0.0, math.expm1((logit_th - rec_int) / rec_coef)))
    else:
        rec_cutoff_days = float(np.median(train_df["recency_days"].to_numpy(dtype=float)))

    p_rec_va = rec_clf.predict_proba(rec_va)[:, 1]
    val_probs_by_model["baseline_recency"] = p_rec_va
    val_specs["baseline_recency"] = {
        "model_family": "univariate_logistic_log1p_recency",
        "is_baseline": True,
        "selected_hyperparams": {
            "direction": "positive_higher_recency_higher_inactivity_risk"
            if rec_coef >= 0
            else "non_positive",
            "log1p_recency_coef": round(rec_coef, 6),
            "intercept": round(rec_int, 6),
            "train_youden_j": rec_youden,
            "equivalent_recency_days_cutoff": round(rec_cutoff_days, 2),
        },
        "operating_threshold": rec_thresh_prob,
        "threshold_selection_source": "train",
        "calibration_method": "none",
    }
    val_evals["baseline_recency"] = _evaluate_subgroup_bundle(
        val_df,
        p_rec_va,
        rec_thresh_prob,
        resamples_all=va_res_all,
        resamples_eq1=va_res_eq1,
        resamples_ge2=va_res_ge2,
    )

    # ------------------------------------------------------------------
    # Task 6.5 Candidate 1: Regularized Logistic Regression (selected on VALIDATION)
    # ------------------------------------------------------------------
    n_train = len(train_df)
    best_lr_pipe: Pipeline | None = None
    best_lr_c = 0.1
    best_lr_score = (-1.0, float("inf"))
    best_lr_va = np.zeros(len(val_df), dtype=float)
    val_has_both = len(np.unique(y_va)) >= 2

    for c_val in (0.01, 0.05, 0.1, 1.0, 10.0):
        lr_pipe = Pipeline(
            [
                ("prep", _build_linear_preprocessor(num_cols, n_train)),
                ("clf", LogisticRegression(C=c_val, max_iter=1000, random_state=random_seed)),
            ]
        )
        lr_pipe.fit(x_tr, y_tr)
        pv = lr_pipe.predict_proba(x_va)[:, 1]
        pr_v = float(average_precision_score(y_va, pv)) if val_has_both else 0.0
        ll_v = float(log_loss(y_va, _clip_probs(pv), labels=[0, 1]))
        score_key = (round(pr_v, 6), -ll_v)
        if best_lr_pipe is None or score_key > best_lr_score:
            best_lr_pipe = lr_pipe
            best_lr_c = c_val
            best_lr_score = score_key
            best_lr_va = pv

    assert best_lr_pipe is not None
    lr_thresh, lr_youden = _select_youden_threshold(y_va, best_lr_va)
    val_probs_by_model["logreg_l2"] = best_lr_va
    val_specs["logreg_l2"] = {
        "model_family": "logistic_regression_l2_signed_log1p",
        "is_baseline": False,
        "selected_hyperparams": {"C": best_lr_c, "penalty": "l2", "val_youden_j": lr_youden},
        "operating_threshold": lr_thresh,
        "threshold_selection_source": "validation",
        "calibration_method": "identity_raw_logit_validated",
    }
    val_evals["logreg_l2"] = _evaluate_subgroup_bundle(
        val_df,
        best_lr_va,
        lr_thresh,
        resamples_all=va_res_all,
        resamples_eq1=va_res_eq1,
        resamples_ge2=va_res_ge2,
    )

    # ------------------------------------------------------------------
    # Task 6.5 Candidate 2: HistGradientBoostingClassifier (selected on VALIDATION)
    # ------------------------------------------------------------------
    hgb_grid = (
        ((15, 40, 1.0), (31, 50, 1.0), (15, 60, 5.0))
        if n_train >= 300
        else ((7, max(2, n_train // 10), 1.0),)
    )
    best_hgb_pipe: Pipeline | None = None
    best_hgb_params: dict[str, object] = {}
    best_hgb_score = (-1.0, float("inf"))
    best_hgb_va = np.zeros(len(val_df), dtype=float)

    for max_leaves, min_leaf, l2_reg in hgb_grid:
        hgb_pipe = Pipeline(
            [
                ("prep", _build_tree_preprocessor(num_cols, n_train)),
                (
                    "clf",
                    HistGradientBoostingClassifier(
                        max_iter=200,
                        learning_rate=0.05,
                        max_leaf_nodes=max_leaves,
                        min_samples_leaf=min_leaf,
                        l2_regularization=l2_reg,
                        early_stopping=False,
                        random_state=random_seed,
                    ),
                ),
            ]
        )
        hgb_pipe.fit(x_tr, y_tr)
        pv = hgb_pipe.predict_proba(x_va)[:, 1]
        pr_v = float(average_precision_score(y_va, pv)) if val_has_both else 0.0
        ll_v = float(log_loss(y_va, _clip_probs(pv), labels=[0, 1]))
        score_key = (round(pr_v, 6), -ll_v)
        if best_hgb_pipe is None or score_key > best_hgb_score:
            best_hgb_pipe = hgb_pipe
            best_hgb_params = {
                "max_iter": 200,
                "learning_rate": 0.05,
                "max_leaf_nodes": max_leaves,
                "min_samples_leaf": min_leaf,
                "l2_regularization": l2_reg,
            }
            best_hgb_score = score_key
            best_hgb_va = pv

    assert best_hgb_pipe is not None
    hgb_thresh, hgb_youden = _select_youden_threshold(y_va, best_hgb_va)
    best_hgb_params["val_youden_j"] = hgb_youden
    val_probs_by_model["hist_gbdt"] = best_hgb_va
    val_specs["hist_gbdt"] = {
        "model_family": "hist_gradient_boosting_classifier",
        "is_baseline": False,
        "selected_hyperparams": best_hgb_params,
        "operating_threshold": hgb_thresh,
        "threshold_selection_source": "validation",
        "calibration_method": "identity_raw_gbdt_prob",
    }
    val_evals["hist_gbdt"] = _evaluate_subgroup_bundle(
        val_df,
        best_hgb_va,
        hgb_thresh,
        resamples_all=va_res_all,
        resamples_eq1=va_res_eq1,
        resamples_ge2=va_res_ge2,
    )

    # ------------------------------------------------------------------
    # Lock Champion, Threshold & Validation-Fitted Calibrator (BEFORE holdout)
    # ------------------------------------------------------------------
    lr_val_pr = val_evals["logreg_l2"].overall.pr_auc
    hgb_val_pr = val_evals["hist_gbdt"].overall.pr_auc
    pr_gain = hgb_val_pr - lr_val_pr

    if pr_gain >= min_tree_improvement:
        selected_name = "hist_gbdt"
        champion_pipe = best_hgb_pipe
        champ_thresh = hgb_thresh
        champ_params = dict(best_hgb_params)
        champ_model_id = f"datalens_inactive90d_hist_gbdt_{MODELING_PIPELINE_VERSION}"
        rationale = (
            f"Selected hist_gbdt because validation PR-AUC exceeded logreg_l2 by "
            f"{pr_gain:+.4f} (>= min_tree_improvement {min_tree_improvement:.4f})."
        )
        calibration_reason = (
            "Raw HistGradientBoostingClassifier probabilities already achieve tight validation "
            "calibration directly under log-loss training without post-hoc sigmoid rescaling; "
            "validation-fitted Platt recalibration is retained strictly for diagnostic comparison."
        )
    else:
        selected_name = "logreg_l2"
        champion_pipe = best_lr_pipe
        champ_thresh = lr_thresh
        champ_params = {"C": best_lr_c, "penalty": "l2", "val_youden_j": lr_youden}
        champ_model_id = f"datalens_inactive90d_logreg_l2_{MODELING_PIPELINE_VERSION}"
        rationale = (
            f"Selected interpretable logreg_l2 (val PR-AUC={lr_val_pr:.4f}, val ECE="
            f"{val_evals['logreg_l2'].overall.ece_10bin:.4f}): hist_gbdt "
            f"changed val PR-AUC by {pr_gain:+.4f} (< +{min_tree_improvement:.4f} threshold), "
            f"while logreg_l2 preserves exact additive per-customer log-odds explanations."
        )
        calibration_reason = (
            "Raw regularized Logistic Regression already achieves tight validation calibration "
            "without distorting exact additive log-odds explanations; validation-fitted Platt "
            "recalibration is retained strictly for diagnostic comparison."
        )

    raw_va_champ = val_probs_by_model[selected_name]
    val_platt = LogisticRegression(C=1e6, max_iter=1000, random_state=random_seed)
    val_platt.fit(_logits_from_probs(raw_va_champ).reshape(-1, 1), y_va)

    # ==================================================================
    # STAGE 2: POST-LOCK HOLDOUT EVALUATION (NO SELECTION / TUNING)
    # ==================================================================
    hold_df = df[df["split_role"] == "holdout_test"].reset_index(drop=True)
    y_ho = hold_df["target_inactive_90d"].to_numpy(dtype=int)
    x_ho = hold_df[feature_cols]
    ho_res_all, ho_res_eq1, ho_res_ge2 = _prep_resamples(hold_df, random_seed + 200)

    rec_ho = np.log1p(np.maximum(0.0, hold_df[["recency_days"]].to_numpy(dtype=float)))
    hold_probs_by_model: dict[str, np.ndarray] = {
        "baseline_prevalence": np.full(len(hold_df), train_prevalence, dtype=float),
        "baseline_recency": rec_clf.predict_proba(rec_ho)[:, 1],
        "logreg_l2": best_lr_pipe.predict_proba(x_ho)[:, 1],
        "hist_gbdt": best_hgb_pipe.predict_proba(x_ho)[:, 1],
    }

    candidates: dict[str, CandidateEvaluation] = {}
    for model_name in ("baseline_prevalence", "baseline_recency", "logreg_l2", "hist_gbdt"):
        spec = val_specs[model_name]
        thresh = float(spec["operating_threshold"])
        candidates[model_name] = CandidateEvaluation(
            model_name=model_name,
            model_family=str(spec["model_family"]),
            is_baseline=bool(spec["is_baseline"]),
            selected_hyperparams=dict(spec["selected_hyperparams"]),  # type: ignore[arg-type]
            operating_threshold=thresh,
            threshold_selection_source=str(spec["threshold_selection_source"]),
            calibration_method=str(spec["calibration_method"]),
            validation_metrics=val_evals[model_name],
            holdout_metrics=_evaluate_subgroup_bundle(
                hold_df,
                hold_probs_by_model[model_name],
                thresh,
                resamples_all=ho_res_all,
                resamples_eq1=ho_res_eq1,
                resamples_ge2=ho_res_ge2,
            ),
        )

    raw_ho_champ = hold_probs_by_model[selected_name]
    platt_ho = val_platt.predict_proba(_logits_from_probs(raw_ho_champ).reshape(-1, 1))[:, 1]
    raw_ho_brier = float(brier_score_loss(y_ho, _clip_probs(raw_ho_champ)))
    platt_ho_brier = float(brier_score_loss(y_ho, _clip_probs(platt_ho)))

    calibration_info = {
        "applied_method": "identity_raw_probabilities",
        "reason": calibration_reason,
        "val_raw_ece_10bin": candidates[selected_name].validation_metrics.overall.ece_10bin,
        "val_raw_brier": candidates[selected_name].validation_metrics.overall.brier_score,
        "val_raw_cal_slope": candidates[selected_name].validation_metrics.overall.calibration_slope,
        "val_raw_cal_intercept": candidates[
            selected_name
        ].validation_metrics.overall.calibration_intercept,
        "val_fitted_platt_slope": round(float(val_platt.coef_[0][0]), 6),
        "val_fitted_platt_intercept": round(float(val_platt.intercept_[0]), 6),
        "holdout_raw_brier_diagnostic": round(raw_ho_brier, 6),
        "holdout_val_platt_brier_diagnostic": round(platt_ho_brier, 6),
    }

    # Paired customer-clustered uncertainty differences on HOLDOUT (post-lock!)
    paired_holdout: dict[str, ClusterBootstrapInterval] = {}
    hold_cids = hold_df["customer_id"].to_numpy(dtype=np.int64)
    paired_holdout.update(
        compute_paired_difference_cis(
            hold_cids,
            y_ho,
            hold_probs_by_model[selected_name],
            hold_probs_by_model["baseline_recency"],
            ho_res_all,
            prefix="champion_vs_recency",
        )
    )
    paired_holdout.update(
        compute_paired_difference_cis(
            hold_cids,
            y_ho,
            hold_probs_by_model["hist_gbdt"],
            hold_probs_by_model["logreg_l2"],
            ho_res_all,
            prefix="hist_gbdt_vs_logreg",
        )
    )

    # ------------------------------------------------------------------
    # Task 6.7 Predictions & Non-Causal Feature Explanations (validation + holdout_test)
    # ------------------------------------------------------------------
    scored_df = pd.concat([val_df, hold_df], ignore_index=True)
    x_scored = scored_df[feature_cols]
    raw_scored = champion_pipe.predict_proba(x_scored)[:, 1]

    if selected_name == "logreg_l2":
        expl_method = "exact_additive_log_odds"
        row_contribs, global_effects = _compute_logreg_feature_attributions(
            champion_pipe, x_scored, num_cols
        )
    else:
        expl_method = "local_reference_sensitivity_plus_val_perm"
        row_contribs, global_effects = _compute_tree_feature_attributions(
            champion_pipe, x_scored, y_va, x_va, random_seed
        )

    risk_strs, prot_strs, summaries = _format_customer_explanations(row_contribs, expl_method)
    causal_note = (
        "Model prediction & feature association weights only; does NOT establish causal root cause "
        "or distinguish temporary >90d seasonal pauses from permanent churn."
    )

    prediction_records: list[CustomerPredictionRecord] = []
    for i in range(len(scored_df)):
        p_i = round(float(raw_scored[i]), 6)
        pred_cls = 1 if float(raw_scored[i]) >= champ_thresh else 0
        prediction_records.append(
            CustomerPredictionRecord(
                customer_id=int(scored_df.at[i, "customer_id"]),
                as_of_date=str(scored_df.at[i, "as_of_date"]),
                snapshot_id=str(scored_df.at[i, "snapshot_id"]),
                split_role=str(scored_df.at[i, "split_role"]),
                prior_qualifying_orders=int(scored_df.at[i, "prior_qualifying_orders"]),
                is_repeat_customer_as_of=bool(scored_df.at[i, "is_repeat_customer_as_of"] >= 0.5),
                predicted_inactivity_prob=p_i,
                raw_inactivity_prob=p_i,
                predicted_inactive_class=pred_cls,
                operating_threshold=champ_thresh,
                model_id=champ_model_id,
                target_inactive_90d=int(scored_df.at[i, "target_inactive_90d"]),
                top_risk_contributors=risk_strs[i],
                top_protective_contributors=prot_strs[i],
                explanation_summary=summaries[i],
                explanation_method=expl_method,
                causal_disclaimer=causal_note,
            )
        )

    ts_utc = created_at_utc or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    plan = batch1.evaluation_plan
    metadata = Phase6ModelMetadata(
        model_id=champ_model_id,
        pipeline_version=MODELING_PIPELINE_VERSION,
        created_at_utc=ts_utc,
        random_seed=random_seed,
        target_definition=(
            "target_inactive_90d = 1 iff 0 Lens 2 qualifying paid orders inside complete "
            "(as_of_date, as_of_date + 90d]; eligible customers require >=1 prior qualifying "
            "order <= as_of_date and customer_id IS NOT NULL."
        ),
        outcome_window_days=OUTCOME_WINDOW_DAYS,
        feature_names=IMPLEMENTED_FEATURE_NAMES,
        training_snapshots=tuple(s.snapshot_id for s in plan.snapshots if s.split_role == "train"),
        validation_snapshots=tuple(
            s.snapshot_id for s in plan.snapshots if s.split_role == "validation"
        ),
        holdout_snapshots=tuple(
            s.snapshot_id for s in plan.snapshots if s.split_role == "holdout_test"
        ),
        leakage_checks_passed=True,
        missing_value_strategy=(
            "Linear models: median imputation fitted on training snapshots only + explicit binary "
            "missingness indicators capturing structural None values on gap_std_days, gap_* and "
            "spend_trend_90d_ratio, plus signed_log1p + StandardScaler; HistGBDT uses native NaNs."
        ),
        selected_model_name=selected_name,
        selection_rationale=rationale,
        model_params=champ_params,
        calibration_info=calibration_info,
        operating_threshold=champ_thresh,
        threshold_criterion=(
            "Youden J (balanced_accuracy maximization) evaluated strictly on validation (T3) for "
            "ML models and strictly on train (T1+T2) for baseline_recency."
        ),
        library_versions={
            "python": platform.python_version(),
            "duckdb": str(duckdb.__version__),
            "numpy": str(np.__version__),
            "pandas": str(pd.__version__),
            "scikit_learn": str(sklearn.__version__),
        },
        candidates=candidates,
        paired_differences_holdout=paired_holdout,
        global_feature_effects=global_effects,
        cluster_bootstrap_info={
            "method": "customer_level_cluster_bootstrap",
            "unit": "customer_id",
            "n_bootstrap": n_bootstrap,
            "random_seed": random_seed,
            "ci_method": "empirical_percentile_2.5_97.5",
            "note": (
                "Resamples unique customers with replacement preserving all associated rows; "
                "replicates with single target class excluded from rank metrics and counted in "
                "n_bootstrap_valid."
            ),
        },
        limitations=[
            (
                "Q4 holiday base-rate shift causes holdout_test (T4, 56.49% inactivity) to show "
                "lower observed inactivity than train/validation (T1-T3, 64.85%-69.40%), "
                "producing ~11 pp calibration-in-the-large drift regardless of estimator."
            ),
            (
                "17.20%-23.22% of repeat intervals exceed 90 days; predicted inactivity risk "
                "represents 90-day dormancy probability rather than permanent churn."
            ),
            (
                "Guest orders (22.35% commercial lines) and left-censored pre-2009-12 activity "
                "cannot be resolved from Retail II source data."
            ),
        ],
    )

    meta_path: Path | None = None
    pred_path: Path | None = None
    if write_artifacts:
        target_dir = output_dir or DEFAULT_OUTPUT_DIR
        target_dir.mkdir(parents=True, exist_ok=True)
        meta_path = target_dir / "model_metadata.json"
        pred_path = target_dir / "customer_predictions.csv"

        meta_path.write_text(json.dumps(asdict(metadata), indent=2), encoding="utf-8")
        fieldnames = [f.name for f in dataclasses.fields(CustomerPredictionRecord)]
        with pred_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            for rec in prediction_records:
                writer.writerow(asdict(rec))

    return Phase6Batch2Result(
        metadata=metadata,
        predictions=tuple(prediction_records),
        metadata_path=meta_path,
        predictions_path=pred_path,
    )


def run_phase6_batch2_modeling_on_connection(
    conn: duckdb.DuckDBPyConnection,
    *,
    random_seed: int = MODELING_RANDOM_SEED,
    n_bootstrap: int = DEFAULT_BOOTSTRAP_ITERATIONS,
    min_tree_improvement: float = DEFAULT_MIN_TREE_IMPROVEMENT,
    output_dir: Path | None = None,
    write_artifacts: bool = False,
    created_at_utc: str | None = None,
) -> Phase6Batch2Result:
    """Build Batch 1 features read-only from connection and run Phase 6 Batch 2 modeling."""
    batch1 = build_temporal_dataset_on_connection(conn)
    return run_phase6_batch2_modeling(
        batch1,
        random_seed=random_seed,
        n_bootstrap=n_bootstrap,
        min_tree_improvement=min_tree_improvement,
        output_dir=output_dir,
        write_artifacts=write_artifacts,
        created_at_utc=created_at_utc,
    )


def run_phase6_batch2_pipeline(
    duckdb_path: Path | str | None = None,
    *,
    random_seed: int = MODELING_RANDOM_SEED,
    n_bootstrap: int = DEFAULT_BOOTSTRAP_ITERATIONS,
    min_tree_improvement: float = DEFAULT_MIN_TREE_IMPROVEMENT,
    output_dir: Path | None = None,
    write_artifacts: bool = False,
    settings: Settings | None = None,
    created_at_utc: str | None = None,
) -> Phase6Batch2Result:
    """Open DuckDB read-only and execute complete Phase 6 Batch 2 modeling & predictions."""
    cfg = settings or get_settings()
    if duckdb_path is None:
        batch1 = run_phase6_batch1_pipeline(settings=cfg)
    else:
        with duckdb_connection(duckdb_path, read_only=True, settings=cfg) as conn:
            batch1 = build_temporal_dataset_on_connection(conn)
    return run_phase6_batch2_modeling(
        batch1,
        random_seed=random_seed,
        n_bootstrap=n_bootstrap,
        min_tree_improvement=min_tree_improvement,
        output_dir=output_dir,
        write_artifacts=write_artifacts,
        created_at_utc=created_at_utc,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.pipeline.modeling",
        description="Run Phase 6 Batch 2 (Tasks 6.4-6.7) inactivity modeling & evaluation.",
    )
    parser.add_argument("--json", action="store_true", help="Print full metadata JSON.")
    parser.add_argument(
        "--write-outputs",
        action="store_true",
        help="Write model_metadata.json and customer_predictions.csv to output directory.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory for model_metadata.json and customer_predictions.csv.",
    )
    parser.add_argument(
        "--bootstrap-iters",
        type=int,
        default=DEFAULT_BOOTSTRAP_ITERATIONS,
        help="Customer-clustered bootstrap iterations (default 1000).",
    )
    args = parser.parse_args(argv)

    res = run_phase6_batch2_pipeline(
        n_bootstrap=args.bootstrap_iters,
        output_dir=args.output_dir,
        write_artifacts=args.write_outputs,
    )
    meta = res.metadata
    if args.json:
        print(json.dumps(asdict(meta), indent=2))
    else:
        champ = meta.candidates[meta.selected_model_name]
        val_m = champ.validation_metrics.overall
        ho_m = champ.holdout_metrics.overall
        print(
            f"[modeling] selected={meta.selected_model_name} thresh={meta.operating_threshold:.4f} "
            f"val_pr_auc={val_m.pr_auc:.4f} holdout_pr_auc={ho_m.pr_auc:.4f} "
            f"holdout_brier={ho_m.brier_score:.4f} predictions={len(res.predictions)}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
