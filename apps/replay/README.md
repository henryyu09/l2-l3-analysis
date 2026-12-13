# ES Replay

Home shows sidecar status, the verified frozen checkpoint hash prefix, and local dataset coverage.
Select a dataset card or search by part of a trading date under **Open a day**.
Select a row to open the session paused at its saved time, or at 14:00 UTC on the first visit.
**Open prototype** selects ESH5 on March 11, 2025.

**Home** pauses the replay and retains the clock, speed and outcome settings.
Use **Return to** to resume the same session, or **Open a day** in the workspace to browse in a left panel.
A new day replaces the loaded replay only after the load succeeds.
**Cancel** stops the load at the next stage or FIFO chunk boundary.
A running inference pass or parquet read must finish first.
Completed cache files remain available.

## Workspace memory

**Continue** loads the most recent day at the saved UTC time.
It replaces the loaded replay only after a successful load, even when you continue the same day from Home.
Every load starts **paused with Reveal off**.
Use **Return to** instead to keep the current in-memory replay and its Reveal setting.

Star a day in the browser or on Home to pin it in **Favorites** above **Recents**.
Recents lists the last 10 successfully opened days, newest first.
Select **Dismiss** to remove an unavailable day from Recents.
Neither removing a star nor leaving Recents deletes the day's snapshot.

The app stores the following records in localStorage:

- `replay:workspace:v1` holds recent day IDs and favorites.
- `replay:workspace:v1:<dataset>:<trading-date>` holds the UTC playhead in nanoseconds, speed, session range mode, event and pinned spawn identities, links, Inspector visibility and tab, and bookmarks.
  Bookmark IDs record creation order.
  Bookmark times use integer nanoseconds from the Globex open.
- `replay:display:v1:<dataset>:<trading-date>` stores display controls separately.

During uninterrupted playback the app saves about every two seconds.
If you force the app to quit, you can lose up to one autosave interval of playback position and state (about two seconds).
It also saves on pause, navigation, speed or selection changes, bookmark edits, link or Inspector changes, leaving the workspace and normal window unload.
If coverage changes, the clock moves to the nearest active bound.
The app ignores stale selections and drops bookmarks outside the full tick stream.
Unreadable or unsupported record versions use defaults without clearing other keys.
If storage fails, workspace changes remain in memory for this run.

## Run

Use Node 22.12 or newer and the repository's Python 3.11+ environment with all project dependencies, including CPU PyTorch.
The default interpreter is `.venv/bin/python` at the repository root.
Set `REPLAY_PYTHON` to an absolute interpreter path to override it.
The prototype was tested on macOS with Node 24.14.1.

From the repository root:

```sh
cd apps/replay
npm install
npm start
```

For renderer development, close the app and run `npm run dev` in the same directory.
Vite uses `127.0.0.1:5173` in development.
`npm run build` type-checks the renderer and builds `dist/` without opening a window.
Run `.venv/bin/python -m pytest -q apps/replay/tests` from the repository root for the replay tests.

## Local coverage

The browser reads `day_N.parquet` files from `results/bear_session/`, `results/esu24_session/` and `results/dataset9/`.
Coverage shows the first and last stored decision in UTC, not the first and last tick.
The inventory reads parquet row-group statistics or the edge timestamp chunks for chronological exports without statistics.
It skips unreadable session files.
The trading day starts at 17:00 Chicago time on the prior date.
A partial warning indicates a gap of more than one minute at the open or before the normal 16:00 close.
Short holiday schedules can trigger this warning.
A file that crosses the next session open cannot replay.

ESH25 and ESU24 require both UTC dates as `YYYYMMDD.parquet` under `results/bear_converted/` or `results/esu24_converted/`, respectively.
The badges indicate file presence, not a full validation of the event stream.
The Derived cache column states the bytes of the derived artifacts of that day, or a dash when the day has none.
June 2026 dataset9 has no supported tick source and is coverage-only.
Opening a day requires `results/frozen/manifest.json` and its checkpoint and calibration files.
The hash on Home indicates verified files, not a resident inference model.
The first five sessions, or sessions without all five prior exports, use pooled calibration with no assigned regime.

The sidecar verifies both model artifacts against the manifest at every load.
It writes only local replay caches to `.cache/`.
After a code change, rebuild one day from the cache manager, or delete that directory with the app closed to rebuild every day.
Cache keys include source file sizes and modification times, and prediction keys also include the manifest digest.

## Cache manager

**Cache** in the header of Home or of the workspace opens the cache manager.
The manager lists every dataset and every prepared day with the derived artifacts of that day: the real file size and the UTC write time of each artifact, a total for the day, a total for the dataset and a total for the cache root.
The totals count the artifacts of the current cache keys only, so a file that an older key or a stopped writer left in the root is not counted.
It reads what the sidecar already reports and adds no storage format of its own.
Without the frozen manifest the manager states the FIFO checkpoints alone, because the prediction name covers the manifest digest.
A day without a tick source carries no derived cache and offers no rebuild.

**Rebuild** builds the derived artifacts of one day from its stored exports, through the same code that a load runs.
It runs as a sidecar job, so it reports a stage, cancels at the next stage boundary and settles the app when it ends.
It asks first, in a confirmation that names the day and the bytes that it replaces, and the safe action holds the focus.
Rebuild writes both artifacts in a private directory inside the cache root before it replaces either file.
It keeps hard links to the old files until both replacements succeed.
If a replacement fails, it restores the previous files and removes any new artifact that had no predecessor.
If the filesystem also refuses recovery, the staging directory retains the backups.
The two replacements are not atomic across a process crash.
A repeated rebuild writes the same bytes.
A cancel that arrives after the final stage changes nothing, so the job reports the result of its work and not a cancellation.

