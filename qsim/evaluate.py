"""Evaluation metrics and per-day analysis for fill-probability models.

Provides the full evaluation contract: ROC-AUC, Brier score, precision at
10% recall, calibration curves, per-day breakdown, and error analysis.

All functions accept numpy arrays, not DataFrames — callers convert.
"""

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import polars as pl
from sklearn.calibration import calibration_curve
from sklearn.metrics import (
    brier_score_loss,
    precision_score,
    recall_score,
    roc_auc_score,
    roc_curve,
)


def evaluate_model(
    y_true: np.ndarray,
    y_pred_proba: np.ndarray,
    model_name: str = "",
) -> dict[str, float]:
    """Compute all evaluation metrics for one model on one test set.

    Returns
    -------
    dict with keys: auc, brier, precision_at_10pct_recall,
                    calibration_slope, calibration_intercept
    """
    if np.unique(y_true).size < 2:
        return {
            "model": model_name,
            "auc": float("nan"),
            "brier": float("nan"),
            "precision_at_10pct_recall": float("nan"),
            "calibration_slope": float("nan"),
            "calibration_intercept": float("nan"),
        }

    auc = roc_auc_score(y_true, y_pred_proba)
    brier = brier_score_loss(y_true, y_pred_proba)

    # Precision at 10% recall: find threshold that gives recall >= 0.10
    precisions, recalls, thresholds = _precision_recall_curve(y_true, y_pred_proba)
    prec_at_10 = 0.0
    for p, r in zip(precisions, recalls):
        if r >= 0.10:
            prec_at_10 = p
            break

    # Calibration curve → fit line, extract slope & intercept
    prob_true, prob_pred = calibration_curve(y_true, y_pred_proba, n_bins=10)
    if len(prob_true) >= 2:
        coeffs = np.polyfit(prob_pred, prob_true, deg=1)
        cal_slope, cal_intercept = float(coeffs[0]), float(coeffs[1])
    else:
        cal_slope, cal_intercept = float("nan"), float("nan")

    return {
        "model": model_name,
        "auc": round(auc, 4),
        "brier": round(brier, 4),
        "precision_at_10pct_recall": round(prec_at_10, 4),
        "calibration_slope": round(cal_slope, 4),
        "calibration_intercept": round(cal_intercept, 4),
    }


def evaluate_per_day(
    model,
    test_days: dict[str, pl.DataFrame],
    horizon_ns: int,
    model_name: str,
    feature_cols: list[str] | None = None,
) -> dict[str, dict[str, float]]:
    """Evaluate model on each test day separately.

    Parameters
    ----------
    model : trained model with predict_proba
    test_days : dict mapping 'test_day_N' → DataFrame with features + labels
    horizon_ns : int — which horizon to evaluate
    model_name : str — label for results
    feature_cols : list[str], optional — which columns to use as features.
        If None, inferred by excluding ``filled_*``, ``timestamp_ns``,
        and ``day_index``.

    Returns
    -------
    {day_name: {auc: ..., brier: ..., ...}}
    """
    y_col = f"filled_{horizon_ns}ns"
    if feature_cols is None:
        feature_cols = [c for c in next(iter(test_days.values())).columns if not c.startswith("filled_") and c not in ("timestamp_ns", "day_index")]

    results = {}
    for day_name, df in test_days.items():
        y_true = df[y_col].to_numpy()
        X = df[feature_cols].to_numpy()
        y_pred = model.predict_proba(X)
        metrics = evaluate_model(y_true, y_pred, model_name=model_name)
        results[day_name] = metrics
    return results


