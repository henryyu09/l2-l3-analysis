"""Single-pass per-day pipeline export for all weekdays — now with adverse selection tracking.

This script replays MBO (market-by-order) data through the L3 order book,
generates fill-probability labels for multiple horizons (100ms, 1s, 5s),
AND now also tracks adverse selection: for every detected fill, we check
whether the mid price drops >= 1 tick_quarter within short horizons (10ms,
100ms, 1s) after the fill. A drop means a passive buy order got filled and
then the market moved against it = a toxic fill.

Architecture insight: the adverse tracking is a SECOND parallel tracking
structure that piggybacks on the existing label loop. The fill detection
is the same; we just capture extra state (mid price) at fill time and
schedule future mid-price checks.
"""

from pathlib import Path
from dataclasses import dataclass
import sys
import polars as pl
from qsim.pipeline import stream_day_mbo
from qsim.l3_recon import Book, ActiveLabel, FillLabel, compute_removed_qty
from qsim.l2_features import extract_features
import shutil

DATES = [
    "20260601",
    "20260602", "20260603", "20260604", "20260605",
    "20260608", "20260609", "20260610", "20260611",
]
# DATES = ["20260607"]
DIR = Path("data/GLBX-20260615-X8CTJLESUP")
OUT_DIR = Path("results/one_day_val")
OUT_DIR.mkdir(parents=True, exist_ok=True)

# Fill-prediction horizons: how long are we willing to wait for a fill?
horizons_ns = [100_000_000, 1_000_000_000, 5_000_000_000]  # 100ms, 1s, 5s

# Adverse selection horizons: after a fill, how quickly might the market move against us?
# We check the mid price at these intervals post-fill.
adverse_horizons_ns = [10_000_000, 100_000_000, 1_000_000_000]  # 10ms, 100ms, 1s


@dataclass
class _PendingAdverse:
    """Represents one scheduled adverse selection check after a fill.

    When a fill is detected, we schedule N checks (one per adverse horizon).
    At check time (fill_time + horizon), we compare the then-current mid
    against the mid_at_fill to see if the market moved against us.

    Attributes:
        label_ts: Timestamp of the label that this fill belongs to — used as
                  the row key when joining back to the features DataFrame.
        fill_time_ns: When the fill was detected (nanoseconds).
        mid_at_fill: Mid price in tick_quarters at the moment of fill.
        horizon_ns: Which adverse horizon this check corresponds to.
        check_at: fill_time_ns + horizon_ns — the earliest timestamp at
                  which we should fire this check.
    """
    label_ts: int
    fill_time_ns: int
    mid_at_fill: float
    horizon_ns: int
    check_at: int


