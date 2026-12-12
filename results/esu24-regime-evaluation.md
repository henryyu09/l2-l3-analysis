# ESU24 regime evaluation

## Headline results

Fill predictions beat the constant validation base rate on both sides, but underestimated fills in high volatility by about 10 percentage points.
Toxicity predictions barely separated outcomes and did not consistently beat the base rate.
The Q4 anomaly did not repeat.

The [pooled table](esu24/metrics_pooled.csv) scores concatenated held-out predictions, not averages of fold AUCs or calibration coefficients.
The reference Brier uses the observed rate in each row as a constant prediction, not a deployable forecast.
The calibration fit regresses the outcome on the predicted log odds, with ideal slope 1 and intercept 0.

| Target | Side | Regime | N | Brier | Reference Brier | AUC | Slope | Intercept |
|---|---|---|---:|---:|---:|---:|---:|---:|
| Fill | BID | all | 10,463,450 | 0.171085 | 0.195471 | 0.743315 | 0.921034 | 0.290609 |
| Fill | BID | mid | 4,394,455 | 0.146678 | 0.177049 | 0.778587 | 1.165539 | 0.193440 |
| Fill | BID | high | 6,068,995 | 0.188757 | 0.207140 | 0.737779 | 0.878969 | 0.481669 |
| Toxicity | BID | all | 2,788,365 | 0.250044 | 0.249850 | 0.512099 | 0.028005 | -0.048361 |
| Toxicity | BID | mid | 1,010,312 | 0.249749 | 0.249768 | 0.512810 | 0.343645 | -0.046121 |
| Toxicity | BID | high | 1,778,053 | 0.250212 | 0.249888 | 0.511546 | 0.017909 | -0.042065 |
| Fill | ASK | all | 10,463,488 | 0.173731 | 0.198533 | 0.741980 | 0.904832 | 0.279725 |
| Fill | ASK | mid | 4,394,478 | 0.147468 | 0.178659 | 0.779245 | 1.179711 | 0.188073 |
| Fill | ASK | high | 6,069,010 | 0.192748 | 0.210903 | 0.736872 | 0.854188 | 0.473711 |
| Toxicity | ASK | all | 2,857,955 | 0.249933 | 0.249981 | 0.516071 | 0.138097 | -0.015968 |
| Toxicity | ASK | mid | 1,023,479 | 0.249704 | 0.249992 | 0.522097 | 0.909109 | 0.036089 |
| Toxicity | ASK | high | 1,834,476 | 0.250060 | 0.249931 | 0.514954 | 0.085549 | -0.033332 |

No validation day qualified as low, so all four low-regime estimates are unavailable, not zero.
Fold 1 contained 10 high days, fold 2 had 3 high and 7 mid days, and fold 3 had 7 mid and 3 high days.
Regime differences can therefore also reflect differences between folds.
The [fold metrics](esu24/metrics_headline.csv) include log loss, PR-AUC (average precision), calibration and censored counts.
The [reliability table](esu24/reliability_bins.csv) reports counts, mean predictions and observed rates in ten equal-width probability bins per fold, side, stage, horizon and regime.
Empty cells retain count zero and undefined metrics.
Across high days the model predicted 19.32% BID and 19.76% ASK fills, against 29.30% and 30.23% observed.
Across mid days the predictions were 22.62% and 23.15%, against 22.99% and 23.29% observed.

## Validation sensitivities and exploratory horizons

Each entry is a Brier score weighted by the eligible validation count in each fold.
The [sensitivity table](esu24/metrics_sensitivity.csv) retains each fold separately.

| Validation sample | BID fill | ASK fill | BID toxicity | ASK toxicity |
|---|---:|---:|---:|---:|
| Headline: no Sunday, holidays included | 0.171085 | 0.173731 | 0.250044 | 0.249933 |
| Sunday and holidays included | 0.168025 | 0.170586 | 0.250039 | 0.249929 |
| No Sunday or holidays | 0.172170 | 0.174818 | 0.250045 | 0.249935 |
| Exploratory 100 ms fill, headline sample | 0.039877 | 0.040482 | 0.250581 | 0.250382 |
| Exploratory 5 s fill, headline sample | 0.223672 | 0.222025 | 0.249763 | 0.249715 |

