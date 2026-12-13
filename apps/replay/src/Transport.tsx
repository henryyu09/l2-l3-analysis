import { useEffect, useLayoutEffect, useRef, useState, type Dispatch, type SetStateAction } from 'react'
import { bookmarkTargets, clamp, parseTime, type Bookmark, type Bounds } from './navigation'
import { clock, scrubPreviewMs, type Frame } from './plots'
import { speeds, bookmarkLimit } from './workspace'
import { command, type Command } from './shortcuts'
import { check, duration, step, type Checked, type Loop } from './loop'

export type Action = 'play' | 'event' | 'spawn' | 'speed' | 'seek' | 'reveal' | 'session' | 'move' | 'loop'
export type DayCommand = { day: string; value: number | null | [number, number, boolean] }

type Props = {
  frame: Frame; bookmarks: Bookmark[]; save(bookmarks: Bookmark[]): void
  loop: Loop; checked: Checked; setLoop: Dispatch<SetStateAction<Loop>>; busy: boolean
  control(action: Action, value?: number | boolean | 'max' | DayCommand): void; onHelp(): void
}

// The range readout names the two cursor times and the span that they hold. A
// half-marked or reversed range still names the times that it holds, so the
// marks read back as they were set.
function readout({ begin, end, range }: Checked, at: (ns: number) => string) {
  if (begin !== undefined && end !== undefined) {
    return `A ${at(begin)} → B ${at(end)} UTC${range ? ` · ${duration(range)}` : ''}`
  }
  if (begin !== undefined) return `A ${at(begin)} UTC`
  return end !== undefined ? `B ${at(end)} UTC` : 'No range'
}

