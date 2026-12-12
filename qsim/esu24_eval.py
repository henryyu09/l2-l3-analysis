"""ESU24 regime evaluation helpers (Ticket 8).

New evaluation code only. This module does not change any frozen
label, feature, or dataset definition from Tickets 1-5. It adds:
- trailing realized volatility regime assignment with thresholds
  computed from training data only,
- purged expanding walk-forward fold construction over trading days,
- an append-only trial registry writer,
- metric helpers (Brier primary, log loss, AUC, PR-AUC,
  calibration slope and intercept, reliability bins).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

# Maximum spans that can leak across a fold boundary. Feature
# lookbacks reach 5s (volatility_5s and clock-time deltas). Fill
# horizons reach 5s. Adverse horizons reach 1s after a fill. The
# purge gap covers the sum.
MAX_FEATURE_LOOKBACK_NS = 5_000_000_000
MAX_FILL_HORIZON_NS = 5_000_000_000
MAX_ADVERSE_HORIZON_NS = 1_000_000_000
PURGE_GAP_NS = MAX_FEATURE_LOOKBACK_NS + MAX_FILL_HORIZON_NS + MAX_ADVERSE_HORIZON_NS

REGIME_NAMES = ("low", "mid", "high")

# US holidays in the ESU24 window where the cash equity market is
# closed but Globex trades. Trading day keys are YYYYMMDD ints.
HOLIDAY_TRADING_DAYS = frozenset({20240619, 20240704, 20240902})

TRAILING_RV_WINDOW_DAYS = 5


def daily_realized_vol(midprice_tq) -> float:
    """Realized volatility for one trading day from its midprice path.

    The timestamp-ordered ES midprices already use ticks (price in
    points times four). Return the root sum of squared changes in
    ticks. Skip non-finite values before differencing.
    """
    values = np.asarray(midprice_tq, dtype=float)
    values = values[np.isfinite(values)]
    if values.size < 2:
        return float("nan")
    diffs = np.diff(values)
    return float(np.sqrt(np.sum(diffs * diffs)))


def trailing_realized_vol(rv_by_day: list[float], window: int = TRAILING_RV_WINDOW_DAYS) -> list[float]:
    """Trailing mean realized volatility ending the day before each day.

    Entry i is the mean of rv_by_day[i-window:i]. It uses only days
    before day i, so the regime of a day never uses that day's own
    volatility. Entries with fewer than window prior days are NaN.
    """
    out: list[float] = []
    for i in range(len(rv_by_day)):
        if i < window:
            out.append(float("nan"))
            continue
        prior = np.asarray(rv_by_day[i - window:i], dtype=float)
        prior = prior[np.isfinite(prior)]
        out.append(float(np.mean(prior)) if prior.size == window else float("nan"))
    return out


def regime_thresholds(trailing_by_day, train_days) -> tuple[float, float]:
    """Compute tertiles from finite trailing RV on training days only."""
    values = np.asarray([trailing_by_day[d] for d in train_days], dtype=float)
    values = values[np.isfinite(values)]
    if values.size < 3:
        raise ValueError("at least 3 finite training trailing RV values are required")
    lo, hi = np.quantile(values, [1.0 / 3.0, 2.0 / 3.0])
    return float(lo), float(hi)


def assign_regime(value, thresholds) -> str | None:
    """Assign low, mid, or high from frozen thresholds. NaN gives None."""
    if value is None:
        return None
    v = float(value)
    if not np.isfinite(v):
        return None
    lo, hi = thresholds
    if v <= lo:
        return "low"
    if v <= hi:
        return "mid"
    return "high"


def make_folds(trading_days, initial_train: int = 30, purge_days: int = 1, val_block: int = 10):
    """Expanding walk-forward folds over sorted trading days.

    Fold 1 trains on the first initial_train days, purges the next
    purge_days days (excluded from train and validation), and
    validates on the next val_block days. Each later fold expands
    the train set to every day before its purge block and validates
    on the next block. Returns a list of dicts with sorted day lists.
    """
    days = list(trading_days)
    if days != sorted(days) or len(set(days)) != len(days):
        raise ValueError("trading_days must be sorted and unique")
    folds = []
    train_end = initial_train
    fold_id = 1
    while train_end < len(days):
        purge_start = train_end
        val_start = purge_start + purge_days
        val_end = min(val_start + val_block, len(days))
        if val_start >= len(days):
            break
        folds.append({
            "fold_id": fold_id,
            "train_days": days[:train_end],
            "purge_days": days[purge_start:val_start],
            "val_days": days[val_start:val_end],
        })
        fold_id += 1
        train_end = val_end
    return folds


def assert_no_window_overlap(train_timestamps_ns, val_start_ns: int, gap_ns: int = PURGE_GAP_NS) -> None:
    """Require more than gap_ns between the last training row and validation."""
    ts = np.asarray(train_timestamps_ns, dtype=np.int64)
    if ts.size == 0:
        return
    latest = int(ts.max())
    if latest + int(gap_ns) >= int(val_start_ns):
        raise AssertionError(
            f"training row window overlaps validation: latest train ts {latest} "
            f"+ gap {gap_ns} reaches val start {val_start_ns}"
        )


def assert_fold_day_order(train_days, purge_days, val_days) -> None:
    """Require three nonempty, strictly separated trading-day blocks."""
    if not train_days or not purge_days or not val_days:
        raise ValueError("fold requires training, purge, and validation days")
    if max(train_days) >= min(purge_days) or max(purge_days) >= min(val_days):
        raise ValueError("fold requires training days < purge days < validation days")


def append_registry(path, entries: list[dict]) -> Path:
    """Append trial entries to a markdown registry, never overwrite.

    Creates the file with a header on first use. Later calls append
    one table row per entry. Every entry needs a timestamp; the
    writer stamps UTC now when the caller does not supply one.
    """
    reg_path = Path(path)
    reg_path.parent.mkdir(parents=True, exist_ok=True)
    if not reg_path.exists():
        reg_path.write_text(
            "# Trial registry - Ticket 8 ESU24\n\n"
            "Every configuration tried in this ticket is appended here. "
            "The file is append only. Brier score is the primary "
            "selection metric. AUC never selects a model.\n\n"
            "| timestamp_utc | fold | side | stage | fill_horizon_s | adverse_horizon_s | model | filter | outcome_brier | notes |\n"
            "|---|---|---|---|---:|---:|---|---|---:|---|\n"
        )
    lines = []
    for entry in entries:
        stamp = entry.get("timestamp_utc") or datetime.now(timezone.utc).isoformat(timespec="seconds")
        brier = entry.get("outcome_brier")
        brier_text = "" if brier is None else f"{brier:.6f}"
        adv = entry.get("adverse_horizon_s")
        adv_text = "" if adv is None else f"{adv:g}"
        fill = entry.get("fill_horizon_s")
        fill_text = "" if fill is None else f"{fill:g}"
        notes = str(entry.get("notes", "")).replace("|", "/")
        filt = str(entry.get("filter", "headline")).replace("|", "/")
        lines.append(
            f"| {stamp} | {entry.get('fold','')} | {entry.get('side','')} | "
            f"{entry.get('stage','')} | {fill_text} | {adv_text} | "
            f"{entry.get('model','lr')} | {filt} | {brier_text} | {notes} |"
        )
    with reg_path.open("a") as fh:
        for line in lines:
            fh.write(line + "\n")
    return reg_path


def calibration_slope_intercept(y, p) -> tuple[float, float]:
    """Calibration slope and intercept from a logistic recalibration fit.

    Fits y on logit(p) with an unpenalized logistic regression. The
    slope is 1 and the intercept is 0 for perfect calibration.
    Returns NaN values when the fit is not identifiable.
    """
    from sklearn.linear_model import LogisticRegression

    y_arr = np.asarray(y, dtype=float)
    p_arr = np.clip(np.asarray(p, dtype=float), 1e-9, 1.0 - 1e-9)
    if y_arr.size < 20 or np.unique(y_arr).size < 2:
        return float("nan"), float("nan")
    logit = np.log(p_arr / (1.0 - p_arr)).reshape(-1, 1)
    try:
        fit = LogisticRegression(C=1e12, max_iter=1000)
        fit.fit(logit, y_arr)
    except Exception:
        return float("nan"), float("nan")
    return float(fit.coef_[0][0]), float(fit.intercept_[0])


def reliability_bins(y, p, n_bins: int = 10):
    """Summarized reliability table over fixed probability bins.

    Bins are [0, 0.1), ..., [0.9, 1.0]. Returns a list of dicts with
    count, mean predicted, and observed rate per bin. Empty bins
    stay in the table with count 0.
    """
    y_arr = np.asarray(y, dtype=float)
    p_arr = np.asarray(p, dtype=float)
    rows = []
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    for i in range(n_bins):
        lo, hi = edges[i], edges[i + 1]
        if i == n_bins - 1:
            mask = (p_arr >= lo) & (p_arr <= hi)
        else:
            mask = (p_arr >= lo) & (p_arr < hi)
        n = int(mask.sum())
        rows.append({
            "bin_lo": float(lo),
            "bin_hi": float(hi),
            "count": n,
            "mean_predicted": float(p_arr[mask].mean()) if n else float("nan"),
            "observed_rate": float(y_arr[mask].mean()) if n else float("nan"),
        })
    return rows


def compute_metrics(y, p) -> dict:
    """Metric bundle for one labeled prediction set. Brier is primary."""
    from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, roc_auc_score

    y_arr = np.asarray(y, dtype=float)
    p_arr = np.clip(np.asarray(p, dtype=float), 0.0, 1.0)
    out = {
        "n": int(y_arr.size),
        "positives": int(y_arr.sum()) if y_arr.size else 0,
        "base_rate": float(y_arr.mean()) if y_arr.size else float("nan"),
        "brier": float(brier_score_loss(y_arr, p_arr)) if y_arr.size else float("nan"),
        "log_loss": float(log_loss(y_arr, np.clip(p_arr, 1e-15, 1.0 - 1e-15))) if y_arr.size and np.unique(y_arr).size > 1 else float("nan"),
        "base_rate_brier": float(brier_score_loss(y_arr, np.full_like(y_arr, y_arr.mean()))) if y_arr.size else float("nan"),
        "auc": float("nan"),
        "pr_auc": float("nan"),
    }
    if y_arr.size and np.unique(y_arr).size > 1:
        out["auc"] = float(roc_auc_score(y_arr, p_arr))
        out["pr_auc"] = float(average_precision_score(y_arr, p_arr))
        slope, intercept = calibration_slope_intercept(y_arr, p_arr)
        out["calibration_slope"] = slope
        out["calibration_intercept"] = intercept
    else:
        out["calibration_slope"] = float("nan")
        out["calibration_intercept"] = float("nan")
    return out


def calendar_segment(trading_day: int) -> str:
    """Narrative calendar overlay bucket for one trading day key.

    Operationalization for the cross-tab only. The overlay never
    groups metrics. Calm is 2024-06-17 to 2024-07-31, shock is
    2024-08-01 to 2024-08-23, elevated is 2024-08-26 onward.
    """
    if trading_day <= 20240731:
        return "calm_jun_jul"
    if trading_day <= 20240823:
        return "shock_aug"
    return "elevated_late_aug_sep"


def registry_line_json(entry: dict) -> str:
    return json.dumps(entry, sort_keys=True, default=str)
