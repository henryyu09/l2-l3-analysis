# Censor seam-affected rows from the per-file merged export and rebuild dataset9.
# Source (unchanged): results/new/day_1.parquet .. day_9.parquet (merged per-file approximation).
# Output: censored real files in results/dataset9/day_1.parquet .. day_9.parquet (symlinks replaced),
# rebuilt splits via qsim.dataset.build_dataset, and results/seam_censoring.json.
# Rule per UTC-midnight seam S (8 seams): drop rows timestamp in [S-6s, S+5s), extended post-seam to
# the first timestamp where both since_touch_change_bid_ns and since_touch_change_ask_ns are non-null
# if that is later. Union with explicit keys: seam-flushed origins, tail rows censored at stream end,
# and first head spawns forming same-side intervals <100ms across the seam.
# Weekend: drop unfilled flushed Friday origins (last 36 per side in file 20260605, filled_5s==0);
# filled flushed Friday rows keep (continuous reseed flushes them with the same values).
import json
from pathlib import Path
from datetime import datetime, timezone
import polars as pl

S_NS = 1_000_000_000
SEAMS = [
    (2026, 6, 2, '20260601', '20260602', 20260602),
    (2026, 6, 3, '20260602', '20260603', 20260603),
    (2026, 6, 4, '20260603', '20260604', 20260604),
    (2026, 6, 5, '20260604', '20260605', 20260605),
    (2026, 6, 8, '20260607', '20260608', 20260608),
    (2026, 6, 9, '20260608', '20260609', 20260609),
    (2026, 6, 10, '20260609', '20260610', 20260610),
    (2026, 6, 11, '20260610', '20260611', 20260611),
]
TD2IDX = {20260601: 1, 20260602: 2, 20260603: 3, 20260604: 4, 20260605: 5, 20260608: 6, 20260609: 7, 20260610: 8, 20260611: 9, 20260612: 10}
ADV = [10_000_000, 100_000_000, 1_000_000_000]
FILL = [100_000_000, 1_000_000_000, 5_000_000_000]

def seg_df(file, td):
    for f in sorted((Path('results/new_perfile') / file).glob('day_*.parquet')):
        df = pl.read_parquet(f)
        if df.height and int(df['trading_day'][0]) == td:
            return df
    raise SystemExit(f'no segment {file} td={td}')

def acc_row(file, td):
    acc = pl.read_parquet(Path('results/new_perfile') / file / 'accounting.parquet')
    rows = acc.filter(pl.col('trading_day') == td).to_dicts()
    assert len(rows) == 1
    return rows[0]

manifest = {'seams': [], 'weekend': {}, 'per_day': {}}
explicit_by_td = {td: set() for td in TD2IDX}
flushed_keys_by_td = {td: set() for td in TD2IDX}
weekend_keys = set()

