"""Patch filled_5000000000ns into existing day_*.parquet files.

Lightweight single-pass event replay — no snapshots, no feature extraction.
Labels already filled within 1s (filled_1000000000ns == 1) trivially have
filled_5000000000ns = 1.  For the rest we replay MBO events to determine
5s fill status.

Usage: python scripts/patch_5s.py [--force]
"""

import sys
import time
from pathlib import Path
import polars as pl
from qsim.pipeline import stream_day_mbo
from qsim.l3_recon import Book, ActiveLabel, compute_removed_qty

OUT_DIR = Path("results/one_day_val")
DIR = Path("data/GLBX-20260615-X8CTJLESUP")

# day_idx -> date_str matching export_days.py DATES list + enumerate(start=1)
DATEMAP: dict[int, str] = {
    1: "20260601", 2: "20260602", 3: "20260603", 4: "20260604", 5: "20260605",
    6: "20260608", 7: "20260609", 8: "20260610", 9: "20260611",
}


FORCE = False

def _patch_one(day_idx: int, date_str: str) -> None:
    path = OUT_DIR / f"day_{day_idx}.parquet"
    if not path.exists():
        print(f"  [{day_idx}] {date_str}: file not found, skip")
        return

    df = pl.read_parquet(str(path))
    if not FORCE and "filled_5000000000ns" in df.columns:
        col_sum = df["filled_5000000000ns"].sum()
        col_1s_sum = df["filled_1000000000ns"].sum() if "filled_1000000000ns" in df.columns else 0
        # If 5s column has more positive entries than 1s column, replay already ran
        if col_sum > col_1s_sum:
            print(f"  [{day_idx}] {date_str}: already has properly populated 5s, skip")
            return

    t0 = time.time()
    n_total = len(df)
    print(f"\n  [{day_idx}] {date_str}: {n_total} rows")

    # Pre-fill: labels with filled_1s == 1 trivially have filled_5s == 1
    ts_5s: dict[int, bool] = {}
    for row in df.iter_rows(named=True):
        ts = row["timestamp_ns"]
        if row.get("filled_1000000000ns", 0) == 1:
            ts_5s[ts] = True

    n_guaranteed = len(ts_5s)
    n_needed = n_total - n_guaranteed

    # Gather needed timestamp set
    needed_ts: set[int] = set()
    for row in df.iter_rows(named=True):
        ts = row["timestamp_ns"]
        if ts not in ts_5s:
            needed_ts.add(ts)

    print(f"    guaranteed (1s→5s): {n_guaranteed}, need replay: {len(needed_ts)}")

    # --- Single-pass event replay for needed labels ---
    events = stream_day_mbo(str(DIR / f"{date_str}.parquet"))
    book = Book()
    active: dict[int, ActiveLabel] = {}  # label_ts -> ActiveLabel

    ev_count = 0
    for ev in events:
        ev_count += 1

        # Snapshot event (F_LAST) at a needed timestamp => create label
        if ev.flags & 128 and ev.timestamp_ns in needed_ts and ev.timestamp_ns not in active:
            if book.bids:
                bid_price, q = book.bids.peekitem(-1)
                total_qty = sum(o.quantity for o in q)
                active[ev.timestamp_ns] = ActiveLabel(
                    timestamp_ns=ev.timestamp_ns,
                    price_tq=bid_price,
                    remaining_ahead=total_qty + 1,
                    queue_position=len(q),
                    total_queue_depth_ahead=total_qty,
                )

        # Decrement remaining_ahead for all active labels
        for ts, label in list(active.items()):
            if (ev.action in ("MODIFY", "CANCEL", "FILL", "TRADE")
                and ev.side == "BID"
                and ev.price_tq == label.price_tq):
                r = compute_removed_qty(ev, book)
                label.remaining_ahead -= r
                if label.remaining_ahead <= 0 and label.fill_time_ns == -1:
                    label.fill_time_ns = ev.timestamp_ns

        book.apply(ev)

        # Check 5s horizon expiry
        for ts, label in list(active.items()):
            if ev.timestamp_ns >= ts + 5_000_000_000:
                ts_5s[ts] = label.fill_time_ns != -1
                del active[ts]

        if ev_count % 3_000_000 == 0:
            done = sum(1 for v in ts_5s.values() if v is True or v is False)
            print(f"      {ev_count/1e6:.0f}M events — active={len(active)}, resolved={done}/{n_needed}")
            sys.stdout.flush()

    # Remaining active labels at end of stream => unfilled
    for ts in active:
        ts_5s[ts] = False

    elapsed = time.time() - t0
    n_resolved = sum(1 for v in ts_5s.values() if v is True or v is False)
    n_yes = sum(1 for v in ts_5s.values() if v)
    print(f"    {ev_count} events in {elapsed:.0f}s ({ev_count/elapsed:.0f} ev/s)")
    print(f"    resolved {n_resolved}/{n_total}, {n_yes} True ({n_yes/max(n_resolved,1):.1%})")

    # Build replacement column
    filled_5s = pl.Series("filled_5000000000ns",
                          [int(ts_5s.get(ts, False)) for ts in df["timestamp_ns"].to_list()],
                          dtype=pl.Int64)
    df = df.with_columns(filled_5s)
    df.write_parquet(str(path))
    print(f"    saved {len(df)} rows")


def main():
    global FORCE
    FORCE = "--force" in sys.argv
    for day_idx in range(1, 10):
        _patch_one(day_idx, DATEMAP[day_idx])


if __name__ == "__main__":
    main()
