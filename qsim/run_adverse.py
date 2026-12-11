"""Two-stage execution quality model — evaluation with model selection.

Stage 1: Predict P(fill | X) — LR or RF classifier trained on all L2 snapshots.
Stage 2: Predict P(toxic | fill, X) — same model class as Stage 1's best, trained on the filled subset.

Configurable via USE_MODELS env var:
  USE_MODELS=lr      → LR only (default)
  USE_MODELS=rf      → RF only
  USE_MODELS=lr,rf   → both; picks best for Stage 2

Optional dmid backtest (quartile analysis on test days 8-9):
  RUN_BACKTEST=1                       → run the backtest phase
  BT_FH=1000000000 BT_TH=1000000000    → (fill, adverse) pair in ns (default: 1s×1s)

Usage:
  python -m qsim.run_adverse                   # LR only, no backtest
  USE_MODELS=lr,rf python -m qsim.run_adverse   # both models, picks best
  RUN_BACKTEST=1 python -m qsim.run_adverse     # LR + backtest (1s×1s)
  BT_FH=5000000000 BT_TH=10000000 RUN_BACKTEST=1 python -m qsim.run_adverse  # 5s×10ms backtest
"""

import os
from pathlib import Path
import polars as pl
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from sklearn.metrics import roc_auc_score, brier_score_loss, average_precision_score, roc_curve, precision_recall_curve
from sklearn.inspection import permutation_importance

from qsim.dataset import (
    DatasetConfig,
    build_dataset,
    masked_int_values,
    model_feature_columns,
    side_adjusted_markout,
    stage2_val_metrics,
)
from qsim.evaluate import feature_profile_difference
from qsim.models import LR, RF

_models_env = os.environ.get("USE_MODELS", "lr")
USE_MODELS = [m.strip() for m in _models_env.split(",")]

output_dir = Path("results/adverse")
output_dir.mkdir(parents=True, exist_ok=True)

plot_dir = output_dir / "plots"
plot_dir.mkdir(parents=True, exist_ok=True)

fill_horizons_ns = [100_000_000, 1_000_000_000, 5_000_000_000]
adverse_horizons_ns = [10_000_000, 100_000_000, 1_000_000_000]

# Backtest config (dmid quartile analysis)
# Set RUN_BACKTEST=1 to run, then configure FH/TH for the (fill, adverse) pair
_RUN_BACKTEST = os.environ.get("RUN_BACKTEST", "0") == "1"
BT_FH = int(os.environ.get("BT_FH", "1000000000"))          # fill horizon for backtest
BT_TH = int(os.environ.get("BT_TH", "1000000000"))          # adverse horizon for delta_mid

bt_output_dir = Path("results/adverse/backtest")
bt_output_dir.mkdir(parents=True, exist_ok=True)

MODEL_CLASSES = {"lr": LR, "rf": RF}


def _fill_rate_str(n: int, total: int) -> str:
    """Fill count as percentage with absolute: '54.4% (1,594,697/2,929,377)'."""
    return f"{100.0 * n / total:.1f}% ({n:,}/{total:,})"


def safe_auc(y_true: np.ndarray, y_score: np.ndarray) -> float:
    uniq = np.unique(y_true)
    if uniq.size < 2:
        return float("nan")
    return float(roc_auc_score(y_true, y_score))


def safe_pr_auc(y_true: np.ndarray, y_score: np.ndarray) -> float:
    """Average precision (PR-AUC), NaN if single class."""
    uniq = np.unique(y_true)
    if uniq.size < 2:
        return float("nan")
    return float(average_precision_score(y_true, y_score))


def bootstrap_auc(y_true: np.ndarray, y_score: np.ndarray, n_boot: int = 200, seed: int = 42) -> tuple[float, float]:
    roc_auc_score(y_true, y_score)
    rng = np.random.default_rng(seed)
    n = len(y_true)
    aucs = np.empty(n_boot)
    for i in range(n_boot):
        idx = rng.integers(0, n, size=n)
        aucs[i] = roc_auc_score(y_true[idx], y_score[idx])
    return float(np.nanpercentile(aucs, 2.5)), float(np.nanpercentile(aucs, 97.5))


def _ci(b: np.ndarray, ci_lo: float = 2.5, ci_hi: float = 97.5) -> tuple[float, float]:
    return (float(np.percentile(b, ci_lo)), float(np.percentile(b, ci_hi)))

config = DatasetConfig(data_dir="data/one_day_val", horizons_ns=tuple(fill_horizons_ns))
print("Building dataset...", flush=True)
data = build_dataset(config)
print(f"Train: {data['train'].shape[0]} rows", flush=True)
print(f"Val:   {data['val'].shape[0]} rows", flush=True)
for k in sorted(data):
    if k.startswith("test"):
        print(f"  {k}: {data[k].shape[0]} rows", flush=True)

# Feature columns: skip timestamps, day_index, fill labels, toxic labels, dmid
skip_cols = {"timestamp_ns", "day_index", "side", "trading_day", "is_sunday_evening"}
for h in fill_horizons_ns:
    skip_cols.add(f"filled_{h}ns")
for T in adverse_horizons_ns:
    skip_cols.add(f"toxic_{T}ns")
    skip_cols.add(f"dmid_{T}ns")
# Shared relative-feature allowlist (qsim.dataset), identical to
# training and evaluate.py inference by construction.
feature_cols = model_feature_columns(data["train"].columns, skip_cols)
print(f"Feature columns: {len(feature_cols)}", flush=True)

# Pre-extract arrays to avoid repeated to_numpy()
X_train = data["train"][feature_cols].to_numpy()
X_val = data["val"][feature_cols].to_numpy()
X_test = {
    "test_day_8": data["test_day_8"][feature_cols].to_numpy(),
    "test_day_9": data["test_day_9"][feature_cols].to_numpy(),
}

n_total = {
    "train": len(data["train"]),
    "val": len(data["val"]),
    "test_day_8": len(data["test_day_8"]),
    "test_day_9": len(data["test_day_9"]),
}

