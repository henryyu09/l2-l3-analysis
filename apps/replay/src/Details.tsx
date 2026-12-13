import type { ReactNode } from 'react'
import { tabs, type Tab } from './workspace'
import { validMinimum, type Display } from './display'
import { aggressorName, clock, linked, tapeRows, barTime, type Frame, type Links, type Target } from './plots'

const unavailable = 'Unavailable'
const percent = (p: number | null) => p == null ? unavailable : `${(100*p).toFixed(2)}%`
const price = (p: number | null) => p == null ? unavailable : (p/4).toFixed(2)
const exact = (ns: string) => clock(Number(ns.slice(0, -6))) + ns.slice(-6)
const regime = (r: string | null) => !r || r === 'unassigned' ? unavailable : r

function Fields({ entries }: { entries: Record<string, ReactNode> }) {
  return <dl>{Object.entries(entries).map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{value ?? unavailable}</dd></div>)}</dl>
}

export function Inspector({ frame, probability, tab, setTab }: {
  frame: Frame; probability: Display['probability']; tab: Tab; setTab(tab: Tab): void
}) {
  const raw = probability !== 'Calibrated', calibrated = probability !== 'Raw'
  const { spawn: s, event: e, ns } = frame.selection
  const d = frame.day
  return <section className="inspector">
    <h2>Inspector <small className="ml-auto font-mono">{exact(ns)}</small></h2>
    <div className="tabs">{tabs.map(name => <button key={name} aria-pressed={tab === name} onClick={() => setTab(name)}>{name}</button>)}</div>
    {tab === 'Spawn' && (s ? <>
      <Fields entries={{ UTC: exact(s.ns), Side: s.side, Price: price(s.price), Ahead: s.ahead, 'Spread (ticks)': s.spread,
        'Bid size': s.bid, 'Ask size': s.ask, Regime: regime(s.regime), Outcome: s.status }} />
      <table><thead><tr><th>Class</th>{raw && <th>Raw</th>}{calibrated && <th>Calibrated</th>}</tr></thead>
        <tbody>{['No fill', 'Benign', 'Toxic'].map((name,i) => <tr key={name}><td>{name}</td>{raw && <td>{percent(s.raw[i])}</td>}{calibrated && <td>{percent(s.calibrated[i])}</td>}</tr>)}</tbody></table>
    </> : <p>No spawn at playhead</p>)}
    {tab === 'Event' && (e ? <Fields entries={{ UTC: exact(e.ns), Action: e.action, Side: e.side, Price: price(e.price),
      Size: e.size, 'Order ID': e.order, Flags: e.flags }} /> : <p>No tick at this instant</p>)}
    {tab === 'Day' && <>
      <Fields entries={{ Dataset: d.dataset, Contract: d.symbol, Date: d.date, 'Start UTC': d.begin, 'End UTC': d.end, Regime: regime(frame.regime) }} />
      <h2>Up to playhead</h2>
      <Fields entries={{ Spawns: d.spawns, Fills: d.fills, Toxic: d.toxic }} />
    </>}
  </section>
}

type TapeProps = { frame: Frame; links: Links; link: ReactNode; select(t: Target): void; seek(second: number): void }
export function Tape({ frame, links, link, select, seek, display, update }: TapeProps & {
  display: Display; update(change: Partial<Display>): void
}) {
  const { mode, sort, minimum, sideFilter, aggressor, accumulated } = display
  const selection = linked(links, 'tape', frame)
  const trades = tapeRows(frame.tape, Number(minimum), sideFilter, sort)
  return <section className="prints">
    <h2>{['Tape','Bar','Spawn'].map(name => <button key={name} aria-pressed={mode===name} onClick={() => update({ mode: name })}>{name}</button>)}{link}</h2>
    {mode === 'Tape' && <div className="filters">
      <select aria-label="Filter by aggressor" value={sideFilter} onChange={e => update({ sideFilter: e.target.value })}>
        <option value="All">All sides</option><option>Buy</option><option>Sell</option>
      </select>
      <select aria-label="Sort trades" value={sort} onChange={e => update({ sort: e.target.value })}>
        {['Time','Price','Size'].map(s => <option key={s}>{s}</option>)}
        <option value="Accumulated">Accumulated ↓</option>
      </select>
      <label>Min <input type="number" min="0" value={minimum} placeholder="0" onChange={e => validMinimum(e.target.value) && update({ minimum: e.target.value })} /></label>
      <label><input type="checkbox" checked={aggressor} onChange={() => update({ aggressor: !aggressor })}/> Aggressor</label>
      <label><input type="checkbox" checked={accumulated} onChange={() => update({ accumulated: !accumulated })}/> Accumulated</label>
    </div>}
    <div className="overflow-auto">
      {mode === 'Tape' && (trades.length ? <table><thead><tr><th>UTC</th><th>Price</th><th>Qty</th>{aggressor && <th>Side</th>}{accumulated && <th>Acc</th>}</tr></thead>
        <tbody>{trades.map(([ts, side, px, size, acc, event]) => <tr key={event} aria-selected={selection?.event?.index === event} onClick={() => selection && event >= frame.firstEvent && select({ event })}>
          <td>{clock(ts)}</td><td className={side==='B'?'bid':side==='A'?'ask':''}>{price(px)}</td><td>{size}</td>
          {aggressor && <td>{aggressorName(side)}</td>}{accumulated && <td>{acc}</td>}
        </tr>)}</tbody></table> : <p>No matching trades in this window</p>)}
      {mode === 'Bar' && (frame.bars.length ? <table><thead><tr><th>UTC</th><th>O / H</th><th>L / C</th><th>Vol</th><th>Trades</th></tr></thead>
        <tbody>{frame.bars.slice(-48).reverse().map(([time,o,h,l,c,v,n]) => <tr key={time} aria-selected={!!selection && time===barTime(frame)} onClick={() => selection && seek(time)}>
          <td>{clock(Math.round(time*1000)).slice(0, frame.interval === 100 ? 10 : 8)}</td><td>{o.toFixed(2)}<br/>{h.toFixed(2)}</td><td>{l.toFixed(2)}<br/>{c.toFixed(2)}</td><td>{v}</td><td>{n}</td>
        </tr>)}</tbody></table> : <p>No bars at playhead</p>)}
      {mode === 'Spawn' && (frame.queue.length ? <table><thead><tr><th>UTC</th><th>Side</th><th>Fill</th><th>Toxic</th><th>Outcome</th></tr></thead>
        <tbody>{frame.queue.map(([side,ts,,,,status,trace,,spawn,p,t]) => <tr key={side+spawn} aria-selected={selection?.spawn?.index===spawn && selection.spawn.side===side}
          onClick={() => selection && select({ event: trace[0][2], spawn, side })}>
          <td>{clock(ts)}</td><td className={side.toLowerCase()}>{side}</td><td>{percent(p==null?null:1-p)}</td><td>{percent(t)}</td><td>{status}</td>
        </tr>)}</tbody></table> : <p>No spawn at playhead</p>)}
    </div>
  </section>
}
