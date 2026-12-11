"""One-day DBN instrument gate runner for ticket 6. Run from repo root."""

import argparse
import importlib.metadata
import json
import resource
import sys
import time
from itertools import islice
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import polars as pl

from qsim.dbn_ingest import convert_dbn_file, validate_touch_totals
from qsim.pipeline import stream_day_mbo

DEFAULT_FILE = "data/GLBX-20261210-NTU9LN36YE/glbx-mdp3-20240703.mbo.dbn.zst"


def peak_rss_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024)


def library_versions() -> dict:
    def _version(name: str) -> str:
        try:
            return importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            return "unknown"

    return {
        "databento": _version("databento"),
        "databento-dbn": _version("databento-dbn"),
        "polars": pl.__version__,
        "python": sys.version.split()[0],
    }


def report_paths(bounded: bool):
    if bounded:
        return (
            Path("results/dbn-gate-instrument-counts-bounded.json"),
            Path("results/dbn-gate-report-bounded.md"),
        )
    return (
        Path("results/dbn-gate-instrument-counts.json"),
        Path("results/dbn-gate-report.md"),
    )


def verdict_line(p: dict) -> str:
    verdict = "PASS" if p["validation"]["mismatches"] == 0 else "FAIL"
    if p["validation_scope"] == "bounded_prefix":
        scope = "bounded prefix only - not the full-day gate"
    else:
        scope = "full-day gate"
    mismatches = p["validation"]["mismatches"]
    return f"Verdict: {verdict} ({scope}). Touch validation mismatches: {mismatches}."


def main() -> int:
    parser = argparse.ArgumentParser(description="DBN one-day instrument gate for ESU24.")
    parser.add_argument("--file", default=DEFAULT_FILE)
    parser.add_argument("--target", default="ESU4")
    parser.add_argument("--out-dir", default="results/dbn-gate-20240703")
    parser.add_argument("--chunk-rows", type=int, default=250000)
    parser.add_argument("--max-events", type=int, default=0, help="Cap validation replay events. 0 means full day.")
    args = parser.parse_args()

    bounded = args.max_events > 0
    out_dir = Path(args.out_dir)
    if bounded:
        out_dir /= "bounded"
    out_dir.mkdir(parents=True, exist_ok=True)
    parquet_path = out_dir / f"{args.target.lower()}-{Path(args.file).stem.split('-')[2] if '-' in Path(args.file).stem else 'day'}.parquet"
    t0 = time.time()
    conversion = convert_dbn_file(args.file, parquet_path, target_symbol=args.target, chunk_rows=args.chunk_rows)
    convert_seconds = time.time() - t0
    rss_after_convert_mb = peak_rss_mb()

    events = stream_day_mbo(str(parquet_path), symbol=args.target)
    if bounded:
        events = islice(events, args.max_events)
    t1 = time.time()
    validation = validate_touch_totals(events)
    validation_seconds = time.time() - t1
    total_seconds = time.time() - t0

    payload = {
        "gate_file": args.file,
        "target_symbol": args.target,
        "library": library_versions(),
        "conversion": conversion,
        "validation": validation,
        "validation_scope": "bounded_prefix" if bounded else "full_day",
        "max_events": args.max_events or None,
        "timings_seconds": {
            "convert_total": convert_seconds,
            "validation_replay": validation_seconds,
            "total": total_seconds,
        },
        "peak_rss_mb": peak_rss_mb(),
        "peak_rss_mb_after_convert": rss_after_convert_mb,
    }
    json_path, report_path = report_paths(bounded)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(payload, indent=2, default=str) + "\n")
    write_report(report_path, payload)
    print(f"Converted {conversion['selected_records']} selected rows to {parquet_path}")
    print(f"Validation mismatches: {validation['mismatches']} at {validation['boundaries_checked']} boundaries")
    print(f"Report: {report_path}")
    print(f"Counts: {json_path}")
    print(f"Total seconds: {total_seconds:.1f}")
    return 0 if validation["mismatches"] == 0 else 1


