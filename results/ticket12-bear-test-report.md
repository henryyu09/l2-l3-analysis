# Ticket 12: One-shot ESH25 bear test

## Predeclared protocol

Before conversion, I verified the [frozen manifest](frozen/manifest.json) at HEAD `80966ffb32961f68ced1b60fbc3712ca3fe160f3` with `qsim.frozen_model.load_manifest`.
The checkpoint SHA-256 is `8d7453be2a3dca8b96e0fa78f09867c85941ac143a4233b6248b099c4d472611`.
The calibration SHA-256 is `6f53d3c56ebea4979280d7960337ec903723d9dee1fe48898f2531d3fd0f6270`.
Both sizes and hashes matched, the mid, high and pooled maps loaded, and all six frozen-model tests passed.

Predict every censored-session row with 50 prior spawns on the same side and Globex trading day, including Sunday evenings and the holiday.
Count shorter histories separately.
Use the last 50 steps including the endpoint, at stride one.
The joint target is no fill, benign fill or toxic fill at 1 s fill and 1 s adverse horizons.
Count and exclude filled predictions with unknown toxicity only at scoring.
Use the mean RV of the five preceding complete trading days and frozen ESU24 upper bounds 175.64175817058512 (low) and 215.59214383210315 (mid).
Classify larger values as high.
Count insufficient history as unassigned, include it in pooled evaluation and show it separately from the three regimes.
Use the frozen pooled map for low and unassigned days.

Both Q20 gates must pass:

1. Pooled joint Brier (mean sum of squared errors across the three classes) must be strictly below the constant realized bear class-frequency forecast.
   This trivial reference fits frequencies on the scored bear outcomes, not on training data.
   Also report a secondary constant ESU24 prior from the frozen OOF class counts.
2. The pooled toxic-vs-rest logistic regression slope on calibrated toxic log odds must be in [0.8, 1.25], inclusive.
   Fit a free intercept and clip probabilities to [1e-9, 1 - 1e-9] for log odds only.

Class and regime diagnostics, AUC, reliability and the holiday sensitivity cannot change either gate or the model.
If either gate fails, the conclusion is: probabilities do not transfer out-of-regime.

## Processing and separation

`python -m scripts.ticket12_pipeline convert` ran three workers for 515.72 s.
All 22 UTC files resolved ESH5 through their own metadata to instrument 5002.
The converter counted 390,656,429 delivered records and wrote 319,409,234 selected rows in `results/bear_converted/`.
Both counts match [Ticket 7](bear-delivery-report.md) exactly.
The per-file Parquet row counts matched the converter reports.

`python -m scripts.ticket12_pipeline export` grouped the files into four Sunday-starting streams, with the final stream ending on Wednesday.
Each worker used `_process_files` across UTC midnights without resetting the book at a file boundary.
Concurrent day finalization caused heavy swap use on the 16 GB machine.
I temporarily paused and resumed workers so that large sessions and memory cleanup could finish separately.
No stream restarted.
`python -m scripts.ticket12_censor` checks daily exits by side, the completed-to-joined chain and file counts.
It applies the [-6 s, +5 s) window at the scheduled 17:00 Central open and extends it until both touch ages exist.
It drops unfilled flushed origins at segment ends, including the end of the sample.
The March 9 open is 22:00 UTC after the clock change, not 23:00 UTC.

I inspected both Parquet reads in `scripts/ticket12_predict.py`.
One projects timestamp and midprice for daily RV, and the other projects keys, book prices and stored features from the frozen input list.
A search for `filled_|toxic_[0-9]|dmid_|outcomes|accounting.parquet` in the predictor found no matches.
It computes spawn OFI before ASK reflection and caches each ordered float32 day-side matrix.
It does not call the training loader, which reads targets and removes Sunday evenings.
A synthetic integration test supplies no outcome columns during prediction and checks the later keyed join, including a deliberately shifted key.
Only `scripts/ticket12_score.py` joins saved probabilities to the headline outcomes.

## Replay reconciliation

