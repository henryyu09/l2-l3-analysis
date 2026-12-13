"""Validate weekly replay and apply Ticket 5 seam rules one day at a time."""

from datetime import date
from time import monotonic

import polars as pl

from qsim.session import session_open_utc_ns
from scripts.esu24_censor import (FILL5, POST_S, PRE_S, S_NS, first_both_since_ts,
                                  flushed_filled_count, flushed_unfilled_keys)
from scripts.ticket12_pipeline import RAW, SESSION, configure, pipeline


def check_exits(row):
    completed = 0
    for side in ('bid', 'ask'):
        done = row[f'labels_expired_{side}'] + row[f'labels_flushed_{side}']
        spawned = done + row[f'auction_censored_{side}'] + row[f'reseeded_censored_{side}']
        if done != row[f'labels_completed_{side}'] or spawned != row[f'labels_spawned_{side}']:
            raise ValueError(f"Label exits disagree on {row['trading_day']} {side}")
        completed += done
    joined = completed - row['dropped_label_rows_no_feature']
    if joined != row['joined_rows'] or joined - row['dropped_joined_rows'] != row['output_rows']:
        raise ValueError(f"Join accounting disagrees on {row['trading_day']}")


def censor_day(frame, row, start=None, end=False, next_open=None):
    ts = frame['timestamp_ns']
    window = pl.Series([False] * len(frame))
    if start is not None:
        until = max(start + int(POST_S * S_NS), first_both_since_ts(frame, start))
        window |= (ts >= start) & (ts < until)
    if next_open is not None:
        window |= (ts >= next_open - int(PRE_S * S_NS)) & (ts < next_open)
    drop = window.clone()
    if end:
        origins = frame.select('timestamp_ns', 'side', FILL5)
        for side in ('BID', 'ASK'):
            keys = flushed_unfilled_keys(origins, row, side)
            retained = flushed_filled_count(origins, row, side)
            if len(keys) + retained != row[f'labels_flushed_{side.lower()}']:
                raise ValueError('Incomplete segment-end flush')
            if keys:
                drop |= (frame['side'] == side) & ts.is_in([t for t, _ in keys])
    return frame.filter(~drop), window.sum()


def main():
    started = monotonic()
    configure()
    segments = pipeline.segments()
    opens = [session_open_utc_ns(date.fromisoformat(seg['sunday'])) for seg in segments]
    SESSION.mkdir(exist_ok=True)
    accounting = []
    for i, seg in enumerate(segments):
        folder = RAW / f"seg{i:02d}_{seg['sunday']}"
        rows = pipeline.validated_accounting(seg, folder)
        if len(list(folder.glob('day_*.parquet'))) != len(rows):
            raise ValueError(f'Extra day file in {folder}')
        for j, row in enumerate(rows):
            check_exits(row)
            name = f"day_{row['day_index']}.parquet"
            frame = pl.read_parquet(folder / name)
            if frame['trading_day'].unique().to_list() != [row['trading_day']]:
                raise ValueError(f'Unexpected trading day in {name}')
            last = j == len(rows) - 1
            kept, window = censor_day(frame, row, opens[i] if j == 0 else None, last,
                                      opens[i + 1] if last and i + 1 < len(opens) else None)
            holiday = int(row['trading_day'] == 20250217)
            kept.with_columns(pl.lit(holiday).alias('is_holiday')).write_parquet(SESSION / name)
            after = pl.scan_parquet(SESSION / name).select(pl.len()).collect().item()
            if not after or after != len(kept):
                raise ValueError(f'Incomplete censored file: {name}')
            row.update(rows_before_censor=len(frame), seam_dropped=len(frame) - after,
                       window_dropped=window, output_rows=after, is_holiday=holiday)
            accounting.append(row)
            print(row['trading_day'], len(frame), window, row['seam_dropped'], after)
            del frame, kept
    acc = pl.DataFrame(accounting)
    if acc['trading_day'].n_unique() != 18 or len(acc) != 18:
        raise ValueError('Expected 18 distinct trading days')
    acc.write_parquet(SESSION / 'accounting.parquet')
    print(acc.select('^labels_.*$', '^auction_.*$', '^reseeded_.*$', 'input_events',
                     'dropped_label_rows_no_feature', 'rows_before_censor', 'seam_dropped',
                     'window_dropped', 'output_rows').sum().row(0, named=True))
    print('censor', monotonic() - started)


if __name__ == '__main__':
    main()
