import { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { create } from 'zustand'
import { clock, plots, scrubPreviewMs, type Frame } from './plots'
import { frameBuffer } from './frameBuffer'
import './style.css'

type Action = 'play' | 'event' | 'spawn' | 'speed' | 'seek' | 'reveal'
type Day = {
  id: string; dataset: string; date: string; symbol: string | null
  begin: string | null; end: string | null; warning: string | null
  session: boolean; converted: boolean; replay: boolean
}
type Status = {
  version: string; current: string | null; loading: string | null; progress: string | null; error: string | null
}
declare global {
  interface Window {
    replay: {
      status(): Promise<Status>
      inventory(): Promise<{ model: string | null; days: Day[] }>
      load(day: string): Promise<void>
      cancel(): Promise<void>
      control(action: Action, value?: number | boolean): Promise<void>
      subscribe(listener: (json: string) => void): () => void
    }
  }
}

const usePlayback = create<Pick<Frame, 'playing' | 'speed' | 'reveal' | 'time' | 'ms' | 'index' | 'regime'> & { error?: string }>(() => ({
  playing: false, speed: 1, reveal: false, time: 0, ms: 0, index: 0, regime: '',
}))
let pending = Promise.resolve()
function control(action: Action, value?: number | boolean) {
  pending = pending.then(() => window.replay.control(action, value)).catch(error => {
    usePlayback.setState({ error: String(error) })
  })
}

function Transport() {
  const { playing, speed, time, ms, index } = usePlayback()
  const [scrub, setScrub] = useState<number>()
  const shown = scrub == null ? ms : scrubPreviewMs(ms, time, scrub)
  return <footer className="flex items-center gap-3">
    <button className="primary" onClick={() => control('play', !playing)}>{playing ? 'Ⅱ  Pause' : '▶  Play'}</button>
    <button onClick={() => control('event')}>Event ›</button>
    <button onClick={() => control('spawn')}>Spawn ›</button>
    <select aria-label="Playback speed" value={speed} onChange={e => control('speed', Number(e.target.value))}>
      {[.1,.25,.5,1,2,5,10].map(v => <option key={v} value={v}>{v}×</option>)}
    </select>
    <input className="flex-1 min-w-0" type="range" min={0} max={86400} step={.001} aria-label="Seek session"
      value={scrub ?? time} onChange={e => setScrub(Number(e.target.value))}
      onPointerUp={e => { control('seek', Number(e.currentTarget.value)); setScrub(undefined) }}
      onKeyUp={e => { control('seek', Number(e.currentTarget.value)); setScrub(undefined) }}
      onPointerCancel={() => setScrub(undefined)} />
    <div className="text-right font-mono whitespace-nowrap w-56">
      <strong>{new Date(shown).toISOString().slice(5,10)} {clock(shown)} UTC</strong>
      <div className="muted">Event {index.toLocaleString('en-US')}</div>
    </div>
  </footer>
}

function Workspace({ day, home, browse }: { day: Day; home(): void; browse(): void }) {
  const reveal = usePlayback(s => s.reveal)
  const regime = usePlayback(s => s.regime)
  const error = usePlayback(s => s.error)
  useEffect(() => {
    const view = plots()
    const select = frameBuffer()
    let latest: Frame | undefined, requested = 0
    function draw() {
      requested = 0
      if (!latest) return
      const { playing, speed, reveal, time, ms, index, regime } = latest
      usePlayback.setState({ playing, speed, reveal, time, ms, index, regime })
      view.draw(latest)
    }
    const schedule = () => { requested ||= requestAnimationFrame(draw) }
    const off = window.replay.subscribe(json => {
      latest = select(JSON.parse(json))
      schedule()
    })
    window.addEventListener('resize', schedule)
    return () => {
      off(); cancelAnimationFrame(requested); window.removeEventListener('resize', schedule); view.remove()
    }
  }, [])
  return <main>
    <header className="flex items-center gap-4">
      <button onClick={home}>Home</button><button onClick={browse}>Open a day</button>
      <h1>{day.symbol}</h1><span className="muted">{day.date}</span><span className="tag">REPLAY</span>
      {error && <span className="ask">{error}</span>}
      <label className="ml-auto flex gap-2 items-center cursor-pointer">
        <input type="checkbox" checked={reveal} onChange={e => control('reveal', e.target.checked)} />
        <span className={reveal ? 'gold' : ''}>Reveal all outcomes</span>
      </label>
    </header>
    <section><h2>Trades <small>1s OHLC</small></h2><div id="candles" className="flex-1 min-h-0" /></section>
    <section className="row-span-2"><h2>Depth <small>Price / Qty / Orders</small></h2><canvas id="depth" /></section>
    <section className="row-span-2"><h2>Tape <small>UTC / Price / Qty</small></h2><canvas id="tape" /></section>
    <section><h2>Calibrated probability <small>1s + 1s</small>
      <span className="ml-auto bid">Bid fill</span><span className="ask">Ask fill</span><span className="gold">Toxic fill</span>
      <span className="tag uppercase">{regime === 'unassigned' ? 'Pooled' : `${regime} RV`}</span></h2><canvas id="probabilities" /></section>
    <section className="col-span-3">
      <div className="grid grid-cols-2 divide-x divide-slate-700">
        {['BID', 'ASK'].map(s => <h2 key={s} className="queue-head"><span className={s.toLowerCase()}>{s} spawns</span>
          <small>Price</small><small>Ahead</small><small>Queue · 1s</small><small>Outcome</small></h2>)}
      </div>
      <div className="orders"><canvas id="BID"/><canvas id="ASK"/></div>
    </section>
    <Transport />
  </main>
}

const datasets = { bear: 'ESH25', esu24: 'ESU24', dataset9: 'June 2026 · dataset9' }

function Browser({ days, current, open, busy }: {
  days: Day[]; current?: string | null; open(day: Day): void; busy: boolean
}) {
  const [filter, setFilter] = useState('')
  const [search, setSearch] = useState('')
  const rows = days.filter(day => (!filter || day.dataset === filter) && day.date.includes(search.trim()))
  return <>
    <div className="datasets">
      {Object.entries(datasets).map(([id, name]) => {
        const group = days.filter(day => day.dataset === id)
        return <button key={id} aria-pressed={filter === id} onClick={() => setFilter(filter === id ? '' : id)}>
          <strong>{name}</strong>
          <div>{group.filter(day => day.session).length} sessions <span className="muted">· {group.filter(day => day.replay).length} with ticks</span></div>
        </button>
      })}
    </div>
    <section className="browser">
      <div className="flex items-center gap-4 p-4">
        <strong>Open a day</strong>
        <button aria-pressed={!filter} onClick={() => setFilter('')}>All datasets</button>
        <input type="search" className="ml-auto" placeholder="YYYY-MM-DD" aria-label="Search by date" value={search} onChange={e => setSearch(e.target.value)} />
      </div>
      <div className="overflow-y-auto">
        <div className="day columns muted"><span>Trading day</span><span>Session coverage · UTC</span><span>Session</span><span>Converted cache</span><span>Depth / ticks</span></div>
        {rows.map(d => <button key={d.id} className="day" onClick={() => open(d)} disabled={busy}>
          <strong>{d.date}</strong>
          <span className="font-mono text-[12px]">{d.begin ? `${d.begin} → ${d.end}` : 'Not recorded'}
            {d.warning && <div className="gold">{d.warning}</div>}
          </span>
          <span className={d.session ? 'bid' : 'gold'}>{d.session ? 'Ready' : 'Missing'}</span>
          <span className={d.converted ? '' : 'muted'}>{d.converted ? 'Present' : 'Missing'}</span>
          <span className={d.replay ? 'bid' : 'muted'}>{d.replay ? 'Available' : 'Unavailable'}</span>
          {d.id === current ? <span className="tag">Loaded</span> : d.replay && <span>Open ›</span>}
        </button>)}
        {!rows.length && <p className="p-6 muted">No matching days</p>}
      </div>
    </section>
  </>
}

function App() {
  const [workspace, setWorkspace] = useState(false)
  const [message, setMessage] = useState('')
  const [requested, setRequested] = useState('')
  const drawer = useRef<HTMLDialogElement>(null)
  const health = useQuery({ queryKey: ['status'], queryFn: () => window.replay.status(), retry: false,
    refetchInterval: query => requested || query.state.data?.loading ? 300 : workspace ? false : 5000 })
  const status = health.data
  const inventory = useQuery({ queryKey: ['inventory'], queryFn: () => window.replay.inventory(), enabled: !!status, retry: false })
  const days = inventory.data?.days ?? []
  const current = days.find(day => day.id === status?.current)
  const prototype = days.find(day => day.id === 'bear:2025-03-11')
  const busy = !!requested || !!status?.loading
  useEffect(() => {
    if (!requested || requested === 'starting' || !status || status.loading || health.error) return
    setRequested('')
    if (status.current === requested) {
      usePlayback.setState({ error: undefined, reveal: false })
      setWorkspace(true)
    } else setMessage(status.error || 'Load cancelled')
  }, [requested, status, health.error])

  async function open(day: Day) {
    drawer.current?.close()
    setMessage('')
    if (day.id === current?.id) return setWorkspace(true)
    setWorkspace(false)
    if (!day.replay || !inventory.data?.model) {
      setMessage(`${day.date} · ${!day.replay ? 'Depth and tick replay unavailable' : 'Frozen model unavailable'}`)
      return
    }
    try {
      setRequested('starting')
      await pending
      await window.replay.load(day.id)
      await health.refetch()
      setRequested(day.id)
    } catch (error) {
      setRequested('')
      setMessage(String(error))
    }
  }

  const browser = <Browser days={days} current={status?.current} open={open} busy={busy} />
  if (workspace && current) return <>
    <Workspace day={current} home={() => { control('play', false); setWorkspace(false) }}
      browse={() => { control('play', false); drawer.current?.showModal() }} />
    <dialog ref={drawer}>
      <button className="self-end" onClick={() => drawer.current?.close()}>Close</button>
      {browser}
    </dialog>
  </>
  return <div className="home">
    <header className="flex items-center gap-4">
      <h1>ES Replay</h1>{status && <span className="muted">v{status.version}</span>}
      <span className="ml-auto">Sidecar <b className={health.error ? 'ask' : 'bid'}>{health.error ? 'Offline' : status ? 'Online' : 'Starting'}</b></span>
      <span>Frozen model <code className="tag">{inventory.data?.model ? `Verified · ${inventory.data.model}` : inventory.isError || inventory.data ? 'Unavailable' : 'Checking'}</code></span>
    </header>
    <div className="flex items-center gap-4">
      <button disabled={!prototype || busy} onClick={() => prototype && open(prototype)}>Open prototype · 2025-03-11</button>
      {current && <button disabled={busy} onClick={() => open(current)}>Return to {current.date}</button>}
      {busy && <><span role="status" className="bid">{status?.loading?.split(':')[1]} · {status?.progress ?? 'Opening'}</span>
        <button disabled={!status?.loading || status.progress === 'Cancelling'} onClick={() => window.replay.cancel().catch(error => setMessage(String(error)))}>Cancel</button></>}
      <span className="gold" role="alert">{health.error?.message || inventory.error?.message || message}</span>
    </div>
    {inventory.data ? browser : <span className="muted">Reading coverage…</span>}
  </div>
}

createRoot(document.getElementById('root')!).render(<QueryClientProvider client={new QueryClient()}><App /></QueryClientProvider>)
