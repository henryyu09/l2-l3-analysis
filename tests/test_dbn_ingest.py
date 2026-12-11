"""Synthetic tests for qsim.dbn_ingest. No real bundle file is opened here."""

import importlib.metadata
import importlib.util
import json
import subprocess
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest

from qsim.dbn_ingest import (
    IngestStats,
    assert_single_instrument,
    classify_symbol,
    contract_expiry,
    convert_dbn_file,
    instrument_map_from_metadata,
    iter_selected_rows,
    normalize_record,
    price_raw_to_tq,
    select_instrument_ids,
    validate_touch_totals,
    PARQUET_SCHEMA,
    UNDEF_PRICE,
    UNDEF_ORDER_SIZE,
)
from qsim.l3_recon import Book, spawn_label
from qsim.pipeline import L3Event, stream_day_mbo

ESU4_ID = 118
ESZ4_ID = 183748
SPREAD_ID = 46995
BID_RAW = 5502500000000
ASK_RAW = 5502750000000


def rec(ts, action, side, price, size, order_id, instrument_id=ESU4_ID, flags=0, **extra):
    row = {
        "ts_event": ts,
        "action": action,
        "side": side,
        "price": price,
        "size": size,
        "order_id": order_id,
        "instrument_id": instrument_id,
        "flags": flags,
    }
    row.update(extra)
    return row


def event(ts, action, side, price_tq, qty, order_id, fill=0, cancel=0, flags=128, instrument_id=ESU4_ID):
    return L3Event(
        timestamp_ns=ts, symbol="ESU4", side=side, price_tq=price_tq,
        order_id=order_id, action=action, quantity=qty, fill_qty=fill,
        flags=flags, cancel_qty=cancel, instrument_id=instrument_id,
    )


@pytest.mark.parametrize("raw,expected", [
    (5502500000000, 22010),
    (5502750000000, 22011),
    (0, 0),
    (UNDEF_PRICE, 0),
    (-250000000, -1),
    (250000000, 1),
])
def test_price_raw_to_tq(raw, expected):
    assert price_raw_to_tq(raw) == expected


def test_normalize_record_cancel_size_and_undef_price():
    row = normalize_record(1000, "C", "B", BID_RAW, 3, 6413388030924, ESU4_ID, 0)
    assert row["action"] == "C"
    assert row["side"] == "B"
    assert row["price_tq"] == 22010
    assert row["size"] == 3
    assert row["order_id"] == "6413388030924"
    assert row["instrument_id"] == ESU4_ID
    clear = normalize_record(2000, "R", "N", UNDEF_ORDER_SIZE and UNDEF_PRICE, UNDEF_ORDER_SIZE, 0, ESU4_ID, 40)
    assert clear["price_tq"] == 0
    assert clear["size"] == 0


def test_normalize_record_none_instrument_and_int64_bound():
    row = normalize_record(1, "A", "B", BID_RAW, 1, 7, None, 0)
    assert row["instrument_id"] is None
    big = normalize_record(1, "A", "B", BID_RAW, 1, 7, 42035970, 0)
    assert big["instrument_id"] == 42035970
    with pytest.raises(ValueError, match="Int64"):
        normalize_record(1, "A", "B", BID_RAW, 1, 7, 2**63, 0)


def test_classify_and_expiry():
    assert classify_symbol("ESU4") == "outright"
    assert classify_symbol("ESZ4") == "outright"
    assert classify_symbol("ESU4-ESZ4") == "spread"
    assert classify_symbol("ESU4-ESZ4-ESM5") == "spread"
    assert contract_expiry("ESU4") == (2024, 9)
    assert contract_expiry("ESH5") == (2025, 3)


MAPPINGS = {
    "ESU4": [{"start_date": date(2024, 7, 3), "end_date": date(2024, 7, 4), "symbol": "118"}],
    "ESZ4": [{"start_date": date(2024, 7, 3), "end_date": date(2024, 7, 4), "symbol": "183748"}],
    "ESU4-ESZ4": [{"start_date": date(2024, 7, 3), "end_date": date(2024, 7, 4), "symbol": "46995"}],
    "ESH5": [{"start_date": date(2025, 1, 1), "end_date": date(2025, 1, 2), "symbol": "999"}],
}


def test_instrument_map_from_metadata_date_filter():
    full = instrument_map_from_metadata(MAPPINGS)
    assert full == {118: "ESU4", 183748: "ESZ4", 46995: "ESU4-ESZ4", 999: "ESH5"}
    on_day = instrument_map_from_metadata(MAPPINGS, on_date=date(2024, 7, 3))
    assert 999 not in on_day
    assert on_day[ESU4_ID] == "ESU4"


def test_instrument_map_conflict_raises():
    bad = {
        "ESU4": [{"start_date": "2024-07-03", "end_date": "2024-07-04", "symbol": "1"}],
        "ESZ4": [{"start_date": "2024-07-03", "end_date": "2024-07-04", "symbol": "1"}],
    }
    with pytest.raises(ValueError, match="maps to both"):
        instrument_map_from_metadata(bad)


