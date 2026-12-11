# Bear leg purchase packet - ESH25 bear window

This packet prepares a manual Databento purchase by the account holder.
No purchase was made while preparing this packet.
No Databento account access, credential, or payment step was used while preparing this packet.
This packet records values for a later purchase and a later verification pass.
This packet computes no bear-leg metrics and it does not use bear-leg data for training or tuning.

## 1. Frozen values and sources

| Item | Value to use | Source |
|---|---|---|
| Dataset | GLBX.MDP3 | docs/expansion-plan.md purchase section |
| Schema | mbo | docs/expansion-plan.md purchase section |
| Portal symbol | ES.FUT | docs/expansion-plan.md purchase section |
| Portal symbology in | parent | docs/expansion-plan.md purchase section and installed databento 0.80.0 SType.PARENT |
| Portal symbology out | instrument_id | Installed databento 0.80.0 SType.INSTRUMENT_ID and results/dbn-gate-report.md recorded symbology |
| Target outright inside delivered files | ESH5 | docs/expansion-plan.md ESH25 bear leg row and results/dbn-gate-report.md July 2024 mapping evidence |
| Start inclusive | 2025-02-16T23:00:00Z (1739746800000000000) | docs/expansion-plan.md purchase table, ESH25 bear leg row |
| End exclusive | 2025-03-12T21:00:00Z (1741813200000000000) | docs/expansion-plan.md purchase table, ESH25 bear leg row |
| Start in Central Time | 2025-02-16 17:00 CST (UTC-6) | UTC start converted with America/Chicago rules in qsim/session.py |
| End in Central Time | 2025-03-12 16:00 CDT (UTC-5) | UTC end converted with America/Chicago rules in qsim/session.py |
| Quoted records | 390656429 | docs/expansion-plan.md purchase table, ESH25 bear leg row |
| Plan quoted cost | USD 36.67 | docs/expansion-plan.md purchase table, ESH25 bear leg row |
| Plan date | 2026-12-09 | docs/expansion-plan.md heading |

GitHub issue 7 adds no window, symbol, record count, or cost numbers.
Issue 7 requires delivered record counts to match the quoted counts for the frozen window.
Issue 7 also requires session metadata to flag the holiday session and the daylight-time transition.

## 2. Symbol form decision

- Type ES.FUT in the portal symbols field.
- Set symbology in to parent.
- Set symbology out to instrument_id.
- Do not type ESH5 as the portal order symbol.
- Do not type ESH25 as the portal order symbol.
- ESH5 is the raw symbol key for the target outright inside the delivered file metadata mappings.
- ESH25 is the plan shorthand for the March 2025 ES contract whose Databento raw symbol is ESH5.
- Installed databento 0.80.0 exposes SType.PARENT with value parent and SType.INSTRUMENT_ID with value instrument_id.
- The installed batch API submits encoding, compression, split duration, delivery, stype_in, and stype_out as separate request fields.
- The ESU24 gate file recorded parent in and instrument_id out.
- The July 2024 ESU24 gate file mapped raw symbol ESU4 to instrument_id 118.
- The same July 2024 gate file mapped raw symbol ESH5 to instrument_id 5002.
- The same July 2024 gate file also mapped other outright expiries and calendar spreads.
- The July 2024 evidence therefore shows a parent delivery with a mixed mapping, not a front-contract-only file.
- The repo research review states that ES.FUT includes calendar spreads such as ESH4-ESZ4.
- Expect the bear delivery to contain a parent mixture of outright expiries and spreads.
- The reader design from ticket 6 selects the exact ESH5 mapping and excludes spreads and other expiries by exact symbol.
- The plan sentence that parent resolution gives the front contract for the full range must not be read as a promise of ESH5-only files.
- Follow the quoted ES.FUT parent order and then filter by exact ESH5 mapping in processing.
- Do not substitute a continuous or front-month symbol for ES.FUT parent in this order.
- Do not assume an ESH5 instrument_id value for the 2025 files in the portal or in the verify runner.
- The verify runner reads the ESH5 instrument_id from each delivered file metadata mapping.

