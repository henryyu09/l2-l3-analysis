"""Verify a downloaded ESH25 bear-leg DBN bundle. Run from repo root.

Frozen window (docs/expansion-plan.md purchase table):
  start inclusive 2025-02-16T23:00:00Z (1739746800000000000)
  end exclusive 2025-03-12T21:00:00Z (1741813200000000000)
Dataset GLBX.MDP3, schema mbo, portal symbol ES.FUT with parent in and
instrument_id out. The target outright inside each file mapping is ESH5.

This runner reads file metadata only. It builds a databento DBNStore per
file and reads the metadata attribute. It never iterates the record stream,
so it does not decode the MBO records and it does not count records.

Each file must record ES.FUT with parent in and instrument_id out.
The installed databento_dbn Metadata.start/end docs allow query bounds or
first/last record times for split files. The July 3 gate (dbn-gate-report.md)
records an exact UTC day ending at the next midnight, consistent with split
bounds rather than an observed last record. This verifier expects exact UTC
split bounds clipped to the frozen window for each file. Inward bounds could
be record spans, so they cannot verify coverage. Missing or invalid bounds
and violations of the frozen window edges fail the expected split check.

Exit codes:
  0 - PASS. All expected files match the order and bounds and map ESH5.
  1 - FAIL for a failed check, or UNVERIFIED for inward bounds that cannot
      verify coverage. Both write a JSON summary and neither is a pass.
  2 - FAIL LOUDLY. The bundle directory is missing or holds no .dbn.zst files.
"""

import argparse
import json
import re
import sys
import time
from datetime import date, datetime, time as dt_time, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qsim.dbn_ingest import classify_symbol, instrument_map_from_metadata
from qsim.session import CHICAGO, session_open_utc_ns, trading_day

FROZEN_START_NS = 1739746800000000000
FROZEN_END_NS = 1741813200000000000
TARGET_SYMBOL = "ESH5"
EXPECTED_DATASET = "GLBX.MDP3"
EXPECTED_SCHEMA = "mbo"
EXPECTED_SYMBOLS = ["ES.FUT"]
EXPECTED_STYPE_IN = "parent"
EXPECTED_STYPE_OUT = "instrument_id"

# Source: docs/expansion-plan.md purchase table, ESH25 bear leg row.
# This is the plan quote only. This metadata-only runner does not count
# delivered records. Ticket 8 ingestion must count delivered records and
# compare that count with this quoted value.
PLAN_QUOTED_RECORDS = 390656429

# Source: docs/expansion-plan.md session boundary rule. Globex trades on
# 17 Feb 2025, but the cash equity market is closed.
HOLIDAY_TRADING_DAYS = {
    date(2025, 2, 17): "Washington Birthday federal holiday session - Globex trades, cash market closed (plan session rule)",
}

FILE_DATE_RE = re.compile(r"(\d{8})")


def ns_to_utc_dt(ns):
    return datetime.fromtimestamp(int(ns) / 1_000_000_000, tz=timezone.utc)


def dt_to_ns(dt):
    return int(dt.timestamp() * 1_000_000_000)


def clipped_bounds_ns(file_date):
    """UTC-daily split bounds for one file date, clipped to the frozen window."""
    day_start = datetime(file_date.year, file_date.month, file_date.day, tzinfo=timezone.utc)
    clipped_start = max(FROZEN_START_NS, dt_to_ns(day_start))
    clipped_end = min(FROZEN_END_NS, dt_to_ns(day_start + timedelta(days=1)))
    return clipped_start, clipped_end


def expected_file_dates():
    """UTC dates touched by the frozen window, excluding Saturdays.

    Databento daily files split at UTC midnight (results/dbn-gate-report.md).
    Globex has no Saturday UTC file in this weekly pattern. The ESU24 bundle
    holds Sunday to Friday UTC files and no Saturday files (names only).
    """
    start_date = ns_to_utc_dt(FROZEN_START_NS).date()
    end_instant = ns_to_utc_dt(FROZEN_END_NS - 1).date()
    dates = []
    current = start_date
    while current <= end_instant:
        if current.weekday() != 5:
            dates.append(current)
        current += timedelta(days=1)
    return dates


