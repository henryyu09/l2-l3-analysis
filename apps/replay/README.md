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
June 2026 dataset9 has no supported tick source and is coverage-only.
Opening a day requires `results/frozen/manifest.json` and its checkpoint and calibration files.
The hash on Home indicates verified files, not a resident inference model.
The first five sessions, or sessions without all five prior exports, use pooled calibration with no assigned regime.

The sidecar verifies both model artifacts against the manifest at every load.
It writes only local replay caches to `.cache/`.
Delete that directory with the app closed to rebuild predictions and FIFO checkpoints after code changes.
Cache keys include source file sizes and modification times, and prediction keys also include the manifest digest.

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
  Shortcuts do not apply in text fields or dialogs.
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
One clock drives the panels in a CSS grid.
The stream targets 30 frames per second and sends bounded snapshots rather than an unbounded tape.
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
