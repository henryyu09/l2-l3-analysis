"""DBN ingestion for GLBX.MDP3 MBO day files.

This module is new instead of a pipeline loader hook because
``qsim.pipeline._normalize_mbo`` only loads CSV and parquet inputs.
DBN decoding needs the databento decoder and the symbology mappings in
the file metadata before any row normalization can run.
Keeping that work here leaves the pipeline normalization rules unchanged.
This module writes a normalized parquet with the columns the pipeline
expects (ts_event, action, side, price_tq, size, order_id, flags,
instrument_id).
``stream_day_mbo`` then applies the existing rules to that file.
Those rules map cancel size to cancel_qty and TRADE/FILL size to
fill_qty.
Instrument selection happens here, before the book stage.
The ES.FUT parent file mixes outright futures and calendar spreads.
Only the outright target instrument passes this gate.
Memory discipline: the decoder streams one record at a time.
Selected rows collect in bounded chunks and flush to parquet parts.
No whole-day frame is built in memory.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import time as time_module
import warnings
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time, timezone
from pathlib import Path
from typing import Callable, Iterable, Iterator, Mapping, Optional

import polars as pl

UNDEF_PRICE = 9223372036854775807
UNDEF_ORDER_SIZE = 4294967295
NS_PER_TQ = 250_000_000

OUTRIGHT_FUTURE_RE = re.compile(r"^[A-Z]{2,4}[HMUZ]\d$")
MONTH_CODES = {"H": 3, "M": 6, "U": 9, "Z": 12}

ACTION_CODES = {
    "ADD": "A",
    "MODIFY": "M",
    "CANCEL": "C",
    "CLEAR": "R",
    "CLEAR_BOOK": "R",
    "TRADE": "T",
    "FILL": "F",
    "NONE": "N",
}
SIDE_CODES = {"BID": "B", "ASK": "A", "NONE": "N"}

PARQUET_SCHEMA = {
    "ts_event": pl.Int64,
    "action": pl.Utf8,
    "side": pl.Utf8,
    "price_tq": pl.Int64,
    "size": pl.Int64,
    "order_id": pl.Utf8,
    "flags": pl.Int64,
    "instrument_id": pl.Int64,
}


def classify_symbol(symbol: str) -> str:
    if "-" in symbol:
        return "spread"
    if OUTRIGHT_FUTURE_RE.match(symbol):
        return "outright"
    return "other"


def contract_expiry(symbol: str) -> tuple[int, int]:
    match = re.match(r"^[A-Z]{2,4}([HMUZ])(\d)$", symbol)
    if match is None:
        raise ValueError(f"Not an outright future symbol: {symbol!r}")
    month = MONTH_CODES[match.group(1)]
    year = 2020 + int(match.group(2))
    return year, month


def _coerce_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def instrument_map_from_metadata(mappings, on_date=None) -> dict[int, str]:
    result: dict[int, str] = {}
    for symbol, intervals in (mappings or {}).items():
        if isinstance(intervals, (int, str)):
            instrument_id = int(intervals)
            prior = result.setdefault(instrument_id, symbol)
            if prior != symbol:
                raise ValueError(
                    f"Instrument {instrument_id} maps to both "
                    f"{prior!r} and {symbol!r}"
                )
            continue
        for interval in intervals or []:
            if on_date is not None:
                start = _coerce_date(interval["start_date"])
                end = _coerce_date(interval["end_date"])
                if not (start <= on_date < end):
                    continue
            instrument_id = int(interval["symbol"])
            prior = result.setdefault(instrument_id, symbol)
            if prior != symbol:
                raise ValueError(
                    f"Instrument {instrument_id} maps to both "
                    f"{prior!r} and {symbol!r}"
                )
    return result


def select_instrument_ids(instrument_map, target_symbol: str) -> set[int]:
    kind = classify_symbol(target_symbol)
    if kind != "outright":
        raise ValueError(
            f"Target symbol {target_symbol!r} is {kind}, not outright. "
            "This gate selects outright futures only."
        )
    selected = {
        instrument_id
        for instrument_id, symbol in instrument_map.items()
        if symbol == target_symbol
    }
    if not selected:
        raise ValueError(
            f"No instrument_id maps to target symbol {target_symbol!r} "
            f"in {sorted(instrument_map.values())!r}"
        )
    return selected


def price_raw_to_tq(raw_price: int) -> int:
    raw = int(raw_price)
    if raw == UNDEF_PRICE:
        return 0
    sign = -1 if raw < 0 else 1
    quotient, remainder = divmod(abs(raw), NS_PER_TQ)
    if remainder * 2 >= NS_PER_TQ:
        quotient += 1
    return sign * quotient


def _char_code(value, names, what: str) -> str:
    code_source = getattr(value, "value", value)
    text = str(code_source)
    if len(text) == 1:
        return text
    upper = text.rsplit(".", 1)[-1].upper()
    if upper in names:
        return names[upper]
    raise ValueError(f"Unknown {what} code from DBN record: {value!r}")


def normalize_record(ts_event, action, side, price, size, order_id, instrument_id, flags) -> dict:
    size_int = int(size)
    if size_int == UNDEF_ORDER_SIZE:
        size_int = 0
    if instrument_id is None:
        instrument_id_int = None
    else:
        instrument_id_int = int(instrument_id)
        if not (-(2**63) <= instrument_id_int <= 2**63 - 1):
            raise ValueError(f"instrument_id {instrument_id_int} does not fit in Int64")
    order_id_str = order_id if isinstance(order_id, str) else str(int(order_id))
    return {
        "ts_event": int(ts_event),
        "action": _char_code(action, ACTION_CODES, "action"),
        "side": _char_code(side, SIDE_CODES, "side"),
        "price_tq": price_raw_to_tq(price),
        "size": size_int,
        "order_id": order_id_str,
        "flags": int(flags),
        "instrument_id": instrument_id_int,
    }


def _record_fields(rec):
    type_name = type(rec).__name__
    if isinstance(rec, Mapping):
        type_name = str(rec.get("_type", "MBOMsg"))
        return type_name, rec
    if not type_name.startswith("MBOMsg"):
        return type_name, {}
    fields = {
        "ts_event": rec.ts_event,
        "action": rec.action,
        "side": rec.side,
        "price": rec.price,
        "size": rec.size,
        "order_id": rec.order_id,
        "instrument_id": rec.instrument_id,
        "flags": int(rec.flags),
    }
    return type_name, fields


@dataclass
class IngestStats:
    total_records: int = 0
    mbo_records: int = 0
    selected_records: int = 0
    non_mbo_by_type: Counter = field(default_factory=Counter)
    instrument_counts: Counter = field(default_factory=Counter)
    selected_instrument_ids: set = field(default_factory=set)
    action_counts_selected: Counter = field(default_factory=Counter)
    side_counts_selected: Counter = field(default_factory=Counter)
    excluded_by_kind: Counter = field(default_factory=Counter)
    snapshot_flags_selected: int = 0
    definitions: dict = field(default_factory=dict)

    def to_dict(self, instrument_map) -> dict:
        instruments = []
        for instrument_id, count in self.instrument_counts.most_common():
            symbol = instrument_map.get(int(instrument_id))
            instruments.append({
                "instrument_id": int(instrument_id),
                "symbol": symbol,
                "kind": classify_symbol(symbol) if symbol else "unknown",
                "records": int(count),
                "selected": int(instrument_id) in self.selected_instrument_ids,
            })
        return {
            "total_records": self.total_records,
            "mbo_records": self.mbo_records,
            "selected_records": self.selected_records,
            "non_mbo_records": sum(self.non_mbo_by_type.values()),
            "non_mbo_by_type": dict(self.non_mbo_by_type),
            "excluded_by_kind": dict(self.excluded_by_kind),
            "action_counts_selected": dict(self.action_counts_selected),
            "side_counts_selected": dict(self.side_counts_selected),
            "snapshot_flagged_selected_records": self.snapshot_flags_selected,
            "instruments": instruments,
            "definitions": self.definitions,
        }


def _definition_summary(rec) -> dict:
    summary = {}
    names = ("instrument_id", "symbol", "raw_symbol", "asset", "security_type", "instrument_class", "underlying", "exchange")
    source = rec if isinstance(rec, Mapping) else None
    for name in names:
        if source is not None:
            if name in source:
                summary[name] = str(source[name])
        elif hasattr(rec, name):
            summary[name] = str(getattr(rec, name))
    return summary


def iter_selected_rows(records, instrument_map, selected_ids, stats=None, bounds=None):
    """The normalized rows of the selected instruments, optionally inside one window.

    bounds is a (start_ns, end_ns) half open window in UTC nanoseconds. It bounds a
    bundle that holds more than one UTC day to the day that the caller converts, so
    a row outside the window never enters the output, the counters or the stats.
    """
    if stats is None:
        stats = IngestStats()
    for rec in records:
        stats.total_records += 1
        type_name, fields = _record_fields(rec)
        if not type_name.startswith("MBOMsg"):
            stats.non_mbo_by_type[type_name] += 1
            if type_name == "InstrumentDefMsg":
                summary = _definition_summary(rec)
                key = summary.get("instrument_id")
                if key is not None:
                    stats.definitions[key] = summary
            continue
        stats.mbo_records += 1
        raw_instrument = fields.get("instrument_id")
        instrument_id = None if raw_instrument is None else int(raw_instrument)
        if instrument_id is not None:
            stats.instrument_counts[instrument_id] += 1
        if instrument_id not in selected_ids:
            symbol = instrument_map.get(instrument_id) if instrument_id is not None else None
            kind = classify_symbol(symbol) if symbol else "unknown"
            stats.excluded_by_kind[kind] += 1
            continue
        row = normalize_record(
            ts_event=fields["ts_event"],
            action=fields["action"],
            side=fields["side"],
            price=fields["price"],
            size=fields["size"],
            order_id=fields["order_id"],
            instrument_id=instrument_id,
            flags=fields["flags"],
        )
        if bounds is not None and not bounds[0] <= row["ts_event"] < bounds[1]:
            continue
        stats.selected_records += 1
        stats.selected_instrument_ids.add(instrument_id)
        stats.action_counts_selected[row["action"]] += 1
        stats.side_counts_selected[row["side"]] += 1
        if row["flags"] & 32:
            stats.snapshot_flags_selected += 1
        yield row


class SingleInstrumentGuard:
    def __init__(self, allow_none: bool = True) -> None:
        self.allow_none = allow_none
        self.instrument_id = None
        self.none_count = 0
        self.event_count = 0

    def observe(self, event) -> None:
        self.event_count += 1
        instrument_id = getattr(event, "instrument_id", None)
        if instrument_id is None:
            self.none_count += 1
            if not self.allow_none:
                raise ValueError("Event with instrument_id None reached the book stage")
            return
        instrument_id = int(instrument_id)
        if self.instrument_id is None:
            self.instrument_id = instrument_id
        elif instrument_id != self.instrument_id:
            raise ValueError(
                "Two instruments in one book stream: "
                f"{self.instrument_id} and {instrument_id} at event "
                f"{self.event_count} (ts {getattr(event, 'timestamp_ns', None)})"
            )


def assert_single_instrument(events, allow_none: bool = True):
    guard = SingleInstrumentGuard(allow_none=allow_none)
    for event in events:
        guard.observe(event)
    return guard.instrument_id, guard.none_count


class _LevelTotalsTracker:
    def __init__(self) -> None:
        self.orders: dict = {}
        self.levels: dict = {}

    def _add(self, side, price_tq, qty) -> None:
        level = self.levels.setdefault((side, price_tq), [0, 0])
        level[0] += qty
        level[1] += 1

    def _subtract(self, side, price_tq, qty) -> None:
        level = self.levels.get((side, price_tq))
        if level is None:
            return
        level[0] -= qty
        level[1] -= 1
        if level[1] <= 0 and level[0] <= 0:
            del self.levels[(side, price_tq)]

    def _remove(self, order_id) -> None:
        prior = self.orders.pop(order_id, None)
        if prior is not None:
            self._subtract(prior[0], prior[1], prior[2])

    def apply(self, event) -> None:
        if event.action == "ADD":
            self._remove(event.order_id)
            self.orders[event.order_id] = [event.side, event.price_tq, event.quantity]
            self._add(event.side, event.price_tq, event.quantity)
        elif event.action == "CANCEL":
            prior = self.orders.get(event.order_id)
            if prior is None:
                return
            if event.cancel_qty > 0:
                if event.cancel_qty >= prior[2]:
                    self._remove(event.order_id)
                else:
                    level = self.levels[(prior[0], prior[1])]
                    level[0] -= event.cancel_qty
                    prior[2] -= event.cancel_qty
            else:
                self._remove(event.order_id)
        elif event.action == "MODIFY":
            prior = self.orders.get(event.order_id)
            if prior is None:
                return
            side = prior[0]
            self._remove(event.order_id)
            self.orders[event.order_id] = [side, event.price_tq, event.quantity]
            self._add(side, event.price_tq, event.quantity)
        elif event.action == "CLEAR_BOOK":
            self.orders.clear()
            self.levels.clear()

    def touch(self, side):
        prices = [price for (level_side, price) in self.levels if level_side == side]
        if not prices:
            return None
        best_price = max(prices) if side == "BID" else min(prices)
        qty, count = self.levels[(side, best_price)]
        return best_price, qty, count


def _book_touch(book, side):
    snap = book.snapshot(levels=1, timestamp_ns=0)
    prefix = "bid" if side == "BID" else "ask"
    price = snap[f"{prefix}_px_00"]
    if price is None:
        return None
    return price, snap[f"{prefix}_sz_00"], snap[f"{prefix}_ct_00"]


def validate_touch_totals(events, book_factory=None) -> dict:
    if book_factory is None:
        from qsim.l3_recon import Book
        book_factory = Book
    book = book_factory()
    tracker = _LevelTotalsTracker()
    guard = SingleInstrumentGuard()
    boundaries = 0
    mismatches = 0
    crossed = 0
    qty_abs_diff_total = 0
    examples = []
    action_counts = Counter()
    side_counts = Counter()
    event_count = 0

    def check(ts, where, count_crossed):
        nonlocal mismatches, crossed, qty_abs_diff_total
        book_bid = _book_touch(book, "BID")
        book_ask = _book_touch(book, "ASK")
        for side, book_side, tracker_side in (
            ("BID", book_bid, tracker.touch("BID")),
            ("ASK", book_ask, tracker.touch("ASK")),
        ):
            if book_side != tracker_side:
                mismatches += 1
                book_qty = book_side[1] if book_side is not None else 0
                tracker_qty = tracker_side[1] if tracker_side is not None else 0
                qty_abs_diff_total += abs(int(book_qty) - int(tracker_qty))
                if len(examples) < 5:
                    examples.append({
                        "where": where,
                        "timestamp_ns": int(ts),
                        "side": side,
                        "book": book_side,
                        "tracker": tracker_side,
                    })
        if (
            count_crossed
            and book_bid is not None
            and book_ask is not None
            and book_bid[0] >= book_ask[0]
        ):
            crossed += 1

    for event in events:
        event_count += 1
        guard.observe(event)
        action_counts[event.action] += 1
        side_counts[event.side] += 1
        book.apply(event)
        tracker.apply(event)
        if event.flags & 128:
            boundaries += 1
            check(event.timestamp_ns, "F_LAST", True)
    check(0, "final", False)
    final_touch = {"BID": _book_touch(book, "BID"), "ASK": _book_touch(book, "ASK")}
    return {
        "events_replayed": event_count,
        "instrument_id": guard.instrument_id,
        "none_instrument_events": guard.none_count,
        "boundaries_checked": boundaries,
        "mismatches": mismatches,
        "qty_abs_diff_total": qty_abs_diff_total,
        "crossed_boundaries": crossed,
        "examples": examples,
        "action_counts": dict(action_counts),
        "side_counts": dict(side_counts),
        "final_orders": len(book.orders_by_id) if hasattr(book, "orders_by_id") else None,
        "final_touch": final_touch,
    }


def _flush_chunk(rows, part_path) -> None:
    frame = pl.DataFrame(rows, schema=PARQUET_SCHEMA)
    frame.write_parquet(part_path)


def _require_complete_zstd_frames(path: Path) -> None:
    """Accept concatenated frames, but reject incomplete frames or trailing garbage."""
    import zstandard as zstd

    decompressor = zstd.ZstdDecompressor()
    frame = decompressor.decompressobj()
    try:
        with path.open("rb") as source:
            # Small compressed reads bound each discarded decompression result.
            while chunk := source.read(1024):
                while chunk:
                    if frame.eof:
                        frame = decompressor.decompressobj()
                    frame.decompress(chunk)
                    chunk = frame.unused_data
    except zstd.ZstdError as exc:
        raise ValueError(f"Invalid zstd frame or trailing bytes in {path}: {exc}") from exc
    if not frame.eof:
        raise ValueError(f"Incomplete zstd frame at end of {path}")


def convert_dbn_file(path, out_path, target_symbol: str = "ESU4", chunk_rows: int = 500000,
                     progress: Optional[Callable[[str], None]] = None,
                     day: Optional[date] = None) -> dict:
    """Convert one MBO file to the normalized parquet of one day.

    day bounds the conversion to one UTC day of a bundle that holds several days.
    Every other day of the same bundle stays out of the output, so one converted
    file keeps the one UTC day per file that the export pipeline reads. A window
    that holds no selected record is refused instead of written as an empty day.

    progress receives a stage string at each cancel point of the decode and of
    the write, so a caller can stop the conversion. A stopped conversion raises
    out of this function and leaves no part file and no published file.
    """
    import databento
    from databento_dbn import Compression

    stage = progress or (lambda message: None)
    stage("Reading the DBN metadata")
    started = time_module.time()
    in_path = Path(path)
    out_file = Path(out_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    store = databento.DBNStore.from_file(str(in_path))
    metadata = store.metadata
    file_date = datetime.fromtimestamp(int(metadata.start) // 1_000_000_000, tz=timezone.utc).date()
    instrument_map = instrument_map_from_metadata(metadata.mappings, on_date=day or file_date)
    selected_ids = select_instrument_ids(instrument_map, target_symbol)
    if len(selected_ids) != 1:
        raise ValueError(
            f"Target {target_symbol!r} resolved to {sorted(selected_ids)!r}. "
            "This gate requires exactly one instrument."
        )
    bounds = None
    if day is not None:
        opened = int(datetime.combine(day, time.min, tzinfo=timezone.utc).timestamp()) * 1_000_000_000
        bounds = opened, opened + 86400 * 1_000_000_000
    stats = IngestStats()
    parts_dir = Path(str(out_file) + ".parts")
    publish_path = None
    decode_seconds = 0.0
    write_seconds = 0.0
    try:
        if parts_dir.exists():
            shutil.rmtree(parts_dir)
        parts_dir.mkdir(parents=True)
        chunk = []
        part_index = 0
        part_paths = []

        def flush():
            nonlocal chunk, part_index
            if not chunk:
                return
            part_path = parts_dir / f"part_{part_index:05d}.parquet"
            _flush_chunk(chunk, part_path)
            part_paths.append(part_path)
            part_index += 1
            chunk = []
            stage(f"Decoded {stats.selected_records:,} records")

        decode_started = time_module.time()
        try:
            with warnings.catch_warnings():
                warnings.filterwarnings(
                    "error",
                    message=r"DBN file is truncated or contains an incomplete record",
                )
                for row in iter_selected_rows(store, instrument_map, selected_ids, stats, bounds):
                    chunk.append(row)
                    if len(chunk) >= chunk_rows:
                        flush()
                flush()
        except Warning as exc:
            if "truncated" in str(exc) or "incomplete record" in str(exc):
                raise ValueError(
                    "Truncated DBN stream: incomplete record at end of "
                    f"file: {exc}"
                ) from exc
            raise
        if store.compression == Compression.ZSTD:
            _require_complete_zstd_frames(in_path)
        decode_seconds = time_module.time() - decode_started
        if day is not None and not stats.selected_records:
            raise ValueError(
                f"Bundle {in_path.name} holds no {target_symbol} record on {day}"
            )
        if stats.selected_instrument_ids != selected_ids:
            raise ValueError(
                "Selected stream instrument ids "
                f"{sorted(stats.selected_instrument_ids)!r} do not equal "
                f"the target set {sorted(selected_ids)!r}"
            )
        write_started = time_module.time()
        stage("Writing the converted day")
        fd, publish_name = tempfile.mkstemp(
            dir=str(out_file.parent),
            prefix=out_file.name + ".tmp-",
            suffix=".parquet",
        )
        publish_path = Path(publish_name)
        os.close(fd)
        current_umask = os.umask(0)
        os.umask(current_umask)
        os.chmod(publish_path, 0o666 & ~current_umask)
        if part_paths:
            lazy = pl.concat([pl.scan_parquet(str(p)) for p in part_paths], how="vertical")
            lazy.sink_parquet(str(publish_path))
        else:
            pl.DataFrame(schema=PARQUET_SCHEMA).write_parquet(publish_path)
        os.replace(publish_path, out_file)
        publish_path = None
        shutil.rmtree(parts_dir, ignore_errors=True)
        write_seconds = time_module.time() - write_started
    except BaseException:
        shutil.rmtree(parts_dir, ignore_errors=True)
        if publish_path is not None:
            publish_path.unlink(missing_ok=True)
        raise
    report = stats.to_dict(instrument_map)
    try:
        expiry_year, expiry_month = contract_expiry(target_symbol)
    except ValueError:
        expiry_year, expiry_month = None, None
    report.update({
        "file": str(in_path),
        "file_name": in_path.name,
        "dataset": str(metadata.dataset),
        "schema": str(getattr(metadata.schema, "value", metadata.schema)),
        "stype_in": str(getattr(metadata.stype_in, "value", metadata.stype_in)),
        "stype_out": str(getattr(metadata.stype_out, "value", metadata.stype_out)),
        "dbn_version": int(metadata.version),
        "metadata_start_ns": int(metadata.start),
        "metadata_end_ns": int(metadata.end),
        "file_date": str(file_date),
        "target_symbol": target_symbol,
        "target_expiry_year": expiry_year,
        "target_expiry_month": expiry_month,
        "selected_instrument_ids": sorted(selected_ids),
        "mapped_instruments": len(instrument_map),
        "mapped_outright": sum(1 for s in instrument_map.values() if classify_symbol(s) == "outright"),
        "mapped_spreads": sum(1 for s in instrument_map.values() if classify_symbol(s) == "spread"),
        "databento_version": databento.__version__,
        "output_path": str(out_file),
        "output_rows": report["selected_records"],
        "chunk_rows": int(chunk_rows),
        "timings_seconds": {
            "decode_and_convert": decode_seconds,
            "write_output": write_seconds,
            "total": time_module.time() - started,
        },
    })
    return report
