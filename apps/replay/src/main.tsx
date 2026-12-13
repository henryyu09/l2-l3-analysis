import { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { create } from 'zustand'
import { plots, pick, scrubPreviewMs, type Frame, type Links, type Target } from './plots'
import { Inspector, Tape } from './Details'
import { Transport, type Action } from './Transport'
import { controlQueue, cursor, defaults, favorite, inStream, opened, saveDue, waitForPause, workspaceStore, type Library, type View } from './workspace'
import { frameBuffer } from './frameBuffer'
import { PROFILE_ROWS_MAX, PROFILE_ROWS_MIN, PROFILE_WIDTH_MAX, PROFILE_WIDTH_MIN, clampProfileRows, clampProfileWidth, depths, intervals, loadDisplay, presets, probabilities, queues, type Display } from './display'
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
      load(request: { day: string; cursor?: ReturnType<typeof cursor> }): Promise<void>
      cancel(): Promise<void>
      control(action: Action | 'select' | 'display', value?: number | boolean | 'max' | Target | [number, number, boolean, boolean, number]): Promise<number>
      subscribe(listener: (json: string) => void): () => void
    }
  }
}

const store = workspaceStore()
const useLibrary = create<Library>(() => store.library())
useLibrary.subscribe(library => store.organize(library))
const usePlayback = create<View & { frame?: Frame; error?: string }>(() => defaults)
let lastSave = 0
function save() {
  const { frame, ...view } = usePlayback.getState()
  if (!frame) return
  store.save(`${frame.day.dataset}:${frame.day.date}`, { ...view, cursor: cursor(frame) })
  lastSave = performance.now()
}
usePlayback.subscribe((next, prev) => {
  if (next.frame && (next.bookmarks !== prev.bookmarks || next.links !== prev.links || next.inspect !== prev.inspect ||
      next.tab !== prev.tab || saveDue(next.frame, prev.frame, performance.now() - lastSave))) save()
})
window.addEventListener('beforeunload', save)

function Controls() {
  const { frame, bookmarks } = usePlayback()
  return frame && <Transport frame={frame} control={control} bookmarks={bookmarks}
    save={bookmarks => usePlayback.setState({ bookmarks })} />
}
const controls = controlQueue(window.replay.control, error => usePlayback.setState({ error }))
const { control } = controls

