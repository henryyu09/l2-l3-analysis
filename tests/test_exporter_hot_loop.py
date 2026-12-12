"""Tests for exporter hot-loop optimizations (Ticket 8, Option 1).

The optimizations under test are pure speed: indexed label
dispatch in scripts/export_days.py (on_event semantics unchanged)
and cached level totals in Book.snapshot. Each scenario here
distinguishes correct dispatch from a plausible indexing bug by
its effect on filled flags.
"""

import random
from datetime import datetime, timezone

import polars as pl
import pytest

from qsim.l3_recon import Book
from qsim.pipeline import L3Event
from scripts.export_days import _process_files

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


def _run(tmp_path, rows):
    in_dir = tmp_path / "in"
    out_dir = tmp_path / "out"
    in_dir.mkdir(parents=True, exist_ok=True)
    pl.DataFrame(rows).write_parquet(str(in_dir / "20260609.parquet"))
    accounting = _process_files(
        ["20260609"],
        day_start_idx=1,
        adv_horizons=ADH,
        input_dir=in_dir,
        out_dir=out_dir,
    )
    outputs = [
        pl.read_parquet(str(out_dir / f"day_{i}.parquet"))
        for i in range(1, len(accounting) + 1)
    ]
    return accounting, outputs


def _label_row(df, ts, side):
    out = df.filter((pl.col("side") == side) & (pl.col("timestamp_ns") == ts))
    assert len(out) == 1
    return out


def _standard_start(t0):
    # Both labels spawn at t0. BID ahead is b1 (5), ASK ahead is a1 (5).
    # The ask row carries no F_LAST flag: a snapshot taken before
    # the bid rests would miss the touch and drop the t0 feature.
    return [
        _row(t0, "A", 250.25, "a1", "A", 5),
        _row(t0, "B", 250.0, "b1", "A", 5, 128),
    ]


def _tail(t0):
    return [_row(t0 + 6_000_000_000, "B", 249.75, "btail", "A", 5, 128)]


def test_cancel_of_ahead_order_reaches_label(tmp_path):
    t0 = _ns(2026, 6, 9, 15, 0, 0)
    rows = _standard_start(t0)
    rows += [
        _row(t0 + 1, "B", 250.0, "b2", "A", 1),
        _row(t0 + 2, "B", 250.0, "b1", "C", 5),
        _row(t0 + 3, "B", 250.0, "fill1", "F", 2),
        _row(t0 + 3 + 10_000_000, "B", 249.75, "b9", "A", 5, 128),
    ]
    rows += _tail(t0)
    _acc, (df,) = _run(tmp_path, rows)
    row = _label_row(df, t0, "BID")
    # Cancel removed b1 from the ahead queue. The fill of 2 then
    # reaches the hypothetical order. Without the cancel dispatch
    # the ahead quantity 5 would absorb the fill.
    assert row["filled_100000000ns"][0] == 1
    assert row["toxic_10000000ns"][0] == 0


def test_modify_price_away_and_back_does_not_retrack(tmp_path):
    t0 = _ns(2026, 6, 9, 15, 0, 0)
    rows = _standard_start(t0)
    rows += [
        _row(t0 + 2, "B", 249.75, "b1", "M", 5),
        _row(t0 + 3, "B", 250.0, "b1", "M", 5),
        _row(t0 + 4, "B", 250.0, "fill1", "F", 1),
        _row(t0 + 4 + 10_000_000, "B", 249.75, "b9", "A", 5, 128),
    ]
    rows += _tail(t0)
    _acc, (df,) = _run(tmp_path, rows)
    row = _label_row(df, t0, "BID")
    # The price move away dropped b1 from the ahead queue for
    # good. The fill of 1 reaches the hypothetical order at once.
    assert row["filled_100000000ns"][0] == 1


def test_modify_size_increase_drops_ahead_order(tmp_path):
    t0 = _ns(2026, 6, 9, 15, 0, 0)
    rows = _standard_start(t0)
    rows += [
        _row(t0 + 2, "B", 250.0, "b1", "M", 9),
        _row(t0 + 3, "B", 250.0, "fill1", "F", 1),
        _row(t0 + 3 + 10_000_000, "B", 249.75, "b9", "A", 5, 128),
    ]
    rows += _tail(t0)
    _acc, (df,) = _run(tmp_path, rows)
    row = _label_row(df, t0, "BID")
    # A size increase loses queue priority, so the order moves
    # behind the hypothetical order and no longer tracks ahead.
    assert row["filled_100000000ns"][0] == 1


def test_modify_size_decrease_keeps_ahead_order(tmp_path):
    t0 = _ns(2026, 6, 9, 15, 0, 0)
    rows = _standard_start(t0)
    rows += [
        _row(t0 + 2, "B", 250.0, "b1", "M", 3),
        _row(t0 + 3, "B", 250.0, "fill1", "F", 3),
        _row(t0 + 150_000_000, "B", 250.0, "fill2", "F", 1),
        _row(t0 + 160_000_000, "B", 249.75, "b9", "A", 5, 128),
    ]
    rows += _tail(t0)
    _acc, (df,) = _run(tmp_path, rows)
    row = _label_row(df, t0, "BID")
    # The decreased ahead quantity 3 absorbs the first fill. The
    # second fill lands after 100ms, so only the 1s horizon fills.
    assert row["filled_100000000ns"][0] == 0
    assert row["filled_1000000000ns"][0] == 1


