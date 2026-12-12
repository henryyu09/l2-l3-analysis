# Ticket 11: ESU24 TCN freeze

## Calibration on held days

**Held-half joint Brier fell from 0.35330298 to 0.35223808 across 10,533,724 endpoints.**
This is the row-weighted estimate for the regime-specific maps, not a score on their fitting data.
Most of the improvement came from high volatility.

| Map | A rows | B rows | Brier before | Brier after |
|---|---:|---:|---:|---:|
| Mid | 4,281,877 | 4,505,651 | 0.31157881 | 0.31154643 |
| High | 6,108,332 | 6,028,073 | 0.38448949 | 0.38265284 |
| Pooled alternative | 10,390,209 | 10,533,724 | 0.35330298 | 0.35259147 |

Each pair below shows before / after on B.
Slope and intercept come from logistic regression on predicted log odds.
ECE is the count-weighted mean absolute difference between observed rates and mean predictions in ten equal-width bins.

| Map | Class | Method | Binary Brier | Slope | Intercept | ECE |
|---|---|---|---:|---:|---:|---:|
| mid | no fill | isotonic | 0.13306654 / 0.13306634 | 0.8887 / 1.0807 | 0.0760 / 0.0190 | 0.0126 / 0.0119 |
| mid | benign fill | isotonic | 0.09018637 / 0.09019953 | 0.8859 / 1.1006 | -0.1474 / 0.1047 | 0.0045 / 0.0058 |
| mid | toxic fill | isotonic | 0.08832590 / 0.08828056 | 0.8781 / 1.0779 | -0.2132 / 0.0578 | 0.0082 / 0.0062 |
| high | no fill | isotonic | 0.15848679 / 0.15727906 | 0.8356 / 0.9492 | -0.0977 / 0.0281 | 0.0324 / 0.0058 |
| high | benign fill | platt | 0.11465036 / 0.11435705 | 0.7987 / 0.9347 | -0.1591 / -0.0940 | 0.0158 / 0.0043 |
| high | toxic fill | isotonic | 0.11135234 / 0.11101672 | 0.8100 / 0.9617 | -0.1348 / -0.0509 | 0.0171 / 0.0021 |
| pooled | no fill | isotonic | 0.14761364 / 0.14715185 | 0.8590 / 1.0022 | -0.0293 / 0.0335 | 0.0194 / 0.0052 |
| pooled | benign fill | isotonic | 0.10418623 / 0.10405310 | 0.8360 / 1.0026 | -0.1509 / -0.0209 | 0.0106 / 0.0026 |
| pooled | toxic fill | isotonic | 0.10150311 / 0.10138652 | 0.8392 / 1.0105 | -0.1620 / -0.0096 | 0.0092 / 0.0026 |

Mid benign-fill Brier and ECE worsened slightly.
The high benign-fill Platt advantage before normalization was only 0.00000592.
These are small differences, not evidence of a stable ordering across periods.

## Reproduction and split

The [Ticket 10 decision](ticket10-sequence-decision.md) adopted the mirrored joint TCN on Brier and reported realized markout.
No architecture, horizon or AUC comparison ran here.
I used saved `results/ticket10/cache/TCN-{1,2,3}.npy` probabilities without rebuilding the mirrored cache or running inference again.
I matched them in validation day and side order to Ticket 10's stride-one endpoints, excluding short histories and fills with unknown toxicity.
The 20,923,933 rows reproduce [the pooled score](ticket10/scores.csv) of 0.3587885688887046 exactly (delta 0).

| Fold | OOF regime | No fill | Benign fill | Toxic fill |
|---|---|---:|---:|---:|
| 1 | High | 5,432,288 | 1,376,969 | 1,313,746 |
| 2 | Mid | 3,277,016 | 443,812 | 422,971 |
| 2 | High | 1,575,723 | 202,691 | 195,326 |
| 3 | Mid | 3,477,099 | 585,329 | 581,301 |
| 3 | High | 1,516,415 | 260,423 | 262,824 |