function Workspace({ day, home, browse }: { day: Day; home(): void; browse(): void }) {
  const { frame, error, links, inspect, tab } = usePlayback()
  const { reveal, regime } = frame ?? {}
  const [leaving, setLeaving] = useState(false)
  async function pauseThen(next: () => void) {
    setLeaving(true)
    try {
      await waitForPause(control('play', false), usePlayback)
      next()
    } catch (error) {
      usePlayback.setState({ error: String(error) })
    } finally {
      setLeaving(false)
    }
  }
  const linksRef = useRef(links)
  const key = `replay:display:v1:${day.id}`
  const [display, setDisplay] = useState(() => loadDisplay(key))
  const displayRef = useRef(display)
  const sides = display.queue === 'Both' ? ['BID', 'ASK'] : [display.queue.toUpperCase()]
  function update(change: Partial<Display>) {
    const next = { ...display, ...change }
    setDisplay(next)
    try { localStorage.setItem(key, JSON.stringify(next)) } catch { /* Session only. */ }
  }
  function menu(label: string, field: 'interval' | 'depth' | 'queue' | 'probability', options: readonly string[]) {
    return <select aria-label={label} value={display[field]} onChange={e => update({ [field]: e.target.value })}>
      {options.map(name => <option key={name}>{name}</option>)}
    </select>
  }
  useEffect(() => {
    control('display', [intervals[display.interval], depths[display.depth], display.markers, display.volumeProfile, display.profileRows])
  }, [display.interval, display.depth, display.markers, display.volumeProfile, display.profileRows])
  const link = (panel: keyof Links) => <button className="link" aria-label={`Link ${panel}`} aria-pressed={links[panel]}
    onClick={() => usePlayback.setState({ links: { ...links, [panel]: !links[panel] } })}>Link</button>
  function click(e: React.MouseEvent<HTMLCanvasElement>) {
    if (!frame || !links[e.currentTarget.id === 'probabilities' ? 'probabilities' : 'queue']) return
    const target = pick(frame, e.currentTarget, e.nativeEvent.offsetX, e.nativeEvent.offsetY)
    if (target) control('select', target)
  }
  function seek(second: number) {
    const frame = usePlayback.getState().frame
    if (frame) control('seek', (Math.round(second*1000) - scrubPreviewMs(frame.ms, frame.time, 0))/1000)
  }
  useEffect(() => {
    displayRef.current = display
    linksRef.current = links
    window.dispatchEvent(new Event('resize'))
  }, [links, inspect, display])
  useEffect(() => {
    const view = plots(second => { if (linksRef.current.wick) seek(second) })
    const select = frameBuffer()
    let latest: Frame | undefined, requested = 0
    function draw() {
      requested = 0
      if (!latest) return
      const { frame, bookmarks } = usePlayback.getState()
      usePlayback.setState(frame ? { frame: latest } : { frame: latest, bookmarks: inStream(bookmarks, latest.stream) })
      view.draw(latest, linksRef.current, displayRef.current)
    }
    const schedule = () => { requested ||= requestAnimationFrame(draw) }
    const off = window.replay.subscribe(json => {
      latest = select(JSON.parse(json))
      schedule()
    })
    const ladder = document.getElementById('depth')!.parentElement!
    ladder.addEventListener('scroll', schedule)
    window.addEventListener('resize', schedule)
    return () => {
      ladder.removeEventListener('scroll', schedule)
      off(); cancelAnimationFrame(requested); window.removeEventListener('resize', schedule); view.remove()
    }
  }, [])
  return <main className={inspect ? 'expanded' : ''}>
    <header className="flex items-center gap-4">
      <button disabled={leaving} onClick={() => pauseThen(home)}>Home</button>
      <button disabled={leaving} onClick={() => pauseThen(browse)}>Open a day</button>
      <h1>{day.symbol}</h1><span className="muted">{day.date}</span><span className="tag">REPLAY</span>
      <select aria-label="Display preset" value="" onChange={e => update(presets[e.target.value])}>
        <option value="" disabled>Presets</option>
        {Object.keys(presets).map(name => <option key={name}>{name}</option>)}
      </select>
      {error && <span className="ask">{error}</span>}
      <label className="ml-auto flex gap-2 items-center cursor-pointer">
        <input type="checkbox" checked={!!reveal} onChange={e => control('reveal', e.target.checked)} />
        <span className={reveal ? 'gold' : ''}>Reveal all outcomes</span>
      </label>
      <button aria-pressed={inspect} onClick={() => usePlayback.setState({ inspect: !inspect })}>Inspector</button>
    </header>
    <section><h2 className="wick-head">Trades {menu('Wick interval', 'interval', Object.keys(intervals))}
      <label><input type="checkbox" checked={display.markers} onChange={() => update({ markers: !display.markers })}/> Outcome Markers</label>
      <label><input type="checkbox" aria-label="Volume bars" checked={display.volumeBars} onChange={() => update({ volumeBars: !display.volumeBars })}/> Volume bars</label>
      <label><input type="checkbox" aria-label="Volume profile" checked={display.volumeProfile} onChange={() => update({ volumeProfile: !display.volumeProfile })}/> Volume profile</label>
      <label><input type="checkbox" aria-label="Value area" disabled={!display.volumeProfile} checked={display.valueArea} onChange={() => update({ valueArea: !display.valueArea })}/> Value area</label>
      <label className={display.volumeProfile ? '' : 'opacity-50'}>Profile rows <input type="range" className="w-20" aria-label="Profile rows" min={PROFILE_ROWS_MIN} max={PROFILE_ROWS_MAX} step={1} disabled={!display.volumeProfile} value={display.profileRows} onChange={e => update({ profileRows: clampProfileRows(Number(e.target.value)) })}/> <span>{display.profileRows} rows</span></label>
      <label className={display.volumeProfile ? '' : 'opacity-50'}>Profile width <input type="range" className="w-20" aria-label="Profile width" min={PROFILE_WIDTH_MIN} max={PROFILE_WIDTH_MAX} step={1} disabled={!display.volumeProfile} value={display.profileWidth} onChange={e => update({ profileWidth: clampProfileWidth(Number(e.target.value)) })}/> <span>{display.profileWidth}%</span></label>
      {link('wick')}</h2><canvas id="markers" hidden={!display.markers}/>
      <div className="wick-wrap"><div id="candles"/><canvas id="volumeBars" className="wick-overlay"/><canvas id="volumeProfile" className="wick-overlay"/></div></section>
    <section className="row-span-2"><h2 title="Price / Qty / Orders">Depth {menu('Ladder depth', 'depth', Object.keys(depths))}{link('ladder')}</h2>
      <div className="ladder"><canvas id="depth"/><div/></div></section>
    {frame ? <Tape frame={frame} links={links} link={link('tape')} select={t => control('select', t)} seek={seek} display={display} update={update}/> : <section className="row-span-2"/>}
    <section><h2 className="legend">
      {menu('Probability mode', 'probability', probabilities)}
      <span className="bid">Bid fill</span><span className="ask">Ask fill</span><span className="gold">Toxic</span>
      <span className="tag uppercase">{!regime ? 'RV unavailable' : regime === 'unassigned' ? 'Pooled' : `${regime} RV`}</span>{link('probabilities')}</h2>
      {display.probability === 'Both' && <small className="styles"><i/> Calibrated (values) <i/> Raw</small>}
      <canvas id="probabilities" onClick={click}/></section>
    <section className={'col-span-3 ' + (sides.length === 1 ? 'single' : '')}>
      <div className="grid grid-cols-2 divide-x divide-slate-700">
        {sides.map((s, i) => <h2 key={s} className="queue-head"><span className={s.toLowerCase()}>
          {s} <span className="queue-title">spawns</span> {i === 0 && link('queue')}</span>
          <small>Price</small><small>Ahead</small>
          <small>{i === 0 ? <>Queue {menu('Queue side', 'queue', queues)}</> : 'Queue · 1s'}</small><small>Outcome</small></h2>)}
      </div>
      <div className="orders">{sides.map(s => <canvas key={s} id={s} onClick={click}/>)}</div>
    </section>
    {inspect && (frame ? <Inspector frame={frame} probability={display.probability} tab={tab} setTab={tab => usePlayback.setState({ tab })}/> : <section className="inspector"/>)}
    <Controls />
  </main>
}

