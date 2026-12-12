# ESU24 model comparison

## Rules set before fitting

Use the 1 s fill and 1 s adverse horizons only.
Exclude Sunday evening and retain holidays.
Use [Ticket 8 folds and train-only thresholds](esu24/evaluation_summary.json), every twentieth training row per day and side starting at zero, and all eligible validation rows.
Use validation only, not test or bear data.

1. Score no fill, benign fill and toxic fill in that order.
   Exclude fills with unknown toxicity from joint training, stage 2 and all paired validation scores.
   Product probabilities are `1-f`, `f*(1-t)` and `f*t`, where `f` predicts fill and `t` predicts toxicity given fill.
   Select multinomial LR only if its pooled three-class Brier is strictly below separate-side product LR.
   Histogram gradient boosting uses the product form for reference only.
2. Compare separate models of the selected form with one fit on BID and mirrored ASK training rows, without a side indicator.
   Select the lower pooled Brier, but choose pooling if the absolute difference is below 0.001.
3. Add 1 s and 5 s signed size flows at ranks 00 to 09 to the selected model and side treatment.
   Keep this block only if it strictly lowers Brier in at least two of three folds, combining both sides within each fold.

Brier is the row mean of the sum of three squared probability errors, without division by three.
Pool by row count, not by fold or side.
Also report binary Briers for any fill and for toxic fill versus all other outcomes.
The latter is not Ticket 8's conditional toxicity Brier.
Realized markout is the filled-row mean of `P(toxic fill) * (-side_sign * dmid_1000000000ns)` in tick quarters.
The sign is +1 for BID and -1 for ASK, so positive values denote adverse moves.
Markout is secondary and does not override Brier.

## Inputs and side symmetry

The [session](esu24_session/) has 42,692,887 rows across 63 trading days.
The three expanding training sets contain 30, 41 and 52 days.
Each fold skips a purge day and validates on the next ten days.
The [regimes](esu24/regime_by_day.csv) include no low-volatility validation days.
No model uses the regime or calendar labels as predictors.

Both LR forms use `qsim.models.LR` with train-only median imputation and standardization for each fit.
The three-class fit uses multinomial logistic regression with the default L-BFGS solver.
The binary boosting fits use `HistGradientBoostingClassifier` with seed 42, native missing values and otherwise default settings.
The second binary fit trains only on fills with known toxicity.

BID rows keep the original orientation.
For ASK, apply the following reflection to training and validation features in the pooled variant only.
Each range includes every rank at both endpoints, and `{side}` means both `bid` and `ask`.
The 95 baseline columns all have a defined reflection.
The model sees no side flag, so it cannot learn residual side asymmetry.
Benign and toxic labels already refer to the order side, so predicted classes do not swap.

| Columns | ASK treatment | Reason |
|---|---|---|
| `spread_tq`, `volatility_5s` | Keep | Width and standard deviation do not depend on direction. |
| `{side}_size_tq`, `{side}_sz_00` to `_09`, `{side}_ct_00` to `_09` | Swap sides | Quantities and counts move with each rank. |
| `{side}_px_missing_00` to `_09` | Swap sides | Absence moves with the rank. |
| `{side}_px_offset_01_tq` to `_09_tq` | Swap and negate | Rank price minus touch price changes sign. |
| `touch_dec_{side}_s`, `touch_inc_{side}_s`, `touch_churn_{side}`, `since_touch_change_{side}_ns` | Swap sides | Reflection preserves size changes and elapsed time. |
| `microprice_from_mid_tq`, `imbalance_10` | Negate | Both depend on bid minus ask size. |
| `midprice_delta_100000000ns`, `midprice_delta_1000000000ns`, `midprice_delta_5000000000ns` | Negate | Mid moves reverse direction. |
| `ofi_00_1s` to `ofi_09_1s`, `ofi_00_5s` to `ofi_09_5s` | Negate if pooled | Net signed flow changes sides. |

### Spawn-grid order flow imbalance

The parquets retain raw prices, sizes and counts at all ten ranks.
Use prices to determine whether a quote improves and sizes for the CKS contribution, not order counts.
Counts stay in the baseline.
Within a trading day and order side, compare consecutive eligible snapshots before the training stride.
For each book side and rank, take the new size on improvement, minus the old size on deterioration, or the size difference at an unchanged price.
Higher bids and lower asks count as improvements.
Subtract ask contributions from bid contributions and sum by the later timestamp in `(t - window, t]`.
A window without transitions or with an unknown contribution yields a missing feature.
This tests spawn-grid flow at F_LAST snapshots with a 100 ms minimum interval, not tick-level flow.
Changes between snapshots can cancel or go unseen.

## 1. Joint versus product