def plot_roc_curves(
    all_results: dict[str, dict[str, float]],
    y_true: np.ndarray,
    y_pred_by_model: dict[str, np.ndarray],
    output_path: str,
) -> None:
    """Plot ROC curves for multiple models on the same axes."""
    plt.figure(figsize=(8, 6))
    for model_name, y_pred in y_pred_by_model.items():
        fpr, tpr, _ = roc_curve(y_true, y_pred)
        auc = all_results.get(model_name, {}).get("auc", 0)
        plt.plot(fpr, tpr, label=f"{model_name} (AUC={auc:.3f})")

    plt.plot([0, 1], [0, 1], "k--", label="Random (AUC=0.50)")
    plt.xlim(0, 1)
    plt.ylim(0, 1)
    plt.xlabel("False Positive Rate")
    plt.ylabel("True Positive Rate")
    plt.title("ROC Curves")
    plt.legend(loc="lower right")
    plt.tight_layout()
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(output_path, dpi=150)
    plt.close()


def plot_calibration_curves(
    y_true: np.ndarray,
    y_pred_by_model: dict[str, np.ndarray],
    output_path: str,
    n_bins: int = 10,
) -> None:
    """Plot calibration curves for multiple models."""
    plt.figure(figsize=(8, 6))
    for model_name, y_pred in y_pred_by_model.items():
        prob_true, prob_pred = calibration_curve(y_true, y_pred, n_bins=n_bins)
        plt.plot(prob_pred, prob_true, "o-", label=model_name)

    plt.plot([0, 1], [0, 1], "k--", label="Perfectly calibrated")
    plt.xlim(0, 1)
    plt.ylim(0, 1)
    plt.xlabel("Mean Predicted Probability")
    plt.ylabel("Observed Fraction of Positives")
    plt.title("Calibration Curves")
    plt.legend(loc="lower right")
    plt.tight_layout()
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(output_path, dpi=150)
    plt.close()


def plot_per_day_auc(
    per_day_results: dict[str, dict[str, float]],
    output_path: str,
) -> None:
    """Plot per-day AUC as grouped bars."""
    days = sorted(per_day_results.keys())
    models = sorted({v["model"] for v in per_day_results.values()})

    x = np.arange(len(days))
    width = 0.8 / len(models)

    plt.figure(figsize=(10, 6))
    for i, model_name in enumerate(models):
        aucs = [
            per_day_results.get(f"{day}_{model_name}", {}).get("auc", 0)
            for day in days
        ]
        plt.bar(x + i * width, aucs, width, label=model_name)

    plt.xticks(x + width * (len(models) - 1) / 2, days, rotation=45)
    plt.ylabel("ROC-AUC")
    plt.title("Per-Day AUC by Model")
    plt.axhline(0.5, color="gray", linestyle="--", alpha=0.7, label="Random (0.50)")
    plt.legend()
    plt.tight_layout()
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(output_path, dpi=150)
    plt.close()


