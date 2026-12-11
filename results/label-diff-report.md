# June 2026 regeneration and label diff report

## Summary

The frozen export was rerun over the June 2026 converted inputs.
The rerun uses FIFO fill labels, session-grouped both-side labels, nullable toxic values, and clock-time relative features.
Filled labels changed on about one third of comparable bid rows at the 1 second and 5 second horizons.
Toxic labels changed on about two fifths of rows that filled under both definitions.
Almost every filled change removes an old fill.
Almost every toxic change adds a new toxic flag.
The merged export in results/new/ is a per-file approximation.
It is not bit-equivalent to one continuous single-stream run.
The modeling build in results/dataset9/ drops seam-affected rows.
The censored modeling build has 9254012 rows.
The headline diff compares the baseline with the merged export in results/new/.
Dataset9 censoring does not change the headline diff populations.
No repository code was changed for this ticket.

## Inputs

The old export used nine UTC-date files in data/GLBX-20260615-X8CTJLESUP.
The old nine files are 20260601.parquet, 20260602.parquet, 20260603.parquet, 20260604.parquet, and 20260605.parquet.
The old nine files continue with 20260608.parquet, 20260609.parquet, 20260610.parquet, and 20260611.parquet.
The old export processed each UTC file on its own and wrote day_1.parquet to day_9.parquet.
The current exporter also reads 20260607.parquet.
The added Sunday file supplies the Sunday evening opening segment of trading day 20260608.
That segment sits between 20260605 and 20260608 in the current DATES list.
Trading days in the regenerated set are 20260601, 20260602, 20260603, 20260604, and 20260605.
Trading days continue with 20260608, 20260609, 20260610, and 20260611.
A partial trading day 20260612 tail also appears in the 20260611 UTC file after the 17:00 Central Time open.
The June 2026 inputs cover about 162 million rows in total across the ten parquet files.
Sampled input files carry the single symbol ESM6.
No input file for 31 May 2026 exists in the bundle.
Trading day 20260601 therefore starts at 19:00 Central Time on 31 May in both exports.

## Modes and commands

A single-stream run of the current exporter was timed first on file 20260602 alone.
That one-file run took 1022 seconds of wall time for 8166271 snapshot events.
Linear extrapolation by snapshot count gives about 4.8 hours for one single-stream run over all ten files.
The regeneration instead used the exporter per-file mode _process_files([one date]) in three parallel slots.
Each slot called _process_files from scripts/export_days.py with day_start_idx=1 and its own output directory under results/new_perfile/.
Slot one ran .venv/bin/python /tmp/run_perfile.py 20260609 20260608 20260607.
Slot two ran .venv/bin/python /tmp/run_perfile.py 20260610 20260605 20260601.
Slot three ran .venv/bin/python /tmp/run_perfile.py 20260611 20260604 20260603 20260602.
Partition files from the ten file runs were then merged by trading_day into results/new/day_1.parquet to day_10.parquet.
The merge script summed the per-segment accounting counts by trading_day.
The merge command was .venv/bin/python /tmp/merge_perfile.py.
The per-file mode resets book, timers, labels, pending adverse checks, and feature history at each input file boundary.
One single stream carries that state across UTC midnight.
The seam section quantifies those effects from the per-file accounting and merged parquets.
It also gives the dataset9 censoring rule.
The baseline was reconstructed from commit 07c93f6 in a detached temporary worktree at /tmp/l2_baseline_wt.
The worktree input directory data/GLBX-20260615-X8CTJLESUP was a symlink to the main tree bundle.
Baseline slots ran PYTHONPATH=/tmp/l2_baseline_wt with the old _process_one_day code for each old date.
Baseline slot one ran dates 20260609:7, 20260604:4, and 20260601:1.
Baseline slot two ran dates 20260610:8 and 20260608:6.
Baseline slot three ran dates 20260611:9, 20260605:5, and 20260603:3.
Date 20260602:2 was reconstructed in an earlier one-day timing run in the same worktree.
The nine baseline outputs were copied to results/baseline/day_1.parquet to day_9.parquet.
The temporary worktree was removed after the copy.
The dataset build used the nine trading days only.
The first build staged results/dataset9/accounting.parquet with the first nine accounting rows.
The first build linked results/dataset9/day_1.parquet to day_9.parquet to the merged files in results/new/.
The first build command was .venv/bin/python /tmp/build_dataset9.py and it called build_dataset with the default 6 train, 1 validation, and 2 test split.
The seam censoring build superseded that first build for dataset9.
The censor command was .venv/bin/python results/censor_dataset9.py.
The split rebuild command was .venv/bin/python results/build_dataset9_censored.py.
The split rebuild replaced the day links with censored real files and called build_dataset again.
The invariant command for the merged export was .venv/bin/python /tmp/check_invariants2.py and its full output is in results/invariant-check.txt.
The invariant command for the censored build was .venv/bin/python results/check_invariants_censored.py and its full output is in results/invariant-check-censored.txt.
The diff command was .venv/bin/python results/diff_labels.py and its machine-readable output is in results/diff_stats.json.
The retained diff script reads the baseline from results/baseline/.
The retained diff script passes the both-non-null subset to the toxic aggregator.
The full test command was .venv/bin/python -m pytest -q.