def expected_trading_days():
    """Weekday trading days touched by the frozen window.

    Trading day assignment comes from qsim.session.trading_day at the window
    endpoints. A CME trading day runs from the prior evening 17:00 CT open to
    the modeled close on the trading date (16:00 CT, or 16:45 CT on Fridays
    per the plan session rule), so weekdays only are listed here.
    """
    first = trading_day(FROZEN_START_NS)
    last = trading_day(FROZEN_END_NS - 1)
    if first is None or last is None:
        raise ValueError("Frozen window endpoint has no trading day")
    days = []
    current = first
    while current <= last:
        if current.weekday() < 5:
            days.append(current)
        current += timedelta(days=1)
    return days


def trading_sessions():
    sessions = []
    for trading_date in expected_trading_days():
        open_ct_date = trading_date - timedelta(days=1)
        open_ns = session_open_utc_ns(open_ct_date)
        probe = trading_day(open_ns)
        if probe != trading_date:
            raise ValueError(
                "Session probe mismatch for "
                + str(trading_date)
                + ": trading_day(open) returned "
                + str(probe)
            )
        # Modeled closes only. The plan session rule (docs/expansion-plan.md)
        # states a 16:00 CT close with a Friday 16:45 CT exception. The plan
        # establishes no actual close time for the Presidents Day session.
        is_friday_close = trading_date.weekday() == 4
        close_ct_time = dt_time(16, 45) if is_friday_close else dt_time(16, 0)
        close_label = (
            "Modeled close "
            + close_ct_time.strftime("%H:%M")
            + " CT (plan session model, not a confirmed exchange close)"
        )
        if is_friday_close:
            close_label += "; Friday 16:45 CT exception from the plan session rule"
        is_holiday = trading_date in HOLIDAY_TRADING_DAYS
        if is_holiday:
            close_label += (
                "; holiday-session close is unverified and modeled only - "
                + "actual Presidents Day ES close is not established by repo evidence"
            )
        close_local = datetime.combine(trading_date, close_ct_time, tzinfo=CHICAGO)
        close_ns = dt_to_ns(close_local.astimezone(timezone.utc))
        sessions.append(
            {
                "trading_day": trading_date.isoformat(),
                "open_ct_date": open_ct_date.isoformat(),
                "open_utc": ns_to_utc_dt(open_ns).isoformat().replace("+00:00", "Z"),
                "open_ns": int(open_ns),
                "close_utc": ns_to_utc_dt(close_ns).isoformat().replace("+00:00", "Z"),
                "close_ns": int(close_ns),
                "close_ct_time_modeled": close_ct_time.strftime("%H:%M"),
                "close_is_modeled": True,
                "close_label": close_label,
                "close_verification": "unverified_modeled" if is_holiday else "modeled",
                "is_friday_exception_close": is_friday_close,
                "is_holiday_session": is_holiday,
                "holiday_label": HOLIDAY_TRADING_DAYS.get(trading_date),
            }
        )
    return sessions


def ct_offset_changes_on(day):
    midnight_utc = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    noon_utc = midnight_utc + timedelta(hours=12)
    return midnight_utc.astimezone(CHICAGO).utcoffset() != noon_utc.astimezone(CHICAGO).utcoffset()


