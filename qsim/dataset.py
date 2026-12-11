"""Dataset construction for time-based supervised learning.

Builds feature matrices and target vectors from L3/L2 data.
"""

import re
import warnings
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
import polars as pl
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

from qsim.l3_recon import FillLabel

@dataclass(frozen=True)
class DatasetConfig:
    data_dir: str = "data/one_day_val"
    horizons_ns: tuple[int, ...] = (100_000_000, 1_000_000_000, 5_000_000_000)
    n_train_days: int = 6
    n_val_days: int = 1
    n_test_days: int = 2
    

def stage2_rows(
    df: "pl.DataFrame", fill_horizon_ns: int, adverse_horizon_ns: int
) -> tuple["pl.DataFrame", int]:
    """Select rows usable for Stage 2 training or evaluation.

    Usable rows are filled rows with a non-null toxic outcome for
    the adverse horizon. Censored filled rows (filled but toxic
    null) are excluded here and returned as a count so the caller
    can report them. Unfilled rows are not Stage 2 rows and are
    not counted as censored.
    """
    fill_col = f"filled_{fill_horizon_ns}ns"
    toxic_col = f"toxic_{adverse_horizon_ns}ns"
    filled = df.filter(pl.col(fill_col) == 1)
    usable = filled.filter(pl.col(toxic_col).is_not_null())
    return usable, filled.height - usable.height


def masked_int_values(series: "pl.Series", mask) -> "np.ndarray":
    """Return integer targets for masked rows only.

    The mask is applied inside Polars before any cast to integer.
    Null values outside the mask therefore cannot corrupt or abort
    the cast. Callers pass a usable-row mask, so the result holds
    no nulls.
    """
    masked = series.filter(pl.Series(np.asarray(mask, dtype=bool)))
    return masked.cast(pl.Int64).to_numpy()


def stage2_val_metrics(model, X_val, y_val_toxic) -> dict[str, float]:
    """Validation metrics for Stage 2, safe on empty usable rows.

    Returns NaN for every metric when no usable validation row
    remains or when only one toxic class remains. The model is not
    called in those cases. Censored counts stay with the caller,
    which reports them before this call.
    """
    y_val_toxic = np.asarray(y_val_toxic)
    nan_metrics = {
        "auc_val": float("nan"),
        "brier_val": float("nan"),
        "pr_auc_val": float("nan"),
        "auc_ci_lo": float("nan"),
        "auc_ci_hi": float("nan"),
    }
    if len(y_val_toxic) == 0 or np.unique(y_val_toxic).size < 2:
        return nan_metrics
    p_val = model.predict_proba(X_val)
    rng = np.random.default_rng(42)
    n = len(y_val_toxic)
    aucs = np.empty(200)
    for i in range(200):
        idx = rng.integers(0, n, size=n)
        aucs[i] = roc_auc_score(y_val_toxic[idx], p_val[idx])
    return {
        "auc_val": float(roc_auc_score(y_val_toxic, p_val)),
        "brier_val": float(brier_score_loss(y_val_toxic, p_val)),
        "pr_auc_val": float(average_precision_score(y_val_toxic, p_val)),
        "auc_ci_lo": float(np.nanpercentile(aucs, 2.5)),
        "auc_ci_hi": float(np.nanpercentile(aucs, 97.5)),
    }


def side_adjusted_markout(dmid_values, sides) -> "np.ndarray":
    """Side-adjusted markout in tick_quarters. Positive is favorable.

    Raw dmid is the later mid minus the fill mid. For a passive BID
    fill, a positive raw dmid is favorable. For a passive ASK fill,
    a positive raw dmid is adverse, so the sign flips. Rows with an
    unknown side keep the raw sign, matching the BID convention.
    Pooling raw dmid across sides can cancel two adverse fills.
    Pooling this adjusted value cannot, because adverse fills are
    negative on both sides.
    """
    values = np.asarray(dmid_values, dtype=float)
    side_arr = np.asarray(sides)
    return np.where(side_arr == "ASK", -values, values)