for (y, mo, da, tailf, headf, td) in SEAMS:
    seam = int(datetime(y, mo, da, tzinfo=timezone.utc).timestamp() * 1e9)
    a = acc_row(tailf, td)
    tdf = seg_df(tailf, td)
    hdf = seg_df(headf, td)
    rec = {'seam_utc': datetime(y, mo, da, tzinfo=timezone.utc).isoformat(), 'seam_ns': seam, 'trading_day': td, 'tail_file': tailf, 'head_file': headf,
           'flushed_bid': int(a['labels_flushed_bid']), 'flushed_ask': int(a['labels_flushed_ask']),
           'stream_end_censored_checks': {str(h): int(a[f'censored_at_stream_end_{h}ns']) for h in ADV}}
    fkeys = set()
    for side, K in [('BID', int(a['labels_flushed_bid'])), ('ASK', int(a['labels_flushed_ask']))]:
        s = tdf.filter(pl.col('side') == side).sort('timestamp_ns')
        lastk = s.tail(K) if K else s.head(0)
        ks = {(int(t), side) for t in lastk['timestamp_ns'].to_list()}
        fkeys |= ks
        rec[f'flushed_{side}_min_offset_s'] = ((min(t for t, _ in ks) - seam) / 1e9) if ks else None
    rec['flushed_keys'] = len(fkeys)
    flushed_keys_by_td[td] |= fkeys
    explicit_by_td[td] |= fkeys
    # tail stream-end censored rows: filled at 5s with null toxic, per horizon (distinct union)
    ckeys = set()
    rec['censored_rows_per_horizon'] = {}
    for h in ADV:
        sub = tdf.filter((pl.col('filled_5000000000ns') == 1) & pl.col(f'toxic_{h}ns').is_null())
        rec['censored_rows_per_horizon'][str(h)] = int(sub.height)
        assert int(sub.height) == int(a[f'censored_at_stream_end_{h}ns']), (tailf, td, h, sub.height, a[f'censored_at_stream_end_{h}ns'])
        ckeys |= {(int(t), s) for t, s in zip(sub['timestamp_ns'].to_list(), sub['side'].to_list())}
    rec['censored_distinct_row_keys'] = len(ckeys)
    if ckeys:
        rec['censored_row_min_offset_s'] = (min(t for t, _ in ckeys) - seam) / 1e9
    explicit_by_td[td] |= ckeys
    # impossible timer pairs: last tail spawn vs first head spawn per side
    imp = []
    for side in ('BID', 'ASK'):
        tl = int(tdf.filter(pl.col('side') == side)['timestamp_ns'].max())
        hf = int(hdf.filter(pl.col('side') == side)['timestamp_ns'].min())
        iv = hf - tl
        rec[f'interval_ms_{side}'] = iv / 1e6
        if iv < 100_000_000:
            imp.append(side)
            explicit_by_td[td].add((hf, side))
    rec['impossible_pairs'] = len(imp)
    rec['impossible_sides'] = imp
    # since_touch_change extension from merged day frame
    m = pl.read_parquet(f"results/new/day_{TD2IDX[td]}.parquet", columns=['timestamp_ns', 'since_touch_change_bid_ns', 'since_touch_change_ask_ns'])
    post = m.filter(pl.col('timestamp_ns') >= seam).unique(subset=['timestamp_ns']).sort('timestamp_ns')
    firsts = {}
    for name, col in [('bid', 'since_touch_change_bid_ns'), ('ask', 'since_touch_change_ask_ns')]:
        nn = post.filter(pl.col(col).is_not_null())
        firsts[name] = int(nn['timestamp_ns'][0]) if nn.height else seam
    ext = max(firsts.values())
    rec['since_first_nonnull_offset_s'] = {k: (v - seam) / 1e9 for k, v in firsts.items()}
    rec['since_extension_end_offset_s'] = (ext - seam) / 1e9
    # book level cells differing between last tail snapshot row and first head snapshot row
    lvl = [f'{s}_{f}_{i:02d}' for s in ('bid', 'ask') for f in ('px', 'sz', 'ct') for i in range(10)]
    tlast = tdf.sort('timestamp_ns').tail(1).to_dicts()[0]
    hfirst = hdf.sort('timestamp_ns').head(1).to_dicts()[0]
    rec['book_level_cells_differ_last_tail_vs_first_head'] = sum(1 for c in lvl if tlast[c] != hfirst[c])
    rec['book_level_cells_total'] = len(lvl)
    rec['window_lo_offset_s'] = -6.0
    rec['window_hi_offset_s'] = max(5.0, (ext - seam) / 1e9)
    manifest['seams'].append(rec)
    print('SEAM', rec['seam_utc'], 'td', td, 'flushed', rec['flushed_keys'], 'imp', len(imp), 'censored_keys', len(ckeys))

# weekend Friday flushed origins

a5 = acc_row('20260605', 20260605)
df5 = seg_df('20260605', 20260605)
wk = {'flushed_bid': int(a5['labels_flushed_bid']), 'flushed_ask': int(a5['labels_flushed_ask']),
      'stream_end_censored_checks': {str(h): int(a5[f'censored_at_stream_end_{h}ns']) for h in ADV}}
for side, K in [('BID', int(a5['labels_flushed_bid'])), ('ASK', int(a5['labels_flushed_ask']))]:
    s = df5.filter(pl.col('side') == side).sort('timestamp_ns')
    lastk = s.tail(K)
    unfilled = lastk.filter(pl.col('filled_5000000000ns') == 0)
    filled = lastk.filter(pl.col('filled_5000000000ns') == 1)
    wk[f'{side}_flushed_unfilled_dropped'] = int(unfilled.height)
    wk[f'{side}_flushed_filled_kept'] = int(filled.height)
    ks = {(int(t), side) for t in unfilled['timestamp_ns'].to_list()}
    weekend_keys |= ks
    flushed_keys_by_td[20260605] |= {(int(t), side) for t in lastk['timestamp_ns'].to_list()}
wk['unfilled_keys_total'] = len(weekend_keys)
manifest['weekend'] = wk
print('WEEKEND', wk)

