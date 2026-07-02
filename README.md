# L2 Execution Quality Model — Two-Stage Fill + Adverse Selection Prediction

## Data Requirements
You will need to provide your own CME MBO data, preferrably Databento's MBO feed for `ESM6`, as I'm not sure it will work with other sources.
See [Reproducibility](#reproducibility) for what's needed.

Expected data layout:
```
data/
├── one_day_val/          # Pre-built parquet files (see Reproducibility)
│   ├── day_1.parquet
│   ├── day_2.parquet
│   └── ...
└── GLBX-20260615-XXXX/   # Raw MBO data (Databento export)
    ├── 20260601.parquet
    ├── 20260602.parquet
    └── ...
```

---

## Installation

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Dependencies: `numpy`, `polars`, `scikit-learn`, `matplotlib`, `pyarrow`. The `databento` package is gated with a try/except import — only needed if re-exporting from raw MBO.

---

## Usage

```bash
# Full evaluation: Stage 1 + Stage 2 metrics, plots, feature importance
make reproduce

# Same + dmid backtest: quartile analysis, U-shape plot, strategy comparison
make reproduce-backtest

# Run core tests
make test
```

The evaluation script is configurable via environment variables:

```bash
# Train both LR and RF for Stage 1, pick best for Stage 2
USE_MODELS=lr,rf make reproduce

# Run backtest on a different (fill, adverse) pair
BT_FH=5000000000 BT_TH=10000000 RUN_BACKTEST=1 python -m qsim.run_adverse
```

Outputs go to `results/adverse/`:
- `metrics_stage1.csv` / `metrics_stage2.csv` — per-horizon AUC, Brier, PR-AUC, bootstrap CIs
- `feature_importance.csv` — permutation importance (model-agnostic)
- `lr_coefficients.csv` — signed LR coefficients (interpretability)
- `plots/` — ROC curves, PR curves, feature importance, per-day AUC
- `backtest/` — quartile breakdown, bootstrap CIs, U-shape plot, Q3 vs Q4 feature profile

---

## Architecture

The pipeline processes one trading day at a time using Polars streaming:

```
Raw MBO (L3)  ──→  Book reconstruction  ──→  L2 snapshots  ──→  Features (78 cols)
                      │                                                │
                      ↓                                                │
                  Fill labels (time-based horizons)                    │
                      │                                                │
                      └──────────→  Dataset (train/val/test) ←─────────┘
                                         │
                                    Stage 1: P(fill | X)
                                         │
                                    Stage 2: P(adverse | fill, X)
                                         │
                                    Q = Stage 1 × (1 − Stage 2)
                                         │
                                    Backtest: quartile analysis
```

### Core modules (`qsim/`)

| Module | Purpose |
|--------|---------|
| `pipeline.py` | MBO data loading and L3Event normalization |
| `l3_recon.py` | FIFO order-book reconstruction from MBO events |
| `l2_features.py` | 78 L2 features from book snapshots (no look-ahead) |
| `dataset.py` | Walk-forward train/val/test split, feature scaling |
| `models.py` | LR, RF, NaiveBaseline classifiers |
| `evaluate.py` | Metrics, plots, permutation test, Q-score functions |
| `run_adverse.py` | **Main script** — two-stage training, evaluation, backtest |

### Export pipeline (`scripts/`)

| Script | Purpose |
|--------|---------|
| `export_days.py` | MBO replay → snapshots → features → fill labels → adverse labels → parquet |

### Data flow

1. **Book reconstruction** (`l3_recon.py`): Replay MBO events through a per-order FIFO queue state machine. Cross-validate total quantities against L2 aggregates.
2. **Snapshot generation** (`l3_recon.py`): Every `F_LAST` boundary, capture the full L2 book state (10 best bid/ask levels).
3. **Feature extraction** (`l2_features.py`): 78 features from each snapshot — price levels, sizes, order counts, spread, microprice, imbalance, midprice deltas, volatility, touch churn, touch staleness.
4. **Label generation** (`export_days.py`): Two-stage labels — fill indicators per time horizon (100ms, 1s, 5s), plus adverse selection indicators per post-fill horizon (10ms, 100ms, 1s).
5. **Training** (`run_adverse.py`): Walk-forward split (train days 1–6, val day 7, test days 8–9). Stage 1 trains on all rows; Stage 2 trains on filled rows only. Best model class (LR vs RF) auto-selected by mean val AUC.
6. **Backtest** (`run_adverse.py` with `RUN_BACKTEST=1`): Retrain on train+val combined, compute Q scores on test days, split into quartiles, compare realized Δmid, bootstrap CIs, Bonferroni correction.

---

## Reproducibility

To reproduce the full pipeline, you need:

1. **CME MBO data** for ES front-month futures (`ESM6`) — sourced from Databento or another L3 provider. The export script processes one day at a time:
   ```bash
   cd scripts && PYTHONPATH=.. python -c "
   from export_days import _process_one_day
   _process_one_day('20260601', 1)  # date string, day index
   "
   ```

2. The export produces parquet files in `data/one_day_val/` with 88 columns (78 L2 features + timestamps + fill labels + toxic labels + dmid values). Once these exist, the evaluation is fully reproducible:
   ```bash
   make reproduce          # full evaluation
   make reproduce-backtest # evaluation + backtest
   ```

Pre-built parquet files are not included due to data licensing restrictions. If you have access to the same Databento MBO feed (`GLBX-20260615-X8CTJLESUP`), running `export_days.py` on all 9 days produces the required files.

---

## References

- Moallemi, C.C. & Yuan, K. (2017). "A Model for Queue Position Valuation in a Limit Order Book."
- Glosten, L.R. & Milgrom, P.R. (1985). "Bid, Ask and Transaction Prices in a Specialist Market with Heterogeneously Informed Traders." *Journal of Financial Economics*, 14(1), pp. 71–100.
- Lalor, L. & Swishchuk, A. (2024). "Market Simulation under Adverse Selection." arXiv:2409.12721.
