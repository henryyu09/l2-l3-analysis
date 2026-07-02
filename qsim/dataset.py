"""Dataset construction for time-based supervised learning.

Builds feature matrices and target vectors from aligned L3/L2 data.
Targets are binary indicators: "did a fill occur within horizon_ns?"
for each time-horizon bucket (100 ms, 1 s, 5 s).
"""

from dataclasses import dataclass
from pathlib import Path
import polars as pl
from sklearn.preprocessing import StandardScaler

from qsim.l3_recon import FillLabel

@dataclass(frozen=True)
class DatasetConfig:
    data_dir: str = "results/one_day_val"
    horizons_ns: tuple[int, ...] = (100_000_000, 1_000_000_000, 5_000_000_000)
    n_train_days: int = 6
    n_val_days: int = 1
    n_test_days: int = 2
    

def build_dataset(config: DatasetConfig) -> dict[str, pl.DataFrame]:
    """Build walk-forward train/val/test DataFrames from per-day Parquet files.

    Returns dict with keys: 'train', 'val', 'test_day_8', 'test_day_9', 'test_day_10'.
    """
    # 1. Load and concatenate per-day Parquet files
    all_days = []
    total_days = config.n_train_days + config.n_val_days + config.n_test_days # should be 9
    for day_idx in range(1, total_days + 1):
        path = Path(config.data_dir) / f"day_{day_idx}.parquet"
        df = pl.read_parquet(str(path))
        df = df.with_columns(pl.lit(day_idx).alias("day_index"))
        all_days.append(df)
    combined = pl.concat(all_days)

    # 2. Separate features (all columns except label/target ones)
    # Keep toxic_* and dmid_* columns raw (they're targets, not features)
    target_cols = [c for c in combined.columns if c.startswith("toxic_") or c.startswith("dmid_")]
    for tc in [c for c in combined.columns if c.startswith("toxic_")]:
        # Nulls occur for unfilled rows or end-of-day fills where the adverse
        # check window couldn't complete — both cases are trivially non-toxic
        combined = combined.with_columns(pl.col(tc).fill_null(0))
    label_cols = ["timestamp_ns", "day_index"] + \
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