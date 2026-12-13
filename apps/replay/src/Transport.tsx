import { useEffect, useRef, useState } from 'react'
import { bookmarkTargets, clamp, parseTime, type Bookmark } from './navigation'
import { clock, scrubPreviewMs, type TransportFrame } from './plots'
import { speeds, bookmarkLimit } from './workspace'
import { command } from './shortcuts'

export type Action = 'play' | 'event' | 'spawn' | 'speed' | 'seek' | 'reveal' | 'session'

type Props = {
  frame: TransportFrame; bookmarks: Bookmark[]; save(bookmarks: Bookmark[]): void
  control(action: Action, value?: number | boolean | 'max'): void; onHelp(): void
}

export function Transport({ frame, bookmarks, save, control, onHelp }: Props) {
  const { playing, speed, time, ms, index, coverage, stream, sessionOnly, largeTrade, jumps } = frame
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

  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (e.altKey || e.ctrlKey || e.metaKey || document.querySelector('dialog[open]') ||
        (e.target instanceof HTMLElement && e.target.matches('input:not([type=range]), textarea, select, [contenteditable]'))) return
      const next = command(e)
      if (!next) return
      e.preventDefault()
      if (e.repeat) return
      if (next.action === 'play') control('play', !playing)
      else if (next.action === 'seek') control('seek', next.edge === 'begin' ? begin : end)
      else if (next.action === 'help') onHelp()
      else control(next.action, next.step)
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [playing, begin, end, control, onHelp])

  function marker(t: number, key: string, kind: string) {
    if (t < begin || t > end) return null
    return <i key={key} className={kind} title={`${kind} · ${clock(stamp(t))} UTC`}
      style={{ left: `${100*(t-begin)/(end-begin || 1)}%` }} />
  }
  const targets = { ...jumps, Bookmark: bookmarkTargets(bookmarks, time, bounds) }
  return <footer>
    <div className="transport">
      <button className="primary" title="Play / Pause (Space)" onClick={() => control('play', !playing)}>{playing ? 'Ⅱ  Pause' : '▶  Play'}</button>
      {(['event', 'spawn'] as const).map(action => <div className="pair" key={action}>
        <button title={`Previous ${action} (${action === 'spawn' ? 'Shift + ' : ''}←)`} onClick={() => control(action, -1)}>‹</button>
        <button title={`Next ${action} (${action === 'spawn' ? 'Shift + ' : ''}→)`} onClick={() => control(action)}>{action === 'spawn' ? 'Spawn' : 'Event'} ›</button>
      </div>)}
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
        <div>{coverage.map((t,i) => marker(t, `s${i}`, 'Session'))}
          {bookmarks.map((b,i) => marker(b.time, `b${i}`, 'Bookmark'))}</div>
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