## Regeneration counts and timings

Merged accounting reports 11079573 input events for trading day 20260601 and 855586 output rows.
Merged accounting reports 9569570 input events for trading day 20260602 and 905268 output rows.
Merged accounting reports 11710722 input events for trading day 20260603 and 893818 output rows.
Merged accounting reports 11977243 input events for trading day 20260604 and 1014458 output rows.
Merged accounting reports 22091117 input events for trading day 20260605 and 1075038 output rows.
Merged accounting reports 20521127 input events for trading day 20260608 and 1133464 output rows.
Merged accounting reports 27082449 input events for trading day 20260609 and 1081528 output rows.
Merged accounting reports 24160371 input events for trading day 20260610 and 1159038 output rows.
Merged accounting reports 23244504 input events for trading day 20260611 and 1137120 output rows.
Merged accounting reports 388194 input events for the partial trading day 20260612 and 60606 output rows.
Output rows split into equal bid and ask counts on every trading day.
Bid output counts by trading day are 427793, 452634, 446909, 507229, and 537519 for 20260601 to 20260605.
Bid output counts continue with 566732, 540764, 579519, 568560, and 30303 for 20260608 to 20260612.
The new export took 1747 seconds for file 20260601 under three-slot contention.
The new export took 1632 seconds for file 20260602 under three-slot contention.
The new export took 1459 seconds for file 20260603 under three-slot contention.
The new export took 1828 seconds for file 20260604 under three-slot contention.
The new export took 3104 seconds for file 20260605 under three-slot contention.
The new export took 61 seconds for file 20260607 under three-slot contention.
The new export took 2773 seconds for file 20260608 under three-slot contention.
The new export took 4976 seconds for file 20260609 under three-slot contention.
The new export took 4637 seconds for file 20260610 under three-slot contention.
The new export took 3892 seconds for file 20260611 under three-slot contention.

## Headline filled changes

Comparable rows are bid rows with the same timestamp_ns in both exports.
The joined bid count is 4617511 timestamps for each filled horizon.
Old fill rates on joined rows are 16.98 percent at 100 ms, 60.66 percent at 1 second, and 89.62 percent at 5 seconds.
New fill rates on joined rows are 4.90 percent at 100 ms, 27.55 percent at 1 second, and 55.67 percent at 5 seconds.

| Fill horizon | n compared | n changed | % changed | Old 0 to new 1 | Old 1 to new 0 |
|---|---:|---:|---:|---:|---:|
| 100 ms | 4617511 | 566978 | 12.28 | 4492 | 562486 |
| 1 s | 4617511 | 1540697 | 33.37 | 5928 | 1534769 |
| 5 s | 4617511 | 1575979 | 34.13 | 4378 | 1571601 |

## Filled changes by trading day