**Clear** deletes the derived artifacts of one day and nothing else.
It asks first, in a confirmation that names the day and the bytes that it frees, and the safe action holds the focus.
Clear checks every destination and checks for cancellation before it deletes the first artifact.
After that check, it reports progress but does not stop for cancellation.
A clear never reaches a source bundle, a converted day file or any file outside the cache root.
Every write, replace and delete goes through an open descriptor of the cache root.
A root that is itself a symlink is refused, and so is a path that leaves the root, including through a symlink.
A cleared day holds no derived artifact, so the next load or rebuild writes them again.
The manager and the day browser state the new size when the job settles.

A failed cache action reports the same error and **Retry** action as any other operation, and Retry runs the same action on the same day.
A successful retry reads the new sizes and the coverage, so both the manager and the day browser show its result.

The coverage columns read the stored decisions of each day with the same gap rule as the session report.
The instants are the sorted bid side of the stored decision pairs, which are the instants that the session report counts.
A row states the number of breaks of more than one second, their total duration, the largest break with both of its ends in UTC, and the share of the session that carries decisions.
Every missing range unfolds below the day, with both of its ends to the nanosecond.
A day without stored decisions shows a dash.

## Import a bundle

**Import** in the header of Home or of the workspace opens the import wizard, which shows its three steps as pick a file, convert and done.
The open dialog picks one or more `.dbn.zst` files of a GLBX MBO delivery.
The wizard lists the UTC dates declared by each bundle’s metadata.
Dates can be empty.
Conversion confirms that the selected instrument has records on the selected date.
A row states the UTC day and the dataset that takes its instrument.
A row that no dataset can take states its own file name and the reason.
A day joins the dataset that carries its instrument: ESH5 for `bear` and ESU4 for `esu24`.
A file that holds the instruments of both shipped expiries is refused, because converting it would pick the wrong one.
One row is one day of one file, so a multi-day bundle offers every day and converts only the days that are picked.

The sidecar validates every picked file before it converts anything: the file must exist, its name must end in `.dbn.zst` and its first bytes must start a zstd frame.
A file that fails validation states the reason, stays unselected and changes nothing on disk.
An import never replaces a converted file.
If both UTC files exist but the session is missing, select the day to prepare only its session.
When a missing UTC file arrives, the importer also prepares the next day’s session if needed.

**Import** runs as a sidecar job through the same progress and cancel path as a load or a cache action.
It reports the day that it converts, the day count and the decoded record count, and it cancels at the next stage boundary.
Each day converts with `qsim.dbn_ingest.convert_dbn_file`, the converter that the ESU24 and ESH25 pipelines use, into a private staging directory beside the converted days.
The converter keeps the records of the picked UTC day, so one converted file still holds one UTC day.
Only a finished day links into `results/<dataset>_converted/YYYYMMDD.parquet`, and the cancel check holds the same lock as that link.
A failed or cancelled conversion leaves no partial file.
If the session export fails, Retry uses the converted file.
A cancel that lands after a day finished keeps that day, because its file is whole, and it discards the day that was still writing.

Each converted day then gains its stored decision export from the label pipeline that ships every other session.
The export reads the two UTC days that the Globex session spans and publishes only the partition of the imported trading day, as `results/<dataset>_session/day_N.parquet`.
That export holds the decisions that a replay reads, so an imported day opens with the same contract as a shipped day.
A day without its previous UTC day cannot span its session, so it keeps its converted file and states the file that it needs.
A cancel during that export takes effect when the label pipeline returns, because the pipeline reports no stage of its own.

The days appear in the day browser and in the cache manager when the job settles, so no restart is needed.
The last step states which days imported, which days were already converted and which days failed with the reason.
It states for each imported day whether the day opens for replay, and a day that cannot open names the file that it still needs.
A failed day reports through the usual **Retry** action with the same days, so a retry converts only the days that did not land.
The first click and a retry run one lifecycle from the report of their own job, so a cancelled retry returns to the day list with the days that landed.
A start that fails leaves the previous report in place, and the newer job id keeps that report off the screen.

## Status, help and export

The workspace shows a status strip above the transport.
It reports play or pause, the speed, the exact UTC cursor with all nine fractional digits, the loaded day, the frozen model tag, sidecar health and any active job with its stage.
The strip stays visible during playback.
Sidecar health refreshes every five seconds, including during playback.
At narrow widths the strip hides the day, model and speed fields before it shortens the job and error text, so Cancel, Retry and the export actions stay visible.
It announces job stage changes and failures to screen readers, but not clock ticks.
**Cancel** on Home, in the strip or in the cache manager stops the running job at the next stage, FIFO chunk or artifact.
The app settles when the job ends, including a cancelled job.
If the sidecar stops answering during a load, the app checks the request again when the connection returns.
Select **Retry** to check immediately.
A failed load, cache action, export, screenshot or copy shows its error with a **Retry** action that runs the same operation again.
A retry uses the original cursor and selection when available.
For an unavailable day, **Retry** checks current coverage before it tries to load the saved cursor.
The error clears when the operation succeeds.
A failed sidecar check or coverage read shows its error with a **Retry** action that refreshes both.
Selecting a day inside the workspace keeps the current replay visible until the new load succeeds.

**Help** and the `?` key open the shortcut list.
The list and the key handler read the same table, so they cannot drift.

**Screenshot** saves a PNG of the current window.
It captures the view after the next paint settles.

