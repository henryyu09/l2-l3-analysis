"""Stratify model AUC by market activity level to test the
"regime classifier vs queue dynamics" hypothesis.

Runs LR on the 0.1s horizon using data/one_day_val/ parquet files,
then reports AUC within fill_vol_bid terciles.

Usage::

    python tests/test_stratified_auc.py

If within-tercile AUC ≈ overall AUC, the model captures genuine
queue-position signal. If within-tercile AUC → 0.50, the model is
mostly distinguishing "active vs quiet" periods.
"""

from pathlib import Path


def main() -> None:
    import polars as pl
    import numpy as np
    from sklearn.metrics import roc_auc_score
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler

    root = Path(__file__).resolve().parent.parent
    data_dir = root / "data" / "one_day_val"
    horizon_ns = 100_000_000
    y_col = f"filled_{horizon_ns}ns"

    # 1. Load days 1-9 (data/one_day_val/ uses day_1..day_9)
    all_days = []
    for i in range(1, 10):
        df = (
            pl.read_parquet(str(data_dir / f"day_{i}.parquet"))
            .with_columns(pl.lit(i).alias("day_index"))
        )
        all_days.append(df)
    combined = pl.concat(all_days)

    skip_cols = {
        "timestamp_ns", "day_index",
        f"filled_{horizon_ns}ns",
        "filled_1000000000ns", "filled_5000000000ns",
    }
    # Absolute price levels are not model features (issue #4).
    # This script reads raw day parquets, so it applies the same
    # exclusion rule directly instead of going through build_dataset.
    from qsim.dataset import model_feature_columns

    feature_cols = model_feature_columns(combined.columns, skip_cols)

    # Walk-forward: days 1-6 train, 7 val, 8-9 test
    val_day = 7
    train = combined.filter(pl.col("day_index") < val_day)
    val = combined.filter(pl.col("day_index") == val_day)

    scaler = StandardScaler()
    X_train = scaler.fit_transform(train[feature_cols].to_numpy())
    y_train = train[y_col].to_numpy()
    X_val = scaler.transform(val[feature_cols].to_numpy())
    y_val = val[y_col].to_numpy()

    # 2. Train LR
    lr = LogisticRegression(C=1.0, max_iter=1000, solver="lbfgs")
    lr.fit(X_train, y_train)
    proba = lr.predict_proba(X_val)[:, 1]

    overall_auc = roc_auc_score(y_val, proba)
    print(f"Data dir: {data_dir}")
    print(f"Train rows: {len(y_train):,}   Val rows: {len(y_val):,}")
    print(f"Overall val AUC: {overall_auc:.4f}")
    print()

    # 3. fill_vol_bid distribution (affects how to read the stratification)
    fvb = combined["fill_vol_bid"]
    print("fill_vol_bid distribution (all 9 days):")
    print(fvb.describe())
    p0 = (fvb == 0).sum()
    print(f"  rows with fill_vol_bid == 0: {p0:,} ({p0 / len(fvb):.1%})")
    print(f"  rows with fill_vol_bid  > 0: {len(fvb) - p0:,} ({(len(fvb) - p0) / len(fvb):.1%})")
    print()

    # 4. Histogram (saved to results/reproduce/)
    try:
        import matplotlib.pyplot as plt
        out_dir = root / "results" / "reproduce"
        out_dir.mkdir(parents=True, exist_ok=True)
        fig, ax = plt.subplots(figsize=(10, 4))
        bins = [0, 1] + list(range(5, int(fvb.max()) + 10, 10))
        ax.hist(fvb.to_numpy(), bins=bins, color="steelblue", edgecolor="white")
        ax.axvline(np.percentile(fvb, 33), color="red", ls="--", label=f"33rd ({np.percentile(fvb, 33):.0f})")
        ax.axvline(np.percentile(fvb, 66), color="orange", ls="--", label=f"66th ({np.percentile(fvb, 66):.0f})")
        ax.set_xlabel("fill_vol_bid (contracts / last second)")
        ax.set_ylabel("Frequency")
        ax.set_title("Distribution of fill_vol_bid")
        ax.legend(fontsize=9)
        fig.tight_layout()
        fig.savefig(str(out_dir / "fill_vol_bid_hist.png"), dpi=150)
        plt.close(fig)
        print(f"Histogram saved to {out_dir / 'fill_vol_bid_hist.png'}")
    except Exception as e:
        print(f"Histogram skipped ({e})")
    print()

    # 5. Stratify by fill_vol_bid terciles (on val set only)
    vals = val["fill_vol_bid"].to_numpy()
    p33, p66 = np.percentile(vals, [33, 66])

    low = vals <= p33
    mid = (vals > p33) & (vals < p66)
    high = vals >= p66

    print(f"Stratified by fill_vol_bid  (33rd={p33:.1f}  66th={p66:.1f})")
    print(f"  {'Tercile':<10} {'Rows':>8} {'Pos rate':>10} {'AUC':>8}")
    print(f"  {'Low':<10} {low.sum():>8,} {y_val[low].mean():>10.4f} {roc_auc_score(y_val[low], proba[low]):>8.4f}")
    print(f"  {'Mid':<10} {mid.sum():>8,} {y_val[mid].mean():>10.4f} {roc_auc_score(y_val[mid], proba[mid]):>8.4f}")
    print(f"  {'High':<10} {high.sum():>8,} {y_val[high].mean():>10.4f} {roc_auc_score(y_val[high], proba[high]):>8.4f}")
    print()


if __name__ == "__main__":
    main()