| Trading day | n | 100 ms changed | 100 ms % | 1 s changed | 1 s % | 5 s changed | 5 s % |
|---|---:|---:|---:|---:|---:|---:|---:|
| 20260601 | 427787 | 26215 | 6.13 | 105265 | 24.61 | 155185 | 36.28 |
| 20260602 | 452612 | 23643 | 5.22 | 122319 | 27.03 | 173727 | 38.38 |
| 20260603 | 446908 | 27025 | 6.05 | 114893 | 25.71 | 147942 | 33.10 |
| 20260604 | 507228 | 34139 | 6.73 | 156263 | 30.81 | 188520 | 37.17 |
| 20260605 | 537505 | 69156 | 12.87 | 176619 | 32.86 | 175165 | 32.59 |
| 20260608 | 526339 | 75161 | 14.28 | 210855 | 40.06 | 168523 | 32.02 |
| 20260609 | 540758 | 95547 | 17.67 | 185499 | 34.30 | 177943 | 32.91 |
| 20260610 | 579514 | 108721 | 18.76 | 231230 | 39.90 | 190020 | 32.79 |
| 20260611 | 568558 | 105167 | 18.50 | 226359 | 39.81 | 182833 | 32.16 |
| 20260612 tail | 30302 | 2204 | 7.27 | 11395 | 37.60 | 16121 | 53.20 |

## Headline toxic and delta-mid changes

The toxic comparison uses rows that filled at 5 seconds under both definitions.
That subset has 2566400 bid rows.
Both toxic values are non-null on all of those rows at 10 ms and at 100 ms.
Both toxic values are non-null on 2566398 of those rows at 1 second.
Delta-mid is measured in tick_quarters.
Beyond rounding means an absolute delta-mid change greater than 0.000001 tick_quarters.

| Adverse horizon | n compared | n changed | % changed | Old 0 to new 1 | Old 1 to new 0 | Same delta-mid among flips | Mean abs delta-mid change | % beyond rounding |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 10 ms | 2566400 | 1172159 | 45.67 | 1170002 | 2157 | 317921 | 0.474 | 54.03 |
| 100 ms | 2566400 | 1115801 | 43.48 | 1105128 | 10673 | 392330 | 0.483 | 48.00 |
| 1 s | 2566398 | 934766 | 36.42 | 898035 | 36731 | 440329 | 0.588 | 44.02 |

Old toxic rates on that subset are 0.91 percent at 10 ms, 2.80 percent at 100 ms, and 14.22 percent at 1 second.
New toxic rates on that subset are 46.41 percent at 10 ms, 45.45 percent at 100 ms, and 47.78 percent at 1 second.

## Toxic changes by trading day

Each cell gives changed rows, then changed share, then mean absolute delta-mid change in tick_quarters, then beyond-rounding share.

| Trading day | n filled in both | 10 ms | 100 ms | 1 s |
|---|---:|---|---|---|
| 20260601 | 199588 | 96261, 48.23%, 0.415, 45.65% | 93075, 46.63%, 0.376, 38.41% | 84434, 42.30%, 0.350, 30.45% |
| 20260602 | 201397 | 96678, 48.00%, 0.395, 45.02% | 97040, 48.18%, 0.354, 38.14% | 90007, 44.69%, 0.301, 29.01% |
| 20260603 | 222077 | 105140, 47.34%, 0.414, 46.43% | 102278, 46.06%, 0.372, 39.11% | 92521, 41.66%, 0.354, 31.23% |
| 20260604 | 255003 | 110245, 43.23%, 0.416, 50.06% | 107418, 42.12%, 0.381, 42.97% | 102076, 40.03%, 0.386, 35.81% |
| 20260605 | 320100 | 155131, 48.46%, 0.467, 52.15% | 143418, 44.80%, 0.442, 44.75% | 116960, 36.54%, 0.518, 40.80% |
| 20260608 | 328138 | 159172, 48.51%, 0.509, 56.82% | 146589, 44.67%, 0.499, 49.47% | 119125, 36.30%, 0.622, 47.14% |
| 20260609 | 323431 | 138853, 42.93%, 0.492, 57.52% | 131209, 40.57%, 0.552, 52.88% | 101196, 31.29%, 0.738, 51.00% |
| 20260610 | 354628 | 144996, 40.89%, 0.523, 61.15% | 138726, 39.12%, 0.597, 57.31% | 109494, 30.88%, 0.835, 56.99% |
| 20260611 | 351232 | 161186, 45.89%, 0.540, 60.27% | 151575, 43.16%, 0.608, 55.86% | 114689, 32.65%, 0.828, 54.76% |
| 20260612 tail | 10806 | 4497, 41.62%, 0.476, 56.06% | 4473, 41.39%, 0.502, 54.05% | 4264, 39.46%, 0.557, 47.90% |

