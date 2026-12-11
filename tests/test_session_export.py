"""Tests for session-correct both-side export (issue #3).

Covers trading-day assignment across DST and the Sunday open,
book and label carry-over across UTC midnight and the daily
break, mirrored ask-side labels with queue-vs-touch accounting,
nullable censored adverse outcomes, the inclusive toxic
boundary, and per-day accounting reconciliation.
"""

from datetime import datetime, timezone

import polars as pl
import pytest

from qsim.l3_recon import Book, spawn_label
from qsim.pipeline import L3Event
from qsim.session import is_sunday_evening, session_open_utc_ns, trading_day_key
from scripts.export_days import _process_files, adverse_toxic

ADH = [10_000_000]
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _ns(year, month, day, hour=0, minute=0, second=0, ns=0):
    dt = datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)
    delta = dt - EPOCH
    return (delta.days * 86400 + delta.seconds) * 1_000_000_000 + ns


def _row(ts, side, price, order_id, action, size, flags=0):
    return {
        "ts_event": ts,
        "side": side,
        "price": price,
        "order_id": order_id,
        "action": action,
        "size": size,
        "flags": flags,
    }


def _run(tmp_path, files, adv_horizons=None):
    """Write UTC-date parquet files and run the session export."""
    in_dir = tmp_path / "in"
    out_dir = tmp_path / "out"
    in_dir.mkdir(parents=True, exist_ok=True)
    for date_str, rows in files.items():
        pl.DataFrame(rows).write_parquet(str(in_dir / f"{date_str}.parquet"))
    accounting = _process_files(
        sorted(files),
        day_start_idx=1,
        adv_horizons=adv_horizons or ADH,
        input_dir=in_dir,
        out_dir=out_dir,
    )
    outputs = [
        pl.read_parquet(str(out_dir / f"day_{i}.parquet"))
        for i in range(1, len(accounting) + 1)
    ]
    return accounting, outputs


def _standard_book(t0):
    """Ask-only first event, then a two-sided book. Bid ahead is b1."""
    return [
        _row(t0 + 0, "A", 250.25, "a1", "A", 5, 128),
        _row(t0 + 1, "B", 250.0, "b1", "A", 5, 128),
        _row(t0 + 2, "B", 250.0, "b2", "A", 1),
        _row(t0 + 3, "B", 249.75, "b3", "A", 10),
        _row(t0 + 4, "A", 250.25, "a2", "A", 3),
        _row(t0 + 5, "A", 250.5, "a3", "A", 10),
    ]


# ---------------------------------------------------------------------------
# Trading-day assignment (pure function)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "ts,key,sunday",
    [
        # Ordinary Sunday-evening open in daylight time (CDT).
        (_ns(2026, 6, 7, 21, 59, 59), None, False),
        (_ns(2026, 6, 7, 22, 0, 0), 20260608, True),
        (_ns(2026, 6, 8, 2, 0, 0), 20260608, True),   # Sun 21:00 CDT
        (_ns(2026, 6, 8, 5, 0, 0), 20260608, False),  # Mon 00:00 CDT
        # Daily break 16:00-16:45 CDT stays in the closing day.
        (_ns(2026, 6, 9, 20, 59, 59), 20260609, False),
        (_ns(2026, 6, 9, 21, 0, 0), 20260609, False),
        (_ns(2026, 6, 9, 21, 45, 0), 20260609, False),
        (_ns(2026, 6, 9, 22, 0, 0), 20260610, False),
        # Spring forward 2025-03-09: Saturday open is 23:00 UTC
        # (CST), Sunday open is 22:00 UTC (CDT).
        (_ns(2025, 3, 8, 22, 59, 59), 20250308, False),
        (_ns(2025, 3, 8, 23, 0, 0), 20250309, False),
        (_ns(2025, 3, 9, 21, 59, 59), None, False),
        (_ns(2025, 3, 9, 22, 0, 0), 20250310, True),
        (_ns(2025, 3, 10, 2, 0, 0), 20250310, True),
        # Fall back 2025-11-02: Saturday open is 22:00 UTC (CDT),
        # Sunday open is 23:00 UTC (CST).
        (_ns(2025, 11, 1, 21, 59, 59), 20251101, False),
        (_ns(2025, 11, 1, 22, 0, 0), 20251102, False),
        (_ns(2025, 11, 2, 22, 59, 59), None, False),
        (_ns(2025, 11, 2, 23, 0, 0), 20251103, True),
        (_ns(2025, 11, 3, 4, 0, 0), 20251103, True),  # Sun 22:00 CST
        (_ns(2025, 11, 3, 5, 0, 0), 20251103, True),  # Sun 23:00 CST
    ],
)
def test_trading_day_key_boundaries(ts, key, sunday):
    assert trading_day_key(ts) == key
    assert is_sunday_evening(ts) is sunday


