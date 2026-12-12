# Ticket 10: Temporal sequence model decision

## Rules set before fitting

Use only ESU24, 1 s fill and 1 s adverse labels, and the three purged [Ticket 8 folds](esu24/evaluation_summary.json).
Reuse their training thresholds and [validation regimes](esu24/regime_by_day.csv).
Keep holidays and exclude Sunday evenings before OFI and stride selection.
Use all eligible validation endpoints and every twentieth training row from index zero per day and side.
Do not open the bear bundle.

The bar is a new mirrored joint histogram GBT with OFI, not the [Ticket 9](ticket9-model-comparison.md) product GBT (0.36580297) or joint mirrored LR with OFI (0.39218873).
The GRU is primary and the classical echo state network (ESN) is the reservoir comparator.
Require at least 0.005 lower pooled three-class Brier than the bar and no fold more than 0.002 worse.
Fit a TCN only if the GRU beats the bar on fold 1 and time permits.
Stop after screening if the projected run exceeds four hours.
The hard four-hour limit starts at the first comparator fit and includes validation inference.

## Population and scoring

The censored session contains 42,692,887 rows.
After the Sunday filter, 41,261,147 remain across 63 days.
Each independent window ends at the endpoint and includes the preceding 49 spawns.
The eligibility rule separately requires 50 earlier rows on that day and side, so index 50 is the first eligible validation endpoint and 60 is the first eligible training endpoint.
This is a nominal five-second history, not an exact duration: 100 ms is the minimum spacing.
No sequence, hidden state or OFI transition crosses a day or side boundary.

Reuse Ticket 9's 95 stored features plus 20 rank-wise OFI inputs, computed before thinning.
Mirror each ASK row with the same transformation, pool both sides without an indicator and retain the side-relative labels.
Use only the final feature row for the GBT.
All models share the same eligible endpoint populations below, including the training tail reserved for early stopping where applicable.
The [population table](ticket10/population.csv) separates short histories from censored fills by day and side.

| Fold | Train eligible | Train short | Train censored | Validation eligible | Validation short | Validation censored |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 921,357 | 180 | 0 | 8,123,003 | 1,000 | 0 |
| 2 | 1,357,441 | 246 | 0 | 6,117,539 | 1,000 | 0 |
| 3 | 1,696,184 | 312 | 0 | 6,683,391 | 1,000 | 5 |

Use Ticket 9's outcomes: no fill, benign fill, toxic fill.
Exclude fills with unknown toxicity from training and scoring, not from later feature histories.
Score the mean sum of squared class errors, weighted by row count across the 20,923,933 validation endpoints.
Report fill versus rest and toxic fill versus rest, not conditional toxicity.
Markout is the filled-row mean of `P(toxic fill) * (-side_sign * dmid_1000000000ns)` in tick quarters, with +1 for BID and -1 for ASK.
It is not profit and does not select the model.

## Environment and fixed models

The run used macOS arm64, 12 physical cores, 16 GiB RAM, Python 3.11.5 and scikit-learn 1.9.0.
Torch was initially absent.
The project environment accepted torch 2.15.0 and ReservoirPy 0.4.3 without dependency conflicts.
Both imported and `pip check` passed.
The GRU used CPU only, with four Torch threads.

- **GBT:** Native three-class `HistGradientBoostingClassifier`, seed 42, native missing values and default tree settings.
  Use the last training day as the explicit early-stopping set instead of a random split.
  No one-versus-rest wrappers are needed.
- **ESN:** ReservoirPy supplies the fixed reservoir, with a batched NumPy recurrence checked against its native output.
  Use 32 dense tanh units, leak 0.5, spectral radius 0.8, input scaling 0.1, zero bias and seed 42.
  Reset to zero per window, use steps 1 to 10 for washout and fit multinomial logistic regression only on step 50 (L-BFGS, C=1, maximum 500 iterations).
  Fit on all eligible training endpoints, without tuning or early stopping.
- **GRU:** One 32-unit layer and a linear three-logit head on the last hidden state.
  Use seed 42, cross entropy, AdamW at 0.002, batches up to 1,024 and at most six epochs.
  Shuffle training days and endpoints within day-side blocks with seed 42 plus the epoch number.
  Select the lowest Brier on the last training day and stop after two epochs without improvement.