Export took 12,087.59 s with three workers and one Polars thread per worker.
The exporter counted 319,203,734 session input events.
It excludes bootstrap and Sunday pre-open activity from this count, unlike conversion.
All four segment inventories matched the expected day indices, dates and file row counts.
All 36 day-side exit identities passed before inference.

| Check | Rows |
|---|---:|
| Spawned | 13,618,992 |
| Expired | 13,618,126 |
| Flushed | 202 |
| Auction censored | 664 |
| Reseed censored | 0 |
| Completed (expired + flushed) | 13,618,328 |
| Completed without a matching feature | 1 |
| Joined and written before seam cuts | 13,618,327 |
| Removed at session opens | 375 |
| Additional flushed origins removed | 138 |
| Session rows after cuts | 13,617,814 |

The censor pass took 10.36 s.
The 138 extra drops split into 32, 30, 36 and 40 at the four segment ends.
The session files and merged accounting are in `results/bear_session/`.

## Endpoint reconciliation

`python -m scripts.ticket12_predict` took 152.43 s, including the mirrored feature cache and all 18 prediction files.
Of 13,617,814 session rows, 1,800 had too little history (50 per side per trading day).
The model produced 13,616,014 predictions, including raw and calibrated probabilities in `results/bear_predictions/`.
After all files were saved, `python -m scripts.ticket12_score` took 52.49 s.
It checked the schema, probability bounds, row sums and one-to-one matches on timestamp, side and trading day.
It excluded two filled endpoints with unknown toxicity on March 12, leaving **13,616,012 scored endpoints**.
They comprise 9,170,364 no fills, 2,247,812 benign fills and 2,197,836 toxic fills.
The exclusive-create score receipt is `results/bear_predictions/score.json`.
Do not repeat this evaluation.

## Q20 results

| Gate | Observed | Requirement | Verdict |
|---|---:|---:|---|
| Pooled joint Brier | 0.3980868176103147 | < 0.49309139425164106 | PASS |
| Pooled toxic slope | 1.2064942066433062 | [0.8, 1.25] | PASS |

The secondary constant forecast using all 20,923,933 ESU24 OOF class labels scored 0.4979133481055844.
Removing the February 17 holiday increased pooled joint Brier from 0.39808682 to 0.40417809.
Neither comparison changes the gates.

### Regime breakdown

| Group | Days | Scored | Share | Joint Brier | Toxic slope |
|---|---:|---:|---:|---:|---:|
| low | 1 | 729786 | 5.360% | 0.35789445 | 1.20712340 |
| mid | 2 | 1503754 | 11.044% | 0.40887336 | 1.17217302 |
| high | 10 | 8572222 | 62.957% | 0.43929184 | 1.19532185 |
| unassigned | 5 | 2810250 | 20.639% | 0.27706305 | 1.36797725 |

### Trading days

| Day | Group | Scored | Excluded fills | Joint Brier |
|---|---|---:|---:|---:|
| 20250217 | unassigned | 243210 | 0 | 0.06316092 |
| 20250218 | unassigned | 607254 | 0 | 0.25735685 |
| 20250219 | unassigned | 625958 | 0 | 0.25125610 |
| 20250220 | unassigned | 662694 | 0 | 0.29619932 |
| 20250221 | unassigned | 671134 | 0 | 0.37758303 |
| 20250224 | low | 729786 | 0 | 0.35789445 |
| 20250225 | mid | 781780 | 0 | 0.40918666 |
| 20250226 | mid | 721974 | 0 | 0.40853410 |
| 20250227 | high | 805054 | 0 | 0.41101396 |
| 20250228 | high | 839744 | 0 | 0.42556718 |
| 20250303 | high | 836398 | 0 | 0.41976482 |
| 20250304 | high | 920174 | 0 | 0.46584281 |
| 20250305 | high | 874182 | 0 | 0.44809966 |
| 20250306 | high | 840194 | 0 | 0.45008285 |
| 20250307 | high | 829916 | 0 | 0.44218775 |
| 20250310 | high | 871078 | 0 | 0.44599669 |
| 20250311 | high | 950484 | 0 | 0.44206452 |
| 20250312 | high | 804998 | 2 | 0.43748546 |