**Copy link** copies a timestamp link such as `esreplay://bear:2025-03-11?ns=1741699200123456789`.
The link holds the dataset, the trading date and the exact cursor time in nanoseconds.
A link is rejected unless the date is a real calendar date.
The app uses the Electron clipboard and falls back to the browser clipboard.

**JSON** and **CSV** export the selected spawn or event.
The save dialog default name includes the dataset, the date, the exact cursor time and the selection kind.
The name keeps all nine fractional digits, so cursors one nanosecond apart never collide.
The JSON file uses a fixed key order and two-space indentation, so the same selection produces the same bytes.
The CSV file has one header row and one data row, quotes fields with commas or quotes, and writes the raw and calibrated probability arrays as JSON lists.
A string field that starts with =, +, - or @ is marked as text, so a spreadsheet does not run it as a formula.
An export with no selected spawn or event shows an error and writes no file.
Select a spawn or event and use **Retry** to export it at the new cursor.
A spawn range exports from the session report instead.

**Session report** in the header opens the day report in the right rail.
The rail holds one panel at a time, and **Inspector** switches from the report to the Inspector.
An open or closed rail narrows or widens the chart, and the chart redraws once for the new width.
The panel never takes the keyboard from the replay, so the transport shortcuts keep working.
**Close** returns the rail to the Inspector when the Inspector was open, and collapses it otherwise.
Every number comes from the sidecar, so no report value has a second implementation in the renderer:

- **Session** shows the open and close instants of the trading day in UTC.
  The day opens at 17:00 Chicago time on the prior date and closes at 16:00 Chicago time, one hour before the next open.
- **Day** shows the print count, the traded volume, the high, low and range in ticks, the VWAP at the last print, the POC, VAH and VAL, the day spawn count and the count of coverage gaps.
  The three levels come from the same profile binning and the same tick rule as the profile legend and the prior-session carry lines.
- **Up to playhead** shows the spawn, fill and toxic counts and the regime coverage, which counts the decisions of each named regime and the decisions that carry no regime.
  These are the counts that the Inspector Day tab already shows.
- **Model fit** shows the raw and calibrated Brier score of the one-second fill probability with the sample count it covers.
  Only decisions with both a prediction and a settled label enter a score.

A value that the loaded day cannot supply reads as a dash, never as a zero.
A coverage gap is a step of more than one second between two decisions, because the exports carry one decision about every 100 ms while the market trades.
A day without predictions or labels reports no score, and a day without prints reports no prices, no VWAP and no levels.

**Slice export** writes every spawn between two instants of the loaded session.
Start and End accept a UTC clock such as 16:00:00.125 or elapsed time such as +18:00 from the Globex open.
An empty field means its default, which is the session open for Start and the playhead for End, so the placeholders show the current range.
The empty End moves to the last stored instant while **Include data after the cursor** is on, so one click exports the whole session.
The end never passes the playhead unless **Include data after the cursor** is on, and that switch is the only way to export past it.
A range that the cursor would invert is refused with an error instead of writing an empty file.
The export follows the active queue side and the active probability mode.
Every row keeps both probability series, and a fill probability column carries the active series' fill probability, as the chart's numeric values do.
Each row holds the decision time, its bar start at the active wick interval, the side, the price in ticks, the queue depth ahead of the touch, the spread and the touch sizes, the regime, both series and the one-second fill and adverse labels.
A row states a fill or adverse label only after the replay has observed it, so a causal export never states an outcome past the cursor.
An unsettled label stays empty, and **Include data after the cursor** or **Reveal all outcomes** states the stored labels instead.
The export holds a decision only when the replay has reached it, so a cursor between a print and the last event of the same instant exports no decision it has not seen.
The queue depth comes from a book replay that the export runs on its own copy, so a slice export never moves the replay.
The CSV file has one header row and one row per spawn.
The JSON file is one array with a stable key order per row, written without indentation because a whole day holds almost a million rows.
The sidecar pages a wide range and the app appends one bounded page per write, so the largest export stays a few megabytes per transfer.
Both files are byte-identical on a repeated export of the same slice, and an empty slice writes the header alone or an empty array.
The default name adds both exact slice bounds, so the file states the range that it actually covers.
A failed slice export shows its error in the status strip, and **Retry** runs the same request again.

## Transport and navigation

- Drag the scrubber and release to seek.
  Gray ticks mark session coverage and gold ticks mark bookmarks.
  **Current session only** limits the clock to the first and last stored decisions from inventory.
  If the clock is outside that range, it moves to the nearest bound.
  Turn the option off to use the first through last tick of the same loaded stream.
- **Go To** accepts a UTC clock such as `16:00:00.125` or elapsed time such as `+18:00` from the Globex open.
  Seconds are optional and fractional seconds accept up to nine digits.
  Enter confirms and Esc cancels.
  The dialog rejects times outside the active range.
- Click a candle to seek to the start of its UTC interval, limited to the active range.
  The candle can disappear until its first trade occurs again.
  Chart clicks, Go To, jumps and scrub seeks preserve play or pause unless the clock reaches the end.
- **Space** toggles play and pause.
  **Left / Right** pause and step one MBO row, including rows with the same timestamp.
  **Shift + Left / Right** pause and step to the previous or next decision's first `F_LAST` row.
  **Home / End** seek to the active bounds.
  **?** opens Help.
  Shortcuts do not apply in text fields or dialogs.
- **Set A** and **Set B** mark the loop range at the cursor.
  A chart click, the scrubber or a jump places the cursor first.
  `[` and `]` mark the same two ends from the keyboard.
  The transport shows the range as both cursor times and their span, and the wick chart shades the span between them.
  The marks stay visible while the loop is off.
  A range whose start is at or after its end cannot loop, and neither can a range that leaves the active bounds.
  The transport states the reason and turns the loop off.