print("\n" + "=" * 70)
print("STAGE 1: Fill-probability models")
print("=" * 70)

stage1_models: dict[str, dict[int, object]] = {}  # model_name -> {horizon_ns -> model}
stage1_results: list[dict] = []

for model_name in USE_MODELS:
    ModelCls = MODEL_CLASSES[model_name]
    print(f"\n  {model_name.upper()}:")
    stage1_models[model_name] = {}
    horizon_aucs = []

    for h in fill_horizons_ns:
        y_col = f"filled_{h}ns"
        y_train = data["train"][y_col].to_numpy()
        y_val = data["val"][y_col].to_numpy()

        m = ModelCls()
        m.fit(X_train, y_train, feature_names=feature_cols)
        stage1_models[model_name][h] = m

        auc_train = safe_auc(y_train, m.predict_proba(X_train))
        brier_train = float(brier_score_loss(y_train, m.predict_proba(X_train)))

        p_val = m.predict_proba(X_val)
        auc_val = safe_auc(y_val, p_val)
        ci_lo, ci_hi = bootstrap_auc(y_val, p_val)
        brier_val = float(brier_score_loss(y_val, p_val))

        test_aucs = {}
        for day_name in ["test_day_8", "test_day_9"]:
            y_test = data[day_name if day_name.startswith("test") else f"test_{day_name}"][y_col].to_numpy()
            p_test = m.predict_proba(X_test[day_name])
            test_aucs[day_name] = safe_auc(y_test, p_test)

        print(f"    h={h/1e9:.1f}s:  train AUC={auc_train:.4f}  val AUC={auc_val:.4f}  "
              f"95% CI [{ci_lo:.4f}, {ci_hi:.4f}]  "
              f"day8={test_aucs['test_day_8']:.4f}  day9={test_aucs['test_day_9']:.4f}  "
              f"Brier={brier_val:.4f}",
              flush=True)

        horizon_aucs.append(auc_val)
        stage1_results.append({
            "stage": "stage1", "model": model_name, "horizon": h,
            "auc_train": auc_train, "brier_train": brier_train,
            "auc_val": auc_val, "auc_ci_lo": ci_lo, "auc_ci_hi": ci_hi,
            "brier_val": brier_val,
            "auc_test_day_8": test_aucs["test_day_8"],
            "auc_test_day_9": test_aucs["test_day_9"],
        })

    mean_auc = float(np.mean(horizon_aucs))
    print(f"    → Mean val AUC across horizons: {mean_auc:.4f}", flush=True)

s1_df = pl.DataFrame(stage1_results)
best_s1_model = (
    s1_df.group_by("model")
    .agg(pl.col("auc_val").mean().alias("mean_auc"))
    .sort("mean_auc", descending=True)
)
best_s1_name = best_s1_model["model"][0]
best_s1_auc = best_s1_model["mean_auc"][0]

print(f"\n  ★ Best Stage 1 model: {best_s1_name.upper()} "
      f"(mean val AUC = {best_s1_auc:.4f})", flush=True)
if len(USE_MODELS) > 1:
    for row in best_s1_model.iter_rows(named=True):
        if row["model"] != best_s1_name:
            print(f"    {row['model'].upper()}: mean val AUC = {row['mean_auc']:.4f}", flush=True)
print(f"    → Using {best_s1_name.upper()} for Stage 2.", flush=True)

s2_model_class = MODEL_CLASSES[best_s1_name]
stage2_models: dict[tuple[int, int], object] = {}
stage2_results: list[dict] = []

print("\n" + "=" * 70)
print(f"STAGE 2: Toxic-fill models (using {best_s1_name.upper()})")
print("=" * 70)
print("(Trained ONLY on rows where filled_{h}ns == 1)")
print("=" * 70)

