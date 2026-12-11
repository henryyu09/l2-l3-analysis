import polars as pl, json, glob
from pathlib import Path
from datetime import datetime, timezone

NEW_DIR = Path("results/new")
BASE_DIR = Path("results/baseline")
FILL_H = [100_000_000, 1_000_000_000, 5_000_000_000]
ADV_H = [10_000_000, 100_000_000, 1_000_000_000]

def load_new():
    frames=[]
    for f in sorted(NEW_DIR.glob("day_*.parquet")):
        df=pl.read_parquet(f)
        frames.append(df)
    cols=["timestamp_ns","side","trading_day"]+[f"filled_{h}ns" for h in FILL_H]+[f"toxic_{h}ns" for h in ADV_H]+[f"dmid_{h}ns" for h in ADV_H]
    return pl.concat([f.select(cols) for f in frames])
def load_base():
    frames=[]
    for f in sorted(BASE_DIR.glob("day_*.parquet"), key=lambda p:int(p.stem.split("_")[1])):
        idx=int(f.stem.split("_")[1])
        df=pl.read_parquet(f).with_columns(pl.lit("BID").alias("side"), pl.lit(idx).alias("base_day_idx"))
        frames.append(df)
    cols=["timestamp_ns","side","base_day_idx"]+[f"filled_{h}ns" for h in FILL_H]+[f"toxic_{h}ns" for h in ADV_H]+[f"dmid_{h}ns" for h in ADV_H]
    df=pl.concat([f.select(cols) for f in frames])
    dup=int(df.height-df.select("timestamp_ns").unique().height)
    print("base duplicate timestamp rows removed:", dup)
    return df.unique(subset=["timestamp_ns"], keep="first", maintain_order=True)

new=load_new(); base=load_base()
print("new rows", new.height, "base rows", base.height)
print("new by side/day:")
print(new.group_by(["trading_day","side"]).agg(pl.len().alias("n")).sort(["trading_day","side"]))
print("base by day_idx:")
print(base.group_by("base_day_idx").agg(pl.len().alias("n")).sort("base_day_idx"))

new_bid=new.filter(pl.col("side")=="BID")
joined=new_bid.join(base, on="timestamp_ns", how="inner", suffix="_base")
# after join: new filled cols keep names, base get _base suffix? polars join suffix applies to overlapping cols from right.
print("joined bid rows", joined.height)
print("joined columns sample", [c for c in joined.columns if "filled" in c][:12])

stats={}
def hf(h): return f"filled_{h}ns"
def ht(h): return f"toxic_{h}ns"
def hd(h): return f"dmid_{h}ns"

# Filled comparison per fill horizon, overall + per trading_day
filled_stats={}
for h in FILL_H:
    c=hf(h); cb=c+"_base"
    sub=joined.select(["trading_day", c, cb])
    def agg(df):
        n=df.height
        ch=df.filter(pl.col(c)!=pl.col(cb)).height
        up=df.filter((pl.col(cb)==0)&(pl.col(c)==1)).height
        dn=df.filter((pl.col(cb)==1)&(pl.col(c)==0)).height
        return {"n":n,"changed":ch,"pct":(100*ch/n if n else 0),"base0_new1":up,"base1_new0":dn}
    overall=agg(sub)
    per={}
    for td, g in sub.group_by("trading_day"):
        per[str(td[0] if isinstance(td,tuple) else td)]=agg(g)
    filled_stats[str(h)]={"overall":overall,"per_day":per}
    print("FILLED",h,overall)
    for k,v in sorted(per.items()): print("  day",k,v)