def test_select_outright_only_and_failures():
    imap = instrument_map_from_metadata(MAPPINGS)
    assert select_instrument_ids(imap, "ESU4") == {ESU4_ID}
    with pytest.raises(ValueError, match="spread"):
        select_instrument_ids(imap, "ESU4-ESZ4")
    with pytest.raises(ValueError, match="No instrument_id"):
        select_instrument_ids(imap, "ESM4")


def test_select_esh5_exact_symbol_excludes_spreads_and_other_expiries():
    bear_map = {
        777001: "ESH5",
        777002: "ESM5",
        777003: "ESZ4",
        777004: "ESH5-ESM5",
        118: "ESU4",
    }
    assert classify_symbol("ESH5") == "outright"
    assert contract_expiry("ESH5") == (2025, 3)
    assert select_instrument_ids(bear_map, "ESH5") == {777001}
    with pytest.raises(ValueError, match="No instrument_id"):
        select_instrument_ids(bear_map, "ESH9")


def test_iter_selected_rows_filters_spreads_and_others():
    imap = instrument_map_from_metadata(MAPPINGS, on_date=date(2024, 7, 3))
    records = [
        rec(1000, "R", "N", UNDEF_PRICE, 0, 0, flags=168),
        rec(1000, "A", "B", BID_RAW, 2, 11),
        rec(1001, "A", "B", BID_RAW, 5, 12, instrument_id=SPREAD_ID),
        rec(1002, "A", "A", ASK_RAW, 4, 13, instrument_id=ESZ4_ID),
        rec(1003, "A", "A", ASK_RAW, 1, 14, instrument_id=777777),
        rec(1004, "C", "B", BID_RAW, 1, 11),
        {"_type": "InstrumentDefMsg", "instrument_id": ESU4_ID, "symbol": "ESU4"},
    ]
    stats = IngestStats()
    rows = list(iter_selected_rows(records, imap, {ESU4_ID}, stats))
    assert [r["order_id"] for r in rows] == ["0", "11", "11"]
    assert stats.total_records == 7
    assert stats.mbo_records == 6
    assert stats.selected_records == 3
    assert stats.non_mbo_by_type == {"InstrumentDefMsg": 1}
    assert stats.definitions["118"]["symbol"] == "ESU4"
    assert stats.excluded_by_kind == {"spread": 1, "outright": 1, "unknown": 1}
    assert stats.instrument_counts[SPREAD_ID] == 1
    assert stats.selected_instrument_ids == {ESU4_ID}


def test_assert_single_instrument():
    one = [event(1, "ADD", "BID", 22010, 1, "a"), event(2, "ADD", "ASK", 22011, 1, "b")]
    assert assert_single_instrument(one) == (ESU4_ID, 0)
    two = one + [event(3, "ADD", "BID", 22009, 1, "c", instrument_id=ESZ4_ID)]
    with pytest.raises(ValueError, match="Two instruments"):
        assert_single_instrument(two)
    with_none = one + [event(3, "NONE", "NONE", 0, 0, "sys", instrument_id=None)]
    assert assert_single_instrument(with_none) == (ESU4_ID, 1)
    with pytest.raises(ValueError, match="None"):
        assert_single_instrument(with_none, allow_none=False)


def test_two_instrument_interleaved_separate_books():
    stream = [
        event(1, "ADD", "BID", 22010, 3, "shared", instrument_id=ESU4_ID),
        event(2, "ADD", "BID", 22020, 7, "shared", instrument_id=ESZ4_ID),
        event(3, "CANCEL", "BID", 22010, 0, "shared", cancel=3, instrument_id=ESU4_ID),
    ]
    with pytest.raises(ValueError, match="Two instruments"):
        assert_single_instrument(stream)
    books = {ESU4_ID: Book(), ESZ4_ID: Book()}
    for ev in stream:
        books[ev.instrument_id].apply(ev)
    assert "shared" not in books[ESU4_ID].orders_by_id
    assert books[ESZ4_ID].orders_by_id["shared"].quantity == 7


def _synthetic_book_stream():
    return [
        event(1000, "CLEAR_BOOK", "NONE", 0, 0, "0", flags=168),
        event(1001, "ADD", "BID", 22010, 10, "b1"),
        event(1002, "ADD", "ASK", 22011, 6, "a1"),
        event(1003, "CANCEL", "BID", 22010, 0, "b1", cancel=3, flags=128),
        event(1004, "TRADE", "ASK", 22011, 0, "t1", fill=2, flags=0),
        event(1005, "FILL", "BID", 22010, 0, "b1", fill=2, flags=0),
        event(1006, "MODIFY", "BID", 22010, 5, "b1", flags=128),
        event(1007, "MODIFY", "ASK", 22012, 4, "a1", flags=128),
        event(1008, "CLEAR_BOOK", "NONE", 0, 0, "0", flags=128),
        event(1009, "ADD", "BID", 22009, 1, "b2", flags=0),
        event(1010, "ADD", "ASK", 22013, 2, "a2", flags=128),
    ]