- **Loop** replays the marked range at the current speed.
  When playback reaches or crosses B, the clock publishes A instead, even at Max or when B is the session end.
  If you start playback at or past B, or enable the loop there during playback, the first frame shows A.
  A chart click, a jump, a scrub or a marker keeps its own instant, so the loop constrains playback alone.
  **L** toggles the loop.
  Leaving the loop leaves the cursor where it is.
  A day change clears the marks.
  Loop motion does not replace the saved cursor, even after you turn the loop off or start a job.
  Manual navigation or the next ordinary playback advance can replace it.
  A job that starts stops the loop, and the transport holds the range and bar commands until that job settles.
- **Bar ‹ / Bar ›** step one bar of the active wick interval, forward or back.
  `,` and `.` step the same way from the keyboard.
  A step lands on the interval boundary in its direction and uses the active interval, so a change of interval changes the step.
  The boundary is exact, so a step never carries the sub-millisecond remainder of the cursor that it started from.
  A step keeps the speed and does not start a paused clock.
  If a step reaches the final event at the session end, playback stops.
  Without a loop range, a step past the session bounds clamps to the bound.
  With a loop range, a step that leaves the range re-enters at its other end.
  A step keeps a pinned spawn while that spawn stays inside the active bounds, so the Inspector keeps the row that it shows.
  A pinned row that the playhead has not reached reads Pending.
  A pinned row that the rolling 24-decision window has released shows its stored row and its observed outcome.
- Choose 0.1×, 0.25×, 0.5×, 1×, 2×, 5×, 10× or **Max**.
  Max processes consecutive batches of 256 rows for 80% of each 30 fps frame period and reserves the rest for frame delivery.
  Its simulated speed varies with tick density and available CPU time.
- Open **Bookmarks** to capture the current time, enter a name and optional note, then select **Add Bookmark**.
  Click a saved entry to seek or **Delete** to remove it.
  Use **Edit** to change the name or note.
  Each day retains up to 100 bookmarks across restarts.
  At the limit, delete a bookmark before adding another.
  Entries outside the active range cannot be selected.

The jump arrows select the nearest distinct time strictly before or after the playhead in the active range.
An arrow is disabled if no such time exists.
The sidecar indexes these targets once per day load and uses binary search for adjacent times:

- **Fill** and **Toxic** use decision times with a positive one-second fill flag on either side.
  Toxic also requires the one-second adverse flag on that side.
  These jumps identify decisions by future outcome, not execution times.
  They do not change the queue's outcome gates.
- **Large Trade** means one tape print of at least 50 contracts, not a sum across prints.
- **Regime Change** uses transitions between time-ordered prediction regimes.
  Current exports use one regime per session, so both arrows stay disabled.

## Selection and Inspector

The transport owns one clock.
Each **Link** button connects one panel to the shared selection.
A linked panel highlights the selection where it has matching data.
An unlinked panel still displays the current clock window, but does not highlight the selection or send clicks to the clock.
The depth ladder highlights the selected spawn price on its side, or the event price for a tick selection.
If the spawn price is outside the visible levels, a separate row shows it without live size or order counts.
The ladder does not initiate seeks.
Relink to show the current selection again.

Click a trade to select its exact event, even when several events share a timestamp.
Click a probability curve to select the closest decision by time on that side.
Click a queue trace to select the nearest recorded queue change, or click the row outside the trace to select its spawn.
Charts and tables display rounded times, but these clicks use source row indices.
A candle or bar selects its UTC interval start as described above.

Use **Inspector** to hide or show the right panel.

- **Spawn** shows the chosen side and decision while it remains in the queue window.
  Other seeks and steps default to the latest bid decision at or before the playhead.
  The tab shows initial queue depth, touch sizes, the selected class probabilities, and the same gated status as the queue.
  With Reveal off, a backward seek hides later outcomes again.
- **Event** shows the selected MBO row, including its exact UTC timestamp and order ID.
  Between events it reports no tick rather than substituting the last row.
- **Day** shows the stored decision coverage, current regime and counts **up to the playhead**.
  Spawns count both sides.
  A fill counts after replay observes it, and toxicity counts only after the adverse observation.
  Reveal does not advance these counts.
  Older decisions use cumulative export flags only once both horizons have passed.

Days without tick coverage cannot open the replay or Inspector.
Missing decisions, predictions and regime assignments appear as unavailable, not as zeros.

## Display controls

- **Trades** groups prints into 100ms, 1s, 5s, 15s or 1m UTC bars.
  The sidecar indexes all five intervals at day load and computes the partial bar through the selected event.
  The **Bar** tape uses the same interval.
- **Outcome Markers** starts off.
  A green mark identifies a candle with at least one filled spawn on either side.
  A red mark also appears if at least one of those fills is toxic.
  Marks refer to the spawn's bar, not the time of execution.
  A fill must have occurred and toxicity must have reached its adverse observation before the respective mark appears.
  A backward seek removes later observations.
  **Reveal all outcomes** bypasses these gates only for decisions already reached, never for Day counts.
  Intervals without trades have no candle or marker.
- **Depth** shows Top 5, Top 10, Top 25 or All live levels per side.
  Scroll to see levels outside the viewport.
- **Queue** shows Bid, Ask or Both.
- **Raw**, **Calibrated** and **Both** control both probability curves and the Inspector's class columns.
  In Both mode, solid lines and the chart's numeric values are calibrated, and dashed lines are raw.
- **Session bands** and **Regime bands** add the two context layers described under Session and regime bands.
  Both start off and each preset resets them to off.