Including Sunday added 750,566 placements and lowered fill Brier by about 0.003 on both sides.
Removing holidays excluded 184,912 placements and increased fill Brier by about 0.001 on both sides.
Neither change moved toxicity Brier by more than 0.000006.
Headline validation excluded five censored ASK fills and no BID fills from stage 2, all in fold 3.
At the [exploratory horizons](esu24/metrics_exploratory.csv), the corresponding exclusions were one ASK at 100 ms and 16 BID plus nine ASK at 5 seconds.
Different fill horizons change the event rate and the population for toxicity, so these scores do not select a horizon.

## Q4 swept-book anomaly: no repeat

The [predeclared rule](esu24/q4_criterion.md) tests the regression in the [June backtest](../docs/adr/q-score.md).
Within each [fold and side](esu24/q4_by_fold_side.csv), we ranked headline fills with finite 1-second midprice changes by `Q = P(fill) × (1 - P(toxic | fill))`.
We reversed the sign of ASK changes and pooled equal-rank quartiles by row count.
Higher means indicate less adverse movement in the recorded `dmid` units.

| Quartile | Filled rows | BID mean | ASK mean | Pooled mean | Pooled 95% interval |
|---|---:|---:|---:|---:|---:|
| Q1 | 1,411,578 | -0.627009 | -0.607889 | -0.617331 | [-0.619976, -0.614810] |
| Q2 | 1,411,581 | -0.578620 | -0.559688 | -0.569037 | [-0.571495, -0.566450] |
| Q3 | 1,411,580 | -0.555712 | -0.540637 | -0.548082 | [-0.550544, -0.545702] |
| Q4 | 1,411,581 | -0.534085 | -0.519434 | -0.526669 | [-0.529243, -0.524076] |

All four repeat conditions failed.
Q3 was not the maximum, Q4 exceeded Q3, Q4 exceeded Q2, and the Q4 interval lay above rather than below Q3.
The [summary](esu24/evaluation_summary.json) includes side-specific intervals and the individual tests.
The row bootstrap used 2,000 resamples per group with seed 42.
Dependence between rows can make these intervals too narrow.

The [feature profile](esu24/q4_profile.csv) provides context only.
From Q3 to Q4, BID 100 ms midprice momentum rose by 0.1083, but ten-level imbalance changed by just -0.0010 and bid touch churn fell by 0.0045.
On ASK the respective changes were -0.1301, +0.0168 and +0.0046.
These raw feature means do not show the joint BID pattern of stronger ask dominance and greater bid churn from June.

## Scope and reconciliation

The export covered 63 trading days from June 17 through September 11, 2024, in 13 weekly segments.
The export took 21,942.5 seconds.
The June 17 equivalence probe took 233.75 seconds and found no mismatched cells across both day files and accounting.
Censoring took 27.53 seconds.
All expected dates, file counts and raw row counts matched segment accounting.
Both label identities held for each of the 126 day-side combinations.
The exporter spawned 42,695,932 labels, including 1,512 auction cancellations and no reseed cancellations.
It completed 42,694,420 labels: 42,693,748 expired and 672 flushed.
One completed June 17 label lacked a matching feature row.
Censoring removed 1,532 of 42,694,419 raw rows and retained 42,692,887.

| Boundary | Post-open window | Prior weekend unfilled | Stream-end unfilled | Filled flushes retained |
|---|---:|---:|---:|---:|
| June 16 | 75 | 0 | 0 | 0 |
| June 23 | 76 | 36 | 0 | 0 |
| June 30 | 80 | 41 | 0 | 27 |
| July 7 | 82 | 21 | 0 | 31 |
| July 14 | 88 | 48 | 0 | 0 |
| July 21 | 90 | 33 | 0 | 21 |
| July 28 | 80 | 36 | 0 | 10 |
| August 4 | 96 | 31 | 0 | 21 |
| August 11 | 90 | 20 | 0 | 34 |
| August 18 | 84 | 40 | 0 | 8 |
| August 25 | 72 | 41 | 0 | 5 |
| September 1 | 74 | 34 | 0 | 22 |
| September 8 | 90 | 38 | 0 | 26 |
| September 11 | 0 | 0 | 36 | 12 |
| Total | 1,077 | 419 | 36 | 217 |

