"""Permutation test: shuffle labels and re-train to confirm no leakage.

Usage: python scripts/permutation_test.py

If AUC with shuffled labels stays >0.55, there is structural leakage.
If AUC drops to ~0.50, the model is learning real temporal patterns.
"""

import polars as pl
import numpy as np
from qsim.dataset import DatasetConfig, build_dataset
from qsim.evaluate import permutation_test
from qsim.models import LR

# ── Load data ──────────────────────────────────────────────────────────────
horizon_ns = 100_000_000
config = DatasetConfig(
    data_dir="results/one_day_val",
    horizons_ns=(horizon_ns,),
)
data = build_dataset(config)
print(f"Train: {data['train'].shape[0]} rows")
print(f"Val: {data['val'].shape[0]} rows")

# ── Feature columns ────────────────────────────────────────────────────────
skip_cols = {"timestamp_ns", "day_index", f"filled_{horizon_ns}ns"}
feature_cols = [c for c in data["train"].columns if c not in skip_cols]
print(f"Features: {len(feature_cols)} cols")

# ── Prepare arrays ─────────────────────────────────────────────────────────
X_train = data["train"][feature_cols].to_numpy()
y_train = data["train"][f"filled_{horizon_ns}ns"].to_numpy()

X_val = data["val"][feature_cols].to_numpy()
y_val = data["val"][f"filled_{horizon_ns}ns"].to_numpy()

# ── Real AUC (for reference) ───────────────────────────────────────────────
m = LR()
m.fit(X_train, y_train)
y_pred = m.predict_proba(X_val)
from sklearn.metrics import roc_auc_score
real_auc = roc_auc_score(y_val, y_pred)
print(f"\nReal LR AUC (val): {real_auc:.4f}")

# ── Permutation test ──────────────────────────────────────────────────────
print(f"\nPermutation test ({5} shuffles, val set)...")
result = permutation_test(
    LR,
    X_val,
    y_val,
    n_permutations=5,
)
print(f"\nResults:")
print(f"  Real AUC:         {result['real_auc']:.4f}")
print(f"  Permuted AUC:     {result['mean_auc']:.4f} ± {result['std_auc']:.4f}")
print(f"  All permuted:     {[f'{a:.4f}' for a in result['permuted_aucs']]}")
print(f"  Verdict:          {'LEAKAGE DETECTED' if result['mean_auc'] > 0.55 else 'CLEAN (no leakage)'}")
