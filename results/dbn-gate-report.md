# DBN gate report - ESU24 one-day instrument gate

Verdict: PASS. Touch validation mismatches: 0.

## File and library

Gate file: `data/GLBX-20261210-NTU9LN36YE/glbx-mdp3-20240703.mbo.dbn.zst`.
Only this one day file was opened for the gate.
Databento library version: 0.80.0 (databento-dbn unknown).
Polars version: 1.41.2.
Python version: 3.11.5.
Annotation added after the recorded run: versions observed now are databento 0.80.0, databento-dbn 0.61.0, polars 1.41.2, python 3.11.5.
The replay evidence below predates the pinned-version banner in the gate script.
No rerun was performed for this annotation.
Dataset: GLBX.MDP3. Schema: mbo.
Recorded symbology: parent in, instrument_id out.
DBN version: 3. Metadata window: 1719964800000000000 to 1720051200000000000.
The reader streams records one at a time from the databento decoder.
Selected rows collect in chunks of 250000 rows and flush to parquet parts.
No whole-day frame is built during conversion.
Peak RSS after conversion: 674 MB.
Peak RSS at end of gate run: 3061 MB.
Validation replay scope: full day.

## Instrument selection

Target outright symbol: ESU4.
Target expiry: 2024-09.
Selected instrument ids: [118].
Selection rule: the metadata symbology mapping must map the exact target symbol to the instrument id.
Symbols with a dash are calibration spreads or combos and never pass.
Outright symbols for other expiries do not pass for this target.
Records with no mapping entry are counted as unknown and never pass.
Mapped instruments in file metadata: 41 (21 outright, 20 spreads).

| instrument_id | symbol | kind | records | selected |
|---:|---|---|---:|---|
| 118 | ESU4 | outright | 5069539 | True |
| 183748 | ESZ4 | outright | 482199 | False |
| 5002 | ESH5 | outright | 18757 | False |
| 46995 | ESU4-ESZ4 | spread | 4086 | False |
| 18404 | ESU4-ESH5 | spread | 851 | False |
| 42035970 | ESU4-ESM5 | spread | 600 | False |
| 8232 | ESZ4-ESM5 | spread | 450 | False |
| 13388 | ESZ4-ESH5 | spread | 46 | False |
| 42010823 | ESZ4-ESU5 | spread | 28 | False |
| 6188 | ESM5-ESU5 | spread | 12 | False |
| 42035063 | ESH5-ESU5 | spread | 12 | False |
| 42017776 | ESU4-ESU5 | spread | 7 | False |
| 4916 | ESM5 | outright | 4 | False |
| 18812 | ESH5-ESM5 | spread | 3 | False |

## Conversion counts

Total records decoded: 5576594.
MBO records: 5576594.
Non-MBO records: 0. By type: {}.
Selected records written: 5069539.
Excluded by kind: {'outright': 500960, 'spread': 6095}.
Selected action counts (raw codes): {'R': 1, 'A': 1972304, 'T': 186497, 'F': 469005, 'C': 1959706, 'M': 481701, 'N': 325}.
Selected side counts (raw codes): {'N': 374, 'B': 2503199, 'A': 2565966}.
Selected records with the snapshot flag: 13145.
Converted parquet: `results/dbn-gate-20240703/esu4-20240703.mbo.dbn.parquet`.

## Touch validation

Converted events replay through stream_day_mbo into Book.
An independent level-totals tracker applies the same stream through separate code.
At each F_LAST boundary the bid and ask touch price, quantity, and order count must match exactly.
Events replayed: 5069539.
Boundaries checked: 4096067.
Mismatches: 0.
Total absolute touch quantity difference: 0.
Crossed boundaries: 828.
Single instrument in replayed stream: 118.
Events with no instrument id: 0.
Final touch: bid (22362, 17, 6), ask (22363, 17, 8).

## Timings

Decode and convert: 18.9 seconds.
Write converted parquet: 0.3 seconds.
Validation replay: 461.8 seconds.
Gate run total: 481.1 seconds.

## Limitations

This gate opens one day file only.
Bulk conversion of the remaining days stays out of scope for ticket 6.
Daily files split at UTC midnight.
Each file starts with a snapshot preamble, so book replay can start from the snapshot records.
Session-aligned slicing across files is still needed before label export.
No definition records were present to check unless the counts above show them.
Instrument classes come from metadata symbology symbols in this file.