stage = Path('results/dataset9_censored_stage')
stage.mkdir(parents=True, exist_ok=True)
seam_by_td = {r['trading_day']: r for r in manifest['seams']}
total_dropped = 0
for idx in range(1, 10):
    df = pl.read_parquet(f'results/new/day_{idx}.parquet')
    td = int(df['trading_day'][0]) if df.height else None
    mask = pl.Series('drop', [False] * df.height)
    win_n = 0
    if td in seam_by_td:
        r = seam_by_td[td]
        lo = r['seam_ns'] - 6 * S_NS
        hi = r['seam_ns'] + int(r['window_hi_offset_s'] * S_NS)
        wmask = ((pl.col('timestamp_ns') >= lo) & (pl.col('timestamp_ns') < hi))
        win_n = int(df.select(wmask.sum()).item())
        mask = mask | df.select(wmask.alias('m'))['m']
    keys = set(df.select(['timestamp_ns', 'side']).iter_rows())
    exp_keys = {(int(t), s) for t, s in explicit_by_td.get(td, set()) if (int(t), s) in keys}
    wk_keys = {(int(t), s) for t, s in weekend_keys if (int(t), s) in keys} if td == 20260605 else set()
    exp_mask = pl.Series('exp', [(int(t), s) in exp_keys for t, s in zip(df['timestamp_ns'].to_list(), df['side'].to_list())])
    wk_mask = pl.Series('wk', [(int(t), s) in wk_keys for t, s in zip(df['timestamp_ns'].to_list(), df['side'].to_list())])
    only_exp = int((exp_mask & ~mask).sum())
    only_wk = int((wk_mask & ~mask & ~exp_mask).sum())
    mask = mask | exp_mask | wk_mask
    dropped = df.filter(mask)
    kept = df.filter(~mask)
    fd = {'trading_day': td, 'rows_before': int(df.height), 'rows_after': int(kept.height), 'dropped_total': int(dropped.height),
          'dropped_window': win_n, 'dropped_explicit_only': only_exp, 'dropped_weekend_only': only_wk,
          'dropped_bid': int(dropped.filter(pl.col('side') == 'BID').height), 'dropped_ask': int(dropped.filter(pl.col('side') == 'ASK').height),
          'dropped_fills': {}, 'dropped_censored_filled': {}, 'dropped_flushed_keys': 0}
    for side in ('BID', 'ASK'):
        for h in FILL:
            fd['dropped_fills'][f'{side}_{h}'] = int(dropped.filter((pl.col('side') == side) & (pl.col(f'filled_{h}ns') == 1)).height)
    for h in ADV:
        fd['dropped_censored_filled'][str(h)] = int(dropped.filter((pl.col('filled_5000000000ns') == 1) & pl.col(f'toxic_{h}ns').is_null()).height)
    fset = flushed_keys_by_td.get(td, set())
    fd['dropped_flushed_keys'] = int(sum(1 for t, s in zip(dropped['timestamp_ns'].to_list(), dropped['side'].to_list()) if (int(t), s) in fset))
    fd['dropped_flushed_bid'] = int(sum(1 for t, s in zip(dropped['timestamp_ns'].to_list(), dropped['side'].to_list()) if (int(t), s) in fset and s == 'BID'))
    fd['dropped_flushed_ask'] = int(sum(1 for t, s in zip(dropped['timestamp_ns'].to_list(), dropped['side'].to_list()) if (int(t), s) in fset and s == 'ASK'))
    manifest['per_day'][str(idx)] = fd
    total_dropped += int(dropped.height)
    kept.write_parquet(stage / f'day_{idx}.parquet')
    print('DAY', idx, td, fd)
# stage accounting keys for build_dataset (pre-censor merged accounting, first 9 rows)
acc9 = pl.read_parquet('results/new/accounting.parquet').filter(pl.col('day_index') <= 9)
acc9.write_parquet(stage / 'accounting.parquet')
manifest['total_dropped_dataset9'] = total_dropped
manifest['dataset9_rows_before'] = sum(v['rows_before'] for v in manifest['per_day'].values())
manifest['dataset9_rows_after'] = sum(v['rows_after'] for v in manifest['per_day'].values())
manifest['flushed_origins_at_8_seams'] = sum(r['flushed_keys'] for r in manifest['seams'])
manifest['impossible_pairs_total'] = sum(r['impossible_pairs'] for r in manifest['seams'])
manifest['stream_end_censored_checks_at_8_seams'] = {str(h): sum(r['stream_end_censored_checks'][str(h)] for r in manifest['seams']) for h in ADV}
Path('results/seam_censoring.json').write_text(json.dumps(manifest, indent=1))
print('TOTAL_DROPPED', total_dropped, 'before', manifest['dataset9_rows_before'], 'after', manifest['dataset9_rows_after'])
print('WROTE results/seam_censoring.json and stage', stage)