def expected_flags(sessions):
    flags = {}
    for file_date in expected_file_dates():
        clipped_start, clipped_end = clipped_bounds_ns(file_date)
        touched = []
        probes = {}
        for session in sessions:
            overlap_start = max(clipped_start, session["open_ns"])
            overlap_end = min(clipped_end, session["close_ns"])
            if overlap_start < overlap_end:
                touched.append(session["trading_day"])
                probes[session["trading_day"]] = str(trading_day(overlap_start))
        holiday_touched = [d for d in touched if date.fromisoformat(d) in HOLIDAY_TRADING_DAYS]
        dst_transition = ct_offset_changes_on(file_date)
        dst_labels = []
        if dst_transition:
            dst_labels.append("Central Time offset changes on this UTC date (spring forward)")
        for trading in touched:
            if trading == "2025-03-10":
                dst_labels.append(
                    "Trading day 2025-03-10 opens Sun 2025-03-09 17:00 CDT = 22:00Z, one hour earlier in UTC than standard time Sundays (23:00Z)"
                )
        flags[file_date.isoformat()] = {
            "file_date_utc": file_date.isoformat(),
            "weekday": file_date.strftime("%A"),
            "is_sunday_file": file_date.weekday() == 6,
            "is_partial_first_file": file_date == expected_file_dates()[0],
            "is_partial_last_file": file_date == expected_file_dates()[-1],
            "trading_days_touched": touched,
            "trading_day_probes": probes,
            "holiday_trading_days_touched": holiday_touched,
            "holiday_flag": bool(holiday_touched),
            "dst_transition_on_file_date": dst_transition,
            "dst_labels": dst_labels,
        }
    return flags


def parse_file_date(path):
    match = FILE_DATE_RE.search(path.name)
    if match is None:
        return None
    text = match.group(1)
    try:
        return date(int(text[0:4]), int(text[4:6]), int(text[6:8]))
    except ValueError:
        return None


def _metadata_text(value):
    if value is None:
        return None
    return str(getattr(value, "value", value))


def read_metadata_entry(path, file_date):
    import databento

    started = time.time()
    store = databento.DBNStore.from_file(str(path))
    metadata = store.metadata
    elapsed = time.time() - started
    schema_value = str(getattr(metadata.schema, "value", metadata.schema))
    entry = {
        "file_name": path.name,
        "file_date": file_date.isoformat() if file_date is not None else None,
        "size_bytes": int(path.stat().st_size),
        "metadata_read_seconds": round(elapsed, 6),
        "dataset": str(metadata.dataset),
        "schema": schema_value,
        "symbols": (
            [str(symbol) for symbol in metadata.symbols]
            if getattr(metadata, "symbols", None) is not None
            else None
        ),
        "stype_in": _metadata_text(getattr(metadata, "stype_in", None)),
        "stype_out": _metadata_text(getattr(metadata, "stype_out", None)),
        "metadata_start_ns": int(metadata.start) if metadata.start is not None else None,
        "metadata_end_ns": int(metadata.end) if metadata.end is not None else None,
        "target_symbol": TARGET_SYMBOL,
    }
    # Only instrument_id output can be interpreted as numeric mapping IDs.
    order_errors = []
    for field, expected in (
        ("symbols", EXPECTED_SYMBOLS),
        ("stype_in", EXPECTED_STYPE_IN),
        ("stype_out", EXPECTED_STYPE_OUT),
    ):
        actual = entry[field]
        if actual != expected:
            detail = "missing (None)" if actual is None else str(actual)
            order_errors.append(f"{path.name}: {field} is {detail}, expected {expected}")
    if order_errors:
        return entry, order_errors

    on_date = file_date
    if on_date is None and metadata.start is not None:
        on_date = ns_to_utc_dt(int(metadata.start)).date()
    instrument_map = instrument_map_from_metadata(metadata.mappings, on_date=on_date)
    target_ids = sorted(
        instrument_id
        for instrument_id, symbol in instrument_map.items()
        if symbol == TARGET_SYMBOL
    )
    spread_symbols = sorted(
        symbol for symbol in instrument_map.values() if classify_symbol(symbol) == "spread"
    )
    outright_symbols = sorted(
        symbol for symbol in instrument_map.values() if classify_symbol(symbol) == "outright"
    )
    entry.update(
        target_present=bool(target_ids),
        target_instrument_ids=target_ids,
        mapped_instruments=len(instrument_map),
        mapped_outright_count=len(outright_symbols),
        mapped_outright_symbols=outright_symbols,
        spread_count=len(spread_symbols),
        spread_symbols=spread_symbols,
    )
    return entry, order_errors


