# Bear leg delivery report - ESH25 frozen window

## Bundle identification

The delivered bear bundle is data/ES-20250216-20250312.
Identification evidence is the 22 filenames glbx-mdp3-YYYYMMDD.mbo.dbn.zst with UTC dates from 2025-02-16 to 2025-03-12 inside the frozen window.
The bundle directory also holds condition.json, manifest.json, and metadata.json from the delivery.
The retained delivery archive is data/GLBX-20261211-4FF6LRN6SF.zip at 6411474210 bytes with the same 25 entries.
The metadata.json query records dataset GLBX.MDP3, schema mbo, symbols ES.FUT, parent in, instrument_id out, start 1739746800000000000, end 1741813200000000000, DBN encoding, zstd compression, split by day, and split by symbol off.
The other data directories are not the bear bundle.
Data/ES-20240616-20240911 holds 2024 ESU24 window files.
Data/GLBX-20260615-X8CTJLESUP holds June 2026 files and was not opened.

## Metadata verification

The verifier command was .venv/bin/python results/run_bear_verify.py data/ES-20250216-20250312 from the repo root.
The verifier verdict is PASS.
The verifier exit code is 0.
The verifier checked 22 files against 22 expected file dates.
Missing dates are an empty list.
Extra dates are an empty list.
Verifier errors are an empty list.
Coverage warnings are an empty list.
The PASS verdict means every file records exact UTC daily split bounds clipped to the frozen window.
The first file metadata start equals the frozen start 1739746800000000000.
The last file metadata end equals the frozen exclusive end 1741813200000000000.
No UNVERIFIED record-span outcome occurred.
No delivered file was trimmed, renamed, or edited.
The verifier JSON summary is at data/ES-20250216-20250312/bear-verify-summary.json by the verifier default output path behavior.
File inventory matches the expected 22 Sunday-to-Friday UTC dates with no Saturday files.
Expected dates present are 2025-02-16, 2025-02-17, 2025-02-18, 2025-02-19, 2025-02-20, 2025-02-21, 2025-02-23, 2025-02-24, 2025-02-25, 2025-02-26, 2025-02-27, 2025-02-28, 2025-03-02, 2025-03-03, 2025-03-04, 2025-03-05, 2025-03-06, 2025-03-07, 2025-03-09, 2025-03-10, 2025-03-11, and 2025-03-12.
ESH5 instrument id is 5002 in every one of the 22 files.
Mapped instrument count is 41 in each file from 2025-02-16 through 2025-03-07.
Mapped instrument count is 46 in each file from 2025-03-09 through 2025-03-12.

## Session flags

The holiday trading day 2025-02-17 is flagged by the verifier.
Files 2025-02-16 and 2025-02-17 touch holiday trading day 2025-02-17.
The Central Time offset changes on UTC file date 2025-03-09 from the spring forward.
The verifier labels file 2025-03-09 with the spring forward text and with the text that trading day 2025-03-10 opens Sun 2025-03-09 17:00 CDT at 22:00Z.
The verifier also labels file 2025-03-10 with the trading day 2025-03-10 open text.
No other holiday flag is reported by the verifier in this window.

## Record counting method

The quote counts total delivered records in the delivered files.
Evidence for the total basis is the packet purchase semantics for the ES.FUT parent order with later exact ESH5 filtering in processing.
Evidence for the total basis is also the exact total match reported in the count results section of this report.
Counting used DBN version 3 record framing over zstd-decompressed streams.
Each file starts with an 8 byte magic and length header plus a metadata block that the counter skips by the per-file metadata length.
Each record length byte times 4 gives the record size in bytes.
Record type is the byte at offset 1 from the record start.
Instrument id is the little-endian u32 at offset 4 from the record start.
Every delivered record in this bundle is a 56 byte MBO record with length byte 14 and record type 0xa0.
The counter streams 16 MB decompressed chunks with a small carry buffer and never holds a whole file in memory.
The counter uses a numpy strided fast path only when every record in a chunk verifies as length byte 14 and record type 0xa0.
The counter falls back to a per-record framing walk for any chunk that fails the fast path verification.
The fallback walk processed 0 records in this bundle because every chunk passed fast path verification.
Three parallel file workers ran the count with one file per worker at a time.
Files were opened read-only.
Leftover bytes are 0 in every file.
Decompressed bytes minus header and metadata bytes equals total records times 56 in every file.

