import { useEffect, useRef, useState } from 'react'
import { bookmarkTargets, clamp, parseTime, type Bookmark } from './navigation'
import { clock, scrubPreviewMs, type TransportFrame } from './plots'

export type Action = 'play' | 'event' | 'spawn' | 'speed' | 'seek' | 'reveal' | 'session'
const speeds = [.1, .25, .5, 1, 2, 5, 10, 'max'] as const

type Props = {
  frame: TransportFrame; bookmarks: Bookmark[]; save(bookmarks: Bookmark[]): void
  control(action: Action, value?: number | boolean | 'max'): void
}

export function Transport({ frame, bookmarks, save, control }: Props) {
  const { playing, speed, time, ms, index, coverage, stream, sessionOnly, largeTrade, jumps } = frame
  const bounds = sessionOnly ? coverage : stream
  const [begin, end] = bounds
  const [scrub, setScrub] = useState<number>()
  const [error, setError] = useState('')
  const go = useRef<HTMLDialogElement>(null)
  const marks = useRef<HTMLDialogElement>(null)
  const [marked, setMarked] = useState(time)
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
      if (e.key === ' ') {
        if (!e.repeat) control('play', !playing)
      } else if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
        if (!e.repeat) control(e.shiftKey ? 'spawn' : 'event', e.key === 'ArrowLeft' ? -1 : 1)
      } else if (e.key === 'Home' || e.key === 'End') {
        if (!e.repeat) control('seek', e.key === 'Home' ? begin : end)
      } else return
      e.preventDefault()
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [playing, begin, end, control])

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
      <button onClick={() => { setMarked(time); marks.current?.querySelector('form')?.reset(); marks.current?.showModal() }}>Bookmarks ({bookmarks.length})</button>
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
      <form onSubmit={e => {
        e.preventDefault()
        const data = new FormData(e.currentTarget)
        save([...bookmarks, { time: marked, name: String(data.get('name')).trim(), note: String(data.get('note')).trim() }].sort((a,b) => a.time-b.time))
        e.currentTarget.reset()
      }}>
        <strong>Bookmark · {clock(stamp(marked))} UTC</strong>
        <input autoFocus name="name" placeholder="Name" aria-label="Name" required pattern=".*\S.*" maxLength={80} />
        <input name="note" placeholder="Note (optional)" aria-label="Note" maxLength={300} />
        <div className="flex gap-2 justify-end"><button type="button" onClick={() => marks.current?.close()}>Close</button><button>Add Bookmark</button></div>
      </form>
      <div className="overflow-y-auto">
        {bookmarks.map((b,i) => <div key={i} className="flex gap-2 mb-2">
          <button className="mark" disabled={clamp(b.time, bounds) !== b.time} onClick={() => { seek(b.time); marks.current?.close() }}>
            <span className="gold">{clock(stamp(b.time))}</span> {b.name}<small className="block">{b.note}</small></button>
          <button onClick={() => save(bookmarks.filter(item => item !== b))}>Delete</button>
        </div>)}
      </div>
    </dialog>
  </footer>
}
