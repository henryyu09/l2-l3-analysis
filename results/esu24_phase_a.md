# Ticket 8 Phase A probe and ETA gate

Gate file: data/ES-20240616-20240911/glbx-mdp3-20240617.mbo.dbn.zst.
Only this one ESU24 file was converted and exported for the probe.
Bear data under data/ES-20250216-20250312 was not opened in any form.
No exporter or reader code was changed for the probe.

## Measured timings

Conversion with qsim.dbn_ingest.convert_dbn_file target ESU4 took 49.1 seconds wall (48.3 seconds inside the ingest report).
Total records decoded were 15591987.
Selected ESU4 records written were 9031337.
Selected fraction on this roll-week Monday was 57.9 percent.
The selected instrument id was 118 (ESU4).
Converted parquet size was 59 MB for 9031337 rows.

Exporter single-stream run on the one converted file (_process_files for 20240617 alone) took 1001.0 seconds wall.
Live input events replayed were 9022726 across trading days 20240617 and a 20240618 slice.
Snapshots captured were 7639518.
Labels spawned were 608684 in total for both sides across both sliced days.
Book apply cumulative time was 23.9 seconds over 9031337 calls (2.4 percent of wall).
Feature collect cumulative time was 16.9 seconds (1.7 percent of wall).
Label spawn cumulative time was 2.5 seconds.
Residual time was about 958 seconds (95.6 percent of wall).
The residual contains the stream_day_mbo row generator, the per-event label loop, the per-timestamp expiry loop, Book.snapshot capture, adverse checks, and per-day finalize joins.
Peak RSS in the probe process was about 4.2 GB.

## Projection for all 76 files

Bundle size is 14305037691 bytes for 76 files.
The roll-week files through 20240621 total 985082049 bytes and about 60.0M records at the Monday bytes-per-record rate.
Selected events in the roll week are estimated at 34.7M using the Monday selected fraction of 57.9 percent.
Files after 20240621 total 13319955642 bytes and about 826.6M records.
Post-roll selected fraction is estimated at 85 to 91 percent, using 90.9 percent measured on the 20240703 gate file.
Total selected events are projected at 737M to 801M.
Exporter rate measured is 110.9 seconds per million selected events.
Sequential exporter wall is projected at 22.7 to 24.7 hours.
At 3 workers the exporter wall is projected at 7.6 to 8.2 hours.
Conversion at 3 workers adds about 0.3 to 0.5 hours.
Phase B wall is therefore projected at about 8 to 8.6 hours.
This exceeds the 6 hour gate in all plausible cases.
The gate would only pass if the post-roll selected fraction fell below about 62 percent, which contradicts the 90.9 percent gate measurement.

## Chosen design (ready to run, not launched)

Segments are weekly Sun-Fri UTC file groups as one _process_files stream each (13 segments, last segment Sun-Wed).
No trading day is split across segments.
Inside a segment, book, label timers, and feature history carry across UTC midnight.
At a segment start the Sunday bootstrap snapshot seeds an empty book, matching the continuous weekend reseed.
Labels and per-trading-day feature history start empty at segment start, matching continuous processing because features are computed per trading day partition.
At a segment end (Friday close, or Wednesday close for the last segment) remaining labels flush with observed fills and pending adverse checks stay null, matching a continuous session end finalize.
Segment boundaries are censored with the Ticket 5 weekend rule (pre 6s plus post 5s window extended to first both-non-null since-touch-change timestamp, unfilled flushed Friday origins dropped, filled flushed rows kept).
Parallelism is capped at 3 workers for conversion and for export.
Pipeline driver is written at scripts/esu24_pipeline.py (not run in full).
Censor driver is written at scripts/esu24_censor.py (not run).
Evaluation driver and helpers are written at scripts/esu24_evaluate.py and qsim/esu24_eval.py with 6 passing unit tests in tests/test_esu24_eval.py.

## Disk projection

Converted parquets project to about 5.1 GB at 6.5 bytes per selected row.
Raw session parquets project to about 1.5 GB (probe day file was 23 MB for 588432 rows, about 37M output rows projected over 63 trading days).
Final censored session parquets are similar to raw and stay local and gitignored.
Peak disk with converted plus raw plus final coexisting is about 8 GB against 318 GB available.
Disk is not a constraint.

## Options

Option 1 is exporter hot-loop optimization with equivalence proof before any full run.
First step is a cProfile run on the converted Monday file (about 20 minutes) to split the 958 second residual among the row generator, label loop, expiry loop, and snapshot capture.
Likely targets are skipping label dispatch for ADD and side-matched TRADE events (provable no-ops in ActiveLabel.on_event), dispatching CANCEL/MODIFY/FILL only to labels tracking the order or price, and heap-based label expiry.
Equivalence proof would be the existing session export tests plus synthetic cases plus a row-for-row diff of the optimized exporter against the probe output on 20240617.
Expected optimized Monday file time is roughly 300 to 500 seconds, giving an export wall of roughly 2.4 to 4 hours at 3 workers.
Option 1 changes scripts/export_days.py only, with no qsim semantic change, and the change would be called out explicitly.

Option 2 is to waive the 6 hour gate and run the unoptimized weekly segments at 3 workers.
Phase B wall would be about 8 to 8.6 hours unattended, plus censoring and evaluation time.
This option has no code-change risk and needs Main approval to exceed the gate.

Option 3 (not recommended) is smaller segments for load balance.
Total work does not fall, makespan is already near total divided by 3 because the longest weekly segment is about 3.4 hours, and splitting trading days would add Ticket 5 style seam censoring at every sub-segment boundary.

Four workers (not recommended) would still land near the gate and risks memory thrash because one probe worker peaked at about 4.2 GB.

## Gate verdict

STOP before the full run per the Phase A gate rule.
Main approval is needed for Option 1 (optimization first) or Option 2 (waive gate and run as designed).