const datasets = { bear: 'ESH25', esu24: 'ESU24', dataset9: 'June 2026 · dataset9' }

function Star({ id }: { id: string }) {
  const active = useLibrary(state => state.favorites.includes(id))
  return <button className="star" aria-label={`Favorite ${id}`} aria-pressed={active}
    onClick={() => useLibrary.setState(state => favorite(state, id))}>{active ? '★' : '☆'}</button>
}

function History({ days, open, busy }: { days: Day[]; open(day: Day): void; busy: boolean }) {
  const { recent, favorites } = useLibrary()
  const last = recent[0]
  const saved = last && store.load(last)?.cursor
  function card(id: string, resume = false) {
    const day = days.find(d => d.id === id)
    const [dataset, date] = id.split(':')
    const label = `${datasets[dataset as keyof typeof datasets] ?? dataset} · ${date}`
    return <div className="saved" key={id}>
      {day?.replay ? <>
        <button disabled={busy} className={resume ? 'primary' : ''} onClick={() => open(day)}>{resume ? 'Continue' : label}</button>
        {resume && <strong>{label}</strong>}
        {resume && saved && <span className="muted">{new Date(Number(saved.ns.slice(0,-6))).toISOString().slice(11,23)}{saved.ns.slice(-6)} UTC · {saved.speed === 'max' ? 'Max' : `${saved.speed}×`}</span>}
      </> : <>
        <span className="gold">{label} · Unavailable</span>
        {recent.includes(id) && <button onClick={() => useLibrary.setState({ recent: recent.filter(item => item !== id) })}>Dismiss</button>}
      </>}
      <Star id={id}/>
    </div>
  }
  return <>
    {last && card(last, true)}
    {favorites.length > 0 && <div className="history"><strong>Favorites</strong>{favorites.map(id => card(id))}</div>}
    {recent.length > 0 && <div className="history"><strong>Recents</strong>{recent.map(id => card(id))}</div>}
  </>
}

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
        {rows.map(d => <div className="day-row" key={d.id}><button className="day" onClick={() => open(d)} disabled={busy}>
          <strong>{d.date}</strong>
          <span className="font-mono text-[12px]">{d.begin ? `${d.begin} → ${d.end}` : 'Not recorded'}
            {d.warning && <div className="gold">{d.warning}</div>}
          </span>
          <span className={d.session ? 'bid' : 'gold'}>{d.session ? 'Ready' : 'Missing'}</span>
          <span className={d.converted ? '' : 'muted'}>{d.converted ? 'Present' : 'Missing'}</span>
          <span className={d.replay ? 'bid' : 'muted'}>{d.replay ? 'Available' : 'Unavailable'}</span>
          {d.id === current ? <span className="tag">Loaded</span> : d.replay && <span>Open ›</span>}
        </button><Star id={d.id}/></div>)}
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
    if (status.current === requested && !status.error) {
      const { links, inspect, tab, bookmarks } = store.load(requested) ?? defaults
      usePlayback.setState({ error: undefined, frame: undefined, links, inspect, tab, bookmarks })
      useLibrary.setState(state => opened(state, requested))
      setWorkspace(true)
    } else setMessage(status.error || 'Load cancelled')
  }, [requested, status, health.error])

  async function open(day: Day) {
    drawer.current?.close()
    setMessage('')
    if (workspace && day.id === current?.id) return
    if (workspace) save()
    setWorkspace(false)
    if (!day.replay || !inventory.data?.model) {
      setMessage(`${day.date} · ${!day.replay ? 'Depth, tick replay and Inspector unavailable' : 'Frozen model unavailable'}`)
      return
    }
    try {
      setRequested('starting')
      await controls.pending
      await window.replay.load({ day: day.id, cursor: store.load(day.id)?.cursor })
      await health.refetch()
      setRequested(day.id)
    } catch (error) {
      setRequested('')
      setMessage(String(error))
    }
  }

  const browser = <Browser days={days} current={status?.current} open={open} busy={busy} />
  if (workspace && current) return <>
    <Workspace day={current} home={() => { save(); setWorkspace(false) }} browse={() => drawer.current?.showModal()} />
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
      {current && <button disabled={busy} onClick={() => setWorkspace(true)}>Return to {current.date}</button>}
      {busy && <><span role="status" className="bid">{status?.loading?.split(':')[1]} · {status?.progress ?? 'Opening'}</span>
        <button disabled={!status?.loading || status.progress === 'Cancelling'} onClick={() => window.replay.cancel().catch(error => setMessage(String(error)))}>Cancel</button></>}
      <span className="gold" role="alert">{health.error?.message || inventory.error?.message || message}</span>
    </div>
    {inventory.data && <History days={days} open={open} busy={busy}/>}
    {inventory.data ? browser : <span className="muted">Reading coverage…</span>}
  </div>
}

createRoot(document.getElementById('root')!).render(<QueryClientProvider client={new QueryClient()}><App /></QueryClientProvider>)