- **VWAP** and **Realized volatility** add the two causal overlays described under Causal indicators.
  Both start off and each preset resets them to off.
  The window control next to the volatility toggle selects how many bars the deviation uses.
- **Prior session levels** adds the three prior-session reference lines described under Prior session levels.
  It starts off, saves with the day, and each preset resets it to off.
- **Overlay day** adds the second day described under Multi-day overlay.
  It starts at None, saves with the day, and each preset resets it to None.
- **Large trades**, **Auctions** and **Regime changes** add the three event marker classes described under Event markers.
  Each start off, each saves with the day, and each preset resets them to off.
  A class that the loaded day cannot produce does not appear.

Choose a display preset in the header:

- **Default**: 1s bars, markers off, Top 10, both queue sides and calibrated probabilities.
  Tape shows all sides and sizes in time order with both optional columns.
- **Ladder Focus**: Default with Top 25 and Spawn tape.
- **Chart Review**: Default with 15s bars, markers on, Top 5, both probability series and Bar tape.

Each preset resets all display controls, including hidden tape filters, sort and columns.
Changes save automatically in localStorage under `replay:display:v1:<dataset>:<trading-date>`.
Opening the same day restores its display settings after a restart.
New days and invalid settings use Default.
If storage is unavailable, changes apply only to the current workspace.
Display settings do not restore a day, clock, links, Reveal, Inspector tab or bookmarks.

## Volume bars and volume profile

The wick panel shows volume bars in the bottom 18 percent of the chart pane.
Volume bars are on by default.
Turn the Volume bars control off to hide the bars and the Volume label.
Bars use the selected wick interval (100ms, 1s, 5s, 15s or 1m).
Teal marks an up bar, red marks a down bar and muted marks a doji bar.
The label at the top left of the pane reads Volume and the current interval.
The sidecar sends the latest 150 traded intervals, as for the candles.
Bars that start after the playhead interval never appear.
The bar at the playhead contains only trades processed up to the playhead.
For an exact event step, the playhead is the selected row.
A backward seek therefore shrinks the current bar to the trades that remain.

The Volume profile control is off by default.
Turn it on to draw the session-so-far profile at the right edge of the wick chart.
Profile rows align to the price axis.
The Point of Control row is gold.
Rows in the Value Area are teal when the Value Area control is on.
Rows outside the Value Area are slate.
The Value Area control is on by default.
It applies only while the profile is on, and its checkbox is disabled until then.
The Profile rows slider sets the target row count from 10 to 120.
It defaults to 30 rows, which is the previous fixed target.
The Profile width slider sets the widest profile bar as a percent of the wick chart width.
It ranges from 10 percent to 50 percent and defaults to 22 percent.
The 22 percent default keeps the previous drawn fraction, which was 22 percent of the chart width subject to a 60 to 190 pixel clamp.
Bars draw left from the right edge of the chart, inside the price axis side.
Both sliders are disabled and dimmed while the volume profile is off.
Numeric labels beside the sliders show the current row target and width percent.
The legend at the top of the profile reads POC and the 70 percent Value Area bounds in points.
The POC price is the most traded tick of the POC row and each bound is the outer traded tick of its own row.
At the default 30 rows, the completed session's profile levels match the next session's carry lines.

The profile uses trades from the Globex session start through the processed playhead only.
It uses the same trade prefix as the tape and the volume bars.
Future trades never affect the rows, the POC or the Value Area.
The sidecar keeps tick-exact traded volume per price and adjusts it by the trade delta on each seek.
A backward seek subtracts the trades after the new playhead.
No day reload occurs on seek, toggle or interval change.
Changing profile rows sends a five element display command with the new target row count.
The sidecar groups the exact tick volumes at frame build time, so no day reload occurs on a rows change either.
Changing profile width is render only and sends no display command.
Legacy three element display commands default the profile off and 30 rows.
Legacy four element display commands default to 30 rows.

Binning is tick-exact first.
One tick is one price unit in the source data, which is 0.25 points.
Let the span be the highest traded tick minus the lowest traded tick plus one in the prefix.
Rows group consecutive ticks from the lowest traded tick.
The row width in ticks is max(1, round(span / target rows)), with Python round ties to even.
Target rows is the Profile rows setting, from 10 to 120 with a default of 30.
The row count is the ceiling of span divided by the row width.
The last row can hold fewer ticks than the row width.
The row count therefore targets the chosen row count and is not always exact.
Row boundaries sit half a tick beyond the first and last tick in the row, so adjacent rows touch.
Rows with no trades inside the span stay in the profile with zero volume.
Zero-volume ticks at the edge of the span do not extend the profile.

The POC and Value Area recompute on the grouped rows at the chosen granularity.
The POC is the row with the most traded volume in the prefix.
On a tie, the lowest such row is the POC.
The Value Area starts at the POC row.
It expands to the larger neighbouring row until the included volume reaches at least 70 percent of the profile total.
On a neighbour tie, it expands to both neighbours in one step and can pass 70 percent by that step.
The Value Area is always one contiguous block of rows around the POC.
A row at either end of the block that holds no trades adds no volume, so the block ends on rows that traded.

Volume bars default on, volume profile defaults off and Value Area defaults on.
Profile rows default to 30 and profile width defaults to 22 percent.
All five settings save with the other display controls for the dataset and day under the display settings key.
Saved numeric values outside the slider ranges clamp to the nearest bound.
Saved values that are not finite numbers fall back to the defaults for that field only.
Older saved settings without the new fields load with 30 rows and 22 percent.
Presets reset profile rows and profile width to 30 and 22 percent, as presets reset all display controls.