def test_session_open_utc_instants():
    from datetime import date

    # 17:00 CT is 22:00 UTC in CDT and 23:00 UTC in CST.
    assert session_open_utc_ns(date(2025, 3, 9)) == _ns(2025, 3, 9, 22)
    assert session_open_utc_ns(date(2025, 3, 8)) == _ns(2025, 3, 8, 23)
    assert session_open_utc_ns(date(2025, 11, 2)) == _ns(2025, 11, 2, 23)
    assert session_open_utc_ns(date(2025, 11, 1)) == _ns(2025, 11, 1, 22)


def test_same_key_across_utc_midnight_inside_session():
    evening = _ns(2026, 6, 9, 4, 30)   # Mon 23:30 CDT, trading Tue
    morning = _ns(2026, 6, 9, 15, 0)   # Tue 10:00 CDT, trading Tue
    assert trading_day_key(evening) == trading_day_key(morning) == 20260609


# ---------------------------------------------------------------------------
# Inclusive toxic boundary (unit)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "side,chg,expected",
    [
        ("BID", -1.0, 1),
        ("BID", -1.000001, 1),
        ("BID", -0.999999, 0),
        ("BID", 0.0, 0),
        ("BID", 1.0, 0),
        ("ASK", 1.0, 1),
        ("ASK", 1.000001, 1),
        ("ASK", 0.999999, 0),
        ("ASK", 0.0, 0),
        ("ASK", -1.0, 0),
    ],
)
def test_adverse_toxic_inclusive_boundary(side, chg, expected):
    assert adverse_toxic(chg, side) == expected


# ---------------------------------------------------------------------------
# Ask queue vs touch totals (zero mismatch)
# ---------------------------------------------------------------------------


def test_ask_queue_matches_touch_totals():
    book = Book()
    for oid, price, qty in [("o1", 1001, 5), ("o2", 1001, 3), ("o3", 1002, 7)]:
        book.apply(L3Event(
            timestamp_ns=1000, symbol="ES", side="ASK", price_tq=price,
            order_id=oid, action="ADD", quantity=qty, fill_qty=0, flags=128,
        ))
    snap = book.snapshot(timestamp_ns=1000)
    label = spawn_label(book, 1000, side="ASK", order_qty=1)
    assert label is not None
    assert label.price_tq == 1001
    assert label.total_queue_depth_ahead == snap["ask_sz_00"] == 8
    assert label.queue_position == snap["ask_ct_00"] == 2
    # Fill the ahead queue (8) plus the hypothetical lot (1) passively.
    ev = L3Event(
        timestamp_ns=2000, symbol="ES", side="ASK", price_tq=1001,
        order_id="o1", action="FILL", quantity=0, fill_qty=9, flags=0,
    )
    assert label.on_event(ev, book) is True
    assert label.fill_time_ns == 2000
    assert label.remaining_ahead == 0


# ---------------------------------------------------------------------------
# Export scenarios
# ---------------------------------------------------------------------------


def _bid_fill_scenario(tmp_path, ask_price_after):
    """Bid fill, then set the post-fill ask to ask_price_after."""
    t0 = _ns(2026, 6, 9, 15, 0, 0)
    rows = _standard_book(t0)
    rows += [
        _row(t0 + 100, "B", 250.0, "b1", "C", 0),
        _row(t0 + 101, "B", 250.0, "b2", "C", 0),
        _row(t0 + 102, "A", 250.0, "trade1", "T", 1),
        _row(t0 + 102, "B", 250.0, "fill1", "F", 1),
        _row(t0 + 200, "A", 250.25, "a1", "C", 0),
        _row(t0 + 201, "A", 250.25, "a2", "C", 0),
        _row(t0 + 202, "A", ask_price_after, "a4", "A", 5),
        _row(t0 + 10_000_102, "B", 249.75, "b5", "A", 5),
        _row(t0 + 100_000_001, "A", 251.5, "a6", "A", 5, 128),
    ]
    accounting, outputs = _run(tmp_path, {"20260609": rows})
    df = outputs[0]
    return df.filter(
        (pl.col("side") == "BID") & (pl.col("timestamp_ns") == t0 + 1)
    )


def test_bid_exact_boundary_toxic(tmp_path):
    # Post-fill mid is 999.0 vs fill mid 1000.0: exactly -1.0 tq.
    row = _bid_fill_scenario(tmp_path, 249.75)
    assert len(row) == 1
    assert row["filled_100000000ns"][0] == 1
    assert row["dmid_10000000ns"][0] == -1.0
    assert row["toxic_10000000ns"][0] == 1


def test_bid_just_inside_boundary_not_toxic(tmp_path):
    # Post-fill mid is 999.5 vs fill mid 1000.0: -0.5 tq.
    row = _bid_fill_scenario(tmp_path, 250.0)
    assert len(row) == 1
    assert row["dmid_10000000ns"][0] == -0.5
    assert row["toxic_10000000ns"][0] == 0


