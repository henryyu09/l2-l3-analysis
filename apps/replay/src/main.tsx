import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { create } from 'zustand'
import { clock, plots, type Frame } from './plots'
import { frameBuffer } from './frameBuffer'
import './style.css'

type Action = 'play' | 'event' | 'spawn' | 'speed' | 'seek' | 'reveal'
declare global {
  interface Window {
    replay: {
      ready(): Promise<boolean>
      control(action: Action, value?: number | boolean): Promise<void>
      subscribe(listener: (json: string) => void): () => void
    }
  }
}

const usePlayback = create<Pick<Frame, 'playing' | 'speed' | 'reveal' | 'time' | 'ms' | 'index' | 'regime'> & { error?: string }>(() => ({
  playing: false, speed: 1, reveal: false, time: 0, ms: 1741644000000, index: 0, regime: '',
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
  const shown = scrub == null ? ms : 1741644000000 + scrub * 1000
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

function Workspace() {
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
      <h1>ESH5</h1><span className="muted">11 MAR 2025</span><span className="tag">REPLAY</span>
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
      <span className="tag uppercase">{regime} RV</span></h2><canvas id="probabilities" /></section>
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

function App() {
  const ready = useQuery({ queryKey: ['session'], queryFn: () => window.replay.ready(), staleTime: Infinity, retry: false })
  if (!ready.data) return <div className="grid place-items-center h-screen text-slate-300">
    {ready.error?.message ?? 'Loading ESH5 · 11 Mar 2025…'}
  </div>
  return <Workspace />
}

createRoot(document.getElementById('root')!).render(<QueryClientProvider client={new QueryClient()}><App /></QueryClientProvider>)