def test_validate_touch_totals_zero_on_synthetic_stream():
    result = validate_touch_totals(_synthetic_book_stream())
    assert result["mismatches"] == 0
    assert result["qty_abs_diff_total"] == 0
    assert result["boundaries_checked"] == 8
    assert result["instrument_id"] == ESU4_ID
    assert result["final_touch"]["BID"] == (22009, 1, 1)
    assert result["final_touch"]["ASK"] == (22013, 2, 1)


class _NoOpBook:
    def __init__(self):
        self.orders_by_id = {}
    def apply(self, event):
        pass
    def snapshot(self, levels=10, timestamp_ns=None):
        data = {}
        for i in range(levels):
            for prefix in ("bid", "ask"):
                data[f"{prefix}_px_{i:02d}"] = None
                data[f"{prefix}_sz_{i:02d}"] = None
                data[f"{prefix}_ct_{i:02d}"] = None
        return data


def test_validate_touch_totals_detects_mismatch():
    result = validate_touch_totals(_synthetic_book_stream(), book_factory=_NoOpBook)
    assert result["mismatches"] > 0
    assert result["examples"]


def test_validate_touch_totals_rejects_two_instruments():
    stream = _synthetic_book_stream() + [event(2000, "ADD", "BID", 1, 1, "x", instrument_id=ESZ4_ID)]
    with pytest.raises(ValueError, match="Two instruments"):
        validate_touch_totals(stream)


def test_converted_rows_roundtrip_through_pipeline(tmp_path):
    records = [
        rec(1000, "R", "N", UNDEF_PRICE, 0, 0, flags=168),
        rec(1001, "A", "B", BID_RAW, 10, 5001, flags=32),
        rec(1002, "A", "A", ASK_RAW, 6, 5002, flags=128),
        rec(1003, "C", "B", BID_RAW, 3, 5001, flags=128),
        rec(1004, "T", "A", ASK_RAW, 2, 5003, flags=0),
        rec(1005, "F", "B", BID_RAW, 2, 5001, flags=128),
        rec(1006, "M", "B", BID_RAW, 0, 5001, flags=128),
        rec(1007, "N", "N", UNDEF_PRICE, 0, 5004, flags=128),
    ]
    rows = list(iter_selected_rows(records, {ESU4_ID: "ESU4"}, {ESU4_ID}))
    path = tmp_path / "converted.parquet"
    pl.DataFrame(rows, schema=PARQUET_SCHEMA).write_parquet(path)
    frame = pl.read_parquet(path)
    assert frame.schema["instrument_id"] == pl.Int64
    events = list(stream_day_mbo(str(path), symbol="ESU4"))
    assert [e.action for e in events] == ["CLEAR_BOOK", "ADD", "ADD", "CANCEL", "TRADE", "FILL", "CANCEL", "NONE"]
    assert events[1].side == "BID" and events[1].price_tq == 22010 and events[1].quantity == 10
    assert events[2].side == "ASK" and events[2].price_tq == 22011
    assert events[3].cancel_qty == 3 and events[3].quantity == 0
    assert events[4].fill_qty == 2 and events[4].side == "ASK"
    assert events[5].fill_qty == 2 and events[5].side == "BID"
    assert events[0].price_tq == 0
    assert all(e.instrument_id == ESU4_ID for e in events)
    result = validate_touch_totals(events)
    assert result["mismatches"] == 0
    assert result["events_replayed"] == len(events)


_DBN_BASE_TS = 1719964800000000000


def _integration_specs():
    return [
        (1000, "R", "N", UNDEF_PRICE, 0, 0, 160),
        (2000, "A", "B", BID_RAW, 10, 5001, 0),
        (3000, "A", "A", ASK_RAW, 6, 5002, 128),
        (4000, "C", "B", BID_RAW, 3, 5001, 0),
        (5000, "M", "B", BID_RAW, 5, 5001, 128),
        (6000, "T", "A", ASK_RAW, 2, 5003, 0),
        (7000, "F", "B", BID_RAW, 2, 5001, 128),
    ]