## Presence categories

Comparable bid rows are the 4617511 joined timestamps in the tables above.
New-only bid rows total 40451 timestamps.
New-only bid rows from the 20260607 Sunday segment between 22:00 UTC and 24:00 UTC total 40386 timestamps.
New-only bid rows outside that Sunday segment total 65 timestamps across all trading days.
New-only rows with trading_day 20260608 total 40393 timestamps.
Seven of those rows sit outside the June 7 segment.
The June 7 segment rows exist because the new export reads the 20260607 input file.
The baseline never read that file.
Session grouping assigns those rows to trading day 20260608.
Session grouping alone does not create those rows.
Baseline-only bid rows total 264 timestamps.
Baseline-only counts by old day index are 29, 42, 25, 15, 12, 24, 21, 77, and 19 for day_1 to day_9.
New ask rows total 4657962 rows because the old export has no ask side.
New ask counts by trading day are 427793, 452634, 446909, 507229, and 537519 for 20260601 to 20260605.
New ask counts continue with 566732, 540764, 579519, 568560, and 30303 for 20260608 to 20260612.
The old baseline contained 113 duplicate timestamp rows.
The diff removed those duplicate rows by keeping the first row per timestamp_ns.
Duplicate rows came from duplicate snapshot timestamps in the old per-file output.

## Censored counts under the new definitions

Merged accounting reports 4658167 spawned bid labels and 4658167 spawned ask labels.
Merged accounting reports 4657962 completed bid labels and 4657962 completed ask labels.
Auction censored origins total 205 bid origins and 205 ask origins.
Reseeded censored origins total 0 bid origins and 0 ask origins.
Flushed labels total 313 bid labels and 313 ask labels.
No filled row at 10 ms has a null toxic value in the merged output.
Filled horizon rows with null toxic at 100 ms total 20 rows in the merged output.
Filled horizon rows with null toxic at 1 second total 61 rows in the merged output.
Those counts match the exported censored_filled counts in accounting on every adverse horizon.
Censored at stream end counts are 0 at 10 ms, 20 at 100 ms, and 61 at 1 second.
Censored at session end counts are 0 on all adverse horizons.
Censored with no mid at fill counts are 0 on all adverse horizons.
Censored with no mid at check counts are 0 on all adverse horizons.
Censored at reseed counts are 0 on all adverse horizons.
Per-day censored and flushed counts are in results/new/accounting.parquet.
Merged flushed counts split by cause.
Midnight seam tails contribute 251 flushed labels per side.
The Friday file 20260605 contributes 36 flushed labels per side at its stream end.
The final trading day 20260612 tail contributes 26 flushed labels per side at the final stream end.
The sum is 313 flushed labels per side.
Merged censored at stream end counts also split by cause.
At 100 ms the total 20 is 11 at midnight seams plus 9 at the final stream end.
At 1 second the total 61 is 49 at midnight seams plus 3 at the Friday stream end plus 9 at the final stream end.
No per-file run recorded a reseed censor.
A continuous run can record reseed censors at the Sunday file. The seam section quantifies that case.

## Attribution notes

