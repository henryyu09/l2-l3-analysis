# Trial registry - Ticket 8 ESU24

Every configuration tried in this ticket is appended here. The file is append only. Brier score is the primary selection metric. AUC never selects a model.

| timestamp_utc | fold | side | stage | fill_horizon_s | adverse_horizon_s | model | filter | outcome_brier | notes |
|---|---|---|---|---:|---:|---|---|---:|---|
| 2026-12-12T17:19:16+00:00 | 1 | BID | stage1 | 1 |  | lr | headline | 0.209768 | train stride 20 val days 20240730-20240812 censored_filled_tox1s_at_1s=0 |
| 2026-12-12T17:19:16+00:00 | 1 | BID | stage1 | 1 |  | lr | sunday_included | 0.206643 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T17:19:16+00:00 | 1 | BID | stage1 | 1 |  | lr | holiday_without | 0.209768 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T17:19:16+00:00 | 1 | BID | stage1 | 0.1 |  | lr | headline_exploratory | 0.055063 | exploratory train stride 20 |
| 2026-12-12T17:19:16+00:00 | 1 | BID | stage1 | 0.1 |  | lr | sunday_included_exploratory | 0.053699 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T17:19:16+00:00 | 1 | BID | stage1 | 0.1 |  | lr | holiday_without_exploratory | 0.055063 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T17:19:16+00:00 | 1 | BID | stage1 | 5 |  | lr | headline_exploratory | 0.251188 | exploratory train stride 20 |
| 2026-12-12T17:19:16+00:00 | 1 | BID | stage1 | 5 |  | lr | sunday_included_exploratory | 0.252071 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T17:19:16+00:00 | 1 | BID | stage1 | 5 |  | lr | holiday_without_exploratory | 0.251188 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T17:19:16+00:00 | 1 | BID | stage2 | 1 | 1 | lr | headline | 0.250360 | censored_filled_excluded=0 train stride 20 |
| 2026-12-12T17:19:16+00:00 | 1 | BID | stage2 | 1 | 1 | lr | sunday_included | 0.250346 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T17:19:16+00:00 | 1 | BID | stage2 | 1 | 1 | lr | holiday_without | 0.250360 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T17:19:16+00:00 | 1 | BID | stage2 | 0.1 | 1 | lr | headline_exploratory | 0.251327 | censored_filled_excluded=0 train stride 20 |
| 2026-12-12T17:19:16+00:00 | 1 | BID | stage2 | 0.1 | 1 | lr | sunday_included_exploratory | 0.251345 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T17:19:16+00:00 | 1 | BID | stage2 | 0.1 | 1 | lr | holiday_without_exploratory | 0.251327 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T17:19:16+00:00 | 1 | BID | stage2 | 5 | 1 | lr | headline_exploratory | 0.249917 | censored_filled_excluded=16 train stride 20 |
| 2026-12-12T17:19:16+00:00 | 1 | BID | stage2 | 5 | 1 | lr | sunday_included_exploratory | 0.249858 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T17:19:16+00:00 | 1 | BID | stage2 | 5 | 1 | lr | holiday_without_exploratory | 0.249917 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:09:25+00:00 | 1 | BID | stage1 | 1 |  | lr | headline | 0.209768 | train stride 20 val days 20240730-20240812 censored_filled_tox1s_at_1s=0 |
| 2026-12-12T18:09:25+00:00 | 1 | BID | stage1 | 1 |  | lr | sunday_included | 0.206643 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:09:25+00:00 | 1 | BID | stage1 | 1 |  | lr | holiday_without | 0.209768 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:09:25+00:00 | 1 | BID | stage1 | 0.1 |  | lr | headline_exploratory | 0.055063 | exploratory train stride 20 |
| 2026-12-12T18:09:25+00:00 | 1 | BID | stage1 | 0.1 |  | lr | sunday_included_exploratory | 0.053699 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:09:25+00:00 | 1 | BID | stage1 | 0.1 |  | lr | holiday_without_exploratory | 0.055063 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:09:25+00:00 | 1 | BID | stage1 | 5 |  | lr | headline_exploratory | 0.251188 | exploratory train stride 20 |
| 2026-12-12T18:09:25+00:00 | 1 | BID | stage1 | 5 |  | lr | sunday_included_exploratory | 0.252071 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:09:25+00:00 | 1 | BID | stage1 | 5 |  | lr | holiday_without_exploratory | 0.251188 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:09:25+00:00 | 1 | BID | stage2 | 1 | 1 | lr | headline | 0.250360 | censored_filled_excluded=0 train stride 20 |
| 2026-12-12T18:09:25+00:00 | 1 | BID | stage2 | 1 | 1 | lr | sunday_included | 0.250346 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:09:25+00:00 | 1 | BID | stage2 | 1 | 1 | lr | holiday_without | 0.250360 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:09:25+00:00 | 1 | BID | stage2 | 0.1 | 1 | lr | headline_exploratory | 0.251327 | censored_filled_excluded=0 train stride 20 |
| 2026-12-12T18:09:25+00:00 | 1 | BID | stage2 | 0.1 | 1 | lr | sunday_included_exploratory | 0.251345 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:09:25+00:00 | 1 | BID | stage2 | 0.1 | 1 | lr | holiday_without_exploratory | 0.251327 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:09:25+00:00 | 1 | BID | stage2 | 5 | 1 | lr | headline_exploratory | 0.249917 | censored_filled_excluded=16 train stride 20 |
| 2026-12-12T18:09:25+00:00 | 1 | BID | stage2 | 5 | 1 | lr | sunday_included_exploratory | 0.249858 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:09:25+00:00 | 1 | BID | stage2 | 5 | 1 | lr | holiday_without_exploratory | 0.249917 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:11:46+00:00 | 1 | ASK | stage1 | 1 |  | lr | headline | 0.212734 | train stride 20 val days 20240730-20240812 censored_filled_tox1s_at_1s=0 |
| 2026-12-12T18:11:46+00:00 | 1 | ASK | stage1 | 1 |  | lr | sunday_included | 0.209314 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:11:46+00:00 | 1 | ASK | stage1 | 1 |  | lr | holiday_without | 0.212734 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:11:46+00:00 | 1 | ASK | stage1 | 0.1 |  | lr | headline_exploratory | 0.055746 | exploratory train stride 20 |
| 2026-12-12T18:11:46+00:00 | 1 | ASK | stage1 | 0.1 |  | lr | sunday_included_exploratory | 0.054304 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:11:46+00:00 | 1 | ASK | stage1 | 0.1 |  | lr | holiday_without_exploratory | 0.055746 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:11:46+00:00 | 1 | ASK | stage1 | 5 |  | lr | headline_exploratory | 0.249978 | exploratory train stride 20 |
| 2026-12-12T18:11:46+00:00 | 1 | ASK | stage1 | 5 |  | lr | sunday_included_exploratory | 0.250779 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:11:46+00:00 | 1 | ASK | stage1 | 5 |  | lr | holiday_without_exploratory | 0.249978 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:11:46+00:00 | 1 | ASK | stage2 | 1 | 1 | lr | headline | 0.250208 | censored_filled_excluded=0 train stride 20 |
| 2026-12-12T18:11:46+00:00 | 1 | ASK | stage2 | 1 | 1 | lr | sunday_included | 0.250211 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:11:46+00:00 | 1 | ASK | stage2 | 1 | 1 | lr | holiday_without | 0.250208 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:11:46+00:00 | 1 | ASK | stage2 | 0.1 | 1 | lr | headline_exploratory | 0.250790 | censored_filled_excluded=0 train stride 20 |
| 2026-12-12T18:11:46+00:00 | 1 | ASK | stage2 | 0.1 | 1 | lr | sunday_included_exploratory | 0.250818 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:11:46+00:00 | 1 | ASK | stage2 | 0.1 | 1 | lr | holiday_without_exploratory | 0.250790 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:11:46+00:00 | 1 | ASK | stage2 | 5 | 1 | lr | headline_exploratory | 0.250087 | censored_filled_excluded=3 train stride 20 |
| 2026-12-12T18:11:46+00:00 | 1 | ASK | stage2 | 5 | 1 | lr | sunday_included_exploratory | 0.250074 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:11:46+00:00 | 1 | ASK | stage2 | 5 | 1 | lr | holiday_without_exploratory | 0.250087 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:14:01+00:00 | 2 | BID | stage1 | 1 |  | lr | headline | 0.136044 | train stride 20 val days 20240814-20240827 censored_filled_tox1s_at_1s=0 |
| 2026-12-12T18:14:01+00:00 | 2 | BID | stage1 | 1 |  | lr | sunday_included | 0.133071 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:14:01+00:00 | 2 | BID | stage1 | 1 |  | lr | holiday_without | 0.136044 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:14:01+00:00 | 2 | BID | stage1 | 0.1 |  | lr | headline_exploratory | 0.025474 | exploratory train stride 20 |
| 2026-12-12T18:14:01+00:00 | 2 | BID | stage1 | 0.1 |  | lr | sunday_included_exploratory | 0.024862 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:14:01+00:00 | 2 | BID | stage1 | 0.1 |  | lr | holiday_without_exploratory | 0.025474 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:14:01+00:00 | 2 | BID | stage1 | 5 |  | lr | headline_exploratory | 0.205471 | exploratory train stride 20 |
| 2026-12-12T18:14:01+00:00 | 2 | BID | stage1 | 5 |  | lr | sunday_included_exploratory | 0.204342 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:14:01+00:00 | 2 | BID | stage1 | 5 |  | lr | holiday_without_exploratory | 0.205471 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:14:01+00:00 | 2 | BID | stage2 | 1 | 1 | lr | headline | 0.249425 | censored_filled_excluded=0 train stride 20 |
| 2026-12-12T18:14:01+00:00 | 2 | BID | stage2 | 1 | 1 | lr | sunday_included | 0.249413 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:14:01+00:00 | 2 | BID | stage2 | 1 | 1 | lr | holiday_without | 0.249425 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:14:01+00:00 | 2 | BID | stage2 | 0.1 | 1 | lr | headline_exploratory | 0.249213 | censored_filled_excluded=0 train stride 20 |
| 2026-12-12T18:14:01+00:00 | 2 | BID | stage2 | 0.1 | 1 | lr | sunday_included_exploratory | 0.249187 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:14:01+00:00 | 2 | BID | stage2 | 0.1 | 1 | lr | holiday_without_exploratory | 0.249213 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:14:01+00:00 | 2 | BID | stage2 | 5 | 1 | lr | headline_exploratory | 0.249299 | censored_filled_excluded=0 train stride 20 |
| 2026-12-12T18:14:01+00:00 | 2 | BID | stage2 | 5 | 1 | lr | sunday_included_exploratory | 0.249277 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:14:01+00:00 | 2 | BID | stage2 | 5 | 1 | lr | holiday_without_exploratory | 0.249299 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:16:46+00:00 | 2 | ASK | stage1 | 1 |  | lr | headline | 0.139714 | train stride 20 val days 20240814-20240827 censored_filled_tox1s_at_1s=0 |
| 2026-12-12T18:16:46+00:00 | 2 | ASK | stage1 | 1 |  | lr | sunday_included | 0.136664 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:16:46+00:00 | 2 | ASK | stage1 | 1 |  | lr | holiday_without | 0.139714 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:16:46+00:00 | 2 | ASK | stage1 | 0.1 |  | lr | headline_exploratory | 0.026364 | exploratory train stride 20 |
| 2026-12-12T18:16:46+00:00 | 2 | ASK | stage1 | 0.1 |  | lr | sunday_included_exploratory | 0.025708 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:16:46+00:00 | 2 | ASK | stage1 | 0.1 |  | lr | holiday_without_exploratory | 0.026364 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:16:46+00:00 | 2 | ASK | stage1 | 5 |  | lr | headline_exploratory | 0.202966 | exploratory train stride 20 |
| 2026-12-12T18:16:46+00:00 | 2 | ASK | stage1 | 5 |  | lr | sunday_included_exploratory | 0.202044 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:16:46+00:00 | 2 | ASK | stage1 | 5 |  | lr | holiday_without_exploratory | 0.202966 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:16:46+00:00 | 2 | ASK | stage2 | 1 | 1 | lr | headline | 0.249616 | censored_filled_excluded=0 train stride 20 |
| 2026-12-12T18:16:46+00:00 | 2 | ASK | stage2 | 1 | 1 | lr | sunday_included | 0.249592 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:16:46+00:00 | 2 | ASK | stage2 | 1 | 1 | lr | holiday_without | 0.249616 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:16:46+00:00 | 2 | ASK | stage2 | 0.1 | 1 | lr | headline_exploratory | 0.249382 | censored_filled_excluded=0 train stride 20 |
| 2026-12-12T18:16:46+00:00 | 2 | ASK | stage2 | 0.1 | 1 | lr | sunday_included_exploratory | 0.249332 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:16:46+00:00 | 2 | ASK | stage2 | 0.1 | 1 | lr | holiday_without_exploratory | 0.249382 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:16:46+00:00 | 2 | ASK | stage2 | 5 | 1 | lr | headline_exploratory | 0.249181 | censored_filled_excluded=1 train stride 20 |
| 2026-12-12T18:16:46+00:00 | 2 | ASK | stage2 | 5 | 1 | lr | sunday_included_exploratory | 0.249133 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:16:46+00:00 | 2 | ASK | stage2 | 5 | 1 | lr | holiday_without_exploratory | 0.249181 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:19:15+00:00 | 3 | BID | stage1 | 1 |  | lr | headline | 0.156144 | train stride 20 val days 20240829-20240911 censored_filled_tox1s_at_1s=0 |
| 2026-12-12T18:19:15+00:00 | 3 | BID | stage1 | 1 |  | lr | sunday_included | 0.152825 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:19:15+00:00 | 3 | BID | stage1 | 1 |  | lr | holiday_without | 0.159184 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:19:15+00:00 | 3 | BID | stage1 | 0.1 |  | lr | headline_exploratory | 0.034604 | exploratory train stride 20 |
| 2026-12-12T18:19:15+00:00 | 3 | BID | stage1 | 0.1 |  | lr | sunday_included_exploratory | 0.033780 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:19:15+00:00 | 3 | BID | stage1 | 0.1 |  | lr | holiday_without_exploratory | 0.035352 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:19:15+00:00 | 3 | BID | stage1 | 5 |  | lr | headline_exploratory | 0.206891 | exploratory train stride 20 |
| 2026-12-12T18:19:15+00:00 | 3 | BID | stage1 | 5 |  | lr | sunday_included_exploratory | 0.205679 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:19:15+00:00 | 3 | BID | stage1 | 5 |  | lr | holiday_without_exploratory | 0.207957 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:19:15+00:00 | 3 | BID | stage2 | 1 | 1 | lr | headline | 0.249999 | censored_filled_excluded=0 train stride 20 |
| 2026-12-12T18:19:15+00:00 | 3 | BID | stage2 | 1 | 1 | lr | sunday_included | 0.250009 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:19:15+00:00 | 3 | BID | stage2 | 1 | 1 | lr | holiday_without | 0.250002 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:19:15+00:00 | 3 | BID | stage2 | 0.1 | 1 | lr | headline_exploratory | 0.250054 | censored_filled_excluded=0 train stride 20 |
| 2026-12-12T18:19:15+00:00 | 3 | BID | stage2 | 0.1 | 1 | lr | sunday_included_exploratory | 0.250067 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:19:15+00:00 | 3 | BID | stage2 | 0.1 | 1 | lr | holiday_without_exploratory | 0.250049 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:19:15+00:00 | 3 | BID | stage2 | 5 | 1 | lr | headline_exploratory | 0.249924 | censored_filled_excluded=0 train stride 20 |
| 2026-12-12T18:19:15+00:00 | 3 | BID | stage2 | 5 | 1 | lr | sunday_included_exploratory | 0.249942 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:19:15+00:00 | 3 | BID | stage2 | 5 | 1 | lr | holiday_without_exploratory | 0.249937 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:22:26+00:00 | 3 | ASK | stage1 | 1 |  | lr | headline | 0.157466 | train stride 20 val days 20240829-20240911 censored_filled_tox1s_at_1s=5 |
| 2026-12-12T18:22:26+00:00 | 3 | ASK | stage1 | 1 |  | lr | sunday_included | 0.154302 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:22:26+00:00 | 3 | ASK | stage1 | 1 |  | lr | holiday_without | 0.160471 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:22:26+00:00 | 3 | ASK | stage1 | 0.1 |  | lr | headline_exploratory | 0.034854 | exploratory train stride 20 |
| 2026-12-12T18:22:26+00:00 | 3 | ASK | stage1 | 0.1 |  | lr | sunday_included_exploratory | 0.034047 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:22:26+00:00 | 3 | ASK | stage1 | 0.1 |  | lr | holiday_without_exploratory | 0.035581 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:22:26+00:00 | 3 | ASK | stage1 | 5 |  | lr | headline_exploratory | 0.205498 | exploratory train stride 20 |
| 2026-12-12T18:22:26+00:00 | 3 | ASK | stage1 | 5 |  | lr | sunday_included_exploratory | 0.204599 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:22:26+00:00 | 3 | ASK | stage1 | 5 |  | lr | holiday_without_exploratory | 0.206454 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:22:26+00:00 | 3 | ASK | stage2 | 1 | 1 | lr | headline | 0.249734 | censored_filled_excluded=5 train stride 20 |
| 2026-12-12T18:22:26+00:00 | 3 | ASK | stage2 | 1 | 1 | lr | sunday_included | 0.249730 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:22:26+00:00 | 3 | ASK | stage2 | 1 | 1 | lr | holiday_without | 0.249742 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:22:26+00:00 | 3 | ASK | stage2 | 0.1 | 1 | lr | headline_exploratory | 0.250274 | censored_filled_excluded=1 train stride 20 |
| 2026-12-12T18:22:26+00:00 | 3 | ASK | stage2 | 0.1 | 1 | lr | sunday_included_exploratory | 0.250226 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:22:26+00:00 | 3 | ASK | stage2 | 0.1 | 1 | lr | holiday_without_exploratory | 0.250281 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:22:26+00:00 | 3 | ASK | stage2 | 5 | 1 | lr | headline_exploratory | 0.249646 | censored_filled_excluded=5 train stride 20 |
| 2026-12-12T18:22:26+00:00 | 3 | ASK | stage2 | 5 | 1 | lr | sunday_included_exploratory | 0.249642 | sensitivity same fold model predictions train stride 20 |
| 2026-12-12T18:22:26+00:00 | 3 | ASK | stage2 | 5 | 1 | lr | holiday_without_exploratory | 0.249672 | sensitivity same fold model predictions train stride 20 |

