# ES Replay

Home shows sidecar status, the verified frozen checkpoint hash prefix, and local dataset coverage.
Select a dataset card or search by part of a trading date under **Open a day**.
Select a row to open the session paused at 14:00 UTC.
**Open prototype** selects ESH5 on March 11, 2025.

**Home** pauses the replay and retains the clock, speed and outcome settings.
Use **Return to** to resume the same session, or **Open a day** in the workspace to browse in a left panel.
A new day replaces the loaded replay only after the load succeeds.
**Cancel** stops the load at the next stage or FIFO chunk boundary.
A running inference pass or parquet read must finish first.
Completed cache files remain available.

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

## Read the replay

- Drag the scrubber and release it to seek.
  Event pauses and applies one MBO row, including rows that share a timestamp.
  Spawn pauses at the next stored decision's first `F_LAST` row.
- Prices are ES points.
  Candles show the latest 150 traded seconds and exclude future trades from the current second.
  Empty seconds have no candle.
  The tape shows the latest 24 trade prints, not passive fill messages.
- Scroll the paired queue tables to inspect the latest 24 spawns per side.
  Ahead shows the initial and remaining quantities for a one-lot order at the touch.
  The line traces changes over the first second, with millisecond display resolution.
  Only `qsim` queue replay establishes the actual fill time because the exported rows contain horizon flags, not fill timestamps.
  Expiry appears after one second.
  Toxicity appears on the first observed event at least one second after fill.
  Reveal all outcomes bypasses these gates for already spawned orders only.
- The chart shows calibrated fill probability and joint toxic-fill probability, not toxicity conditional on fill.
  It uses the frozen stride-one TCN pipeline from `scripts/ticket12_predict.py`.
  The first 50 spawns per side have no prediction.
  The background band uses one regime for the entire session, based on five prior days of realized volatility.

## Implementation and limits

Electron starts a Python HTTP server on an OS-assigned loopback port.
The main process owns the per-launch header secret and forwards commands and SSE frames through a sandboxed preload bridge.
One clock drives all four panels in a fixed CSS grid.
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