export function Transport({ frame, bookmarks, save, control, onHelp, loop, checked, setLoop, busy }: Props) {
  const { playing, speed, time, ms, index, coverage, stream, sessionOnly, largeTrade, jumps, interval } = frame
  const bounds = sessionOnly ? coverage : stream
  const [begin, end] = bounds
  const [scrub, setScrub] = useState<number>()
  const [error, setError] = useState('')
  const go = useRef<HTMLDialogElement>(null)
  const marks = useRef<HTMLDialogElement>(null)
  const [marked, setMarked] = useState(time)
  const [editing, setEditing] = useState<Bookmark>()
  const full = !editing && bookmarks.length >= bookmarkLimit
  const start = scrubPreviewMs(ms, time, 0)
  const stamp = (t: number) => start + Math.floor(Math.round(t * 1e9)/1e6)
  const shown = scrub == null ? ms : stamp(clamp(scrub, bounds))
  const precise = (t: number) => clock(stamp(t)) + String(Math.round(t * 1e9) % 1e6).padStart(6, '0')
  const span = `${precise(begin)} → ${precise(end)} UTC`
  const seek = (t: number) => control('seek', t)
  // The session bounds, the playhead and the marks as session nanoseconds, the
  // exact clock that the bars and the loop range use.
  const limits: Bounds = [Math.round(begin*1e9), Math.round(end*1e9)]
  const at = Math.round(time*1e9)
  const day = `${frame.day.dataset}:${frame.day.date}`
  const { range } = checked
  const clockOf = (ns: number) => clock(start + ns/1e6)
  const percent = (ns: number) => 100*(ns - limits[0])/(limits[1] - limits[0] || 1)
  // A move names the exact instant of its bar boundary, so it never carries the
  // sub-millisecond remainder of the cursor that it started from.
  const move = (target: number) => control('move', { day, value: target/1e9 })
  // A job owns the sidecar, so the range marks and the bar steps wait for it to
  // settle instead of queueing commands onto its load, cancel or retry path.
  function mark(edge: 'begin' | 'end') {
    if (busy) return
    // The update reads the loop that is current, so two marks that land in one
    // render keep each other and a mark never plays a stale range.
    setLoop(current => {
      const next = { ...current, [edge]: at }
      // Two marks that do not order, or that leave the active bounds, have no
      // loop, so marking one drops the loop.
      return { ...next, active: next.active && !!check(next, limits).range }
    })
  }
  function toggle() {
    if (busy) return
    setLoop(current => check(current, limits).range ? { ...current, active: !current.active } : current)
  }
  function bar(direction: -1 | 1) {
    if (busy) return
    move(step(at, direction, interval*1e6, limits, range))
  }

  // The sidecar clock owns the wrap, so the range travels with every change and
  // no frame that it publishes shows a playhead past the end. The range also
  // names its day, so a command that outlives a day change is dropped there.
  useEffect(() => {
    control('loop', { day, value: range ? [range.begin/1e9, range.end/1e9, loop.active] : null })
  }, [range?.begin, range?.end, loop.active, day])

  // A range that the active bounds no longer hold cannot play, so the loop turns
  // off as soon as a bounds change leaves it outside them.
  const valid = !!range
  useEffect(() => {
    if (valid) return
    setLoop(current => current.active ? { ...current, active: false } : current)
  }, [valid])

  // The key handler runs from the latest render, so a mark or a bar step reads
  // the frame on screen even though the listener subscribes once.
  const send = useRef<(next: Command) => void>(() => {})
  useLayoutEffect(() => {
    send.current = next => {
      if (next.action === 'play') control('play', !playing)
      else if (next.action === 'seek') control('seek', next.edge === 'begin' ? begin : end)
      else if (next.action === 'help') onHelp()
      else if (next.action === 'mark') mark(next.edge)
      else if (next.action === 'loop') toggle()
      else if (next.action === 'bar') bar(next.step)
      else control(next.action, next.step)
    }
  })
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (e.altKey || e.ctrlKey || e.metaKey || document.querySelector('dialog[open]') ||
        (e.target instanceof HTMLElement && e.target.matches('input:not([type=range]), textarea, select, [contenteditable]'))) return
      const next = command(e)
      if (!next) return
      e.preventDefault()
      if (e.repeat) return
      send.current(next)
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [])

  function marker(ns: number, key: string, kind: string, label = kind) {
    const [from, to] = limits
    if (ns < from || ns > to) return null
    return <i key={key} className={kind} title={`${label} · ${clockOf(ns)} UTC`}
      style={{ left: `${percent(ns)}%` }} />
  }
  const targets = { ...jumps, Bookmark: bookmarkTargets(bookmarks, time, bounds) }
  return <footer>
    <div className="transport">
      <button className="primary" title="Play / Pause (Space)" onClick={() => control('play', !playing)}>{playing ? 'Ⅱ  Pause' : '▶  Play'}</button>
      {(['event', 'spawn'] as const).map(action => <div className="pair" key={action}>
        <button title={`Previous ${action} (${action === 'spawn' ? 'Shift + ' : ''}←)`} onClick={() => control(action, -1)}>‹</button>
        <button title={`Next ${action} (${action === 'spawn' ? 'Shift + ' : ''}→)`} onClick={() => control(action)}>{action === 'spawn' ? 'Spawn' : 'Event'} ›</button>
      </div>)}
      <div className="pair" aria-label="Step by bar">
        <button aria-label="Previous bar" title="Previous bar (,)" disabled={busy} onClick={() => bar(-1)}>‹</button>
        <button aria-label="Next bar" title="Next bar (.)" disabled={busy} onClick={() => bar(1)}>Bar ›</button>
      </div>
      <div className="pair" aria-label="Playback speed">
        {speeds.map(v => <button key={v} aria-pressed={speed === v} onClick={() => control('speed', v)}
          title={v === 'max' ? 'Fastest replay at frame cadence' : `${v}× speed`}>{v === 'max' ? 'Max' : `${v}×`}</button>)}
      </div>
      <div className="scrubber">
        <input type="range" step={.001} aria-label="Seek session" title={`${span} (Home / End)`}
          min={Math.floor(begin*1000)/1000} max={Math.ceil(end*1000)/1000}
          value={scrub ?? time} onChange={e => setScrub(Number(e.target.value))}
          onPointerUp={e => { seek(clamp(Number(e.currentTarget.value), bounds)); setScrub(undefined) }}
          onKeyUp={e => { if (scrub != null) { seek(clamp(scrub, bounds)); setScrub(undefined) } }}
          onPointerCancel={() => setScrub(undefined)} />
        <div>{coverage.map((t,i) => marker(Math.round(t*1e9), `s${i}`, 'Session'))}
          {bookmarks.map((b,i) => marker(Math.round(b.time*1e9), `b${i}`, 'Bookmark'))}
          {range && <i className="LoopRange" style={{ left: `${percent(range.begin)}%`,
            width: `${percent(range.end) - percent(range.begin)}%` }} />}
          {checked.begin !== undefined && marker(checked.begin, 'A', 'Loop', 'Loop A')}
          {checked.end !== undefined && marker(checked.end, 'B', 'Loop', 'Loop B')}</div>
      </div>
      <button onClick={() => { setError(''); go.current?.showModal() }}>Go To</button>
      <div className="text-right font-mono">
        <strong>{new Date(shown).toISOString().slice(5,10)} {clock(shown)} UTC</strong>
        <div className="muted">Event {index.toLocaleString('en-US')}</div>
      </div>
    </div>
    <div className="transport jumps">
      <label className="flex gap-2 items-center cursor-pointer" title={`Clamp to first and last session decisions. Active: ${span}`}>
        <input type="checkbox" checked={sessionOnly} onChange={e => control('session', e.target.checked)} />
        Current session only <small>{sessionOnly ? 'Clamped' : 'Full stream'}</small>
      </label>
      <span className="muted ml-auto">Jump</span>
      {Object.entries(targets).map(([label, pair]) => <div className="pair" key={label}>
        <button title={`Previous ${label}`} disabled={pair[0] == null} onClick={() => seek(pair[0]!)}>‹</button>
        <span>{label}{label === 'Large Trade' && ` ≥${largeTrade}`}</span>
        <button title={`Next ${label}`} disabled={pair[1] == null} onClick={() => seek(pair[1]!)}>›</button>
      </div>)}
      <button onClick={() => { setMarked(time); setEditing(undefined); marks.current?.querySelector('form')?.reset(); marks.current?.showModal() }}>Bookmarks ({bookmarks.length})</button>
    </div>
    <div className="transport loop">
      <button disabled={busy} title="Mark loop start at the cursor ([)" onClick={() => mark('begin')}>Set A</button>
      <button disabled={busy} title="Mark loop end at the cursor (])" onClick={() => mark('end')}>Set B</button>
      <button aria-pressed={loop.active} disabled={busy || !range} title="Loop the marked range (L)" onClick={toggle}>Loop</button>
      <span className="font-mono muted">{readout(checked, clockOf)}</span>
      {checked.refusal && <span role="alert" className="ask">{checked.refusal}</span>}
    </div>
    <dialog ref={go} className="popup" aria-label="Go To">
      <form onSubmit={e => {
        e.preventDefault()
        try {
          seek(parseTime(String(new FormData(e.currentTarget).get('utc')), start, bounds))
          go.current?.close()
        } catch (err) { setError((err as Error).message) }
      }}>
        <strong>Go To · {span}</strong>
        <input autoFocus name="utc" aria-label="UTC or elapsed" placeholder="HH:MM:SS UTC or +HH:MM:SS elapsed" onChange={() => setError('')} />
        {error && <span role="alert" className="ask">{error}</span>}
        <div className="flex gap-2 justify-end"><button type="button" onClick={() => go.current?.close()}>Cancel</button><button className="primary">Go To</button></div>
      </form>
    </dialog>
    <dialog ref={marks} className="popup" aria-label="Bookmarks">
      <form key={editing?.id ?? 'new'} onSubmit={e => {
        e.preventDefault()
        if (full) return
        const data = new FormData(e.currentTarget)
        const fields = { name: String(data.get('name')).trim(), note: String(data.get('note')).trim() }
        if (editing) {
          save(bookmarks.map(b => b === editing ? { ...b, ...fields } : b))
          setEditing(undefined)
        } else {
          const id = Math.max(0, ...bookmarks.map(b => b.id)) + 1
          save([...bookmarks, { id, time: marked, ...fields }].sort((a,b) => a.time-b.time))
        }
        e.currentTarget.reset()
      }}>
        <strong>Bookmark · {clock(stamp(editing?.time ?? marked))} UTC</strong>
        {full && <span role="status">Limit: {bookmarkLimit} bookmarks. Delete one to add another.</span>}
        <input autoFocus defaultValue={editing?.name} name="name" placeholder="Name" aria-label="Name" required pattern=".*\S.*" maxLength={80} />
        <input defaultValue={editing?.note} name="note" placeholder="Note (optional)" aria-label="Note" maxLength={300} />
        <div className="flex gap-2 justify-end"><button type="button" onClick={() => marks.current?.close()}>Close</button><button disabled={full}>{editing ? 'Save Changes' : 'Add Bookmark'}</button></div>
      </form>
      <div className="overflow-y-auto">
        {bookmarks.map(b => <div key={b.id} className="flex gap-2 mb-2">
          <button className="mark" disabled={clamp(b.time, bounds) !== b.time} onClick={() => { seek(b.time); marks.current?.close() }}>
            <span className="gold">{clock(stamp(b.time))}</span> {b.name}<small className="block">{b.note}</small></button>
          <button onClick={() => setEditing(b)}>Edit</button>
          <button onClick={() => { if (editing === b) setEditing(undefined); save(bookmarks.filter(item => item !== b)) }}>Delete</button>
        </div>)}
      </div>
    </dialog>
  </footer>
}
