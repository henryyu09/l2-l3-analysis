"""Dataset construction for time-based supervised learning.

Builds feature matrices and target vectors from L3/L2 data.
"""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
import polars as pl
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.preprocessing import StandardScaler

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
    feature_cols = [c for c in combined.columns if c not in label_cols]

    # 3. Walk-forward split
    train = combined.filter(pl.col("day_index") <= config.n_train_days)
    val = combined.filter(pl.col("day_index") == config.n_train_days + 1)
    test = combined.filter(
        pl.col("day_index") > config.n_train_days + config.n_val_days
    )

    # 4. Fit scaler on train features, transform all
    scaler = StandardScaler()
    train_feat = scaler.fit_transform(train[feature_cols].to_numpy())
    val_feat = scaler.transform(val[feature_cols].to_numpy())
    test_feat = scaler.transform(test[feature_cols].to_numpy())

    # 5. Wrap back into DataFrames
    def _wrap(feats, labels_df):
        feat_df = pl.DataFrame(feats, schema=feature_cols)
        return pl.concat([feat_df, labels_df.select(label_cols)], how="horizontal")

    result = {
        "train": _wrap(train_feat, train),
        "val": _wrap(val_feat, val),
    }

    # Per-day test frames
    for day_idx in range(config.n_train_days + config.n_val_days + 1, total_days + 1):
        day_df = test.filter(pl.col("day_index") == day_idx)
        day_feat = scaler.transform(day_df[feature_cols].to_numpy())
        result[f"test_day_{day_idx}"] = _wrap(day_feat, day_df)

    return result