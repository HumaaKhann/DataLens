"""Phase 6, Batch 1 (Tasks 6.1–6.3): 90-day inactivity target, temporal splits & PIT features."""

from __future__ import annotations

import argparse
import json
import statistics
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import duckdb

from backend.core.config import Settings, get_settings
from backend.core.db import duckdb_connection
from backend.pipeline.cleaning import CleaningError, qualify_table
from backend.pipeline.core import CORE_REFRESH_RUNS_TABLE, FACT_INVOICE_LINES_TABLE

OUTCOME_WINDOW_DAYS = 90
MIN_RECOMMENDED_HISTORY_DAYS = 365
DEFAULT_WINDOW_STEP_DAYS = OUTCOME_WINDOW_DAYS + 1  # 91 days -> 0-day label overlap

_D4 = Decimal("0.0001")
_D6 = Decimal("0.000001")

IMPLEMENTED_FEATURE_NAMES: tuple[str, ...] = (
    "recency_days",
    "tenure_days",
    "active_span_days",
    "is_left_censored_2009_12",
    "is_mature_90d_history",
    "prior_qualifying_orders",
    "prior_qualifying_lines",
    "prior_qualifying_units",
    "prior_distinct_skus",
    "prior_qualifying_spend",
    "prior_aov",
    "prior_order_frequency_per_30d",
    "is_repeat_customer_as_of",
    "orders_last_30d",
    "orders_last_90d",
    "orders_last_180d",
    "orders_last_365d",
    "spend_last_30d",
    "spend_last_90d",
    "spend_last_180d",
    "spend_last_365d",
    "orders_prev_90d",
    "spend_prev_90d",
    "spend_trend_90d_delta",
    "spend_trend_90d_ratio",
    "gap_count",
    "gap_mean_days",
    "gap_median_days",
    "gap_std_days",
    "gap_min_days",
    "gap_max_days",
    "recency_to_median_gap_ratio",
    "prior_merch_cancel_invoices",
    "prior_merch_cancel_value",
    "prior_cancel_to_spend_ratio",
    "prior_primary_country",
    "is_uk_primary_as_of",
)


class IncompleteOutcomeWindowError(CleaningError):
    """Raised when an observation snapshot lacks a complete 90-day future window or history."""

    category = "incomplete_outcome_window"


def _q4(value: Decimal | int | float | str) -> Decimal:
    return Decimal(str(value)).quantize(_D4, rounding=ROUND_HALF_UP)