The interrupted run recorded rows 1 to 18 for fold 1 BID.
The full rerun recorded rows 19 to 126 and supplied all final results.
All 18 repeated Briers matched at six decimals.

## Ticket 9 - 2026-12-12 UTC

All trials use the 1 s fill and 1 s adverse horizons, Ticket 8's three purged folds, training stride 20 per day and side, and full validation without Sunday evening.
Base means the same 95 features as Ticket 8.
OFI adds 20 rank-wise spawn-grid size flows at 1 s and 5 s.
The [score table](ticket9/scores.csv) includes fold and side detail for three-class Brier, fill Brier, toxic-fill Brier and probability-weighted adverse markout.
The first attempt stopped during fold 1 BID joint LR after a successful product LR fit to correct a summary aggregation error found in a smoke test.
Neither fit supplied scores.
The rerun used the same inputs and estimators.

| Comparison | Model | Sides | Features | Fold 1 Brier | Fold 2 | Fold 3 | Pooled | Fill Brier | Toxic-fill Brier | Markout |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | Product LR | Separate | Base | 0.48251563 | 0.31015238 | 0.36159929 | 0.39349812 | 0.17240792 | 0.10884235 | 0.082603 |
| 1, 2 | Joint LR | Separate | Base | 0.48252975 | 0.31001919 | 0.36129318 | 0.39336689 | 0.17231809 | 0.10883435 | 0.082823 |
| Reference only | HistGradientBoostingClassifier product | Separate | Base | 0.42957858 | 0.30110990 | 0.34750867 | 0.36580297 | 0.15393653 | 0.10450030 | 0.117060 |
| 2, 3 | Joint LR | Mirrored | Base | 0.48148361 | 0.30982593 | 0.36107230 | 0.39283371 | 0.17197045 | 0.10876432 | 0.083225 |
| 3 | Joint LR | Mirrored | Base + OFI | 0.47961683 | 0.30967407 | 0.36146089 | 0.39218873 | 0.17153523 | 0.10865589 | 0.083582 |