Filled flips run overwhelmingly from old filled to new unfilled.
That direction share is 99.2 percent of flips at 100 ms, 99.6 percent at 1 second, and 99.7 percent at 5 seconds.
The direction matches removal of false fills from the old scalar queue tracker.
The old tracker decremented one scalar for removals by orders behind the hypothetical order.
The old tracker also removed the full resting size for every cancel.
The output data alone cannot split the FIFO priority fix from the partial-cancel fix.
Both fixes were required for a causal queue model and both push in the same direction here.
The filled change share rises with horizon from 12.28 percent to 34.13 percent.
That pattern is consistent with spurious scalar decrements accumulating over longer windows.
That pattern is also consistent with the old expiry rule that accepted a fill recorded after the deadline.
These two statements are consistency checks and not isolated proof.
Same-delta-mid toxic flips prove the inclusive threshold component on that subset.
A flip with identical delta-mid under both exports can only come from the toxic rule change as both exports derive toxic exactly from delta-mid.
Internal checks found zero mismatches between toxic and delta-mid under either rule.
Same-delta-mid flips are 317921 of 1172159 flips at 10 ms.
Same-delta-mid flips are 392330 of 1115801 flips at 100 ms.
Same-delta-mid flips are 440329 of 934766 flips at 1 second.
Remaining toxic flips have changed delta-mid values.
Mean absolute delta-mid change among flips is 0.769 tick_quarters at 10 ms, 0.780 tick_quarters at 100 ms, and 0.901 tick_quarters at 1 second.
The new FIFO engine records fill consumption at fill events in queue order.
The old scalar tracker recorded fill time at the confirming cancel or modify event.
That fill-time change shifts the midprice captured at fill and the adverse check anchor.
The remaining toxic flips do not isolate paired-fill timing from queue-order changes or other label changes.
Output columns alone cannot separate those effects for the remaining flips.
I state only that the delta-mid shifts are consistent with a fill-time mechanism.
Session-open proximity does not concentrate filled changes.
Rows in the first five minutes after the 17:00 Central Time open change at 33.28 percent for the 5 second horizon.
The overall 5 second change share is 34.13 percent.
Sunday evening rows change at 46.19 percent for the 5 second horizon on 195513 joined rows.
The rest of the rows change at 33.60 percent for the 5 second horizon.
Coverage and grouping are different effects.
The 40386 new-only rows come from the June 7 UTC input file.
Session grouping assigns those rows to trading day 20260608.
The 195513-row Sunday-evening comparison uses matched rows only.
That population is Central Time Sunday evening rows present in both exports.
It measures label and grouping effects on matched rows.
It does not measure the new-only June 7 coverage rows.
Auction censoring covers 205 origins per side and cannot explain headline shares.
Reseeded censoring covers zero origins in the per-file merged accounting.
A continuous run can reseed-censor unfilled Friday origins at the Sunday file.
The seam section gives the Friday counts.
Instrument keying cannot explain changes on sampled files because each sampled file carries only symbol ESM6.
Sampled files for that check are 20260601, 20260602, 20260605, 20260608, and 20260611.

## Seam effects from the per-file run mode

The merged export in results/new/ stays as the per-file approximation artifact.
Dataset9 in results/dataset9/ is the censored modeling build.
Dataset9 is not bit-equivalent to one continuous single-stream run.
The headline diff stays valid for its own population.
That population compares the baseline with the merged export in results/new/.
It has 4617511 joined bid rows.
It includes 30302 joined bid rows from the partial trading day 20260612 tail.
Dataset9 censoring drops rows only from the modeling build.
It does not change the headline diff denominators.
Eight UTC midnight seams sit inside a trading day in the ten file inputs.
The seams are 00:00 UTC on 2026-06-02, 2026-06-03, 2026-06-04, and 2026-06-05.
The seams continue with 2026-06-08, 2026-06-09, 2026-06-10, and 2026-06-11.
Per-file accounting comes from results/new_perfile/.