def error_analysis(
    y_true: np.ndarray,
    y_pred_proba: np.ndarray,
    features: pl.DataFrame,
    output_path: str,
) -> pl.DataFrame:
    """Analyze where predictions fail, grouped by feature quantiles.

    For each feature, splits data into quartiles and reports AUC and
    mean error within each quartile.

    Returns a DataFrame with one row per (feature, quartile) pair.
    """
    rows = []
    for col in features.columns:
        col_data = features[col].to_numpy()
        # Skip constant columns
        if np.nanstd(col_data) == 0:
            continue
        # Quartile boundaries
        qs = np.nanpercentile(col_data, [0, 25, 50, 75, 100])
        for i in range(4):
            mask = (col_data >= qs[i]) & (col_data <= qs[i + 1])
            if mask.sum() < 10:
                continue
            y_q = y_true[mask]
            p_q = y_pred_proba[mask]
            if np.unique(y_q).size < 2:
                auc_q = float("nan")
            else:
                auc_q = roc_auc_score(y_q, p_q)
            mae = np.abs(y_q - p_q).mean()
            rows.append({
                "feature": col,
                "quartile": f"Q{i+1}",
                "range": f"{qs[i]:.2f}–{qs[i+1]:.2f}",
                "n": int(mask.sum()),
                "auc": round(auc_q, 4),
                "mean_abs_error": round(mae, 4),
            })

    result = pl.DataFrame(rows)
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    result.write_csv(output_path)
    return result


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _precision_recall_curve(
    y_true: np.ndarray,
    y_pred: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Minimal precision-recall computation (avoids sklearn dep)."""
    thresholds = np.sort(np.unique(np.round(y_pred, decimals=4)))[::-1]
    precisions, recalls = [], []
    for t in thresholds:
        pred = (y_pred >= t).astype(int)
        tp = ((pred == 1) & (y_true == 1)).sum()
        fp = ((pred == 1) & (y_true == 0)).sum()
        fn = ((pred == 0) & (y_true == 1)).sum()
        precisions.append(tp / (tp + fp) if (tp + fp) > 0 else 1.0)
        recalls.append(tp / (tp + fn) if (tp + fn) > 0 else 1.0)
    return np.array(precisions), np.array(recalls), thresholds


def permutation_test(
    model_cls,
    X: np.ndarray,
    y: np.ndarray,
    n_permutations: int = 5,
    model_kwargs: dict | None = None,
) -> dict:
    """Train model with shuffled labels to detect structural leakage.

    Shuffles the label array, re-trains, and evaluates AUC.  If the real
    model is learning genuine temporal patterns, permuted AUC should be
    ~0.50.  If permuted AUC stays high (>0.55), there is structural leakage
    (row-ordering dependence, stale features, etc.).

    Parameters
    ----------
    model_cls : class
        Uninstantiated sklearn-compatible model class.
    X : np.ndarray
        Feature matrix (same as used for real training).
    y : np.ndarray
        Label vector (will be shuffled internally).
    n_permutations : int
        Number of shuffles (default 5).
    model_kwargs : dict, optional
        Passed to model constructor.

    Returns
    -------
    dict with keys: permuted_aucs (list), mean_auc, std_auc, real_auc
    """
    if model_kwargs is None:
        model_kwargs = {}

    m = model_cls(**model_kwargs)
    m.fit(X, y)
    real_auc = roc_auc_score(y, m.predict_proba(X))

    permuted_aucs = []
    rng = np.random.default_rng(42)
    for i in range(n_permutations):
        y_shuffled = y.copy()
        rng.shuffle(y_shuffled)
        if np.unique(y_shuffled).size < 2:
            permuted_aucs.append(float("nan"))
            continue
        m = model_cls(**model_kwargs)
        m.fit(X, y_shuffled)
        auc = roc_auc_score(y_shuffled, m.predict_proba(X))
        permuted_aucs.append(auc)
        print(f"  Permutation {i+1}/{n_permutations}: AUC={auc:.4f}")

    mean_auc = float(np.nanmean(permuted_aucs)) if permuted_aucs else float("nan")
    std_auc = float(np.nanstd(permuted_aucs)) if permuted_aucs else float("nan")
    return {
        "permuted_aucs": permuted_aucs,
        "mean_auc": mean_auc,
        "std_auc": std_auc,
        "real_auc": float(real_auc),
    }


# ---------------------------------------------------------------------------
# Stage 2: Adverse selection evaluation + Q-score composition
# ---------------------------------------------------------------------------


def evaluate_toxic_model(
    y_true_toxic: np.ndarray,
    y_pred_toxic_proba: np.ndarray,
    y_filled_mask: np.ndarray,
    model_name: str = "",
) -> dict[str, float]:
    """Evaluate a Stage 2 toxic-fill classifier on the filled subset only.

    Parameters
    ----------
    y_true_toxic : np.ndarray
        Binary ground truth: 1 = toxic fill (mid dropped >= 1 tq post-fill).
        This array includes ALL rows (filled + unfilled); unfilled rows
        should have NaN/0 in the toxic column.
    y_pred_toxic_proba : np.ndarray
        Predicted probability of toxic fill from the Stage 2 model.
        Shape matches y_true_toxic.
    y_filled_mask : np.ndarray, bool
        Boolean mask: True for rows where a fill actually occurred.
        Only these rows are used for evaluation.
    model_name : str, optional
        Label for the results dict.

    Returns
    -------
    dict with keys: model, auc, brier, n_filled.
    auc and brier will be NaN if < 2 unique target values in the filled subset.
    """
    # Filter to filled rows only — you can't evaluate adverse on unfilled orders
    y_true = y_true_toxic[y_filled_mask]
    y_pred = y_pred_toxic_proba[y_filled_mask]

    # Drop any rows where the prediction or target is NaN (occurs when a adverse
    # horizon check couldn't complete before the end of the data stream)
    valid = ~np.isnan(y_true) & ~np.isnan(y_pred)
    y_true = y_true[valid]
    y_pred = y_pred[valid]

    n_filled = int(valid.sum())
    unique_vals = np.unique(y_true)

    if unique_vals.size < 2:
        # All fills were non-toxic (or all toxic) — can't compute AUC
        return {
            "model": model_name,
            "auc": float("nan"),
            "brier": float("nan"),
            "n_filled": n_filled,
        }

    auc = roc_auc_score(y_true, y_pred)
    brier = brier_score_loss(y_true, y_pred)

    return {
        "model": model_name,
        "auc": round(auc, 4),
        "brier": round(brier, 4),
        "n_filled": n_filled,
    }


def compute_q_score(
    p_fill: np.ndarray,
    p_not_toxic_given_fill: np.ndarray,
) -> np.ndarray:
    """Compute the two-stage execution quality score Q(X).

    Q(X) = P(fill | X) × P(not-toxic | fill, X)

    This is the UNCONDITIONAL expected quality: for any observation (not
    conditional on having filled), Q is the probability that (a) we fill
    AND (b) the fill is not toxic.

    Both inputs must be predicted probabilities in [0, 1].

    Parameters
    ----------
    p_fill : np.ndarray
        P(fill | X) from the Stage 1 model (fill-probability).
    p_not_toxic_given_fill : np.ndarray
        1 − P(toxic | fill, X) from the Stage 2 model.

    Returns
    -------
    np.ndarray
        Q scores, element-wise product, range [0, 1].
    """
    return p_fill * p_not_toxic_given_fill


def evaluate_q_score(
    q_scores: np.ndarray,
    y_filled_mask: np.ndarray | None = None,
) -> dict[str, float]:
    """Report summary statistics of the Q score distribution.

    Parameters
    ----------
    q_scores : np.ndarray
        Q(X) values for all observations, range [0, 1].
    y_filled_mask : np.ndarray, bool, optional
        Boolean mask separating filled vs unfilled rows.
        If provided, reports statistics for both subsets separately.

    Returns
    -------
    dict with keys for mean/median/percentile Q scores.
    All NaN-aware (handles NaNs gracefully).
    """
    result = {
        "mean_q_all": float(np.nanmean(q_scores)),
        "median_q_all": float(np.nanmedian(q_scores)),
        "q_std_all": float(np.nanstd(q_scores)),
        "q_min_all": float(np.nanmin(q_scores)),
        "q_max_all": float(np.nanmax(q_scores)),
    }

    # Also report Q at 10th and 90th percentiles
    result["q_at_10"] = float(np.nanpercentile(q_scores, 10))
    result["q_at_90"] = float(np.nanpercentile(q_scores, 90))

    if y_filled_mask is not None:
        q_filled = q_scores[y_filled_mask]
        q_unfilled = q_scores[~y_filled_mask]

        result["mean_q_filled"] = float(np.nanmean(q_filled)) if len(q_filled) > 0 else float("nan")
        result["mean_q_unfilled"] = float(np.nanmean(q_unfilled)) if len(q_unfilled) > 0 else float("nan")
        result["median_q_filled"] = float(np.nanmedian(q_filled)) if len(q_filled) > 0 else float("nan")
        result["n_filled"] = int(y_filled_mask.sum())
        result["n_unfilled"] = int((~y_filled_mask).sum())
    else:
        result["mean_q_filled"] = float("nan")
        result["mean_q_unfilled"] = float("nan")
        result["median_q_filled"] = float("nan")
        result["n_filled"] = 0
        result["n_unfilled"] = 0

    return result