- **TCN:** Project each row to 24 channels, pad the left side with 14 zero vectors and use six residual causal convolutions of width two.
  Dilations are 1, 2, 4, 8, 16 and 32, with GELU on the convolution branch and a linear three-logit head.
  Compute only the disjoint pairs needed for the final output.
  An integration check compares this result with a full dilated convolution.
  Use the same optimizer, batches, seeds and stopping rule as the GRU.

The sequence models use float32 inputs, standardization and mean imputation (zero after scaling).
Estimate the means and scales on the training endpoints used to fit each model, excluding the stopping day for the GRU and TCN.
Apply them unchanged to each row of a window.

## Pooled results

The joint GBT sets the pooled adoption threshold at **0.36027896**.
The ESN misses it and scores worse than the bar in every fold.
The GBT's lower point estimate than the Ticket 9 product reference does not isolate the effect of joint training: pooling, feature sets, stopping rules and endpoint coverage also differ.

| Model | Pooled Brier | Fill Brier | Toxic-fill Brier | Markout | Mid Brier | High Brier |
|---|---:|---:|---:|---:|---:|---:|
| GBT | 0.36527896 | 0.15325185 | 0.10451055 | 0.117329 | 0.32394124 | 0.39521009 |
| ESN | 0.40317972 | 0.17887539 | 0.11039382 | 0.080365 | 0.34554606 | 0.44491014 |
| GRU | 0.36057772 | 0.15044180 | 0.10386051 | 0.114849 | 0.32171372 | 0.38871773 |
| TCN | 0.35878857 | 0.14925362 | 0.10347197 | 0.117853 | 0.32013104 | 0.38677908 |

## Screening and compute gates

The GRU beat the bar by 0.00850185 on fold 1, so the TCN ran.
Both screens used the complete first fold, not a validation subsample.
Both chose epoch 2 on the training tail and stopped after epoch 4.
The same predictions count once in the final comparison.

| Fold 1 | Joint Brier | Fit (s) | Validation (s) |
|---|---:|---:|---:|
| GBT | 0.42917366 | 73.56 | 74.21 |
| ESN | 0.49280709 | 47.43 | 54.03 |
| GRU | 0.42067181 | 365.16 | 229.42 |
| TCN | 0.41845490 | 202.89 | 88.19 |

Validation times include loading, inference, Brier scoring and saving predictions.
Estimate remaining training time as fold 1 fit time per epoch times six epochs times the ratio of remaining to first-fold training counts.
Scale inference time by the corresponding validation count ratio.
Add elapsed wall time, not the sum of overlapping jobs.
The GRU projection was 679.03 + 1,815.37 + 361.53 = 2,855.93 s against 14,400 s.
The TCN check projected 1,011.48 + 1,008.66 + 138.98 = 2,159.12 s for elapsed time plus its own remaining work.
Even serializing its additional work after the GRU projection would fit the budget.
The per-fold jobs shared one absolute deadline.

## Adoption decision

**Adopt the TCN for the Ticket 11 freeze.**
Its pooled improvement is 0.00649039 and it improves every fold.
The GRU also improves every fold and wins fold 3, but misses the pooled margin by 0.00029876.
Park the GRU and ESN.
The joint GBT was eligible as Ticket 11's primary if the sequence models parked.
That fallback does not apply here: retain the GBT as a comparator, not the primary.

| Fold | GBT | ESN | GRU | TCN | GRU gain vs GBT | TCN gain vs GBT |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 0.42917366 | 0.49280709 | 0.42067181 | 0.41845490 | 0.00850185 | 0.01071876 |
| 2 | 0.30063490 | 0.32051703 | 0.29853399 | 0.29475888 | 0.00210090 | 0.00587602 |
| 3 | 0.34679220 | 0.36991050 | 0.34433006 | 0.34487862 | 0.00246214 | 0.00191358 |
| Pooled | 0.36527896 | 0.40317972 | 0.36057772 | 0.35878857 | 0.00470124 | 0.00649039 |

