# Invariant checks adapted to the censored dataset9 build in results/dataset9/.
# Reference accounting is the pre-censor merged accounting in results/new/accounting.parquet.
# results/seam_censoring.json supplies dropped-row counts per day. Identities that still refer
# to the uncensored export (snapshot chain, feature chain, pre-join censored sums) are checked
# on results/new by results/invariant-check.txt and are marked NOT_APPLICABLE here.
import json
from pathlib import Path
from datetime import datetime, timezone
import polars as pl

man = json.loads(Path('results/seam_censoring.json').read_text())
acc = pl.read_parquet('results/new/accounting.parquet').sort('day_index')
S = 1_000_000_000
lines = []
np_=nf=0
def chk(name, cond, detail=''):
    global np_, nf
    lines.append(('PASS ' if cond else 'FAIL ') + name + ' ' + detail)
    if cond: np_+=1
    else: nf+=1
    return cond
allok=True
perday=man['per_day']
for row in acc.filter(pl.col('day_index')<=9).iter_rows(named=True):
    di=row['day_index']; td=row['trading_day']; p=f'day_{di} td={td}'
    fd=perday[str(di)]
    df=pl.read_parquet(f'results/dataset9/day_{di}.parquet')
    uniq=df.select(['timestamp_ns','side']).unique().height
    allok&=chk(p+' unique_timestamp_side', uniq==df.height, f'rows={df.height} uniq={uniq}')
    allok&=chk(p+' rows_eq_accounting_output_minus_dropped', df.height==row['output_rows']-fd['dropped_total'], f"file={df.height} acc_output={row['output_rows']} dropped={fd['dropped_total']}")
    for side,lab in (('BID','bid'),('ASK','ask')):
        rows_side=int(df.filter(pl.col('side')==side).height)
        drop_side=fd['dropped_bid'] if side=='BID' else fd['dropped_ask']
        lhs=row[f'labels_spawned_{lab}']
        rhs=rows_side+drop_side+row[f' auction_censored_{lab}']+row[f'reseeded_censored_{lab}'] if False else rows_side+drop_side+row[f' auction_censored_{lab}'.strip()]+row[f'reseeded_censored_{lab}']
        allok&=chk(p+f' spawned_{side}_adapted', lhs==rhs, f'spawned={lhs} file_rows={rows_side}+dropped={drop_side}+auction={row[f"auction_censored_{lab}"]}+reseeded={row[f"reseeded_censored_{lab}"]}')
        drop_flush=fd['dropped_flushed_bid'] if side=='BID' else fd['dropped_flushed_ask']
        allok&=chk(p+f' expired_plus_flushed_minus_all_dropped_{side}', row[f'labels_expired_{lab}']+row[f'labels_flushed_{lab}']-drop_side==rows_side, f"expired={row[f'labels_expired_{lab}']} flushed={row[f'labels_flushed_{lab}']} dropped_total_side={drop_side} dropped_flushed_subset={drop_flush} file_rows={rows_side}")
    for side,lab in (('BID','bid'),('ASK','ask')):
        for h in (100000000,1000000000,5000000000):
            cnt=int(df.filter((pl.col('side')==side)&(pl.col(f'filled_{h}ns')==1)).height)
            exp=row[f'fills_{lab}_{h}ns']-fd['dropped_fills'][f'{side}_{h}']
            allok&=chk(p+f' fills_{lab}_{h}ns_adapted', cnt==exp, f'file={cnt} acc_minus_dropped={exp}')
    for ah in (10000000,100000000,1000000000):
        cnt=int(df.filter((pl.col('filled_5000000000ns')==1)&pl.col(f'toxic_{ah}ns').is_null()).height)
        exp=row[f'censored_filled_{ah}ns']-fd['dropped_censored_filled'][str(ah)]
        allok&=chk(p+f' censored_filled_{ah}ns_adapted', cnt==exp, f'file={cnt} acc_minus_dropped={exp}')
    bad=0
    for ah in (10000000,100000000,1000000000):
        bad+=int(df.filter((pl.col('filled_5000000000ns')==0)&pl.col(f'toxic_{ah}ns').is_not_null()).height)
        bad+=int(df.filter((pl.col('filled_5000000000ns')==0)&pl.col(f'dmid_{ah}ns').is_not_null()).height)
    allok&=chk(p+' unfilled_rows_have_null_toxic_dmid', bad==0, f'violations={bad}')
    lines.append(f'NOT_APPLICABLE {p} snapshot_chain feature_chain prejoin_censored_sums refer_to_uncensored_export_accounting')
# seam window absence: no row remains in any censored midnight window, and same-side intervals across seams are >=100ms in kept rows
for sr in man['seams']:
    td=sr['trading_day']; seam=sr['seam_ns']
    di=[k for k,v in perday.items() if v['trading_day']==td][0]
    df=pl.read_parquet(f'results/dataset9/day_{di}.parquet', columns=['timestamp_ns','side'])
    lo=seam-6*S; hi=seam+int(sr['window_hi_offset_s']*S)
    n=int(df.filter((pl.col('timestamp_ns')>=lo)&(pl.col('timestamp_ns')<hi)).height)
    allok&=chk(f'seam {sr["seam_utc"]} td={td} no_kept_rows_in_window', n==0, f'rows_in_window={n}')
    for side in ('BID','ASK'):
        ts=df.filter(pl.col('side')==side)['timestamp_ns'].sort().to_list()
        pre=[t for t in ts if t<seam]; post=[t for t in ts if t>=seam]
        if pre and post:
            iv=post[0]-pre[-1]
            allok&=chk(f'seam {sr["seam_utc"]} {side} kept_interval_across_seam_ge_100ms', iv>=100_000_000, f'interval_ms={iv/1e6}')
# split reconciliation
def h(f): return pl.read_parquet(f, columns=['timestamp_ns']).height
train=h('results/dataset9/train.parquet'); val=h('results/dataset9/val.parquet'); t8=h('results/dataset9/test_day_8.parquet'); t9=h('results/dataset9/test_day_9.parquet')
dayrows={int(k):v['rows_after'] for k,v in perday.items()}
allok&=chk('split_train_eq_days1_6', train==sum(dayrows[i] for i in range(1,7)), f'train={train} days1_6={sum(dayrows[i] for i in range(1,7))}')
allok&=chk('split_val_eq_day7', val==dayrows[7], f'val={val} day7={dayrows[7]}')
allok&=chk('split_test8_eq_day8', t8==dayrows[8], f'test_day_8={t8} day8={dayrows[8]}')
allok&=chk('split_test9_eq_day9', t9==dayrows[9], f'test_day_9={t9} day9={dayrows[9]}')
allok&=chk('split_total_eq_censored_day_total', train+val+t8+t9==sum(dayrows.values()), f'splits={train+val+t8+t9} days={sum(dayrows.values())} uncensored={man["dataset9_rows_before"]} dropped={man["total_dropped_dataset9"]}')
lines.append(f'SUMMARY PASS={np_} FAIL={nf}')
lines.append('ALL_OK '+str(allok and nf==0))
Path('results/invariant-check-censored.txt').write_text(chr(10).join(lines)+chr(10))
print(chr(10).join(lines))
print('ALL_OK', allok and nf==0, 'PASS', np_, 'FAIL', nf)