| Seam (UTC) | Trading day | Tail file to head file | Flushed origins, both sides | Stream-end censored checks, 10 ms / 100 ms / 1 s | Impossible interval pairs | Shortest same-side interval across seam (ms) | Window rows dropped, both sides |
|---|---|---|---:|---|---:|---:|---:|
| 2026-06-02 00:00 | 20260602 | 20260601 to 20260602 | 52 | 0 / 0 / 5 | 2 | 44.808 | 140 |
| 2026-06-03 00:00 | 20260603 | 20260602 to 20260603 | 52 | 0 / 0 / 5 | 0 | 116.597 | 144 |
| 2026-06-04 00:00 | 20260604 | 20260603 to 20260604 | 58 | 0 / 0 / 4 | 2 | 58.623 | 156 |
| 2026-06-05 00:00 | 20260605 | 20260604 to 20260605 | 62 | 0 / 0 / 19 | 2 | 68.288 | 158 |
| 2026-06-08 00:00 | 20260608 | 20260607 to 20260608 | 72 | 0 / 0 / 2 | 2 | 14.827 | 166 |
| 2026-06-09 00:00 | 20260609 | 20260608 to 20260609 | 68 | 0 / 0 / 0 | 2 | 73.465 | 168 |
| 2026-06-10 00:00 | 20260610 | 20260609 to 20260610 | 70 | 0 / 0 / 0 | 2 | 51.063 | 170 |
| 2026-06-11 00:00 | 20260611 | 20260610 to 20260611 | 68 | 0 / 11 / 14 | 2 | 10.598 | 168 |

Flushed origins at the eight seams total 502.
That total is 251 bid origins plus 251 ask origins.
Stream-end censored adverse checks at the eight seams total 0 at 10 ms, 11 at 100 ms, and 49 at 1 second.
Same-side spawn intervals below 100 ms occur at seven seams.
Each such seam has one impossible pair per side.
The impossible pairs total 14.
For each affected side, the first post-seam spawn row is impossible under the continuous 100 ms timer.
The 2026-06-03 seam has shortest interval 116.597 ms and no impossible pair.
The configured horizons give a starting window, not a general bound on seam effects.
The pre-seam starting point is 6 seconds: a fill horizon of 5 seconds plus an adverse horizon of 1 second.
See horizons_ns and adverse_horizons_ns in scripts/export_days.py.
The post-seam starting point is 5 seconds, the longest bounded feature lookback in qsim/l2_features.py.
Midprice delta at 5 seconds and volatility_5s use a 5 second lookback.
Touch activity features use a 1 second lookback.
The midprice delta looks up the last snapshot at or before the row time minus 5 seconds.
An adverse check runs on the first eligible live event at or after its deadline, not necessarily at the deadline.
Recheck the window if the first usable head snapshot arrives after seam + 5 seconds or if no usable head snapshot exists by the first kept row's lookup cutoff.
Also recheck it if an adverse deadline falls before the seam but a late first eligible event falls on or after it.

Since_touch_change features have no time bound.
Their value depends on the last touch-size change at or before the row.
The first head row with both columns non-null is an upper bound on the times of the two touch resets, not the reset time itself.
On 2026-06-04 both elapsed values were already positive at that row: 2656626 ns for bid and 2772724 ns for ask.
This upper bound falls 0.101 seconds to 0.114 seconds after the seam in this data.
It adds 0 rows beyond the 5 second post-seam window.

Dataset9 censoring drops a seam row when timestamp_ns is in [seam - 6 seconds, seam + 5 seconds).
The rule extends the post-seam end to the first head row with both since_touch_change columns non-null if that row is later.
The rule also includes flushed origins as explicit keys.
The rule also includes stream-end censored tail rows as explicit keys.
The rule also includes impossible-interval first head spawns as explicit keys.

