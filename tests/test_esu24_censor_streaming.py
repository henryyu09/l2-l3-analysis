"""Synthetic test for the streaming ESU24 segment censor.

Two fake weekly segments exercise the seam window, the
since-touch-change extension, the weekend flushed-origin rule,
the stream-end rule, and holiday flagging. Day frames are built
as small synthetic exports with the columns the censor reads.
"""

import json
from datetime import date

import polars as pl
import pytest

import scripts.esu24_censor as censor_mod
import scripts.esu24_pipeline as pipeline
from qsim.session import session_open_utc_ns

S_NS = 1_000_000_000
T0 = session_open_utc_ns(date(2024, 6, 16))
DAY2_END = session_open_utc_ns(date(2024, 6, 18)) - 3600 * S_NS
SEAM2 = session_open_utc_ns(date(2024, 6, 23))
SEGMENTS = [
    {"seg_idx": 0, "sunday": "2024-06-16", "n_trading_days": 2, "day_start_idx": 1},
    {"seg_idx": 1, "sunday": "2024-06-23", "n_trading_days": 1, "day_start_idx": 3},
]


def _day_frame(rows):
    return pl.DataFrame(
        {
            "timestamp_ns": pl.Series("timestamp_ns", [r[0] for r in rows], dtype=pl.Int64),
            "side": pl.Series("side", [r[1] for r in rows], dtype=pl.Utf8),
            "trading_day": pl.Series("trading_day", [r[2] for r in rows], dtype=pl.Int64),
            "filled_5000000000ns": pl.Series("filled", [r[3] for r in rows], dtype=pl.Int64),
            "since_touch_change_bid_ns": pl.Series("sb", [r[4] for r in rows], dtype=pl.Int64),
            "since_touch_change_ask_ns": pl.Series("sa", [r[5] for r in rows], dtype=pl.Int64),
        }
    )


def _acc(rows):
    return pl.DataFrame(
        {
            "trading_day": pl.Series("td", [r[0] for r in rows], dtype=pl.Int64),
            "day_index": pl.Series("di", [r[1] for r in rows], dtype=pl.Int64),
            "output_rows": [r[4] for r in rows],
            "labels_flushed_bid": pl.Series("fb", [r[2] for r in rows], dtype=pl.Int64),
            "labels_flushed_ask": pl.Series("fa", [r[3] for r in rows], dtype=pl.Int64),
        }
    )


def _build(tmp_path):
    raw = tmp_path / "raw"
    seg0 = raw / "seg00_2024-06-16"
    seg1 = raw / "seg01_2024-06-23"
    seg0.mkdir(parents=True)
    seg1.mkdir(parents=True)
    rows = []
    for off in range(11):
        sb = off * S_NS if off >= 2 else None
        sa = off * S_NS if off >= 4 else None
        for side in ("BID", "ASK"):
            lag_ns = 20_095_867 if off == 0 else off * S_NS
            rows.append((T0 + lag_ns, side, 20240617, 0, sb, sa))
    _day_frame(rows).write_parquet(str(seg0 / "day_1.parquet"))
    rows = [
        (DAY2_END - 200 * S_NS, "BID", 20240618, 0, 1, 1),
        (DAY2_END - 200 * S_NS, "ASK", 20240618, 0, 1, 1),
        (DAY2_END - 100 * S_NS, "BID", 20240618, 0, 1, 1),
        (DAY2_END - 99 * S_NS, "BID", 20240618, 1, 1, 1),
        (DAY2_END - 98 * S_NS, "BID", 20240618, 0, 1, 1),
        (DAY2_END - 98 * S_NS, "ASK", 20240618, 0, 1, 1),
    ]
    _day_frame(rows).write_parquet(str(seg0 / "day_2.parquet"))
    _acc([(20240617, 1, 0, 0, 22), (20240618, 2, 3, 1, 6)]).write_parquet(str(seg0 / "accounting.parquet"))
    rows = []
    for off in range(11):
        sb = off * S_NS if off >= 2 else None
        sa = off * S_NS if off >= 7 else None
        for side in ("BID", "ASK"):
            filled = 1 if (side == "BID" and off == 10) else 0
            rows.append((SEAM2 + off * S_NS, side, 20240624, filled, sb, sa))
    _day_frame(rows).write_parquet(str(seg1 / "day_3.parquet"))
    _acc([(20240624, 3, 2, 1, 22)]).write_parquet(str(seg1 / "accounting.parquet"))
    return raw


