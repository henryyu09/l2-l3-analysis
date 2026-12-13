import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider, useQuery, useQueryClient } from '@tanstack/react-query'
import { create } from 'zustand'
import { plots, pick, scrubPreviewMs, type Frame, type Links, type Target } from './plots'
import { check, noLoop, type Loop } from './loop'
import { Indicators, volatilityWindows } from './indicators'
import { LargeTrades, markerAvailability, markerRows, markerStripHeight } from './markers'
import { Inspector, Tape } from './Details'
import { Transport, type Action, type DayCommand } from './Transport'
import { controlQueue, datasets, defaults, favorite, inStream, opened, saveDue, waitForPause, workspaceStore, type Cursor, type Library, type View } from './workspace'
import { formatBytes, type CacheAction, type CacheReport, type CoverageReport } from './cache'
import { CacheManager } from './CacheManager'
import { useImportWizard } from './ImportWizard'
import { failure, failures, type Pick, type Plan, type Report } from './import'
import { frameBuffer } from './frameBuffer'
import { exportCsv, exportJson, exportName, screenshotName, selected, type DayStamp, type ExportFormat, type SliceRequest } from './export'
import { copyLink } from './link'
import { failed, idle, retryOnce, type Operation, type Retry } from './retry'
import { SessionReport } from './Report'
import { HelpDialog, StatusBar, type Job } from './Status'
import { PROFILE_ROWS_MAX, PROFILE_ROWS_MIN, PROFILE_WIDTH_MAX, PROFILE_WIDTH_MIN, clampProfileRows, clampProfileWidth, depths, intervals, loadDisplay, presets, probabilities, queues, type Display } from './display'
import { overlayDays, overlayPick, type OverlaySeries } from './overlay'
import './style.css'

type Day = {
  id: string; dataset: string; date: string; symbol: string | null
  begin: string | null; end: string | null; warning: string | null
  session: boolean; converted: boolean; replay: boolean
}
type Status = {
  version: string; current: string | null; loading: string | null; job: string | null
  progress: string | null; error: string | null
}
declare global {
  interface Window {
    replay: {
      status(): Promise<Status>
      inventory(): Promise<{ model: string | null; days: Day[] }>
      load(request: { day: string; cursor?: Cursor }): Promise<void>
      cancel(): Promise<void>
      control(action: Action | 'select' | 'display', value?: number | boolean | 'max' | Target | null
        | DayCommand | [number, number, boolean, boolean, number]): Promise<number>
      prints(): Promise<{ day: string | null; open: number; data: ArrayBuffer | Uint8Array }>
      overlay(day: string): Promise<OverlaySeries>
      subscribe(listener: (json: string) => void): () => void
      screenshot(name: string): Promise<boolean>
      save(name: string, content: string): Promise<void>
      slice(day: DayStamp, format: ExportFormat, request: SliceRequest): Promise<void>
      cache(): Promise<CacheReport>
      gaps(): Promise<CoverageReport>
      cacheJob(action: CacheAction, day: string): Promise<void>
      pickBundle(): Promise<Plan | null>
      importDays(days: Pick[]): Promise<void>
      importReport(): Promise<Report>
      copy?(text: string): Promise<boolean>
    }
  }
}

// One day of prints as interleaved int32 quads. Electron may hand the buffer
// over as an unaligned view, so copy only that case.
const printQuads = (data: ArrayBuffer | Uint8Array) => data instanceof ArrayBuffer ? new Int32Array(data)
  : new Int32Array(data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength))

const store = workspaceStore()
const useLibrary = create<Library>(() => store.library())
useLibrary.subscribe(library => store.organize(library))
const usePlayback = create<View & { frame?: Frame; error?: string; retry: Retry }>(() => ({ ...defaults, retry: idle }))
let lastSave = 0
function save() {
  const { frame, ...view } = usePlayback.getState()
  if (!frame) return
  const id = `${frame.day.dataset}:${frame.day.date}`
  store.saveFrame(id, view, frame)
  lastSave = performance.now()
}
usePlayback.subscribe((next, prev) => {
  if (next.frame && (next.bookmarks !== prev.bookmarks || next.links !== prev.links || next.inspect !== prev.inspect ||
      next.tab !== prev.tab || saveDue(next.frame, prev.frame, performance.now() - lastSave))) save()
})
window.addEventListener('beforeunload', save)