def _encode_dbn_bytes(specs):
    from databento_dbn import Action, MBOMsg, Metadata, Schema, SType, Side

    actions = {
        "A": Action.ADD,
        "M": Action.MODIFY,
        "C": Action.CANCEL,
        "R": Action.CLEAR,
        "T": Action.TRADE,
        "F": Action.FILL,
        "N": Action.NONE,
    }
    sides = {"B": Side.BID, "A": Side.ASK, "N": Side.NONE}
    interval = SimpleNamespace(
        start_date=date(2024, 7, 3),
        end_date=date(2024, 7, 4),
        symbol=str(ESU4_ID),
    )
    mapping = SimpleNamespace(raw_symbol="ESU4", intervals=[interval])
    metadata = Metadata(
        dataset="GLBX.MDP3",
        start=_DBN_BASE_TS,
        stype_in=SType.PARENT,
        stype_out=SType.INSTRUMENT_ID,
        schema=Schema.MBO,
        symbols=["ESU4"],
        mappings=[mapping],
        end=_DBN_BASE_TS + 86_400_000_000_000,
    )
    chunks = [metadata.encode()]
    for ts_offset, action, side, price, size, order_id, flags in specs:
        ts = _DBN_BASE_TS + ts_offset
        msg = MBOMsg(
            publisher_id=1,
            instrument_id=ESU4_ID,
            ts_event=ts,
            order_id=order_id,
            price=price,
            size=size,
            action=actions[action],
            side=sides[side],
            ts_recv=ts,
            flags=flags,
        )
        chunks.append(bytes(msg))
    return b"".join(chunks)



_ESH5_BASE_TS = 1739746800000000000
_ESH5_ID = 777001
_ESM5_ID = 777002
_ESZ4_ID = 777003
_ESH5_SPREAD_ID = 777004


def _encode_esh5_dbn_bytes(specs):
    from databento_dbn import Action, MBOMsg, Metadata, Schema, SType, Side

    actions = {
        "A": Action.ADD,
        "M": Action.MODIFY,
        "C": Action.CANCEL,
        "R": Action.CLEAR,
        "T": Action.TRADE,
        "F": Action.FILL,
        "N": Action.NONE,
    }
    sides = {"B": Side.BID, "A": Side.ASK, "N": Side.NONE}

    def mapping(raw_symbol, instrument_id):
        interval = SimpleNamespace(
            start_date=date(2025, 2, 16),
            end_date=date(2025, 2, 17),
            symbol=str(instrument_id),
        )
        return SimpleNamespace(raw_symbol=raw_symbol, intervals=[interval])

    metadata = Metadata(
        dataset="GLBX.MDP3",
        start=_ESH5_BASE_TS,
        stype_in=SType.PARENT,
        stype_out=SType.INSTRUMENT_ID,
        schema=Schema.MBO,
        symbols=["ES.FUT"],
        mappings=[
            mapping("ESH5", _ESH5_ID),
            mapping("ESM5", _ESM5_ID),
            mapping("ESZ4", _ESZ4_ID),
            mapping("ESH5-ESM5", _ESH5_SPREAD_ID),
        ],
        end=_ESH5_BASE_TS + 86_400_000_000_000,
    )
    chunks = [metadata.encode()]
    for ts_offset, action, side, price, size, order_id, flags, instrument_id in specs:
        ts = _ESH5_BASE_TS + ts_offset
        msg = MBOMsg(
            publisher_id=1,
            instrument_id=instrument_id,
            ts_event=ts,
            order_id=order_id,
            price=price,
            size=size,
            action=actions[action],
            side=sides[side],
            ts_recv=ts,
            flags=flags,
        )
        chunks.append(bytes(msg))
    return b"".join(chunks)


def test_real_dbn_roundtrip_esh5_target_excludes_other_expiries_and_spread(tmp_path):
    specs = [
        (1000, "A", "B", BID_RAW, 10, 6001, 0, _ESH5_ID),
        (2000, "A", "A", ASK_RAW, 6, 6002, 128, _ESH5_ID),
        (3000, "A", "B", BID_RAW, 99, 6003, 0, _ESM5_ID),
        (4000, "A", "B", BID_RAW, 88, 6004, 0, _ESH5_SPREAD_ID),
        (5000, "A", "A", ASK_RAW, 77, 6005, 0, _ESZ4_ID),
        (6000, "C", "B", BID_RAW, 4, 6001, 128, _ESH5_ID),
    ]
    dbn_path = tmp_path / "glbx-mdp3-20250216.mbo.dbn"
    dbn_path.write_bytes(_encode_esh5_dbn_bytes(specs))
    out_path = tmp_path / "esh5-converted.parquet"
    report = convert_dbn_file(str(dbn_path), str(out_path), target_symbol="ESH5", chunk_rows=2)
    assert report["target_symbol"] == "ESH5"
    assert report["target_expiry_year"] == 2025
    assert report["target_expiry_month"] == 3
    assert report["selected_instrument_ids"] == [_ESH5_ID]
    assert report["selected_records"] == 3
    assert report["output_rows"] == 3
    assert report["mapped_outright"] >= 3
    assert report["mapped_spreads"] == 1
    assert report["excluded_by_kind"] == {"outright": 2, "spread": 1}
    assert int(report["excluded_by_kind"]["spread"]) == 1

    instruments = {row["instrument_id"]: row for row in report["instruments"]}
    assert instruments[_ESH5_ID]["symbol"] == "ESH5"
    assert instruments[_ESH5_ID]["selected"] is True
    assert instruments[_ESM5_ID]["selected"] is False
    assert instruments[_ESH5_SPREAD_ID]["kind"] == "spread"

    events = list(stream_day_mbo(str(out_path), symbol="ESH5"))
    assert [e.action for e in events] == ["ADD", "ADD", "CANCEL"]
    assert all(e.instrument_id == _ESH5_ID for e in events)
    assert events[0].price_tq == 22010
    assert events[2].cancel_qty == 4
    assert validate_touch_totals(events)["mismatches"] == 0

    with pytest.raises(ValueError, match="No instrument_id"):
        select_instrument_ids({row["instrument_id"]: row["symbol"] for row in report["instruments"]}, "ESU4")