def check_bounds(entry, file_date, errors, coverage_warnings):
    clip_start, clip_end = clipped_bounds_ns(file_date)
    start = entry["metadata_start_ns"]
    end = entry["metadata_end_ns"]
    name = entry["file_name"]
    if start is not None and end is not None and start >= end:
        errors.append(f"{name}: metadata_start_ns ({start}) must precede metadata_end_ns ({end})")

    for field, actual, expected, in_range, frozen_edge in (
        (
            "metadata_start_ns", start, clip_start,
            start is not None and clip_start <= start < clip_end,
            clip_start == FROZEN_START_NS,
        ),
        (
            "metadata_end_ns", end, clip_end,
            end is not None and clip_start < end <= clip_end,
            clip_end == FROZEN_END_NS,
        ),
    ):
        if actual == expected:
            continue
        detail = "missing (None)" if actual is None else str(actual)
        diagnostic = f"{name}: {field} is {detail}, expected {expected} for the clipped UTC split"
        if not in_range or frozen_edge:
            errors.append(diagnostic)
        else:
            coverage_warnings.append(diagnostic + "; a record span cannot verify split coverage")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Verify ESH25 bear-leg bundle metadata for ESH5. Does not decode records.",
        epilog=(
            "Exit codes: 0 PASS, 1 FAIL or UNVERIFIED (coverage not established), "
            "2 missing or empty bundle or invalid arguments."
        ),
    )
    parser.add_argument("bundle_dir", help="Directory holding the downloaded .dbn.zst files")
    parser.add_argument(
        "--output",
        default=None,
        help="JSON summary path (default: bundle_dir/bear-verify-summary.json)",
    )
    args = parser.parse_args(argv)

    bundle_dir = Path(args.bundle_dir)
    if not bundle_dir.is_dir():
        print(
            "ERROR: bear bundle directory is missing or is not a directory: " + str(bundle_dir),
            file=sys.stderr,
        )
        print("No files were checked. Pass the downloaded bundle directory path and re-run.", file=sys.stderr)
        return 2

    files = sorted(bundle_dir.glob("*.dbn.zst"))
    if not files:
        print("ERROR: bear bundle directory holds no .dbn.zst files: " + str(bundle_dir), file=sys.stderr)
        print("No files were checked. Download or unpack the bundle into this directory and re-run.", file=sys.stderr)
        return 2

    output_path = Path(args.output) if args.output else bundle_dir / "bear-verify-summary.json"
    sessions = trading_sessions()
    flags = expected_flags(sessions)
    expected_dates = [d.isoformat() for d in expected_file_dates()]
    expected_set = set(expected_dates)

    entries = []
    errors = []
    coverage_warnings = []
    present_dates = []
    unparsed_files = []
    for path in files:
        file_date = parse_file_date(path)
        if file_date is None:
            unparsed_files.append(path.name)
        else:
            present_dates.append(file_date.isoformat())
        try:
            entry, order_errors = read_metadata_entry(path, file_date)
        except Exception as exc:
            errors.append(path.name + ": metadata read failed: " + str(exc))
            entries.append({"file_name": path.name, "file_date": str(file_date), "error": str(exc)})
            continue
        entries.append(entry)
        errors.extend(order_errors)
        if not order_errors and not entry["target_present"]:
            errors.append(
                f"{path.name}: target symbol {TARGET_SYMBOL} is absent from metadata mapping. "
                "Mapped outright symbols: " + ", ".join(entry["mapped_outright_symbols"])
            )
        if entry["dataset"] != EXPECTED_DATASET:
            errors.append(f"{path.name}: dataset is {entry['dataset']}, expected {EXPECTED_DATASET}")
        if entry["schema"] != EXPECTED_SCHEMA:
            errors.append(f"{path.name}: schema is {entry['schema']}, expected {EXPECTED_SCHEMA}")
        if file_date is not None and file_date.isoformat() in expected_set:
            check_bounds(entry, file_date, errors, coverage_warnings)

    present_set = set(present_dates)
    missing_dates = sorted(expected_set - present_set)
    extra_dates = sorted(present_set - expected_set)
    if missing_dates:
        errors.append("Missing expected file dates: " + ", ".join(missing_dates))
    if extra_dates:
        errors.append("Extra dated files outside the frozen window: " + ", ".join(extra_dates))
    if unparsed_files:
        errors.append("Files with no YYYYMMDD date in the name: " + ", ".join(unparsed_files))
    if len(present_dates) != len(present_set):
        errors.append("Duplicate file dates are present")

    start_dt = ns_to_utc_dt(FROZEN_START_NS)
    end_dt = ns_to_utc_dt(FROZEN_END_NS)
    verdict = "FAIL" if errors else "UNVERIFIED" if coverage_warnings else "PASS"
    summary = {
        "verdict": verdict,
        "bundle_dir": str(bundle_dir),
        "target_symbol": TARGET_SYMBOL,
        "plan_quoted_records": PLAN_QUOTED_RECORDS,
        "plan_quoted_records_source": (
            "docs/expansion-plan.md purchase table, ESH25 bear leg row (plan quote only)"
        ),
        "delivered_records_counted": None,
        "delivered_records_note": (
            "Delivered records were not counted by this metadata-only verifier. "
            "Ticket 8 ingestion must count delivered records and compare that "
            "count with plan_quoted_records."
        ),
        "expected_order": {
            "symbols": EXPECTED_SYMBOLS,
            "stype_in": EXPECTED_STYPE_IN,
            "stype_out": EXPECTED_STYPE_OUT,
            "dataset": EXPECTED_DATASET,
            "schema": EXPECTED_SCHEMA,
        },
        "frozen_window": {
            "start_ns": FROZEN_START_NS,
            "end_ns_exclusive": FROZEN_END_NS,
            "start_utc": start_dt.isoformat().replace("+00:00", "Z"),
            "end_exclusive_utc": end_dt.isoformat().replace("+00:00", "Z"),
            "start_central": start_dt.astimezone(CHICAGO).isoformat(),
            "end_exclusive_central": end_dt.astimezone(CHICAGO).isoformat(),
            "source": "docs/expansion-plan.md purchase table, ESH25 bear leg row",
        },
        "expected_file_count": len(expected_dates),
        "expected_files": expected_dates,
        "expected_trading_days": [d.isoformat() for d in expected_trading_days()],
        "expected_trading_day_count": len(expected_trading_days()),
        "files_checked": len(files),
        "files": entries,
        "per_file_target_ids": {
            entry["file_name"]: entry.get("target_instrument_ids", [])
            for entry in entries
        },
        "missing_dates": missing_dates,
        "extra_dates": extra_dates,
        "unparsed_files": unparsed_files,
        "trading_sessions": sessions,
        "flags": flags,
        "errors": errors,
        "coverage_warnings": coverage_warnings,
        "note": (
            "Metadata only. This runner did not count records. "
            "A PASS requires ES.FUT with parent in and instrument_id out, an ESH5 mapping, "
            "and exact UTC daily split bounds clipped to the frozen window in every file."
        ),
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(summary, indent=2) + "\n")
    print("Checked " + str(len(files)) + " .dbn.zst files against " + str(len(expected_dates)) + " expected file dates.")
    print("Expected trading days in frozen window: " + str(summary["expected_trading_day_count"]))
    print(
        "Plan quoted records (plan quote only): "
        + str(PLAN_QUOTED_RECORDS)
        + ". Delivered records were not counted by this metadata-only verifier."
    )
    print("JSON summary written to: " + str(output_path))
    if verdict != "PASS":
        print(f"{verdict}: bear bundle metadata verification did not pass (exit 1)", file=sys.stderr)
        for error in errors:
            print("ERROR: " + error, file=sys.stderr)
        for warning in coverage_warnings:
            print("COVERAGE: " + warning, file=sys.stderr)
        return 1
    print("PASS: bear bundle metadata verification passed for target " + TARGET_SYMBOL)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