def _ask_fill_scenario(tmp_path, move):
    t0 = _ns(2026, 6, 9, 15, 0, 0)
    rows = [
        _row(t0 + 0, "B", 249.75, "b_idx", "A", 5, 128),
        _row(t0 + 1, "A", 250.25, "a1", "A", 5, 128),
        _row(t0 + 2, "A", 250.25, "a2", "A", 3),
        _row(t0 + 3, "A", 250.5, "a3", "A", 10),
        _row(t0 + 4, "B", 249.75, "b9", "A", 10),
        _row(t0 + 100, "A", 250.25, "a1", "C", 0),
        _row(t0 + 102, "B", 250.25, "trade1", "T", 1),
        _row(t0 + 102, "A", 250.25, "fill1", "F", 1),
    ]
    if move == "exact":
        # New best bid at the ask price: mid rises exactly +1.0 tq.
        rows.append(_row(t0 + 200, "B", 250.25, "b10", "A", 5))
    else:
        # Cancel the behind ask: mid rises +0.5 tq only.
        rows.append(_row(t0 + 200, "A", 250.25, "a2", "C", 0))
    rows += [
        _row(t0 + 10_000_102, "B", 249.75, "b11", "A", 5),
        _row(t0 + 100_000_001, "A", 251.5, "a7", "A", 5, 128),
    ]
    accounting, outputs = _run(tmp_path, {"20260609": rows})
    df = outputs[0]
    return df.filter(
        (pl.col("side") == "ASK") & (pl.col("timestamp_ns") == t0 + 1)
    )


def test_ask_mirrored_fill_exact_boundary_toxic(tmp_path):
    row = _ask_fill_scenario(tmp_path, "exact")
    assert len(row) == 1
    assert row["filled_100000000ns"][0] == 1
    assert row["dmid_10000000ns"][0] == 1.0
    assert row["toxic_10000000ns"][0] == 1


def test_ask_just_inside_boundary_not_toxic(tmp_path):
    row = _ask_fill_scenario(tmp_path, "inside")
    assert len(row) == 1
    assert row["dmid_10000000ns"][0] == 0.5
    assert row["toxic_10000000ns"][0] == 0


def test_censored_fill_yields_null_toxic(tmp_path):
    t0 = _ns(2026, 6, 9, 15, 0, 0)
    rows = _standard_book(t0)
    rows += [
        _row(t0 + 100, "B", 250.0, "b1", "C", 0),
        _row(t0 + 101, "B", 250.0, "b2", "C", 0),
        _row(t0 + 102, "A", 250.0, "trade1", "T", 1),
        _row(t0 + 102, "B", 250.0, "fill1", "F", 1),
        # Stream ends before the 10ms adverse check can fire.
        _row(t0 + 5_000_102, "B", 249.75, "b5", "A", 5, 128),
    ]
    accounting, outputs = _run(tmp_path, {"20260609": rows})
    df = outputs[0]
    row = df.filter(
        (pl.col("side") == "BID") & (pl.col("timestamp_ns") == t0 + 1)
    )
    assert len(row) == 1
    assert row["filled_100000000ns"][0] == 1
    assert row["toxic_10000000ns"][0] is None
    assert row["dmid_10000000ns"][0] is None
    assert len(accounting) == 1
    acc = accounting[0]
    assert acc["censored_at_stream_end_10000000ns"] == 1
    assert acc["censored_filled_10000000ns"] == 1


def test_no_midnight_reset_across_files(tmp_path):
    t_evening = _ns(2026, 6, 8, 22, 0, 0)          # Mon 17:00 CDT
    t_spawn = _ns(2026, 6, 8, 23, 59, 59, 999_000_000)
    t_midnight = _ns(2026, 6, 9, 0, 0, 0)
    file1 = [
        _row(t_evening + 0, "A", 250.25, "a1", "A", 5, 128),
        _row(t_evening + 1, "B", 250.0, "b1", "A", 5, 128),
        _row(t_evening + 2, "B", 249.75, "b3", "A", 10),
        _row(t_evening + 3, "A", 250.5, "a3", "A", 10),
        _row(t_spawn, "B", 250.0, "b2", "A", 1, 128),
    ]
    file2 = [
        _row(t_midnight + 1000, "B", 250.0, "b1", "C", 0),
        _row(t_midnight + 2000, "B", 250.0, "b2", "C", 0),
        _row(t_midnight + 3000, "A", 250.0, "trade1", "T", 1),
        _row(t_midnight + 3000, "B", 250.0, "fill1", "F", 1),
        _row(t_midnight + 3_010_000, "A", 250.25, "a1", "C", 0),
        _row(t_midnight + 3_011_000, "A", 249.5, "a_new", "A", 5, 128),
        _row(t_spawn + 100_000_000, "A", 251.5, "a6", "A", 5, 128),
    ]
    accounting, outputs = _run(
        tmp_path, {"20260608": file1, "20260609": file2}
    )
    assert len(accounting) == 1
    assert accounting[0]["trading_day"] == 20260609
    assert accounting[0]["input_events"] == len(file1) + len(file2)
    df = outputs[0]
    assert set(df["trading_day"].to_list()) == {20260609}
    row = df.filter(
        (pl.col("side") == "BID") & (pl.col("timestamp_ns") == t_spawn)
    )
    assert len(row) == 1
    assert row["filled_100000000ns"][0] == 1
    assert row["toxic_10000000ns"][0] == 1