def test_validate_touch_totals_counts_crossed_only_at_boundaries():
    stream = [
        event(1000, "CLEAR_BOOK", "NONE", 0, 0, "0", flags=0),
        event(1001, "ADD", "BID", 22010, 1, "b1", flags=128),
        event(1002, "ADD", "ASK", 22009, 1, "a1", flags=128),
    ]
    result = validate_touch_totals(stream)
    assert result["boundaries_checked"] == 2
    assert result["crossed_boundaries"] == 1
    assert result["mismatches"] == 0


def test_real_dbn_roundtrip_chunked_convert_and_book(tmp_path):
    dbn_path = tmp_path / "integration.dbn"
    dbn_path.write_bytes(_encode_dbn_bytes(_integration_specs()))
    out_path = tmp_path / "converted.parquet"
    report = convert_dbn_file(str(dbn_path), str(out_path), target_symbol="ESU4", chunk_rows=2)
    assert report["chunk_rows"] == 2
    assert report["selected_records"] == 7
    assert report["output_rows"] == 7
    assert not Path(str(out_path) + ".parts").exists()

    events = list(stream_day_mbo(str(out_path), symbol="ESU4"))
    assert [e.action for e in events] == [
        "CLEAR_BOOK", "ADD", "ADD", "CANCEL", "MODIFY", "TRADE", "FILL",
    ]
    assert [e.flags for e in events] == [160, 0, 128, 0, 128, 0, 128]
    assert all(e.instrument_id == ESU4_ID for e in events)
    assert events[3].cancel_qty == 3
    assert events[4].quantity == 5
    assert events[5].side == "ASK" and events[5].fill_qty == 2
    assert events[6].side == "BID" and events[6].fill_qty == 2

    book = Book()
    bid_label = None
    ask_label = None
    for idx, ev in enumerate(events):
        if bid_label is not None:
            bid_label.on_event(ev, book)
        if ask_label is not None:
            ask_label.on_event(ev, book)
        book.apply(ev)
        if idx == 2:
            bid_label = spawn_label(book, ev.timestamp_ns, side="BID")
            ask_label = spawn_label(book, ev.timestamp_ns, side="ASK")
            assert bid_label is not None and ask_label is not None
            assert bid_label.ahead_orders == {"5001": 10}
            assert ask_label.ahead_orders == {"5002": 6}
        elif idx == 3:
            assert book.orders_by_id["5001"].quantity == 7
            assert bid_label.remaining_ahead == 7
        elif idx == 4:
            assert book.orders_by_id["5001"].quantity == 5
            assert bid_label.remaining_ahead == 5
        elif idx == 5:
            assert bid_label.remaining_ahead == 5
            assert ask_label.remaining_ahead == 6
    assert bid_label.remaining_ahead == 3
    assert ask_label.remaining_ahead == 6
    assert bid_label.fill_time_ns == -1
    assert ask_label.fill_time_ns == -1
    assert book.orders_by_id["5001"].quantity == 5
    assert book.orders_by_id["5002"].quantity == 6


def test_truncated_dbn_raises_preserves_output_and_cleans_staging(tmp_path):
    valid = _encode_dbn_bytes(_integration_specs())
    dbn_path = tmp_path / "truncated.dbn"
    dbn_path.write_bytes(valid[:-10])
    out_path = tmp_path / "out.parquet"
    sentinel = b"previous good output"
    out_path.write_bytes(sentinel)
    with pytest.raises(ValueError, match="incomplete record"):
        convert_dbn_file(str(dbn_path), str(out_path), target_symbol="ESU4", chunk_rows=2)
    assert out_path.read_bytes() == sentinel
    assert not Path(str(out_path) + ".parts").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["out.parquet", "truncated.dbn"]

    fresh_path = tmp_path / "fresh.parquet"
    with pytest.raises(ValueError, match="incomplete record"):
        convert_dbn_file(str(dbn_path), str(fresh_path), target_symbol="ESU4", chunk_rows=2)
    assert not fresh_path.exists()
    assert not Path(str(fresh_path) + ".parts").exists()


