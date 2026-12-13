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

## Ticket 10 - 2026-12-12 UTC

Use the Ticket 8 purged folds, 1 s fill and adverse horizons, holidays included, no Sunday evenings, stride 20 per training day and side, and all validation endpoints.
Require 50 prior same-day, same-side spawns before the endpoint.
All four joint classifiers pool BID with mirrored ASK, use 95 stored features plus Ticket 9's 20 OFI inputs and exclude censored fills.
Use one configuration per family, seed 42 and no validation tuning.
The [decision](ticket10-sequence-decision.md) records the gates and [scores](ticket10/scores.csv) include regime results.

- GBT: native multiclass HistGradientBoostingClassifier, last training day for early stopping, native NaNs and otherwise default parameters.
- ESN: ReservoirPy, 32 dense tanh units, zero bias and initial state, spectral radius 0.8, leak 0.5, input scaling 0.1, washout 10 of 50 steps, final state only, multinomial L-BFGS readout with C=1 and up to 500 iterations.
- GRU: one layer of 32 units with a linear joint head.
  Fold 1 beat the GBT and the projection was 2,855.93 s, so the TCN ran.
- TCN: 24 channels, six residual GELU layers, kernel width 2, dilations 1 through 32 by powers of two, left zero padding to 64 steps, linear joint head.
  Its screen projected 2,159.12 s including elapsed time.

The sequence fits use 50 spawns including the endpoint and train-only standardization with mean imputation.
Both neural networks use CPU, batches of up to 1,024, cross entropy and AdamW at 0.002, with a six-epoch maximum and patience two on the final training day's joint Brier.
The [epoch log](ticket10/epochs.csv) lists every checkpoint tranche and [timings](ticket10/timings.csv) includes validation inference.
Each local checkpoint in `results/ticket10/checkpoints/` retains the latest state, optimizer and best weights.
The GRU fold 1 checkpoint's NumPy scalar metadata was converted to native floats for safe Torch reload, without a refit or weight change.

| Trial | Fold | Iterations or epochs | Selected epoch | Validation Brier | Checkpoint |
|---|---:|---:|---:|---:|---|
| GBT bar | 1 | 92 | | 0.42917366 | |
| GBT bar | 2 | 100 | | 0.30063490 | |
| GBT bar | 3 | 100 | | 0.34679220 | |
| ESN | 1 | 30 | | 0.49280709 | |
| ESN | 2 | 36 | | 0.32051703 | |
| ESN | 3 | 35 | | 0.36991050 | |
| GRU screen | 1 | 4 | 2 | 0.42067181 | `gru-1.pt` |
| TCN screen | 1 | 4 | 2 | 0.41845490 | `tcn-1.pt` |
| GRU full | 2 | 5 | 3 | 0.29853399 | `gru-2.pt` |
| GRU full | 3 | 4 | 2 | 0.34433006 | `gru-3.pt` |
| TCN full | 2 | 6 | 4 | 0.29475888 | `tcn-2.pt` |
| TCN full | 3 | 4 | 2 | 0.34487862 | `tcn-3.pt` |

The pooled GBT, ESN, GRU and TCN Briers were 0.36527896, 0.40317972, 0.36057772 and 0.35878857.
Only the TCN cleared the 0.005 pooled gain and 0.002 fold guardrail.
No quantum trial ran.

## Ticket 11 - 2026-12-12 UTC

- Calibration: use only Ticket 10 TCN validation predictions, alternating ordered trading days globally (first day in A).
  Fit Platt on clipped log odds and isotonic on probabilities on A per class for mid, high and pooled.
  Choose by lowest binary Brier on B before normalization, with Platt first on ties.
  Normalize the selected predictions by row sum for held-day reporting, then refit on all applicable OOF days.
  Use the pooled map for low volatility because no validation days were low.
- Final TCN: use all 63 ESU24 days with Ticket 10's mirrored features, filters, windows, stride 20, optimizer, batches and seed 42.
  Fix the duration before training at the median of the [best training-tail epochs](ticket10/epochs.csv): 2, 4 and 2 give two epochs without early stopping.
  See the [freeze report](ticket11-freeze-report.md) and [manifest](frozen/manifest.json).
- Ticket 11 added `scipy` and `torch>=2.15.0` to `pyproject.toml` because `qsim/frozen_model.py` imports `scipy.special` directly and the TCN uses PyTorch.
- Selected methods in class order (no-fill, benign-fill, toxic-fill):
  - Mid: isotonic/isotonic/isotonic.
  - Pooled (low fallback): isotonic/isotonic/isotonic.
  - High: isotonic/Platt/isotonic.

## Ticket 12 - 2026-12-13 UTC

- One frozen ESH25 evaluation, no model selection, tuning or calibration updates.
  Use the [Ticket 11 artifacts](frozen/manifest.json) at `80966ff` and the [predeclared Q20 gates](ticket12-bear-test-report.md).
  Predict all eligible 1 s fill x 1 s adverse endpoints before joining outcomes once.
  On 13,616,012 scored endpoints, joint Brier was 0.39808682 versus 0.49309139 for bear climatology, and the pooled toxic slope was 1.20649421.
  Both gates passed.
