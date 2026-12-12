# ESU24 both-side regime evaluation driver (Ticket 8, Phase C).
#
# Models: current baseline only. LR stage 1 fill and LR stage 2
# toxic on filled rows with non-null toxic outcome, per side per
# fold. Headline pair is fill 1s x adverse 1s. Exploratory pairs
# are fill 100ms x adverse 1s and fill 5s x adverse 1s, labeled
# exploratory in every output and in the trial registry.
# Brier score is primary. AUC never selects a model.
#
# Training rows use a deterministic every-20th-row stride per
# (trading day, side) over headline rows (Sunday evening excluded).
# Validation predictions use every validation row. The stride is
# a training thinning only and is logged in the registry notes.
# Stage masks require filled==1 and toxic non-null. Censored
# filled rows are counted and excluded from stage 2.

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, ".")

import numpy as np
import polars as pl

from qsim.dataset import model_feature_columns
from qsim.esu24_eval import (
    HOLIDAY_TRADING_DAYS,
    PURGE_GAP_NS,
    append_registry,
    assign_regime,
    assert_fold_day_order,
    assert_no_window_overlap,
    calendar_segment,
    compute_metrics,
    daily_realized_vol,
    make_folds,
    regime_thresholds,
    reliability_bins,
    trailing_realized_vol,
)
from qsim.models import LR

SESSION_DIR = Path("results/esu24_session")
OUT_DIR = Path("results/esu24")
REGISTRY = Path("results/trial-registry.md")
HEADLINE_FILL = 1_000_000_000
HEADLINE_ADV = 1_000_000_000
EXPLORATORY_FILLS = [100_000_000, 5_000_000_000]
TRAIN_STRIDE = 20
CHUNK_ROWS = 250_000

Q4_CRITERION = """Q4 swept-book anomaly repeat criterion (predeclared before computation).
Source definition: June 2026 days 8-9 backtest in docs/adr/q-score.md and the quartile/profile analysis in qsim/run_adverse.py. In June, filled rows sorted into quartiles by Q = P(fill) x (1-P(toxic)) had side-adjusted realized dmid at 1s means Q1 -0.225, Q2 -0.199, Q3 -0.181, Q4 -0.222 tick_quarters, with Q4 regressing to Q1/Q2 levels instead of continuing the Q1-Q3 improvement. The Q4 feature profile showed an ask-heavy book (imbalance_10 lower), recent upward mid momentum (midprice delta higher), and high bid touch churn in Q4 versus Q3.
Operational population for ESU24: headline validation rows only (Sunday evening excluded), filled at 1s with finite side-adjusted dmid at 1s, grouped within each (fold, side) validation filled set into Q quartiles by that fold-side model Q. Pooled verdict aggregates those fold-side quartile groups weighted by count, both sides pooled after side adjustment, with per-side tables beside it.
Repeat verdict requires all of: (1) pooled Q3 mean is the maximum of the four pooled quartile means, (2) pooled Q4 mean is below pooled Q3 mean, (3) pooled Q4 mean is at or below pooled Q2 mean, and (4) the 95 percent row-bootstrap confidence intervals for pooled Q3 and Q4 do not overlap, with Q4 below Q3. Bootstrap uses 2000 resamples with seed 42 on pooled filled rows within each quartile group, matching the original row bootstrap method. Row dependence is a known caveat from the research review (M4) and intervals are therefore optimistic. The Q3 versus Q4 feature profile is reported as supportive evidence and does not change the verdict. If any required clause fails, the verdict is no-repeat, with the failed clause named. A point-estimate regression with overlapping intervals is reported as no-repeat under this rule and described as inconclusive in prose.
"""


def day_paths():
    acc = pl.read_parquet(str(SESSION_DIR / "accounting.parquet")).sort("trading_day")
    mapping = {}
    for row in acc.to_dicts():
        mapping[int(row["trading_day"])] = SESSION_DIR / f"day_{int(row['day_index'])}.parquet"
    return acc, mapping