## 3. Delivery format and expected files

- Use DBN encoding.
- Use zstd compression.
- Use a split duration of one day.
- Turn split by symbol off.
- Leave any record limit unset if the portal offers a limit field.
- Databento daily files in the ESU24 gate evidence split at UTC midnight.
- Expect one file per UTC date from Sunday through Friday inside the frozen window.
- Expect file names in the form glbx-mdp3-YYYYMMDD.mbo.dbn.zst.
- Expect 22 files in total.
- Expect no file for Saturday 2025-02-22.
- Expect no file for Saturday 2025-03-01.
- Expect no file for Saturday 2025-03-08.
- Expect the first file to be partial because the window starts at 23:00Z on 2025-02-16.
- Expect the last file to be partial because the window ends exclusive at 21:00Z on 2025-03-12.
- The frozen window touches 18 trading days.
- The expected file count is 22 because Sunday UTC files hold the Sunday-evening open of the Monday trading day.
- The expected file count is also separate from the trading-day count because Monday to Thursday UTC files hold the evening open segment of the next trading day.
- The ESU24 bundle name list holds 76 Sunday-to-Friday UTC files and no Saturday files.
- The ESU24 UTC window from 2024-06-16 to 2024-09-11 has 88 UTC dates including 12 Saturdays, which gives 76 Sunday-to-Friday files.
- The ESU24 window has 63 Monday-to-Friday trading days, which confirms that file count and trading-day count are different counts.

## 4. Expected size

- The ESU24 bundle directory holds 76 .dbn.zst files by name and size listing only.
- The ESU24 bundle files total 14305037691 bytes by size listing only.
- No ESU24 bundle data file was opened to make the size estimate in this packet except the one gate file already documented in results/dbn-gate-report.md.
- ESU24 Monday-to-Friday UTC files average 226.1 MB each across 63 files.
- ESU24 Sunday UTC files average 4.8 MB each across 13 files.
- ESU24 quoted records are 892198780 in the plan purchase table.
- ESU24 compressed bytes per quoted record are about 16.03 bytes from the bundle size listing divided by the plan quoted record count.
- Scaling the bear quoted record count by 16.03 bytes per record gives a central size estimate of about 6.26 GB.
- Scaling by ESU24 average file sizes gives about 4.09 GB for 18 weekday files and 4 Sunday files.
- The bear quoted records imply about 21.7 million records per weekday file on average across 18 weekday files.
- The ESU24 quoted records imply about 14.2 million records per weekday file on average across 63 weekday files.
- The central records-scaled estimate is therefore the better planning value than the per-file average.
- Plan on a delivered size in the approximate range of 4.1 GB to 6.3 GB before compression variance.
- The central delivered-size estimate is about 6.26 GB.
- Keeping the original archive and the extracted files retains both copies.
- Two retained copies at the central estimate need 6.26 GB times 2, which is 12.52 GB.
- Allow at least 13 GB of free disk space for the retained archive plus the extracted delivery.
- Allow additional headroom above 13 GB for compression variance and unpacking work space.
- Treat the size range as an estimate from the ESU24 bundle sizes and the plan quoted record counts, not as a portal quote.

## 5. Session calendar for the frozen window

Trading-day assignment in this packet follows qsim/session.py.
A trading day opens at 17:00 Central Time on the prior evening under qsim/session.py.
Events at or after the 17:00 Central Time open belong to the next calendar date under qsim/session.py.
The plan flags trading day 2025-02-17 as a holiday session.
The plan states that Globex trades on 2025-02-17 while the cash equity market is closed.
The 18 trading days in the frozen window are 2025-02-17, 2025-02-18, 2025-02-19, 2025-02-20, 2025-02-21, 2025-02-24, 2025-02-25, 2025-02-26, 2025-02-27, 2025-02-28, 2025-03-03, 2025-03-04, 2025-03-05, 2025-03-06, 2025-03-07, 2025-03-10, 2025-03-11, and 2025-03-12.
No other holiday flag is asserted from repo sources for the remaining dates in this table.
Close times in the verify JSON are modeled closes only.
Friday modeled closes use 16:45 CT per the plan session rule, and other modeled closes use 16:00 CT.
Presidents Day trading day 2025-02-17 uses a modeled 16:00 CT close, and that close is unverified because repo evidence does not establish the actual Presidents Day ES close.
Check the portal date list for every Sunday-to-Friday UTC date in this table before payment.

