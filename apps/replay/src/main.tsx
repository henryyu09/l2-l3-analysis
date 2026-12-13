import { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { create } from 'zustand'
import { plots, pick, scrubPreviewMs, type Frame, type Links, type Target } from './plots'
import { Inspector, Tape } from './Details'
import { Transport, type Action } from './Transport'
import type { Bookmark } from './navigation'
import { frameBuffer } from './frameBuffer'
import './style.css'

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
      control(action: Action | 'select', value?: number | boolean | 'max' | Target): Promise<void>
      subscribe(listener: (json: string) => void): () => void
    }
  }
}

const usePlayback = create<{
  frame?: Frame; error?: string; bookmarks: Bookmark[]
}>(() => ({ bookmarks: [] }))

function Controls() {
  const { frame, bookmarks } = usePlayback()
  return frame && <Transport frame={frame} control={control} bookmarks={bookmarks}
    save={bookmarks => usePlayback.setState({ bookmarks })} />
}
let pending = Promise.resolve()
function control(action: Action | 'select', value?: number | boolean | 'max' | Target) {
  pending = pending.then(() => window.replay.control(action, value)).catch(error => {
    usePlayback.setState({ error: String(error) })
  })
}

function Workspace({ day, home, browse }: { day: Day; home(): void; browse(): void }) {
  const { frame, error } = usePlayback()
  const { reveal, regime } = frame ?? {}
  const [inspect, setInspect] = useState(true)
  const [links, setLinks] = useState<Links>({ wick: true, ladder: true, tape: true, queue: true, probabilities: true })
  const linksRef = useRef(links)
  const link = (panel: keyof Links) => <button className="link" aria-label={`Link ${panel}`} aria-pressed={links[panel]}
    onClick={() => setLinks({ ...links, [panel]: !links[panel] })}>Link</button>
  function click(e: React.MouseEvent<HTMLCanvasElement>) {
    if (!frame || !links[e.currentTarget.id === 'probabilities' ? 'probabilities' : 'queue']) return
    const target = pick(frame, e.currentTarget, e.nativeEvent.offsetX, e.nativeEvent.offsetY)
    if (target) control('select', target)
  }
  function seek(second: number) {
    const frame = usePlayback.getState().frame
    if (frame) control('seek', second - scrubPreviewMs(frame.ms, frame.time, 0)/1000)
  }
  useEffect(() => {
    linksRef.current = links
    window.dispatchEvent(new Event('resize'))
  }, [links, inspect])
  useEffect(() => {
    const view = plots(second => { if (linksRef.current.wick) seek(second) })
    const select = frameBuffer()
    let latest: Frame | undefined, requested = 0
    function draw() {
      requested = 0
      if (!latest) return
      usePlayback.setState({ frame: latest })
      view.draw(latest, linksRef.current)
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
  return <main className={inspect ? 'expanded' : ''}>
    <header className="flex items-center gap-4">
      <button onClick={home}>Home</button><button onClick={browse}>Open a day</button>
      <h1>{day.symbol}</h1><span className="muted">{day.date}</span><span className="tag">REPLAY</span>
      {error && <span className="ask">{error}</span>}
      <label className="ml-auto flex gap-2 items-center cursor-pointer">
        <input type="checkbox" checked={reveal} onChange={e => control('reveal', e.target.checked)} />
        <span className={reveal ? 'gold' : ''}>Reveal all outcomes</span>
      </label>
      <button aria-pressed={inspect} onClick={() => setInspect(!inspect)}>Inspector</button>
    </header>
    <section><h2>Trades <small>1s OHLC</small>{link('wick')}</h2><div id="candles" className="flex-1 min-h-0" /></section>
    <section className="row-span-2"><h2>Depth <small>Price / Qty / Orders</small>{link('ladder')}</h2><canvas id="depth" /></section>
    {frame ? <Tape frame={frame} links={links} link={link('tape')} select={t => control('select', t)} seek={seek}/> : <section className="row-span-2"/>}
    <section><h2 className="legend">Probability
      <span className="bid">Bid fill</span><span className="ask">Ask fill</span><span className="gold">Toxic fill</span>
      <span className="tag uppercase">{!regime ? 'RV unavailable' : regime === 'unassigned' ? 'Pooled' : `${regime} RV`}</span>{link('probabilities')}</h2><canvas id="probabilities" onClick={click}/></section>
    <section className="col-span-3">
      <div className="grid grid-cols-2 divide-x divide-slate-700">
        {['BID', 'ASK'].map(s => <h2 key={s} className="queue-head"><span className={s.toLowerCase()}>{s} <span className="queue-title">spawns</span> {s === 'BID' && link('queue')}</span>
          <small>Price</small><small>Ahead</small><small>Queue · 1s</small><small>Outcome</small></h2>)}
      </div>
      <div className="orders"><canvas id="BID" onClick={click}/><canvas id="ASK" onClick={click}/></div>
    </section>
    {inspect && (frame ? <Inspector frame={frame}/> : <section className="inspector"/>)}
    <Controls />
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
      usePlayback.setState({ error: undefined, frame: undefined, bookmarks: [] })
      setWorkspace(true)
    } else setMessage(status.error || 'Load cancelled')
  }, [requested, status, health.error])

  async function open(day: Day) {
    drawer.current?.close()
    setMessage('')
    if (day.id === current?.id) return setWorkspace(true)
    setWorkspace(false)
    if (!day.replay || !inventory.data?.model) {
      setMessage(`${day.date} · ${!day.replay ? 'Depth, tick replay and Inspector unavailable' : 'Frozen model unavailable'}`)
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