def _process_one_day(date_str: str, day_idx: int, adv_horizons: list[int] | None = None) -> None:
    """Process one day of MBO data, save labeled features + adverse columns.

    Parameters
    ----------
    date_str : str
        Date string like '20260601' — used to find the MBO parquet file.
    day_idx : int
        Integer day index (1–9) used for the output filename.
    adv_horizons : list[int], optional
        Adverse selection horizons in nanoseconds. Defaults to the module-level
        constant (10ms, 100ms, 1s).
    """
    if adv_horizons is None:
        adv_horizons = adverse_horizons_ns

    print(f"\n[{day_idx}/{len(DATES)}] {date_str}...", flush=True)
    print(f"  horizons_ns={horizons_ns}", flush=True)
    events = stream_day_mbo(str(DIR / f"{date_str}.parquet"))

    book = Book()
    active: list[ActiveLabel] = []
    completed: list[FillLabel] = []
    snapshot_rows: list[dict] = []
    next_label_time = None
    batch_dir = Path("output") / f"snap_batches_{date_str}"
    batch_dir.mkdir(parents=True, exist_ok=True)
    batch_idx = 0

    # --- NEW: adverse selection tracking state ---
    pending_adverse: list[_PendingAdverse] = []            # checks waiting to be evaluated
    adverse_results: dict[tuple[int, int], tuple[int, float]] = {}  # (label_ts, horizon_ns) → (toxic, mid_chg)

    # --- single pass MBO replay ---
    for idx, event in enumerate(events):
        if next_label_time is None:
            next_label_time = event.timestamp_ns

        # --- Stage 1 fill detection: check if any active label's queue vanished ---
        for label in active[:]:
            if (event.action in ("MODIFY", "CANCEL", "FILL", "TRADE")
                and event.side == "BID"
                and event.price_tq == label.price_tq):
                removed = compute_removed_qty(event, book)
                label.remaining_ahead -= removed
                if label.remaining_ahead <= 0 and label.fill_time_ns == -1:
                    label.fill_time_ns = event.timestamp_ns

                    # --- NEW: on fill, capture mid price and schedule adverse checks ---
                    # The book still reflects the state BEFORE this event is applied,
                    # which is exactly the right moment to capture the mid.
                    if book.bids and book.asks:
                        best_bid = book.bids.peekitem(-1)[0]   # highest bid price
                        best_ask = book.asks.peekitem(0)[0]    # lowest ask price
                        mid_at_fill = (best_bid + best_ask) / 2.0
                        for ah in adv_horizons:
                            pending_adverse.append(_PendingAdverse(
                                label_ts=label.timestamp_ns,
                                fill_time_ns=event.timestamp_ns,
                                mid_at_fill=mid_at_fill,
                                horizon_ns=ah,
                                check_at=event.timestamp_ns + ah,
                            ))

        # Apply the event to the book (updates order states)
        book.apply(event)

        # --- Create new labels at 100ms intervals ---
        if event.timestamp_ns >= next_label_time and (event.flags & 128):
            if book.bids:
                best_bid_price, bid_queue = book.bids.peekitem(-1)
                total_qty = sum(order.quantity for order in bid_queue)
                order_count = len(bid_queue)
                for h in horizons_ns:
                    active.append(ActiveLabel(
                        timestamp_ns=event.timestamp_ns,
                        price_tq=best_bid_price,
                        remaining_ahead=total_qty + 1,
                        queue_position=order_count,
                        total_queue_depth_ahead=total_qty,
                    ))
                # Only advance the label timer when we actually created a label
                next_label_time = event.timestamp_ns + 100_000_000

        # --- Snapshot L2 data at every F_LAST event (existing logic) ---
        if event.flags & 128:
            snapshot_rows.append(book.snapshot(timestamp_ns=event.timestamp_ns))
            if len(snapshot_rows) >= 500_000:
                pl.from_dicts(snapshot_rows).write_parquet(
                    batch_dir / f"batch_{batch_idx:04d}.parquet"
                )
                snapshot_rows.clear()
                batch_idx += 1

        # --- Stage 1 horizon expiry: emit fill labels when horizons are reached ---
        for label in active[:]:
            for h in horizons_ns:
                if h not in label.emitted_horizons and event.timestamp_ns >= label.timestamp_ns + h:
                    label.emitted_horizons.add(h)
                    filled = label.fill_time_ns != -1
                    completed.append(FillLabel(
                        timestamp_ns=label.timestamp_ns,
                        side="BID",
                        price_tq=label.price_tq,
                        order_qty=1,
                        filled_within_horizon=filled,
                        time_to_fill_ns=label.fill_time_ns if filled else -1,
                        queue_position=label.queue_position,
                        total_queue_depth_ahead=label.total_queue_depth_ahead,
                        horizon_ns=h,
                    ))
            if len(label.emitted_horizons) == len(horizons_ns):
                active.remove(label)

        # --- NEW: fire pending adverse checks whose time has come ---
        for pa in pending_adverse[:]:
            if event.timestamp_ns >= pa.check_at:
                if book.bids and book.asks:
                    # Capture current mid and compare to the mid at fill time
                    mid_now = (book.bids.peekitem(-1)[0] + book.asks.peekitem(0)[0]) / 2.0
                    mid_chg = mid_now - pa.mid_at_fill
                    # Toxic if the mid dropped by at least 1 full tick_quarter
                    toxic = 1 if mid_chg < -1.0 else 0
                    adverse_results[(pa.label_ts, pa.horizon_ns)] = (toxic, mid_chg)
                # If book is empty at check time → skip (target stays null)
                pending_adverse.remove(pa)

    # --- join labels ↔ features and save ---
    batch_files = sorted(batch_dir.glob("batch_*.parquet"))
    if batch_files:
        parts = [pl.read_parquet(f) for f in batch_files]
        if snapshot_rows:
            parts.append(pl.from_dicts(snapshot_rows))
        df_snap = pl.concat(parts)
    else:
        df_snap = pl.from_dicts(snapshot_rows)

    # Filter out rows where we don't have both bid and ask (can't compute features)
    df_snap = df_snap.filter(
        pl.col("bid_px_00").is_not_null() & pl.col("ask_px_00").is_not_null()
    )
    features = extract_features(df_snap).collect()

    # Build fill-label DataFrame (existing logic — one row per label per horizon)
    label_rows = []
    for fl in completed:
        label_rows.append({
            "timestamp_ns": fl.timestamp_ns,
            f"filled_{fl.horizon_ns}ns": int(fl.filled_within_horizon),
        })
    if not label_rows:
        print(f"  WARNING: no completed fill labels for {date_str}!")
    # Create Polars DataFrame with explicit schema to prevent silent column drops.
    # Polars only scans the first ~1000 dicts; sparse-key rows can cause later
    # columns (like filled_5000000000ns) to be silently dropped from inference.
    schema = {"timestamp_ns": pl.Int64}
    for h in horizons_ns:
        schema[f"filled_{h}ns"] = pl.Int64
    labels_df = pl.DataFrame(label_rows, schema=schema).group_by("timestamp_ns").agg(pl.all().max())

    # Build adverse-results DataFrame — stores both binary toxic flag and continuous mid change
    adverse_rows = []
    for (label_ts, horizon_ns), (toxic, mid_chg) in adverse_results.items():
        adverse_rows.append({
            "timestamp_ns": label_ts,
            f"toxic_{horizon_ns}ns": toxic,
            f"dmid_{horizon_ns}ns": mid_chg,
        })
    adverse_df = pl.DataFrame(adverse_rows).group_by("timestamp_ns").agg(pl.all().max()) if adverse_rows else pl.DataFrame()

    # Inner join: features with fill labels (only rows that have a label get through).
    # Fill nulls first because deeper L2 levels (bid_px_01+, ask_px_01+) can be null
    # when few orders exist; drop_nulls after filling catches truly unexpected nulls only.
    joined = features.join(labels_df, on="timestamp_ns", how="inner").fill_null(0).drop_nulls()

    # Left join: adverse results (only filled rows get non-null toxic;
    # unfilled labels stay null since they never had a fill → no adverse check)
    if len(adverse_df) > 0:
        joined = joined.join(adverse_df, on="timestamp_ns", how="left")

    # Ensure all expected columns exist (some days may have zero fills in some horizons)
    for h in horizons_ns:
        col = f"filled_{h}ns"
        if col not in joined.columns:
            joined = joined.with_columns(pl.lit(0, dtype=pl.Int64).alias(col))
    for ah in adv_horizons:
        col = f"toxic_{ah}ns"
        if col not in joined.columns:
            joined = joined.with_columns(pl.lit(None, dtype=pl.Int64).alias(col))
        dcol = f"dmid_{ah}ns"
        if dcol not in joined.columns:
            joined = joined.with_columns(pl.lit(None, dtype=pl.Float64).alias(dcol))

    out_path = OUT_DIR / f"day_{day_idx}.parquet"
    joined.write_parquet(str(out_path))
    print(f"  Saved {len(joined)} rows to {out_path}")

    shutil.rmtree(batch_dir, ignore_errors=True)


if __name__ == "__main__":
    for day_idx, date_str in enumerate(DATES, start=1):
        _process_one_day(date_str, day_idx)