**Joint LR wins by 0.00013123 in pooled Brier.**
It wins on both sides overall and in folds 2 and 3 when combining sides.
Its weighted adverse move is slightly higher, by 0.000219 tick quarters.
That tradeoff does not change the primary decision.
The Brier gain is small and does not establish a useful conditional toxicity signal.

The [machine table](ticket9/scores.csv) reports every fold, side, pooled score and exclusion count.
All variants score 20,926,933 rows, including 5,646,320 fills.
No training fill after the stride lacked toxicity.
Five validation fills lacked toxicity, all ASK in fold 3.
The `train_rows` values for mirrored side rows show the contribution of that side to the shared fit.
The pooled training counts sum repeated uses of days in expanding folds, not unique observations.

| Model, separate sides | BID Brier | ASK Brier | Combined Brier | Fill Brier | Toxic-fill Brier | Markout |
|---|---:|---:|---:|---:|---:|---:|
| Product LR | 0.38985920 | 0.39713703 | 0.39349812 | 0.17240792 | 0.10884235 | 0.082603 |
| Joint LR | 0.38976684 | 0.39696692 | 0.39336689 | 0.17231809 | 0.10883435 | 0.082823 |
| Boosted product | 0.36244397 | 0.36916195 | 0.36580297 | 0.15393653 | 0.10450030 | 0.117060 |

| Fold | Product LR Brier | Joint LR Brier | Boosted product Brier |
|---|---:|---:|---:|
| 1 | 0.48251563 | 0.48252975 | 0.42957858 |
| 2 | 0.31015238 | 0.31001919 | 0.30110990 |
| 3 | 0.36159929 | 0.36129318 | 0.34750867 |

Boosting has lower Brier than either LR form in all folds but higher probability-weighted adverse moves overall.
It is a comparator only.
The weighted move depends on predicted probability levels and is not trading profit.

## 2. Mirrored versus separate joint LR

**Use one mirrored model.**
Its combined Brier is lower by 0.00053318, within the 0.001 tie margin.
The tie rule selects pooling, and the point estimate also favors it on each side in each fold.
Weighted adverse moves rise on BID and fall on ASK, with a small combined increase.

| Joint LR | BID Brier | ASK Brier | Combined Brier | Fill Brier | Toxic-fill Brier | Markout |
|---|---:|---:|---:|---:|---:|---:|
| Separate | 0.38976684 | 0.39696692 | 0.39336689 | 0.17231809 | 0.10883435 | 0.082823 |
| Mirrored | 0.38892232 | 0.39674510 | 0.39283371 | 0.17197045 | 0.10876432 | 0.083225 |

## 3. Spawn-grid OFI ablation

**Keep OFI.**
Adding the 20 flow features lowers paired Brier in two of three folds.
The largest improvement comes from fold 1, and both sides worsen in fold 3.
The pooled gain is 0.00064498, with slightly more probability weight on adverse moves.

| Fold, both sides | Without OFI | With OFI | Brier change | Markout without | Markout with |
|---|---:|---:|---:|---:|---:|
| 1 | 0.48148361 | 0.47961683 | -0.00186678 | 0.073658 | 0.074650 |
| 2 | 0.30982593 | 0.30967407 | -0.00015186 | 0.087340 | 0.087586 |
| 3 | 0.36107230 | 0.36146089 | +0.00038858 | 0.095378 | 0.094808 |
| All | 0.39283371 | 0.39218873 | -0.00064498 | 0.083225 | 0.083582 |

## Recommendation for Ticket 11

Use a single mirrored multinomial LR with the 95 baseline features and 20 spawn-grid OFI features.
Its BID and ASK Briers are 0.38838106 and 0.39599639.
Combined fill Brier is 0.17153523 and toxic-fill Brier is 0.10865589.
These paired validation comparisons do not establish calibration, correct the [high-volatility underprediction](esu24-regime-evaluation.md), or show performance in the missing low-volatility regime.
Selection and comparison use the same validation folds, so the scores are not independent estimates of future performance.

## Reproduction

From the repository root with the session parquets in place, run:

```sh
OMP_NUM_THREADS=5 OPENBLAS_NUM_THREADS=3 POLARS_MAX_THREADS=4 VECLIB_MAXIMUM_THREADS=4 .venv/bin/python -m scripts.ticket9_evaluate
```

The [trial registry](trial-registry.md#ticket-9---2026-12-12-utc) records the interrupted preflight and five completed configurations.
First-fold BID joint and boosted product fits took 36.61 s and 11.57 s.
The corresponding total projections were 3,597 s and 3,692 s, both below three hours.
The complete run took 2,497.47 s wall time including startup, with a peak memory footprint of 10.81 GB.