def test_truncated_zstd_frame_preserves_output_and_publishes_nothing(tmp_path):
    import zstandard as zstd

    specs = [(i, "A", "B", BID_RAW, 1, i, 128) for i in range(1, 14344)]
    raw = _encode_dbn_bytes(specs)
    split = len(_encode_dbn_bytes(specs[:14038]))
    compressor = zstd.ZstdCompressor().compressobj()
    prefix = compressor.compress(raw[:split]) + compressor.flush(zstd.COMPRESSOBJ_FLUSH_BLOCK)
    complete = prefix + compressor.compress(raw[split:]) + compressor.flush()

    dbn_path = tmp_path / "input.dbn.zst"
    out_path = tmp_path / "out.parquet"
    dbn_path.write_bytes(complete)
    assert convert_dbn_file(dbn_path, out_path, chunk_rows=2048)["output_rows"] == 14343
    previous = out_path.read_bytes()

    # The prefix stops at a block boundary, without the frame end.
    dbn_path.write_bytes(prefix)
    fresh_path = tmp_path / "fresh.parquet"
    for target in (out_path, fresh_path):
        with pytest.raises(ValueError, match="Incomplete zstd frame"):
            convert_dbn_file(dbn_path, target, chunk_rows=2048)
        assert out_path.read_bytes() == previous
        assert sorted(p.name for p in tmp_path.iterdir()) == ["input.dbn.zst", "out.parquet"]


def test_failed_publish_preserves_output_and_cleans_staging(tmp_path, monkeypatch):
    dbn_path = tmp_path / "valid.dbn"
    dbn_path.write_bytes(_encode_dbn_bytes(_integration_specs()))
    out_path = tmp_path / "out.parquet"
    sentinel = b"previous good output"
    out_path.write_bytes(sentinel)

    def _boom(self, *args, **kwargs):
        raise RuntimeError("sink boom")

    monkeypatch.setattr(pl.LazyFrame, "sink_parquet", _boom)
    with pytest.raises(RuntimeError, match="sink boom"):
        convert_dbn_file(str(dbn_path), str(out_path), target_symbol="ESU4", chunk_rows=2)
    assert out_path.read_bytes() == sentinel
    assert not Path(str(out_path) + ".parts").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["out.parquet", "valid.dbn"]


_GATE_MODULE = None