On the March 11, 2025 prototype tape from the UTC file (1,039,020 trades), one-shot VolumeProfile.through costs were 0.87 ms for a 103,902-trade step, about 3.2 to 4.1 ms for 416,000 to 520,000-trade steps and 7.6 ms for a full-day catch-up.
Those timings are UTC-file tape timings, not Globex session timings.
Production session filtering for that session yields 1,052,388 trades (22,372 from March 10 + 1,030,016 from March 11).
Playback-size steps of 1,000 trades cost about 0.03 ms each.
Rebuilding a profile from scratch for comparison cost 0.63 ms at 10 percent of the day, 3.8 ms at 50 percent and 7.9 ms at the full day.
At the maximum 120 row target on the same UTC tape, the tick span is 472 ticks and grouping produces 118 rows.
Median grouping cost in profile_from_ticks was 0.012 ms at 10 rows, 0.022 ms at 30 rows and 0.066 ms at 120 rows.
One-shot full day through cost was 7.7 ms at 120 rows, dominated by the 1,039,020 trade tick delta rather than grouping.
A 1,000 trade backward and forward step pair at 120 rows cost a median of 0.153 ms.
Bars.through cost a median of about 0.16 ms for every interval at 50 percent and at the full day, because all five interval indexes are built at day load.
An interval switch therefore only rebuilds the latest 150 bars for the new interval.

Scope is limited to the session-so-far profile.
There is no visible-range profile, because visible-range volume would need trades after the playhead.
There is no footprint or cluster view.
POC and Value Area bounds are not saved as drawings.
There is no multi-day profile, so today's chart carries only the prior session's three levels.

## Prior session levels

The Prior session levels control is off by default.
Turn it on to carry the previous session's point of control and value-area bounds onto today's chart as three reference hairlines.
The POC line is gold and both bounds are teal, as in the profile panel.
Each line carries one label named for the prior trading date, such as `2025-03-10 POC 5994.00`.
The lines draw under the candles and the labels draw over them, so a reference price never hides a traded one.
A line spans the visible range up to the playhead and stops there.
A line whose price is outside the visible price range draws no line and no label.

The levels come from the prior session's own stored exports, never from the loaded day.
The sidecar reads that session once, computes the POC and the Value Area, and caches them for the process lifetime.
A seek, a toggle, a frame or a day reload never reads that session again, so no print of today can move a line.
Every frame carries the three levels as integer ticks, as the print archive carries prices, so no float drift can move a line.

The prior session is the nearest earlier stored date of the same dataset in the inventory.
The inventory lists prepared day files and the weekday dates of converted files, so it holds no weekend date.
A Monday therefore carries the previous Friday, and a weekday without a stored session, such as a holiday, is skipped the same way.
The rows use the default 30-row profile binning, because the levels are computed once and do not follow the Profile rows setting.
The POC line sits on the most traded tick of the POC row, and each bound sits on the outer traded tick of its own Value Area row.
If you change the profile row count, the legend can show different prices from the carry lines.
A carry line therefore sits on a price that traded, never on a half-tick row edge.
The bounds use the same 70 percent expansion rule as the profile, so the value area always holds at least 70 percent of the prior session volume.
The scan uses the same session filter as the replay, so a repeated snapshot row and a print at the next session open stay out of the levels.

A dataset's first day has no earlier stored date, so the header reads No prior session, the control is absent and nothing draws.
When the nearest earlier session holds no stored prints or is missing a converted file, the sidecar walks further back to the last earlier session that holds prints.
When no earlier session holds prints, the header reads No prior session, the control is absent and nothing draws.

## Multi-day overlay

The **Overlay day** picker draws one earlier session over the wick chart as a single translucent close line.
It starts at None, and None draws nothing and requests nothing.
The picker lists only earlier prepared days of the same dataset, nearest first, because a later day would show data that the loaded replay has not reached.
Each day saves its own choice with its other display controls, and a saved choice that the picker no longer offers falls back to None alone.

Both days are measured from their own session open, so two days compare by shape without price-axis distortion.
The line height is the overlay day's percentage change from its open, and the loaded day's own open price gives that change its place on the chart.
The loaded day's candles keep their prices, and the price axis always names the loaded day's prices.
The axis range grows while the line would leave the pane, and clearing the overlay returns the chart to the single-day axis.
One legend line states the rule, such as `2025-03-10 · % change from open`.

The overlay follows the playhead at the same elapsed time since the session open, never the wall clock, so two sessions of different length line up at their opens.
A scrub therefore advances or rewinds the overlay to the same elapsed session time.
A shorter overlay day ends at its own session close, and the line stops there even between two loaded bars, so it never runs into the loaded day's empty tail.
The line draws above the session and regime bands, behind the candles and below the volume profile, at a low alpha with one hairline, and it clips to the visible range.

The sidecar reads the overlay day's own stored exports and states one close per second.
Each close carries the exact number of nanoseconds from the session open to its last print.
The renderer shows only closes at or before the playhead and ignores replies from earlier selections.
The sidecar caches successful series by dataset and day for the life of the process.
If a read fails or the day has no prints, the header reports Overlay day unavailable.
Clear the selection and select the day again to retry the read.

## Session and regime bands

The wick panel draws two optional context layers behind the candles and the volume profile.
Each layer has its own labelled checkbox in the display controls, so a keyboard user can turn it on without a pointer.
Both toggles save with the other display controls for the dataset and day.
A toggle repaints the layers without a day reload.

The Session bands layer draws three hairlines at the true session instants of the loaded trading day.
The open sits at 17:00 Chicago time on the prior date, which is the Globex open.
The settlement sits at 15:00 Chicago time, the end of the CME settlement period for the day.
The close sits at 16:00 Chicago time, before the daily maintenance break.
The instants follow the America/Chicago zone rules, so a daylight saving change moves them by one hour in UTC.
A trading date that falls on Saturday or Sunday has no session and draws no boundaries.
Teal marks the open, gold marks the settlement and red marks the close.

