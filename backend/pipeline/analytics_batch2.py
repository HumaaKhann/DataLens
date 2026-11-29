"""Phase 5, Batch 2 (Tasks 5.5–5.7): Customer concentration, SKU performance & statistical tests."""

from __future__ import annotations

import argparse
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import duckdb
import numpy as np
from scipy import stats

from backend.core.config import Settings, get_settings
from backend.core.db import duckdb_connection
from backend.pipeline.analytics import (
    MART_RFM_CUSTOMER_SEGMENTS_TABLE,
    MissingPhase4MartsError,
    _verify_phase4_marts_ready,
)
from backend.pipeline.cleaning import qualify_table
from backend.pipeline.core import (
    DIM_CUSTOMER_TABLE,
    DIM_DATE_TABLE,
    DIM_PRODUCT_TABLE,
    FACT_INVOICE_LINES_TABLE,
)
from backend.pipeline.marts import (
    MART_COHORT_RETENTION_MONTHLY_TABLE,
    MART_COMMERCIAL_DAILY_TABLE,
    MART_CUSTOMER_LIFETIME_KPIS_TABLE,
    MART_EXECUTIVE_KPI_SUMMARY_TABLE,
)
from backend.pipeline.outliers import ROW_OUTLIER_FLAGS_TABLE

DEFAULT_BOOTSTRAP_SEED = 20261129
DEFAULT_BOOTSTRAP_RESAMPLES = 2000
DEFAULT_VOLUME_FILTER_MIN_LINES = 20
DEFAULT_VOLUME_FILTER_MIN_GMS = Decimal("1000.0000")

_D4 = Decimal("0.0001")
_D6 = Decimal("0.000001")


def _q4(value: Decimal | int | float | str) -> Decimal:
    return Decimal(str(value)).quantize(_D4, rounding=ROUND_HALF_UP)