# Toxic / dmid among filled-in-both at 5s
fb5 = joined.filter((pl.col(hf(5_000_000_000))==1)&(pl.col(hf(5_000_000_000)+"_base")==1))
print("filled both 5s", fb5.height)
toxic_stats={}
for ah in ADV_H:
    tc=ht(ah); tcb=tc+"_base"; dc=hd(ah); dcb=dc+"_base"
    both=fb5.filter(pl.col(tc).is_not_null()&pl.col(tcb).is_not_null())
    def agg(df):
        n=df.height
        ch=df.filter(pl.col(tc)!=pl.col(tcb)).height
        flips=df.filter(pl.col(tc)!=pl.col(tcb))
        bnd = flips.filter(pl.col(dcb).is_not_null() & ((pl.col(dcb)+1.0).abs()<1e-9)).height if n else 0
        dsub=df.filter(pl.col(dc).is_not_null()&pl.col(dcb).is_not_null())
        if dsub.height:
            diff=(dsub[dc]-dsub[dcb]).abs()
            mad=float(diff.mean()); beyond=int((diff>1e-6).sum()); n_d=dsub.height
        else:
            mad=0.0; beyond=0; n_d=0
        return {"n_both_nonnull":n,"changed":ch,"pct":(100*ch/n if n else 0),
                "base_dmid_eq_minus1_among_flips":bnd,
                "n_dmid":n_d,"dmid_mean_abs_change":mad,"dmid_beyond_rounding_n":beyond,
                "dmid_beyond_rounding_pct":(100*beyond/n_d if n_d else 0)}
    overall=agg(both)
    null_new=int(fb5.filter(pl.col(tc).is_null()).height)
    null_base=int(fb5.filter(pl.col(tcb).is_null()).height)
    per={}
    for td,g in fb5.group_by("trading_day"):
        key=str(td[0] if isinstance(td,tuple) else td); per[key]=agg(g.filter(pl.col(tc).is_not_null()&pl.col(tcb).is_not_null()))
    toxic_stats[str(ah)]={"overall":overall,"per_day":per,
        "filledboth_n":fb5.height,"toxic_null_new":null_new,"toxic_null_base":null_base}
    print("TOXIC",ah,overall,"null_new",null_new,"null_base",null_base)
    for k,v in sorted(per.items()): print("  day",k,v)

# Presence categories
new_ts=set(new_bid["timestamp_ns"].to_list()); base_ts=set(base["timestamp_ns"].to_list())
both_ts=new_ts&base_ts; new_only=new_bid.filter(pl.col("timestamp_ns").is_in(list(new_ts-base_ts)))
base_only=base.filter(pl.col("timestamp_ns").is_in(list(base_ts-new_ts)))
print("bid ts new",len(new_ts),"base",len(base_ts),"both",len(both_ts),"new_only",new_only.height,"base_only",base_only.height)
def ns_to_dt(ns): return datetime.fromtimestamp(ns/1e9,tz=timezone.utc)
sun_start=int(datetime(2026,6,7,22,tzinfo=timezone.utc).timestamp()*1e9)
sun_end=int(datetime(2026,6,8,0,tzinfo=timezone.utc).timestamp()*1e9)
jun12_start=int(datetime(2026,6,11,22,tzinfo=timezone.utc).timestamp()*1e9)
newonly_sun=int(new_only.filter((pl.col("timestamp_ns")>=sun_start)&(pl.col("timestamp_ns")<sun_end)).height) if new_only.height else 0
newonly_jun12tail=int(new_only.filter(pl.col("timestamp_ns")>=jun12_start).height) if new_only.height else 0
print("new_only by trading_day:")
print(new_only.group_by("trading_day").agg(pl.len().alias("n")).sort("trading_day") if new_only.height else "none")
print("base_only by base_day_idx:")
print(base_only.group_by("base_day_idx").agg(pl.len().alias("n")).sort("base_day_idx") if base_only.height else "none")
print("new_only_sunday_evening_0607_22UTC_to_0608_00UTC",newonly_sun,"new_only_jun12_tail",newonly_jun12tail)

ask=new.filter(pl.col("side")=="ASK")
print("ask rows",ask.height); print(ask.group_by("trading_day").agg(pl.len().alias("n")).sort("trading_day"))