### Calibration and descriptive discrimination

The first three rows of each group use one class versus the rest.
The fill diagnostic combines benign and toxic fills.
These logistic fits measure calibration only and do not update any probabilities.

| Group | Class | Binary Brier | AUC | Slope | Intercept |
|---|---|---:|---:|---:|---:|
| pooled | no fill | 0.15654212 | 0.82855137 | 1.18070125 | -0.18474090 |
| pooled | benign | 0.12207212 | 0.76129911 | 1.10706189 | 0.20392410 |
| pooled | toxic | 0.11947257 | 0.76771779 | 1.20649421 | 0.34510399 |
| pooled | fill | 0.15654212 | 0.82855137 | 1.18070125 | 0.18474090 |
| low | no fill | 0.14842601 | 0.82049242 | 1.20203812 | -0.29906018 |
| low | benign | 0.10529116 | 0.76936629 | 1.12614581 | 0.29599452 |
| low | toxic | 0.10417728 | 0.77134058 | 1.20712340 | 0.43517662 |
| low | fill | 0.14842601 | 0.82049242 | 1.20203812 | 0.29906018 |
| mid | no fill | 0.16510195 | 0.81142226 | 1.16147681 | -0.35135566 |
| mid | benign | 0.12293305 | 0.74779164 | 1.05420951 | 0.22496610 |
| mid | toxic | 0.12083835 | 0.75570993 | 1.17217302 | 0.45616574 |
| mid | fill | 0.16510195 | 0.81142226 | 1.16147681 | 0.35135566 |
| high | no fill | 0.16803396 | 0.81670807 | 1.16808682 | -0.14345123 |
| high | benign | 0.13722287 | 0.74018380 | 1.09560456 | 0.17165335 |
| high | toxic | 0.13403501 | 0.74751926 | 1.19532185 | 0.29862736 |
| high | fill | 0.16803396 | 0.81670807 | 1.16808682 | 0.14345123 |
| unassigned | no fill | 0.11901542 | 0.84157299 | 1.30792665 | -0.31296525 |
| unassigned | benign | 0.07975429 | 0.79928145 | 1.21569653 | 0.39466193 |
| unassigned | toxic | 0.07829334 | 0.80923584 | 1.36797725 | 0.64107265 |
| unassigned | fill | 0.11901542 | 0.84157299 | 1.30792665 | 0.31296525 |

### Pooled toxic reliability

| Probability | Count | Predicted mean | Observed rate |
|---|---:|---:|---:|
| [0.0, 0.1) | 5786617 | 0.04906424 | 0.03677831 |
| [0.1, 0.2) | 2968095 | 0.14845174 | 0.15670691 |
| [0.2, 0.3) | 3025198 | 0.25052239 | 0.27952187 |
| [0.3, 0.4) | 1829190 | 0.33681900 | 0.36699851 |
| [0.4, 0.5) | 6906 | 0.40906157 | 0.43035042 |
| [0.5, 0.6) | 5 | 0.51361966 | 0.40000000 |
| [0.6, 0.7) | 0 | n/a | n/a |
| [0.7, 0.8) | 1 | 0.72692992 | 0.00000000 |
| [0.8, 0.9) | 0 | n/a | n/a |
| [0.9, 1.0] | 0 | n/a | n/a |

## Conclusion

**Both Q20 gates passed, supporting transfer of the frozen probabilities to this pooled ESH25 window.**
The result does not establish calibration on every day or in every regime.
The pooled map covered one low day and the first five unassigned days.
The unassigned toxic slope of 1.368 exceeds the pooled gate's upper bound, but this group is diagnostic only.
The model overpredicted toxicity below 0.1 and underpredicted it in the 0.2 to 0.4 bins.
Only six predictions reached 0.5, so the upper tail is poorly measured.
Adjacent windows and outcomes overlap, and the low group represents only one day.
The full test suite reported `355 passed in 28.26s` before scoring.