def test_break_carry_over(tmp_path):
    # Changed expectation (audit finding 5): a fill after the
    # longest horizon creates no adverse outcome. The pre-break
    # label fills after the break, past every horizon, so its
    # toxic and delta-mid stay null. A new label spawned after
    # the break from the carried book then fills within horizon
    # and carries consistent filled and toxic values.
    t0 = _ns(2026, 6, 9, 15, 0, 0)
    t_pre = _ns(2026, 6, 9, 20, 59, 59, 999_000_000)   # 15:59:59.999 CDT
    t_post = _ns(2026, 6, 9, 21, 45, 0, 1_000_000)     # 16:45:00.001 CDT
    rows = _standard_book(t0)
    for i in range(5):
        rows.append(_row(t0 + 200_000_000 * (i + 1), "B", 249.75, f"bmid{i}", "A", 5, 128))
    rows += [
        _row(t_pre, "B", 249.75, "bpre", "A", 5, 128),
        _row(t_pre + 1000, "B", 250.0, "b1", "C", 0),
        _row(t_pre + 1500, "B", 250.0, "b2", "C", 0),
        _row(t_post, "A", 250.0, "trade1", "T", 1),
        _row(t_post, "B", 250.0, "fill1", "F", 1, 128),
        _row(t_post + 500, "B", 249.75, "bbehind", "A", 5),
    ]
    for j, oid in enumerate(["b3", "bmid0", "bmid1", "bmid2", "bmid3", "bmid4", "bpre"]):
        rows.append(_row(t_post + 1000 + 100 * j, "B", 249.75, oid, "C", 0))
    rows += [
        _row(t_post + 2000, "A", 249.75, "trade2", "T", 1),
        _row(t_post + 2000, "B", 249.75, "fill2", "F", 1),
        _row(t_post + 3000, "A", 250.25, "a1", "C", 0),
        _row(t_post + 3100, "A", 250.25, "a2", "C", 0),
        _row(t_post + 3200, "A", 249.75, "a8", "A", 5),
        _row(t_post + 10_010_000, "B", 249.75, "bpost", "A", 5, 128),
    ]
    accounting, outputs = _run(tmp_path, {"20260609": rows})
    assert len(accounting) == 1
    df = outputs[0]
    pre = df.filter(
        (pl.col("side") == "BID") & (pl.col("timestamp_ns") == t_pre)
    )
    assert len(pre) == 1
    assert pre["filled_5000000000ns"][0] == 0
    # Filled equals 0 implies toxic and delta-mid are null.
    assert pre["toxic_10000000ns"][0] is None
    assert pre["dmid_10000000ns"][0] is None
    assert pre["trading_day"][0] == 20260609
    post = df.filter(
        (pl.col("side") == "BID") & (pl.col("timestamp_ns") == t_post)
    )
    assert len(post) == 1
    assert post["filled_100000000ns"][0] == 1
    assert post["dmid_10000000ns"][0] == -1.0
    assert post["toxic_10000000ns"][0] == 1