## Gate-file validation of the counting method

The ticket 6 gate file is now at data/ES-20240616-20240911/glbx-mdp3-20240703.mbo.dbn.zst.
The gate report path data/GLBX-20261210-NTU9LN36YE/glbx-mdp3-20240703.mbo.dbn.zst no longer exists as a directory path.
Known gate totals from results/dbn-gate-report.md are 5576594 total decoded records and 5069539 selected ESU4 records.
The framing counter with the fast path reproduced 5576594 total records and 5069539 selected records exactly.
The framing walk-only path reproduced 5576594 total records and 5069539 selected records exactly.
The independent databento DBNStore to_ndarray path reproduced 5576594 total records and 5069539 selected records exactly.
Gate counting time was 0.571 seconds with the fast path and 2.988 seconds with the walk-only path on one worker.

## Record counts against the quote

Total delivered records are 390656429.
The quoted record count is 390656429.
Delta against the quote is 0 records.
Delta as a percentage of the quote is 0.00%.
MBO records are 390656429 and non-MBO records are 0.
Selected ESH5 records with instrument id 5002 are 319409234.
Selected ESH5 records are 81.7622 percent of total delivered records.
The selected subset count is reported for information only and is not the quote basis.
Counting elapsed time was 17.2 seconds for 22 files with 3 workers.

| UTC file date | Total records | Selected ESH5 records | ESH5 instrument id |
|---|---|---|---|
| 2025-02-16 | 71236 | 52192 | 5002 |
| 2025-02-17 | 1146073 | 926354 | 5002 |
| 2025-02-18 | 9282028 | 8282322 | 5002 |
| 2025-02-19 | 9139603 | 8182686 | 5002 |
| 2025-02-20 | 12438843 | 11190919 | 5002 |
| 2025-02-21 | 16297991 | 14437865 | 5002 |
| 2025-02-23 | 214544 | 166237 | 5002 |
| 2025-02-24 | 15969608 | 13773485 | 5002 |
| 2025-02-25 | 21686205 | 18626451 | 5002 |
| 2025-02-26 | 18593606 | 16093015 | 5002 |
| 2025-02-27 | 25890889 | 22484111 | 5002 |
| 2025-02-28 | 24752020 | 21152187 | 5002 |
| 2025-03-02 | 272721 | 193347 | 5002 |
| 2025-03-03 | 27515545 | 23400950 | 5002 |
| 2025-03-04 | 33572949 | 27890121 | 5002 |
| 2025-03-05 | 26782301 | 21504583 | 5002 |
| 2025-03-06 | 27962978 | 22445377 | 5002 |
| 2025-03-07 | 28572669 | 22800193 | 5002 |
| 2025-03-09 | 927951 | 553693 | 5002 |
| 2025-03-10 | 29171513 | 22411853 | 5002 |
| 2025-03-11 | 34727027 | 24573422 | 5002 |
| 2025-03-12 | 25668129 | 18267871 | 5002 |

## Discrepancies and compliance

No discrepancy exists between delivered total records and the quoted record count.
No missing file exists and no extra file exists.
No verifier error exists and no coverage warning exists.
The only documentation discrepancy is the stale gate file path in results/dbn-gate-report.md.
This pass used counts and metadata only on bear data.
No training, tuning, or metric evaluation used bear data in this pass.
No conversion to parquet ran in this pass.
No replay validation ran in this pass.
No delivered data file was edited.
No qsim or results code was changed for this pass apart from this report.
The scratch counting scripts were kept outside the repo at /tmp/bear_counter.py and /tmp/bear_count_run.py.