def write_report(path: Path, p: dict) -> None:
    c = p["conversion"]
    v = p["validation"]
    lib = p["library"]
    dbn_lib_version = lib.get("databento_dbn") or lib.get("databento-dbn") or "unknown"
    scope = "bounded prefix" if p["validation_scope"] == "bounded_prefix" else "full day"
    lines = []
    lines.append("# DBN gate report - ESU24 one-day instrument gate")
    lines.append("")
    lines.append(verdict_line(p))
    lines.append("")
    lines.append("## File and library")
    lines.append("")
    lines.append(f"Gate file: `{p['gate_file']}`.")
    lines.append("Only this one day file was opened for the gate.")
    lines.append(f"Databento library version: {lib['databento']} (databento-dbn {dbn_lib_version}).")
    lines.append(f"Polars version: {lib['polars']}.")
    lines.append(f"Python version: {lib['python']}.")
    lines.append(f"Pinned gate environment: databento {lib['databento']}, databento-dbn {dbn_lib_version}, polars {lib['polars']}, python {lib['python']}.")
    lines.append(f"Dataset: {c['dataset']}. Schema: {c['schema']}.")
    lines.append(f"Recorded symbology: {c['stype_in']} in, {c['stype_out']} out.")
    lines.append(f"DBN version: {c['dbn_version']}. Metadata window: {c['metadata_start_ns']} to {c['metadata_end_ns']}.")
    lines.append("The reader streams records one at a time from the databento decoder.")
    lines.append(f"Selected rows collect in chunks of {c['chunk_rows']} rows and flush to parquet parts.")
    lines.append("No whole-day frame is built during conversion.")
    lines.append(f"Peak RSS after conversion: {p['peak_rss_mb_after_convert']:.0f} MB.")
    lines.append(f"Peak RSS at end of gate run: {p['peak_rss_mb']:.0f} MB.")
    lines.append(f"Validation replay scope: {scope}.")
    lines.append("")
    lines.append("## Instrument selection")
    lines.append("")
    lines.append(f"Target outright symbol: {c['target_symbol']}.")
    lines.append(f"Target expiry: {c['target_expiry_year']}-{c['target_expiry_month']:02d}.")
    lines.append(f"Selected instrument ids: {c['selected_instrument_ids']}.")
    lines.append("Selection rule: the metadata symbology mapping must map the exact target symbol to the instrument id.")
    lines.append("Symbols with a dash are calibration spreads or combos and never pass.")
    lines.append("Outright symbols for other expiries do not pass for this target.")
    lines.append("Records with no mapping entry are counted as unknown and never pass.")
    lines.append(f"Mapped instruments in file metadata: {c['mapped_instruments']} ({c['mapped_outright']} outright, {c['mapped_spreads']} spreads).")
    lines.append("")
    lines.append("| instrument_id | symbol | kind | records | selected |")
    lines.append("|---:|---|---|---:|---|")
    for inst in c["instruments"]:
        lines.append(f"| {inst['instrument_id']} | {inst['symbol']} | {inst['kind']} | {inst['records']} | {inst['selected']} |")
    lines.append("")
    lines.append("## Conversion counts")
    lines.append("")
    lines.append(f"Total records decoded: {c['total_records']}.")
    lines.append(f"MBO records: {c['mbo_records']}.")
    lines.append(f"Non-MBO records: {c['non_mbo_records']}. By type: {c['non_mbo_by_type']}.")
    lines.append(f"Selected records written: {c['selected_records']}.")
    lines.append(f"Excluded by kind: {dict(c['excluded_by_kind'])}.")
    lines.append(f"Selected action counts (raw codes): {c['action_counts_selected']}.")
    lines.append(f"Selected side counts (raw codes): {c['side_counts_selected']}.")
    lines.append(f"Selected records with the snapshot flag: {c['snapshot_flagged_selected_records']}.")
    lines.append(f"Converted parquet: `{c['output_path']}`.")
    lines.append("")
    lines.append("## Touch validation")
    lines.append("")
    lines.append("Converted events replay through stream_day_mbo into Book.")
    lines.append("An independent level-totals tracker applies the same stream through separate code.")
    lines.append("At each F_LAST boundary the bid and ask touch price, quantity, and order count must match exactly.")
    lines.append(f"Events replayed: {v['events_replayed']}.")
    lines.append(f"Boundaries checked: {v['boundaries_checked']}.")
    lines.append(f"Mismatches: {v['mismatches']}.")
    lines.append(f"Total absolute touch quantity difference: {v['qty_abs_diff_total']}.")
    lines.append(f"Crossed boundaries: {v['crossed_boundaries']}.")
    lines.append(f"Single instrument in replayed stream: {v['instrument_id']}.")
    lines.append(f"Events with no instrument id: {v['none_instrument_events']}.")
    lines.append(f"Final touch: bid {v['final_touch']['BID']}, ask {v['final_touch']['ASK']}.")
    if v["examples"]:
        lines.append(f"First mismatch examples: {v['examples']}.")
    lines.append("")
    lines.append("## Timings")
    lines.append("")
    lines.append(f"Decode and convert: {c['timings_seconds']['decode_and_convert']:.1f} seconds.")
    lines.append(f"Write converted parquet: {c['timings_seconds']['write_output']:.1f} seconds.")
    lines.append(f"Validation replay: {p['timings_seconds']['validation_replay']:.1f} seconds.")
    lines.append(f"Gate run total: {p['timings_seconds']['total']:.1f} seconds.")
    lines.append("")
    lines.append("## Limitations")
    lines.append("")
    lines.append("This gate opens one day file only.")
    lines.append("Bulk conversion of the remaining days stays out of scope for ticket 6.")
    lines.append("Daily files split at UTC midnight.")
    lines.append("Each file starts with a snapshot preamble, so book replay can start from the snapshot records.")
    lines.append("Session-aligned slicing across files is still needed before label export.")
    lines.append("No definition records were present to check unless the counts above show them.")
    lines.append("Instrument classes come from metadata symbology symbols in this file.")
    path.write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