def test_accounting_reconciles_multi_session(tmp_path):
    sun = _ns(2026, 6, 7, 22, 0, 0)       # Sun 17:00 CDT, trading Mon
    mon = _ns(2026, 6, 8, 15, 0, 0)       # Mon 10:00 CDT, trading Mon
    mon_eve = _ns(2026, 6, 9, 2, 0, 0)    # Mon 21:00 CDT, trading Tue
    file_sun = [
        _row(sun + 0, "A", 250.25, "a1", "A", 5, 128),
        _row(sun + 1, "B", 250.0, "b1", "A", 5, 128),
        _row(sun + 2, "B", 249.75, "b3", "A", 10),
        _row(sun + 3, "A", 250.5, "a3", "A", 10),
        _row(sun + 100_000_002, "B", 249.75, "b2", "A", 5, 128),
        _row(sun + 200_000_002, "A", 251.5, "a9", "A", 5, 128),
    ]
    file_mon = [
        # No ask add here: the carried Sunday ask must still price
        # the Monday snapshot (mid 1000.5 from bid 1000 and ask 1001).
        _row(mon + 0, "B", 249.75, "bm1", "A", 5, 128),
        _row(mon + 1000, "A", 250.25, "a1", "C", 0),
        _row(mon + 2000, "A", 250.5, "a3", "A", 10, 128),
        _row(mon + 3000, "A", 251.5, "a9", "C", 0, 128),
        _row(mon + 100_000_000, "B", 249.75, "bm2", "A", 5, 128),
    ]
    file_tue = [
        _row(mon_eve + 0, "A", 250.25, "ta1", "A", 5, 128),
        _row(mon_eve + 1, "B", 250.0, "tb1", "A", 5, 128),
        _row(mon_eve + 100_000_002, "B", 249.75, "tb2", "A", 5, 128),
        _row(mon_eve + 200_000_002, "A", 251.5, "ta9", "A", 5, 128),
    ]
    files = {"20260607": file_sun, "20260608": file_mon, "20260609": file_tue}
    accounting, outputs = _run(tmp_path, files)
    assert [a["trading_day"] for a in accounting] == [20260608, 20260609]
    total_in = sum(len(v) for v in files.values())
    assert sum(a["input_events"] for a in accounting) == total_in
    reasons = [
        "censored_no_mid_at_fill",
        "censored_no_mid_at_check",
        "censored_at_session_end",
        "censored_at_stream_end",
        "censored_at_reseed",
    ]
    for acc_idx, acc in enumerate(accounting):
        # Changed arithmetic (audit finding 3): duplicate-timestamp
        # snapshots drop before the touch filter.
        assert acc["snapshots_after_touch_filter"] == (
            acc["snapshots_captured"]
            - acc["dropped_snapshots_duplicate_timestamp"]
            - acc["dropped_snapshots_missing_touch"]
        )
        assert acc["feature_rows"] == (
            acc["snapshots_after_touch_filter"] - acc["dropped_in_features"]
        )
        assert acc["output_rows"] == acc["joined_rows"] - acc["dropped_joined_rows"]
        assert acc["joined_rows"] == (
            acc["labels_completed_bid"] + acc["labels_completed_ask"]
            - acc["dropped_label_rows_no_feature"]
        )
        for side in ("bid", "ask"):
            assert acc[f"labels_spawned_{side}"] > 0
            assert acc[f"labels_spawned_{side}"] == (
                acc[f"labels_expired_{side}"] + acc[f"labels_flushed_{side}"]
                + acc[f"auction_censored_{side}"] + acc[f"reseeded_censored_{side}"]
            )
            assert acc[f"labels_completed_{side}"] == (
                acc[f"labels_expired_{side}"] + acc[f"labels_flushed_{side}"]
            )
        for h in (100_000_000, 1_000_000_000, 5_000_000_000):
            assert acc[f"fills_bid_{h}ns"] <= acc["labels_spawned_bid"]
            assert acc[f"fills_ask_{h}ns"] <= acc["labels_spawned_ask"]
        for reason in reasons:
            # Changed meaning (audit finding 5): reason totals are
            # pre-join. censored_filled counts exported rows only.
            assert acc[f"censored_prejoin_filled_10000000ns"] == sum(
                acc[f"{r}_10000000ns"] for r in reasons
            )
        exported_censored = outputs[acc_idx].filter(
            (pl.col("filled_5000000000ns") == 1)
            & pl.col("toxic_10000000ns").is_null()
        ).height
        assert acc["censored_filled_10000000ns"] == exported_censored
    df_mon = outputs[0]
    assert set(df_mon["trading_day"].to_list()) == {20260608}
    # Sunday-evening rows are flagged, Monday daytime rows are not.
    assert df_mon.filter(pl.col("is_sunday_evening") == 1).height > 0
    assert df_mon.filter(pl.col("is_sunday_evening") == 0).height > 0
    # Carried Sunday ask prices the Monday snapshot.
    mon_rows = df_mon.filter(pl.col("timestamp_ns") == mon)
    assert len(mon_rows) > 0
    assert mon_rows["midprice_tq"][0] == 1000.5
    df_tue = outputs[1]
    assert set(df_tue["trading_day"].to_list()) == {20260609}


# ---------------------------------------------------------------------------
# Audit findings for ticket #3: bootstrap, monotonic, canonical
# snapshots, exact-deadline expiry, sparse schema
# ---------------------------------------------------------------------------


def test_default_dates_include_sunday_file():
    from scripts.export_days import DATES

    assert "20260607" in DATES
    assert DATES.index("20260607") == DATES.index("20260605") + 1
    assert DATES.index("20260607") == DATES.index("20260608") - 1


def test_bootstrap_rows_seed_empty_book_and_skip_later_files(tmp_path):
    # Snapshot-flagged rows (bit 32) at a file head restate resting
    # orders with original entry times. They seed an empty book.
    # In a later file they must not replay: their timestamps run
    # backward and their CLEAR_BOOK would wipe the carried book.
    t0 = _ns(2026, 6, 9, 15, 0, 0)
    file1 = [
        _row(t0 - 1000, "N", 0, "0", "R", 0, 40),
        _row(t0 - 1000, "A", 250.25, "a1", "A", 5, 40),
        _row(t0 - 999, "B", 250.0, "b1", "A", 5, 40),
        _row(t0, "B", 249.75, "b3", "A", 10, 128),
    ]
    file2 = [
        _row(t0 - 5000, "N", 0, "0", "R", 0, 40),
        _row(t0 - 5000, "B", 250.0, "b1", "A", 5, 40),
        _row(t0 + 1000, "B", 250.0, "b1", "C", 0),
        _row(t0 + 2000, "A", 250.0, "trade1", "T", 1),
        _row(t0 + 2000, "B", 250.0, "fill1", "F", 1),
        _row(t0 + 100_000_000, "A", 251.5, "a9", "A", 5, 128),
    ]
    accounting, outputs = _run(
        tmp_path, {"20260609": file1, "20260610": file2}
    )
    assert len(accounting) == 1
    # Only live rows count. Bootstrap rows in both files excluded.
    assert accounting[0]["input_events"] == 1 + 4
    df = outputs[0]
    seeded = df.filter(pl.col("timestamp_ns") == t0)
    assert len(seeded) > 0
    # Bootstrapped ask 250.25 and bid 250.0 give mid 1000.5 tq.
    assert seeded["midprice_tq"][0] == 1000.5
    label = df.filter(
        (pl.col("side") == "BID") & (pl.col("timestamp_ns") == t0)
    )
    assert len(label) == 1
    # Carried book survived file 2 bootstrap: the fill landed.
    assert label["filled_100000000ns"][0] == 1