def feature_columns_for(path) -> list[str]:
    cols = list(pl.read_parquet_schema(str(path)).keys())
    skip = {"timestamp_ns", "day_index", "side", "trading_day", "is_sunday_evening", "is_holiday"}
    for name in cols:
        if name.startswith(("filled_", "toxic_", "dmid_")):
            skip.add(name)
    return model_feature_columns(cols, skip)


def load_train_side(paths_by_day, days, side, feature_cols):
    need = ["timestamp_ns", "side", "is_sunday_evening"] + feature_cols + [
        "filled_100000000ns", "filled_1000000000ns", "filled_5000000000ns", "toxic_1000000000ns",
    ]
    x_parts, lab = [], {"f100": [], "f1s": [], "f5s": [], "tox1s": []}
    for td in days:
        df = pl.read_parquet(str(paths_by_day[td]), columns=need)
        df = df.filter((pl.col("side") == side) & (pl.col("is_sunday_evening") == 0)).sort("timestamp_ns")
        df = df.with_row_index("idx").filter(pl.col("idx") % TRAIN_STRIDE == 0).drop("idx")
        x_parts.append(df.select(feature_cols).cast(pl.Float64).to_numpy().astype(np.float32))
        lab["f100"].append(df["filled_100000000ns"].to_numpy().astype(np.int8))
        lab["f1s"].append(df["filled_1000000000ns"].to_numpy().astype(np.int8))
        lab["f5s"].append(df["filled_5000000000ns"].to_numpy().astype(np.int8))
        lab["tox1s"].append(df["toxic_1000000000ns"].cast(pl.Float64).to_numpy())
        del df
    X = np.concatenate(x_parts) if x_parts else np.empty((0, len(feature_cols)), dtype=np.float32)
    labels = {k: np.concatenate(v) for k, v in lab.items()}
    return X, labels


def fit_lr(X, y):
    model = LR()
    model.fit(np.asarray(X, dtype=np.float64), np.asarray(y), feature_names=[])
    return model


def predict_chunked(model, X):
    return float32_to_float64_predict(model, X)


def float32_to_float64_predict(model, X):
    return model.predict_proba(np.asarray(X, dtype=np.float64))