def test_expiry_emits_all_horizons_for_staggered_labels(tmp_path):
    t0 = _ns(2026, 6, 9, 15, 0, 0)
    rows = _standard_start(t0)
    rows += [
        _row(t0 + 1, "B", 250.0, "b2", "A", 1),
        _row(t0 + 2, "A", 250.25, "a2", "A", 3),
        _row(t0 + 50_000_000, "B", 250.0, "fill1", "F", 6),
        _row(t0 + 100_000_000, "B", 249.75, "b3", "A", 5, 128),
        _row(t0 + 150_000_000, "A", 250.25, "fill2", "F", 9),
        _row(t0 + 160_000_000, "A", 250.5, "a9", "A", 5, 128),
    ]
    rows += _tail(t0)
    acc, (df,) = _run(tmp_path, rows)
    bid0 = _label_row(df, t0, "BID")
    ask0 = _label_row(df, t0, "ASK")
    assert bid0["filled_100000000ns"][0] == 1
    assert ask0["filled_100000000ns"][0] == 0
    assert ask0["filled_1000000000ns"][0] == 1
    # Two labels per side expire through the heap path. The tail
    # row spawns one more per side, flushed at stream end.
    row = acc[0]
    assert row["labels_expired_bid"] == 2
    assert row["labels_expired_ask"] == 2
    assert row["labels_flushed_bid"] == 1
    assert row["labels_flushed_ask"] == 1


def _brute_snapshot(book, levels=10):
    out = {}
    bid_items = list(reversed(list(book.bids.items())))[:levels]
    ask_items = list(book.asks.items())[:levels]
    for i in range(levels):
        for prefix, items in (("bid", bid_items), ("ask", ask_items)):
            if i < len(items):
                price, orders = items[i]
                out[f"{prefix}_px_{i:02d}"] = price
                out[f"{prefix}_sz_{i:02d}"] = sum(o.quantity for o in orders)
                out[f"{prefix}_ct_{i:02d}"] = len(orders)
            else:
                out[f"{prefix}_px_{i:02d}"] = None
                out[f"{prefix}_sz_{i:02d}"] = None
                out[f"{prefix}_ct_{i:02d}"] = None
    return out


def test_book_snapshot_totals_match_level_sums():
    # Seeded random event sequence over every Book mutation path,
    # including a duplicate order id add and a clear. After each
    # event the cached totals snapshot must equal a brute force
    # sum over the level lists.
    rng = random.Random(42)
    book = Book()
    live = []
    ts = 1_000_000
    for step in range(400):
        ts += rng.randint(1, 1000)
        op = rng.random()
        if op < 0.40 or not live:
            side = rng.choice(["BID", "ASK"])
            price = rng.randint(990, 1010)
            qty = rng.randint(0, 9)
            if live and rng.random() < 0.10:
                oid = rng.choice(live)[0]
            else:
                oid = f"o{step}"
                live.append((oid, side))
            book.apply(L3Event(
                timestamp_ns=ts, symbol="ES", side=side, price_tq=price,
                order_id=oid, action="ADD", quantity=qty, fill_qty=0,
            ))
        elif op < 0.60:
            oid, _side = rng.choice(live)
            book.apply(L3Event(
                timestamp_ns=ts, symbol="ES", side="BID", price_tq=1000,
                order_id=oid, action="CANCEL", quantity=0, fill_qty=0,
                cancel_qty=rng.choice([0, 1, 3, 100]),
            ))
        elif op < 0.80:
            oid, side = rng.choice(live)
            book.apply(L3Event(
                timestamp_ns=ts, symbol="ES", side=side,
                price_tq=rng.randint(990, 1010),
                order_id=oid, action="MODIFY",
                quantity=rng.randint(0, 12), fill_qty=0,
            ))
        elif op < 0.90:
            oid, side = rng.choice(live)
            book.apply(L3Event(
                timestamp_ns=ts, symbol="ES", side=side, price_tq=1000,
                order_id=oid, action=rng.choice(["TRADE", "FILL"]),
                quantity=0, fill_qty=1,
            ))
        elif op < 0.95:
            book.apply(L3Event(
                timestamp_ns=ts, symbol="ES", side="NONE", price_tq=0,
                order_id="clr", action="CLEAR_BOOK", quantity=0, fill_qty=0,
            ))
            live = []
        else:
            oid = f"unknown{step}"
            book.apply(L3Event(
                timestamp_ns=ts, symbol="ES", side="BID", price_tq=1000,
                order_id=oid, action=rng.choice(["CANCEL", "MODIFY"]),
                quantity=3, fill_qty=0, cancel_qty=2,
            ))
        snap = book.snapshot(levels=10, timestamp_ns=ts)
        snap.pop("timestamp_ns")
        assert snap == _brute_snapshot(book, levels=10), f"step {step}"
        snap3 = book.snapshot(levels=3, timestamp_ns=ts)
        snap3.pop("timestamp_ns")
        assert snap3 == _brute_snapshot(book, levels=3), f"step {step} levels=3"


@pytest.mark.parametrize("clear_first", [False, True])
def test_missing_total_before_partial_cancel(clear_first):
    book = Book()
    fields = dict(symbol="ES", side="BID", price_tq=1000, order_id="b1", fill_qty=0)
    if clear_first:
        book.apply(L3Event(**fields, timestamp_ns=1, action="ADD", quantity=7))
        book.apply(L3Event(**fields, timestamp_ns=2, action="CLEAR_BOOK", quantity=0))
        assert not book._bid_level_totals
    book.apply(L3Event(**fields, timestamp_ns=3, action="ADD", quantity=5))
    del book._bid_level_totals[1000]
    book.apply(L3Event(**fields, timestamp_ns=4, action="CANCEL", quantity=0, cancel_qty=2))
    assert book.snapshot(levels=1, timestamp_ns=4)["bid_sz_00"] == 3
    book.apply(L3Event(**fields, timestamp_ns=5, action="CANCEL", quantity=0, cancel_qty=3))
    assert 1000 not in book._bid_level_totals