def test_live_timestamp_decrease_across_files_raises(tmp_path):
    t0 = _ns(2026, 6, 9, 15, 0, 0)
    file1 = [
        _row(t0 + 0, "A", 250.25, "a1", "A", 5, 128),
        _row(t0 + 1, "B", 250.0, "b1", "A", 5, 128),
        _row(t0 + 200_000_000, "B", 249.75, "b3", "A", 10, 128),
    ]
    file2 = [
        _row(t0 + 100_000_000, "A", 250.5, "a3", "A", 10, 128),
    ]
    with pytest.raises(ValueError, match="live ts_event decreased.*20260610"):
        _run(tmp_path, {"20260609": file1, "20260610": file2})


def test_equal_timestamp_snapshots_use_first_canonical_only(tmp_path):
    # Three F_LAST rows share one timestamp with growing touch
    # sizes. The label spawns from the first. Output must hold
    # one row for the spawned side with the first touch sizes.
    t0 = _ns(2026, 6, 9, 15, 0, 0)
    rows = [
        _row(t0 + 0, "A", 250.25, "a1", "A", 5, 128),
        _row(t0 + 1, "B", 250.0, "b1", "A", 5, 128),
        _row(t0 + 1, "B", 250.0, "b2", "A", 7, 128),
        _row(t0 + 1, "B", 250.0, "b3", "A", 9, 128),
        _row(t0 + 100_000_001, "B", 249.75, "b9", "A", 5, 128),
        _row(t0 + 200_000_001, "A", 251.5, "a9", "A", 5, 128),
    ]
    accounting, outputs = _run(tmp_path, {"20260609": rows})
    df = outputs[0]
    at_ts = df.filter(pl.col("timestamp_ns") == t0 + 1)
    # Only the BID side spawns at this timestamp. The ask timer
    # last spawned at t0, so no ASK label exists here.
    assert at_ts.height == 1
    assert set(at_ts["side"].to_list()) == {"BID"}
    bid_row = at_ts.filter(pl.col("side") == "BID")
    assert bid_row["bid_sz_00"][0] == 5
    assert accounting[0]["dropped_snapshots_duplicate_timestamp"] == 2
    unique_keys = df.select(["timestamp_ns", "side"]).unique().height
    assert unique_keys == df.height


def test_exact_deadline_multi_fill_at_eof_exports_filled(tmp_path):
    # One lot stays ahead of the label. At the exact 100ms
    # deadline a TRADE and two FILL rows share a timestamp and
    # the deadline is the final timestamp of the stream. Only
    # the second FILL completes the label. Filled must be 1.
    t0 = _ns(2026, 6, 9, 15, 0, 0)
    rows = _standard_book(t0)
    rows += [
        _row(t0 + 50, "B", 250.0, "b1", "C", 0),
        _row(t0 + 100_000_001, "A", 250.0, "trade1", "T", 2),
        _row(t0 + 100_000_001, "B", 250.0, "fill1", "F", 1),
        _row(t0 + 100_000_001, "B", 250.0, "fill2", "F", 1),
    ]
    accounting, outputs = _run(tmp_path, {"20260609": rows})
    df = outputs[0]
    label = df.filter(
        (pl.col("side") == "BID") & (pl.col("timestamp_ns") == t0 + 1)
    )
    assert len(label) == 1
    assert label["filled_100000000ns"][0] == 1


def test_sparse_session_fixed_schema_and_null_volatility(tmp_path):
    # A book with only touch levels must still export every
    # level column. The volatility guard emits null on short
    # history. Issue #4: price nulls are preserved, absent-level
    # size and count cells are zero filled and counted.
    t0 = _ns(2026, 6, 9, 15, 0, 0)
    rows = [
        _row(t0 + 0, "A", 250.25, "a1", "A", 5, 128),
        _row(t0 + 1, "B", 250.0, "b1", "A", 5, 128),
        _row(t0 + 10_000_000_001, "B", 249.75, "b9", "A", 5, 128),
    ]
    accounting, outputs = _run(tmp_path, {"20260609": rows})
    df = outputs[0]
    assert df.height > 0
    for col in ("bid_px_09", "bid_sz_09", "bid_ct_09", "ask_px_09", "ask_sz_09", "ask_ct_09"):
        assert col in df.columns
        assert df.schema[col] == pl.Int64
    assert "volatility_5s" in df.columns
    # Issue #4 policy: missing level prices and tick offsets stay
    # null with indicator 1. Only size and count cells of absent
    # levels are zero filled (true aggregate zero), and that fill
    # is counted. Sparse-history volatility stays null.
    assert df["bid_px_09"].null_count() == df.height
    assert df["ask_px_09"].null_count() == df.height
    assert df["bid_px_offset_09_tq"].null_count() == df.height
    assert df["bid_px_missing_09"].to_list() == [1] * df.height
    assert df["bid_sz_09"].to_list() == [0] * df.height
    assert df["bid_ct_09"].to_list() == [0] * df.height
    assert df["volatility_5s"].null_count() == df.height
    assert accounting[0]["feature_null_values_zero_filled"] > 0
    assert accounting[0]["feature_null_values_preserved"] > 0
    assert accounting[0]["output_rows"] == accounting[0]["joined_rows"]