_ABSOLUTE_PRICE_RE = re.compile(r"^(bid|ask)_px_\d{2}$")
_ABSOLUTE_PRICE_NAMES = frozenset({"midprice_tq", "microprice_tq"})


def is_absolute_price_column(name: str) -> bool:
    """True for a direct function of the absolute price level.

    Covers raw level prices (bid_px_00 to bid_px_09 and the ask
    equivalents) plus midprice_tq and microprice_tq. Tick offsets
    from the touch (bid_px_offset_01_tq and similar) and
    microprice_from_mid_tq are relative quantities and return
    False, as do spread, size, count, imbalance, delta, and churn
    features. Kept for audit and tests; model selection uses the
    allowlist below, not this denylist.
    """
    return name in _ABSOLUTE_PRICE_NAMES or bool(_ABSOLUTE_PRICE_RE.match(name))


# Relative model features by allowlist. Only these names (or name
# patterns) may reach a model. Everything else is excluded by
# default, including raw level prices, midprice_tq, microprice_tq,
# timestamps, session keys, fill labels, adverse targets, and any
# unknown column (for example an absolute-price alias such as
# best_bid_tq). A new model feature joins only by adding its name
# or pattern here on purpose, together with its extractor change.
_RELATIVE_FEATURE_NAMES = (
    "spread_tq",
    "bid_size_tq",
    "ask_size_tq",
    "microprice_from_mid_tq",
    "imbalance_10",
    "volatility_5s",
)
_RELATIVE_FEATURE_RES = tuple(re.compile(pattern) for pattern in (
    r"^(bid|ask)_sz_\d{2}$",
    r"^(bid|ask)_ct_\d{2}$",
    r"^(bid|ask)_px_offset_\d{2}_tq$",
    r"^(bid|ask)_px_missing_\d{2}$",
    r"^midprice_delta_\d+ns$",
    r"^touch_(dec|inc)_(bid|ask)_s$",
    r"^touch_churn_(bid|ask)$",
    r"^since_touch_change_(bid|ask)_ns$",
))


def is_model_feature_column(name: str) -> bool:
    """True when name is an allowlisted relative model feature."""
    return name in _RELATIVE_FEATURE_NAMES or any(
        r.match(name) for r in _RELATIVE_FEATURE_RES
    )


def model_feature_columns(columns, excluded=()) -> list[str]:
    """Select model columns in allowlist order, independent of frame order.

    Exact names come first, then pattern groups in declaration order.
    Within each pattern, sort by column name.
    Training and inference must use the same set of allowlisted names.
    """
    available = set(columns).difference(excluded)
    selected = [name for name in _RELATIVE_FEATURE_NAMES if name in available]
    available.difference_update(selected)
    for pattern in _RELATIVE_FEATURE_RES:
        matches = sorted(name for name in available if pattern.match(name))
        selected.extend(matches)
        available.difference_update(matches)
    return selected


def _nan_aware_scaler_stats(train: "pl.DataFrame", cols: list[str]):
    """Train mean and population std per column, ignoring nulls.

    A column that is all null on the train split gets mean 0 and
    scale 1, and a constant column gets scale 1 (the same fallback
    StandardScaler uses for zero variance). The fallback only
    centers a column with no train information. It imputes
    nothing: nulls stay null after scaling.
    """
    if not cols or train.height == 0:
        return (
            np.zeros(len(cols), dtype=np.float64),
            np.ones(len(cols), dtype=np.float64),
        )
    arr = train[cols].cast(pl.Float64).to_numpy()
    with np.errstate(all="ignore"):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            means = np.nanmean(arr, axis=0)
            scales = np.nanstd(arr, axis=0)
    means = np.where(np.isfinite(means), means, 0.0)
    scales = np.where(np.isfinite(scales) & (scales > 0), scales, 1.0)
    return means, scales


