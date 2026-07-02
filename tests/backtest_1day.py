import polars as pl
import time as timelib
from qsim.pipeline import load_day_mbo
from qsim.l3_recon import Book, reconstruct_queue
from qsim.l2_features import extract_features
from qsim.dataset import build_dataset, DatasetConfig
from qsim.models import LR
from qsim.backtest import run_backtest

t0 = timelib.time()

events = load_day_mbo("data/GLBX-20260615-X8CTJLESUP/20260607.parquet")
labels = reconstruct_queue(events)

book = Book()
snapshots: list[dict] = []
for event in events:
    book.apply(event)
    if event.flags & 128:
        snapshots.append(book.snapshot(timestamp_ns=event.timestamp_ns))
df_snap = pl.from_dicts(snapshots).filter(pl.col("bid_px_00").is_not_null() & pl.col("ask_px_00").is_not_null())
print(f"Snapshots: {len(df_snap)}")

features = extract_features(df_snap).collect()
print(features.describe())

label_rows = []
for feature_label in labels:
    label_rows.append({
        "timestamp_ns": feature_label.timestamp_ns,
        f"filled_{feature_label.horizon_ns}ns": int(feature_label.filled_within_horizon),
        "horizon_ns": feature_label.horizon_ns,
    })
labels_df = pl.DataFrame(label_rows).group_by("timestamp_ns").agg(pl.all().max())
joined = features.join(labels_df, on="timestamp_ns",how="inner")

horizon = 1_000_000_000 # 1s
y_col = f"filled_{horizon}ns"
feature_cols = [c for c in joined.columns if not c.startswith("filled_") and c != "horizon_ns"]

train_data = joined.filter(pl.col(y_col).is_not_null()).drop_nulls(subset=feature_cols)
X_train = train_data[feature_cols].to_numpy()
y_train = train_data[y_col].to_numpy()

model = LR()
model.fit(X_train, y_train)

naive = run_backtest(train_data, target_qty=10, strategy="naive")
predicted = run_backtest(train_data, target_qty=10, strategy="predicted", model=model, threshold=0.5)
aggressive = run_backtest(train_data, target_qty=10, strategy="aggressive")

print(f"{'Strategy':<15} {'IS(tq)':>8} {'Filled':>8} {'Rate':>6} {'Attempts':>8}")
print("-" * 50)
for r in [naive, predicted, aggressive]:
    print(f"{r.config['strategy']:<15} {r.total_shortfall_tq:>8.1f} {r.filled_qty:>8.0f} {r.fill_rate:>6.1%} {r.n_attempts:>8}")

elapsed = timelib.time() - t0
print(f"\nTotal time: {elapsed:.1f}s")