const controls = controlQueue(window.replay.control, error => usePlayback.setState({ error }))
const { control } = controls

function Workspace({ day, days, model, sidecar, job, run, retryNow, home, browse, wizard }: {
  wizard: React.ReactNode
  day: Day; days: Day[]; model: string | null; sidecar: string; job?: Job
  run(operation: Operation): Promise<boolean>; retryNow(): Promise<boolean>; home(): void; browse(): void
}) {
  const { frame, error, links, inspect, tab, retry, bookmarks } = usePlayback()
  const { reveal, regime } = frame ?? {}
  const [leaving, setLeaving] = useState(false)
  const [report, setReport] = useState(false)
  // The loop range is transient: it belongs to this mounted day, so a day change
  // clears it and nothing about it reaches the saved workspace.
  const [loop, setLoop] = useState<Loop>(noLoop)
  const bounds = frame && (frame.sessionOnly ? frame.coverage : frame.stream)
  const checked = bounds && check(loop, [Math.round(bounds[0]*1e9), Math.round(bounds[1]*1e9)])
  const range = checked?.range
  // One rail state keeps the report and the Inspector exclusive, so a click on
  // either header button switches the panel instead of changing a hidden
  // preference, and one redraw follows every visibility change.
  const rail = report ? 'report' : inspect ? 'inspector' : null
  const help = useRef<HTMLDialogElement>(null)
  const openHelp = useCallback(() => help.current?.showModal(), [])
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
  const rangeRef = useRef(range)
  const key = `replay:display:v1:${day.id}`
  const [display, setDisplay] = useState(() => loadDisplay(key))
  const displayRef = useRef(display)
  // Only an earlier prepared day of this dataset can be overlaid, and the saved
  // choice stands only while the picker still offers it.
  const earlier = overlayDays(days, day)
  const picked = overlayPick(earlier, display.overlay)
  const pickedRef = useRef({ id: picked, generation: 0 })
  useLayoutEffect(() => {
    pickedRef.current = { id: picked, generation: pickedRef.current.generation + 1 }
  }, [picked])
  const sides = display.queue === 'Both' ? ['BID', 'ASK'] : [display.queue.toUpperCase()]
  const available = markerAvailability(frame)
  const kinds = markerRows(display, available)
  function update(change: Partial<Display>) {
    const next = { ...display, ...change }
    setDisplay(next)
    try { localStorage.setItem(key, JSON.stringify(next)) } catch { /* Session only. */ }
  }
  function menu(label: string, field: 'interval' | 'depth' | 'queue' | 'probability' | 'volatilityWindow', options: readonly string[], disabled = false) {
    return <select aria-label={label} value={display[field]} disabled={disabled} onChange={e => update({ [field]: e.target.value })}>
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
    rangeRef.current = range
    window.dispatchEvent(new Event('resize'))
  }, [links, rail, display, picked, range?.begin, range?.end])
  // A job owns the sidecar for its duration, so a loop that is playing stops
  // instead of piling seeks onto the load, cancel or retry path of that job.
  useEffect(() => {
    if (job) setLoop(current => current.active ? { ...current, active: false } : current)
  }, [job])
  useEffect(() => {
    const view = plots(second => { if (linksRef.current.wick) seek(second) },
      // A marker names an exact instant in nanoseconds from the session open and
      // its class, so the sidecar keeps the row that the marker stands for.
      (at, kind, print) => { if (linksRef.current.wick) control('select', { at, kind, print }) })
    const select = frameBuffer()
    let latest: Frame | undefined, requested = 0, live = true
    let indicators: Indicators | undefined, sizes: LargeTrades | undefined
    // The day's prints arrive once, and only when an indicator toggle asks for
    // them, so a default workspace never pays for the overlays.
    let asking = false, failed = ''
    // The overlay series arrives once per selected day, so a seek, a repaint or
    // a display change never asks the sidecar for it again. A new choice clears
    // the last choice's error and asks afresh, and a reply or a failure that
    // belongs to a choice the user has left never reaches the screen.
    let overlay: OverlaySeries | undefined, asked = -1
    const unavailable = 'Overlay day unavailable.'
    function syncOverlay() {
      const { id, generation } = pickedRef.current
      if (generation === asked) return
      asked = generation
      overlay = undefined
      if (usePlayback.getState().error === unavailable) usePlayback.setState({ error: undefined })
      if (!id) return
      void window.replay.overlay(id).then(reply => {
        if (!live || pickedRef.current.generation !== generation || reply.day !== id) return
        overlay = reply
        schedule()
      }).catch(() => {
        // A refused or unreadable day reports once for the choice that asked for
        // it, and reselecting that day asks again.
        if (!live || pickedRef.current.generation !== generation) return
        usePlayback.setState({ error: unavailable })
      })
    }
    function load(toggles: string) {
      asking = true
      void window.replay.prints().then(reply => {
        asking = false
        if (!live) return
        // A reply for another day belongs to a load that replaced this one.
        if (!reply || reply.day !== day.id) return
        const archive = printQuads(reply.data)
        indicators = new Indicators(archive, reply.open)
        sizes = new LargeTrades(archive)
        schedule()
      }).catch(() => {
        if (!live) return
        asking = false
        // Keep the toggles that failed, so any later change asks again and a
        // failed request never needs a reload of the day.
        failed = toggles
        usePlayback.setState({ error: 'Prints unavailable. Change an overlay to retry.' })
      })
    }
    function draw() {
      requested = 0
      if (!latest) return
      const { frame, bookmarks } = usePlayback.getState()
      usePlayback.setState(frame ? { frame: latest } : { frame: latest, bookmarks: inStream(bookmarks, latest.stream) })
      const display = displayRef.current
      const toggles = `${display.vwap}:${display.volatility}:${display.largeTrades}`
      if (failed && failed !== toggles) {
        failed = ''
        usePlayback.setState({ error: undefined })
      }
      if (!indicators && !asking && !failed && (display.vwap || display.volatility || display.largeTrades)) load(toggles)
      syncOverlay()
      view.draw(latest, linksRef.current, display, indicators, sizes, overlay, rangeRef.current)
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
      live = false
      ladder.removeEventListener('scroll', schedule)
      off(); cancelAnimationFrame(requested); window.removeEventListener('resize', schedule); view.remove()
    }
  }, [])
  return <main className={rail ? 'expanded' : ''}>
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
      <button aria-pressed={rail === 'inspector'} onClick={() => {
        setReport(false)
        usePlayback.setState({ inspect: rail !== 'inspector' })
      }}>Inspector</button>
      <button aria-pressed={rail === 'report'} onClick={() => setReport(rail !== 'report')}>Session report</button>
      <CacheManager run={run} retry={retry} retryNow={retryNow} job={job}/>
      {wizard}
    </header>
    <section><h2 className="wick-head">Trades {menu('Wick interval', 'interval', Object.keys(intervals))}
      <label><input type="checkbox" checked={display.markers} onChange={() => update({ markers: !display.markers })}/> Outcome Markers</label>
      {available.large && <label><input type="checkbox" aria-label="Large trade markers" checked={display.largeTrades} onChange={() => update({ largeTrades: !display.largeTrades })}/> Large trades</label>}
      {available.auctions && <label><input type="checkbox" aria-label="Auction markers" checked={display.auctions} onChange={() => update({ auctions: !display.auctions })}/> Auctions</label>}
      {available.regime && <label><input type="checkbox" aria-label="Regime change markers" checked={display.regimeChanges} onChange={() => update({ regimeChanges: !display.regimeChanges })}/> Regime changes</label>}
      <label><input type="checkbox" aria-label="Volume bars" checked={display.volumeBars} onChange={() => update({ volumeBars: !display.volumeBars })}/> Volume bars</label>
      <label><input type="checkbox" aria-label="Volume profile" checked={display.volumeProfile} onChange={() => update({ volumeProfile: !display.volumeProfile })}/> Volume profile</label>
      <label><input type="checkbox" aria-label="Value area" disabled={!display.volumeProfile} checked={display.valueArea} onChange={() => update({ valueArea: !display.valueArea })}/> Value area</label>
      <label className={display.volumeProfile ? '' : 'opacity-50'}>Profile rows <input type="range" className="w-20" aria-label="Profile rows" min={PROFILE_ROWS_MIN} max={PROFILE_ROWS_MAX} step={1} disabled={!display.volumeProfile} value={display.profileRows} onChange={e => update({ profileRows: clampProfileRows(Number(e.target.value)) })}/> <span>{display.profileRows} rows</span></label>
      <label className={display.volumeProfile ? '' : 'opacity-50'}>Profile width <input type="range" className="w-20" aria-label="Profile width" min={PROFILE_WIDTH_MIN} max={PROFILE_WIDTH_MAX} step={1} disabled={!display.volumeProfile} value={display.profileWidth} onChange={e => update({ profileWidth: clampProfileWidth(Number(e.target.value)) })}/> <span>{display.profileWidth}%</span></label>
      <label><input type="checkbox" aria-label="Session bands" checked={display.sessionBands} onChange={() => update({ sessionBands: !display.sessionBands })}/> Session bands</label>
      <label><input type="checkbox" aria-label="Regime bands" checked={display.regimeBands} onChange={() => update({ regimeBands: !display.regimeBands })}/> Regime bands</label>
      {frame?.carry
        ? <label><input type="checkbox" aria-label="Prior session levels" checked={display.priorLevels} onChange={() => update({ priorLevels: !display.priorLevels })}/> Prior session levels</label>
        : frame && <span className="muted">No prior session</span>}
      {earlier.length
        ? <label>Overlay day <select aria-label="Overlay day" value={picked} onChange={e => update({ overlay: e.target.value })}>
            <option value="">None</option>
            {earlier.map(item => <option key={item.id} value={item.id}>{item.date}</option>)}
          </select></label>
        : frame && <span className="muted">No earlier day to overlay</span>}
      <label><input type="checkbox" aria-label="VWAP" checked={display.vwap} onChange={() => update({ vwap: !display.vwap })}/> VWAP</label>
      <label><input type="checkbox" aria-label="Realized volatility" checked={display.volatility} onChange={() => update({ volatility: !display.volatility })}/> Realized volatility</label>
      <label className={display.volatility ? '' : 'opacity-50'}>Window {menu('Volatility window', 'volatilityWindow', Object.keys(volatilityWindows), !display.volatility)}</label>
      {link('wick')}</h2><canvas id="markers" hidden={!kinds.length} style={{ height: markerStripHeight(kinds.length) }}/>
      <div className="wick-wrap"><canvas id="bands" className="wick-overlay bands"/><div id="candles"/><canvas id="carry" className="wick-overlay"/><canvas id="indicators" className="wick-overlay"/><canvas id="volumeBars" className="wick-overlay"/><canvas id="volumeProfile" className="wick-overlay"/></div></section>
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
    {rail === 'report'
      ? (frame?.report ? <SessionReport frame={frame} display={display} run={run} onClose={() => setReport(false)}/> : <section className="inspector"/>)
      : rail === 'inspector' && (frame ? <Inspector frame={frame} probability={display.probability} tab={tab} setTab={tab => usePlayback.setState({ tab })}/> : <section className="inspector"/>)}
    <StatusBar frame={frame} day={day} model={model} sidecar={sidecar} job={job}
      retry={retry} run={run} retryNow={retryNow} onHelp={openHelp}/>
    {frame && checked && <Transport frame={frame} control={control} bookmarks={bookmarks} onHelp={openHelp}
      loop={loop} checked={checked} setLoop={setLoop} busy={!!job} save={bookmarks => usePlayback.setState({ bookmarks })} />}
    <HelpDialog dialog={help}/>
  </main>
}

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