The retained artifacts support these cutoffs for this dataset.
At all eight seams, the first kept head row had a usable head snapshot at or before its 5 second lookup cutoff.
The retained snapshot used to verify this was 5.889 ms to 80.620 ms before the cutoff, and the first kept row's 5 second midprice delta was non-null at every seam.
All 518 distinct explicit keys fall inside the window in this data.
Explicit keys add 0 dropped rows beyond the window on every dataset9 day.
In the re-auditor's head-event probe, the per-file and carried spawn clocks converged by 3.215 seconds after each seam when given the same book events.
The re-auditor's spot checks for June 2, 3, and 11 found no kept spawn-time difference just outside the window.
Window rows total 1270 across both sides at the eight seams.
Pre-seam window rows in [seam - 6 seconds, seam) total 582.
Post-seam window rows in [seam, seam + 5 seconds) total 688.
The weekend boundary needs a separate rule.
It is not a UTC midnight seam.
File 20260605 ends trading day 20260605 on Friday.
No per-file run records a reseed censor.
In one continuous run the exporter reseeds the book at the Sunday file.
It reseeds before the first live Sunday event is processed.
See the bootstrap exit and _reseed_book in scripts/export_days.py.
The earlier weekend claim missed that reseed path.
The 3 pending Friday adverse checks at 1 second go through censored_at_reseed in a continuous run.
Per-file mode counts the same 3 checks as censored_at_stream_end.
The null toxic outcome is the same in both modes.
Unfilled active Friday origins differ.
A continuous reseed adds them to reseeded censored origins.
They produce no output row in a continuous run.
Per-file flush emits them with filled values equal to 0.
Friday flushed origins total 36 per side in file 20260605.
Filled Friday flushed origins total 24 bid plus 12 ask.
A continuous reseed flushes those filled rows with the same values.
Unfilled Friday flushed origins total 12 bid plus 24 ask.
Dataset9 drops those 36 unfilled rows.
The final stream end is genuine in both modes.
It is the trading day 20260612 tail in file 20260611.
It has 26 flushed labels per side.
It has 9 censored checks at 100 ms plus 9 at 1 second.
Dataset9 excludes that partial day.
The seam totals above exclude the final stream end.

| Trading day | Dataset9 day | Window rows dropped | Weekend rows dropped | Total rows dropped |
|---|---:|---:|---:|---:|
| 20260601 | 1 | 0 | 0 | 0 |
| 20260602 | 2 | 140 | 0 | 140 |
| 20260603 | 3 | 144 | 0 | 144 |
| 20260604 | 4 | 156 | 0 | 156 |
| 20260605 | 5 | 158 | 36 | 194 |
| 20260608 | 6 | 166 | 0 | 166 |
| 20260609 | 7 | 168 | 0 | 168 |
| 20260610 | 8 | 170 | 0 | 170 |
| 20260611 | 9 | 168 | 0 | 168 |

Dataset9 rows before censoring total 9255318.
Censored rows total 1306.
That total is 1270 window rows plus 36 weekend rows.
Dataset9 rows after censoring total 9254012.
Train now has 5876832 rows.
Validation now has 1081360 rows.
Test day 8 now has 1158868 rows.
Test day 9 now has 1136952 rows.
Split arithmetic is 9255318 - 1306 = 9254012.
Train drops 800 rows from days 1 to 6.
Validation drops 168 rows from day 7.
Test day 8 drops 170 rows.
Test day 9 drops 168 rows.
Filled rows with null toxic in censored dataset9 day files total 0 at 10 ms.
Filled rows with null toxic in censored dataset9 day files total 0 at 100 ms.
Filled rows with null toxic in censored dataset9 day files total 3 at 1 second.
Those 3 rows sit on trading day 20260605.
They are the filled Friday flushed rows with a pending 1 second check at the Friday end.
Per-file mode names that reason censored_at_stream_end.
A continuous run names it censored_at_reseed.
The null value is the same.
Residual differences can remain outside the censored windows.
Book and queue state in each per-file segment rests on that file bootstrap restatement.
The retained outputs do not prove that each restatement equals the carried book order for order at a seam.
A seed difference in a persisting order could affect later labels in that segment.
The window does not establish that the snapshot sequences match across modes.
The touch check bounds the reset times in the per-file head segment only.
Machine-readable seam counts are in results/seam_quantification.json and results/seam_censoring.json.

## Invariant checks