for h in fill_horizons_ns:
    fill_col = f"filled_{h}ns"

    train_filled_mask = data["train"][fill_col].to_numpy().astype(bool)
    val_filled_mask = data["val"][fill_col].to_numpy().astype(bool)
    test_filled_mask = {
        "test_day_8": data["test_day_8"][fill_col].to_numpy().astype(bool),
        "test_day_9": data["test_day_9"][fill_col].to_numpy().astype(bool),
    }
    # Stage 2 uses filled rows with a non-null toxic outcome only.
    # Censored filled rows are excluded per adverse horizon and
    # counted in the printout below. Per-horizon masks are built
    # inside the adverse loop. Base masks stay unfiltered so each
    # adverse horizon derives its own usable mask.
    train_filled_base = train_filled_mask.copy()
    val_filled_base = val_filled_mask.copy()
    test_filled_base = {k: v.copy() for k, v in test_filled_mask.items()}

    n_train_filled = train_filled_mask.sum()
    n_val_filled = val_filled_mask.sum()
    n_test_filled = {k: test_filled_mask[k].sum() for k in ["test_day_8", "test_day_9"]}

    for T in adverse_horizons_ns:
        toxic_col = f"toxic_{T}ns"
        print(f"\n  Fill {h/1e9:.1f}s × Adverse {T/1e9:.1e}s")
        print(f"    Fill rate: "
              f"{_fill_rate_str(n_train_filled, n_total['train'])} train, "
              f"{_fill_rate_str(n_val_filled, n_total['val'])} val, "
              f"{_fill_rate_str(n_test_filled['test_day_8'], n_total['test_day_8'])} day8, "
              f"{_fill_rate_str(n_test_filled['test_day_9'], n_total['test_day_9'])} day9",
              flush=True)

        train_toxic_col = data["train"][toxic_col]
        train_censored_mask = train_filled_base & train_toxic_col.is_null().to_numpy()
        val_censored_mask = val_filled_base & data["val"][toxic_col].is_null().to_numpy()
        test_censored_mask = {
            k: test_filled_base[k] & data[k][toxic_col].is_null().to_numpy()
            for k in test_filled_base
        }
        print(
            f"    Censored filled excluded: {int(train_censored_mask.sum())} train, "
            f"{int(val_censored_mask.sum())} val, "
            f"{int(test_censored_mask['test_day_8'].sum())} day8, "
            f"{int(test_censored_mask['test_day_9'].sum())} day9",
            flush=True,
        )
        train_filled_mask = train_filled_base & ~train_censored_mask
        val_filled_mask = val_filled_base & ~val_censored_mask
        test_filled_mask = {
            k: test_filled_base[k] & ~test_censored_mask[k]
            for k in test_filled_base
        }
        n_train_filled = int(train_filled_mask.sum())
        n_val_filled = int(val_filled_mask.sum())
        n_test_filled = {k: int(v.sum()) for k, v in test_filled_mask.items()}

        if n_train_filled < 10:
            print("    SKIP - insufficient usable filled rows", flush=True)
            continue

        X_train_filled = X_train[train_filled_mask]
        y_train_toxic = masked_int_values(data["train"][toxic_col], train_filled_mask)
        if np.unique(y_train_toxic).size < 2:
            print("    SKIP — no toxic variation", flush=True)
            continue

        m = s2_model_class()
        m.fit(X_train_filled, y_train_toxic, feature_names=feature_cols)
        stage2_models[(h, T)] = m

        p_train = m.predict_proba(X_train_filled)
        auc_train = safe_auc(y_train_toxic, p_train)
        brier_train = float(brier_score_loss(y_train_toxic, p_train))
        pr_auc_train = safe_pr_auc(y_train_toxic, p_train)

        X_val_filled = X_val[val_filled_mask]
        y_val_toxic = masked_int_values(data["val"][toxic_col], val_filled_mask)
        if len(y_val_toxic) == 0:
            print(
                "    SKIP validation metrics - no usable validation rows "
                f"(censored val filled: {int(val_censored_mask.sum())})",
                flush=True,
            )
        val_metrics = stage2_val_metrics(m, X_val_filled, y_val_toxic)
        auc_val = val_metrics["auc_val"]
        ci_lo = val_metrics["auc_ci_lo"]
        ci_hi = val_metrics["auc_ci_hi"]
        brier_val = val_metrics["brier_val"]
        pr_auc_val = val_metrics["pr_auc_val"]

        test_metrics = {}
        for day_name in ["test_day_8", "test_day_9"]:
            if n_test_filled[day_name] < 10:
                test_metrics[day_name] = {"auc": float("nan"), "pr_auc": float("nan"), "brier": float("nan")}
                continue
            X_t = X_test[day_name][test_filled_mask[day_name]]
            y_t = masked_int_values(data[day_name][toxic_col], test_filled_mask[day_name])
            if np.unique(y_t).size < 2:
                test_metrics[day_name] = {"auc": float("nan"), "pr_auc": float("nan"), "brier": float("nan")}
                continue
            p_t = m.predict_proba(X_t)
            test_metrics[day_name] = {
                "auc": safe_auc(y_t, p_t),
                "pr_auc": safe_pr_auc(y_t, p_t),
                "brier": float(brier_score_loss(y_t, p_t)),
            }

        print(f"    {best_s1_name.upper()}:  train AUC={auc_train:.4f}  "
              f"val AUC={auc_val:.4f} [{ci_lo:.4f}, {ci_hi:.4f}]  "
              f"day8 AUC={test_metrics['test_day_8']['auc']:.4f}  "
              f"day9 AUC={test_metrics['test_day_9']['auc']:.4f}  "
              f"PR-AUC(val)={pr_auc_val:.4f}  Brier(val)={brier_val:.4f}",
              flush=True)

        stage2_results.append({
            "stage": "stage2", "model": best_s1_name,
            "fill_horizon": h, "adverse_horizon": T,
            "auc_train": auc_train, "brier_train": brier_train, "pr_auc_train": pr_auc_train,
            "auc_val": auc_val, "auc_ci_lo": ci_lo, "auc_ci_hi": ci_hi,
            "brier_val": brier_val, "pr_auc_val": pr_auc_val,
            "auc_test_day_8": test_metrics["test_day_8"]["auc"],
            "auc_test_day_9": test_metrics["test_day_9"]["auc"],
            "pr_auc_test_day_8": test_metrics["test_day_8"]["pr_auc"],
            "pr_auc_test_day_9": test_metrics["test_day_9"]["pr_auc"],
            "fill_rate_val": 100.0 * n_val_filled / n_total["val"],
            "fill_rate_train": 100.0 * n_train_filled / n_total["train"],
        })

print("\n" + "=" * 70)
print(f"FEATURE IMPORTANCE ({best_s1_name.upper()})")
print("=" * 70)
print("(Permutation importance: drop in ROC-AUC when each feature is shuffled)")
print("(Computed on a random 50K subset of validation data, 5 repeats per feature)")

rng = np.random.default_rng(42)
n_subset = min(50000, len(y_val))
subset_idx = rng.choice(len(y_val), n_subset, replace=False)

importance_by_feature: dict[str, float] = {}
n_repeats = 5

for h in fill_horizons_ns:
    m = stage1_models[best_s1_name][h]
    y_col = f"filled_{h}ns"
    y_sub = data["val"][y_col].to_numpy()[subset_idx]
    X_sub = X_val[subset_idx]

    result = permutation_importance(
        m, X_sub, y_sub,
        n_repeats=n_repeats,
        random_state=42,
        scoring=lambda est, X, y: roc_auc_score(y, est.predict_proba(X)),
    )
    for name, val in zip(feature_cols, result.importances_mean):
        importance_by_feature[name] = importance_by_feature.get(name, 0.0) + val / len(fill_horizons_ns)

sorted_imp = sorted(importance_by_feature.items(), key=lambda x: -x[1])
print(f"\n  Top-20 features by permutation importance (avg across {len(fill_horizons_ns)} horizons):")
print(f"  {'Feature':<40} {'AUC drop':>10}")
print(f"  {'-'*40:<40} {'-'*10:>10}")
for name, val in sorted_imp[:20]:
    print(f"  {name:<40} {val:>10.4f}")