def _q6(value: Decimal | int | float | str) -> Decimal:
    return Decimal(str(value)).quantize(_D6, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class FrequencyBucketRow:
    """Distribution of Lens 2 qualifying customers across order-frequency tiers."""

    bucket_label: str
    customer_count: int
    customer_share: Decimal | None
    order_count: int
    order_share: Decimal | None
    qualifying_spend: Decimal
    spend_share: Decimal | None
    cancel_value: Decimal


@dataclass(frozen=True)
class ParetoTierRow:
    """Top-K% cumulative concentration metrics using CEIL(pct * N) and tie sensitivity."""

    top_pct: int
    head_count: int
    tie_expanded_count: int
    spend_or_gms_amount: Decimal
    spend_or_gms_share: Decimal | None
    tie_expanded_share: Decimal | None
    order_or_line_count: int
    order_or_line_share: Decimal | None


@dataclass(frozen=True)
class LorenzDecileRow:
    """Ascending spend/GMS decile slice for customer or SKU Lorenz curves."""

    decile: int
    entity_count: int
    cumulative_entity_share: Decimal
    decile_value: Decimal
    cumulative_value_share: Decimal
    decile_activity_count: int
    cumulative_activity_share: Decimal


@dataclass(frozen=True)
class IntervalSensitivityRow:
    """Sensitivity view of Lens 2 inter-purchase gaps across temporal boundary rules."""

    scope_label: str
    interval_count: int
    min_days: float | None
    q25_days: float | None
    median_days: float | None
    q75_days: float | None
    p90_days: float | None
    max_days: float | None
    gt_90d_count: int
    gt_90d_share: Decimal | None
    same_minute_count: int


@dataclass(frozen=True)
class CustomerBehaviorConcentrationReport:
    """Task 5.5 reproducible Lens 2 purchase-pattern, interval, and Pareto/Gini summary."""

    observation_start_date: date | None
    cutoff_date: date | None
    max_invoice_timestamp: datetime | None
    identified_customers_total: int
    qualifying_customers: int
    non_qualifying_identified_customers: int
    unidentified_commercial_lines: int
    unidentified_commercial_orders: int
    unidentified_gross_merchandise_sales: Decimal
    lens1_commercial_orders: int
    lens1_gross_merchandise_sales: Decimal
    lens1_aov: Decimal | None
    lens2_aov: Decimal | None
    guest_aov: Decimal | None
    ident_order_p95_gms: Decimal | None
    ident_order_p99_gms: Decimal | None
    guest_order_p95_gms: Decimal | None
    guest_order_p99_gms: Decimal | None
    qualifying_orders: int
    qualifying_paid_spend: Decimal
    qualifying_cancel_value: Decimal
    non_qualifying_cancel_value: Decimal
    qualifying_net_merchandise_revenue: Decimal
    repeat_customers_invoice: int
    repeat_customers_timestamp: int
    repeat_customers_day: int
    single_order_customers: int
    active_span_all_median_days: float | None
    active_span_repeat_median_days: float | None
    active_span_repeat_q25_days: float | None
    active_span_repeat_q75_days: float | None
    active_span_max_days: int | None
    frequency_buckets: tuple[FrequencyBucketRow, ...]
    intervals_baseline: IntervalSensitivityRow
    intervals_excl_partial_dec2011: IntervalSensitivityRow
    intervals_excl_left_censored_dec2009: IntervalSensitivityRow
    customer_spend_gini: Decimal | None
    customer_order_gini: Decimal | None
    pareto_tiers: tuple[ParetoTierRow, ...]
    lorenz_deciles: tuple[LorenzDecileRow, ...]
    qualifying_cancel_exposed_customers: int
    qualifying_cancel_exposed_share: Decimal | None
    identified_nonpositive_net_customers: int
    qualifying_nonpositive_net_customers: int
    qualifying_multi_country_customers: int


@dataclass(frozen=True)
class SkuCategoryAuditRow:
    """Canonical StockCode taxonomy partition isolating merchandise from ops and write-offs."""

    stock_code_category: str
    sku_count: int
    merch_paid_lines: int
    merch_gms: Decimal
    merch_cancel_lines: int
    merch_cancel_val: Decimal
    oper_paid_lines: int
    oper_paid_val: Decimal
    oper_cancel_lines: int
    oper_cancel_val: Decimal
    zero_price_writeoff_lines: int
    zero_price_pos_lines: int
    bad_debt_lines: int
    test_lines: int


@dataclass(frozen=True)
class SkuPerformanceRow:
    """SKU-level Lens 1 confirmed-merchandise performance and cancellation exposure row."""

    stock_code: str
    description: str | None
    paid_lines: int
    paid_orders: int
    paid_units: int
    gms: Decimal
    gms_share: Decimal | None
    cancel_lines: int
    cancel_invoices: int
    cancel_units: int
    cancel_value: Decimal
    net_revenue: Decimal
    cancel_to_gross_ratio: Decimal | None
    unidentified_gms_share: Decimal | None
    writeoff_lines: int


@dataclass(frozen=True)
class ProductPerformanceCancellationReport:
    """Task 5.6 reproducible SKU commercial performance, Pareto, and cancellation audit."""

    total_canonical_skus: int
    confirmed_merchandise_skus: int
    paid_confirmed_merchandise_skus: int
    cancel_or_zero_only_merchandise_skus: int
    cancellation_exposed_merchandise_skus: int
    negative_net_merchandise_skus: int
    non_merchandise_canonical_skus: int
    merchandise_gms: Decimal
    merchandise_cancel_value: Decimal
    merchandise_net_revenue: Decimal
    merchandise_cancel_to_gross_ratio: Decimal | None
    top2_wholesale_cancel_value: Decimal
    top2_wholesale_cancel_share: Decimal | None
    cancel_value_excl_top2: Decimal
    cancel_ratio_excl_top2: Decimal | None
    sku_gms_gini: Decimal | None
    sku_unit_gini: Decimal | None
    top_10_sku_gms_share: Decimal | None
    sku_pareto_tiers: tuple[ParetoTierRow, ...]
    category_reconciliation: tuple[SkuCategoryAuditRow, ...]
    top_revenue_skus: tuple[SkuPerformanceRow, ...]
    top_unit_skus: tuple[SkuPerformanceRow, ...]
    top_cancellation_skus: tuple[SkuPerformanceRow, ...]
    volume_filter_min_lines: int
    volume_filter_min_gms: Decimal
    volume_filtered_sku_count: int
    top_volume_filtered_cancel_ratio_skus: tuple[SkuPerformanceRow, ...]
    negative_net_skus_sample: tuple[SkuPerformanceRow, ...]
    terminology_limitation_note: str


@dataclass(frozen=True)
class StatisticalHypothesisResult:
    """Structured hypothesis test record with effect size, uncertainty bounds, and FDR q-value."""

    hypothesis_id: str
    family: str
    research_question: str
    null_hypothesis: str
    observational_unit: str
    group_a_label: str
    group_b_label: str
    n_a: int
    n_b: int
    excluded_observations: str
    test_name: str
    test_rationale: str
    assumptions_and_limits: str
    statistic: float | None
    p_value: float | None
    fdr_q_value: float | None
    effect_size_name: str
    effect_size_value: float | None
    estimate_a_label: str
    estimate_a: float | None
    ci_a_low: float | None
    ci_a_high: float | None
    estimate_b_label: str
    estimate_b: float | None
    ci_b_low: float | None
    ci_b_high: float | None
    practical_interpretation: str


@dataclass(frozen=True)
class UncertaintyEstimateRow:
    """Seeded bootstrap or Wilson 95% confidence interval for a core concentration or rate KPI."""

    metric_name: str
    scope: str
    observational_unit: str
    sample_size: int
    method: str
    seed: int | None
    resamples: int | None
    point_estimate: float | None
    ci_low: float | None
    ci_high: float | None
    notes: str


@dataclass(frozen=True)
class Phase5Batch2Report:
    """Consolidated verified Phase 5 Batch 2 report covering Tasks 5.5–5.7."""

    customer_behavior: CustomerBehaviorConcentrationReport
    product_performance: ProductPerformanceCancellationReport
    statistical_tests: tuple[StatisticalHypothesisResult, ...]
    uncertainty_estimates: tuple[UncertaintyEstimateRow, ...]
    bootstrap_seed: int
    bootstrap_resamples: int


# ---------------------------------------------------------------------------
# Pure deterministic concentration & statistical utility functions
# ---------------------------------------------------------------------------


def compute_gini(values: Sequence[Decimal | int | float]) -> Decimal | None:
    """Compute exact sorted-rank Gini coefficient over non-negative values."""
    if not values:
        return None
    dec_vals = [Decimal(str(v)) for v in values]
    if any(v < 0 for v in dec_vals):
        raise ValueError("Gini coefficient requires non-negative values.")
    n = len(dec_vals)
    total = sum(dec_vals, Decimal("0"))
    if total == 0:
        return None
    if n == 1:
        return Decimal("0.000000")
    dec_vals.sort()
    weighted_sum = sum((Decimal(idx + 1) * val for idx, val in enumerate(dec_vals)), Decimal("0"))
    gini = (Decimal(2) * weighted_sum) / (Decimal(n) * total) - Decimal(n + 1) / Decimal(n)
    # Clamp numerical rounding edges strictly to [0, 1].
    if gini < 0:
        gini = Decimal("0")
    elif gini > 1:
        gini = Decimal("1")
    return _q6(gini)


def _gini_float_array(arr: np.ndarray) -> float | None:
    n = len(arr)
    if n == 0:
        return None
    total = float(np.sum(arr))
    if total <= 0.0:
        return None
    if n == 1:
        return 0.0
    sorted_vals = np.sort(arr)
    idx = np.arange(1, n + 1, dtype=np.float64)
    gini = float((2.0 * np.sum(idx * sorted_vals)) / (n * total) - (n + 1.0) / n)
    return min(max(gini, 0.0), 1.0)


def compute_pareto_tiers(
    pairs: Sequence[tuple[Decimal, int]],
    percentages: tuple[int, ...] = (1, 5, 10, 20),
) -> tuple[ParetoTierRow, ...]:
    """Compute deterministic top-K% Pareto shares with tie-boundary expansion sensitivity."""
    n = len(pairs)
    if n == 0:
        return ()
    ordered = sorted(pairs, key=lambda x: x[0], reverse=True)
    total_val = sum((v for v, _ in ordered), Decimal("0"))
    total_act = sum(a for _, a in ordered)

    out: list[ParetoTierRow] = []
    for pct in percentages:
        k = max(1, min(n, math.ceil((pct / 100.0) * n)))
        cutoff_val = ordered[k - 1][0]
        head_val = sum((v for v, _ in ordered[:k]), Decimal("0"))
        head_act = sum(a for _, a in ordered[:k])
        tie_rows = [(v, a) for v, a in ordered if v >= cutoff_val]
        tie_val = sum((v for v, _ in tie_rows), Decimal("0"))
        out.append(
            ParetoTierRow(
                top_pct=pct,
                head_count=k,
                tie_expanded_count=len(tie_rows),
                spend_or_gms_amount=_q4(head_val),
                spend_or_gms_share=_q6(head_val / total_val) if total_val > 0 else None,
                tie_expanded_share=_q6(tie_val / total_val) if total_val > 0 else None,
                order_or_line_count=head_act,
                order_or_line_share=_q6(Decimal(head_act) / Decimal(total_act))
                if total_act > 0
                else None,
            )
        )
    return tuple(out)


def compute_lorenz_deciles(
    pairs: Sequence[tuple[Decimal, int]],
) -> tuple[LorenzDecileRow, ...]:
    """Split entities ordered ascending by value into 10 Lorenz deciles."""
    n = len(pairs)
    if n == 0:
        return ()
    ordered = sorted(pairs, key=lambda x: x[0])
    total_val = sum((v for v, _ in ordered), Decimal("0"))
    total_act = sum(a for _, a in ordered)

    deciles: list[LorenzDecileRow] = []
    cum_entities = 0
    cum_val = Decimal("0")
    cum_act = 0
    for decile in range(1, 11):
        start = ((decile - 1) * n) // 10
        end = (decile * n) // 10
        bucket = ordered[start:end]
        b_val = sum((v for v, _ in bucket), Decimal("0"))
        b_act = sum(a for _, a in bucket)
        cum_entities += len(bucket)
        cum_val += b_val
        cum_act += b_act
        deciles.append(
            LorenzDecileRow(
                decile=decile,
                entity_count=len(bucket),
                cumulative_entity_share=_q6(Decimal(cum_entities) / Decimal(n)),
                decile_value=_q4(b_val),
                cumulative_value_share=_q6(cum_val / total_val)
                if total_val > 0
                else Decimal("0.000000"),
                decile_activity_count=b_act,
                cumulative_activity_share=_q6(Decimal(cum_act) / Decimal(total_act))
                if total_act > 0
                else Decimal("0.000000"),
            )
        )
    return tuple(deciles)


def wilson_interval(
    successes: int,
    trials: int,
    confidence: float = 0.95,
) -> tuple[float | None, float | None, float | None]:
    """Exact Wilson score confidence interval clamped cleanly to [0.0, 1.0]."""
    if trials <= 0:
        return None, None, None
    if not (0 <= successes <= trials):
        raise ValueError(f"Invalid counts for Wilson interval: {successes}/{trials}.")
    z = float(stats.norm.ppf(1.0 - (1.0 - confidence) / 2.0))
    p_hat = successes / trials
    denom = 1.0 + (z * z) / trials
    center = (p_hat + (z * z) / (2.0 * trials)) / denom
    half = (z * math.sqrt((p_hat * (1.0 - p_hat) + (z * z) / (4.0 * trials)) / trials)) / denom
    low = max(0.0, round(center - half, 6))
    high = min(1.0, round(center + half, 6))
    return round(p_hat, 6), low, high


def benjamini_hochberg_fdr(p_values: Sequence[float | None]) -> list[float | None]:
    """Apply Benjamini-Hochberg FDR adjustment preserving None entries cleanly."""
    indexed = [(idx, float(p)) for idx, p in enumerate(p_values) if p is not None]
    out: list[float | None] = [None] * len(p_values)
    if not indexed:
        return out
    raw_p = np.asarray([p for _, p in indexed], dtype=np.float64)
    if np.any((raw_p < 0.0) | (raw_p > 1.0)):
        raise ValueError("All p-values must lie in [0.0, 1.0].")
    adj_q = stats.false_discovery_control(raw_p, method="bh")
    for (idx, _), q_val in zip(indexed, adj_q, strict=True):
        out[idx] = float(q_val)
    return out


def bootstrap_scalar_ci(
    arr: np.ndarray,
    stat_kind: str,
    *,
    seed: int,
    resamples: int,
    confidence: float = 0.95,
) -> tuple[float | None, float | None, float | None]:
    """Deterministic seeded percentile bootstrap CI for median, mean, gini, or top-share."""
    n = len(arr)
    if n == 0:
        return None, None, None

    if stat_kind == "median":
        point = float(np.median(arr))
    elif stat_kind == "mean":
        point = float(np.mean(arr))
    elif stat_kind == "gini":
        point_g = _gini_float_array(arr)
        if point_g is None:
            return None, None, None
        point = point_g
    elif stat_kind in {"top1_share", "top10_share", "top20_share"}:
        pct_map = {"top1_share": 0.01, "top10_share": 0.10, "top20_share": 0.20}
        pct = pct_map[stat_kind]
        total = float(np.sum(arr))
        if total <= 0.0:
            return None, None, None
        k = max(1, min(n, math.ceil(pct * n)))
        point = float(np.sum(np.sort(arr)[-k:]) / total)
    else:
        raise ValueError(f"Unsupported bootstrap stat_kind: {stat_kind}")

    if n == 1 or float(np.ptp(arr)) == 0.0 or resamples <= 0:
        return point, point, point

    rng = np.random.default_rng(seed)
    boot_stats = np.empty(resamples, dtype=np.float64)
    batch_size = min(200, resamples)
    pos = 0
    while pos < resamples:
        cur = min(batch_size, resamples - pos)
        idx = rng.integers(0, n, size=(cur, n))
        sample = arr[idx]
        if stat_kind == "median":
            boot_stats[pos : pos + cur] = np.median(sample, axis=1)
        elif stat_kind == "mean":
            boot_stats[pos : pos + cur] = np.mean(sample, axis=1)
        elif stat_kind == "gini":
            sorted_s = np.sort(sample, axis=1)
            ranks = np.arange(1, n + 1, dtype=np.float64)
            totals = np.sum(sorted_s, axis=1)
            # Zero-sum replicate fallback
            safe_totals = np.where(totals > 0.0, totals, 1.0)
            g = (2.0 * np.sum(sorted_s * ranks, axis=1)) / (n * safe_totals) - (n + 1.0) / n
            boot_stats[pos : pos + cur] = np.clip(np.where(totals > 0.0, g, 0.0), 0.0, 1.0)
        else:
            pct_map = {"top1_share": 0.01, "top10_share": 0.10, "top20_share": 0.20}
            k = max(1, min(n, math.ceil(pct_map[stat_kind] * n)))
            sorted_s = np.sort(sample, axis=1)
            totals = np.sum(sorted_s, axis=1)
            safe_totals = np.where(totals > 0.0, totals, 1.0)
            shares = np.sum(sorted_s[:, -k:], axis=1) / safe_totals
            boot_stats[pos : pos + cur] = np.clip(np.where(totals > 0.0, shares, 0.0), 0.0, 1.0)
        pos += cur

    alpha = 1.0 - confidence
    low, high = np.percentile(boot_stats, [100.0 * alpha / 2.0, 100.0 * (1.0 - alpha / 2.0)])
    return point, float(low), float(high)


def _mann_whitney_comparison(
    arr_a: np.ndarray,
    arr_b: np.ndarray,
    *,
    seed: int,
    resamples: int,
    summary_stat: str = "median",
) -> tuple[
    float | None,
    float | None,
    float | None,
    float | None,
    float | None,
    float | None,
    float | None,
    float | None,
    float | None,
]:
    if len(arr_a) == 0 or len(arr_b) == 0:
        return None, None, None, None, None, None, None, None, None
    est_a, ci_al, ci_ah = bootstrap_scalar_ci(arr_a, summary_stat, seed=seed, resamples=resamples)
    est_b, ci_bl, ci_bh = bootstrap_scalar_ci(
        arr_b, summary_stat, seed=seed + 1, resamples=resamples
    )
    if np.all(arr_a == arr_a[0]) and np.all(arr_b == arr_b[0]) and arr_a[0] == arr_b[0]:
        return (
            float(len(arr_a) * len(arr_b) / 2.0),
            1.0,
            0.0,
            est_a,
            ci_al,
            ci_ah,
            est_b,
            ci_bl,
            ci_bh,
        )

    res = stats.mannwhitneyu(arr_a, arr_b, alternative="two-sided", method="asymptotic")
    u_stat = float(res.statistic)
    p_val = float(res.pvalue)
    rank_biserial = float((2.0 * u_stat) / (len(arr_a) * len(arr_b)) - 1.0)
    return u_stat, p_val, rank_biserial, est_a, ci_al, ci_ah, est_b, ci_bl, ci_bh


def _proportion_comparison(
    k_a: int,
    n_a: int,
    k_b: int,
    n_b: int,
) -> tuple[
    str,
    float | None,
    float | None,
    float | None,
    float | None,
    float | None,
    float | None,
    float | None,
    float | None,
    float | None,
]:
    if n_a <= 0 or n_b <= 0:
        return "none", None, None, None, None, None, None, None, None, None
    p_a, ci_al, ci_ah = wilson_interval(k_a, n_a)
    p_b, ci_bl, ci_bh = wilson_interval(k_b, n_b)
    table = np.array([[k_a, n_a - k_a], [k_b, n_b - k_b]], dtype=np.int64)

    # Degenerate zero-variance table guard
    if np.any(table.sum(axis=0) == 0) or np.any(table.sum(axis=1) == 0):
        return (
            "degenerate_constant_proportion",
            0.0,
            1.0,
            round((p_a or 0.0) - (p_b or 0.0), 6),
            p_a,
            ci_al,
            ci_ah,
            p_b,
            ci_bl,
            ci_bh,
        )

    expected = stats.contingency.expected_freq(table)
    diff_pp = round((p_a or 0.0) - (p_b or 0.0), 6)
    if float(np.min(expected)) < 5.0:
        f_res = stats.fisher_exact(table, alternative="two-sided")
        return (
            "Fisher's exact test",
            float(f_res.statistic),
            float(f_res.pvalue),
            diff_pp,
            p_a,
            ci_al,
            ci_ah,
            p_b,
            ci_bl,
            ci_bh,
        )
    c_res = stats.chi2_contingency(table, correction=False)
    return (
        "Pearson chi-square (2x2)",
        float(c_res.statistic),
        float(c_res.pvalue),
        diff_pp,
        p_a,
        ci_al,
        ci_ah,
        p_b,
        ci_bl,
        ci_bh,
    )


def _spearman_with_ci(
    x: np.ndarray,
    y: np.ndarray,
    *,
    seed: int,
    resamples: int,
) -> tuple[float | None, float | None, float | None, float | None]:
    n = len(x)
    if n < 3 or float(np.ptp(x)) == 0.0 or float(np.ptp(y)) == 0.0:
        return None, None, None, None
    res = stats.spearmanr(x, y)
    rho = float(res.statistic)
    p_val = float(res.pvalue)
    if resamples <= 0:
        return rho, p_val, rho, rho
    rng = np.random.default_rng(seed)
    boot = np.empty(resamples, dtype=np.float64)
    for i in range(resamples):
        idx = rng.integers(0, n, size=n)
        sx = x[idx]
        sy = y[idx]
        if float(np.ptp(sx)) == 0.0 or float(np.ptp(sy)) == 0.0:
            boot[i] = 0.0
        else:
            boot[i] = float(stats.spearmanr(sx, sy).statistic)
    ci_l, ci_h = np.percentile(boot, [2.5, 97.5])
    return rho, p_val, float(ci_l), float(ci_h)


# ---------------------------------------------------------------------------
# DuckDB query computations
# ---------------------------------------------------------------------------


def _verify_batch2_prerequisites(conn: duckdb.DuckDBPyConnection) -> None:
    _verify_phase4_marts_ready(conn)
    for tbl in (
        FACT_INVOICE_LINES_TABLE,
        DIM_CUSTOMER_TABLE,
        DIM_PRODUCT_TABLE,
        DIM_DATE_TABLE,
        ROW_OUTLIER_FLAGS_TABLE,
        MART_RFM_CUSTOMER_SEGMENTS_TABLE,
    ):
        q = qualify_table(conn, tbl)
        try:
            conn.execute(f"SELECT 1 FROM {q} LIMIT 1").fetchone()
        except duckdb.Error as exc:
            raise MissingPhase4MartsError(
                f"Required Batch 2 upstream table unavailable ({tbl}): {exc}"
            ) from exc


def _query_interval_row(
    conn: duckdb.DuckDBPyConnection,
    fact_tbl: str,
    cust_tbl: str,
    *,
    scope_label: str,
    exclude_partial_dec2011: bool = False,
    exclude_left_censored_dec2009: bool = False,
) -> IntervalSensitivityRow:
    where_clauses = ["f.is_lens2_qualifying_purchase", "f.customer_id IS NOT NULL"]
    if exclude_partial_dec2011:
        where_clauses.append("f.calendar_date < DATE '2011-12-01'")
    if exclude_left_censored_dec2009:
        where_clauses.append("c.cohort_month > DATE '2009-12-01'")
    where_sql = " AND ".join(where_clauses)

    row = conn.execute(
        f"""
        WITH ordered_inv AS (
            SELECT DISTINCT
                f.customer_id,
                f.invoice,
                f.invoice_event_timestamp
            FROM {fact_tbl} AS f
            JOIN {cust_tbl} AS c
              ON f.customer_id = c.customer_id
            WHERE {where_sql}
        ),
        gaps AS (
            SELECT
                DATE_DIFF(
                    'second',
                    LAG(invoice_event_timestamp) OVER (
                        PARTITION BY customer_id ORDER BY invoice_event_timestamp, invoice
                    ),
                    invoice_event_timestamp
                ) / 86400.0 AS gap_days
            FROM ordered_inv
        )
        SELECT
            COUNT(*) FILTER (WHERE gap_days IS NOT NULL),
            MIN(gap_days),
            QUANTILE_CONT(gap_days, 0.25),
            MEDIAN(gap_days),
            QUANTILE_CONT(gap_days, 0.75),
            QUANTILE_CONT(gap_days, 0.90),
            MAX(gap_days),
            COUNT(*) FILTER (WHERE gap_days > 90.0),
            COUNT(*) FILTER (WHERE gap_days = 0.0)
        FROM gaps
        """
    ).fetchone()
    assert row is not None
    cnt = int(row[0])
    gt_90 = int(row[7])
    return IntervalSensitivityRow(
        scope_label=scope_label,
        interval_count=cnt,
        min_days=None if row[1] is None else round(float(row[1]), 4),
        q25_days=None if row[2] is None else round(float(row[2]), 4),
        median_days=None if row[3] is None else round(float(row[3]), 4),
        q75_days=None if row[4] is None else round(float(row[4]), 4),
        p90_days=None if row[5] is None else round(float(row[5]), 4),
        max_days=None if row[6] is None else round(float(row[6]), 4),
        gt_90d_count=gt_90,
        gt_90d_share=_q6(Decimal(gt_90) / Decimal(cnt)) if cnt > 0 else None,
        same_minute_count=int(row[8]),
    )


def compute_customer_behavior_and_concentration(
    conn: duckdb.DuckDBPyConnection,
) -> CustomerBehaviorConcentrationReport:
    """Task 5.5: Reproducible customer purchasing behaviour, intervals, Gini & Pareto shares."""
    summary_tbl = qualify_table(conn, MART_EXECUTIVE_KPI_SUMMARY_TABLE)
    cust_tbl = qualify_table(conn, MART_CUSTOMER_LIFETIME_KPIS_TABLE)
    fact_tbl = qualify_table(conn, FACT_INVOICE_LINES_TABLE)

    exec_row = conn.execute(
        f"""
        SELECT
            min_calendar_date, max_calendar_date, max_invoice_timestamp,
            identified_customer_count, qualifying_customer_count,
            unidentified_commercial_line_count, unidentified_commercial_order_count,
            unidentified_gross_merchandise_sales,
            commercial_order_count, gross_merchandise_sales,
            lens1_merchandise_aov, lens2_qualifying_aov,
            qualifying_order_count, identified_gross_merchandise_sales,
            identified_merchandise_cancellation_value,
            repeat_qualifying_customers, single_order_qualifying_customers
        FROM {summary_tbl}
        """
    ).fetchone()
    assert exec_row is not None

    unid_orders = int(exec_row[6])
    unid_gms = _q4(exec_row[7])
    guest_aov = _q4(unid_gms / Decimal(unid_orders)) if unid_orders > 0 else None

    tail_rows = conn.execute(
        f"""
        WITH order_gms AS (
            SELECT
                is_customer_identified,
                SUM(line_value) AS v
            FROM {fact_tbl}
            WHERE is_lens1_commercial
            GROUP BY invoice, is_customer_identified
        )
        SELECT
            is_customer_identified,
            CAST(QUANTILE_CONT(v, 0.95) AS DECIMAL(18, 4)),
            CAST(QUANTILE_CONT(v, 0.99) AS DECIMAL(18, 4))
        FROM order_gms
        GROUP BY is_customer_identified
        """
    ).fetchall()
    tail_map = {bool(r[0]): (_q4(r[1]), _q4(r[2])) for r in tail_rows}
    ident_p95, ident_p99 = tail_map.get(True, (None, None))
    guest_p95, guest_p99 = tail_map.get(False, (None, None))

    cust_rows = conn.execute(
        f"""
        SELECT
            customer_id,
            is_lens2_qualifying_customer,
            qualifying_paid_invoice_count,
            qualifying_paid_spend,
            merchandise_cancellation_value,
            identified_net_merchandise_revenue,
            active_span_days,
            is_repeat_customer_timestamp,
            is_repeat_customer_day,
            qualifying_paid_multi_country_customer
        FROM {cust_tbl}
        ORDER BY customer_id
        """
    ).fetchall()

    qual_rows = [r for r in cust_rows if bool(r[1])]
    nonq_rows = [r for r in cust_rows if not bool(r[1])]

    qual_spend_total = _q4(sum((Decimal(str(r[3])) for r in qual_rows), Decimal("0")))
    qual_orders_total = sum(int(r[2]) for r in qual_rows)
    qual_cancel_val = _q4(sum((Decimal(str(r[4])) for r in qual_rows), Decimal("0")))
    nonq_cancel_val = _q4(sum((Decimal(str(r[4])) for r in nonq_rows), Decimal("0")))
    qual_net_rev = _q4(sum((Decimal(str(r[5])) for r in qual_rows), Decimal("0")))

    repeat_ts = sum(1 for r in qual_rows if bool(r[7]))
    repeat_day = sum(1 for r in qual_rows if bool(r[8]))
    qual_cancel_exposed = sum(1 for r in qual_rows if Decimal(str(r[4])) > 0)
    id_nonpos_net = sum(1 for r in cust_rows if Decimal(str(r[5])) <= 0)
    qual_nonpos_net = sum(1 for r in qual_rows if Decimal(str(r[5])) <= 0)
    qual_multi_country = sum(1 for r in qual_rows if bool(r[9]))

    # Active spans
    all_spans = np.asarray([int(r[6]) for r in qual_rows if r[6] is not None], dtype=np.float64)
    rep_spans = np.asarray(
        [int(r[6]) for r in qual_rows if r[6] is not None and int(r[2]) >= 2],
        dtype=np.float64,
    )

    # Frequency buckets
    bucket_defs = [
        ("1 order", lambda o: o == 1),
        ("2 orders", lambda o: o == 2),
        ("3-5 orders", lambda o: 3 <= o <= 5),
        ("6-10 orders", lambda o: 6 <= o <= 10),
        ("11+ orders", lambda o: o >= 11),
    ]
    freq_buckets: list[FrequencyBucketRow] = []
    n_qual = len(qual_rows)
    for label, pred in bucket_defs:
        sub = [r for r in qual_rows if pred(int(r[2]))]
        b_cnt = len(sub)
        b_orders = sum(int(r[2]) for r in sub)
        b_spend = _q4(sum((Decimal(str(r[3])) for r in sub), Decimal("0")))
        b_cancel = _q4(sum((Decimal(str(r[4])) for r in sub), Decimal("0")))
        freq_buckets.append(
            FrequencyBucketRow(
                bucket_label=label,
                customer_count=b_cnt,
                customer_share=_q6(Decimal(b_cnt) / Decimal(n_qual)) if n_qual > 0 else None,
                order_count=b_orders,
                order_share=_q6(Decimal(b_orders) / Decimal(qual_orders_total))
                if qual_orders_total > 0
                else None,
                qualifying_spend=b_spend,
                spend_share=_q6(b_spend / qual_spend_total) if qual_spend_total > 0 else None,
                cancel_value=b_cancel,
            )
        )

    pairs = [(Decimal(str(r[3])), int(r[2])) for r in qual_rows]
    spend_gini = compute_gini([p[0] for p in pairs])
    order_gini = compute_gini([p[1] for p in pairs])
    pareto_tiers = compute_pareto_tiers(pairs, (1, 5, 10, 20))
    lorenz_deciles = compute_lorenz_deciles(pairs)

    return CustomerBehaviorConcentrationReport(
        observation_start_date=exec_row[0],
        cutoff_date=exec_row[1],
        max_invoice_timestamp=exec_row[2],
        identified_customers_total=int(exec_row[3]),
        qualifying_customers=int(exec_row[4]),
        non_qualifying_identified_customers=len(nonq_rows),
        unidentified_commercial_lines=int(exec_row[5]),
        unidentified_commercial_orders=unid_orders,
        unidentified_gross_merchandise_sales=unid_gms,
        lens1_commercial_orders=int(exec_row[8]),
        lens1_gross_merchandise_sales=_q4(exec_row[9]),
        lens1_aov=None if exec_row[10] is None else _q4(exec_row[10]),
        lens2_aov=None if exec_row[11] is None else _q4(exec_row[11]),
        guest_aov=guest_aov,
        ident_order_p95_gms=ident_p95,
        ident_order_p99_gms=ident_p99,
        guest_order_p95_gms=guest_p95,
        guest_order_p99_gms=guest_p99,
        qualifying_orders=int(exec_row[12]),
        qualifying_paid_spend=_q4(exec_row[13]),
        qualifying_cancel_value=qual_cancel_val,
        non_qualifying_cancel_value=nonq_cancel_val,
        qualifying_net_merchandise_revenue=qual_net_rev,
        repeat_customers_invoice=int(exec_row[15]),
        repeat_customers_timestamp=repeat_ts,
        repeat_customers_day=repeat_day,
        single_order_customers=int(exec_row[16]),
        active_span_all_median_days=None
        if len(all_spans) == 0
        else round(float(np.median(all_spans)), 2),
        active_span_repeat_median_days=None
        if len(rep_spans) == 0
        else round(float(np.median(rep_spans)), 2),
        active_span_repeat_q25_days=None
        if len(rep_spans) == 0
        else round(float(np.percentile(rep_spans, 25)), 2),
        active_span_repeat_q75_days=None
        if len(rep_spans) == 0
        else round(float(np.percentile(rep_spans, 75)), 2),
        active_span_max_days=None if len(all_spans) == 0 else int(np.max(all_spans)),
        frequency_buckets=tuple(freq_buckets),
        intervals_baseline=_query_interval_row(
            conn, fact_tbl, cust_tbl, scope_label="All qualifying intervals (baseline)"
        ),
        intervals_excl_partial_dec2011=_query_interval_row(
            conn,
            fact_tbl,
            cust_tbl,
            scope_label="Excluding partial 2011-12",
            exclude_partial_dec2011=True,
        ),
        intervals_excl_left_censored_dec2009=_query_interval_row(
            conn,
            fact_tbl,
            cust_tbl,
            scope_label="Excluding left-censored 2009-12 cohort",
            exclude_left_censored_dec2009=True,
        ),
        customer_spend_gini=spend_gini,
        customer_order_gini=order_gini,
        pareto_tiers=pareto_tiers,
        lorenz_deciles=lorenz_deciles,
        qualifying_cancel_exposed_customers=qual_cancel_exposed,
        qualifying_cancel_exposed_share=_q6(Decimal(qual_cancel_exposed) / Decimal(n_qual))
        if n_qual > 0
        else None,
        identified_nonpositive_net_customers=id_nonpos_net,
        qualifying_nonpositive_net_customers=qual_nonpos_net,
        qualifying_multi_country_customers=qual_multi_country,
    )


def _to_sku_perf_row(row: tuple, total_gms: Decimal) -> SkuPerformanceRow:
    gms = _q4(row[5])
    cancel_val = _q4(row[9])
    guest_gms = _q4(row[10])
    return SkuPerformanceRow(
        stock_code=str(row[0]),
        description=None if row[1] is None else str(row[1]),
        paid_lines=int(row[2]),
        paid_orders=int(row[3]),
        paid_units=int(row[4]),
        gms=gms,
        gms_share=_q6(gms / total_gms) if total_gms > 0 else None,
        cancel_lines=int(row[6]),
        cancel_invoices=int(row[7]),
        cancel_units=int(row[8]),
        cancel_value=cancel_val,
        net_revenue=_q4(gms - cancel_val),
        cancel_to_gross_ratio=_q6(cancel_val / gms) if gms > 0 else None,
        unidentified_gms_share=_q6(guest_gms / gms) if gms > 0 else None,
        writeoff_lines=int(row[11]),
    )


def compute_product_performance_and_cancellation(
    conn: duckdb.DuckDBPyConnection,
    *,
    min_lines: int = DEFAULT_VOLUME_FILTER_MIN_LINES,
    min_gms: Decimal = DEFAULT_VOLUME_FILTER_MIN_GMS,
) -> ProductPerformanceCancellationReport:
    """Task 5.6: Reproducible Lens 1 SKU performance, Pareto, category & cancellation audit."""
    fact_tbl = qualify_table(conn, FACT_INVOICE_LINES_TABLE)
    prod_tbl = qualify_table(conn, DIM_PRODUCT_TABLE)

    cat_rows = conn.execute(
        f"""
        SELECT
            p.stock_code_category,
            COUNT(DISTINCT p.stock_code_canonical),
            COUNT(*) FILTER (WHERE f.is_lens1_commercial),
            CAST(
                COALESCE(SUM(f.line_value) FILTER (WHERE f.is_lens1_commercial), 0)
                AS DECIMAL(18, 4)
            ),
            COUNT(*) FILTER (WHERE f.disposition_class = 'cancellation_C_merchandise'),
            CAST(
                COALESCE(-SUM(f.line_value) FILTER (
                    WHERE f.disposition_class = 'cancellation_C_merchandise'
                ), 0) AS DECIMAL(18, 4)
            ),
            COUNT(*) FILTER (WHERE f.is_operational_charge),
            CAST(
                COALESCE(SUM(f.line_value) FILTER (WHERE f.is_operational_charge), 0)
                AS DECIMAL(18, 4)
            ),
            COUNT(*) FILTER (WHERE f.disposition_class = 'cancellation_C_operational_other'),
            CAST(
                COALESCE(-SUM(f.line_value) FILTER (
                    WHERE f.disposition_class = 'cancellation_C_operational_other'
                ), 0) AS DECIMAL(18, 4)
            ),
            COUNT(*) FILTER (WHERE f.is_inventory_writeoff),
            COUNT(*) FILTER (
                WHERE f.is_zero_price AND NOT f.is_inventory_writeoff AND NOT f.is_test_record
            ),
            COUNT(*) FILTER (WHERE f.is_bad_debt_adjustment),
            COUNT(*) FILTER (WHERE f.is_test_record)
        FROM {prod_tbl} AS p
        LEFT JOIN {fact_tbl} AS f
          ON p.stock_code_canonical = f.stock_code_canonical
        GROUP BY 1
        ORDER BY 2 DESC, 1 ASC
        """
    ).fetchall()

    category_reconciliation = tuple(
        SkuCategoryAuditRow(
            stock_code_category=str(r[0]),
            sku_count=int(r[1]),
            merch_paid_lines=int(r[2]),
            merch_gms=_q4(r[3]),
            merch_cancel_lines=int(r[4]),
            merch_cancel_val=_q4(r[5]),
            oper_paid_lines=int(r[6]),
            oper_paid_val=_q4(r[7]),
            oper_cancel_lines=int(r[8]),
            oper_cancel_val=_q4(r[9]),
            zero_price_writeoff_lines=int(r[10]),
            zero_price_pos_lines=int(r[11]),
            bad_debt_lines=int(r[12]),
            test_lines=int(r[13]),
        )
        for r in cat_rows
    )

    total_skus = sum(r.sku_count for r in category_reconciliation)
    conf_skus = sum(
        r.sku_count
        for r in category_reconciliation
        if r.stock_code_category == "confirmed_merchandise"
    )
    non_merch_skus = total_skus - conf_skus

    sku_rows = conn.execute(
        f"""
        SELECT
            p.stock_code_canonical,
            p.canonical_merchandise_description,
            COUNT(*) FILTER (WHERE f.is_lens1_commercial) AS paid_lines,
            COUNT(DISTINCT f.invoice) FILTER (WHERE f.is_lens1_commercial) AS paid_orders,
            COALESCE(SUM(f.quantity) FILTER (WHERE f.is_lens1_commercial), 0) AS paid_units,
            CAST(
                COALESCE(SUM(f.line_value) FILTER (WHERE f.is_lens1_commercial), 0)
                AS DECIMAL(18, 4)
            ) AS gms,
            COUNT(*) FILTER (
                WHERE f.disposition_class = 'cancellation_C_merchandise'
            ) AS cancel_lines,
            COUNT(DISTINCT f.invoice) FILTER (
                WHERE f.disposition_class = 'cancellation_C_merchandise'
            ) AS cancel_invoices,
            COALESCE(
                -SUM(f.quantity) FILTER (
                    WHERE f.disposition_class = 'cancellation_C_merchandise'
                ),
                0,
            ) AS cancel_units,
            CAST(
                COALESCE(-SUM(f.line_value) FILTER (
                    WHERE f.disposition_class = 'cancellation_C_merchandise'
                ), 0) AS DECIMAL(18, 4)
            ) AS cancel_value,
            CAST(
                COALESCE(SUM(f.line_value) FILTER (
                    WHERE f.disposition_class = 'valid_paid_merchandise_unidentified'
                ), 0) AS DECIMAL(18, 4)
            ) AS guest_gms,
            COUNT(*) FILTER (WHERE f.is_inventory_writeoff) AS writeoff_lines
        FROM {prod_tbl} AS p
        LEFT JOIN {fact_tbl} AS f
          ON p.stock_code_canonical = f.stock_code_canonical
        WHERE p.stock_code_category = 'confirmed_merchandise'
        GROUP BY p.stock_code_canonical, p.canonical_merchandise_description
        ORDER BY gms DESC, p.stock_code_canonical ASC
        """
    ).fetchall()

    total_gms = _q4(sum((Decimal(str(r[5])) for r in sku_rows), Decimal("0")))
    total_cancel_val = _q4(sum((Decimal(str(r[9])) for r in sku_rows), Decimal("0")))
    merch_net = _q4(total_gms - total_cancel_val)

    all_perf = [_to_sku_perf_row(r, total_gms) for r in sku_rows]
    paid_skus = sum(1 for s in all_perf if s.paid_lines > 0)
    zero_paid_skus = conf_skus - paid_skus
    cancel_exposed_skus = sum(1 for s in all_perf if s.cancel_lines > 0)
    neg_net_skus = [s for s in all_perf if s.net_revenue < 0]

    # Top-2 extreme wholesale cancellation reversals ('23843', '23166')
    top2_cancel_val = _q4(
        sum((s.cancel_value for s in all_perf if s.stock_code in {"23843", "23166"}), Decimal("0"))
    )
    cancel_excl_top2 = _q4(total_cancel_val - top2_cancel_val)

    paid_only_perf = [s for s in all_perf if s.paid_lines > 0]
    sku_gms_gini = compute_gini([s.gms for s in paid_only_perf]) if paid_only_perf else None
    sku_unit_gini = compute_gini([s.paid_units for s in paid_only_perf]) if paid_only_perf else None
    sku_pareto = compute_pareto_tiers(
        [(s.gms, s.paid_lines) for s in paid_only_perf], (1, 5, 10, 20)
    )
    top10_sum = _q4(sum((s.gms for s in all_perf[:10]), Decimal("0")))
    top10_share = _q6(top10_sum / total_gms) if total_gms > 0 else None

    c_counts = conn.execute(
        f"""
        SELECT
            COUNT(*) FILTER (WHERE STARTS_WITH(invoice, 'C')),
            COUNT(DISTINCT invoice) FILTER (WHERE STARTS_WITH(invoice, 'C')),
            COUNT(DISTINCT invoice) FILTER (WHERE is_cancellation),
            COUNT(DISTINCT invoice) FILTER (
                WHERE disposition_class = 'cancellation_C_merchandise'
            ),
            COUNT(*) FILTER (WHERE is_inventory_writeoff)
        FROM {fact_tbl}
        """
    ).fetchone()
    assert c_counts is not None
    c_lines_cnt, c_inv_cnt, disp_c_inv_cnt, merch_c_inv_cnt, writeoff_cnt = (
        int(c_counts[0]),
        int(c_counts[1]),
        int(c_counts[2]),
        int(c_counts[3]),
        int(c_counts[4]),
    )

    vol_filtered = [s for s in all_perf if s.paid_lines >= min_lines and s.gms >= min_gms]
    vol_cancel_ranked = sorted(
        vol_filtered,
        key=lambda s: (
            s.cancel_to_gross_ratio if s.cancel_to_gross_ratio is not None else Decimal("-1"),
            s.cancel_value,
        ),
        reverse=True,
    )

    return ProductPerformanceCancellationReport(
        total_canonical_skus=total_skus,
        confirmed_merchandise_skus=conf_skus,
        paid_confirmed_merchandise_skus=paid_skus,
        cancel_or_zero_only_merchandise_skus=zero_paid_skus,
        cancellation_exposed_merchandise_skus=cancel_exposed_skus,
        negative_net_merchandise_skus=len(neg_net_skus),
        non_merchandise_canonical_skus=non_merch_skus,
        merchandise_gms=total_gms,
        merchandise_cancel_value=total_cancel_val,
        merchandise_net_revenue=merch_net,
        merchandise_cancel_to_gross_ratio=_q6(total_cancel_val / total_gms)
        if total_gms > 0
        else None,
        top2_wholesale_cancel_value=top2_cancel_val,
        top2_wholesale_cancel_share=_q6(top2_cancel_val / total_cancel_val)
        if total_cancel_val > 0
        else None,
        cancel_value_excl_top2=cancel_excl_top2,
        cancel_ratio_excl_top2=_q6(cancel_excl_top2 / total_gms) if total_gms > 0 else None,
        sku_gms_gini=sku_gms_gini,
        sku_unit_gini=sku_unit_gini,
        top_10_sku_gms_share=top10_share,
        sku_pareto_tiers=sku_pareto,
        category_reconciliation=category_reconciliation,
        top_revenue_skus=tuple(all_perf[:15]),
        top_unit_skus=tuple(
            sorted(all_perf, key=lambda s: (s.paid_units, s.gms), reverse=True)[:10]
        ),
        top_cancellation_skus=tuple(
            sorted(all_perf, key=lambda s: (s.cancel_value, s.cancel_lines), reverse=True)[:10]
        ),
        volume_filter_min_lines=min_lines,
        volume_filter_min_gms=min_gms,
        volume_filtered_sku_count=len(vol_filtered),
        top_volume_filtered_cancel_ratio_skus=tuple(vol_cancel_ranked[:15]),
        negative_net_skus_sample=tuple(sorted(neg_net_skus, key=lambda s: s.net_revenue)[:10]),
        terminology_limitation_note=(
            f"0 of {c_inv_cnt:,} C-prefixed invoices ({c_lines_cnt:,} C-prefixed lines; "
            f"{disp_c_inv_cnt:,} disposition C-invoices; {merch_c_inv_cnt:,} merchandise "
            f"C-invoices) link to an original invoice ID. Figures measure period/SKU cancellation "
            f"exposure and cancellation-to-gross-sales ratio (not attributed order return rates). "
            f"Zero-price inventory write-offs ({writeoff_cnt:,} lines) are tracked separately."
        ),
    )


def compute_statistical_tests_and_uncertainty(
    conn: duckdb.DuckDBPyConnection,
    *,
    seed: int = DEFAULT_BOOTSTRAP_SEED,
    resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES,
    min_sku_lines: int = DEFAULT_VOLUME_FILTER_MIN_LINES,
    min_sku_gms: Decimal = DEFAULT_VOLUME_FILTER_MIN_GMS,
) -> tuple[tuple[StatisticalHypothesisResult, ...], tuple[UncertaintyEstimateRow, ...]]:
    """Task 5.7: Question-driven non-parametric tests, effect sizes, CIs & BH FDR correction."""
    cust_tbl = qualify_table(conn, MART_CUSTOMER_LIFETIME_KPIS_TABLE)
    fact_tbl = qualify_table(conn, FACT_INVOICE_LINES_TABLE)
    daily_tbl = qualify_table(conn, MART_COMMERCIAL_DAILY_TABLE)
    cohort_tbl = qualify_table(conn, MART_COHORT_RETENTION_MONTHLY_TABLE)
    prod_tbl = qualify_table(conn, DIM_PRODUCT_TABLE)

    qual_data = conn.execute(
        f"""
        SELECT
            qualifying_paid_invoice_count,
            qualifying_paid_spend,
            customer_qualifying_aov,
            merchandise_cancellation_value,
            primary_qualifying_country,
            merchandise_cancellation_invoice_count
        FROM {cust_tbl}
        WHERE is_lens2_qualifying_customer
        ORDER BY customer_id
        """
    ).fetchall()

    repeat_aov = np.asarray(
        [float(r[2]) for r in qual_data if int(r[0]) >= 2 and r[2] is not None], dtype=np.float64
    )
    single_aov = np.asarray(
        [float(r[2]) for r in qual_data if int(r[0]) == 1 and r[2] is not None], dtype=np.float64
    )
    cancel_exp_spend = np.asarray(
        [float(r[1]) for r in qual_data if Decimal(str(r[3])) > 0], dtype=np.float64
    )
    no_cancel_spend = np.asarray(
        [float(r[1]) for r in qual_data if Decimal(str(r[3])) == 0], dtype=np.float64
    )
    uk_spend = np.asarray(
        [float(r[1]) for r in qual_data if r[4] == "United Kingdom"], dtype=np.float64
    )
    intl_spend = np.asarray(
        [float(r[1]) for r in qual_data if r[4] != "United Kingdom"], dtype=np.float64
    )

    # Order-grain invoice values (strictly avoiding line-grain inflation)
    order_vals = conn.execute(
        f"""
        SELECT
            is_customer_identified,
            CAST(SUM(line_value) AS DOUBLE) AS order_gms
        FROM {fact_tbl}
        WHERE is_lens1_commercial
        GROUP BY invoice, is_customer_identified
        """
    ).fetchall()
    ident_order_gms = np.asarray([float(r[1]) for r in order_vals if bool(r[0])], dtype=np.float64)
    guest_order_gms = np.asarray(
        [float(r[1]) for r in order_vals if not bool(r[0])], dtype=np.float64
    )

    # Family A: Non-parametric Mann-Whitney U comparisons + BH FDR
    family_a_specs = [
        (
            "H-A1",
            "Customer repeat buyers vs. single-order buyers differ in per-order basket size?",
            "Customer qualifying AOV distributions match across repeat and single-order accounts.",
            "Qualifying customer (customer_id grain)",
            "Repeat (>=2 orders)",
            "Single-order (=1 order)",
            "Excluded 90 non-qualifying identified IDs and NULL guest orders.",
            repeat_aov,
            single_aov,
            "Mann-Whitney U is rank-based and resists extreme right-skewness without normality.",
            "Tests stochastic dominance rather than equality of medians; observational only.",
            "median AOV (£)",
            seed,
        ),
        (
            "H-A2",
            "Do customers with recorded C-merchandise cancellations have higher gross paid spend?",
            "Qualifying spend distributions match across cancel-exposed vs. zero-cancel buyers.",
            "Qualifying customer (customer_id grain)",
            "Cancellation-exposed",
            "No C-cancellations",
            "Excluded 90 non-qualifying IDs (£1,406.1300 in non-qualifying cancellations).",
            cancel_exp_spend,
            no_cancel_spend,
            "Spend spans £2.95 to £580,987.04; Mann-Whitney handles extreme wholesale tails.",
            "Unlinked C-invoices accumulate with more orders (confounded by purchase frequency).",
            "median spend (£)",
            seed + 10,
        ),
        (
            "H-A3",
            "Does qualifying lifetime customer spend differ between UK and international buyers?",
            "Qualifying paid spend distributions match between UK and non-UK primary countries.",
            "Qualifying customer (customer_id grain)",
            "United Kingdom",
            "International (42 territories)",
            "Excluded NULL guest orders; compares UK vs. non-UK primary_qualifying_country.",
            uk_spend,
            intl_spend,
            "Skewed B2B wholesale tails (e.g., EIRE, Netherlands) require rank-based inference.",
            "International pools 42 heterogeneous markets (EIRE n=3 cannot be tested alone).",
            "median spend (£)",
            seed + 20,
        ),
        (
            "H-A4",
            "Do Lens 1 guest orders differ in basket value from Lens 2 identified orders?",
            "Order-level gross merchandise value distributions match for identified vs. guest.",
            "Commercial order (invoice grain; non-independent within customer_id)",
            "Identified (Lens 2) orders",
            "Unidentified guest orders",
            "Aggregated strictly to distinct invoice to remove within-invoice line clustering.",
            ident_order_gms,
            guest_order_gms,
            "Invoice aggregation removes line clustering and handles skewed baskets.",
            (
                "Identified invoices are repeated within customers (non-independent at customer "
                "grain), making invoice-level uncertainty potentially optimistic; observational."
            ),
            "median order GMS (£)",
            seed + 30,
        ),
    ]

    results: list[StatisticalHypothesisResult] = []
    raw_p_a: list[float | None] = []
    tmp_a = []
    for spec in family_a_specs:
        (
            hid,
            rq,
            h0,
            unit,
            ga,
            gb,
            excl,
            arr_a,
            arr_b,
            rationale,
            limits,
            est_lbl,
            s_off,
        ) = spec
        u, p, rb, ea, cal, cah, eb, cbl, cbh = _mann_whitney_comparison(
            arr_a, arr_b, seed=s_off, resamples=resamples, summary_stat="median"
        )
        raw_p_a.append(p)
        tmp_a.append((spec, u, p, rb, ea, cal, cah, eb, cbl, cbh))

    q_a = benjamini_hochberg_fdr(raw_p_a)
    for (spec, u, p, rb, ea, cal, cah, eb, cbl, cbh), qv in zip(tmp_a, q_a, strict=True):
        hid, rq, h0, unit, ga, gb, excl, arr_a, arr_b, rationale, limits, est_lbl, _ = spec
        interp = (
            f"Rank-biserial r={rb:+.3f}; {ga} {est_lbl}={ea:.2f} vs {gb}={eb:.2f}."
            if rb is not None and ea is not None and eb is not None
            else "Insufficient non-empty observations."
        )
        results.append(
            StatisticalHypothesisResult(
                hypothesis_id=hid,
                family="A_mann_whitney_distributions",
                research_question=rq,
                null_hypothesis=h0,
                observational_unit=unit,
                group_a_label=ga,
                group_b_label=gb,
                n_a=len(arr_a),
                n_b=len(arr_b),
                excluded_observations=excl,
                test_name="Mann-Whitney U (two-sided, asymptotic)",
                test_rationale=rationale,
                assumptions_and_limits=limits,
                statistic=u,
                p_value=p,
                fdr_q_value=qv,
                effect_size_name="rank_biserial_r",
                effect_size_value=rb,
                estimate_a_label=est_lbl,
                estimate_a=ea,
                ci_a_low=cal,
                ci_a_high=cah,
                estimate_b_label=est_lbl,
                estimate_b=eb,
                ci_b_low=cbl,
                ci_b_high=cbh,
                practical_interpretation=interp,
            )
        )

    # Family B: Kruskal-Wallis weekday open-day GMS (complete months, excluding Saturday n=1!)
    weekday_rows = conn.execute(
        f"""
        SELECT day_of_week, day_name, CAST(gross_merchandise_sales AS DOUBLE)
        FROM {daily_tbl}
        WHERE has_transactions
          AND calendar_date < DATE '2011-12-01'
          AND day_of_week != 6
        ORDER BY day_of_week, calendar_date
        """
    ).fetchall()
    by_dow: dict[int, list[float]] = {}
    dow_names: dict[int, str] = {}
    for dow, dname, gms_val in weekday_rows:
        d_int = int(dow)
        dow_names[d_int] = str(dname)
        by_dow.setdefault(d_int, []).append(float(gms_val))

    kw_groups = [np.asarray(vals, dtype=np.float64) for _, vals in sorted(by_dow.items()) if vals]
    if len(kw_groups) >= 2 and sum(len(g) for g in kw_groups) > len(kw_groups):
        # Verify non-constant values before kruskal
        flat = np.concatenate(kw_groups)
        if float(np.ptp(flat)) > 0.0:
            kw_res = stats.kruskal(*kw_groups)
            kw_stat = float(kw_res.statistic)
            kw_p = float(kw_res.pvalue)
            n_tot_days = int(len(flat))
            k_grp = len(kw_groups)
            eps_sq = max(0.0, (kw_stat - k_grp + 1.0) / max(1, n_tot_days - k_grp))
        else:
            kw_stat, kw_p, eps_sq, n_tot_days = 0.0, 1.0, 0.0, int(len(flat))
    else:
        kw_stat, kw_p, eps_sq, n_tot_days = None, None, None, 0

    thu_vals = np.asarray(by_dow.get(4, []), dtype=np.float64)
    sun_vals = np.asarray(by_dow.get(7, []), dtype=np.float64)
    thu_est, thu_l, thu_h = bootstrap_scalar_ci(
        thu_vals, "median", seed=seed + 40, resamples=resamples
    )
    sun_est, sun_l, sun_h = bootstrap_scalar_ci(
        sun_vals, "median", seed=seed + 41, resamples=resamples
    )
    results.append(
        StatisticalHypothesisResult(
            hypothesis_id="H-B1",
            family="B_weekday_seasonality",
            research_question="Does daily Lens 1 GMS differ across Mon-Fri and Sun open days?",
            null_hypothesis="Daily GMS distributions match across Mon-Fri and Sun full months.",
            observational_unit="Active trading day (calendar_date grain)",
            group_a_label="Thursday (peak weekday)",
            group_b_label="Sunday (weekend open day)",
            n_a=len(thu_vals),
            n_b=len(sun_vals),
            excluded_observations=(
                "Excluded 135 closure days, partial 2011-12 (8 days), and Saturday (n=1)."
            ),
            test_name="Kruskal-Wallis H omnibus test across 6 active weekdays",
            test_rationale=(
                "Daily GMS is skewed with bulk spikes; Saturday (n=1) excluded as insufficient."
            ),
            assumptions_and_limits=(
                f"Omnibus test on {n_tot_days} full-month trading days; establishes overall "
                "weekday distributional difference, not pairwise differences; ignores "
                "autocorrelation."
            ),
            statistic=kw_stat,
            p_value=kw_p,
            fdr_q_value=kw_p,
            effect_size_name="epsilon_squared",
            effect_size_value=eps_sq,
            estimate_a_label="Thursday median GMS (£)",
            estimate_a=thu_est,
            ci_a_low=thu_l,
            ci_a_high=thu_h,
            estimate_b_label="Sunday median GMS (£)",
            estimate_b=sun_est,
            ci_b_low=sun_l,
            ci_b_high=sun_h,
            practical_interpretation=(
                f"Omnibus epsilon^2={eps_sq:.3f}; overall weekday distributions differ "
                "(no pairwise post-hoc tests executed)."
                if eps_sq is not None
                else "Insufficient weekday trading days."
            ),
        )
    )

    # Family C: Proportions (Chi-square / Fisher exact + Wilson 95% CIs + BH FDR)
    uk_total = sum(1 for r in qual_data if r[4] == "United Kingdom")
    uk_rep = sum(1 for r in qual_data if r[4] == "United Kingdom" and int(r[0]) >= 2)
    intl_total = len(qual_data) - uk_total
    intl_rep = sum(1 for r in qual_data if r[4] != "United Kingdom" and int(r[0]) >= 2)

    rep_cnt = sum(1 for r in qual_data if int(r[0]) >= 2)
    rep_canc = sum(1 for r in qual_data if int(r[0]) >= 2 and int(r[5]) > 0)
    sgl_cnt = sum(1 for r in qual_data if int(r[0]) == 1)
    sgl_canc = sum(1 for r in qual_data if int(r[0]) == 1 and int(r[5]) > 0)

    # Cohort M1 retention 2010 true cohorts vs 2011 non-censored cohorts
    coh_m1 = conn.execute(
        f"""
        SELECT
            CASE WHEN cohort_year_month LIKE '2010-%' THEN '2010_cohorts' ELSE '2011_cohorts' END,
            COALESCE(SUM(retained_customers), 0),
            COALESCE(SUM(cohort_size), 0)
        FROM {cohort_tbl}
        WHERE period_index = 1
          AND cohort_year_month != '2009-12'
          AND NOT is_partial_period
        GROUP BY 1
        """
    ).fetchall()
    coh_map = {str(r[0]): (int(r[1]), int(r[2])) for r in coh_m1}
    c10_ret, c10_tot = coh_map.get("2010_cohorts", (0, 0))
    c11_ret, c11_tot = coh_map.get("2011_cohorts", (0, 0))

    prop_specs = [
        (
            "H-C1",
            "Does lifetime repeat-purchase rate differ between UK and international accounts?",
            "Repeat purchase proportions are equal in UK vs. international qualifying accounts.",
            "Qualifying customer (customer_id grain)",
            "United Kingdom",
            "International",
            "Excluded 90 non-qualifying IDs and NULL guests.",
            uk_rep,
            uk_total,
            intl_rep,
            intl_total,
            "Binary customer outcome; Fisher exact used if expected cell < 5.",
            "International buyers pool 42 countries with varying observation tenures.",
        ),
        (
            "H-C2",
            "Does cancellation prevalence (>=1 C-invoice) differ across repeat vs. single-order?",
            "Share of customers with >=1 merchandise C-invoice equals across frequency groups.",
            "Qualifying customer (customer_id grain)",
            "Repeat (>=2 orders)",
            "Single-order (=1 order)",
            "Excluded 90 non-qualifying IDs (cancelled without paid order).",
            rep_canc,
            rep_cnt,
            sgl_canc,
            sgl_cnt,
            "Tests binary exposure flag across two mutually exclusive customer groups.",
            "Exposure accumulates mechanically with order volume and span (non-causal).",
        ),
        (
            "H-C3",
            "Did Month-1 (M1) cohort retention change between 2010 and 2011 new cohorts?",
            "Weighted M1 retention proportions are equal for 2010 vs. 2011 full-month cohorts.",
            "Acquired qualifying customer (cohort member grain)",
            "2010 cohorts (Jan-Dec 2010)",
            "2011 cohorts (Jan-Oct 2011)",
            "Excluded left-censored 2009-12 and right-censored 2011-11 (M1 in Dec 2011).",
            c10_ret,
            c10_tot,
            c11_ret,
            c11_tot,
            "Proportions compared across cleanly uncensored cohorts.",
            (
                "Asymmetric calendar coverage: compares 12 2010 cohorts (Jan-Dec) vs. 10 "
                "2011 cohorts (Jan-Oct), creating seasonal mix asymmetry."
            ),
        ),
    ]

    raw_p_c: list[float | None] = []
    tmp_c = []
    for ps in prop_specs:
        tname, stat_c, p_c, diff_pp, pa, cal, cah, pb, cbl, cbh = _proportion_comparison(
            ps[7], ps[8], ps[9], ps[10]
        )
        raw_p_c.append(p_c)
        tmp_c.append((ps, tname, stat_c, p_c, diff_pp, pa, cal, cah, pb, cbl, cbh))

    q_c = benjamini_hochberg_fdr(raw_p_c)
    for (ps, tname, stat_c, p_c, diff_pp, pa, cal, cah, pb, cbl, cbh), qv in zip(
        tmp_c, q_c, strict=True
    ):
        hid, rq, h0, unit, ga, gb, excl, _, na, _, nb, rat, lim = ps
        interp = (
            f"Diff={diff_pp:+.4f} ({pa:.4f} vs {pb:.4f})."
            if diff_pp is not None and pa is not None and pb is not None
            else "Empty subgroup denominator."
        )
        results.append(
            StatisticalHypothesisResult(
                hypothesis_id=hid,
                family="C_proportions",
                research_question=rq,
                null_hypothesis=h0,
                observational_unit=unit,
                group_a_label=ga,
                group_b_label=gb,
                n_a=na,
                n_b=nb,
                excluded_observations=excl,
                test_name=tname,
                test_rationale=rat,
                assumptions_and_limits=lim,
                statistic=stat_c,
                p_value=p_c,
                fdr_q_value=qv,
                effect_size_name="proportion_diff_a_minus_b",
                effect_size_value=diff_pp,
                estimate_a_label="proportion_a",
                estimate_a=pa,
                ci_a_low=cal,
                ci_a_high=cah,
                estimate_b_label="proportion_b",
                estimate_b=pb,
                ci_b_low=cbl,
                ci_b_high=cbh,
                practical_interpretation=interp,
            )
        )

    # Family D: Spearman correlations with bootstrap 95% CIs + BH FDR
    pos_spend_rows = [r for r in qual_data if float(r[1]) > 0.0]
    freq_arr = np.asarray([float(r[0]) for r in pos_spend_rows], dtype=np.float64)
    c_ratio_arr = np.asarray([float(r[3]) / float(r[1]) for r in pos_spend_rows], dtype=np.float64)
    rho_c1, p_c1, l_c1, h_c1 = _spearman_with_ci(
        freq_arr, c_ratio_arr, seed=seed + 50, resamples=resamples
    )

    sku_corr_rows = conn.execute(
        f"""
        SELECT
            CAST(
                COALESCE(SUM(f.line_value) FILTER (WHERE f.is_lens1_commercial), 0) AS DOUBLE
            ) AS gms,
            CAST(
                COALESCE(-SUM(f.line_value) FILTER (
                    WHERE f.disposition_class = 'cancellation_C_merchandise'
                ), 0) AS DOUBLE
            ) AS cancel_val,
            COUNT(*) FILTER (WHERE f.is_lens1_commercial) AS paid_lines
        FROM {prod_tbl} AS p
        JOIN {fact_tbl} AS f ON p.stock_code_canonical = f.stock_code_canonical
        WHERE p.stock_code_category = 'confirmed_merchandise'
        GROUP BY p.stock_code_canonical
        HAVING COUNT(*) FILTER (WHERE f.is_lens1_commercial) >= ?
           AND SUM(f.line_value) FILTER (WHERE f.is_lens1_commercial) >= ?
        """,
        [min_sku_lines, float(min_sku_gms)],
    ).fetchall()
    sku_gms_arr = np.asarray([float(r[0]) for r in sku_corr_rows], dtype=np.float64)
    sku_cr_arr = np.asarray(
        [float(r[1]) / float(r[0]) if float(r[0]) > 0 else 0.0 for r in sku_corr_rows],
        dtype=np.float64,
    )
    rho_c2, p_c2, l_c2, h_c2 = _spearman_with_ci(
        sku_gms_arr, sku_cr_arr, seed=seed + 60, resamples=resamples
    )

    q_d = benjamini_hochberg_fdr([p_c1, p_c2])
    results.append(
        StatisticalHypothesisResult(
            hypothesis_id="H-D1",
            family="D_spearman_correlations",
            research_question=(
                "Does order frequency correlate monotonically with customer cancel-to-spend ratio?"
            ),
            null_hypothesis=(
                "Spearman rho between qualifying orders and cancel-to-spend ratio equals 0."
            ),
            observational_unit="Qualifying customer (customer_id grain)",
            group_a_label="qualifying_paid_invoice_count",
            group_b_label="cancel_value / qualifying_paid_spend",
            n_a=len(freq_arr),
            n_b=len(freq_arr),
            excluded_observations="Excluded 90 non-qualifying IDs and NULL guests.",
            test_name="Spearman rank correlation (with bootstrap 95% CI)",
            test_rationale=(
                "Heavy zero-inflation and discrete frequency ties prevent linear Pearson r."
            ),
            assumptions_and_limits=(
                "Unlinked C-invoices mean repeat buyers have more chances to record any C-invoice."
            ),
            statistic=rho_c1,
            p_value=p_c1,
            fdr_q_value=q_d[0],
            effect_size_name="spearman_rho",
            effect_size_value=rho_c1,
            estimate_a_label="spearman_rho",
            estimate_a=rho_c1,
            ci_a_low=l_c1,
            ci_a_high=h_c1,
            estimate_b_label="zero_reference",
            estimate_b=0.0,
            ci_b_low=None,
            ci_b_high=None,
            practical_interpretation=(
                f"Monotonic association rho={rho_c1:+.3f} (95% CI [{l_c1:+.3f}, {h_c1:+.3f}])."
                if rho_c1 is not None and l_c1 is not None and h_c1 is not None
                else "Insufficient variance for correlation."
            ),
        )
    )
    results.append(
        StatisticalHypothesisResult(
            hypothesis_id="H-D2",
            family="D_spearman_correlations",
            research_question=(
                "Among volume-filtered merchandise SKUs, does GMS correlate with cancel ratio?"
            ),
            null_hypothesis="Spearman rho between SKU GMS and cancel-to-gross ratio equals 0.",
            observational_unit=(f"Merchandise SKU (lines>={min_sku_lines}, GMS>={min_sku_gms})"),
            group_a_label="sku_gms",
            group_b_label="sku_cancel_value / sku_gms",
            n_a=len(sku_gms_arr),
            n_b=len(sku_gms_arr),
            excluded_observations=(
                "Excluded low-volume, cancel-only (14), and non-merchandise SKUs (395)."
            ),
            test_name="Spearman rank correlation (with bootstrap 95% CI)",
            test_rationale=(
                "Rank correlation avoids bulk reversal leverage while filtering tiny denominators."
            ),
            assumptions_and_limits=(
                "Sensitivity alters SKU coverage; C-invoices reflect exposure, not linked returns."
            ),
            statistic=rho_c2,
            p_value=p_c2,
            fdr_q_value=q_d[1],
            effect_size_name="spearman_rho",
            effect_size_value=rho_c2,
            estimate_a_label="spearman_rho",
            estimate_a=rho_c2,
            ci_a_low=l_c2,
            ci_a_high=h_c2,
            estimate_b_label="zero_reference",
            estimate_b=0.0,
            ci_b_low=None,
            ci_b_high=None,
            practical_interpretation=(
                f"Volume-filtered SKU rho={rho_c2:+.3f} (95% CI [{l_c2:+.3f}, {h_c2:+.3f}])."
                if rho_c2 is not None and l_c2 is not None and h_c2 is not None
                else "Insufficient volume-filtered SKUs."
            ),
        )
    )

    # Seeded uncertainty summary rows (Wilson + Bootstrap CIs)
    cust_spend_arr = np.asarray([float(r[1]) for r in qual_data], dtype=np.float64)
    sku_all_gms = np.asarray(
        [
            float(r[0])
            for r in conn.execute(
                f"""
                SELECT
                    CAST(
                        COALESCE(SUM(f.line_value) FILTER (WHERE f.is_lens1_commercial), 0)
                        AS DOUBLE
                    ) AS g
                FROM {prod_tbl} AS p
                JOIN {fact_tbl} AS f ON p.stock_code_canonical = f.stock_code_canonical
                WHERE p.stock_code_category = 'confirmed_merchandise'
                GROUP BY p.stock_code_canonical
                HAVING COUNT(*) FILTER (WHERE f.is_lens1_commercial) > 0
                """
            ).fetchall()
        ],
        dtype=np.float64,
    )

    rep_rate, rep_wl, rep_wh = wilson_interval(rep_cnt, len(qual_data))
    canc_prev, canc_wl, canc_wh = wilson_interval(
        sum(1 for r in qual_data if int(r[5]) > 0), len(qual_data)
    )
    cust_gini, cg_l, cg_h = bootstrap_scalar_ci(
        cust_spend_arr, "gini", seed=seed + 100, resamples=resamples
    )
    cust_t10, ct10_l, ct10_h = bootstrap_scalar_ci(
        cust_spend_arr, "top10_share", seed=seed + 101, resamples=resamples
    )
    sku_gini, sg_l, sg_h = bootstrap_scalar_ci(
        sku_all_gms, "gini", seed=seed + 102, resamples=resamples
    )
    sku_t10, st10_l, st10_h = bootstrap_scalar_ci(
        sku_all_gms, "top10_share", seed=seed + 103, resamples=resamples
    )

    unc_rows = (
        UncertaintyEstimateRow(
            metric_name="lifetime_repeat_purchase_rate",
            scope="Lens 2 qualifying customers",
            observational_unit="customer_id",
            sample_size=len(qual_data),
            method="Wilson score 95% CI",
            seed=None,
            resamples=None,
            point_estimate=rep_rate,
            ci_low=rep_wl,
            ci_high=rep_wh,
            notes="Exact binomial proportion (>=2 qualifying paid invoices).",
        ),
        UncertaintyEstimateRow(
            metric_name="customer_cancellation_exposure_rate",
            scope="Lens 2 qualifying customers",
            observational_unit="customer_id",
            sample_size=len(qual_data),
            method="Wilson score 95% CI",
            seed=None,
            resamples=None,
            point_estimate=canc_prev,
            ci_low=canc_wl,
            ci_high=canc_wh,
            notes="Share of qualifying customers with >=1 C-merchandise invoice.",
        ),
        UncertaintyEstimateRow(
            metric_name="customer_qualifying_spend_gini",
            scope="Lens 2 qualifying customers",
            observational_unit="customer_id",
            sample_size=len(cust_spend_arr),
            method="Seeded percentile bootstrap 95% CI",
            seed=seed + 100,
            resamples=resamples,
            point_estimate=cust_gini,
            ci_low=cg_l,
            ci_high=cg_h,
            notes="Resampled at customer_id grain.",
        ),
        UncertaintyEstimateRow(
            metric_name="customer_top_10pct_spend_share",
            scope="Lens 2 qualifying customers",
            observational_unit="customer_id",
            sample_size=len(cust_spend_arr),
            method="Seeded percentile bootstrap 95% CI",
            seed=seed + 101,
            resamples=resamples,
            point_estimate=cust_t10,
            ci_low=ct10_l,
            ci_high=ct10_h,
            notes="CEIL(0.10 * N) top customer head share.",
        ),
        UncertaintyEstimateRow(
            metric_name="sku_gross_merchandise_sales_gini",
            scope="Paid confirmed-merchandise SKUs (Lens 1)",
            observational_unit="stock_code_canonical",
            sample_size=len(sku_all_gms),
            method="Seeded percentile bootstrap 95% CI",
            seed=seed + 102,
            resamples=resamples,
            point_estimate=sku_gini,
            ci_low=sg_l,
            ci_high=sg_h,
            notes="Resampled at canonical SKU grain across paid confirmed merchandise.",
        ),
        UncertaintyEstimateRow(
            metric_name="sku_top_10pct_gms_share",
            scope="Paid confirmed-merchandise SKUs (Lens 1)",
            observational_unit="stock_code_canonical",
            sample_size=len(sku_all_gms),
            method="Seeded percentile bootstrap 95% CI",
            seed=seed + 103,
            resamples=resamples,
            point_estimate=sku_t10,
            ci_low=st10_l,
            ci_high=st10_h,
            notes="CEIL(0.10 * N) top SKU head share.",
        ),
    )

    return tuple(results), unc_rows


def run_phase5_batch2_analytics_on_connection(
    conn: duckdb.DuckDBPyConnection,
    *,
    seed: int = DEFAULT_BOOTSTRAP_SEED,
    resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES,
    min_sku_lines: int = DEFAULT_VOLUME_FILTER_MIN_LINES,
    min_sku_gms: Decimal = DEFAULT_VOLUME_FILTER_MIN_GMS,
) -> Phase5Batch2Report:
    """Execute read-only Phase 5 Batch 2 (Tasks 5.5–5.7) over existing Phase 3–5.1 warehouse."""
    _verify_batch2_prerequisites(conn)
    cust = compute_customer_behavior_and_concentration(conn)
    prod = compute_product_performance_and_cancellation(
        conn, min_lines=min_sku_lines, min_gms=min_sku_gms
    )
    stat_tests, unc_rows = compute_statistical_tests_and_uncertainty(
        conn,
        seed=seed,
        resamples=resamples,
        min_sku_lines=min_sku_lines,
        min_sku_gms=min_sku_gms,
    )
    return Phase5Batch2Report(
        customer_behavior=cust,
        product_performance=prod,
        statistical_tests=stat_tests,
        uncertainty_estimates=unc_rows,
        bootstrap_seed=seed,
        bootstrap_resamples=resamples,
    )


def run_phase5_batch2_analytics(
    duckdb_path: Path | str | None = None,
    *,
    seed: int = DEFAULT_BOOTSTRAP_SEED,
    resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES,
    min_sku_lines: int = DEFAULT_VOLUME_FILTER_MIN_LINES,
    min_sku_gms: Decimal = DEFAULT_VOLUME_FILTER_MIN_GMS,
    settings: Settings | None = None,
) -> Phase5Batch2Report:
    """Open DuckDB strictly read-only and execute Phase 5 Batch 2 (Tasks 5.5–5.7)."""
    cfg = settings or get_settings()
    with duckdb_connection(duckdb_path, read_only=True, settings=cfg) as conn:
        return run_phase5_batch2_analytics_on_connection(
            conn,
            seed=seed,
            resamples=resamples,
            min_sku_lines=min_sku_lines,
            min_sku_gms=min_sku_gms,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.pipeline.analytics_batch2",
        description="Execute reproducible read-only Phase 5 Batch 2 analytics (Tasks 5.5–5.7).",
    )
    parser.add_argument("--seed", type=int, default=DEFAULT_BOOTSTRAP_SEED)
    parser.add_argument("--resamples", type=int, default=DEFAULT_BOOTSTRAP_RESAMPLES)
    parser.add_argument("--json", action="store_true", help="Print full JSON report payload.")
    args = parser.parse_args(argv)

    rep = run_phase5_batch2_analytics(seed=args.seed, resamples=args.resamples)
    if args.json:
        from dataclasses import asdict

        print(json.dumps(asdict(rep), indent=2, default=str))
    else:
        print(
            f"[analytics_batch2] qual_custs={rep.customer_behavior.qualifying_customers} "
            f"cust_gini={rep.customer_behavior.customer_spend_gini} "
            f"conf_skus={rep.product_performance.confirmed_merchandise_skus} "
            f"sku_gini={rep.product_performance.sku_gms_gini} "
            f"tests={len(rep.statistical_tests)} unc={len(rep.uncertainty_estimates)}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
