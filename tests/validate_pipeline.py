"""1-day pipeline validation — single pass."""

import time as timelib
from pathlib import Path
from qsim.pipeline import load_day_mbo
from qsim.l3_recon import Book, ActiveLabel, FillLabel, spawn_label
from qsim.l2_features import extract_features
import polars as pl

t0 = timelib.time()

DIR = Path("data/GLBX-20260615-X8CTJLESUP")
date_str = "20260607"

parquet_path = DIR / f"{date_str}.parquet"
output_path = f"output/{date_str}_desc.csv"

events = load_day_mbo(parquet_path)
print(f"Loaded {len(events)} events")

horizons_ns = [100_000_000, 1_000_000_000, 5_000_000_000]
order_qty = 1
label_interval_ns = 100_000_000

book = Book()
active: list[ActiveLabel] = []
completed: list[FillLabel] = []
auction_excluded_origins = 0
snapshot_rows: list[dict] = []
next_label_time = events[0].timestamp_ns
batch_dir = Path("output") / f"snap_batches_{date_str}"
batch_dir.mkdir(parents=True, exist_ok=True)
batch_idx = 0

for event_idx, event in enumerate(events):
    # FIFO queue tracking before book update
    for label in active[:]:
        label.on_event(event, book)

    book.apply(event)

    # new labels at interval + F_LAST
    if event.timestamp_ns >= next_label_time and (event.flags & 128):
        # One tracker per label origin. It emits one FillLabel per
        # horizon at expiry below.
        label = spawn_label(book, event.timestamp_ns, side="BID", order_qty=order_qty)
        if label is not None:
            active.append(label)
        next_label_time = event.timestamp_ns + label_interval_ns

    if event.flags & 128:
        snapshot_rows.append(book.snapshot(timestamp_ns=event.timestamp_ns))
        if len(snapshot_rows) >= 500_000:
            batch_file = batch_dir / f"batch_{batch_idx:04d}.parquet"
            pl.from_dicts(snapshot_rows).write_parquet(batch_file)
            snapshot_rows.clear()
            batch_idx += 1

    # Expire only after the last row at this timestamp. TRADE and
    # FILL rows share a timestamp, and a fill may complete at the
    # exact deadline on a later FILL row of that timestamp.
    next_is_same_ts = (
        event_idx + 1 < len(events)
        and events[event_idx + 1].timestamp_ns == event.timestamp_ns
    )
    # A clear resolves outcomes immediately, including any prior fill.
    cleared = event.action == "CLEAR_BOOK"
    if cleared or not next_is_same_ts:
        for label in active[:]:
            auction_ts = label.auction_censored_at_ns
            for h in horizons_ns:
                deadline = label.timestamp_ns + h
                if h in label.emitted_horizons:
                    continue
                if auction_ts is not None and auction_ts <= deadline:
                    continue
                if cleared or deadline <= event.timestamp_ns:
                    label.emitted_horizons.add(h)
                    filled = (
                        label.fill_time_ns != -1
                        and label.fill_time_ns <= deadline
                    )
                    completed.append(FillLabel(
                        timestamp_ns=label.timestamp_ns,
                        side="BID",
                        price_tq=label.price_tq,
                        order_qty=order_qty,
                        filled_within_horizon=filled,
                        time_to_fill_ns=label.fill_time_ns if filled else -1,
                        queue_position=label.queue_position,
                        total_queue_depth_ahead=label.total_queue_depth_ahead,
                        horizon_ns=h,
                    ))
            if auction_ts is not None and len(label.emitted_horizons) < len(horizons_ns):
                auction_excluded_origins += 1
            if auction_ts is not None or len(label.emitted_horizons) == len(horizons_ns):
                active.remove(label)

labels = completed
print(f"Excluded {auction_excluded_origins} label origins with horizons overlapping the opening auction")
print(f"Generated {len(labels)} FillLabels")
print(f"Filled: {sum(1 for l in labels if l.filled_within_horizon)} / {len(labels)}")

batch_files = sorted(batch_dir.glob("batch_*.parquet"))
if batch_files:
    parts = [pl.read_parquet(f) for f in batch_files]
    if snapshot_rows:
        parts.append(pl.from_dicts(snapshot_rows))
    df_snap = pl.concat(parts)
else:
    df_snap = pl.from_dicts(snapshot_rows)
df_snap = df_snap.filter(pl.col("bid_px_00").is_not_null() & pl.col("ask_px_00").is_not_null())
print(f"Snapshots: {len(df_snap)}")

features = extract_features(df_snap).collect()
desc = features.describe()
desc.write_csv(str(output_path))
# print(f"Feature columns ({len(features.columns)} total):")
# for c in features.columns:
#     print(f"  {c}")
# print()

crossed = features.filter(pl.col("spread_tq") <= 0)
print(f"Crossed spreads: {len(crossed)} / {len(features)}")

ts = pl.Series([l.timestamp_ns for l in labels])
print(f"Label times: {ts.min():,} -> {ts.max():,} ({(ts.max()-ts.min())/1e9:.1f}s range)")

for h_ns in horizons_ns:
    subset = [l for l in labels if l.horizon_ns == h_ns]
    filled = sum(1 for l in subset if l.filled_within_horizon)
    print(f"h={h_ns/1e9:1f}s: {len(subset)} labels, {filled} filled ({filled/max(len(subset),1):1%})")

elapsed = timelib.time() - t0
print(f"\nTotal time: {elapsed:.1f}s")

import shutil
shutil.rmtree(batch_dir, ignore_errors=True)