All omitted fold-regime combinations have zero endpoints.
Use [fold-specific training thresholds](esu24/regime_by_day.csv) for OOF rows, not the new full-series thresholds.
Sort the 30 validation days globally and alternate A and B starting with 2024-07-30 in A.
Keep both sides and all endpoints of a day together.
Fit each one-vs-rest map on A alone.
Platt uses Ticket 8 logistic regression on log odds after clipping probabilities to [1e-9, 1 - 1e-9].
Isotonic uses increasing regression on probabilities with linear interpolation and constant extrapolation.
Choose lower binary Brier on B separately for each regime and class before normalization, with Platt first on ties.
Divide each selected triplet by its sum and compute the reported metrics on B.
Only then refit the selected methods on all corresponding OOF rows for deployment.

## Final fit

The [registry](trial-registry.md#ticket-11---2026-12-12-utc) fixed the run length at two epochs before training.
The three TCN minima in the [training-tail log](ticket10/epochs.csv) were epochs 2, 4 and 2.
No validation or stopping day was reserved.
Use all 63 ESU24 days, including holidays, from `results/esu24_session`.
Of the 42,692,887 censored session rows, 41,261,147 remain after removing Sunday evenings.
Pool BID and mirrored ASK, with 95 stored features and 20 spawn-grid OFI features computed before thinning.
Use every twentieth row per day and side from index zero, require 50 prior rows and include the endpoint as the last of 50 steps.
Fit the scaler on training endpoints, cast means and scales to float32 and replace missing standardized values with zero.
Reuse Ticket 10's 24-channel residual TCN, seed 42, day and within-block permutations seeded by 42 plus epoch, cross entropy, batches up to 1,024 and AdamW at 0.002 on four CPU threads.

The stride grid excluded 378 short histories and no censored fills, leaving 2,062,740 endpoints per epoch.
The two epochs took 207.42 s including the scaler pass but excluding OOF work and checkpoint serialization.
The final training and calibration jobs ran concurrently after the reproduction gate.

## Frozen artifacts

Recompute the mean of the five preceding daily RVs from [Ticket 8's daily series](esu24/evaluation_summary.json).
Daily RV is the square root of summed squared midprice changes at distinct timestamps, in the stored `midprice_tq` tick units (points times four).
Unlike the model feature filter, that series uses the complete session path.
The first five days have insufficient history, leaving 58 finite observations for the full-series tertiles.
Low ends at 175.64175817058512 and mid ends at 215.59214383210315, both inclusive.
Use high above the second threshold.

The [manifest](frozen/manifest.json) records both artifact digests and sizes, model and training settings, ordered inputs, mirror and OFI rules, labels, thresholds, provenance, dependency versions and held-half metrics.
The [maps](frozen/calibration.json) store isotonic knots and the high benign-fill Platt coefficients.
Use `qsim.frozen_model.load_manifest` to verify both artifacts before loading the local `results/frozen/tcn-final.pt` weights, means and scales.
The binary is not in Git.

Ticket 11 added `scipy` and `torch>=2.15.0` to `pyproject.toml` because `qsim/frozen_model.py` imports `scipy.special` directly and the TCN uses PyTorch.
To reproduce the freeze from the repository root, use the ESU24 session, Ticket 8 summary and regimes, Ticket 10 cache, scores and epoch log, and the dependency versions in the manifest.
Omit `--train` to reuse the checkpoint and recompute the calibration and manifest only.
A new training run changes the recorded duration and therefore the artifact hashes.

```sh
OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 POLARS_MAX_THREADS=4 .venv/bin/python -u -m scripts.ticket11_freeze --train
```

## Transfer limits

The bear data remained unopened.
No validation day was low, so low days in Ticket 12 must use the frozen pooled map.
Its OOF diagnostics describe mid and high days, not expected low-day performance.
Do not infer low volatility from missing history.
Ticket 12 must retain the Q20 gates: joint Brier below climatology and calibration slope in [0.8, 1.25], or downgrade the transfer claim in writing.
Adjacent outcomes and windows overlap, and the TCN was selected on the same OOF folds.
The held days test maps fitted on different days but also choose between two methods.
They do not independently test the full-data refit or its transfer to a new contract.