The Regime bands layer shades the regime that the day frames carry for each decision.
Consecutive equal regimes merge into one span, and a hairline marks where the regime changes.
A missing or unassigned regime leaves an unshaded gap, so the band never bridges it.
Current exports assign one regime per session, so the band covers the loaded session in that regime.

Both layers clip to the visible bar range and stop at the playhead.
The chart domain reaches the playhead, so a boundary that falls after the last trade still draws once the playhead reaches it.
A boundary after the playhead is not drawn, so scrubbing reveals the context in order.
Changing the wick interval or resizing the panel keeps the layers aligned with the bars.
A saved toggle that is not a boolean falls back to off for that layer only.

## Causal indicators

The wick chart offers two optional overlays that use only the prints at or before the playhead.
No value therefore includes a trade that the user has not reached.
Each overlay has its own labelled checkbox in the display controls, both default to off and both repaint without a day reload.
Both toggles save with the other display controls for the dataset and day, and each preset resets them to off.

The VWAP line uses every traded print from the session open to the playhead and weights each print by traded size.
A sample at a bar uses the prints at or before that bar start, and the line ends on the playhead itself.
The right end of the line shows the current value in points.
An empty prefix or a prefix with no traded size reports no value, so the line shows no point instead of a flat zero.
The price scale fits the visible line while the overlay is on, so a cumulative VWAP that leaves the candle range stays inside the pane.

The realized volatility strip sits above the volume bars with its own scale and one hairline baseline at zero, so its value never reads as a price.
The value is the population standard deviation of the log returns of consecutive bar closes in the selected window, in ticks.
The window is 5, 10, 20 or 60 bars of the selected wick interval, chosen in the display controls next to the toggle.
The window counts bars, so the same setting measures the same number of bars at every interval, and a change of interval or window recomputes the strip.
A window of N closes contains at most N - 1 returns.
Completed bars enter the strip at their closing boundaries.
The cursor uses the last processed price for the partial bar.
The sidecar supplies up to 59 earlier closes to keep the first visible window complete.
A sample needs at least two returns, so a window that holds fewer closes reports no value and the strip breaks.
The value is never annualized, and the only scaling is the tick price at the cursor.
The strip label reads RV followed by the window in bars and the current value in ticks, or a dash while the window holds fewer than two returns.

Both lines sample the latest 150 traded intervals, as the candles do, and both clip to the visible bars.
Neither line draws a sample after the playhead.
The lines draw over the candles and under the volume profile.
The chart domain reaches the playhead while either overlay is on, so the VWAP line ends exactly at the cursor.
A backward seek moves the clock and both lines back with it.

The renderer asks the sidecar for one archive of prints per loaded day, and only when an overlay is first turned on.
The archive holds int32 quads in execution order: milliseconds from the session open, price in tick quarters, traded size and the nanoseconds inside that millisecond.
The sidecar packs it once per load, so no frame carries the tape.
Every frame carries the count of prints it has processed, and that count caps both lines, so a print in the playhead's own millisecond counts only once the replay reaches it.
Historical VWAP samples use the exact bar start.
At the playhead, the cursor replaces any sample in the same millisecond.
The VWAP sums accumulate while the clock moves forward and rebuild from the nearest checkpoint when it moves back.
The renderer reuses visible historical VWAP readings and one cursor reading by print count.
It saves the sums every 2048 prints.
A backward lookup replays at most 2047 prints from a checkpoint.
A seek can require several lookups and forward scans for newly visible samples.
A failed archive request keeps the toggles that asked for it, and the next change of either toggle asks again without a reload of the day.

## Event markers

The strip above the chart draws one row per event class at the event's own timestamp.
A row carries its own colour and its own legend entry at the right edge of the strip.
The strip is hidden while every class is off, and it grows by one row for each class that is on.
**Outcome Markers** keeps its fill and toxic rows, and the three new classes start off.

- **Large trades** marks one trade print at or above the causal threshold.
  The threshold is the 99.9th percentile of the printed sizes at or before the playhead, and never below the transport's 50-contract large-trade threshold.
  The first 2048 prints of a session use the 50-contract threshold, because a quantile of a short prefix means nothing.
  A later print never counts toward the threshold at an earlier instant, so a backward seek restores the marks that the earlier playhead had.
  The legend row reads the current threshold, such as `Large ≥54`, so a mark always shows why another print did not qualify.
  The row and its toggle stay hidden when the day holds no print of at least the transport threshold.
- **Auctions** marks each side-less auction trade print, which in the current exports is the opening auction at the 17:00 CT session open.
  The sidecar collects these instants once per day load, and the row stays hidden when the day carries none.
- **Regime changes** marks each decision instant whose regime differs from the previous decision, so the first entry marks the day's opening assignment.
  A missing or unassigned regime draws no mark, and the row stays hidden when the day carries no named change.

The strip keeps only the visible window and at most 240 markers in one frame.
Each row places the largest prints first at their exact timestamps and skips marks that would overlap them on the chart.
This also applies across bar boundaries and gaps without trades.
If more than 240 marks remain, the strip reserves one place per nonempty row and distributes the rest in proportion to the remaining marks.
No marker appears after the playhead.
Each class that is on reserves the trailing chart slot, so a mark near the playhead stays left of the price axis.