| UTC file date | Weekday | Trading days touched | Holiday flag | DST flag | Segment note |
|---|---|---|---|---|---|
| 2025-02-16 | Sunday | 2025-02-17 | Yes, trading day 2025-02-17 Washington Birthday holiday session per plan | No | Window start segment 23:00Z to 24:00Z, Sunday-evening open of trading day 2025-02-17 |
| 2025-02-17 | Monday | 2025-02-17, 2025-02-18 | Yes, trading day 2025-02-17 Washington Birthday holiday session per plan | No | Main part of trading day 2025-02-17 plus 23:00Z open segment of trading day 2025-02-18 |
| 2025-02-18 | Tuesday | 2025-02-18, 2025-02-19 | No flag from repo sources | No | Main part of trading day 2025-02-18 plus open segment of trading day 2025-02-19 |
| 2025-02-19 | Wednesday | 2025-02-19, 2025-02-20 | No flag from repo sources | No | Main part of trading day 2025-02-19 plus open segment of trading day 2025-02-20 |
| 2025-02-20 | Thursday | 2025-02-20, 2025-02-21 | No flag from repo sources | No | Main part of trading day 2025-02-20 plus open segment of trading day 2025-02-21 |
| 2025-02-21 | Friday | 2025-02-21 | No flag from repo sources | No | Friday trading day only in this UTC file |
| 2025-02-23 | Sunday | 2025-02-24 | No flag from repo sources | No | Sunday-evening open segment 23:00Z to 24:00Z of trading day 2025-02-24 |
| 2025-02-24 | Monday | 2025-02-24, 2025-02-25 | No flag from repo sources | No | Main part of trading day 2025-02-24 plus open segment of trading day 2025-02-25 |
| 2025-02-25 | Tuesday | 2025-02-25, 2025-02-26 | No flag from repo sources | No | Main part of trading day 2025-02-25 plus open segment of trading day 2025-02-26 |
| 2025-02-26 | Wednesday | 2025-02-26, 2025-02-27 | No flag from repo sources | No | Main part of trading day 2025-02-26 plus open segment of trading day 2025-02-27 |
| 2025-02-27 | Thursday | 2025-02-27, 2025-02-28 | No flag from repo sources | No | Main part of trading day 2025-02-27 plus open segment of trading day 2025-02-28 |
| 2025-02-28 | Friday | 2025-02-28 | No flag from repo sources | No | Friday trading day only in this UTC file |
| 2025-03-02 | Sunday | 2025-03-03 | No flag from repo sources | No | Sunday-evening open segment 23:00Z to 24:00Z of trading day 2025-03-03 |
| 2025-03-03 | Monday | 2025-03-03, 2025-03-04 | No flag from repo sources | No | Main part of trading day 2025-03-03 plus open segment of trading day 2025-03-04 |
| 2025-03-04 | Tuesday | 2025-03-04, 2025-03-05 | No flag from repo sources | No | Main part of trading day 2025-03-04 plus open segment of trading day 2025-03-05 |
| 2025-03-05 | Wednesday | 2025-03-05, 2025-03-06 | No flag from repo sources | No | Main part of trading day 2025-03-05 plus open segment of trading day 2025-03-06 |
| 2025-03-06 | Thursday | 2025-03-06, 2025-03-07 | No flag from repo sources | No | Main part of trading day 2025-03-06 plus open segment of trading day 2025-03-07 |
| 2025-03-07 | Friday | 2025-03-07 | No flag from repo sources | No | Friday trading day only in this UTC file, last standard-time Friday before the DST transition |
| 2025-03-09 | Sunday | 2025-03-10 | No flag from repo sources | Yes, spring forward on 2025-03-09 | Sunday-evening open segment 22:00Z to 24:00Z of trading day 2025-03-10 after the Central Time spring forward |
| 2025-03-10 | Monday | 2025-03-10, 2025-03-11 | No flag from repo sources | Post-transition CDT segment | Main part of trading day 2025-03-10 plus 22:00Z open segment of trading day 2025-03-11 |
| 2025-03-11 | Tuesday | 2025-03-11, 2025-03-12 | No flag from repo sources | Post-transition CDT segment | Main part of trading day 2025-03-11 plus 22:00Z open segment of trading day 2025-03-12 |
| 2025-03-12 | Wednesday | 2025-03-12 | No flag from repo sources | Post-transition CDT segment | Partial file from 00:00Z to the frozen end at 21:00Z, exclusive |