def _q6(value: Decimal | int | float | str) -> Decimal:
    return Decimal(str(value)).quantize(_D6, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class SnapshotWindowSpec:
    """Single chronological observation snapshot with strictly separated history and label range."""

    snapshot_id: str
    split_role: str  # "train" | "validation" | "holdout_test" | custom
    snapshot_index: int
    as_of_date: date
    history_start_date: date
    history_days_available: int
    outcome_start_date: date  # as_of_date + 1 day
    outcome_end_date: date  # as_of_date + 90 days


@dataclass(frozen=True)
class TemporalEvaluationPlan:
    """Reproducible chronological evaluation schedule anchored to dataset completeness bounds."""

    dataset_min_date: date
    dataset_max_date: date
    dataset_max_timestamp: datetime
    last_complete_calendar_date: date
    final_day_is_partial: bool
    outcome_window_days: int
    min_history_days_required: int
    snapshots: tuple[SnapshotWindowSpec, ...]
    max_adjacent_outcome_overlap_days: int
    cross_split_leakage_free: bool
    limitation_note: str


@dataclass(frozen=True)
class CustomerFeatureTargetRow:
    """Point-in-time customer observation at (customer_id, as_of_date) grain."""

    customer_id: int
    as_of_date: date
    snapshot_id: str
    split_role: str
    snapshot_index: int
    outcome_start_date: date
    outcome_end_date: date
    # Target (Tasks 6.1): 1 = no qualifying paid purchase in (as_of_date, as_of_date + 90d]
    target_inactive_90d: int
    future_90d_qualifying_orders: int
    # Point-in-time features (Task 6.3): derived strictly from calendar_date <= as_of_date
    recency_days: int
    tenure_days: int
    active_span_days: int
    is_left_censored_2009_12: bool
    is_mature_90d_history: bool
    prior_qualifying_orders: int
    prior_qualifying_lines: int
    prior_qualifying_units: int
    prior_distinct_skus: int
    prior_qualifying_spend: Decimal
    prior_aov: Decimal
    prior_order_frequency_per_30d: Decimal
    is_repeat_customer_as_of: bool
    orders_last_30d: int
    orders_last_90d: int
    orders_last_180d: int
    orders_last_365d: int
    spend_last_30d: Decimal
    spend_last_90d: Decimal
    spend_last_180d: Decimal
    spend_last_365d: Decimal
    orders_prev_90d: int
    spend_prev_90d: Decimal
    spend_trend_90d_delta: Decimal
    spend_trend_90d_ratio: Decimal | None
    gap_count: int
    gap_mean_days: float | None
    gap_median_days: float | None
    gap_std_days: float | None
    gap_min_days: float | None
    gap_max_days: float | None
    recency_to_median_gap_ratio: float | None
    prior_merch_cancel_invoices: int
    prior_merch_cancel_value: Decimal
    prior_cancel_to_spend_ratio: Decimal | None
    prior_primary_country: str | None
    is_uk_primary_as_of: bool


@dataclass(frozen=True)
class SnapshotSummary:
    """Population, class balance, and eligibility diagnostics for one observation snapshot."""

    snapshot_id: str
    split_role: str
    as_of_date: date
    outcome_start_date: date
    outcome_end_date: date
    eligible_customers: int
    excluded_no_prior_purchase_customers: int
    inactive_90d_count: int
    active_90d_count: int
    inactivity_rate: Decimal | None
    eligible_ge2_prior: int
    inactive_90d_ge2_prior: int
    inactivity_rate_ge2_prior: Decimal | None
    eligible_eq1_prior: int
    inactive_90d_eq1_prior: int
    inactivity_rate_eq1_prior: Decimal | None


@dataclass(frozen=True)
class Phase6Batch1Result:
    """Consolidated verified Phase 6 Batch 1 result covering Tasks 6.1–6.3."""

    evaluation_plan: TemporalEvaluationPlan
    snapshot_summaries: tuple[SnapshotSummary, ...]
    rows: tuple[CustomerFeatureTargetRow, ...]
    total_panel_rows: int
    unique_customers_across_panel: int
    repeated_customers_across_snapshots: int
    feature_names: tuple[str, ...]


def _verify_core_ready(conn: duckdb.DuckDBPyConnection) -> None:
    runs_tbl = qualify_table(conn, CORE_REFRESH_RUNS_TABLE)
    fact_tbl = qualify_table(conn, FACT_INVOICE_LINES_TABLE)
    try:
        latest = conn.execute(
            f"SELECT status FROM {runs_tbl} "
            "ORDER BY started_at_utc DESC, core_refresh_run_id DESC LIMIT 1"
        ).fetchone()
        cnt = conn.execute(f"SELECT COUNT(*) FROM {fact_tbl}").fetchone()
    except duckdb.Error as exc:
        raise IncompleteOutcomeWindowError(f"Core warehouse tables unavailable: {exc}") from exc

    if latest is None or str(latest[0]) != "succeeded":
        raise IncompleteOutcomeWindowError("No succeeded core warehouse refresh found.")
    if cnt is None or int(cnt[0]) == 0:
        raise IncompleteOutcomeWindowError("core.fact_invoice_lines is empty.")


def get_complete_date_bounds(
    conn: duckdb.DuckDBPyConnection,
) -> tuple[date, date, datetime, date, bool]:
    """Return (min_date, max_date, max_timestamp, last_complete_date, final_day_is_partial)."""
    _verify_core_ready(conn)
    fact_tbl = qualify_table(conn, FACT_INVOICE_LINES_TABLE)
    row = conn.execute(
        f"SELECT MIN(calendar_date), MAX(calendar_date), MAX(invoice_date) FROM {fact_tbl}"
    ).fetchone()
    assert row is not None and row[0] is not None and row[1] is not None and row[2] is not None
    min_dt: date = (
        row[0] if isinstance(row[0], date) and not isinstance(row[0], datetime) else row[0].date()
    )
    max_dt: date = (
        row[1] if isinstance(row[1], date) and not isinstance(row[1], datetime) else row[1].date()
    )
    max_ts: datetime = row[2]
    final_partial = max_ts.time() < time(23, 59, 59)
    last_complete = max_dt - timedelta(days=1) if final_partial else max_dt
    return min_dt, max_dt, max_ts, last_complete, final_partial


def validate_snapshot_window(
    as_of_date: date,
    min_date: date,
    last_complete_date: date,
    *,
    outcome_days: int = OUTCOME_WINDOW_DAYS,
) -> tuple[date, date]:
    """Verify snapshot has both prior calendar support and a full 90-day future outcome window."""
    if outcome_days <= 0:
        raise ValueError(f"outcome_days must be positive, got {outcome_days}")
    if as_of_date < min_date:
        raise IncompleteOutcomeWindowError(
            f"Observation date {as_of_date} precedes dataset start date {min_date}."
        )
    outcome_start = as_of_date + timedelta(days=1)
    outcome_end = as_of_date + timedelta(days=outcome_days)
    if outcome_end > last_complete_date:
        raise IncompleteOutcomeWindowError(
            f"Observation date {as_of_date} requires complete data through {outcome_end}, "
            f"exceeding last complete dataset date {last_complete_date}."
        )
    return outcome_start, outcome_end


def design_chronological_windows(
    conn: duckdb.DuckDBPyConnection,
    *,
    min_history_days: int = MIN_RECOMMENDED_HISTORY_DAYS,
    outcome_days: int = OUTCOME_WINDOW_DAYS,
    step_days: int = DEFAULT_WINDOW_STEP_DAYS,
) -> TemporalEvaluationPlan:
    """Derive reproducible, non-overlapping chronological train/validation/holdout snapshots."""
    min_dt, max_dt, max_ts, last_complete, final_partial = get_complete_date_bounds(conn)
    latest_valid_as_of = last_complete - timedelta(days=outcome_days)
    if latest_valid_as_of < min_dt or (latest_valid_as_of - min_dt).days + 1 < min_history_days:
        raise IncompleteOutcomeWindowError(
            f"Dataset span [{min_dt}, {last_complete}] cannot support >= {min_history_days}d "
            f"history plus a complete {outcome_days}d future outcome window."
        )
    if step_days < outcome_days + 1:
        raise ValueError(
            f"step_days ({step_days}) must be >= outcome_days + 1 ({outcome_days + 1}) "
            "to guarantee zero outcome-window overlap."
        )

    anchors_desc: list[date] = []
    cur = latest_valid_as_of
    while (cur - min_dt).days + 1 >= min_history_days:
        anchors_desc.append(cur)
        cur = cur - timedelta(days=step_days)
    anchors = sorted(anchors_desc)

    if len(anchors) < 3:
        raise IncompleteOutcomeWindowError(
            f"Only {len(anchors)} non-overlapping snapshots fit; at least 3 needed for "
            "train/validation/holdout chronology."
        )

    snapshots: list[SnapshotWindowSpec] = []
    for idx, snap_dt in enumerate(anchors):
        out_start, out_end = validate_snapshot_window(
            snap_dt, min_dt, last_complete, outcome_days=outcome_days
        )
        if idx == len(anchors) - 1:
            role = "holdout_test"
        elif idx == len(anchors) - 2:
            role = "validation"
        else:
            role = "train"
        snapshots.append(
            SnapshotWindowSpec(
                snapshot_id=f"T{idx + 1}_{snap_dt.isoformat()}",
                split_role=role,
                snapshot_index=idx + 1,
                as_of_date=snap_dt,
                history_start_date=min_dt,
                history_days_available=(snap_dt - min_dt).days + 1,
                outcome_start_date=out_start,
                outcome_end_date=out_end,
            )
        )

    max_overlap = 0
    for prev, nxt in zip(snapshots[:-1], snapshots[1:], strict=True):
        overlap = (prev.outcome_end_date - nxt.outcome_start_date).days + 1
        max_overlap = max(max_overlap, max(0, overlap))

    return TemporalEvaluationPlan(
        dataset_min_date=min_dt,
        dataset_max_date=max_dt,
        dataset_max_timestamp=max_ts,
        last_complete_calendar_date=last_complete,
        final_day_is_partial=final_partial,
        outcome_window_days=outcome_days,
        min_history_days_required=min_history_days,
        snapshots=tuple(snapshots),
        max_adjacent_outcome_overlap_days=max_overlap,
        cross_split_leakage_free=(max_overlap == 0),
        limitation_note=(
            "Dataset begins mid-operation on 2009-12-01 (left-censored launch cohort) and ends at "
            "2011-12-09 12:50:00 (partial final day excluded -> last complete day 2011-12-08). "
            "Non-overlapping 91-day steps yield 4 snapshots with >=365d history; same customers "
            "reappear across snapshots, requiring customer-clustered evaluation later."
        ),
    )


def build_snapshot_features_and_targets_on_connection(
    conn: duckdb.DuckDBPyConnection,
    as_of_date: date,
    *,
    snapshot_id: str | None = None,
    split_role: str = "unspecified",
    snapshot_index: int = 1,
    outcome_days: int = OUTCOME_WINDOW_DAYS,
) -> tuple[list[CustomerFeatureTargetRow], SnapshotSummary]:
    """Compute strictly leakage-free point-in-time features and 90-day labels for one snapshot."""
    min_dt, _max_dt, _max_ts, last_complete, _partial = get_complete_date_bounds(conn)
    out_start, out_end = validate_snapshot_window(
        as_of_date, min_dt, last_complete, outcome_days=outcome_days
    )
    snap_id = snapshot_id or f"S_{as_of_date.isoformat()}"
    fact_tbl = qualify_table(conn, FACT_INVOICE_LINES_TABLE)

    w30 = as_of_date - timedelta(days=29)
    w90 = as_of_date - timedelta(days=89)
    w180 = as_of_date - timedelta(days=179)
    w365 = as_of_date - timedelta(days=364)
    prev90_end = as_of_date - timedelta(days=90)

    # 1. Historical Lens 2 + cancellation + country metrics strictly for calendar_date <= as_of_date
    hist_rows = conn.execute(
        f"""
        WITH identified_hist AS (
            SELECT
                customer_id,
                invoice,
                stock_code_canonical,
                quantity,
                line_value,
                calendar_date,
                country,
                is_lens2_qualifying_purchase,
                disposition_class
            FROM {fact_tbl}
            WHERE customer_id IS NOT NULL
              AND calendar_date <= ?
        ),
        country_spend AS (
            SELECT
                customer_id,
                country,
                SUM(line_value) AS country_spend_amt,
                COUNT(*) AS country_lines
            FROM identified_hist
            WHERE is_lens2_qualifying_purchase
            GROUP BY customer_id, country
        ),
        primary_country AS (
            SELECT
                customer_id,
                country AS prior_primary_country
            FROM (
                SELECT
                    customer_id,
                    country,
                    ROW_NUMBER() OVER (
                        PARTITION BY customer_id
                        ORDER BY country_spend_amt DESC, country_lines DESC, country ASC
                    ) AS rn
                FROM country_spend
            )
            WHERE rn = 1
        )
        SELECT
            h.customer_id,
            MIN(h.calendar_date) FILTER (WHERE h.is_lens2_qualifying_purchase) AS first_q_date,
            MAX(h.calendar_date) FILTER (WHERE h.is_lens2_qualifying_purchase) AS last_q_date,
            COUNT(DISTINCT h.invoice) FILTER (WHERE h.is_lens2_qualifying_purchase) AS q_orders,
            COUNT(*) FILTER (WHERE h.is_lens2_qualifying_purchase) AS q_lines,
            COALESCE(SUM(h.quantity) FILTER (WHERE h.is_lens2_qualifying_purchase), 0) AS q_units,
            COUNT(DISTINCT h.stock_code_canonical) FILTER (
                WHERE h.is_lens2_qualifying_purchase
            ) AS q_skus,
            CAST(
                COALESCE(SUM(h.line_value) FILTER (WHERE h.is_lens2_qualifying_purchase), 0)
                AS DECIMAL(18, 4)
            ) AS q_spend,
            COUNT(DISTINCT h.invoice) FILTER (
                WHERE h.is_lens2_qualifying_purchase AND h.calendar_date >= ?
            ) AS o30,
            COUNT(DISTINCT h.invoice) FILTER (
                WHERE h.is_lens2_qualifying_purchase AND h.calendar_date >= ?
            ) AS o90,
            COUNT(DISTINCT h.invoice) FILTER (
                WHERE h.is_lens2_qualifying_purchase AND h.calendar_date >= ?
            ) AS o180,
            COUNT(DISTINCT h.invoice) FILTER (
                WHERE h.is_lens2_qualifying_purchase AND h.calendar_date >= ?
            ) AS o365,
            CAST(
                COALESCE(
                    SUM(h.line_value) FILTER (
                        WHERE h.is_lens2_qualifying_purchase AND h.calendar_date >= ?
                    ),
                    0
                ) AS DECIMAL(18, 4)
            ) AS s30,
            CAST(
                COALESCE(
                    SUM(h.line_value) FILTER (
                        WHERE h.is_lens2_qualifying_purchase AND h.calendar_date >= ?
                    ),
                    0
                ) AS DECIMAL(18, 4)
            ) AS s90,
            CAST(
                COALESCE(
                    SUM(h.line_value) FILTER (
                        WHERE h.is_lens2_qualifying_purchase AND h.calendar_date >= ?
                    ),
                    0
                ) AS DECIMAL(18, 4)
            ) AS s180,
            CAST(
                COALESCE(
                    SUM(h.line_value) FILTER (
                        WHERE h.is_lens2_qualifying_purchase AND h.calendar_date >= ?
                    ),
                    0
                ) AS DECIMAL(18, 4)
            ) AS s365,
            COUNT(DISTINCT h.invoice) FILTER (
                WHERE h.is_lens2_qualifying_purchase
                  AND h.calendar_date BETWEEN ? AND ?
            ) AS o_prev90,
            CAST(
                COALESCE(
                    SUM(h.line_value) FILTER (
                        WHERE h.is_lens2_qualifying_purchase
                          AND h.calendar_date BETWEEN ? AND ?
                    ),
                    0
                ) AS DECIMAL(18, 4)
            ) AS s_prev90,
            COUNT(DISTINCT h.invoice) FILTER (
                WHERE h.disposition_class = 'cancellation_C_merchandise'
            ) AS cancel_inv,
            CAST(
                COALESCE(
                    -SUM(h.line_value) FILTER (
                        WHERE h.disposition_class = 'cancellation_C_merchandise'
                    ),
                    0
                ) AS DECIMAL(18, 4)
            ) AS cancel_val,
            MAX(pc.prior_primary_country) AS prior_primary_country
        FROM identified_hist AS h
        LEFT JOIN primary_country AS pc
          ON h.customer_id = pc.customer_id
        GROUP BY h.customer_id
        ORDER BY h.customer_id
        """,
        [
            as_of_date,
            w30,
            w90,
            w180,
            w365,
            w30,
            w90,
            w180,
            w365,
            w180,
            prev90_end,
            w180,
            prev90_end,
        ],
    ).fetchall()

    # 2. Historical inter-purchase gaps strictly from qualifying orders <= as_of_date.
    gap_rows = conn.execute(
        f"""
        WITH hist_inv AS (
            SELECT DISTINCT
                customer_id,
                invoice,
                invoice_event_timestamp
            FROM {fact_tbl}
            WHERE is_lens2_qualifying_purchase
              AND customer_id IS NOT NULL
              AND calendar_date <= ?
        ),
        gaps AS (
            SELECT
                customer_id,
                DATE_DIFF(
                    'second',
                    LAG(invoice_event_timestamp) OVER (
                        PARTITION BY customer_id ORDER BY invoice_event_timestamp, invoice
                    ),
                    invoice_event_timestamp
                ) / 86400.0 AS gap_days
            FROM hist_inv
        )
        SELECT customer_id, gap_days
        FROM gaps
        WHERE gap_days IS NOT NULL
        ORDER BY customer_id
        """,
        [as_of_date],
    ).fetchall()
    gaps_by_cust: dict[int, list[float]] = {}
    for cid, g_days in gap_rows:
        gaps_by_cust.setdefault(int(cid), []).append(float(g_days))

    # 3. Future outcome counts strictly inside (as_of_date, as_of_date + 90 days].
    future_rows = conn.execute(
        f"""
        SELECT
            customer_id,
            COUNT(DISTINCT invoice) AS future_90d_orders
        FROM {fact_tbl}
        WHERE is_lens2_qualifying_purchase
          AND customer_id IS NOT NULL
          AND calendar_date >= ?
          AND calendar_date <= ?
        GROUP BY customer_id
        """,
        [out_start, out_end],
    ).fetchall()
    future_map = {int(cid): int(cnt) for cid, cnt in future_rows}

    all_identified_in_fact = conn.execute(
        f"SELECT COUNT(DISTINCT customer_id) FROM {fact_tbl} WHERE customer_id IS NOT NULL"
    ).fetchone()
    total_identified = int(all_identified_in_fact[0]) if all_identified_in_fact else 0

    rows: list[CustomerFeatureTargetRow] = []
    for rec in hist_rows:
        q_orders = int(rec[3])
        if q_orders < 1:
            continue
        cid = int(rec[0])
        first_q_date: date = rec[1] if not isinstance(rec[1], datetime) else rec[1].date()
        last_q_date: date = rec[2] if not isinstance(rec[2], datetime) else rec[2].date()
        q_spend = _q4(rec[7])
        recency = (as_of_date - last_q_date).days
        tenure = (as_of_date - first_q_date).days
        active_span = (last_q_date - first_q_date).days

        s90 = _q4(rec[13])
        s_prev90 = _q4(rec[17])
        trend_delta = _q4(s90 - s_prev90)
        trend_ratio = _q6(s90 / s_prev90) if s_prev90 > 0 else None

        c_gaps = gaps_by_cust.get(cid, [])
        g_cnt = len(c_gaps)
        g_mean = round(sum(c_gaps) / g_cnt, 4) if g_cnt >= 1 else None
        g_med = round(statistics.median(c_gaps), 4) if g_cnt >= 1 else None
        g_std = round(statistics.stdev(c_gaps), 4) if g_cnt >= 2 else None
        g_min = round(min(c_gaps), 4) if g_cnt >= 1 else None
        g_max = round(max(c_gaps), 4) if g_cnt >= 1 else None
        rec_ratio = round(recency / g_med, 4) if g_med is not None and g_med > 0.0 else None

        cancel_val = _q4(rec[19])
        cancel_ratio = _q6(cancel_val / q_spend) if q_spend > 0 else None
        prim_country = None if rec[20] is None else str(rec[20])

        fut_orders = future_map.get(cid, 0)
        inactive_flag = 1 if fut_orders == 0 else 0

        rows.append(
            CustomerFeatureTargetRow(
                customer_id=cid,
                as_of_date=as_of_date,
                snapshot_id=snap_id,
                split_role=split_role,
                snapshot_index=snapshot_index,
                outcome_start_date=out_start,
                outcome_end_date=out_end,
                target_inactive_90d=inactive_flag,
                future_90d_qualifying_orders=fut_orders,
                recency_days=recency,
                tenure_days=tenure,
                active_span_days=active_span,
                is_left_censored_2009_12=(first_q_date.year == 2009 and first_q_date.month == 12),
                is_mature_90d_history=(tenure >= 90),
                prior_qualifying_orders=q_orders,
                prior_qualifying_lines=int(rec[4]),
                prior_qualifying_units=int(rec[5]),
                prior_distinct_skus=int(rec[6]),
                prior_qualifying_spend=q_spend,
                prior_aov=_q4(q_spend / Decimal(q_orders)),
                prior_order_frequency_per_30d=_q6(
                    (Decimal(q_orders) * Decimal(30)) / Decimal(max(1, tenure + 1))
                ),
                is_repeat_customer_as_of=(q_orders >= 2),
                orders_last_30d=int(rec[8]),
                orders_last_90d=int(rec[9]),
                orders_last_180d=int(rec[10]),
                orders_last_365d=int(rec[11]),
                spend_last_30d=_q4(rec[12]),
                spend_last_90d=s90,
                spend_last_180d=_q4(rec[14]),
                spend_last_365d=_q4(rec[15]),
                orders_prev_90d=int(rec[16]),
                spend_prev_90d=s_prev90,
                spend_trend_90d_delta=trend_delta,
                spend_trend_90d_ratio=trend_ratio,
                gap_count=g_cnt,
                gap_mean_days=g_mean,
                gap_median_days=g_med,
                gap_std_days=g_std,
                gap_min_days=g_min,
                gap_max_days=g_max,
                recency_to_median_gap_ratio=rec_ratio,
                prior_merch_cancel_invoices=int(rec[18]),
                prior_merch_cancel_value=cancel_val,
                prior_cancel_to_spend_ratio=cancel_ratio,
                prior_primary_country=prim_country,
                is_uk_primary_as_of=(prim_country == "United Kingdom"),
            )
        )

    elig = len(rows)
    inact = sum(r.target_inactive_90d for r in rows)
    ge2 = [r for r in rows if r.prior_qualifying_orders >= 2]
    eq1 = [r for r in rows if r.prior_qualifying_orders == 1]
    inact_ge2 = sum(r.target_inactive_90d for r in ge2)
    inact_eq1 = sum(r.target_inactive_90d for r in eq1)

    summary = SnapshotSummary(
        snapshot_id=snap_id,
        split_role=split_role,
        as_of_date=as_of_date,
        outcome_start_date=out_start,
        outcome_end_date=out_end,
        eligible_customers=elig,
        excluded_no_prior_purchase_customers=max(0, total_identified - elig),
        inactive_90d_count=inact,
        active_90d_count=elig - inact,
        inactivity_rate=_q6(Decimal(inact) / Decimal(elig)) if elig > 0 else None,
        eligible_ge2_prior=len(ge2),
        inactive_90d_ge2_prior=inact_ge2,
        inactivity_rate_ge2_prior=_q6(Decimal(inact_ge2) / Decimal(len(ge2))) if ge2 else None,
        eligible_eq1_prior=len(eq1),
        inactive_90d_eq1_prior=inact_eq1,
        inactivity_rate_eq1_prior=_q6(Decimal(inact_eq1) / Decimal(len(eq1))) if eq1 else None,
    )
    return rows, summary


def build_temporal_dataset_on_connection(
    conn: duckdb.DuckDBPyConnection,
    *,
    min_history_days: int = MIN_RECOMMENDED_HISTORY_DAYS,
    outcome_days: int = OUTCOME_WINDOW_DAYS,
    step_days: int = DEFAULT_WINDOW_STEP_DAYS,
) -> Phase6Batch1Result:
    """Construct complete non-overlapping temporal panel features & targets across snapshots."""
    plan = design_chronological_windows(
        conn,
        min_history_days=min_history_days,
        outcome_days=outcome_days,
        step_days=step_days,
    )
    all_rows: list[CustomerFeatureTargetRow] = []
    summaries: list[SnapshotSummary] = []
    appearances: dict[int, int] = {}

    for snap in plan.snapshots:
        snap_rows, snap_sum = build_snapshot_features_and_targets_on_connection(
            conn,
            snap.as_of_date,
            snapshot_id=snap.snapshot_id,
            split_role=snap.split_role,
            snapshot_index=snap.snapshot_index,
            outcome_days=outcome_days,
        )
        all_rows.extend(snap_rows)
        summaries.append(snap_sum)
        for row in snap_rows:
            appearances[row.customer_id] = appearances.get(row.customer_id, 0) + 1

    return Phase6Batch1Result(
        evaluation_plan=plan,
        snapshot_summaries=tuple(summaries),
        rows=tuple(all_rows),
        total_panel_rows=len(all_rows),
        unique_customers_across_panel=len(appearances),
        repeated_customers_across_snapshots=sum(1 for cnt in appearances.values() if cnt >= 2),
        feature_names=IMPLEMENTED_FEATURE_NAMES,
    )


def run_phase6_batch1_pipeline(
    duckdb_path: Path | str | None = None,
    *,
    min_history_days: int = MIN_RECOMMENDED_HISTORY_DAYS,
    outcome_days: int = OUTCOME_WINDOW_DAYS,
    step_days: int = DEFAULT_WINDOW_STEP_DAYS,
    settings: Settings | None = None,
) -> Phase6Batch1Result:
    """Open DuckDB read-only and build Phase 6 Batch 1 targets, windows & PIT features."""
    cfg = settings or get_settings()
    with duckdb_connection(duckdb_path, read_only=True, settings=cfg) as conn:
        return build_temporal_dataset_on_connection(
            conn,
            min_history_days=min_history_days,
            outcome_days=outcome_days,
            step_days=step_days,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.pipeline.features",
        description=(
            "Build Phase 6 Batch 1 90-day inactivity targets, temporal splits & PIT features."
        ),
    )
    parser.add_argument("--json", action="store_true", help="Print plan & summary metrics as JSON.")
    args = parser.parse_args(argv)

    res = run_phase6_batch1_pipeline()
    if args.json:
        payload = {
            "evaluation_plan": asdict(res.evaluation_plan),
            "snapshot_summaries": [asdict(s) for s in res.snapshot_summaries],
            "total_panel_rows": res.total_panel_rows,
            "unique_customers_across_panel": res.unique_customers_across_panel,
            "repeated_customers_across_snapshots": res.repeated_customers_across_snapshots,
            "feature_names": list(res.feature_names),
        }
        print(json.dumps(payload, indent=2, default=str))
    else:
        print(
            f"[features] snapshots={len(res.evaluation_plan.snapshots)} "
            f"panel_rows={res.total_panel_rows} "
            f"unique_custs={res.unique_customers_across_panel} "
            f"repeated_custs={res.repeated_customers_across_snapshots} "
            f"features={len(res.feature_names)} "
            f"max_overlap_days={res.evaluation_plan.max_adjacent_outcome_overlap_days}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