The invariant script checked every merged trading day file.
Output rows are unique on timestamp_ns and side on every trading day.
Long rows are unique on timestamp_ns, side, and horizon by construction from one row per timestamp and side.
Joined bid timestamps are distinct by the join key definition.
The snapshot chain identity holds on every trading day.
The feature chain identity holds on every trading day.
Spawned labels equal completed plus auction censored plus reseeded censored on each side and day.
Expired plus flushed labels equal completed labels on each side and day.
Output rows equal joined rows and dropped joined rows are zero on every day.
Completed labels minus dropped label rows without features equals output rows on every day.
File fill counts equal accounting fill counts for each side and horizon and day.
Exported censored filled counts equal file counts of filled rows with null toxic on each adverse horizon and day.
Pre-join censored counts equal the sum of the five censored reason counts on each adverse horizon and day.
Unfilled rows have null toxic and null delta-mid on every adverse horizon and day.
Every check passed and the script wrote ALL_OK True to results/invariant-check.txt.
The censored build check ran on results/dataset9/day_1.parquet to day_9.parquet.
It passed 173 checks and failed 0 checks.
Its output is in results/invariant-check-censored.txt and ends with ALL_OK True.
Spawned identity in the censored check adds dropped rows per side.
Fill counts in the censored check subtract dropped filled rows per day, side, and horizon.
Censored-filled counts in the censored check subtract dropped censored rows per day and horizon.
Expired plus flushed identity in the censored check subtracts all dropped rows per side.
The censored check permits no kept row in any seam window.
It also checks same-side intervals across seams in kept rows.
Snapshot chain, feature chain, and pre-join censored sums do not apply to censored files.
Those identities still refer to the uncensored merged accounting.
Filled rows with null toxic exist only in the censored counts above.
No filled row hides a null toxic outside those counts.

## Baseline artifact note

On-disk previous artifacts exist at data/one_day_val/day_1.parquet to day_9.parquet.
Reconstruction matched those artifacts exactly on filled and toxic columns for checked days 1, 2, 5, 7, and 8.
Row counts matched on every checked day.
The on-disk artifacts for days 1 to 7 carry all-null delta-mid columns.
The on-disk artifacts for days 8 and 9 carry delta-mid values with nulls only on unfilled rows.
The diff therefore uses the reconstructed baseline for every label comparison.
That choice keeps delta-mid comparable on all nine days.
The all-null delta-mid columns in days 1 to 7 are a pre-existing artifact defect.
No code defect in the frozen exporter was exposed by regeneration.
No repository file was changed by this ticket.

## Tests

The full test suite passed before regeneration with 269 tests.
The full test suite passed after regeneration with 269 tests.
The full test suite passed after the audit fixes with 269 tests.
No repository code was touched for the audit fixes.
No code was touched so no new test was added.

## Artifacts

The directory results/ is listed in .gitignore and artifacts stay local.
No large data file was committed by this ticket.
The merged export is in results/new/ at 382M total.
The merged accounting file is results/new/accounting.parquet at 25K.
The merged day files are results/new/day_1.parquet to day_10.parquet at 32M, 33M, 34M, 39M, 45M, 49M, 47M, 51M, 50M, and 2.2M.
The per-file export outputs are retained in results/new_perfile/ at 383M total for seam audit.
The reconstructed baseline copies are in results/baseline/ at 293M total.
Baseline day files are results/baseline/day_1.parquet to day_9.parquet at 26M, 27M, 27M, 30M, 34M, 36M, 36M, 39M, and 38M.
The censored dataset build output is in results/dataset9/ at 741M total.
The censored dataset day files are real files at results/dataset9/day_1.parquet to day_9.parquet.
The dataset train file is results/dataset9/train.parquet at 217M with 5876832 rows.
The dataset validation file is results/dataset9/val.parquet at 43M with 1081360 rows.
The dataset test file for day 8 is results/dataset9/test_day_8.parquet at 47M with 1158868 rows.
The dataset test file for day 9 is results/dataset9/test_day_9.parquet at 45M with 1136952 rows.
The staged dataset accounting file is results/dataset9/accounting.parquet at 25K with nine rows.
That accounting file holds pre-censor merged counts. It does not describe the censored day files by itself.
Seam counts and censoring counts are in results/seam_censoring.json at 14K.
Seam quantification output is in results/seam_quantification.json at 17K.
The censor script is results/censor_dataset9.py at 11K.
The split rebuild script is results/build_dataset9_censored.py at 1.3K.
The censored invariant script is results/check_invariants_censored.py at 5.8K.
The retained diff script is results/diff_labels.py at 8.9K.
Merged accounting input event totals match the sum of per-file live event counts by trading day.
Machine-readable diff statistics are in results/diff_stats.json at 18K.
Invariant check output for the merged export is in results/invariant-check.txt at 15K.
Invariant check output for the censored build is in results/invariant-check-censored.txt at 17K.
This report is at results/label-diff-report.md.