The calendar table has 22 rows.
The expected file count is 22 files.
The two counts match by construction from the frozen UTC window with Saturdays excluded.
Saturday 2025-03-08 has no expected file and falls between the Friday file for trading day 2025-03-07 and the Sunday DST file for trading day 2025-03-10.
Central Time springs forward on Sunday 2025-03-09 under America/Chicago rules.
Trading day 2025-03-10 opens at 17:00 CDT on 2025-03-09, which is 22:00Z and one hour earlier in UTC than a standard-time Sunday open at 23:00Z.
Trading days 2025-03-03 through 2025-03-07 open at 23:00Z on the prior evening because those opens occur in CST.
Trading days 2025-03-10 through 2025-03-12 open at 22:00Z on the prior evening because those opens occur in CDT.

## 6. Cost provenance and uncertainty

- The plan quoted cost for the bear leg is USD 36.67.
- The plan quoted record count for the bear leg is 390656429.
- The only date attached to that quote in repo sources is the plan date 2026-12-09.
- No separate quote identifier is recorded in the plan for the bear leg.
- No separate quote date is recorded in the plan for the bear leg.
- No quote expiry date is recorded in the plan for the bear leg.
- Issue 7 was checked and it contains no cost or record count numbers.
- USD 36.67 must not be presented as a current live portal price.
- The live portal price and the live portal record count at purchase time are the values to check before payment.
- The plan statement that the two windows cost USD 120.43 against a USD 125 balance is a plan-time statement dated 2026-12-09.
- The plan statement that USD 4.57 remains after both purchases is not verified by this packet.
- Confirm the current account balance covers the live displayed bear-leg cost before payment.

## 7. User action checklist