function Browser({ days, current, cached, open, busy }: {
  days: Day[]; current?: string | null; cached: Map<string, number>; open(day: Day): void; busy: boolean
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
        <div className="day columns muted"><span>Trading day</span><span>Session coverage · UTC</span><span>Session</span><span>Converted cache</span><span>Derived cache</span><span>Depth / ticks</span></div>
        {rows.map(d => {
          const bytes = cached.get(d.id)
          return <div className="day-row" key={d.id}><button className="day" onClick={() => open(d)} disabled={busy}>
            <strong>{d.date}</strong>
            <span className="font-mono text-[12px]">{d.begin ? `${d.begin} → ${d.end}` : 'Not recorded'}
              {d.warning && <div className="gold">{d.warning}</div>}
            </span>
            <span className={d.session ? 'bid' : 'gold'}>{d.session ? 'Ready' : 'Missing'}</span>
            <span className={d.converted ? '' : 'muted'}>{d.converted ? 'Present' : 'Missing'}</span>
            {/* The derived cache is what a load builds and what the cache manager clears. */}
            <span className={bytes ? '' : 'muted'}>{bytes ? formatBytes(bytes) : '-'}</span>
            <span className={d.replay ? 'bid' : 'muted'}>{d.replay ? 'Available' : 'Unavailable'}</span>
            {d.id === current ? <span className="tag">Loaded</span> : d.replay && <span>Open ›</span>}
          </button><Star id={d.id}/></div>
        })}
        {!rows.length && <p className="p-6 muted">No matching days</p>}
      </div>
    </section>
  </>
}

function App() {
  const client = useQueryClient()
  const [workspace, setWorkspace] = useState(false)
  const [message, setMessage] = useState('')
  const [starting, setStarting] = useState<number>()
  const [pending, setPending] = useState<{ operation: Extract<Operation, { kind: 'load' }>; request: number }>()
  const retry = usePlayback(state => state.retry)
  const drawer = useRef<HTMLDialogElement>(null)
  // One token per operation scopes retry state writes, one per load scopes the request.
  const operations = useRef(0)
  const requests = useRef(0)
  const health = useQuery({ queryKey: ['status'], queryFn: () => window.replay.status(), retry: false,
    refetchInterval: query => !query.state.error && (starting || pending || query.state.data?.loading) ? 300 : 5000 })
  const status = health.data
  const inventory = useQuery({ queryKey: ['inventory'], queryFn: () => window.replay.inventory(), enabled: !!status, retry: false })
  // The derived cache of each day rides the manager's own query, so the day
  // browser and the manager read one answer and a rebuild shows in both.
  const cached = useQuery({ queryKey: ['cache'], queryFn: () => window.replay.cache(), enabled: !!status, retry: false })
  const sizes = new Map((cached.data?.datasets ?? []).flatMap(
    group => group.days.map(day => [day.id, day.bytes] as const)))
  const days = inventory.data?.days ?? []
  const current = days.find(day => day.id === status?.current)
  const prototype = days.find(day => day.id === 'bear:2025-03-11')
  // A stale health reply cannot report a live job, so it must not hold the UI busy.
  const busy = !!starting || (!health.error && (!!pending || !!status?.loading))
  const verb = status?.job === 'clear' ? 'Clearing' : status?.job === 'rebuild' ? 'Rebuilding'
    : status?.job === 'import' ? 'Importing' : 'Loading'
  // An import converts a bundle, not one day, so its label names the bundle.
  const label = status?.job === 'import' ? 'bundle'
    : status?.loading?.split(':')[1] ?? pending?.operation.day.date ?? 'day'
  const job: Job | undefined = busy
    ? { verb, label,
        stage: status?.progress ?? 'Opening',
        cancelDisabled: !status?.loading || status?.progress === 'Cancelling' }
    : undefined
  const sidecar = health.error ? 'Offline' : status ? 'Online' : 'Starting'
  useEffect(() => {
    const error = health.error ?? inventory.error
    if (error && retry.state === 'idle') usePlayback.setState({ retry: failed({ kind: 'refresh' }, error) })
    if (!error && retry.state === 'failed' && retry.operation.kind === 'refresh') usePlayback.setState({ retry: idle })
  }, [health.error, inventory.error, retry])
  useEffect(() => {
    // Keep the request across outages. Only a healthy, terminal reply can settle it.
    if (!pending || pending.request !== requests.current || health.error || !status || status.loading) return
    const { operation } = pending
    const id = operation.day.id
    setPending(undefined)
    ++operations.current
    if (status.current === id && !status.error) {
      const { links, inspect, tab, bookmarks } = store.load(id) ?? defaults
      usePlayback.setState({ retry: idle, error: undefined, frame: undefined, links, inspect, tab, bookmarks })
      useLibrary.setState(state => opened(state, id))
      // A load builds the derived cache of the day, so the browser reads it again.
      void cached.refetch()
      setWorkspace(true)
    } else if (!status.error || status.error === 'Load cancelled') {
      setMessage('Load cancelled')
      usePlayback.setState({ retry: idle })
    } else {
      usePlayback.setState({ retry: failed(operation, status.error) })
    }
  }, [pending, status, health.error])

  async function open(operation: Extract<Operation, { kind: 'load' }>, request: number) {
    const { day, cursor } = operation
    drawer.current?.close()
    setMessage('')
    setPending(undefined)
    usePlayback.setState({ retry: idle })
    if (workspace && day.id === current?.id) return
    if (workspace) save()
    setStarting(request)
    try {
      const coverage = !day.replay || !inventory.data?.model ? await inventory.refetch({ throwOnError: true }) : inventory
      if (!coverage.data?.days.find(item => item.id === day.id)?.replay) {
        throw Error(`${day.date} · Depth, tick replay and Inspector unavailable`)
      }
      if (!coverage.data.model) throw Error(`${day.date} · Frozen model unavailable`)
      await controls.pending
      if (request !== requests.current) return
      await window.replay.load({ day: day.id, cursor })
      await health.refetch()
      if (request === requests.current) setPending({ operation, request })
    } finally {
      setStarting(current => current === request ? undefined : current)
    }
  }

  async function perform(operation: Operation, request: number) {
    if (operation.kind === 'load') return open(operation, request)
    if (operation.kind === 'refresh') {
      const [healthState, inventoryState] = await Promise.all([health.refetch(), inventory.refetch()])
      if (healthState.error) throw healthState.error
      if (inventoryState.error) throw inventoryState.error
      return
    }
    if (operation.kind === 'cancel') {
      await window.replay.cancel()
      await health.refetch()
      return
    }
    if (operation.kind === 'copy') {
      return copyLink(operation.day.dataset, operation.day.date, operation.ns)
    }
    if (operation.kind === 'screenshot') {
      // Two frames settle the next paint, so capturePage reads the current replay view.
      await new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve())))
      await window.replay.screenshot(screenshotName(operation.day, operation.ns))
      return
    }
    if (operation.kind === 'slice') {
      return window.replay.slice(operation.day, operation.format, operation.request)
    }
    if (operation.kind === 'import') {
      await window.replay.importDays(operation.days)
      // The sidecar converts on its own thread, so the app waits for the health
      // reply that reports the job settled, as a cache action does. A cancelled
      // import settles without an error, because the report of that job states
      // the cancellation and the days that it kept.
      for (;;) {
        const reply = await health.refetch()
        if (reply.error) throw reply.error
        if (!reply.data) throw Error('The import lost its sidecar')
        if (!reply.data.loading) break
        await new Promise<void>(resolve => setTimeout(resolve, 300))
      }
      // A failed day names itself and its reason, so the stored retry repeats
      // this request and converts only the days that did not land.
      const report = await window.replay.importReport()
      client.setQueryData(['import'], report)
      if (report.error) throw Error(report.error)
      if (report.cancelled) return
      const failed = failures(report)
      if (failed.length) throw Error(failure(failed))
      return
    }
    if (operation.kind === 'cache') {
      await window.replay.cacheJob(operation.action, `${operation.day.dataset}:${operation.day.date}`)
      // The sidecar runs the job on its own thread, so the app waits for the
      // health reply that reports it settled, as a day load does.
      for (;;) {
        const reply = await health.refetch()
        if (reply.error) throw reply.error
        if (!reply.data) throw Error('The cache job lost its sidecar')
        if (!reply.data.loading) {
          // A cancel is the user's own stop, so it settles without a failure.
          if (reply.data.error && reply.data.error !== 'Cancelled') throw Error(reply.data.error)
          return
        }
        await new Promise<void>(resolve => setTimeout(resolve, 300))
      }
    }
    if (!operation.target) throw Error('Nothing is selected to export')
    await window.replay.save(exportName(operation.day, operation.target.kind, operation.format, operation.ns),
      operation.format === 'json' ? exportJson(operation.day, operation.target, operation.ns) : exportCsv(operation.day, operation.target, operation.ns))
  }

  async function attempt(operation: Operation) {
    const token = ++operations.current
    const request = operation.kind === 'load' ? ++requests.current : requests.current
    try {
      await perform(operation, request)
      // A newer operation or day owns the retry state now, so ignore this completion.
      if (token !== operations.current) return false
      usePlayback.setState({ retry: idle })
      return true
    } catch (error) {
      if (operation.kind === 'load' ? request === requests.current : token === operations.current) {
        if (operation.kind === 'load') ++operations.current
        usePlayback.setState({ retry: failed(operation, error) })
      }
      return false
    } finally {
      // A cache job changes the derived artifacts, so the manager and the day
      // browser read the new sizes and coverage at every settlement, including a
      // retry that the manager's own action did not start.
      if (operation.kind === 'cache') {
        await Promise.all([client.invalidateQueries({ queryKey: ['cache'] }),
                           client.invalidateQueries({ queryKey: ['gaps'] })])
      }
      // An import changes the days that the browser offers, their coverage and the
      // derived cache of an earlier load, so all of them read again at every
      // settlement. The terminal report is already cached.
      if (operation.kind === 'import') {
        await Promise.all([client.invalidateQueries({ queryKey: ['inventory'] }),
                           client.invalidateQueries({ queryKey: ['cache'] }),
                           client.invalidateQueries({ queryKey: ['gaps'] })])
      }
    }
  }

  // The stored failure is the only operation a retry may run, and the store
  // update is synchronous, so a second click cannot start it twice. The import
  // wizard awaits this call, so a retry enters the same lifecycle as a first run.
  const wizard = useImportWizard({ run: attempt, retry, retryNow, job })
  function retryNow(): Promise<boolean> {
    return retryOnce(usePlayback, operation => {
      if (operation.kind === 'import') return wizard.lifecycle(operation.days)
      if (operation.kind === 'export' && !operation.target) {
        const selection = usePlayback.getState().frame?.selection
        if (selection) return attempt({ ...operation, ns: selection.ns, target: selected(selection) })
      }
      return attempt(operation)
    })
  }

  const openDay = (day: Day) => { void attempt({ kind: 'load', day, cursor: store.load(day.id)?.cursor }) }
  const browser = <Browser days={days} current={status?.current} cached={sizes} open={openDay} busy={busy} />
  if (workspace && current) return <>
    <Workspace key={current.id} day={current} days={days} model={inventory.data?.model ?? null} sidecar={sidecar} job={job}
      run={attempt} retryNow={retryNow} wizard={wizard.view}
      home={() => { save(); setWorkspace(false) }} browse={() => drawer.current?.showModal()} />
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
      <CacheManager run={attempt} retry={retry} retryNow={retryNow} job={job}/>
      {wizard.view}
    </header>
    <div className="flex items-center gap-4">
      <button disabled={!prototype || busy} onClick={() => prototype && openDay(prototype)}>Open prototype · 2025-03-11</button>
      {current && <button disabled={busy} onClick={() => setWorkspace(true)}>Return to {current.date}</button>}
      {job && <><span role="status" className="bid">{job.verb} {job.label} · {job.stage}</span>
        <button aria-label="Cancel job" disabled={job.cancelDisabled} onClick={() => attempt({ kind: 'cancel' })}>Cancel</button></>}
      {retry.state === 'failed' && <><span className="ask" role="alert">{retry.message}</span>
        <button onClick={retryNow}>Retry</button></>}
      {retry.state === 'running' && <span className="bid" role="status">Retrying…</span>}
      {message && <span className="gold" role="alert">{message}</span>}
    </div>
    {inventory.data && <History days={days} open={openDay} busy={busy}/>}
    {inventory.data ? browser : <span className="muted">Reading coverage…</span>}
  </div>
}

createRoot(document.getElementById('root')!).render(<QueryClientProvider client={new QueryClient()}><App /></QueryClientProvider>)