The margin is pooled, not a requirement to improve each fold by 0.005.
No fold may lose more than 0.002.
The TCN's smallest gain was 0.00191358 in fold 3.

## Calibration and limitations

The TCN reduced both binary Briers but increased weighted adverse markout by 0.000524 tick quarters versus the GBT.
It still underestimated fills on high-volatility days: 26.59% predicted versus 29.76% observed.
Toxic fills in that regime averaged 12.98% predicted versus 14.60% observed.
Its slopes below one also indicate probabilities that vary too much on the log-odds scale.
No calibration adjustment was fitted to validation data for scoring.

| TCN regime | Endpoints | Fill slope | Fill intercept | Toxic-fill slope | Toxic-fill intercept |
|---|---:|---:|---:|---:|---:|
| All | 20,923,933 | 0.8582 | 0.0460 | 0.8341 | -0.1575 |
| Mid | 8,787,528 | 0.8525 | -0.0648 | 0.8409 | -0.2408 |
| High | 12,136,405 | 0.8568 | 0.1130 | 0.8239 | -0.1159 |

The [scores](ticket10/scores.csv) include both calibration fits for every model, fold and populated regime.
Use Ticket 8's logistic fit against predicted log odds, with ideal slope 1 and intercept 0.
The [reliability bins](ticket10/reliability_bins.csv) show mean predictions, observed rates and counts in ten equal-width intervals.
Low volatility has no validation days, so there is no low-regime estimate.
Fold 1 contains only high days and also triggered the TCN, so these validation scores are not independent estimates of future performance.
Overlapping histories and outcomes make adjacent rows dependent.
Spawn-grid OFI misses events between snapshots, and CPU GRU timings do not establish production latency.
The bear bundle remained unopened.

## Quantum reservoir spike after Ticket 11

No quantum code ran in Ticket 10.
After the freeze, sample 128 training and 128 validation endpoints per available day and side without replacement, with seed 42 and the same eligibility rules.
Keep the existing folds and derive six principal components of the standardized 115 features using training rows only.
Give both reservoirs exactly those six values at each of the 50 steps on the same sampled windows.
For a simulator, reset six qubits per window, encode clipped components as rotation angles and apply fixed seeded rotations and a ring of entangling gates at each step.
Use final single-qubit Z and adjacent ZZ expectations as features.
Compare with a 12-unit classical ESN using the same washout and final-state multinomial readout protocol.
Record wall time, calibration and joint Brier.
Advance only if the simulated reservoir beats that ESN by at least 0.005 pooled with no fold more than 0.002 worse.
A subset win would justify a larger experiment, not a change to the freeze.

## Reproduction and checkpoints

The run took 1,590.64 s from first fit through final validation inference and 1,767.75 s through table export.
All tranches finished below the cap without resuming a fit.
The [timings](ticket10/timings.csv), [27 epoch records](ticket10/epochs.csv) and [trial registry](trial-registry.md#ticket-10---2026-12-12-utc) identify the selected epochs and configurations.
The local files `results/ticket10/checkpoints/gru-{1,2,3}.pt` and `results/ticket10/checkpoints/tcn-{1,2,3}.pt` contain the latest model, optimizer, epoch, training-tail history and best weights.
All six reloaded successfully.

From the repository root with the session and Ticket 8 outputs available, run:

```sh
.venv/bin/python -m pip install torch==2.15.0 reservoirpy==0.4.3 scikit-learn==1.9.0
OMP_NUM_THREADS=5 OPENBLAS_NUM_THREADS=3 POLARS_MAX_THREADS=4 VECLIB_MAXIMUM_THREADS=4 .venv/bin/python -u -m scripts.ticket10_evaluate
```

The command runs the tranches serially.
The measured run overlapped independent fits, with one BLAS thread for neural jobs and up to two for the reservoir.
Within the budget, rerun the command to reuse completed predictions and resume incomplete neural fits at the next epoch.
Use an empty `results/ticket10/cache/` and `results/ticket10/checkpoints/` for an independent run.
Do not reuse either directory with different data or model settings.