No rows fell in the six seconds before a seam.
Each post-open window lasted five seconds.
See [daily counts](esu24_reconciliation.csv) and [seam details](esu24_seam_counts.json).
Before and after censoring, 2, 13 and 69 filled rows lacked a 1-second toxicity outcome at the 100 ms, 1-second and 5-second fill horizons, respectively.
No filled rows lacked 10 ms or 100 ms toxicity outcomes.
The bear bundle was not opened.

## Evaluation design

Brier score is primary and lower is better.
AUC did not select a model.
Stage 1 predicts a fill within one second.
Stage 2 predicts toxicity one second after a fill, conditioned on a fill within one second and a known outcome.
Each fold and side uses separate logistic regressions with 95 features, training-only median imputation and scaling.
Training excludes Sunday evening and selects every twentieth row in timestamp order per day and side (`TRAIN_STRIDE=20`).
Validation uses all eligible rows without thinning.
The headline excludes Sunday evening and includes holidays.
The sensitivities change validation masks only, not fitted models.
One includes Sunday evening and the other removes holidays while still excluding Sunday evening.
The holiday trading days are June 19, July 4 and September 2.
Only September 2 falls in validation.
The 100 ms and 5-second fill horizons with 1-second adversity are exploratory.
See the [append-only trial registry](trial-registry.md).

Daily realized volatility is the square root of summed squared midprice changes in ticks at distinct timestamps.
Each day uses the average over the prior five trading days, never its own realized volatility.
Each fold freezes its tertile thresholds using only finite training values.
Low includes values at or below the lower threshold.
Mid includes the remaining values at or below the upper threshold.
High includes values above the upper threshold.
Each split excludes one full trading day and checks that more than 11 seconds separate the last training row from the first validation row.
That gap covers a 5-second feature lookback, a 5-second fill window and a 1-second adverse window.

| Fold | Training (2024) | Purge | Validation | Lower (ticks) | Upper (ticks) |
|---|---|---|---|---:|---:|
| 1 | Jun 17 to Jul 26 | Jul 29 | Jul 30 to Aug 12 | 144.042 | 162.441 |
| 2 | Jun 17 to Aug 12 | Aug 13 | Aug 14 to Aug 27 | 156.921 | 218.679 |
| 3 | Jun 17 to Aug 27 | Aug 28 | Aug 29 to Sep 11 | 162.293 | 220.699 |

See [daily validation regimes](esu24/regime_by_day.csv) for unrounded thresholds and calendar segments.
The calendar segments do not define the regimes.

## Effective training counts

Stage 1 uses the same rows for all fill horizons.
Stage 2 counts show filled rows with known 1-second toxicity after the stride.

| Fold | Side | Stage 1 | Stage 2 (1 s) | Exploratory 100 ms | Exploratory 5 s |
|---|---|---:|---:|---:|---:|
| 1 | BID | 460,768 | 94,179 | 14,302 | 216,225 |
| 1 | ASK | 460,769 | 96,497 | 14,540 | 220,564 |
| 2 | BID | 678,843 | 165,085 | 27,122 | 347,065 |
| 2 | ASK | 678,844 | 169,373 | 27,803 | 353,425 |
| 3 | BID | 848,248 | 199,061 | 31,618 | 426,243 |
| 3 | ASK | 848,248 | 205,239 | 32,551 | 436,503 |

Training excluded no censored fills at 100 ms or 1 second.
At 5 seconds the BID and ASK exclusions were 1 and 1, 2 and 1, then 2 and 1 across the expanding folds.

## Reproduction

The [interrupted run](esu24_evaluate.log) completed fold 1 BID but saved no predictions or metric tables.
The driver has no fold selector, so the [full rerun](esu24_evaluate_rerun.log) started from fold 1 BID.
The first 18 registry entries belong to the interrupted run and the next 108 to the rerun.
Only rerun predictions enter the tables.
All 18 repeated Briers match at six decimals.
The fold 1 BID headline scores were 0.20976849124784336 for fill and 0.25036045623707953 for toxicity, which round to 0.209768 and 0.250360.
Output changes added pooled metrics, regime reliability bins, full precision headline logs and JSON nulls for unavailable trailing volatility.
They did not change the models, inputs, masks or scoring rules.
The evaluator took 1,077.5 seconds (1,080.23 seconds including process startup and shutdown).