imp_df = pl.DataFrame({
    "feature": [x[0] for x in sorted_imp],
    "importance": [x[1] for x in sorted_imp],
})
imp_df.write_csv(str(output_dir / "feature_importance.csv"))

plt.figure(figsize=(10, 8))
top_names = [x[0] for x in sorted_imp[:20]][::-1]
top_vals = [x[1] for x in sorted_imp[:20]][::-1]
plt.barh(range(len(top_names)), top_vals, color="steelblue")
plt.yticks(range(len(top_names)), top_names, fontsize=8)
plt.xlabel("Drop in ROC-AUC when shuffled")
plt.title(f"Permutation Importance — {best_s1_name.upper()} (avg across {len(fill_horizons_ns)} horizons)")
plt.tight_layout()
plt.savefig(str(plot_dir / f"feature_importance_{best_s1_name}.png"), dpi=150)
plt.close()
print(f"\n  Feature importance plot: {plot_dir}/feature_importance_{best_s1_name}.png")

if best_s1_name == "lr":
    print("\n" + "-" * 70)
    print("SIGNED LR COEFFICIENTS")
    print("-" * 70)
    print("(Features are z-scored per day; coefficients are comparable across features)")
    print("(Positive coefficient = higher feature value → higher P(fill))")
    print("(Negative coefficient = higher feature value → lower P(fill))")
    print("(Averaged across fill horizons)\n")

    coef_by_feature: dict[str, float] = {}
    for h in fill_horizons_ns:
        m = stage1_models["lr"][h]
        coefs = m.model.coef_[0]  # signed, not absolute
        for name, val in zip(feature_cols, coefs):
            coef_by_feature[name] = coef_by_feature.get(name, 0.0) + val / len(fill_horizons_ns)

    # Sort by |coefficient| for display but keep the sign
    sorted_coef = sorted(coef_by_feature.items(), key=lambda x: -abs(x[1]))
    print(f"  {'Feature':<40} {'Coeff':>8}  {'Direction':<40}")
    print(f"  {'-'*40:<40} {'-'*8:>8}  {'-'*40:<40}")
    for name, val in sorted_coef[:20]:
        if val > 0:
            direction = f"↑ more feature → ↑ P(fill)"
        else:
            direction = f"↑ more feature → ↓ P(fill)"
        print(f"  {name:<40} {val:>+8.4f}  {direction:<40}")

    coef_df = pl.DataFrame({
        "feature": [x[0] for x in sorted_coef],
        "signed_coefficient": [x[1] for x in sorted_coef],
        "abs_coefficient": [abs(x[1]) for x in sorted_coef],
    })
    coef_df.write_csv(str(output_dir / "lr_coefficients.csv"))
    print(f"\n  Signed coefficients saved: {output_dir / 'lr_coefficients.csv'}")


print("\n" + "=" * 70)
print("PLOTS")
print("=" * 70)

colors = plt.cm.tab10(np.linspace(0, 1, len(fill_horizons_ns)))

for metric_name, curve_fn, xlabel, ylabel, filename in [
    ("ROC", roc_curve, "False Positive Rate", "True Positive Rate", "roc"),
    ("PR", precision_recall_curve, "Recall", "Precision", "pr"),
]:
    fig, axes = plt.subplots(1, len(adverse_horizons_ns), figsize=(6 * len(adverse_horizons_ns), 5), squeeze=False)
    for ai, T in enumerate(adverse_horizons_ns):
        ax = axes[0, ai]
        has_curve = False
        for hi, h in enumerate(fill_horizons_ns):
            if (h, T) not in stage2_models:
                continue
            m = stage2_models[(h, T)]
            val_filled = data["val"][f"filled_{h}ns"].to_numpy().astype(bool) & data["val"][f"toxic_{T}ns"].is_not_null().to_numpy()
            y_true = masked_int_values(data["val"][f"toxic_{T}ns"], val_filled)
            if np.unique(y_true).size < 2:
                continue
            y_pred = m.predict_proba(X_val[val_filled])
            if metric_name == "ROC":
                x_vals, y_vals, _ = curve_fn(y_true, y_pred)
                score = safe_auc(y_true, y_pred)
            else:
                y_vals, x_vals, _ = curve_fn(y_true, y_pred)
                score = safe_pr_auc(y_true, y_pred)
            ax.plot(x_vals, y_vals, color=colors[hi], label=f"h={h/1e9:.1f}s ({score:.3f})")
            has_curve = True

        if has_curve:
            ax.plot([0, 1], [0, 1], "k--" if metric_name == "ROC" else [0, 1], alpha=0.3)
            ax.set_xlim(0, 1)
            ax.set_ylim(0, 1)
            ax.set_xlabel(xlabel)
            ax.set_ylabel(ylabel)
            ax.set_title(f"T={T/1e9:.1e}s")
            ax.legend(fontsize=8, loc="lower right" if metric_name == "ROC" else "upper right")

    fig.suptitle(f"Stage 2 {metric_name} Curves — {best_s1_name.upper()}", fontsize=14)
    plt.tight_layout()
    plt.savefig(str(plot_dir / f"stage2_{filename}_{best_s1_name}.png"), dpi=150)
    plt.close()
    print(f"  Stage 2 {metric_name} curves: {plot_dir}/stage2_{filename}_{best_s1_name}.png")

plt.figure(figsize=(10, 5))
days = ["val", "test_day_8", "test_day_9"]
x = np.arange(len(days))
width = 0.25
for hi, h in enumerate(fill_horizons_ns):
    aucs = []
    m = stage1_models[best_s1_name][h]
    for day_name in days:
        if day_name == "val":
            y_true = data["val"][f"filled_{h}ns"].to_numpy()
            X_d = X_val
        else:
            y_true = data[day_name][f"filled_{h}ns"].to_numpy()
            X_d = X_test[day_name]
        aucs.append(safe_auc(y_true, m.predict_proba(X_d)))
    plt.bar(x + hi * width, aucs, width, label=f"h={h/1e9:.1f}s")

