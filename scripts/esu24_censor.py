# Segment boundary seam censoring for the ESU24 session dataset.
#
# Method follows the Ticket 5 weekend rule in
# results/censor_dataset9.py, adapted to weekly segment boundaries
# (see scripts/esu24_pipeline.py). Inside a week the exporter runs
# one continuous stream, so UTC midnight carries book, labels,
# and feature history with no seam. Only segment boundaries need
# censoring: the stream start, each Sunday segment start after
# the weekend gap, and the stream end.
#
# Seam S is the scheduled Sunday open at 17:00 Central, not the
# first exported label. Drop rows in [S-6s, S+5s), extended
# post seam to the first timestamp where both
# since_touch_change_bid_ns and since_touch_change_ask_ns are
# non-null when that is later. The pre window lands in the prior
# Friday close void and normally drops nothing. It is still
# computed and reconciled.
# Weekend rule: at the prior segment Friday close, the exporter
# segment end flushes remaining labels. Drop unfilled flushed
# Friday origins (filled_5s == 0 among the last flushed count per
# side). Filled flushed rows keep their values, matching a
# continuous session end flush. The same rule closes the final
# stream end trading day.
# Output: censored per-trading-day parquets in results/esu24_session/
# with an is_holiday column, merged accounting, a JSON manifest,
# and results/esu24_seam_report.md.

import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, ".")

import polars as pl

from qsim.esu24_eval import HOLIDAY_TRADING_DAYS
from qsim.session import session_open_utc_ns
from scripts.esu24_pipeline import RAW_DIR, segments, validated_accounting

SESSION_DIR = Path("results/esu24_session")
S_NS = 1_000_000_000
PRE_S = 6.0
POST_S = 5.0
FILL5 = "filled_5000000000ns"



def flushed_unfilled_keys(day_df, acc_row, side: str) -> set:
    k = int(acc_row[f"labels_flushed_{side.lower()}"])
    if k == 0:
        return set()
    sub = day_df.filter(pl.col("side") == side).sort("timestamp_ns").tail(k)
    unfilled = sub.filter(pl.col(FILL5) == 0)
    return {(int(t), side) for t in unfilled["timestamp_ns"].to_list()}


def flushed_filled_count(day_df, acc_row, side: str) -> int:
    k = int(acc_row[f"labels_flushed_{side.lower()}"])
    if k == 0:
        return 0
    sub = day_df.filter(pl.col("side") == side).sort("timestamp_ns").tail(k)
    return int(sub.filter(pl.col(FILL5) == 1).height)


def first_both_since_ts(day_df, seam_ns: int) -> int:
    cols = ["timestamp_ns", "since_touch_change_bid_ns", "since_touch_change_ask_ns"]
    post = (
        day_df.select(cols)
        .unique(subset=["timestamp_ns"])
        .filter(pl.col("timestamp_ns") >= seam_ns)
        .sort("timestamp_ns")
    )
    ok = post.filter(
        pl.col("since_touch_change_bid_ns").is_not_null()
        & pl.col("since_touch_change_ask_ns").is_not_null()
    )
    return int(ok["timestamp_ns"][0]) if ok.height else seam_ns