# Attribution slices
slice_stats={}
# toxic flips at base dmid==-1 already in toxic_stats; add filled flip direction share at 5s overall already.
# Sunday-evening segment filled change (new is_sunday_evening not loaded; use ts window for Jun8 sunday segment approx all sunday evenings: ts UTC Sun 22-24)
joined_ct = joined.with_columns(
  pl.col("timestamp_ns").cast(pl.Datetime("ns")).dt.convert_time_zone("America/Chicago").dt.weekday().alias("ct_weekday"),
  pl.col("timestamp_ns").cast(pl.Datetime("ns")).dt.convert_time_zone("America/Chicago").dt.hour().alias("ct_hour"))
# weekday: polars Mon=1..Sun=7
sun_eve = joined_ct.filter((pl.col("ct_weekday")==7)&(pl.col("ct_hour")>=17))
rest = joined_ct.filter(~((pl.col("ct_weekday")==7)&(pl.col("ct_hour")>=17)))
def flipagg(df,h):
    c=hf(h); cb=c+"_base"; n=df.height; ch=df.filter(pl.col(c)!=pl.col(cb)).height
    return {"n":n,"changed":ch,"pct":(100*ch/n if n else 0)}
slice_stats["sunday_evening_filled_5s"]=flipagg(sun_eve,5_000_000_000)
slice_stats["rest_filled_5s"]=flipagg(rest,5_000_000_000)
# within 5 min after 17CT open (events 17:00-17:05 CT any day) vs rest, filled 5s
near_open = joined_ct.filter((pl.col("ct_hour")==17))
# refined: minutes <5
joined_ct2 = joined.with_columns(
  pl.col("timestamp_ns").cast(pl.Datetime("ns")).dt.convert_time_zone("America/Chicago").dt.hour().alias("ct_hour"),
  pl.col("timestamp_ns").cast(pl.Datetime("ns")).dt.convert_time_zone("America/Chicago").dt.minute().alias("ct_min"))
near_open = joined_ct2.filter((pl.col("ct_hour")==17)&(pl.col("ct_min")<5))
slice_stats["first5min_after_17CT_filled_5s"]=flipagg(near_open,5_000_000_000)
slice_stats["first5min_after_17CT_filled_100ms"]=flipagg(near_open,100_000_000)
print("SLICES",slice_stats)

acc=pl.read_parquet(NEW_DIR/"accounting.parquet")
acc_tot={}
for c in acc.columns:
    if any(k in c for k in ["censored","flushed","spawned","completed"]):
        acc_tot[c]=int(acc[c].sum())
print("ACC_TOTALS",acc_tot)

out={"filled":filled_stats,"toxic":toxic_stats,
 "presence":{"new_bid_ts":len(new_ts),"base_bid_ts":len(base_ts),"both":len(both_ts),
   "new_only":int(new_only.height),"base_only":int(base_only.height),
   "new_only_sunday_20260607_22utc":newonly_sun,"new_only_jun12_tail":newonly_jun12tail,
   "new_only_by_day":{str(r["trading_day"]):r["n"] for r in (new_only.group_by("trading_day").agg(pl.len().alias("n")).sort("trading_day").iter_rows(named=True) if new_only.height else [])},
   "base_only_by_dayidx":{str(r["base_day_idx"]):r["n"] for r in (base_only.group_by("base_day_idx").agg(pl.len().alias("n")).sort("base_day_idx").iter_rows(named=True) if base_only.height else [])}},
 "ask_rows":int(ask.height),
 "filledboth_5s":int(fb5.height),
 "slices":slice_stats,
 "accounting_totals":acc_tot,
 "new_rows":int(new.height),"base_rows":int(base.height),"joined_bid":int(joined.height)}
Path("results/diff_stats.json").write_text(json.dumps(out,indent=1))
print("WROTE results/diff_stats.json")
