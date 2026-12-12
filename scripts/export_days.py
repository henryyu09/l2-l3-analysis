# Session-correct both-side export for Globex MBO data.
#
# Data flow
# ---------
# Input files are per-UTC-date MBO parquets. The export reads them
# as one chronological event stream in the order given (the files
# passed in are date sorted). Each file may start with a bootstrap
# snapshot segment: a CLEAR_BOOK row followed by ADD rows. In most
# files those rows carry the Databento snapshot flag bit (32). The
# June 7 file carries the same opening burst without that bit. The
# segment restates resting orders with their original entry times,
# so its timestamps can run backward across a file boundary. It
# seeds an empty book or replaces it after the weekend gap. It is
# never counted, spawned from, or snapshotted as live data. Live
# timestamps must not decrease. A populated live book is carried
# across UTC midnight and the 16:00 CT daily break. Snapshots, completed
# labels, and adverse results are partitioned by trading day, and a
# day is finalized after the first timestamp of the next session
# (or at stream end). The opening auction can censor overlapping
# prior-day labels before finalization. Remaining labels that have
# not emitted every horizon are flushed with their observed fill
# outcome and counted. Pending adverse checks that never saw a valid mid
# stay null and are counted as censored, never as benign.
#
# Both sides are spawned at each label timestamp with the ticket #2
# FIFO engine. Output rows are one per (timestamp, side) label.
# New additive columns: side, trading_day, is_sunday_evening.
# Toxic is inclusive: a bid fill is toxic when mid change is at
# least -1 tick_quarter, and an ask fill is toxic when mid change
# is at least +1 tick_quarter.

from pathlib import Path
from dataclasses import dataclass, field
import heapq

import polars as pl

from qsim.pipeline import stream_day_mbo
from qsim.l3_recon import Book, ActiveLabel, FillLabel, spawn_label
from qsim.l2_features import extract_features
from qsim.session import (
    crosses_weekend_gap,
    is_sunday_evening,
    session_open_utc_ns,
    trading_day,
)
import shutil

DATES = [
    "20260601",
    "20260602", "20260603", "20260604", "20260605", "20260607",
    "20260608", "20260609", "20260610", "20260611",
]
DIR = Path("data/GLBX-20260615-X8CTJLESUP")
OUT_DIR = Path("data/one_day_val")
OUT_DIR.mkdir(parents=True, exist_ok=True)

# Fill-prediction horizons: how long are we willing to wait for a fill?
horizons_ns = [100_000_000, 1_000_000_000, 5_000_000_000]  # 100ms, 1s, 5s

# Adverse selection horizons: after a fill, how quickly might the market move against us?
adverse_horizons_ns = [10_000_000, 100_000_000, 1_000_000_000]  # 10ms, 100ms, 1s

LABEL_INTERVAL_NS = 100_000_000
SNAPSHOT_BATCH_SIZE = 500_000
SNAPSHOT_FLAG = 32

# Fixed snapshot schema. Inference per slice would type a level with
# only nulls as Null and crash a later concat with populated rows.
SNAPSHOT_SCHEMA = {"timestamp_ns": pl.Int64}
for _level in range(10):
    for _prefix in ("bid", "ask"):
        SNAPSHOT_SCHEMA[f"{_prefix}_px_{_level:02d}"] = pl.Int64
        SNAPSHOT_SCHEMA[f"{_prefix}_sz_{_level:02d}"] = pl.Int64
        SNAPSHOT_SCHEMA[f"{_prefix}_ct_{_level:02d}"] = pl.Int64


def adverse_toxic(mid_chg_tq: float, side: str) -> int:
    """Inclusive toxic test in tick_quarters for one post-fill mid change.

    A passive bid fill is toxic when the mid falls by at least 1
    tick_quarter. A passive ask fill is toxic when the mid rises by
    at least 1 tick_quarter. Equality counts as toxic on both sides.
    """
    if side == "ASK":
        return 1 if mid_chg_tq >= 1.0 else 0
    return 1 if mid_chg_tq <= -1.0 else 0


@dataclass
class _PendingAdverse:
    """One scheduled adverse check after a fill."""

    label_ts: int
    side: str
    trading_day: int
    fill_time_ns: int
    mid_at_fill: float
    horizon_ns: int
    check_at: int


@dataclass
class _DayState:
    """Per-trading-day accumulators for one session partition."""

    trading_day: int
    day_index: int
    batch_dir: Path
    input_events: int = 0
    snapshots_captured: int = 0
    labels_spawned_bid: int = 0
    labels_spawned_ask: int = 0
    labels_flushed_bid: int = 0
    labels_flushed_ask: int = 0
    censored: dict = field(default_factory=dict)
    snapshot_rows: list = field(default_factory=list)
    batch_idx: int = 0
    completed: list = field(default_factory=list)
    auction_censored_origins: set[tuple[int, str]] = field(default_factory=set)
    reseeded_censored_origins: set[tuple[int, str]] = field(default_factory=set)
    adverse_results: dict = field(default_factory=dict)