Click a marker to select that event.
The clock seeks to the marker's exact instant.
A marker on a print selects that print row rather than the FILL rows beside it, so the Inspector's Event tab shows the trade and a linked tape highlights it.
A regime marker selects its decision boundary, which can follow that print at the same timestamp, so the Inspector shows the new regime.
A marker click respects the wick panel's **Link** state, as a candle click does.

## Tape views

Each view ends at the playhead and uses a bounded window.

- **Tape** shows the latest 48 trade prints in reverse execution order, not passive fill messages.
  Filter these 48 prints by minimum quantity and aggressor (Buy or Sell), or sort by descending price, size or accumulated quantity.
  Filters do not fetch older prints.
  **Time** restores execution order, including ties.
  Toggle **Aggressor** for the trade side and **Accumulated** for running quantity at that price within the UTC second.
  The running quantity includes earlier prints outside the filter and window.
- **Bar** shows OHLC, volume and trade count for the latest 48 traded intervals, including the partial current bar.
- **Spawn** shows the latest 24 decisions on each side with calibrated fill and joint toxic-fill probabilities and gated status.

## Read the replay

- Prices are ES points.
  Candles show the latest 150 traded intervals and exclude future trades from the current bar.
  Empty intervals have no candle.
- Scroll the paired queue tables to inspect the latest 24 spawns per side.
  Ahead shows the initial and remaining quantities for a one-lot order at the touch.
  The line traces changes over the first second, with millisecond display resolution.
  Only `qsim` queue replay establishes the actual fill time because the exported rows contain horizon flags, not fill timestamps.
  Expiry appears after one second.
  Toxicity appears on the first observed event at least one second after fill.
  Reveal all outcomes bypasses these gates for already spawned orders only.
- The chart shows fill probability and joint toxic-fill probability, not toxicity conditional on fill.
  It uses the frozen stride-one TCN pipeline from `scripts/ticket12_predict.py`.
  The first 50 spawns per side have no prediction.
  The background band uses one regime for the entire session, based on five prior days of realized volatility.

## Implementation and limits

Electron starts a Python HTTP server on an OS-assigned loopback port.
The main process owns the per-launch header secret and forwards commands and SSE frames through a sandboxed preload bridge.
It accepts a command only from the app window main frame and validates a file name before any dialog or capture.
One clock drives the panels in a CSS grid.
The stream targets 30 frames per second and sends bounded snapshots rather than an unbounded tape.
The one larger transfer is the indicator archive, which the renderer fetches once for the loaded day and only while an overlay is on.
The day overlay is the second, read once for the selected day and kept while that day stays loaded.
The renderer keeps one frame ahead during play and coalesces draws on animation frames.
At high speeds, intermediate events may pass between draws, but the book still processes every intervening event.
Step through individual events for inspection.

The sidecar uses the previous UTC file to seed the book and applies pre-session changes.
It skips the redundant midnight snapshot in the second file.
Every 60,000 rows it saves ordered resting quantities, not historical order timestamps or rolling statistics.
A seek restores a `qsim` book before the retained spawns and replays forward, including priority changes, partial cancels and passive fills.
The app does not use rolling book statistics for predictions.
It reads the original session features instead.

Local inventory took 159 ms for 90 sessions.
Cold loads took 23.134 s for ESH5 on March 10, 2025 (22,454,144 events) and 13.236 s for ESU4 on June 18, 2024 (8,293,902 events).
These times exclude Python startup, inventory and UI rendering.

March 11 selection measurements on the warm prototype day:

- The sidecar loaded 24,810,864 events in 2.877 s.
  `/spawn`, `/event` and `/day` read the current selection under the clock lock.
  The renderer receives the same details in each frame, without another request or day load.
- Median / p95 loopback HTTP times over 100 requests per endpoint were 0.35 / 0.49 ms for `/spawn`, 0.29 / 0.47 ms for `/event` and 0.32 / 0.39 ms for `/day`.
- Seeks at 1,800 / 53,900 / 64,800 session seconds took 55 / 230 / 120 ms.
- At 1×, 10× and Max, decoded throughput was 29.98, 29.97 and 29.91 fps.
  The corresponding p95 frame intervals were 37.07, 39.62 and 45.41 ms.

March 11 navigation measurements on the warm prototype day:

- Index construction took 101 ms of a 2.495 s load.
- Seeks at 1,800 / 53,900 / 64,800 session seconds took 54 / 226 / 118 ms.
- Next and previous jumps near 16:00 UTC took 6 / 105 ms for Fill, 7 / 119 ms for Toxic and 115 / 88 ms for Large Trade.
- At 1×, 10× and Max, decoded throughput was 29.98, 29.98 and 29.81 fps respectively.
  The corresponding p95 frame intervals were 38.22, 38.53 and 35.00 ms.
  Max advanced 1,344 simulated seconds in about 10 wall seconds on this segment.

Original March 11 prototype measurements with 24,810,864 events:

| Measurement | Result |
| --- | ---: |
| Cold day load, excluding Python startup | 33.41 s |
| Feature preparation, TCN and calibration, included above | 13.49 s |
| FIFO checkpoints, included above | 17.43 s |
| Warm day load | 2.89 s |
| Seek at 1,800 / 53,900 / 64,800 session seconds | 160 / 226 / 112 ms |
| 1x stream, mean fps / p95 interval | 29.98 / 37.07 ms |
| 10x stream, mean fps / p95 interval | 29.98 / 39.83 ms |

Seek timing runs from HTTP command to the first decoded SSE frame.
Stream samples cover 301 decoded frames per speed, starting near 16:00 UTC.
These numbers measure the local transport, not GPU presentation or the busiest interval of the day.

Candlesticks use [TradingView Lightweight Charts](https://www.tradingview.com/).
