# ESU24 conversion and segmented export driver (Ticket 8).
#
# Phase A design: contiguous weekly segments. One segment is the
# Sunday UTC file plus the Monday-Friday UTC files of that week
# (last segment Monday-Wednesday). Each segment runs as ONE
# _process_files stream, so the book, label timers, and feature
# history carry across UTC midnight inside the week. No trading
# day is split across segments. A segment starts on the Sunday
# file, whose bootstrap snapshot seeds an empty book. Labels and
# feature history start empty there, which matches the continuous
# weekend reseed in the exporter. A segment ends at the Friday
# close (or Wednesday close for the last segment). Remaining
# labels flush with observed fills and pending adverse checks
# stay null, as in a continuous session-end finalize.
# Segment boundary rows are censored later by
# scripts/esu24_censor.py using the Ticket 5 weekend rule.
#
# Parallelism is capped at 3 workers. Conversion workers decode
# DBN files. Export workers run whole segments. Each worker is
# sequential inside its task.

import json
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, ".")

ESU_DIR = Path("data/ES-20240616-20240911")
CONVERTED_DIR = Path("results/esu24_converted")
RAW_DIR = Path("results/esu24_session_raw")
REPORT_DIR = Path("results/esu24_reports")
TARGET_SYMBOL = "ESU4"
MAX_WORKERS = 3


def source_files() -> list[tuple[str, Path]]:
    out = []
    for path in sorted(ESU_DIR.glob("glbx-mdp3-*.mbo.dbn.zst")):
        match = re.search(r"(\d{8})", path.name)
        if match:
            out.append((match.group(1), path))
    return out


def sunday_of(date_str: str) -> date:
    d = date(int(date_str[:4]), int(date_str[4:6]), int(date_str[6:8]))
    return d - timedelta(days=(d.weekday() + 1) % 7)


def segments() -> list[dict]:
    groups: dict[date, list[str]] = {}
    for date_str, _path in source_files():
        groups.setdefault(sunday_of(date_str), []).append(date_str)
    segs = []
    day_offset = 0
    for idx, sunday in enumerate(sorted(groups)):
        dates = sorted(groups[sunday])
        last = date(int(dates[-1][:4]), int(dates[-1][4:6]), int(dates[-1][6:8]))
        # Trading days in this segment: Mon-Fri from Sunday+1 to last file date.
        n_days = 0
        cursor = sunday + timedelta(days=1)
        while cursor <= last:
            if cursor.weekday() < 5:
                n_days += 1
            cursor += timedelta(days=1)
        segs.append({
            "seg_idx": idx,
            "sunday": sunday.isoformat(),
            "dates": dates,
            "n_trading_days": n_days,
            "day_start_idx": day_offset + 1,
        })
        day_offset += n_days
    return segs


def convert_one(task):
    date_str, src = task
    dst = CONVERTED_DIR / f"{date_str}.parquet"
    report_path = REPORT_DIR / f"convert_{date_str}.json"
    if dst.exists() and report_path.exists():
        return {"date": date_str, "skipped": True, "output_rows": -1}
    from qsim.dbn_ingest import convert_dbn_file
    started = time.time()
    report = convert_dbn_file(str(src), str(dst), target_symbol=TARGET_SYMBOL)
    report["wall_seconds"] = time.time() - started
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=1, default=str))
    return {"date": date_str, "skipped": False, "output_rows": report["selected_records"], "wall_seconds": report["wall_seconds"]}


def validated_accounting(seg, out_dir: Path) -> list[dict]:
    """Check the weekly export against the plan before reuse or censoring."""
    import polars as pl

    sunday = date.fromisoformat(seg["sunday"])
    expected = [
        (int((sunday + timedelta(days=i + 1)).strftime("%Y%m%d")), seg["day_start_idx"] + i)
        for i in range(seg["n_trading_days"])
    ]
    acc = pl.read_parquet(out_dir / "accounting.parquet").sort("trading_day")
    actual = acc.select("trading_day", "day_index").rows()
    if not expected or actual != expected:
        raise ValueError(f"{out_dir}: expected days and indices {expected}, got {actual}")
    rows = acc.to_dicts()
    for row in rows:
        path = out_dir / f"day_{row['day_index']}.parquet"
        if not path.is_file():
            raise ValueError(f"missing day file: {path}")
        count = pl.scan_parquet(path).select(pl.len()).collect().item()
        if not count or count != row["output_rows"]:
            raise ValueError(f"{path}: accounting reports {row['output_rows']} rows, found {count}")
    return rows


def export_one(seg):
    import scripts.export_days as ed
    out_dir = RAW_DIR / f"seg{seg['seg_idx']:02d}_{seg['sunday']}"
    acc_path = out_dir / "accounting.parquet"
    if acc_path.exists():
        rows = validated_accounting(seg, out_dir)
        return {"seg_idx": seg["seg_idx"], "skipped": True, "days": len(rows)}
    started = time.time()
    accounting = ed._process_files(
        seg["dates"],
        day_start_idx=seg["day_start_idx"],
        input_dir=CONVERTED_DIR,
        out_dir=out_dir,
        write_accounting_to=acc_path,
    )
    return {"seg_idx": seg["seg_idx"], "skipped": False, "days": len(accounting), "wall_seconds": time.time() - started, "trading_days": [r["trading_day"] for r in accounting]}


def main():
    phase = sys.argv[1] if len(sys.argv) > 1 else "all"
    CONVERTED_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    files = source_files()
    print(f"source files: {len(files)}", flush=True)
    segs = segments()
    print(f"segments: {len(segs)}", flush=True)
    for s in segs:
        print(f"  seg{s['seg_idx']:02d} sunday={s['sunday']} dates={s['dates']} trading_days={s['n_trading_days']} start_idx={s['day_start_idx']}", flush=True)
    if phase in ("convert", "all"):
        started = time.time()
        done = 0
        with ProcessPoolExecutor(max_workers=MAX_WORKERS) as pool:
            futures = {pool.submit(convert_one, task): task[0] for task in files}
            for fut in as_completed(futures):
                res = fut.result()
                done += 1
                print(f"convert {done}/{len(files)} {res}", flush=True)
        print(f"CONVERT_ALL_WALL {time.time() - started:.1f}s", flush=True)
    if phase in ("export", "all"):
        started = time.time()
        done = 0
        with ProcessPoolExecutor(max_workers=MAX_WORKERS) as pool:
            futures = {pool.submit(export_one, seg): seg["seg_idx"] for seg in segs}
            for fut in as_completed(futures):
                res = fut.result()
                done += 1
                print(f"export {done}/{len(segs)} {res}", flush=True)
        print(f"EXPORT_ALL_WALL {time.time() - started:.1f}s", flush=True)


if __name__ == "__main__":
    main()