def main():
    segs = segments()
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    # Accounting is small and loads fully. Day frames stream one
    # at a time: one full day frame is about 0.6 GB in memory, so
    # holding every trading day at once would need about 38 GB.
    # Drop key sets and boundary records stay small across passes.
    day_accounting: dict[int, dict] = {}
    day_path: dict[int, Path] = {}
    seg_days: dict[int, list[int]] = {}
    for seg in segs:
        idx = seg["seg_idx"]
        seg_dir = RAW_DIR / f"seg{idx:02d}_{seg['sunday']}"
        acc_by_day = {}
        for row in validated_accounting(seg, seg_dir):
            td = int(row["trading_day"])
            if td in day_accounting:
                raise SystemExit(f"trading day {td} appears in two segments")
            acc_by_day[td] = row
            day_accounting[td] = row
            day_path[td] = seg_dir / f"day_{int(row['day_index'])}.parquet"
        seg_days[idx] = sorted(acc_by_day)
    trading_days = sorted(day_accounting)
    drop_window_by_day: dict[int, set] = {td: set() for td in trading_days}
    drop_explicit_by_day: dict[int, set] = {td: set() for td in trading_days}
    boundaries = []
    # Pass 1: seam windows and flushed-origin drops per segment
    # boundary. Only the first day of each segment and the last
    # day of the prior segment are loaded here.
    for seg in segs:
        idx = seg["seg_idx"]
        first_td = seg_days[idx][0]
        first_df = pl.read_parquet(str(day_path[first_td]))
        if first_df.height == 0:
            raise SystemExit(f"empty day file for first trading day {first_td} of seg{idx}")
        seam_ns = session_open_utc_ns(date.fromisoformat(seg["sunday"]))
        ext_ts = first_both_since_ts(first_df, seam_ns)
        hi_ns = max(seam_ns + int(POST_S * S_NS), ext_ts)
        rec = {
            "seg_idx": idx,
            "kind": "stream_start" if idx == 0 else "weekend_segment_start",
            "seam_ns": seam_ns,
            "seam_utc": datetime.fromtimestamp(seam_ns / 1e9, tz=timezone.utc).isoformat(),
            "first_trading_day": first_td,
            "window_lo_offset_s": -PRE_S,
            "window_hi_offset_s": (hi_ns - seam_ns) / 1e9,
            "since_extension_end_offset_s": (ext_ts - seam_ns) / 1e9,
        }
        post = first_df.filter(
            (pl.col("timestamp_ns") >= seam_ns) & (pl.col("timestamp_ns") < hi_ns)
        )
        for t, s in zip(post["timestamp_ns"].to_list(), post["side"].to_list()):
            drop_window_by_day[first_td].add((int(t), s))
        rec["post_window_rows"] = int(post.height)
        rec["post_window_days"] = {str(first_td): int(post.height)}
        del first_df, post
        if idx > 0:
            prev_td = seg_days[idx - 1][-1]
            prev_df = pl.read_parquet(str(day_path[prev_td]))
            prev_acc = day_accounting[prev_td]
            lo_ns = seam_ns - int(PRE_S * S_NS)
            pre = prev_df.filter(
                (pl.col("timestamp_ns") >= lo_ns) & (pl.col("timestamp_ns") < seam_ns)
            )
            for t, s in zip(pre["timestamp_ns"].to_list(), pre["side"].to_list()):
                drop_window_by_day[prev_td].add((int(t), s))
            rec["prev_trading_day"] = prev_td
            rec["pre_window_rows_prev_day"] = int(pre.height)
            rec["prev_last_ts"] = int(prev_df["timestamp_ns"].max())
            rec["gap_s_prev_last_to_seam"] = (seam_ns - int(prev_df["timestamp_ns"].max())) / 1e9
            rec["flushed_bid"] = int(prev_acc["labels_flushed_bid"])
            rec["flushed_ask"] = int(prev_acc["labels_flushed_ask"])
            keys = set()
            kept_filled = 0
            for side in ("BID", "ASK"):
                keys |= flushed_unfilled_keys(prev_df, prev_acc, side)
                kept_filled += flushed_filled_count(prev_df, prev_acc, side)
            drop_explicit_by_day[prev_td] |= keys
            rec["flushed_unfilled_dropped"] = len(keys)
            rec["flushed_filled_kept"] = kept_filled
            del prev_df, pre
        boundaries.append(rec)
    # Stream end: last trading day flushed unfilled origins.
    last_td = trading_days[-1]
    last_df = pl.read_parquet(str(day_path[last_td]))
    last_acc = day_accounting[last_td]
    end_keys = set()
    end_kept = 0
    for side in ("BID", "ASK"):
        end_keys |= flushed_unfilled_keys(last_df, last_acc, side)
        end_kept += flushed_filled_count(last_df, last_acc, side)
    drop_explicit_by_day[last_td] |= end_keys
    boundaries.append({
        "seg_idx": segs[-1]["seg_idx"],
        "kind": "stream_end",
        "seam_ns": int(last_df["timestamp_ns"].max()),
        "seam_utc": datetime.fromtimestamp(int(last_df["timestamp_ns"].max()) / 1e9, tz=timezone.utc).isoformat(),
        "first_trading_day": last_td,
        "flushed_bid": int(last_acc["labels_flushed_bid"]),
        "flushed_ask": int(last_acc["labels_flushed_ask"]),
        "flushed_unfilled_dropped": len(end_keys),
        "flushed_filled_kept": end_kept,
        "post_window_rows": 0,
    })
    del last_df
    # Pass 2: apply drops per day and write finals, one frame at
    # a time.
    per_day = {}
    total_before = 0
    total_after = 0
    merged_acc = []
    for pos, td in enumerate(trading_days, start=1):
        df = pl.read_parquet(str(day_path[td]))
        keys = list(zip(df["timestamp_ns"].to_list(), df["side"].to_list()))
        win_keys = drop_window_by_day[td]
        exp_keys = {(int(t), s) for t, s in drop_explicit_by_day[td] if s in ("BID", "ASK")}
        win_mask = pl.Series("win", [(int(t), s) in win_keys for t, s in keys])
        exp_mask = pl.Series("exp", [(int(t), s) in exp_keys for t, s in keys])
        mask = win_mask | exp_mask
        dropped = df.filter(mask)
        kept = df.filter(~mask)
        win_n = int(win_mask.sum())
        exp_only = int((exp_mask & ~win_mask).sum())
        is_hol = 1 if td in HOLIDAY_TRADING_DAYS else 0
        kept = kept.with_columns(pl.lit(is_hol, dtype=pl.Int64).alias("is_holiday"))
        kept.write_parquet(str(SESSION_DIR / f"day_{pos}.parquet"))
        info = {
            "day_index": pos,
            "trading_day": td,
            "is_holiday": is_hol,
            "rows_before": int(df.height),
            "rows_after": int(kept.height),
            "dropped_total": int(dropped.height),
            "dropped_window": win_n,
            "dropped_explicit_only": exp_only,
            "dropped_bid": int(dropped.filter(pl.col("side") == "BID").height) if dropped.height else 0,
            "dropped_ask": int(dropped.filter(pl.col("side") == "ASK").height) if dropped.height else 0,
        }
        per_day[str(td)] = info
        total_before += info["rows_before"]
        total_after += info["rows_after"]
        acc = dict(day_accounting[td])
        acc["rows_before_censor"] = info["rows_before"]
        acc["seam_dropped"] = info["dropped_total"]
        acc["output_rows"] = info["rows_after"]
        acc["is_holiday"] = is_hol
        acc["day_index"] = pos
        merged_acc.append(acc)
        print(f"DAY {pos} td={td} before={info['rows_before']} after={info['rows_after']} drop={info['dropped_total']} win={win_n} exp_only={exp_only}", flush=True)
        del df, keys, win_mask, exp_mask, mask, dropped, kept
    pl.DataFrame(merged_acc).sort("day_index").write_parquet(str(SESSION_DIR / "accounting.parquet"))
    manifest = {
        "boundaries": boundaries,
        "per_day": per_day,
        "total_rows_before": total_before,
        "total_rows_after": total_after,
        "total_dropped": total_before - total_after,
        "trading_days": trading_days,
    }
    Path("results/esu24_seam_counts.json").write_text(json.dumps(manifest, indent=1))
    lines = [
        "# ESU24 seam report",
        "",
        "Segmented processing used weekly segments (Sunday file plus Monday-Friday files, last segment Monday-Wednesday) as one stream each.",
        "No trading day is split across segments.",
        "Inside a week, book, labels, and feature history carry across UTC midnight with no seam.",
        "Segment starts seed the book from the Sunday snapshot bootstrap, matching the continuous weekend reseed.",
        "Segment end Friday labels flush with observed fills, matching a continuous session end finalize.",
        "Censoring follows the Ticket 5 weekend rule: window [seam-6s, seam+5s) extended to the first timestamp with both since-touch-change features non-null, plus unfilled flushed Friday origins dropped and filled flushed rows kept.",
        "",
        f"Total rows before censoring: {total_before}.",
        f"Total rows after censoring: {total_after}.",
        f"Total dropped: {total_before - total_after}.",
        "Bear data under data/ES-20250216-20250312 was not opened in any form for this ticket.",
        "",
        "| boundary | seam UTC | prev trading day | first trading day | flushed bid | flushed ask | unfilled flushed dropped | filled flushed kept | post window rows | pre window rows | window hi offset s |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for b in boundaries:
        lines.append(
            f"| {b['kind']} seg{b['seg_idx']} | {b['seam_utc']} | {b.get('prev_trading_day','')} | {b['first_trading_day']} | {b.get('flushed_bid','')} | {b.get('flushed_ask','')} | {b.get('flushed_unfilled_dropped','')} | {b.get('flushed_filled_kept','')} | {b.get('post_window_rows','')} | {b.get('pre_window_rows_prev_day','')} | {b.get('window_hi_offset_s','')} |"
        )
    lines.append("")
    lines.append("Per-day reconciliation is in results/esu24_seam_counts.json.")
    lines.append("Merged per-day accounting is in results/esu24_session/accounting.parquet.")
    Path("results/esu24_seam_report.md").write_text("\n".join(lines) + "\n")
    print(f"TOTAL before={total_before} after={total_after} dropped={total_before-total_after}")
    print("WROTE results/esu24_seam_report.md and results/esu24_seam_counts.json")


if __name__ == "__main__":
    main()
