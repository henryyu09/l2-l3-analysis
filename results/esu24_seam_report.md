# ESU24 seam report

Segmented processing used weekly segments (Sunday file plus Monday-Friday files, last segment Monday-Wednesday) as one stream each.
No trading day is split across segments.
Inside a week, book, labels, and feature history carry across UTC midnight with no seam.
Segment starts seed the book from the Sunday snapshot bootstrap, matching the continuous weekend reseed.
Segment end Friday labels flush with observed fills, matching a continuous session end finalize.
Censoring follows the Ticket 5 weekend rule: window [seam-6s, seam+5s) extended to the first timestamp with both since-touch-change features non-null, plus unfilled flushed Friday origins dropped and filled flushed rows kept.

Total rows before censoring: 42694419.
Total rows after censoring: 42692887.
Total dropped: 1532.
Bear data under data/ES-20250216-20250312 was not opened in any form for this ticket.

| boundary | seam UTC | prev trading day | first trading day | flushed bid | flushed ask | unfilled flushed dropped | filled flushed kept | post window rows | pre window rows | window hi offset s |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| stream_start seg0 | 2024-06-16T22:00:00+00:00 |  | 20240617 |  |  |  |  | 75 |  | 5.0 |
| weekend_segment_start seg1 | 2024-06-23T22:00:00+00:00 | 20240621 | 20240624 | 18 | 18 | 36 | 0 | 76 | 0 | 5.0 |
| weekend_segment_start seg2 | 2024-06-30T22:00:00+00:00 | 20240628 | 20240701 | 34 | 34 | 41 | 27 | 80 | 0 | 5.0 |
| weekend_segment_start seg3 | 2024-07-07T22:00:00+00:00 | 20240705 | 20240708 | 26 | 26 | 21 | 31 | 82 | 0 | 5.0 |
| weekend_segment_start seg4 | 2024-07-14T22:00:00+00:00 | 20240712 | 20240715 | 24 | 24 | 48 | 0 | 88 | 0 | 5.0 |
| weekend_segment_start seg5 | 2024-07-21T22:00:00+00:00 | 20240719 | 20240722 | 27 | 27 | 33 | 21 | 90 | 0 | 5.0 |
| weekend_segment_start seg6 | 2024-07-28T22:00:00+00:00 | 20240726 | 20240729 | 23 | 23 | 36 | 10 | 80 | 0 | 5.0 |
| weekend_segment_start seg7 | 2024-08-04T22:00:00+00:00 | 20240802 | 20240805 | 26 | 26 | 31 | 21 | 96 | 0 | 5.0 |
| weekend_segment_start seg8 | 2024-08-11T22:00:00+00:00 | 20240809 | 20240812 | 27 | 27 | 20 | 34 | 90 | 0 | 5.0 |
| weekend_segment_start seg9 | 2024-08-18T22:00:00+00:00 | 20240816 | 20240819 | 24 | 24 | 40 | 8 | 84 | 0 | 5.0 |
| weekend_segment_start seg10 | 2024-08-25T22:00:00+00:00 | 20240823 | 20240826 | 23 | 23 | 41 | 5 | 72 | 0 | 5.0 |
| weekend_segment_start seg11 | 2024-09-01T22:00:00+00:00 | 20240830 | 20240902 | 28 | 28 | 34 | 22 | 74 | 0 | 5.0 |
| weekend_segment_start seg12 | 2024-09-08T22:00:00+00:00 | 20240906 | 20240909 | 32 | 32 | 38 | 26 | 90 | 0 | 5.0 |
| stream_end seg12 | 2024-09-11T20:59:59.839780+00:00 |  | 20240911 | 24 | 24 | 36 | 12 | 0 |  |  |

Per-day reconciliation is in results/esu24_seam_counts.json.
Merged per-day accounting is in results/esu24_session/accounting.parquet.