@pytest.mark.parametrize("auction_action", ["T", "F"])
def test_opening_auction_drops_partial_origins_on_both_sides(tmp_path, auction_action):
    t0 = _ns(2026, 6, 7, 22)
    second_origin = t0 + 100_000_000
    # The first origin expires during the sparse gap before the auction.
    # The second has two emitted horizons and one due at the auction.
    auction_ts = second_origin + 5_000_000_000
    rows = [
        _row(t0, "B", 250.0, "b1", "A", 5),
        _row(t0, "A", 250.25, "a1", "A", 5, 128),
        _row(second_origin, "B", 249.75, "b2", "A", 5, 128),
        _row(auction_ts, "N", 250.125, "b1", auction_action, 2),
    ]
    accounting, (output,) = _run(tmp_path, {"20260607": rows})
    assert set(output.select("timestamp_ns", "side").iter_rows()) == {
        (t0, "BID"), (t0, "ASK"),
    }
    for side in ("bid", "ask"):
        assert accounting[0][f"labels_spawned_{side}"] == 2
        assert accounting[0][f"labels_completed_{side}"] == 1
        assert accounting[0][f"labels_flushed_{side}"] == 0
        assert accounting[0][f"auction_censored_{side}"] == 1
    for h in (100_000_000, 1_000_000_000, 5_000_000_000):
        assert output[f"filled_{h}ns"].to_list() == [0, 0]


def test_opening_auction_keeps_prior_fill_and_post_auction_labels(tmp_path):
    t0 = _ns(2026, 6, 7, 22)
    after = t0 + 100_000_000
    rows = [
        _row(t0, "B", 250.0, "b1", "A", 5),
        _row(t0, "A", 250.25, "a1", "A", 5, 128),
        _row(t0 + 1, "A", 250.25, "a1", "F", 6),
        _row(t0 + 2, "N", 250.125, "b1", "F", 3),
        # The feed confirms the identified bid's reduced resting quantity.
        _row(after, "B", 250.0, "b1", "M", 2, 128),
        _row(after + 1, "B", 250.0, "b1", "F", 3),
    ]
    accounting, (output,) = _run(tmp_path, {"20260607": rows})
    assert set(output.select("timestamp_ns", "side", "filled_100000000ns").iter_rows()) == {
        (t0, "ASK", 1), (after, "BID", 1), (after, "ASK", 0),
    }
    assert accounting[0]["auction_censored_bid"] == 1
    assert accounting[0]["auction_censored_ask"] == 0
    assert accounting[0]["labels_flushed_bid"] == 1
    assert accounting[0]["labels_flushed_ask"] == 2


@pytest.mark.parametrize("non_auction_row_first", [False, True])
def test_opening_auction_censors_prior_day_origins_across_session_open(
    tmp_path, non_auction_row_first,
):
    session_open = _ns(2026, 6, 8, 22)  # 17:00 CDT, Tuesday trading day
    expired_origin = session_open - 5_100_000_000
    overlapping_origin = session_open - 5_000_000_000
    rows = [
        _row(expired_origin, "B", 250.0, "b1", "A", 5),
        _row(expired_origin, "A", 250.25, "a1", "A", 5, 128),
        _row(overlapping_origin, "B", 249.75, "b2", "A", 5, 128),
    ]
    ordinary_fill = _row(session_open, "B", 250.0, "b1", "F", 6)
    if non_auction_row_first:
        rows.append(ordinary_fill)
    rows.extend([
        _row(session_open, "N", 250.125, "auction", "T", 2),
        _row(session_open, "N", 250.125, "b1", "F", 2),
    ])
    if not non_auction_row_first:
        rows.append(ordinary_fill)
    if non_auction_row_first:
        # Cover both timestamp advance and EOF as finalization triggers.
        rows.append(_row(session_open + 1, "B", 250.0, "b1", "M", 3))
    accounting, (prior_output, next_output) = _run(tmp_path, {"20260608": rows})
    prior, next_day = accounting
    assert (prior["trading_day"], next_day["trading_day"]) == (20260608, 20260609)
    assert (prior["input_events"], next_day["input_events"]) == (3, len(rows) - 3)
    assert set(prior_output.select("timestamp_ns", "side").iter_rows()) == {
        (expired_origin, "BID"), (expired_origin, "ASK"),
    }
    assert prior_output["filled_5000000000ns"].to_list() == [0, 0]
    assert next_output.is_empty()
    for side in ("bid", "ask"):
        assert prior[f"labels_spawned_{side}"] == 2
        assert prior[f"labels_completed_{side}"] == 1
        assert prior[f"labels_expired_{side}"] == 1
        assert prior[f"labels_flushed_{side}"] == 0
        assert prior[f"auction_censored_{side}"] == 1
        assert next_day[f"auction_censored_{side}"] == 0