def main():
    started_all = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    # Predeclare the Q4 criterion before any fold or Q4 computation.
    (OUT_DIR / "q4_criterion.md").write_text(Q4_CRITERION)
    print("WROTE results/esu24/q4_criterion.md (predeclared)", flush=True)
    acc, paths_by_day = day_paths()
    trading_days = sorted(paths_by_day)
    print(f"trading days: {len(trading_days)} from {trading_days[0]} to {trading_days[-1]}", flush=True)
    first_path = paths_by_day[trading_days[0]]
    feature_cols = feature_columns_for(first_path)
    print(f"feature columns: {len(feature_cols)}", flush=True)
    # Metadata pass: daily RV, min/max timestamps.
    rv_by_day, min_ts, max_ts = [], {}, {}
    for td in trading_days:
        df = pl.read_parquet(str(paths_by_day[td]), columns=["timestamp_ns", "midprice_tq"])
        min_ts[td] = int(df["timestamp_ns"].min())
        max_ts[td] = int(df["timestamp_ns"].max())
        uniq = df.unique(subset=["timestamp_ns"], keep="first").sort("timestamp_ns")
        rv_by_day.append(daily_realized_vol(uniq["midprice_tq"].cast(pl.Float64).to_numpy()))
        del df, uniq
    trailing = trailing_realized_vol(rv_by_day, window=5)
    trailing_by_day = dict(zip(trading_days, trailing))
    rv_by_day_map = dict(zip(trading_days, rv_by_day))
    folds = make_folds(trading_days, initial_train=30, purge_days=1, val_block=10)
    print(f"folds: {len(folds)}", flush=True)
    for fold in folds:
        assert_fold_day_order(fold["train_days"], fold["purge_days"], fold["val_days"])
        print(f"  fold{fold['fold_id']} train {fold['train_days'][0]}-{fold['train_days'][-1]} purge {fold['purge_days']} val {fold['val_days'][0]}-{fold['val_days'][-1]}", flush=True)
    headline_rows, exploratory_rows, sensitivity_rows = [], [], []
    reliability_rows, regime_rows = [], []
    pooled_predictions = {}
    q4_fold_side_rows = []
    q4_pooled_groups = {"BID": {i: [] for i in range(4)}, "ASK": {i: [] for i in range(4)}, "POOLED": {i: [] for i in range(4)}}
    profile_sums = {"BID": {"q3_sum": None, "q3_cnt": None, "q4_sum": None, "q4_cnt": None}, "ASK": {"q3_sum": None, "q3_cnt": None, "q4_sum": None, "q4_cnt": None}}
    fold_summaries = []
    for fold in folds:
        fold_id = fold["fold_id"]
        train_days, val_days = fold["train_days"], fold["val_days"]
        val_start = min(min_ts[d] for d in val_days)
        train_max = max(max_ts[d] for d in train_days)
        assert_no_window_overlap([train_max], val_start)
        thresholds = regime_thresholds(trailing_by_day, train_days)
        regime_by_val_day = {}
        for td in val_days:
            regime = assign_regime(trailing_by_day[td], thresholds)
            regime_by_val_day[td] = regime
            regime_rows.append({"fold": fold_id, "trading_day": td, "daily_rv_ticks": rv_by_day_map[td], "trailing_rv_ticks": trailing_by_day[td], "threshold_lo": thresholds[0], "threshold_hi": thresholds[1], "regime": regime, "calendar_segment": calendar_segment(td), "is_holiday": int(td in HOLIDAY_TRADING_DAYS)})
        fold_summaries.append({"fold": fold_id, "train_days": train_days, "purge_days": fold["purge_days"], "val_days": val_days, "threshold_lo": thresholds[0], "threshold_hi": thresholds[1], "purge_gap_ns": PURGE_GAP_NS, "train_max_ts": train_max, "val_min_ts": val_start})
        print(f"FOLD {fold_id} thresholds lo={thresholds[0]:.3f} hi={thresholds[1]:.3f} ticks", flush=True)
        for side in ("BID", "ASK"):
            t_side = time.time()
            X_train, lab = load_train_side(paths_by_day, train_days, side, feature_cols)
            print(f" fold{fold_id} {side} train stride rows={X_train.shape[0]}", flush=True)
            tox = lab["tox1s"]
            tox_ok = np.isfinite(tox)
            models = {}
            fit_start = time.monotonic()
            models["s1_head"] = fit_lr(X_train, lab["f1s"])
            if fold == folds[0] and side == "BID":
                fit_seconds = time.monotonic() - fit_start
                # Allow six full-size fits per side and 30 minutes for
                # loading, validation metrics and the row bootstrap.
                equivalents = 12 * sum(len(f["train_days"]) for f in folds) / len(train_days)
                projected = fit_seconds * equivalents + 1800
                print(f"FIRST_FIT {fit_seconds:.2f}s projected={projected:.1f}s", flush=True)
                if projected > 3 * 3600:
                    raise SystemExit("Phase C projection exceeds 3 hours")
            models["s1_f100"] = fit_lr(X_train, lab["f100"])
            models["s1_f5s"] = fit_lr(X_train, lab["f5s"])
            for key, fkey in (("s2_head", "f1s"), ("s2_f100", "f100"), ("s2_f5s", "f5s")):
                mask = (lab[fkey] == 1) & tox_ok
                models[key] = fit_lr(X_train[mask], tox[mask].astype(int))
                censored = int((lab[fkey] == 1).sum() - mask.sum())
                print(f"  {key} train usable={int(mask.sum())} censored_filled_excluded={censored}", flush=True)
            del X_train, lab, tox, tox_ok
            # Validation pass, side by side, chunked prediction.
            store = {k: [] for k in ("f100", "f1s", "f5s", "tox", "dmid", "p_s1_head", "p_s1_f100", "p_s1_f5s", "p_s2_head", "p_s2_f100", "p_s2_f5s", "sunday", "holiday", "td", "regime_code")}
            filled_x_parts, filled_q_parts, filled_adj_parts = [], [], []
            regime_code_map = {"low": 0, "mid": 1, "high": 2, None: -1}
            val_censored = {"f1s": 0, "f100": 0, "f5s": 0}
            for td in val_days:
                need = ["timestamp_ns", "side", "is_sunday_evening", "is_holiday", "trading_day"] + feature_cols + ["filled_100000000ns", "filled_1000000000ns", "filled_5000000000ns", "toxic_1000000000ns", "dmid_1000000000ns"]
                df = pl.read_parquet(str(paths_by_day[td]), columns=need).filter(pl.col("side") == side).sort("timestamp_ns")
                n = df.height
                for start in range(0, n, CHUNK_ROWS):
                    chunk = df.slice(start, CHUNK_ROWS)
                    if chunk.height == 0:
                        continue
                    Xc = chunk.select(feature_cols).cast(pl.Float64).to_numpy()
                    store["p_s1_head"].append(models["s1_head"].predict_proba(Xc))
                    store["p_s1_f100"].append(models["s1_f100"].predict_proba(Xc))
                    store["p_s1_f5s"].append(models["s1_f5s"].predict_proba(Xc))
                    p_tox_head = models["s2_head"].predict_proba(Xc)
                    store["p_s2_head"].append(p_tox_head)
                    store["p_s2_f100"].append(models["s2_f100"].predict_proba(Xc))
                    store["p_s2_f5s"].append(models["s2_f5s"].predict_proba(Xc))
                    store["f100"].append(chunk["filled_100000000ns"].to_numpy().astype(np.int8))
                    store["f1s"].append(chunk["filled_1000000000ns"].to_numpy().astype(np.int8))
                    store["f5s"].append(chunk["filled_5000000000ns"].to_numpy().astype(np.int8))
                    store["tox"].append(chunk["toxic_1000000000ns"].cast(pl.Float64).to_numpy())
                    store["dmid"].append(chunk["dmid_1000000000ns"].cast(pl.Float64).to_numpy())
                    store["sunday"].append(chunk["is_sunday_evening"].to_numpy().astype(np.int8))
                    store["holiday"].append(chunk["is_holiday"].to_numpy().astype(np.int8))
                    store["td"].append(chunk["trading_day"].to_numpy().astype(np.int32))
                    rc = regime_code_map[regime_by_val_day[td]]
                    store["regime_code"].append(np.full(chunk.height, rc, dtype=np.int8))
                    f1 = chunk["filled_1000000000ns"].to_numpy() == 1
                    if f1.any():
                        adj = chunk["dmid_1000000000ns"].cast(pl.Float64).to_numpy().copy()
                        if side == "ASK":
                            adj = -adj
                        q_chunk = store["p_s1_head"][-1] * (1.0 - p_tox_head)
                        sun_chunk = chunk["is_sunday_evening"].to_numpy() == 0
                        keep = f1 & sun_chunk & np.isfinite(adj)
                        if keep.any():
                            filled_x_parts.append(Xc[keep].astype(np.float32))
                            filled_q_parts.append(q_chunk[keep])
                            filled_adj_parts.append(adj[keep])
                del df
            del models
            arr = {k: np.concatenate(v) if v else np.array([]) for k, v in store.items()}
            del store
            tox_ok_all = np.isfinite(arr["tox"])
            for fname, fkey in (("f1s", "f1s"), ("f100", "f100"), ("f5s", "f5s")):
                val_censored[fname] = int(((arr[fkey] == 1) & ~tox_ok_all).sum())
            print(f"  val rows side={arr['f1s'].size} censored_filled_tox1s={val_censored}", flush=True)
            def subset_mask(filter_name, regime_name=None, base=None):
                if filter_name == "headline":
                    m = arr["sunday"] == 0
                elif filter_name == "sunday_included":
                    m = np.ones(arr["sunday"].shape, dtype=bool)
                elif filter_name == "holiday_without":
                    m = (arr["sunday"] == 0) & (arr["holiday"] == 0)
                else:
                    raise ValueError(filter_name)
                if base is not None:
                    m = m & base
                if regime_name is not None:
                    code = {"low": 0, "mid": 1, "high": 2}[regime_name]
                    m = m & (arr["regime_code"] == code)
                return m
            def record_metrics(target_rows, y, p, mask, fold_id, side, stage, fill_s, adv_s, exploratory, filter_name, regime_name):
                observed, predicted = y[mask], p[mask]
                mm = compute_metrics(observed, predicted)
                regime = regime_name or "all"
                if filter_name == "headline":
                    for b in reliability_bins(observed, predicted):
                        reliability_rows.append({"fold": fold_id, "side": side, "stage": stage, "fill_horizon_s": fill_s, "exploratory": int(exploratory), "regime": regime, **b})
                    if not exploratory:
                        # Pool only labels and probabilities, never validation features.
                        pooled_predictions.setdefault((side, stage, regime), []).append(
                            (observed.astype(np.int8), predicted)
                        )
                row = {"fold": fold_id, "side": side, "stage": stage, "fill_horizon_s": fill_s, "adverse_horizon_s": adv_s, "filter": filter_name, "regime": regime_name if regime_name else "all", "exploratory": int(exploratory), "censored_filled": 0, **mm}
                target_rows.append(row)
                return row
            registry_entries = []
            # Stage 1 headline and exploratory, per regime and overall.
            for stage_key, ykey, pkey, fill_s, exploratory in (
                ("stage1", "f1s", "p_s1_head", 1.0, False),
                ("stage1", "f100", "p_s1_f100", 0.1, True),
                ("stage1", "f5s", "p_s1_f5s", 5.0, True),
            ):
                y = arr[ykey].astype(float)
                p = arr[pkey]
                dest = exploratory_rows if exploratory else headline_rows
                overall = record_metrics(dest, y, p, subset_mask("headline"), fold_id, side, stage_key, fill_s, None, exploratory, "headline", None)
                if not exploratory:
                    registry_entries.append({"fold": fold_id, "side": side, "stage": stage_key, "fill_horizon_s": fill_s, "adverse_horizon_s": None, "model": "lr", "filter": "headline", "outcome_brier": overall["brier"], "notes": f"train stride {TRAIN_STRIDE} val days {val_days[0]}-{val_days[-1]} censored_filled_tox1s_at_1s={val_censored['f1s']}"})
                else:
                    registry_entries.append({"fold": fold_id, "side": side, "stage": stage_key, "fill_horizon_s": fill_s, "adverse_horizon_s": None, "model": "lr", "filter": "headline_exploratory", "outcome_brier": overall["brier"], "notes": f"exploratory train stride {TRAIN_STRIDE}"})
                for regime_name in ("low", "mid", "high"):
                    record_metrics(dest, y, p, subset_mask("headline", regime_name), fold_id, side, stage_key, fill_s, None, exploratory, "headline", regime_name)
                for filt in ("sunday_included", "holiday_without"):
                    r = record_metrics(sensitivity_rows, y, p, subset_mask(filt), fold_id, side, stage_key, fill_s, None, exploratory, filt, None)
                    registry_entries.append({"fold": fold_id, "side": side, "stage": stage_key, "fill_horizon_s": fill_s, "adverse_horizon_s": None, "model": "lr", "filter": filt + ("_exploratory" if exploratory else ""), "outcome_brier": r["brier"], "notes": f"sensitivity same fold model predictions train stride {TRAIN_STRIDE}"})
            # Stage 2 headline and exploratory.
            for stage_key, fkey, pkey, fill_s, exploratory in (
                ("stage2", "f1s", "p_s2_head", 1.0, False),
                ("stage2", "f100", "p_s2_f100", 0.1, True),
                ("stage2", "f5s", "p_s2_f5s", 5.0, True),
            ):
                base = (arr[fkey] == 1) & tox_ok_all
                y = np.where(tox_ok_all, arr["tox"], 0.0)
                p = arr[pkey]
                dest = exploratory_rows if exploratory else headline_rows
                overall = record_metrics(dest, y, p, subset_mask("headline", None, base), fold_id, side, stage_key, fill_s, 1.0, exploratory, "headline", None)
                censored_mask = (arr[fkey] == 1) & ~tox_ok_all
                overall["censored_filled"] = int(subset_mask("headline", None, censored_mask).sum())
                filt_name = "headline_exploratory" if exploratory else "headline"
                registry_entries.append({"fold": fold_id, "side": side, "stage": stage_key, "fill_horizon_s": fill_s, "adverse_horizon_s": 1.0, "model": "lr", "filter": filt_name, "outcome_brier": overall["brier"], "notes": f"censored_filled_excluded={overall['censored_filled']} train stride {TRAIN_STRIDE}"})
                for regime_name in ("low", "mid", "high"):
                    rr = record_metrics(dest, y, p, subset_mask("headline", regime_name, base), fold_id, side, stage_key, fill_s, 1.0, exploratory, "headline", regime_name)
                    rr["censored_filled"] = int(subset_mask("headline", regime_name, censored_mask).sum())
                for filt in ("sunday_included", "holiday_without"):
                    r = record_metrics(sensitivity_rows, y, p, subset_mask(filt, None, base), fold_id, side, stage_key, fill_s, 1.0, exploratory, filt, None)
                    r["censored_filled"] = int(subset_mask(filt, None, censored_mask).sum())
                    registry_entries.append({"fold": fold_id, "side": side, "stage": stage_key, "fill_horizon_s": fill_s, "adverse_horizon_s": 1.0, "model": "lr", "filter": filt + ("_exploratory" if exploratory else ""), "outcome_brier": r["brier"], "notes": f"sensitivity same fold model predictions train stride {TRAIN_STRIDE}"})
            for entry in registry_entries:
                if entry["filter"] == "headline":
                    print(f"  {entry['stage']} headline Brier={entry['outcome_brier']}", flush=True)
            append_registry(REGISTRY, registry_entries)
            print(f"  registry appended {len(registry_entries)} entries", flush=True)
            # Q4 within fold-side filled headline rows.
            if filled_q_parts:
                q_all = np.concatenate(filled_q_parts)
                adj_all = np.concatenate(filled_adj_parts)
                x_all = np.concatenate(filled_x_parts)
                order = np.argsort(q_all, kind="stable")
                labels_q = np.full(q_all.shape, -1, dtype=int)
                n_f = q_all.size
                for qi in range(4):
                    labels_q[order[qi * n_f // 4:(qi + 1) * n_f // 4]] = qi
                for qi in range(4):
                    vals = adj_all[labels_q == qi]
                    q4_fold_side_rows.append({"fold": fold_id, "side": side, "quartile": qi + 1, "n_filled": int(vals.size), "mean_adj_dmid_tq": float(vals.mean()) if vals.size else float("nan")})
                    q4_pooled_groups[side][qi].append(vals)
                    q4_pooled_groups["POOLED"][qi].append(vals)
                for label_qi, key_prefix in ((2, "q3"), (3, "q4")):
                    Xg = x_all[labels_q == label_qi].astype(float)
                    cnt = np.isfinite(Xg).sum(axis=0)
                    ssum = np.nansum(np.where(np.isfinite(Xg), Xg, 0.0), axis=0)
                    agg = profile_sums[side]
                    if agg[f"{key_prefix}_sum"] is None:
                        agg[f"{key_prefix}_sum"], agg[f"{key_prefix}_cnt"] = ssum, cnt
                    else:
                        agg[f"{key_prefix}_sum"] += ssum
                        agg[f"{key_prefix}_cnt"] += cnt
                    del Xg
                del q_all, adj_all, x_all, filled_x_parts, filled_q_parts, filled_adj_parts
            del arr
            print(f" fold{fold_id} {side} done wall_side={time.time() - t_side:.1f}s", flush=True)
    pooled_rows = []
    for (side, stage, regime), parts in pooled_predictions.items():
        observed, predicted = (np.concatenate(column) for column in zip(*parts))
        metrics = compute_metrics(observed, predicted)
        pooled_rows.append({"side": side, "stage": stage, "regime": regime, **metrics})
    pl.DataFrame(pooled_rows).write_csv(OUT_DIR / "metrics_pooled.csv")
    del pooled_predictions
    # Q4 pooled bootstrap and verdict.
    rng = np.random.default_rng(42)
    pooled_q4 = {}
    for group_name in ("BID", "ASK", "POOLED"):
        means, cis = [], []
        for qi in range(4):
            vals = np.concatenate(q4_pooled_groups[group_name][qi]) if q4_pooled_groups[group_name][qi] else np.array([])
            if vals.size == 0:
                means.append(float("nan")); cis.append((float("nan"), float("nan"))); continue
            boot = np.array([vals[rng.integers(0, vals.size, size=vals.size)].mean() for _ in range(2000)])
            means.append(float(vals.mean()))
            cis.append((float(np.percentile(boot, 2.5)), float(np.percentile(boot, 97.5))))
        pooled_q4[group_name] = {"means": means, "cis": cis, "counts": [int(np.concatenate(q4_pooled_groups[group_name][i]).size) if q4_pooled_groups[group_name][i] else 0 for i in range(4)]}
    pm = pooled_q4["POOLED"]["means"]
    pci = pooled_q4["POOLED"]["cis"]
    clauses = {
        "q3_is_max": bool(pm[2] >= max(pm)),
        "q4_below_q3": bool(pm[3] < pm[2]),
        "q4_at_or_below_q2": bool(pm[3] <= pm[1]),
        "ci_nonoverlap_q4_below_q3": bool(pci[3][1] < pci[2][0]),
    }
    verdict_repeat = bool(all(clauses.values()))
    profile_rows = []
    for side in ("BID", "ASK"):
        agg = profile_sums[side]
        if agg["q3_sum"] is None:
            continue
        q3_mean = agg["q3_sum"] / np.maximum(agg["q3_cnt"], 1)
        q4_mean = agg["q4_sum"] / np.maximum(agg["q4_cnt"], 1)
        for j, fname in enumerate(feature_cols):
            profile_rows.append({"side": side, "feature": fname, "q3_mean": float(q3_mean[j]), "q3_n": int(agg["q3_cnt"][j]), "q4_mean": float(q4_mean[j]), "q4_n": int(agg["q4_cnt"][j]), "diff_q4_minus_q3": float(q4_mean[j] - q3_mean[j])})
    pl.DataFrame(headline_rows).write_csv(str(OUT_DIR / "metrics_headline.csv"))
    pl.DataFrame(exploratory_rows).write_csv(str(OUT_DIR / "metrics_exploratory.csv"))
    pl.DataFrame(sensitivity_rows).write_csv(str(OUT_DIR / "metrics_sensitivity.csv"))
    pl.DataFrame(reliability_rows).write_csv(str(OUT_DIR / "reliability_bins.csv"))
    pl.DataFrame(regime_rows).write_csv(str(OUT_DIR / "regime_by_day.csv"))
    pl.DataFrame(q4_fold_side_rows).write_csv(str(OUT_DIR / "q4_by_fold_side.csv"))
    pl.DataFrame(profile_rows).write_csv(str(OUT_DIR / "q4_profile.csv"))
    summary = {
        "feature_columns": feature_cols,
        "train_stride": TRAIN_STRIDE,
        "folds": fold_summaries,
        "q4_pooled": pooled_q4,
        "q4_clauses": clauses,
        "q4_verdict_repeat": verdict_repeat,
        "wall_seconds": time.time() - started_all,
        "trading_days": trading_days,
        "daily_rv_ticks": rv_by_day_map,
        "trailing_rv_ticks": {d: v if np.isfinite(v) else None for d, v in trailing_by_day.items()},
    }
    (OUT_DIR / "evaluation_summary.json").write_text(json.dumps(summary, indent=1, default=str))
    print(f"Q4 pooled means {pm}")
    print(f"Q4 clauses {clauses} repeat={verdict_repeat}")
    print(f"EVALUATE_DONE wall={time.time() - started_all:.1f}s")


if __name__ == "__main__":
    main()