def _load_gate_module():
    global _GATE_MODULE
    if _GATE_MODULE is None:
        path = Path(__file__).resolve().parent.parent / "results" / "run_dbn_gate.py"
        spec = importlib.util.spec_from_file_location("run_dbn_gate", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _GATE_MODULE = module
    return _GATE_MODULE


def _gate_payload(scope, mismatches=0):
    gate = _load_gate_module()
    return {
        "gate_file": "day.mbo.dbn.zst",
        "validation_scope": scope,
        "library": gate.library_versions(),
        "conversion": {
            "dataset": "GLBX.MDP3",
            "schema": "mbo",
            "stype_in": "parent",
            "stype_out": "instrument_id",
            "dbn_version": 3,
            "metadata_start_ns": 0,
            "metadata_end_ns": 0,
            "chunk_rows": 2,
            "target_symbol": "ESU4",
            "target_expiry_year": 2024,
            "target_expiry_month": 9,
            "selected_instrument_ids": [ESU4_ID],
            "mapped_instruments": 1,
            "mapped_outright": 1,
            "mapped_spreads": 0,
            "instruments": [],
            "total_records": 0,
            "mbo_records": 0,
            "non_mbo_records": 0,
            "non_mbo_by_type": {},
            "selected_records": 0,
            "excluded_by_kind": {},
            "action_counts_selected": {},
            "side_counts_selected": {},
            "snapshot_flagged_selected_records": 0,
            "output_path": "out.parquet",
            "timings_seconds": {"decode_and_convert": 0.0, "write_output": 0.0},
        },
        "validation": {
            "mismatches": mismatches,
            "events_replayed": 0,
            "boundaries_checked": 0,
            "qty_abs_diff_total": 0,
            "crossed_boundaries": 0,
            "instrument_id": ESU4_ID,
            "none_instrument_events": 0,
            "final_touch": {"BID": None, "ASK": None},
            "examples": [],
        },
        "timings_seconds": {"validation_replay": 0.0, "total": 0.0},
        "peak_rss_mb_after_convert": 0.0,
        "peak_rss_mb": 0.0,
    }


def test_gate_report_paths_bounded_do_not_overwrite_full_day():
    gate = _load_gate_module()
    full_json, full_md = gate.report_paths(bounded=False)
    bounded_json, bounded_md = gate.report_paths(bounded=True)
    assert full_json == Path("results/dbn-gate-instrument-counts.json")
    assert full_md == Path("results/dbn-gate-report.md")
    assert bounded_json == Path("results/dbn-gate-instrument-counts-bounded.json")
    assert bounded_md == Path("results/dbn-gate-report-bounded.md")


def test_gate_verdict_states_scope_and_library_versions(tmp_path):
    gate = _load_gate_module()
    bounded_path = tmp_path / "bounded.md"
    gate.write_report(bounded_path, _gate_payload("bounded_prefix"))
    bounded_text = bounded_path.read_text()
    verdict_lines = [line for line in bounded_text.splitlines() if line.startswith("Verdict:")]
    assert verdict_lines
    assert "bounded" in verdict_lines[0].lower()
    assert "not the full-day gate" in verdict_lines[0]

    full_path = tmp_path / "full.md"
    gate.write_report(full_path, _gate_payload("full_day"))
    full_text = full_path.read_text()
    full_verdict = [line for line in full_text.splitlines() if line.startswith("Verdict:")][0]
    assert "full-day gate" in full_verdict

    libs = gate.library_versions()
    assert libs["databento"] == importlib.metadata.version("databento")
    assert libs["databento-dbn"] == importlib.metadata.version("databento-dbn")
    assert libs["databento-dbn"] != "unknown"
    assert libs["python"] == sys.version.split()[0]
    assert libs["databento-dbn"] in full_text
    assert "Pinned gate environment" in full_text


# --- Bear-leg verify runner (results/run_bear_verify.py) ---
# These tests load the runner deliverable by path and fail loudly (never skip)
# when it is absent, so a clean checkout without the deliverables cannot pass.

_BEAR_VERIFY_PATH = Path(__file__).resolve().parent.parent / "results" / "run_bear_verify.py"


def _load_bear_verify_module():
    assert _BEAR_VERIFY_PATH.is_file(), "bear verify runner missing: " + str(_BEAR_VERIFY_PATH)
    spec = importlib.util.spec_from_file_location("run_bear_verify_under_test", _BEAR_VERIFY_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_bear_bundle(bundle_dir, *, skip_date=None, overrides=None):
    from datetime import timedelta

    import zstandard as zstd
    from databento_dbn import Action, MBOMsg, Metadata, Schema, SType, Side

    runner = _load_bear_verify_module()
    bundle_dir.mkdir(parents=True, exist_ok=True)
    for file_date in runner.expected_file_dates():
        if file_date == skip_date:
            continue
        clip_start, clip_end = runner.clipped_bounds_ns(file_date)
        fields = (overrides or {}).get(file_date, {})
        pairs = fields.get("mappings", [("ESH5", _ESH5_ID), ("ESM5", _ESM5_ID)])

        def mapping(raw_symbol, instrument_id):
            interval = SimpleNamespace(
                start_date=file_date,
                end_date=file_date + timedelta(days=1),
                symbol=str(instrument_id),
            )
            return SimpleNamespace(raw_symbol=raw_symbol, intervals=[interval])

        metadata = Metadata(
            dataset="GLBX.MDP3",
            start=fields.get("start", clip_start),
            stype_in=fields.get("stype_in", SType.PARENT),
            stype_out=fields.get("stype_out", SType.INSTRUMENT_ID),
            schema=Schema.MBO,
            symbols=fields.get("symbols", ["ES.FUT"]),
            mappings=[mapping(*pair) for pair in pairs],
            end=fields.get("end", clip_end),
        )
        ts = clip_start + 1000
        msg = MBOMsg(
            publisher_id=1,
            instrument_id=_ESH5_ID,
            ts_event=ts,
            order_id=1,
            price=BID_RAW,
            size=1,
            action=Action.ADD,
            side=Side.BID,
            ts_recv=ts,
            flags=0,
        )
        raw = metadata.encode() + bytes(msg)
        compressed = zstd.ZstdCompressor(level=3).compress(raw)
        (bundle_dir / ("glbx-mdp3-%s.mbo.dbn.zst" % file_date.strftime("%Y%m%d"))).write_bytes(compressed)
    return bundle_dir


def _run_bear_verify(bundle_dir, output_path):
    runner = _load_bear_verify_module()
    return runner.main([str(bundle_dir), "--output", str(output_path)])


def test_bear_verify_passes_correct_synthetic_bundle(tmp_path):
    bundle = _write_bear_bundle(tmp_path / "bundle")
    out = tmp_path / "summary.json"
    assert _run_bear_verify(bundle, out) == 0
    summary = json.loads(out.read_text())
    assert summary["verdict"] == "PASS"
    assert summary["expected_file_count"] == 22
    assert summary["expected_trading_day_count"] == 18
    assert summary["plan_quoted_records"] == 390656429
    assert summary["delivered_records_counted"] is None


def test_bear_verify_fails_raw_symbol_order_first_file(tmp_path):
    from databento_dbn import SType

    bundle = _write_bear_bundle(
        tmp_path / "bundle",
        overrides={date(2025, 2, 16): {"symbols": ["ESH5"], "stype_in": SType.RAW_SYMBOL}},
    )
    out = tmp_path / "summary.json"
    assert _run_bear_verify(bundle, out) == 1
    summary = json.loads(out.read_text())
    assert summary["verdict"] == "FAIL"
    errors = "\n".join(summary["errors"])
    assert "glbx-mdp3-20250216.mbo.dbn.zst" in errors
    assert "symbols" in errors
    assert "stype_in" in errors


def test_bear_verify_missing_or_empty_dir_exit_2(tmp_path):
    out = tmp_path / "summary.json"
    assert _run_bear_verify(tmp_path / "does-not-exist", out) == 2
    empty = tmp_path / "empty"
    empty.mkdir()
    assert _run_bear_verify(empty, out) == 2


def test_bear_verify_missing_one_file_exit_1(tmp_path):
    bundle = _write_bear_bundle(tmp_path / "bundle", skip_date=date(2025, 3, 7))
    out = tmp_path / "summary.json"
    assert _run_bear_verify(bundle, out) == 1
    summary = json.loads(out.read_text())
    assert summary["missing_dates"] == ["2025-03-07"]


def test_bear_verify_sessions_use_modeled_closes_with_friday_exception():
    runner = _load_bear_verify_module()
    sessions = {s["trading_day"]: s for s in runner.trading_sessions()}
    assert all(s["close_is_modeled"] is True for s in sessions.values())
    assert all("Modeled close" in s["close_label"] for s in sessions.values())
    for friday in ("2025-02-21", "2025-02-28", "2025-03-07"):
        assert sessions[friday]["close_ct_time_modeled"] == "16:45"
        assert sessions[friday]["is_friday_exception_close"] is True
        assert sessions[friday]["close_utc"].endswith("T22:45:00Z")
    assert sessions["2025-03-12"]["close_ct_time_modeled"] == "16:00"
    holiday = sessions["2025-02-17"]
    assert holiday["is_holiday_session"] is True
    assert holiday["close_verification"] == "unverified_modeled"
    assert "unverified" in holiday["close_label"]


@pytest.mark.parametrize(
    ("file_date", "start_offset", "end_offset", "verdict", "fields"),
    [
        (date(2025, 3, 7), 20 * 3600 * 10**9, -3 * 3600 * 10**9, "UNVERIFIED", ("start", "end")),
        (date(2025, 2, 16), 10**9, 0, "FAIL", ("start",)),
        (date(2025, 3, 12), 0, -1, "FAIL", ("end",)),
        (date(2025, 3, 7), -1, 0, "FAIL", ("start",)),
        (date(2025, 3, 7), 0, None, "FAIL", ("end",)),
    ],
    ids=["inward-middle", "late-first", "early-last", "outside-middle", "missing-end"],
)
def test_bear_verify_rejects_nonmatching_split_bounds(
    tmp_path, file_date, start_offset, end_offset, verdict, fields
):
    start, end = _load_bear_verify_module().clipped_bounds_ns(file_date)
    bundle = _write_bear_bundle(
        tmp_path / "bundle",
        overrides={file_date: {"start": start + start_offset, "end": None if end_offset is None else end + end_offset}},
    )
    out = tmp_path / "summary.json"
    assert _run_bear_verify(bundle, out) == 1
    summary = json.loads(out.read_text())
    assert summary["verdict"] == verdict
    diagnostics = "\n".join(summary["errors"] + summary.get("coverage_warnings", []))
    assert f"glbx-mdp3-{file_date:%Y%m%d}.mbo.dbn.zst" in diagnostics
    for field in fields:
        assert f"metadata_{field}_ns" in diagnostics


def test_bear_verify_rejects_missing_esh5_and_removed_target_override(tmp_path):
    runner = _load_bear_verify_module()
    bundle = _write_bear_bundle(
        tmp_path / "bundle",
        overrides={day: {"mappings": [("ESM5", _ESM5_ID)]} for day in runner.expected_file_dates()},
    )
    out = tmp_path / "summary.json"
    assert _run_bear_verify(bundle, out) == 1
    summary = json.loads(out.read_text())
    assert summary["verdict"] == "FAIL"
    assert "target symbol ESH5 is absent" in summary["errors"][0]

    result = subprocess.run(
        [sys.executable, str(_BEAR_VERIFY_PATH), str(bundle), "--target", "ESM5"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert "unrecognized arguments: --target ESM5" in result.stderr
    assert "PASS" not in result.stdout
    assert not (bundle / "bear-verify-summary.json").exists()


def test_bear_verify_checks_stype_out_before_interpreting_mappings(tmp_path):
    from databento_dbn import SType

    bundle = _write_bear_bundle(
        tmp_path / "bundle",
        overrides={date(2025, 2, 16): {"stype_out": SType.RAW_SYMBOL, "mappings": [("ESH5", "ESH5")]}},
    )
    out = tmp_path / "summary.json"
    assert _run_bear_verify(bundle, out) == 1
    summary = json.loads(out.read_text())
    assert summary["verdict"] == "FAIL"
    assert "glbx-mdp3-20250216.mbo.dbn.zst: stype_out is raw_symbol" in summary["errors"][0]