1. Confirm a recorded freeze-gate PASS exists (ticket #5 commit 7e8d09c with the label-diff report in results/label-diff-report.md and tickets #1 through #5 committed and pushed to origin) and STOP if that recorded PASS is absent.
2. Keep this packet open while you complete the portal steps.
3. Sign in to Databento with your own account session.
4. Do not paste account credentials into repo files, chat, or bundle directories.
5. Open the historical data or batch download flow for a one-time historical purchase.
6. Select dataset GLBX.MDP3.
7. Enter symbol ES.FUT exactly as the portal symbol value.
8. Select the ES.FUT parent symbol entry if the portal shows a parent entry in autocomplete.
9. Set symbology in to parent.
10. Set symbology out to instrument_id.
11. Select schema mbo.
12. Enter start as 2025-02-16T23:00:00Z with UTC as the time zone.
13. Enter end as 2025-03-12T21:00:00Z with UTC as the time zone and treat the end as exclusive.
14. Confirm in the portal that the end bound is exclusive before payment, or adjust the entered end by one tick or one second per the portal end semantics recorded in section 10 of this packet, and STOP if the portal leaves end exclusivity unclear.
15. Select encoding DBN.
16. Select compression zstd.
17. Set split duration to day.
18. Set split by symbol to off or no.
19. Leave any record limit unset if the portal offers a record limit field.
20. Leave pretty price and pretty timestamp options off if the portal offers those options for this DBN order.
21. Confirm at least 13 GB of free disk space plus headroom for the retained archive and extracted delivery (central estimate 6.26 GB times 2 retained copies is 12.52 GB).
22. Read the portal cost and record count panel before submission.
23. Compare the displayed record count with 390656429 before payment.
24. Compare the displayed cost with the plan quoted cost USD 36.67 and treat USD 36.67 as a plan quote only.
25. Confirm the account balance covers the live displayed cost before payment.
26. Submit the paid order only after every check in this checklist passes.
27. Save the confirmation details with the bundle, including any order or job identifier, the displayed record count, and the displayed cost.
28. Download the delivery and keep the original delivery archive unchanged if the portal wraps the files in an archive.
29. Unpack the delivery if needed so that the .dbn.zst files sit directly in one bundle directory.
30. Do not rename, trim, edit, or delete delivered .dbn.zst files before verification.
31. Run the verify runner on the bundle directory with the command in section 9.
32. Keep the verify JSON summary with the bundle records.
33. Do not run training, tuning, or metric evaluation on bear-leg data as part of this purchase step.

## 8. Stop conditions

- STOP before any portal step if no recorded freeze-gate PASS exists (ticket #5 commit 7e8d09c, label-diff report in results/label-diff-report.md, and tickets #1 through #5 committed and pushed to origin).
- STOP before payment if the portal does not offer dataset GLBX.MDP3 with schema mbo and symbol ES.FUT with parent in and instrument_id out.
- STOP before payment if the portal resolves ES.FUT to a continuous or front-month contract only.
- STOP before payment if the portal forces a single expiry selection in place of ES.FUT parent.
- STOP before payment if the portal preview window in UTC differs from start 2025-02-16T23:00:00Z and end exclusive 2025-03-12T21:00:00Z by any amount.
- STOP before payment if the portal leaves it unclear whether the end bound 2025-03-12T21:00:00Z is exclusive, and record the portal wording for review.
- STOP before payment if at least 13 GB of free disk space plus headroom is not available for the retained archive and extracted delivery (central estimate 6.26 GB times 2 retained copies is 12.52 GB).
- STOP before payment if the portal time zone control cannot be set to UTC for the start and end values.
- STOP before payment if the displayed record count differs from 390656429.
- STOP before payment if the displayed cost differs from USD 36.67, and record the displayed cost for review before any decision to proceed.
- STOP before payment if a one-day split cannot produce one .dbn.zst file per UTC date without splitting by symbol.
- STOP before payment if the portal date list omits any Sunday-to-Friday UTC date in the calendar table in section 5.
- STOP before payment if the portal date list shows a different holiday or DST handling for 2025-02-17 or 2025-03-09 than the session flags recorded here, and record the portal wording for review.
- After delivery, keep the files unchanged and report the verify JSON and error lines if the verify runner exits with a non-zero code.
- After delivery, do not rename files or trim a file to force a pass.

## 9. Reader and verification readiness

- The reader in qsim/dbn_ingest.py already accepts a target_symbol parameter on convert_dbn_file.
- The reader selection function requires an exact outright symbol match in the metadata mapping.
- The reader rejects spread target symbols and missing target symbols.
- Synthetic ESH5 reader tests were added in tests/test_dbn_ingest.py for ticket 7.
- No qsim reader code change was required for ticket 7.
- Ticket 8 processing can call convert_dbn_file on each bear file with target_symbol set to ESH5.
- The verify runner is results/run_bear_verify.py.
- Run the verify runner from the repo root with .venv/bin/python results/run_bear_verify.py followed by the bundle directory path.
- The verify runner lists .dbn.zst files in the bundle directory and compares their filename dates with the 22 expected UTC file dates.
- The verify runner also reports the 18 expected trading days and the holiday and DST flags for each expected file date.
- The verify runner reads metadata only for each file and it does not iterate MBO records.
- The verify runner reports the ESH5 instrument_id values from each file mapping when ESH5 is present.
- The verify runner reports mapped outright symbols and mapped spread symbols per file from metadata only.
- The verify runner requires metadata symbols to equal ES.FUT, stype_in to equal parent, and stype_out to equal instrument_id in every file.
- A PASS requires exact UTC daily split bounds for every file.
  For each UTC date, take the later of midnight and the frozen start, and the earlier of the next midnight and the frozen exclusive end.
  Interior dates use full UTC days, and the first and last dates use clipped partial days.
- The installed `databento_dbn` `Metadata.start` and `Metadata.end` docs describe query bounds or first and last record timestamps for split files.
  The July 3 gate report records `1719964800000000000` to `1720051200000000000`, exactly one UTC day.
  Its end is the next UTC midnight, not a last record within that day.
  This supports the split-range convention but does not establish that all Databento split files use it.
- Inward bounds away from the two frozen window edges can describe record spans.
  Such bounds yield `UNVERIFIED` with exit code 1 if no hard check fails.
  `UNVERIFIED` does not establish split coverage and is not a pass.
- A late first-file start or an early last-file end fails the frozen edges under the expected split-range convention.
  If Databento confirms that those fields describe observed records, coverage remains unverified rather than proven incomplete.
  A record span cannot show whether the requested interval included time before the first record or after the last record.
- Both `FAIL` and `UNVERIFIED` name the file and metadata field when a field fails its check.
- Session closes in the verify JSON are modeled closes (16:00 CT, and 16:45 CT on Fridays per the plan session rule).
- The modeled close for Presidents Day trading day 2025-02-17 is unverified and modeled only.
- The verify runner writes a JSON summary with files, per-file target IDs, missing dates, extra dates, flags, errors, and coverage warnings.
- The verify runner exits with code 2 and a clear error message when the bundle directory is missing.
- The verify runner exits with code 2 and a clear error message when the bundle directory holds no .dbn.zst files.
- The verify runner exits with code 1 when a file is missing, an extra dated file is present, metadata cannot be read, the dataset or schema differs, ESH5 is absent from a file mapping, the recorded order differs from ES.FUT with parent in and instrument_id out, a required metadata field is missing, or metadata bounds fall outside the clipped UTC daily split segment or violate a frozen window edge.
- The verify runner exited with code 2 on a missing directory test and on an empty directory test during ticket 7 testing.
- The verify runner passed on a synthetic bundle of 22 tiny DBN files during ticket 7 testing with exit code 0.
- The verify runner failed with exit code 1 on a synthetic bundle with one expected file removed during ticket 7 testing.
- Metadata access was fast on synthetic compressed files during ticket 7 testing, with a maximum per-file metadata read time below 0.001 seconds on the tiny synthetic bundle.
- Real file metadata read time can vary with the first compressed block in each real file, so use the per-file metadata_read_seconds values in the JSON summary for the real bundle timing.
- The verify runner reports plan_quoted_records as 390656429 from the plan purchase table.
- The verify runner sets delivered_records_counted to null because this metadata-only verifier does not count delivered records.
- Ticket 8 ingestion must count delivered records and compare that count with 390656429 before treating issue 7 record-count acceptance as closed.

## 10. Unknowns to confirm in the portal

- Confirm the live displayed record count before payment.
- Confirm the live displayed cost before payment.
- Confirm that the portal field labels for parent, instrument_id, split duration, and split by symbol match the values in section 7.
- Confirm whether the portal delivery arrives as loose files or as an archive wrapper.
- Confirm that the portal date list includes the Sunday file for 2025-02-16 and the Monday holiday-session file for 2025-02-17.
- Confirm that the portal date list includes the Sunday DST file for 2025-03-09.
- Confirm the ESH5 instrument_id per delivered file from the verify JSON summary after download.
- Confirm the delivered record count by ticket 8 ingestion before treating issue 7 record-count acceptance as closed.
- Confirm in the portal before payment that the end bound 2025-03-12T21:00:00Z is treated as exclusive.
- The installed databento batch API documents an exclusive end, but portal UI end behavior is not established by repo evidence.
- If the portal treats the end as inclusive, adjust the entered end by one tick or one second per the portal end semantics recorded in this section and record the adjustment with the bundle.
- An inclusive misread changes the records in the last file without changing the 22-file count, so the file count alone cannot detect an inclusive misread.
- STOP before payment if the portal leaves end exclusivity unclear.
