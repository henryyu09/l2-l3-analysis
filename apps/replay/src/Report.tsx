import { useState, type ReactNode } from 'react'
import { carryPrice } from './carry'
import type { Display } from './display'
import { sliceRequest, type ExportFormat } from './export'
import { parseTime } from './navigation'
import { clock, scrubPreviewMs, type Frame } from './plots'
import type { Operation } from './retry'

const dash = '-'
const count = (value: number) => value.toLocaleString('en-US')
const ticks = (value: number | null) => value == null ? null : count(value)
const score = (value: number | null) => value == null ? dash : value.toFixed(4)

function Rows({ entries }: { entries: [string, ReactNode][] }) {
  return <dl>{entries.map(([name, value]) => <div key={name}><dt>{name}</dt>
    <dd>{value == null || value === '' ? dash : value}</dd></div>)}</dl>
}

// The session report of the loaded day, and the slice export. Every number comes
// from the sidecar: the day values ride the frame, and the slice rows come from
// one request, so no report value has a second implementation here.
export function SessionReport({ frame, display, run, onClose }: {
  frame: Frame; display: Display; run(operation: Operation): Promise<boolean>; onClose(): void
}) {
  const { report, day } = frame
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [whole, setWhole] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  // The two empty fields mean the default range: the session open and the playhead.
  // The whole-day switch moves the empty End to the last stored instant, so one
  // click exports every spawn of the day instead of stopping at the cursor.
  const open = scrubPreviewMs(frame.ms, frame.time, 0)
  const elapsed = (text: string) => Math.round(parseTime(text, open, [0, 86400]) * 1e9)
  const last = whole ? frame.stream[1] : frame.time
  const playhead = Math.round(frame.time * 1e9)

  async function exportSlice(format: ExportFormat) {
    setError('')
    let request
    try {
      const stop = end ? elapsed(end) : Math.round(last * 1e9)
      // The causal end is pinned here, so playback cannot extend it while the
      // export runs, and the sidecar clamps it again as the last authority.
      request = sliceRequest(start ? elapsed(start) : 0, whole ? stop : Math.min(stop, playhead),
        display.queue, display.probability, whole)
    } catch (failure) {
      setError(String(failure).replace(/^Error: /, ''))
      return
    }
    setBusy(true)
    try {
      await run({ kind: 'slice', format, day: { dataset: day.dataset, date: day.date }, request })
    } finally {
      setBusy(false)
    }
  }

  return <section className="inspector report" aria-label="Session report">
    <h2>Session report <button aria-label="Close session report" onClick={onClose}>Close</button></h2>
    <h2>Session</h2>
    <Rows entries={[['Open UTC', report.session.open], ['Close UTC', report.session.close]]} />
    <h2>Day</h2>
    <Rows entries={[
      ['Prints', count(report.prints)],
      ['Volume', count(report.volume)],
      ['High ticks', ticks(report.ticks.high)],
      ['Low ticks', ticks(report.ticks.low)],
      ['Range ticks', ticks(report.ticks.span)],
      ['VWAP', report.vwap == null ? null : report.vwap.toFixed(2)],
      ['POC', report.levels ? carryPrice(report.levels.poc) : null],
      ['VAH', report.levels ? carryPrice(report.levels.vah) : null],
      ['VAL', report.levels ? carryPrice(report.levels.val) : null],
      ['Spawns', count(report.spawns)],
      ['Coverage gaps >1s', count(report.gaps)],
    ]} />
    <h2>Up to playhead</h2>
    <Rows entries={[
      ['Spawns', count(day.spawns)],
      ['Fills', count(day.fills)],
      ['Toxic', count(day.toxic)],
      ...report.regimes.named.map(([name, value]): [string, ReactNode] => [`Regime ${name}`, count(value)]),
      ...(report.regimes.missing ? [['No regime', count(report.regimes.missing)] as [string, ReactNode]] : []),
      ['Decisions', count(report.regimes.decisions)],
    ]} />
    <h2>Model fit · fill 1s</h2>
    <Rows entries={[
      ['Brier raw', score(report.brier.raw)],
      ['Brier calibrated', score(report.brier.calibrated)],
      ['Samples', count(report.brier.samples)],
    ]} />
    <h2>Slice export</h2>
    <div className="slice">
      <label>Start <input type="text" aria-label="Slice start" placeholder={clock(open)}
        value={start} onChange={e => setStart(e.target.value)} /></label>
      <label>End <input type="text" aria-label="Slice end" placeholder={clock(frame.ms + (last - frame.time) * 1000)}
        value={end} onChange={e => setEnd(e.target.value)} /></label>
      <label className="whole"><input type="checkbox" checked={whole}
        onChange={e => setWhole(e.target.checked)} /> Include data after the cursor</label>
      <div className="row">
        <button aria-label="Export slice as CSV" disabled={busy} onClick={() => void exportSlice('csv')}>CSV</button>
        <button aria-label="Export slice as JSON" disabled={busy} onClick={() => void exportSlice('json')}>JSON</button>
      </div>
      <span className={busy ? 'bid' : 'muted'} role={busy ? 'status' : undefined}>
        {busy ? 'Exporting the slice' : `${display.queue} side · ${display.probability}`}</span>
      {error && <span role="alert" className="ask">{error}</span>}
    </div>
  </section>
}