plt.xticks(x + width, days, rotation=45)
plt.ylabel("ROC-AUC")
plt.title(f"Stage 1 AUC by Day — {best_s1_name.upper()}")
plt.axhline(0.5, color="gray", linestyle="--", alpha=0.7)
plt.legend()
plt.tight_layout()
plt.savefig(str(plot_dir / f"per_day_auc_{best_s1_name}.png"), dpi=150)
plt.close()
print(f"  Per-day AUC: {plot_dir}/per_day_auc_{best_s1_name}.png")


# dmid backtesting
if _RUN_BACKTEST:
    print("\n" + "=" * 70)
    print("DMID BACKTEST")
    print("=" * 70)
    print(f"(fill={BT_FH/1e9:.1f}s, adverse={BT_TH/1e9:.1e}s)")
    print(f"Retraining on train+val combined for max data...", flush=True)

    dmid_col_name = f"dmid_{BT_TH}ns"
    # Side-adjusted markout: positive means favorable on both sides.
    # Raw dmid pooling across sides is not used for comparisons.
    adj_dmid_col_name = f"adj_{dmid_col_name}"

    X_train_val = np.concatenate([X_train, X_val])
    fill_col_bt = f"filled_{BT_FH}ns"
    y_fill_bt = np.concatenate([
        data["train"][fill_col_bt].to_numpy(),
        data["val"][fill_col_bt].to_numpy(),
    ])
    bt_filled_mask = y_fill_bt.astype(bool)

    if bt_filled_mask.sum() < 100:
        print("  SKIP — insufficient filled rows for backtest", flush=True)
    else:
        print(f"\n  Stage 1 (fill={BT_FH/1e9:.1f}s):", flush=True)
        bt_m1 = MODEL_CLASSES[best_s1_name]()
        bt_m1.fit(X_train_val, y_fill_bt, feature_names=feature_cols)
        auc_s1 = safe_auc(y_fill_bt, bt_m1.predict_proba(X_train_val))
        print(f"    {best_s1_name.upper()} train AUC={auc_s1:.4f}  n={len(y_fill_bt):,}", flush=True)

        print(f"  Stage 2 (adverse={BT_TH/1e9:.1e}s):", flush=True)
        toxic_bt_all = np.concatenate([
            data["train"][f"toxic_{BT_TH}ns"].fill_null(-1).to_numpy().astype(int),
            data["val"][f"toxic_{BT_TH}ns"].fill_null(-1).to_numpy().astype(int),
        ])
        bt_censored_count = int((bt_filled_mask & (toxic_bt_all < 0)).sum())
        print(f"    Censored filled excluded from backtest Stage 2: {bt_censored_count}", flush=True)
        bt_filled_mask = bt_filled_mask & (toxic_bt_all >= 0)
        X_train_val_filled = X_train_val[bt_filled_mask]
        y_toxic_bt = toxic_bt_all[bt_filled_mask]

        if np.unique(y_toxic_bt).size < 2:
            print("    SKIP — no toxic variation", flush=True)
        else:
            bt_m2 = MODEL_CLASSES[best_s1_name]()
            bt_m2.fit(X_train_val_filled, y_toxic_bt, feature_names=feature_cols)
            auc_s2 = safe_auc(y_toxic_bt, bt_m2.predict_proba(X_train_val_filled))
            print(f"    {best_s1_name.upper()} train AUC={auc_s2:.4f}  n_filled={len(X_train_val_filled):,}",
                  flush=True)

            all_rows: list[dict] = []
            for test_key in ["test_day_8", "test_day_9"]:
                if test_key not in data:
                    continue
                day_idx = int(test_key.split("_")[-1])
                td = data[test_key]
                Xt = X_test[test_key]

                p_fill = bt_m1.predict_proba(Xt)
                p_toxic = bt_m2.predict_proba(Xt)
                q_scores = p_fill * (1.0 - p_toxic)  # compute_q_score

                filled = td[fill_col_bt].to_numpy().astype(bool)
                dmid_vals = td[dmid_col_name].to_numpy() if dmid_col_name in td.columns else np.full(len(td), np.nan)
                side_vals = td["side"].to_list() if "side" in td.columns else ["BID"] * len(td)
                adj_vals = side_adjusted_markout(dmid_vals, side_vals)

                for i in range(len(td)):
                    all_rows.append({
                        "day": day_idx, "timestamp_ns": td["timestamp_ns"][i],
                        "q_score": q_scores[i], "filled": int(filled[i]),
                        "side": side_vals[i],
                        dmid_col_name: dmid_vals[i],
                        adj_dmid_col_name: adj_vals[i],
                    })

            bt = pl.DataFrame(all_rows)
            print(f"\n  Backtest DataFrame: {len(bt)} rows ({bt['filled'].sum()} filled)", flush=True)

            filled_only = bt.filter(pl.col("filled") == 1).with_columns(
                pl.when(pl.col(adj_dmid_col_name).is_nan()).then(None).otherwise(pl.col(adj_dmid_col_name)).alias(adj_dmid_col_name)
            ).drop_nulls(subset=[adj_dmid_col_name])
            print(f"  Filled rows with dmid: {len(filled_only)}", flush=True)

            filled_only = filled_only.with_columns(
                pl.col("q_score").qcut(4, labels=["Q1 (low)", "Q2", "Q3", "Q4 (high)"]).alias("q_quartile")
            )

            bt_all = bt.with_columns(
                pl.col("q_score").qcut(4, labels=["Q1 (low)", "Q2", "Q3", "Q4 (high)"]).alias("q_quartile")
            )
            fill_rate = bt_all.group_by("q_quartile").agg([
                pl.col("filled").mean().alias("fill_rate"),
                pl.col("filled").count().alias("n_obs"),
            ]).sort("q_quartile")
            print("\n  Fill rate by quartile:")
            print(fill_rate, flush=True)

            realized = filled_only.group_by("q_quartile").agg([
                pl.col(adj_dmid_col_name).mean().alias("mean_adj_dmid_tq"),
                pl.col(adj_dmid_col_name).std().alias("std_adj_dmid_tq"),
                pl.col(adj_dmid_col_name).count().alias("n_fills"),
            ]).sort("q_quartile")
            print("\n  Realized side-adjusted Δmid (tick_quarters, positive = favorable) by quartile:")
            print(realized, flush=True)
            per_side = filled_only.group_by(["side", "q_quartile"]).agg([
                pl.col(adj_dmid_col_name).mean().alias("mean_adj_dmid_tq"),
                pl.col(adj_dmid_col_name).count().alias("n_fills"),
            ]).sort(["side", "q_quartile"])
            print("\n  Per-side realized side-adjusted Δmid by quartile:")
            print(per_side, flush=True)

            dmid_vals_np = filled_only[adj_dmid_col_name].to_numpy()
            q_labels_list = ["Q1 (low)", "Q2", "Q3", "Q4 (high)"]
            q_dmid = [
                filled_only.filter(pl.col("q_quartile") == lbl)[adj_dmid_col_name].to_numpy()
                for lbl in q_labels_list
            ]
            q_n = np.array([len(d) for d in q_dmid])

            rng = np.random.default_rng(42)
            n_boot = 10000
            boot_by_q = np.zeros((n_boot, 4))
            for g in range(4):
                n_g = len(q_dmid[g])
                for i in range(n_boot):
                    boot_by_q[i, g] = q_dmid[g][rng.integers(0, n_g, size=n_g)].mean()

            q_w = q_n / q_n.sum()
            naive_boot = boot_by_q @ q_w
            strat_mean = lambda boot, idx: boot[:, idx] @ (q_n[idx] / q_n[idx].sum())
            top_half_boot = strat_mean(boot_by_q, [2, 3])
            bot_half_boot = strat_mean(boot_by_q, [0, 1])
            mid_boot = strat_mean(boot_by_q, [1, 2])

            n_comparisons = 3  # top-half, bottom-half, Q-middle vs naive
            bonf_alpha = 0.05 / n_comparisons  # per-comparison α after Bonferroni
            bonf_ci_lo = (bonf_alpha / 2) * 100
            bonf_ci_hi = (1 - bonf_alpha / 2) * 100

            mid_diff = mid_boot - naive_boot
            top_diff = top_half_boot - naive_boot
            bot_diff = naive_boot - bot_half_boot  # positive = bottom-half is worse

            print("\n  " + "=" * 60)
            print("  STRATEGY COMPARISON")
            print("  " + "=" * 60)
            naive_mean = float(dmid_vals_np.mean())
            q_vals_bt = filled_only["q_score"].to_numpy()
            q_median_bt = float(np.median(q_vals_bt))
            top_half_vals = dmid_vals_np[q_vals_bt > q_median_bt]
            bot_half_vals = dmid_vals_np[q_vals_bt <= q_median_bt]

            print(f"\n    Point estimates (mean side-adjusted Δmid in tick_quarters, positive = favorable):", flush=True)
            print(f"      Naive passive (all fills):       mean={naive_mean:+.3f} tq  "
                  f"95% CI [{_ci(naive_boot)[0]:+.3f}, {_ci(naive_boot)[1]:+.3f}]", flush=True)
            print(f"      Q-filtered (top half):           mean={top_half_vals.mean():+.3f} tq  "
                  f"95% CI [{_ci(top_half_boot)[0]:+.3f}, {_ci(top_half_boot)[1]:+.3f}]", flush=True)
            print(f"      Q-avoided (bottom half):         mean={bot_half_vals.mean():+.3f} tq  "
                  f"95% CI [{_ci(bot_half_boot)[0]:+.3f}, {_ci(bot_half_boot)[1]:+.3f}]", flush=True)
            mid_mean = float(q_dmid[1].mean() * q_n[1] / (q_n[1] + q_n[2])
                             + q_dmid[2].mean() * q_n[2] / (q_n[1] + q_n[2]))
            print(f"      Q-middle (Q2+Q3, excl extremes): mean={mid_mean:+.3f} tq  "
                  f"95% CI [{_ci(mid_boot)[0]:+.3f}, {_ci(mid_boot)[1]:+.3f}]  "
                  f"n={q_n[1] + q_n[2]:,}", flush=True)

            print(f"\n    Difference vs naive (positive = improvement):", flush=True)
            print(f"      {'Strategy':<35} {'Δ mean':>8} {'95% CI':>20} {'Bonf CI (K=3)':>22} {'Sig?':>6}", flush=True)
            print(f"      {'-'*35:<35} {'-'*8:>8} {'-'*20:>20} {'-'*22:>22} {'-'*6:>6}", flush=True)
            for name, diff_boot in [
                ("Q-middle (Q2+Q3)", mid_diff),
                ("Q-filtered (top half)", top_diff),
                ("Q-avoided (bottom half, as penalty)", bot_diff),
            ]:
                d_mean = float(diff_boot.mean())
                d_ci_lo_95, d_ci_hi_95 = _ci(diff_boot, 2.5, 97.5)
                d_ci_lo_bonf, d_ci_hi_bonf = _ci(diff_boot, bonf_ci_lo, bonf_ci_hi)
                sig_95 = "✓" if (d_ci_lo_95 > 0 or d_ci_hi_95 < 0) else "✗"
                sig_bonf = "✓" if (d_ci_lo_bonf > 0 or d_ci_hi_bonf < 0) else "✗"
                print(f"      {name:<35} {d_mean:+>8.3f}  "
                      f"[{d_ci_lo_95:+.3f}, {d_ci_hi_95:+.3f}]  "
                      f"[{d_ci_lo_bonf:+.3f}, {d_ci_hi_bonf:+.3f}]  "
                      f"{sig_bonf:>6}", flush=True)
            print(f"      (Bonferroni correction: K={n_comparisons}, α_per_comparison={bonf_alpha:.4f})", flush=True)

            print("\n    Per-quartile breakdown:", flush=True)
            for g, lbl in enumerate(q_labels_list):
                lo, hi = _ci(boot_by_q[:, [g]])
                print(f"    {lbl}: mean={q_dmid[g].mean():+.3f} tq  "
                      f"95% CI [{lo:+.3f}, {hi:+.3f}]  n={q_n[g]:,}", flush=True)

            per_day = filled_only.group_by(["day", "q_quartile"]).agg([
                pl.col(adj_dmid_col_name).mean().alias("mean_adj_dmid_tq"),
                pl.col(adj_dmid_col_name).count().alias("n_fills"),
            ]).sort(["day", "q_quartile"])
            print("\n    Per-day breakdown:")
            print(per_day, flush=True)

            print("\n  Q3 vs Q4 FEATURE PROFILE", flush=True)
            all_q3_feats, all_q4_feats = [], []
            for test_key in ["test_day_8", "test_day_9"]:
                if test_key not in data:
                    continue
                td = data[test_key]
                Xt = X_test[test_key]
                p_fill = bt_m1.predict_proba(Xt)
                p_toxic = bt_m2.predict_proba(Xt)
                q_scores = p_fill * (1.0 - p_toxic)
                filled = td[fill_col_bt].to_numpy().astype(bool)
                filled_idx = np.where(filled)[0]
                if len(filled_idx) == 0:
                    continue
                filled_q = q_scores[filled]
                order = np.argsort(filled_q)
                n_f = len(filled_q)
                labels = np.full(n_f, "", dtype=object)
                for qi in range(4):
                    s, e = qi * n_f // 4, (qi + 1) * n_f // 4
                    labels[order[s:e]] = ["Q1 (low)", "Q2", "Q3", "Q4 (high)"][qi]
                q3_idx = filled_idx[labels == "Q3"]
                q4_idx = filled_idx[labels == "Q4 (high)"]
                if len(q3_idx) > 0:
                    all_q3_feats.append(Xt[q3_idx])
                if len(q4_idx) > 0:
                    all_q4_feats.append(Xt[q4_idx])

            plot_feat_names: list[str] = []
            plot_q3_vals: list[float] = []
            plot_q4_vals: list[float] = []
            if all_q3_feats and all_q4_feats:
                q3_feats = np.concatenate(all_q3_feats, axis=0)
                q4_feats = np.concatenate(all_q4_feats, axis=0)
                # Nan-aware means over observed values, with coverage
                # counts. Features with zero observations in either
                # group are omitted from the ranking and reported.
                feat_profile, omitted_feats = feature_profile_difference(
                    q3_feats, q4_feats, feature_cols
                )
                if omitted_feats:
                    print(f"\n    Omitted from feature ranking (no observed values in a group): {', '.join(omitted_feats)}", flush=True)
                n_ranked = feat_profile.height
                print(f"\n    Top-20 features by Q4-Q3 mean difference ({n_ranked} ranked of {len(feature_cols)}):\n")
                print(f"    {'Feature':<45} {'Q3 mean':>10} {'Q3 n':>8} {'Q4 mean':>10} {'Q4 n':>8} {'Q4-Q3':>10}")
                print(f"    {'-'*45:<45} {'-'*10:>10} {'-'*8:>8} {'-'*10:>10} {'-'*8:>8} {'-'*10:>10}")
                for row in feat_profile.head(20).rows(named=True):
                    print(f"    {row['feature']:<45} {row['q3_mean']:>10.4f} "
                          f"{row['q3_n']:>8d} {row['q4_mean']:>10.4f} "
                          f"{row['q4_n']:>8d} {row['diff_q4_minus_q3']:>+10.4f}")
                feat_profile.write_csv(str(bt_output_dir / "q3_vs_q4_feature_profile.csv"))
                top5 = feat_profile.head(5)
                plot_feat_names = top5["feature"].to_list()
                plot_q3_vals = top5["q3_mean"].to_list()
                plot_q4_vals = top5["q4_mean"].to_list()

            plot_path = bt_output_dir / "u_shape_quartile.png"
            fill_rate_vals = fill_rate.sort("q_quartile")["fill_rate"].to_numpy()

            quartile_labels = q_labels_list
            q_means = np.array([q_dmid[g].mean() for g in range(4)])
            q_ci_lo = np.array([_ci(boot_by_q[:, [g]])[0] for g in range(4)])
            q_ci_hi = np.array([_ci(boot_by_q[:, [g]])[1] for g in range(4)])

            fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5.5))

            colors_bar = ["#e74c3c", "#f39c12", "#27ae60", "#e74c3c"]
            x = np.arange(4)
            ax1.bar(x, q_means, 0.6, color=colors_bar, edgecolor="white", linewidth=0.5)
            ax1.errorbar(x, q_means,
                         yerr=[q_means - q_ci_lo, q_ci_hi - q_means],
                         fmt="none", capsize=4, capthick=1.5, color="black", elinewidth=1.5)
            ax1.axhline(0, color="gray", linestyle="-", alpha=0.3)
            ax1.set_xticks(x)
            ax1.set_xticklabels(quartile_labels, fontsize=11)
            ax1.set_ylabel("Mean side-adjusted Δmid (tick_quarters, positive = favorable)", fontsize=12)
            ax1.set_title(f"Realized side-adjusted Δmid by Q Quartile\n(fill={BT_FH/1e9:.1f}s, adverse={BT_TH/1e9:.1e}s)",
                          fontsize=13, fontweight="bold")
            ax1.grid(axis="y", alpha=0.3)
            for i in range(4):
                ax1.text(i, q_means[i] + (0.015 if q_means[i] >= -0.20 else -0.025),
                         f"{q_means[i]:+.3f}\n[{q_ci_lo[i]:.3f}, {q_ci_hi[i]:.3f}]",
                         ha="center", va="bottom" if q_means[i] >= -0.20 else "top",
                         fontsize=8.5, color="black")
                ax1.text(i, q_means[i] - 0.06, f"n={q_n[i]:,}\nfill={fill_rate_vals[i]:.1%}",
                         ha="center", va="top", fontsize=7.5, color="gray")
            # U-shape arc annotation
            ax1.annotate("", xy=(0.3, -0.190), xytext=(1.7, -0.190),
                         arrowprops=dict(arrowstyle="<->", color="gray", lw=1.5, linestyle="--"))
            ax1.text(1.0, -0.185, "U-shape", ha="center", fontsize=8.5,
                     color="gray", style="italic")

            short_names = {
                "imbalance_10": "Book imbalance (10-level)",
                "ask_ct_00": "Ask order count at touch",
                "midprice_delta_100000000ns": "Mid-price Δ last 100ms",
                "touch_churn_bid": "Bid churn at touch",
                "touch_churn_ask": "Ask churn at touch",
                "bid_ct_00": "Bid order count at touch",
                "ask_sz_00": "Ask size at touch",
                "ask_size_tq": "Ask size at touch",
            }
            plot_labels = [short_names.get(n, n) for n in plot_feat_names]
            y = np.arange(len(plot_feat_names))
            height = 0.35
            ax2.barh(y + height/2, plot_q3_vals, height, label="Q3 (best realized)",
                     color="#27ae60", alpha=0.85)
            ax2.barh(y - height/2, plot_q4_vals, height, label="Q4 (regressed)",
                     color="#e74c3c", alpha=0.85)
            ax2.set_yticks(y)
            ax2.set_yticklabels(plot_labels, fontsize=9)
            ax2.set_xlabel("Z-score (mean per quartile)", fontsize=11)
            ax2.set_title("Q3 vs Q4 — Top Discriminating Features", fontsize=13, fontweight="bold")
            ax2.axvline(0, color="gray", linestyle="-", alpha=0.3)
            ax2.legend(fontsize=9, loc="lower right")

            plt.tight_layout()
            plt.savefig(str(plot_path), dpi=200)
            plt.close()
            print(f"  U-shape plot: {plot_path}", flush=True)

            fill_rate.write_csv(str(bt_output_dir / "fill_rate_by_quartile.csv"))
            realized.write_csv(str(bt_output_dir / "realized_dmid_by_quartile.csv"))
            per_day.write_csv(str(bt_output_dir / "per_day_breakdown.csv"))
            with open(bt_output_dir / "summary.txt", "w") as f:
                f.write(f"Backtest: fill={BT_FH/1e9:.1f}s × adverse={BT_TH/1e9:.1e}s\n\n")
                f.write(f"Naive passive (all fills, side-adjusted):       mean={naive_mean:+.3f} tq\n")
                f.write(f"Q-filtered (top half of Q, side-adjusted):      mean={top_half_vals.mean():+.3f} tq\n")
                f.write(f"Q-avoided (bottom half of Q, side-adjusted):    mean={bot_half_vals.mean():+.3f} tq\n")
                f.write(f"Q-middle (Q2+Q3, excl extremes, side-adjusted): mean={mid_mean:+.3f} tq\n\n")
                f.write("Quartile breakdown:\n")
                for g, lbl in enumerate(q_labels_list):
                    lo, hi = _ci(boot_by_q[:, [g]])
                    f.write(f"  {lbl}: mean={q_dmid[g].mean():+.3f} tq "
                            f"95% CI [{lo:+.3f}, {hi:+.3f}] n={q_n[g]:,}\n")
            print(f"\n  Backtest results saved to {bt_output_dir}/", flush=True)
            