def _scale_frame(df: "pl.DataFrame", cols: list[str], means, scales) -> "pl.DataFrame":
    """Center and scale columns in Polars so nulls stay null.

    No imputation happens here or anywhere else in build_dataset.
    Missingness is carried by the missing-level indicator columns
    and by sparse-history nulls (early deltas, volatility, churn),
    which remain null in the model matrix. Nothing is filled with
    zero, a train median, or any other constant, so the imputation
    count for this builder is zero by construction and no price
    feature can become zero through missingness handling.
    """
    if not cols:
        return pl.DataFrame()
    exprs = [
        ((pl.col(c).cast(pl.Float64) - float(m)) / float(s)).alias(c)
        for c, m, s in zip(cols, means, scales)
    ]
    return df.select(exprs)


def build_dataset(config: DatasetConfig) -> dict[str, pl.DataFrame]:
    """Build walk-forward train/val/test DataFrames from per-day Parquet files.
    """
    # 1. Load and concatenate per-day Parquet files
    all_days = []
    total_days = config.n_train_days + config.n_val_days + config.n_test_days
    data_dir = Path(config.data_dir)
    accounting_path = data_dir / "accounting.parquet"
    keys = None
    if accounting_path.exists():
        accounting = pl.read_parquet(
            accounting_path, columns=["day_index", "trading_day"]
        ).sort("day_index")
        keys = accounting["trading_day"].to_list()
        if (
            accounting["day_index"].to_list() != list(range(1, total_days + 1))
            or any(key is None for key in keys)
            or keys != sorted(set(keys))
            or any(datetime.strptime(str(key), "%Y%m%d").weekday() >= 5 for key in keys)
        ):
            raise ValueError("accounting trading-day keys do not match the configured split")
    for day_idx in range(1, total_days + 1):
        df = pl.read_parquet(data_dir / f"day_{day_idx}.parquet")
        if keys is not None and (
            "trading_day" not in df.columns
            or (df.height and df["trading_day"].unique().to_list() != [keys[day_idx - 1]])
        ):
            raise ValueError(f"day_{day_idx}.parquet disagrees with accounting trading-day key")
        df = df.with_columns(pl.lit(day_idx).alias("day_index"))
        all_days.append(df)
    combined = pl.concat(all_days)

    # 2. Separate features (all columns except label/target ones)
    # Keep toxic_* and dmid_* columns raw and nullable. A null toxic
    # on a filled row means the adverse outcome is censored (no
    # valid post-fill mid). It is never converted to benign here.
    # Stage 2 selection excludes censored filled rows through
    # stage2_rows, which returns their count.
    target_cols = [c for c in combined.columns if c.startswith("toxic_") or c.startswith("dmid_")]
    session_cols = [
        c for c in ("side", "trading_day", "is_sunday_evening")
        if c in combined.columns
    ]
    label_cols = ["timestamp_ns", "day_index"] + session_cols + \
        [f"filled_{h}ns" for h in config.horizons_ns] + target_cols
    # Model features come from the shared relative allowlist
    # (model_feature_columns). Absolute price levels and unknown
    # columns never reach the model matrix.
    feature_cols = model_feature_columns(combined.columns, label_cols)

    # 3. Walk-forward split
    train = combined.filter(pl.col("day_index") <= config.n_train_days)
    val = combined.filter(pl.col("day_index") == config.n_train_days + 1)
    test = combined.filter(
        pl.col("day_index") > config.n_train_days + config.n_val_days
    )

    # 4. Fit a nan-aware scaler on train features, transform all.
    # Null feature values stay null through the Polars expressions
    # in _scale_frame. StandardScaler is not used because it would
    # turn one null train cell into a NaN mean for the whole column.
    means, scales = _nan_aware_scaler_stats(train, feature_cols)

    # 5. Wrap back into DataFrames
    def _wrap(feats, labels_df):
        return pl.concat([feats, labels_df.select(label_cols)], how="horizontal")

    result = {
        "train": _wrap(_scale_frame(train, feature_cols, means, scales), train),
        "val": _wrap(_scale_frame(val, feature_cols, means, scales), val),
    }

    # Per-day test frames
    for day_idx in range(config.n_train_days + config.n_val_days + 1, total_days + 1):
        day_df = test.filter(pl.col("day_index") == day_idx)
        result[f"test_day_{day_idx}"] = _wrap(
            _scale_frame(day_df, feature_cols, means, scales), day_df
        )

    return result