def test_weekly_bootstrap_replaces_book_before_unpartitioned_preopen(tmp_path):
    friday = _ns(2026, 6, 5, 21, 0, 0, 1)
    sunday_open = _ns(2026, 6, 7, 22)
    preopen = sunday_open - 3_600_000_000_000
    accounting, outputs = _run(tmp_path, {
        "20260605": [
            _row(friday, "B", 250.0, "b1", "A", 5),
            _row(friday, "A", 250.25, "a1", "A", 5),
            _row(friday, "A", 250.50, "a2", "A", 5, 128),
        ],
        "20260607": [
            # Restatements need not carry the Sunday timestamp.
            _row(friday, "N", None, "reset", "R", 0, 32),
            _row(friday, "B", 250.0, "b1", "A", 5, 32),
            _row(friday, "A", 250.50, "a2", "A", 5, 32),
            _row(preopen, "B", 250.25, "b2", "A", 3, 128),
            _row(sunday_open, "A", 250.75, "a3", "A", 5, 128),
        ],
    })
    assert [(r["day_index"], r["trading_day"], r["input_events"]) for r in accounting] == [
        (1, 20260605, 3), (2, 20260608, 1),
    ]
    assert outputs[0].is_empty()
    assert accounting[0]["reseeded_censored_bid"] == accounting[0]["reseeded_censored_ask"] == 1
    assert outputs[1].select("timestamp_ns", "is_sunday_evening", "midprice_tq").rows() == [
        (sunday_open, 1, 1001.5), (sunday_open, 1, 1001.5),
    ]


def test_empty_midnight_bootstrap_censors_labels_and_markouts(tmp_path):
    midnight = _ns(2026, 6, 9)
    origin = midnight - 300_000_000
    accounting, (output,) = _run(tmp_path, {
        "20260608": [
            _row(origin, "B", 250.0, "b1", "A", 5),
            _row(origin, "A", 250.25, "a1", "A", 5, 128),
            _row(midnight - 2, "A", 250.25, "a1", "F", 6),
            _row(midnight - 2, "A", 250.25, "a1", "C", 0),
            _row(midnight - 1, "B", 250.0, "b1", "C", 0),
        ],
        "20260609": [
            _row(origin, "N", None, "reset", "R", 0, 32),
            _row(origin, "B", 250.0, "b2", "A", 100, 32),
            _row(origin, "A", 250.25, "a2", "A", 5, 32),
            _row(midnight, "B", 250.0, "b2", "F", 1),
            _row(midnight + 10_000_000, "A", 250.50, "a3", "A", 5, 128),
        ],
    })
    previous = output.filter(pl.col("timestamp_ns") == origin)
    assert previous.select("side", "filled_5000000000ns", "toxic_10000000ns").rows() == [
        ("ASK", 1, None),
    ]
    row = accounting[0]
    for side in ("bid", "ask"):
        assert row[f"labels_spawned_{side}"] == 2
        assert row[f"labels_completed_{side}"] + row[f"reseeded_censored_{side}"] == 2
    assert row["reseeded_censored_bid"] == 1
    assert row["reseeded_censored_ask"] == 0
    assert row["fills_bid_5000000000ns"] == 0
    assert row["censored_at_reseed_10000000ns"] == 1
    assert row["censored_prejoin_filled_10000000ns"] == 1
    assert row["censored_filled_10000000ns"] == 1


def test_regular_fills_do_not_cross_session_open_at_inclusive_deadline(tmp_path):
    session_open = _ns(2026, 6, 8, 22)
    expired = session_open - 7_000_000_000
    deadline_equal = session_open - 5_000_000_000
    accounting, (prior, _) = _run(tmp_path, {"20260608": [
        _row(expired, "B", 250.0, "b1", "A", 5),
        _row(expired, "A", 250.25, "a1", "A", 5, 128),
        _row(deadline_equal, "B", 249.75, "b2", "A", 1, 128),
        _row(session_open, "B", 250.0, "b1", "F", 6),
        _row(session_open + 1, "A", 250.25, "a1", "F", 6),
    ]})
    assert set(prior["timestamp_ns"]) == {expired, deadline_equal}
    assert prior["filled_5000000000ns"].to_list() == [0, 0, 0, 0]
    for side in ("bid", "ask"):
        assert accounting[0][f"labels_completed_{side}"] == 2
        assert accounting[0][f"labels_expired_{side}"] == 1
        assert accounting[0][f"labels_flushed_{side}"] == 1
        assert accounting[0][f"auction_censored_{side}"] == 0