print("\n" + "=" * 70)
print("SUMMARY")
print("=" * 70)

s1_df = pl.DataFrame(stage1_results)
s2_df = pl.DataFrame(stage2_results)

print(f"\nBest Stage 1 model: {best_s1_name.upper()} (mean val AUC = {best_s1_auc:.4f})", flush=True)
print(f"\nStage 1 — Fill-probability AUCs ({best_s1_name.upper()}):", flush=True)
for row in s1_df.filter(pl.col("model") == best_s1_name).iter_rows(named=True):
    print(f"  h={row['horizon']/1e9:.1f}s  "
          f"train={row['auc_train']:.4f}  val={row['auc_val']:.4f}  "
          f"day8={row['auc_test_day_8']:.4f}  day9={row['auc_test_day_9']:.4f}  "
          f"Brier(val)={row['brier_val']:.4f}", flush=True)

print(f"\nStage 2 — Toxic (conditional on fill) AUCs ({best_s1_name.upper()}):", flush=True)
if len(s2_df) > 0:
    print(f"  {'fill_h':>6s} {'adv_T':>6s}  "
          f"{'train':>8s} {'val':>8s} {'day8':>8s} {'day9':>8s}  "
          f"{'PR-AUC(val)':>12s} {'Brier(val)':>10s}  {'val_fill%':>10s}",
          flush=True)
    print(f"  {'-'*6:>6s} {'-'*6:>6s}  "
          f"{'-'*8:>8s} {'-'*8:>8s} {'-'*8:>8s} {'-'*8:>8s}  "
          f"{'-'*12:>12s} {'-'*10:>10s}  {'-'*10:>10s}",
          flush=True)
    for row in s2_df.iter_rows(named=True):
        print(f"  h={row['fill_horizon']/1e9:.1f}s  T={row['adverse_horizon']/1e9:.1e}s  "
              f"{row['auc_train']:.4f}  {row['auc_val']:.4f}  "
              f"{row['auc_test_day_8']:.4f}  {row['auc_test_day_9']:.4f}  "
              f"{row['pr_auc_val']:.4f}       {row['brier_val']:.4f}     "
              f"{row['fill_rate_val']:>9.1f}%",
              flush=True)


s1_df.write_csv(str(output_dir / "metrics_stage1.csv"))
s2_df.write_csv(str(output_dir / "metrics_stage2.csv"))
print(f"\nStage 1 metrics: {output_dir / 'metrics_stage1.csv'}", flush=True)
print(f"Stage 2 metrics: {output_dir / 'metrics_stage2.csv'}", flush=True)
print(f"Plots saved to {plot_dir}/", flush=True)
print(f"Best Stage 1 model used for Stage 2: {best_s1_name.upper()}", flush=True)