def _day_key_of(day) -> int:
    return day.year * 10000 + day.month * 100 + day.day


def _process_files(
    date_strs: list[str],
    day_start_idx: int = 1,
    adv_horizons: list[int] | None = None,
    *,
    input_dir=None,
    out_dir=None,
    write_accounting_to=None,
) -> list[dict]:
    """Process UTC-date files as one session-ordered stream.

    date_strs must be in chronological order. Events are replayed
    in stream order through one carried Book and label state.
    Output parquet files are written per trading day as
    day_<day_start_idx + session order>.parquet in out_dir.
    Returns the per-trading-day accounting rows. When
    write_accounting_to is set, the same table is also written
    there as parquet.
    """
    if adv_horizons is None:
        adv_horizons = list(adverse_horizons_ns)
    in_dir = Path(input_dir) if input_dir is not None else DIR
    out = Path(out_dir) if out_dir is not None else OUT_DIR
    out.mkdir(parents=True, exist_ok=True)

    book = Book()
    active: list[ActiveLabel] = []
    pending_adverse: list[_PendingAdverse] = []
    label_day: dict[int, int] = {}
    # Hot-loop indexes. Pure speed only: they name the labels an
    # event can affect under ActiveLabel.on_event, so the dispatch
    # below calls on_event only where the former call to every
    # active label could change state. Emission and adverse
    # scheduling order stay in spawn order.
    expiry_heap: list = []
    labels_by_order: dict[str, dict[int, ActiveLabel]] = {}
    labels_by_side_price: dict[tuple[str, int], dict[int, ActiveLabel]] = {}
    label_spawn_ahead: dict[int, tuple[str, ...]] = {}
    label_seq_counter = 0
    pending_next_check_at: int | None = None
    days: dict[int, _DayState] = {}
    day_order: list[int] = []
    accounting: list[dict] = []

    current_date = None
    current_key: int | None = None
    next_open_ns: int | None = None
    next_label_time_by_side = {"BID": None, "ASK": None}

    def _start_day(day) -> _DayState:
        key = _day_key_of(day)
        state = _DayState(
            trading_day=key,
            day_index=day_start_idx + len(day_order),
            batch_dir=out / f"snap_batches_{key}",
        )
        state.batch_dir.mkdir(parents=True, exist_ok=True)
        days[key] = state
        day_order.append(key)
        return state

    def _emit_label(state: _DayState, label: ActiveLabel, h: int) -> None:
        filled = (
            label.fill_time_ns != -1
            and label.fill_time_ns <= label.timestamp_ns + h
        )
        state.completed.append(FillLabel(
            timestamp_ns=label.timestamp_ns,
            side=label.side,
            price_tq=label.price_tq,
            order_qty=label.order_qty,
            filled_within_horizon=filled,
            time_to_fill_ns=label.fill_time_ns if filled else -1,
            queue_position=label.queue_position,
            total_queue_depth_ahead=label.total_queue_depth_ahead,
            horizon_ns=h,
        ))
        label.emitted_horizons.add(h)

    def _drop_label_indexes(label: ActiveLabel) -> None:
        # Remove a departed label from the dispatch indexes. The
        # spawn-time ahead order list drives the by-order cleanup,
        # because FILL consumption may have deleted some of those
        # orders from label.ahead_orders before the label departs.
        lid = id(label)
        sp_key = (label.side, label.price_tq)
        bucket = labels_by_side_price.get(sp_key)
        if bucket is not None:
            bucket.pop(lid, None)
            if not bucket:
                del labels_by_side_price[sp_key]
        for oid in label_spawn_ahead.pop(lid, ()):
            obucket = labels_by_order.get(oid)
            if obucket is not None:
                obucket.pop(lid, None)
                if not obucket:
                    del labels_by_order[oid]

    def _remove_active_label(label: ActiveLabel) -> None:
        active.remove(label)
        del label_day[id(label)]
        _drop_label_indexes(label)

    def _schedule_adverse_for_fill(label: ActiveLabel, spawn_day: int) -> None:
        nonlocal pending_next_check_at
        # A fill after the longest fill horizon is unfilled on
        # every horizon. It schedules no adverse checks and
        # creates no toxic or delta-mid outcome, and it is not
        # counted as censored.
        if label.fill_time_ns > label.timestamp_ns + longest_horizon_ns:
            return
        if book.bids and book.asks:
            mid_at_fill = (
                book.bids.peekitem(-1)[0] + book.asks.peekitem(0)[0]
            ) / 2.0
            for ah in adv_horizons:
                check_at = label.fill_time_ns + ah
                pending_adverse.append(_PendingAdverse(
                    label_ts=label.timestamp_ns,
                    side=label.side,
                    trading_day=spawn_day,
                    fill_time_ns=label.fill_time_ns,
                    mid_at_fill=mid_at_fill,
                    horizon_ns=ah,
                    check_at=check_at,
                ))
                if pending_next_check_at is None or check_at < pending_next_check_at:
                    pending_next_check_at = check_at
        else:
            for ah in adv_horizons:
                ck = ("censored_no_mid_at_fill", ah)
                dst = days[spawn_day]
                dst.censored[ck] = dst.censored.get(ck, 0) + 1

    def _expire_labels_before(ts: int) -> None:
        # Emit horizons whose deadline is before ts. Callers invoke
        # this only when ts advanced past the prior live timestamp,
        # so every row at a deadline timestamp has been processed
        # and a fill completing at the exact deadline is recorded.
        # The heap holds one entry per label per horizon, pushed at
        # spawn. Due entries are collected and emitted in spawn
        # order, then horizon order, which is the order the former
        # full scan of the active list produced. Heap entries for
        # labels that already departed are skipped through the
        # label_day membership check, as in the former scan.
        if not expiry_heap or expiry_heap[0][0] >= ts:
            return
        due = []
        while expiry_heap and expiry_heap[0][0] < ts:
            _deadline, seq, h_idx, label = heapq.heappop(expiry_heap)
            spawn_day = label_day.get(id(label))
            if spawn_day is None or spawn_day not in days:
                continue
            if horizons_ns[h_idx] in label.emitted_horizons:
                continue
            due.append((seq, h_idx, label, spawn_day))
        if not due:
            return
        due.sort(key=lambda item: (item[0], item[1]))
        completed = []
        for _seq, h_idx, label, spawn_day in due:
            _emit_label(days[spawn_day], label, horizons_ns[h_idx])
            if len(label.emitted_horizons) == len(horizons_ns):
                completed.append(label)
        if completed:
            done_ids = {id(label) for label in completed}
            active[:] = [label for label in active if id(label) not in done_ids]
            for label in completed:
                label_day.pop(id(label), None)
                _drop_label_indexes(label)

    def _censor_pending_adverse(reason: str, key: int | None = None) -> None:
        nonlocal pending_next_check_at
        for pa in pending_adverse[:]:
            if key is not None and pa.trading_day != key:
                continue
            counts = days[pa.trading_day].censored
            ck = (reason, pa.horizon_ns)
            counts[ck] = counts.get(ck, 0) + 1
            pending_adverse.remove(pa)
        pending_next_check_at = min((pa.check_at for pa in pending_adverse), default=None)

    def _flush_label(state: _DayState, label: ActiveLabel) -> None:
        for h in horizons_ns:
            if h not in label.emitted_horizons:
                _emit_label(state, label, h)
        if label.side == "ASK":
            state.labels_flushed_ask += 1
        else:
            state.labels_flushed_bid += 1

    def _reseed_book(bootstrap) -> None:
        nonlocal book
        # A replacement snapshot cannot verify hypothetical queue continuity.
        for label in active:
            state = days[label_day[id(label)]]
            if label.fill_time_ns == -1:
                state.reseeded_censored_origins.add((label.timestamp_ns, label.side))
            else:
                # All binary horizons are known once the label fills.
                _flush_label(state, label)
        active.clear()
        label_day.clear()
        expiry_heap.clear()
        labels_by_order.clear()
        labels_by_side_price.clear()
        label_spawn_ahead.clear()
        _censor_pending_adverse("censored_at_reseed")
        next_label_time_by_side.update(BID=None, ASK=None)
        book = Book()
        for event in bootstrap:
            book.apply(event)

    def _finalize_day(key: int, end_reason: str) -> None:
        state = days[key]
        # Flush labels spawned in this day that have not emitted
        # every horizon. The observed fill outcome is kept. The
        # flush is counted per side in the accounting row.
        for label in list(active):
            if label_day.get(id(label)) != key:
                continue
            _flush_label(state, label)
            _remove_active_label(label)
        # Pending adverse checks in this day never saw a valid mid.
        # They stay null downstream and are counted as censored.
        reason = (
            "censored_at_stream_end"
            if end_reason == "stream_end"
            else "censored_at_session_end"
        )
        _censor_pending_adverse(reason, key)

        # Snapshots for this day, batched to disk during the pass.
        batch_files = sorted(state.batch_dir.glob("batch_*.parquet"))
        parts = [pl.read_parquet(f) for f in batch_files]
        if state.snapshot_rows:
            parts.append(pl.from_dicts(state.snapshot_rows, schema=SNAPSHOT_SCHEMA))
        state.snapshot_rows = []
        if parts:
            df_snap = pl.concat(parts)
        else:
            df_snap = pl.DataFrame(schema=SNAPSHOT_SCHEMA)
        captured = state.snapshots_captured

        # One canonical snapshot per timestamp: the first F_LAST
        # snapshot at that timestamp. A label spawns from the book
        # after that same first F_LAST event, so the canonical
        # snapshot is the exact state behind the label. Later
        # snapshots at the same timestamp would join the same label
        # with different touch sizes and duplicate the output row.
        snap_rows_before_dedup = len(df_snap)
        if len(df_snap):
            df_snap = df_snap.unique(
                subset=["timestamp_ns"], keep="first", maintain_order=True
            )
        dropped_dup_snapshots = snap_rows_before_dedup - len(df_snap)

        # Touch filter: a snapshot needs both touch prices.
        if len(df_snap) and "bid_px_00" in df_snap.columns:
            df_touch = df_snap.filter(
                pl.col("bid_px_00").is_not_null()
                & pl.col("ask_px_00").is_not_null()
            )
        else:
            df_touch = df_snap
        dropped_missing_touch = len(df_snap) - len(df_touch)

        if len(df_touch) or set(SNAPSHOT_SCHEMA).issubset(df_touch.columns):
            features = extract_features(df_touch).collect()
        else:
            features = pl.DataFrame(schema={"timestamp_ns": pl.Int64})
        dropped_in_features = len(df_touch) - len(features)

        # Session columns. trading_day is the partition key. The
        # Sunday flag is computed from each UTC timestamp through
        # the Central Time clock in qsim.session.
        if len(features):
            sunday_flags = [
                1 if is_sunday_evening(int(ts)) else 0
                for ts in features["timestamp_ns"].to_list()
            ]
            features = features.with_columns(
                pl.lit(key, dtype=pl.Int64).alias("trading_day"),
                pl.Series("is_sunday_evening", sunday_flags, dtype=pl.Int64),
            )
        else:
            features = features.with_columns(
                pl.lit(key, dtype=pl.Int64).alias("trading_day"),
                pl.lit(0, dtype=pl.Int64).alias("is_sunday_evening"),
            )

        # Fill labels: one pivot row per (timestamp, side).
        label_schema = {"timestamp_ns": pl.Int64, "side": pl.Utf8}
        for h in horizons_ns:
            label_schema[f"filled_{h}ns"] = pl.Int64
        pivot: dict = {}
        censored_origins = state.auction_censored_origins | state.reseeded_censored_origins
        for fl in state.completed:
            row_key = (fl.timestamp_ns, fl.side)
            # A censored origin can have previously emitted short horizons.
            # Do not let the wide pivot turn its missing horizons into zeros.
            if row_key in censored_origins:
                continue
            row = pivot.get(row_key)
            if row is None:
                row = {
                    "timestamp_ns": fl.timestamp_ns,
                    "side": fl.side,
                    **{f"filled_{h}ns": 0 for h in horizons_ns},
                }
                pivot[row_key] = row
            row[f"filled_{fl.horizon_ns}ns"] = int(fl.filled_within_horizon)
        labels_df = pl.DataFrame(list(pivot.values()), schema=label_schema)
        completed_bid = labels_df.filter(pl.col("side") == "BID").height if len(labels_df) else 0
        completed_ask = labels_df.filter(pl.col("side") == "ASK").height if len(labels_df) else 0

        fills_bid = {h: 0 for h in horizons_ns}
        fills_ask = {h: 0 for h in horizons_ns}
        for fl in state.completed:
            if fl.filled_within_horizon and (fl.timestamp_ns, fl.side) not in censored_origins:
                if fl.side == "ASK":
                    fills_ask[fl.horizon_ns] += 1
                else:
                    fills_bid[fl.horizon_ns] += 1

        # Inner join features to labels on timestamp. The side
        # column on the label side expands matched timestamps to
        # one row per side. Feature timestamps with no label and
        # label rows with no feature row are counted drops.
        feature_ts = set(features["timestamp_ns"].to_list()) if len(features) else set()
        label_ts = set(labels_df["timestamp_ns"].to_list()) if len(labels_df) else set()
        # Primary count is rows. The distinct-timestamp count is
        # reported separately in the accounting row.
        if len(features):
            dropped_features_no_label = features.filter(
                ~pl.col("timestamp_ns").is_in(list(label_ts))
            ).height
        else:
            dropped_features_no_label = 0
        dropped_features_no_label_distinct_ts = len(feature_ts - label_ts)
        if len(features) and len(labels_df):
            joined0 = features.join(labels_df, on="timestamp_ns", how="inner")
        else:
            joined0 = features.join(labels_df, on="timestamp_ns", how="inner") if len(features) else features
            for col, dtype in label_schema.items():
                if col not in joined0.columns:
                    joined0 = joined0.with_columns(pl.lit(None, dtype=dtype).alias(col))
        matched_label_rows = (
            labels_df.filter(pl.col("timestamp_ns").is_in(list(feature_ts))).height
            if len(labels_df) and feature_ts
            else 0
        )
        dropped_label_rows_no_feature = len(labels_df) - matched_label_rows
        joined_rows = len(joined0)
        # Null handling for exported features. A cell is zero
        # filled only when it is a size or count cell of an absent
        # level (its level price is null): the aggregate size or
        # order count at a rank with no orders is truly zero. The
        # matching missing-level indicator column stays 1, so the
        # zero is never confused with a present level. Every other
        # null is preserved as null: all price-derived features of
        # a missing level (raw level prices, tick offsets, spread,
        # mid and microprice relatives) and every sparse-history
        # null (early deltas, volatility, touch activity). No price
        # feature is exported as zero because of missingness. Both
        # counts are reported in accounting. No row is dropped
        # here, so dropped_joined_rows is 0 by construction and
        # output_rows equals joined_rows.
        null_values_zero_filled = 0
        joined = joined0
        if len(joined0):
            fill_exprs = []
            for side in ("bid", "ask"):
                for level in range(10):
                    px_col = f"{side}_px_{level:02d}"
                    if px_col not in joined.columns:
                        continue
                    for field in ("sz", "ct"):
                        col = f"{side}_{field}_{level:02d}"
                        if col not in joined.columns:
                            continue
                        absent_and_null = (
                            pl.col(px_col).is_null() & pl.col(col).is_null()
                        )
                        null_values_zero_filled += int(
                            joined.select(absent_and_null.sum()).item()
                        )
                        fill_exprs.append(
                            pl.when(absent_and_null)
                            .then(pl.lit(0, dtype=joined.schema[col]))
                            .otherwise(pl.col(col))
                            .alias(col)
                        )
            if fill_exprs:
                joined = joined.with_columns(fill_exprs)
        null_values_preserved = 0
        if len(joined):
            for col in joined.columns:
                null_values_preserved += joined[col].null_count()

        # Adverse results: left join so censored and unfilled rows
        # keep null toxic and null delta-mid. Nothing is filled.
        adv_schema = {"timestamp_ns": pl.Int64, "side": pl.Utf8}
        for ah in adv_horizons:
            adv_schema[f"toxic_{ah}ns"] = pl.Int64
            adv_schema[f"dmid_{ah}ns"] = pl.Float64
        adv_pivot: dict = {}
        for (label_ts_key, side_key, ah), (toxic, mid_chg) in state.adverse_results.items():
            row_key = (label_ts_key, side_key)
            row = adv_pivot.get(row_key)
            if row is None:
                row = {
                    "timestamp_ns": label_ts_key,
                    "side": side_key,
                    **{f"toxic_{a}ns": None for a in adv_horizons},
                    **{f"dmid_{a}ns": None for a in adv_horizons},
                }
                adv_pivot[row_key] = row
            row[f"toxic_{ah}ns"] = toxic
            row[f"dmid_{ah}ns"] = mid_chg
        if adv_pivot and len(joined):
            adverse_df = pl.DataFrame(list(adv_pivot.values()), schema=adv_schema)
            joined = joined.join(adverse_df, on=["timestamp_ns", "side"], how="left")
        for ah in adv_horizons:
            if f"toxic_{ah}ns" not in joined.columns:
                joined = joined.with_columns(pl.lit(None, dtype=pl.Int64).alias(f"toxic_{ah}ns"))
            if f"dmid_{ah}ns" not in joined.columns:
                joined = joined.with_columns(pl.lit(None, dtype=pl.Float64).alias(f"dmid_{ah}ns"))
        for h in horizons_ns:
            if f"filled_{h}ns" not in joined.columns:
                joined = joined.with_columns(pl.lit(0, dtype=pl.Int64).alias(f"filled_{h}ns"))
        if "side" not in joined.columns:
            joined = joined.with_columns(pl.lit("BID", dtype=pl.Utf8).alias("side"))

        # Output is unique on (timestamp_ns, side) by construction:
        # one canonical snapshot per timestamp and one label per
        # side per spawn. Assert it so a duplicate can never ship.
        if len(joined) and {"timestamp_ns", "side"}.issubset(joined.columns):
            unique_keys = joined.select(["timestamp_ns", "side"]).unique().height
            if unique_keys != len(joined):
                raise AssertionError(
                    "export rows are not unique on (timestamp_ns, side): "
                    f"{len(joined)} rows but {unique_keys} distinct keys "
                    f"for trading_day={key}"
                )

        # Exported censored counts come from joined output rows: a
        # row filled within the longest horizon whose toxic value
        # stayed null. Reason breakdowns below stay pre-join totals.
        longest_filled_col = f"filled_{max(horizons_ns)}ns"
        exported_censored = {}
        for ah in adv_horizons:
            toxic_col = f"toxic_{ah}ns"
            if len(joined) and longest_filled_col in joined.columns and toxic_col in joined.columns:
                exported_censored[ah] = joined.filter(
                    (pl.col(longest_filled_col) == 1) & pl.col(toxic_col).is_null()
                ).height
            else:
                exported_censored[ah] = 0

        censored_reasons = (
            "censored_no_mid_at_fill",
            "censored_no_mid_at_check",
            "censored_at_session_end",
            "censored_at_stream_end",
            "censored_at_reseed",
        )
        auction_censored_bid = sum(
            side == "BID" for _, side in state.auction_censored_origins
        )
        # Completed counts all pre-join pivot rows, including flushed labels.
        reseeded_censored_bid = sum(
            side == "BID" for _, side in state.reseeded_censored_origins
        )
        # Expired, flushed, auction-censored, and reseeded exits are disjoint.
        row = {
            "trading_day": key,
            "day_index": state.day_index,
            "input_events": state.input_events,
            "snapshots_captured": captured,
            "dropped_snapshots_missing_touch": dropped_missing_touch,
            "dropped_snapshots_duplicate_timestamp": dropped_dup_snapshots,
            "snapshots_after_touch_filter": len(df_touch),
            "dropped_in_features": dropped_in_features,
            "feature_rows": len(features),
            "labels_spawned_bid": state.labels_spawned_bid,
            "labels_spawned_ask": state.labels_spawned_ask,
            "labels_completed_bid": completed_bid,
            "labels_completed_ask": completed_ask,
            "labels_expired_bid": completed_bid - state.labels_flushed_bid,
            "labels_expired_ask": completed_ask - state.labels_flushed_ask,
            "labels_flushed_bid": state.labels_flushed_bid,
            "labels_flushed_ask": state.labels_flushed_ask,
            "auction_censored_bid": auction_censored_bid,
            "auction_censored_ask": len(state.auction_censored_origins) - auction_censored_bid,
            "reseeded_censored_bid": reseeded_censored_bid,
            "reseeded_censored_ask": len(state.reseeded_censored_origins) - reseeded_censored_bid,
            "dropped_features_no_label": dropped_features_no_label,
            "dropped_features_no_label_distinct_ts": dropped_features_no_label_distinct_ts,
            "dropped_label_rows_no_feature": dropped_label_rows_no_feature,
            "joined_rows": joined_rows,
            "dropped_joined_rows": 0,
            "feature_null_values_zero_filled": null_values_zero_filled,
            "feature_null_values_preserved": null_values_preserved,
            "output_rows": len(joined),
        }
        for h in horizons_ns:
            row[f"fills_bid_{h}ns"] = fills_bid[h]
            row[f"fills_ask_{h}ns"] = fills_ask[h]
        for ah in adv_horizons:
            total_censored = 0
            for reason in censored_reasons:
                count = state.censored.get((reason, ah), 0)
                row[f"{reason}_{ah}ns"] = count
                total_censored += count
            row[f"censored_prejoin_filled_{ah}ns"] = total_censored
            row[f"censored_filled_{ah}ns"] = exported_censored[ah]
        accounting.append(row)

        out_path = out / f"day_{state.day_index}.parquet"
        joined.write_parquet(str(out_path))
        print(
            f"  Saved {len(joined)} rows to {out_path} "
            f"(trading_day={key}, events={state.input_events})",
            flush=True,
        )
        shutil.rmtree(state.batch_dir, ignore_errors=True)
        del days[key]

    # --- single chronological pass over all input files ---
    prev_live_ts: int | None = None
    closing_key: int | None = None
    longest_horizon_ns = max(horizons_ns)
    for date_str in date_strs:
        # Bootstrap timestamps can describe historical entry times. Use
        # the first live timestamp to decide whether this is a weekend gap.
        bootstrap = []
        in_bootstrap = True
        bootstrap_clear_seen = False
        bootstrap_burst_ts = None
        for file_row_idx, event in enumerate(
            stream_day_mbo(str(in_dir / f"{date_str}.parquet"))
        ):
            ts = event.timestamp_ns
            if in_bootstrap:
                leading_clear = file_row_idx == 0 and event.action == "CLEAR_BOOK"
                burst_add = (
                    bootstrap_clear_seen
                    and event.action == "ADD"
                    and (bootstrap_burst_ts is None or ts == bootstrap_burst_ts)
                )
                if event.flags & SNAPSHOT_FLAG or leading_clear or burst_add:
                    bootstrap_clear_seen |= event.action == "CLEAR_BOOK"
                    if burst_add and bootstrap_burst_ts is None:
                        bootstrap_burst_ts = ts
                    bootstrap.append(event)
                    continue
                in_bootstrap = False
                if bootstrap and (
                    not book.orders_by_id
                    or (prev_live_ts is not None and crosses_weekend_gap(prev_live_ts, ts))
                ):
                    _reseed_book(bootstrap)
                bootstrap.clear()
            if prev_live_ts is not None and ts < prev_live_ts:
                raise ValueError(
                    "live ts_event decreased in file "
                    f"{date_str} row {file_row_idx}: {ts} < previous live {prev_live_ts}"
                )
            ts_advanced = prev_live_ts is not None and ts > prev_live_ts
            prev_live_ts = ts
            if ts_advanced and closing_key is not None:
                # Ordinary fills at or after the 17:00 CT open cannot
                # resolve a prior-day label, even at its inclusive deadline.
                # Finalize after the transition timestamp so NONE auction
                # executions can censor overlapping origins in feed order.
                # Strict-before deadlines expired before the transition.
                # Flush the remaining uncensored origins with observed fills.
                _finalize_day(closing_key, "session_end")
                closing_key = None
            if ts_advanced:
                _expire_labels_before(ts)
            if next_open_ns is None or ts >= next_open_ns:
                new_date = trading_day(ts)
                if new_date is None:
                    # Sunday pre-open order entry updates only the book.
                    book.apply(event)
                    continue
                if current_date is not None and new_date <= current_date:
                    raise ValueError(
                        "events are out of chronological session order: "
                        f"trading day {new_date} follows {current_date}"
                    )
                # Keep the old partition until every row at this timestamp
                # has had a chance to report the opening auction.
                closing_key = current_key
                current_date = new_date
                current_key = _day_key_of(current_date)
                _start_day(current_date)
                next_open_ns = session_open_utc_ns(current_date)
            state = days[current_key]
            state.input_events += 1
            for _side in ("BID", "ASK"):
                if next_label_time_by_side[_side] is None:
                    next_label_time_by_side[_side] = ts

            # Session open cuts off ordinary fills even at an inclusive
            # deadline. Only auction censoring can reach the prior session.
            boundary_auction = (
                closing_key is not None
                and event.side == "NONE"
                and event.action in ("TRADE", "FILL")
                and event.fill_qty > 0
            )
            # Fill detection runs before book.apply, so the book
            # still holds the pre-event state for mid capture.
            # Dispatch calls on_event only where it can change
            # state, per the branches in ActiveLabel.on_event:
            # an identified FILL affects only same-side labels at
            # the fill price, a CANCEL or MODIFY affects only
            # same-side labels still tracking the event order, a
            # NONE-side TRADE or FILL with fill_qty > 0 can censor
            # any eligible label, and CLEAR_BOOK invalidates any
            # eligible label. Bucket iteration stays in spawn
            # order, as the former active-list scan did. A label
            # that already filled or was invalidated returns at
            # the top of on_event, so it needs no call. book.apply
            # below still runs for every event.
            act = event.action
            if act == "FILL" and event.side != "NONE" and event.fill_qty > 0:
                bucket = labels_by_side_price.get((event.side, event.price_tq))
                if bucket:
                    for label in list(bucket.values()):
                        lid = id(label)
                        spawn_day = label_day.get(lid)
                        if spawn_day is None or spawn_day != current_key:
                            continue
                        filled = label.on_event(event, book)
                        if label.auction_censored_at_ns is not None:
                            _remove_active_label(label)
                            days[spawn_day].auction_censored_origins.add((label.timestamp_ns, label.side))
                            continue
                        if filled:
                            _schedule_adverse_for_fill(label, spawn_day)
            elif act in ("CANCEL", "MODIFY") and event.side != "NONE":
                bucket = labels_by_order.get(event.order_id)
                if bucket:
                    for label in list(bucket.values()):
                        lid = id(label)
                        spawn_day = label_day.get(lid)
                        if spawn_day is None or spawn_day != current_key:
                            continue
                        if label.fill_time_ns != -1 or label.invalidated:
                            continue
                        if label.side != event.side:
                            continue
                        if event.order_id not in label.ahead_orders:
                            # Stale bucket entry: an earlier FILL
                            # consumed this order from the label.
                            # Membership never returns after spawn,
                            # so the entry can go.
                            bucket.pop(lid, None)
                            continue
                        filled = label.on_event(event, book)
                        if label.auction_censored_at_ns is not None:
                            _remove_active_label(label)
                            days[spawn_day].auction_censored_origins.add((label.timestamp_ns, label.side))
                            continue
                        if filled:
                            _schedule_adverse_for_fill(label, spawn_day)
                        if event.order_id not in label.ahead_orders:
                            bucket.pop(lid, None)
                    if not bucket:
                        labels_by_order.pop(event.order_id, None)
            elif act == "CLEAR_BOOK" or (
                act in ("TRADE", "FILL")
                and event.side == "NONE"
                and event.fill_qty > 0
            ):
                for label in list(active):
                    spawn_day = label_day[id(label)]
                    if spawn_day != current_key and (
                        not boundary_auction or label.timestamp_ns + longest_horizon_ns < ts
                    ):
                        continue
                    filled = label.on_event(event, book)
                    if label.auction_censored_at_ns is not None:
                        _remove_active_label(label)
                        days[spawn_day].auction_censored_origins.add((label.timestamp_ns, label.side))
                        continue
                    if not filled:
                        continue
                    _schedule_adverse_for_fill(label, spawn_day)
            # Every other action is a provable no-op in on_event:
            # ADD falls through to the final return, a
            # side-carrying TRADE returns at its branch, NONE
            # fails the side check, and an identified FILL with
            # fill_qty <= 0 returns at its quantity check.

            book.apply(event)

            # Spawn at the label cadence with one timer per side.
            # Each timer advances only when that side spawns, so a
            # one-sided book at bootstrap cannot starve the other
            # side or privilege one side as the cadence driver.
            if event.flags & 128:
                for side in ("BID", "ASK"):
                    if ts < next_label_time_by_side[side]:
                        continue
                    label = spawn_label(book, ts, side=side, order_qty=1)
                    if label is not None:
                        active.append(label)
                        label_day[id(label)] = current_key
                        for h_idx, h in enumerate(horizons_ns):
                            heapq.heappush(expiry_heap, (ts + h, label_seq_counter, h_idx, label))
                        label_seq_counter += 1
                        label_spawn_ahead[id(label)] = tuple(label.ahead_orders)
                        labels_by_side_price.setdefault((label.side, label.price_tq), {})[id(label)] = label
                        for oid in label.ahead_orders:
                            labels_by_order.setdefault(oid, {})[id(label)] = label
                        if side == "ASK":
                            state.labels_spawned_ask += 1
                        else:
                            state.labels_spawned_bid += 1
                        next_label_time_by_side[side] = ts + LABEL_INTERVAL_NS

            if event.flags & 128:
                state.snapshot_rows.append(book.snapshot(timestamp_ns=ts))
                state.snapshots_captured += 1
                if len(state.snapshot_rows) >= SNAPSHOT_BATCH_SIZE:
                    pl.from_dicts(state.snapshot_rows, schema=SNAPSHOT_SCHEMA).write_parquet(
                        state.batch_dir / f"batch_{state.batch_idx:04d}.parquet"
                    )
                    state.snapshot_rows.clear()
                    state.batch_idx += 1

            # Fire adverse checks whose time has come. The book
            # has applied this event, per the existing convention.
            # pending_next_check_at is the earliest pending check
            # time, so quiet events skip the scan entirely. Fired
            # checks leave in list order, as the former scan did.
            if pending_next_check_at is not None and ts >= pending_next_check_at:
                kept_pending = []
                next_due = None
                for pa in pending_adverse:
                    if pa.trading_day == current_key and ts >= pa.check_at:
                        if book.bids and book.asks:
                            mid_now = (
                                book.bids.peekitem(-1)[0] + book.asks.peekitem(0)[0]
                            ) / 2.0
                            mid_chg = mid_now - pa.mid_at_fill
                            toxic = adverse_toxic(mid_chg, pa.side)
                            days[pa.trading_day].adverse_results[
                                (pa.label_ts, pa.side, pa.horizon_ns)
                            ] = (toxic, mid_chg)
                        else:
                            ck = ("censored_no_mid_at_check", pa.horizon_ns)
                            dst = days[pa.trading_day]
                            dst.censored[ck] = dst.censored.get(ck, 0) + 1
                    else:
                        kept_pending.append(pa)
                        if next_due is None or pa.check_at < next_due:
                            next_due = pa.check_at
                pending_adverse[:] = kept_pending
                pending_next_check_at = next_due

    if closing_key is not None:
        _finalize_day(closing_key, "session_end")
    if current_date is not None:
        _finalize_day(_day_key_of(current_date), "stream_end")

    if write_accounting_to is not None and accounting:
        pl.DataFrame(accounting).write_parquet(str(write_accounting_to))
    return accounting


def _process_one_day(
    date_str: str,
    day_idx: int,
    adv_horizons: list[int] | None = None,
) -> list[dict]:
    """Compatibility wrapper: process one UTC-date file.

    The file joins the session stream by itself. Output naming
    starts at day_idx for the first trading day in the file.
    Returns the per-trading-day accounting rows.
    """
    print(f"\n[{day_idx}] {date_str}...", flush=True)
    print(f"  horizons_ns={horizons_ns}", flush=True)
    return _process_files(
        [date_str], day_start_idx=day_idx, adv_horizons=adv_horizons
    )


if __name__ == "__main__":
    rows = _process_files(
        DATES,
        day_start_idx=1,
        write_accounting_to=OUT_DIR / "accounting.parquet",
    )
    print(f"Trading days: {len(rows)}")
    for r in rows:
        print(
            f"  trading_day={r['trading_day']} day_{r['day_index']}: "
            f"events={r['input_events']} output_rows={r['output_rows']} "
            f"spawned_bid={r['labels_spawned_bid']} "
            f"spawned_ask={r['labels_spawned_ask']}"
        )