@pytest.fixture
def export(tmp_path, monkeypatch):
    raw = _build(tmp_path)
    session = tmp_path / "session"
    work = tmp_path / "work"
    (work / "results").mkdir(parents=True)
    monkeypatch.chdir(work)
    monkeypatch.setattr(censor_mod, "RAW_DIR", raw)
    monkeypatch.setattr(censor_mod, "SESSION_DIR", session)
    monkeypatch.setattr(pipeline, "RAW_DIR", raw)
    monkeypatch.setattr(censor_mod, "segments", lambda: SEGMENTS)
    monkeypatch.setattr(censor_mod, "HOLIDAY_TRADING_DAYS", {20240618})
    return raw / "seg00_2024-06-16", session, work


@pytest.mark.parametrize("defect", ["truncated", "missing", "output_rows", "day_index", "trading_day"])
def test_incomplete_segment_fails_before_skip_or_censor(export, defect):
    seg_dir, session, _ = export
    path = seg_dir / "accounting.parquet"
    acc = pl.read_parquet(path)
    if defect == "missing":
        (seg_dir / "day_2.parquet").unlink()
    elif defect == "truncated":
        acc.head(1).write_parquet(path)
    else:
        acc.with_columns(pl.col(defect) + 1).write_parquet(path)
    with pytest.raises(ValueError, match="seg00"):
        pipeline.export_one(SEGMENTS[0])
    with pytest.raises(ValueError, match="seg00"):
        censor_mod.main()
    assert not list(session.glob("*.parquet"))


def test_streaming_censor_windows_and_flushed_rules(export):
    _, session, work = export
    assert pipeline.export_one(SEGMENTS[0]) == {"seg_idx": 0, "skipped": True, "days": 2}
    censor_mod.main()
    manifest = json.loads((work / "results" / "esu24_seam_counts.json").read_text())
    assert manifest["total_rows_before"] == 50
    assert manifest["total_rows_after"] == 21
    assert manifest["total_dropped"] == 29
    b0, b1, b2 = manifest["boundaries"]
    assert b0["seam_ns"] == T0
    assert b0["kind"] == "stream_start" and b0["post_window_rows"] == 10
    assert b1["kind"] == "weekend_segment_start"
    assert b1["post_window_rows"] == 14 and b1["pre_window_rows_prev_day"] == 0
    assert b1["flushed_bid"] == 3 and b1["flushed_ask"] == 1
    assert b1["flushed_unfilled_dropped"] == 3 and b1["flushed_filled_kept"] == 1
    assert b2["kind"] == "stream_end"
    assert b2["flushed_unfilled_dropped"] == 2 and b2["flushed_filled_kept"] == 1
    day1 = pl.read_parquet(str(session / "day_1.parquet"))
    assert day1.height == 12
    assert day1["timestamp_ns"].min() == T0 + 5 * S_NS
    day2 = pl.read_parquet(str(session / "day_2.parquet"))
    assert day2.height == 3
    assert set(day2["is_holiday"].to_list()) == {1}
    kept = {(int(t), s) for t, s in zip(day2["timestamp_ns"].to_list(), day2["side"].to_list())}
    assert kept == {(DAY2_END - 200 * S_NS, "BID"), (DAY2_END - 200 * S_NS, "ASK"), (DAY2_END - 99 * S_NS, "BID")}
    day3 = pl.read_parquet(str(session / "day_3.parquet"))
    assert day3.height == 6
    kept3 = {(int(t), s) for t, s in zip(day3["timestamp_ns"].to_list(), day3["side"].to_list())}
    assert kept3 == {
        (SEAM2 + 7 * S_NS, "BID"), (SEAM2 + 7 * S_NS, "ASK"),
        (SEAM2 + 8 * S_NS, "BID"), (SEAM2 + 8 * S_NS, "ASK"),
        (SEAM2 + 9 * S_NS, "ASK"), (SEAM2 + 10 * S_NS, "BID"),
    }
    acc = pl.read_parquet(str(session / "accounting.parquet")).sort("day_index")
    assert acc["day_index"].to_list() == [1, 2, 3]
    assert acc["output_rows"].to_list() == [12, 3, 6]
