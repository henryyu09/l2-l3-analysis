import { regimeSpans, sessionMarks, type Change, type View } from './bands.ts'
import { carryAlpha, carryChip, carryEnd, carryLabels, carryMarks, carryPrice, type CarryMark, type Levels,
  type PriorLevels } from './carry.ts'
import { clampProfileWidth, type Display } from './display.ts'
import { volatilityWindows, type Bars, type Indicators, type Sample } from './indicators.ts'
import { auctionMarkers, chartOffsets, LargeTrades, markerAvailability, markerRowHeight, markerRowTop, markerRows, markerWidth,
  needsTail, outcomeMarkers, packMarkers, regimeMarkers, visibleWindow, type MarkerKind } from './markers.ts'
import type { Range } from './loop.ts'
import { overlayInk, overlayLegend, overlaySteps, type OverlaySeries } from './overlay.ts'
import { CandlestickSeries, ColorType, createChart, type AutoscaleInfo, type Logical, type UTCTimestamp } from 'lightweight-charts'

const bid = '#41dac1', ask = '#ff807e', ink = '#dce5f3', muted = '#8a9bb2', grid = '#222d3c'
// Session and regime bands stay quiet: low alpha fills, one hairline per edge.
const regimeFill: Record<string, string> = { high: '#3023331a', mid: '#342f211a', low: '#2039311a' }
const fallbackFill = '#8a9bb214', spanEdge = '#8a9bb266'
const boundaryInk = { Open: '#41dac180', Settlement: '#eab86680', Close: '#ff807e80' } as const
// The loop range shades the span that playback repeats, at the band alpha.
const loopFill = '#c3a6ff1f', loopEdge = '#c3a6ff99'
// The indicator layers keep one colour each, apart from the candle and band inks.
const vwapInk = '#eab866', volatilityInk = '#a9baff'
// The event marker classes keep one ink each, apart from the candle and band inks.
const markerInk: Record<MarkerKind, string> = { fill: bid, toxic: ask, large: vwapInk,
  auction: volatilityInk, regime: '#c3a6ff' }
const markerLabel: Record<MarkerKind, (threshold: number) => string> = { fill: () => 'Fill', toxic: () => 'Toxic',
  large: threshold => `Large ≥${threshold}`, auction: () => 'Auction', regime: () => 'Regime' }
const sides = ['BID', 'ASK'] as const
export type Side = typeof sides[number]
type Level = [number | null, number, number]
type Row = [Side, number, number, number, number, string, [number, number, number][], number, number, number | null, number | null]
// A selection target: one MBO row, or one exact instant in nanoseconds from the
// session open with the marker class that named it, which the sidecar resolves to
// the print or the decision boundary that the marker stands for.
export type Target = { event: number; spawn?: number; side?: Side; source?: 'event' } | { at: number; kind: MarkerKind; print?: number }
export type Links = Record<'wick' | 'ladder' | 'tape' | 'queue' | 'probabilities', boolean>
export type Selection = {
  pinned: boolean
  source: 'spawn' | 'event' | 'time'
  ns: string
  event: null | { index: number; ns: string; action: string; side: string; price: number | null; size: number; order: string | null; flags: number }
  spawn: null | { index: number; ns: string; side: Side; status: string; price: number | null; ahead: number | null; spread: number | null
    bid: number | null; ask: number | null; regime: string | null; raw: (number | null)[]; calibrated: (number | null)[] }
}
export function linked(links: Links, panel: keyof Links, frame: Frame) {
  return links[panel] ? frame.selection : undefined
}
export type TransportFrame = {
  sessionOnly: boolean; coverage: [number, number]; stream: [number, number]; largeTrade: number
  jumps: Record<string, [number | null, number | null]>
  speed: number | 'max'; playing: boolean; time: number; ms: number; index: number
}
export type Profile = {
  rows: [number, number, number, number, number][]
  // The POC and the Value Area bounds in integer ticks, from the same definition
  // that the prior-session carry lines use.
  levels: Levels | null; total: number
}
// The session report of one loaded day. The day values are computed once at
// load, and the regime coverage follows the playhead, so the renderer never
// computes a report number of its own.
export type DayReport = {
  session: { open: string; close: string }
  prints: number; volume: number
  ticks: { high: number | null; low: number | null; span: number | null }
  vwap: number | null
  levels: Levels | null
  spawns: number; gaps: number
  brier: { samples: number; raw: number | null; calibrated: number | null }
  regimes: { named: [string, number][]; decisions: number; missing: number }
}
export type Frame = TransportFrame & {
  version: number; transientCursor: boolean; reveal: boolean; prints: number
  selection: Selection; firstEvent: number
  day: { dataset: string; symbol: string; date: string; begin: string; end: string; spawns: number; fills: number; toxic: number }
  regime: string | null; bid: Level[]; ask: Level[]; queue: Row[]
  tape: [number, string, number, number, number, number][]; bars: [UTCTimestamp, number, number, number, number, number, number][]
  curves: Record<Side, [number, number, number, number, number, number, number][]>
  interval: number; warmup: number[]; depth: number; markers: [UTCTimestamp, boolean][]
  // The largest print of the day, which decides whether the large-trade class can
  // fire at all, beside the transport's fixed threshold.
  largestTrade: number
  regimeChanges: Change[]; auctions: number[]
  // The prior session's POC and Value Area in integer ticks, or null when the
  // dataset holds no earlier session to carry.
  carry: PriorLevels | null
  // The loaded day's first traded price in tick quarters, the origin that the
  // overlay day's change draws from. Null when the day holds no print.
  openPrice: number | null
  profile?: Profile
  report: DayReport
}
export const clock = (ms: number) => new Date(ms).toISOString().slice(11, 23)
export function scrubPreviewMs(ms: number, time: number, scrub: number) {
  // Globex sessions start on a whole second. Match the frame's millisecond truncation.
  const elapsedNs = Math.round(time * 1e9)
  const startMs = ms - Math.floor(elapsedNs / 1e6)
  return startMs + Math.round(scrub * 1000)
}
export const barTime = (f: Frame) => (f.ms - f.ms % f.interval)/1000
// One point on the chart's time axis. A boundary time usually falls between two
// bars, and the chart has no coordinate for a time without a bar, so the mark
// maps between its neighbours.
type Node = { at: number; x: number }
function interpolateX(before: Node, after: Node | undefined, at: number) {
  return !after || after.at === before.at ? before.x
    : before.x + (after.x - before.x) * (at - before.at) / (after.at - before.at)
}
const price = (px: number) => (px / 4).toFixed(2)
export const volumeColors = { up: bid + 'b3', down: ask + 'b3', flat: muted + 'b3' } as const
export function volumeDirection(bar: readonly number[]) {
  return bar[4] > bar[1] ? 'up' : bar[4] < bar[1] ? 'down' : 'flat'
}
export function volumeBarHeight(volume: number, max: number, paneHeight: number) {
  return volume > 0 && max > 0 ? Math.max(1, volume / max * paneHeight) : 0
}
export function profileWidths(rows: Profile['rows'], maxWidth: number) {
  const max = Math.max(0, ...rows.map(row => row[2]))
  return rows.map(row => max ? row[2] / max * maxWidth : 0)
}
export function profileShade(row: Profile['rows'][number], showValueArea: boolean) {
  return row[4] ? 'poc' : showValueArea && row[3] ? 'va' : 'outside'
}
export function profileMaxWidth(chartWidth: number, percent: number) {
  return clampProfileWidth(percent) / 100 * chartWidth
}
export function profileLegendX(right: number, maxWidth: number, textWidth: number) {
  return Math.max(8, Math.min(right - maxWidth, right - textWidth))
}

function surface(id: string) {
  const canvas = document.getElementById(id) as HTMLCanvasElement
  const w = canvas.clientWidth, h = canvas.clientHeight, scale = devicePixelRatio
  const c = canvas.getContext('2d')!
  if (canvas.width !== Math.round(w * scale) || canvas.height !== Math.round(h * scale)) {
    canvas.width = Math.round(w * scale)
    canvas.height = Math.round(h * scale)
    c.setTransform(scale, 0, 0, scale, 0, 0)
  }
  c.clearRect(0, 0, w, h)
  c.textBaseline = 'middle'
  c.font = '12px ui-monospace, Menlo, monospace'
  function text(x: number, y: number, value: string | number, color = ink, align: CanvasTextAlign = 'right') {
    c.fillStyle = color
    c.textAlign = align
    c.fillText(String(value), x, y)
  }
  return { c, w, h, text }
}

export const aggressorName = (side: string) => side === 'B' ? 'Buy' : side === 'A' ? 'Sell' : '?'

export function tapeRows(rows: Frame['tape'], minimum: number, side: string, sort: string) {
  const trades = rows.filter(r => r[3] >= minimum && (side === 'All' || aggressorName(r[1]) === side)).reverse()
  if (sort === 'Time') return trades
  const key = sort === 'Price' ? 2 : sort === 'Size' ? 3 : 4
  return trades.sort((a, b) => b[key] - a[key])
}

export function ladderHighlight(book: Pick<Frame, 'ask' | 'bid'>, selected?: Selection) {
  if (!selected) return
  if (selected.source === 'spawn' && selected.spawn) {
    const { side, price } = selected.spawn
    if (price == null) return
    const levels = side === 'ASK' ? book.ask : book.bid
    return { side, price, outside: !levels.some(([px]) => px === price) }
  }
  const price = selected.event?.price ?? (selected.source === 'time' ? selected.spawn?.price : null)
  if (price != null) return { price, side: null, outside: false }
}

export function visibleDepth(levels: Level[], step: number, height: number, edge: number) {
  const first = Math.max(0, Math.ceil((edge-height)/step))
  const end = Math.max(first, Math.floor(edge/step + 1e-8))
  return { rows: levels.slice(first, end), offset: first * step }
}

const pinHeight = 22

export function ladderLayout(f: Pick<Frame, 'ask' | 'bid'>, step: number, h: number, middle: number, selected?: Selection) {
  const bidEdge = h-middle-26
  let asks = visibleDepth(f.ask, step, h, middle)
  let bids = visibleDepth(f.bid, step, h, bidEdge)
  // Decide whether to pin before reserving space so a visible spawn stays in place.
  const highlight = ladderHighlight({ ask: asks.rows, bid: bids.rows }, selected)
  if (highlight?.outside) {
    // Either side can scroll into the pin. Measure each edge from the unpinned viewport.
    const top = highlight.side === 'ASK' ? pinHeight : 0
    const bottom = highlight.side === 'BID' ? pinHeight : 0
    asks = visibleDepth(f.ask, step, h-pinHeight, middle-top)
    bids = visibleDepth(f.bid, step, h-pinHeight, bidEdge-bottom)
  }
  return { asks, bids, highlight }
}

function depth(f: Frame, reset: boolean, selected?: Selection) {
  const { c, w, h, text } = surface('depth')
  const scroller = c.canvas.parentElement!
  const half = (h - 26)/2
  const step = Math.max(17, half / (f.depth || 25))
  const above = Math.max(0, Math.ceil(step * f.ask.length - half))
  const below = Math.max(0, Math.ceil(step * f.bid.length - half))
  const spacer = scroller.lastElementChild as HTMLElement
  spacer.style.height = `${above + below}px`
  if (reset || scroller.scrollTop === Number(spacer.dataset.center)) scroller.scrollTop = above
  spacer.dataset.center = String(above)
  const middle = half + above - scroller.scrollTop
  const { asks, bids, highlight } = ladderLayout(f, step, h, middle, selected)
  const max = Math.max(1, ...asks.rows.concat(bids.rows).map(row => row[1]))
  for (const side of sides) {
    const up = side === 'ASK', color = up ? ask : bid
    const { rows, offset } = up ? asks : bids
    for (const [i, [px, size, count]] of rows.entries()) {
      if (!px) continue
      const distance = offset + (i+.5)*step
      const y = up ? middle-distance : middle+26+distance
      if (px === highlight?.price && (!highlight.side || highlight.side === side)) {
        c.fillStyle = '#384364'; c.fillRect(0, y-step/2, w, step)
      }
      c.fillStyle = color + '26'
      c.fillRect(w*.45, y-step/2+1, size/max*w*.52, step-2)
      text(w*.38, y, price(px), color)
      text(w*.68, y, size)
      text(w*.92, y, count, muted)
    }
  }
  c.fillStyle = grid
  c.fillRect(0, middle+1, w, 24)
  const topAsk = f.ask[0]?.[0], topBid = f.bid[0]?.[0]
  text(w/2, middle+13, topAsk && topBid ? `${topAsk-topBid} tick spread` : 'No spread', ink, 'center')
  if (highlight?.outside) {
    const y = highlight.side === 'ASK' ? 0 : h-pinHeight
    c.fillStyle = '#384364'; c.fillRect(0, y, w, pinHeight)
    text(w*.38, y+pinHeight/2, price(highlight.price), highlight.side === 'ASK' ? ask : bid)
    text(w*.92, y+pinHeight/2, `${highlight.side} spawn`, muted)
  }
}

export function pick(f: Frame, canvas: HTMLCanvasElement, x: number, y: number): Target | undefined {
  const w = canvas.clientWidth
  if (canvas.id === 'probabilities') {
    const half = (canvas.clientHeight - 22)/2
    const side = sides[Math.floor(y/half)]
    if (!side || x < 46 || x > w-79) return
    const t = 30*((x-46)/(w-125)-1)
    const point = f.curves[side].reduce<typeof f.curves.BID[number] | undefined>((best, p) =>
      !best || Math.abs(p[0]-t) < Math.abs(best[0]-t) ? p : best, undefined)
    if (point) return { event: point[3], spawn: point[4], side }
  } else {
    const row = f.queue.filter(r => r[0] === canvas.id)[Math.floor(y/23)]
    if (!row) return
    if (x/w < .56 || x/w > .8) return { event: row[6][0][2], spawn: row[8], side: row[0] }
    const ms = (x/w-.56)*1000/.24
    const point = row[6].reduce((best, p) => Math.abs(p[0]-ms) < Math.abs(best[0]-ms) ? p : best)
    return { event: point[2], spawn: row[8], side: row[0], source: 'event' }
  }
}

export function series(mode: Display['probability']) {
  return mode === 'Raw' ? [5, 6] as const : mode === 'Calibrated' ? [1, 2] as const : [1, 2, 5, 6] as const
}

function probabilities(f: Frame, mode: Display['probability'], selected?: Selection) {
  const { c, w, h, text } = surface('probabilities')
  const width = w - 125
  const x = (t: number) => 46 + width * (1 + t / 30)
  const half = (h - 22) / 2
  for (const [i, side] of sides.entries()) {
    const color = i ? ask : bid
    const pts = f.curves[side]
    const y = (p: number) => half * i + 9 + (1-p) * (half - 18)
    c.fillStyle = f.regime === 'high' ? '#30233366' : f.regime === 'mid' ? '#342f2166' : '#20393166'
    c.fillRect(46, y(1), width, half - 18)
    for (const level of [0, .5, 1]) {
      c.fillStyle = grid
      c.fillRect(46, y(level), width, 1)
      text(37, y(level), `${level * 100}%`, muted)
    }
    text(w-12, y(1)+4, side, color)
    if (!pts.length) text(56, y(.5), 'Predictions unavailable', muted, 'left')
    const point = pts.find(p => p[4] === selected?.spawn?.index && side === selected.spawn.side)
    if (point) {
      c.fillStyle = '#a9baff'; c.fillRect(x(point[0])-1, y(1), 2, half-18)
    }
    for (const key of series(mode)) {
      const fill = key === 1 || key === 5
      c.setLineDash(key >= 5 && mode === 'Both' ? [4, 3] : [])
      c.strokeStyle = fill ? color : '#eab866'
      c.lineWidth = 1.5
      c.beginPath()
      pts.forEach((p, j) => {
        if (j && p[0] - pts[j-1][0] < 1) c.lineTo(x(p[0]), y(p[key]))
        else c.moveTo(x(p[0]), y(p[key]))
      })
      c.stroke()
      const value = pts.at(-1)?.[key]
      if (mode !== 'Both' || key < 5) text(w - 12, y(.5) + (fill ? 0 : 17), value == null ? '-' : `${(value*100).toFixed(1)}%`, c.strokeStyle)
    }
  }
  for (let t = -30; t <= 0; t += 5) text(x(t), h-10, t ? `${t}s` : 'Now', muted, 'center')
}

function queue(f: Frame, selected?: Selection) {
  for (const side of sides) {
    if (!document.getElementById(side)) continue
    const { c, w, text } = surface(side)
    const color = side === 'BID' ? bid : ask
    const rows = f.queue.filter(r => r[0] === side)
    if (w < 490) c.font = '11px ui-monospace, Menlo, monospace'
    if (!rows.length) text(14, 16, 'No spawn at playhead', muted, 'left')
    rows.forEach(([, ts, px, initial, ahead, result, trace, duration, j], i) => {
      const y = i*23 + 12
      if (i % 2 === 0) { c.fillStyle = '#151e2b'; c.fillRect(0, y-12, w, 23) }
      if (selected?.spawn?.index === j && side === selected.spawn.side) {
        c.fillStyle = '#303f5c'; c.fillRect(0, y-12, w, 23)
      }
      text(w < 490 ? 5 : 14, y, clock(ts), muted, 'left')
      text(w*.37, y, price(px), color)
      text(w*.51, y, `${initial} → ${ahead}`)
      c.strokeStyle = color
      c.lineWidth = 1.4
      c.beginPath()
      const x = (ms: number) => w*(.56 + .24*ms/1000)
      const height = (lots: number) => y + 7 - lots / Math.max(1, initial) * 14
      c.moveTo(x(0), height(initial))
      trace.forEach(([ms, lots], j) => {
        if (j) c.lineTo(x(ms), height(trace[j-1][1]))
        c.lineTo(x(ms), height(lots))
      })
      c.lineTo(x(duration), height(ahead))
      c.stroke()
      text(w-14, y, result, result === 'Toxic' ? ask : result === 'Benign' ? bid : result === 'Expired' ? muted : ink)
    })
  }
}

export function plots(select: (second: number) => void, marker?: (at: number, kind: MarkerKind, print?: number) => void) {
  const chart = createChart(document.getElementById('candles')!, {
    autoSize: true, handleScroll: false, handleScale: false,
    // Transparent, so the band canvas below the candles stays visible. The
    // section background paints the same pane color.
    layout: { background: { type: ColorType.Solid, color: 'transparent' }, textColor: muted, fontSize: 12 },
    grid: { vertLines: { color: grid }, horzLines: { color: grid } },
    timeScale: { timeVisible: true, secondsVisible: true, borderVisible: false },
    rightPriceScale: { borderVisible: false },
  })
  // A trending session can hold a cumulative VWAP outside the candle range, so
  // the price scale fits the visible overlay while its toggle is on. The
  // normalized day overlay fits the same way: the axis keeps naming the loaded
  // day's prices, but it must hold the line that the overlay draws.
  let vwapRange: { minValue: number; maxValue: number } | undefined
  let overlayRange: { minValue: number; maxValue: number } | undefined
  const candles = chart.addSeries(CandlestickSeries, { upColor: bid, downColor: ask,
    wickUpColor: bid, wickDownColor: ask, borderVisible: false, priceFormat: { type: 'price', precision: 2, minMove: .25 },
    autoscaleInfoProvider: (base: () => AutoscaleInfo | null) => {
        const info = base()
      const ranges = [vwapRange, overlayRange].filter(range => !!range)
      if (!info?.priceRange || !ranges.length) return info
      return { ...info, priceRange: {
        minValue: Math.min(info.priceRange.minValue, ...ranges.map(range => range.minValue)),
        maxValue: Math.max(info.priceRange.maxValue, ...ranges.map(range => range.maxValue)),
      } }
    } })
  // One marker pipeline for every class: one pack, one pass, one row per class.
  // A drawn entry stays for the click test, so a marker selects its own instant
  // and reports the class that named it.
  let drawn: { at: number; kind: MarkerKind; print?: number; x: number; y: number }[] = []
  function drawMarkers(f: Frame, display: Display, sizes?: LargeTrades) {
    const rows = markerRows(display, markerAvailability(f))
    drawn = []
    if (!rows.length || !document.getElementById('markers')) return
    const { c, w, text } = surface('markers')
    // The threshold stays on the transport value until the prints arrive, and a
    // print after the playhead never counts toward it.
    const threshold = sizes ? sizes.threshold(f.prints, f.largeTrade) : f.largeTrade
    const { window, startMs, limit } = visibleView(f)
    const firstX = chart.timeScale().logicalToCoordinate(0 as Logical)
    const bars = chartOffsets(f.bars, startMs, limit)
    const spacing = chart.timeScale().options().barSpacing
    const width = markerWidth(spacing)
    const pack = bars.length && firstX != null ? packMarkers([
      ...outcomeMarkers(f.markers, startMs, limit),
      ...(sizes ? sizes.markers(f.prints, threshold, window) : []),
      ...auctionMarkers(f.auctions, limit),
      ...regimeMarkers(f.regimeChanges, limit),
    ], window, rows, { bars, firstX, barSpacing: spacing }) : []
    // A mark stays left of the price axis, where the legend entries sit.
    const right = Math.max(0, w - chart.priceScale('right').width())
    for (const item of pack) {
      const { x } = item
      if (x < -width || x > right) continue
      const y = markerRowTop + rows.indexOf(item.kind) * markerRowHeight
      c.fillStyle = markerInk[item.kind]
      c.fillRect(x - width/2, y, width, 5)
      drawn.push({ ...item, y })
    }
    c.font = '10px system-ui'
    rows.forEach((kind, row) => text(w - 12, markerRowTop + 3 + row*markerRowHeight, markerLabel[kind](threshold), markerInk[kind]))
  }
  chart.subscribeClick(({ time }) => {
    if (typeof time === 'number') select(time)
  })
  const strip = document.getElementById('markers')
  function clickMarker(e: MouseEvent) {
    if (!marker || !drawn.length || !strip) return
    const box = strip.getBoundingClientRect()
    const x = e.clientX - box.left, y = e.clientY - box.top
    let best: typeof drawn[number] | undefined, gap = 4
    for (const item of drawn) {
      if (y < item.y - 2 || y > item.y + 7) continue
      const distance = Math.abs(x - item.x)
      if (distance <= gap) { best = item; gap = distance }
    }
    if (best) marker(best.at, best.kind, best.print)
  }
  strip?.addEventListener('click', clickMarker)
  function paneHeight(h: number) {
    return Math.max(0, h - chart.timeScale().height())
  }
  // The visible window through the playhead, which the trailing point carries, so
  // a reached boundary draws even when no later trade arrives. The band layer
  // reads the window in epoch milliseconds, and the strip in nanoseconds from the
  // open, where the window keeps the playhead's exact instant.
  function visibleView(f: Frame) {
    const startMs = scrubPreviewMs(f.ms, f.time, 0)
    const limit = Math.round(f.time * 1e9)
    const range = chart.timeScale().getVisibleRange()
    const x = chart.timeScale().logicalToCoordinate(f.bars.length as Logical)
    const tail = x == null ? undefined : { at: startMs / 1000 + limit / 1e9, x }
    const window = range && typeof range.from === 'number' && typeof range.to === 'number'
      ? visibleWindow(range.from * 1000, range.to * 1000, startMs, limit)
      : { from: (f.ms - startMs) * 1e6, to: limit }
    const view: View = { from: startMs + window.from / 1e6, to: startMs + window.to / 1e6 }
    return { view, window, tail, startMs, limit }
  }
  function node(at: number): Node | undefined {
    const x = chart.timeScale().timeToCoordinate(at as UTCTimestamp)
    return x == null ? undefined : { at, x }
  }
  // The tail node is the playhead. It carries the domain past the last trade,
  // so the trailing interval maps like any gap between bars.
  function timeToX(bars: Frame['bars'], seconds: number, tail?: Node) {
    let low = 0, high = bars.length
    while (low < high) {
      const middle = (low + high) >> 1
      if (bars[middle][0] <= seconds) low = middle + 1
      else high = middle
    }
    const index = Math.min(bars.length - 1, Math.max(0, low - 1))
    const before = node(bars[index][0])
    if (!before) return null
    const next = bars[index + 1]
    return interpolateX(before, next ? node(next[0]) : tail, seconds)
  }
  // A step names a chart bar, and a shorter overlay day closes between two of
  // them. A fraction of a bar has no coordinate of its own, so it interpolates
  // between the coordinates of the bars on either side.
  function stepX(bar: number) {
    const first = Math.floor(bar)
    const before = chart.timeScale().logicalToCoordinate(first as Logical)
    if (before == null) return null
    const fraction = bar - first
    if (!fraction) return before
    const after = chart.timeScale().logicalToCoordinate((first + 1) as Logical)
    return after == null ? before : before + (after - before) * fraction
  }
  // Prior-session levels draw under the candles with the bands, so a reference
  // price never hides a traded one. Their labels draw above the candles on
  // #carry, because a chip over a candle body would read as a price mark.
  function carryLines(marks: CarryMark[], c: CanvasRenderingContext2D, bottom: number, end: number) {
    c.setLineDash([4, 4])
    c.lineWidth = 1
    for (const mark of marks) {
      const y = candles.priceToCoordinate(mark.tick / 4)
      if (y == null || y < 0 || y > bottom) continue
      c.strokeStyle = mark.ink + carryAlpha
      c.beginPath()
      c.moveTo(0, Math.round(y) + .5)
      c.lineTo(end, Math.round(y) + .5)
      c.stroke()
    }
    c.setLineDash([])
  }
  function drawBands(f: Frame, display: Display) {
    if (!document.getElementById('bands')) return
    const { c, w, h } = surface('bands')
    const marks = carryMarks(f.carry, display.priorLevels)
    if (!f.bars.length) {
      fit('overlay', undefined)
      return
    }
    const bottom = paneHeight(h)
    const right = Math.max(0, w - chart.priceScale('right').width())
    const { view, tail, startMs, limit } = visibleView(f)
    // The overlay rides this canvas, so the stylesheet keeps today's candles on
    // top of it. Its change maps onto the loaded day's own open price, and the
    // price axis therefore keeps naming the loaded day's prices.
    const steps = overlaySteps(lastOverlay, { base: (f.openPrice ?? 0) / 4,
      bars: chartOffsets(f.bars, startMs, limit) }, !!display.overlay)
    const loop = lastLoop
    if (!display.sessionBands && !display.regimeBands && !marks.length && !steps.length && !loop) {
      fit('overlay', undefined)
      return
    }
    if (display.regimeBands) {
      const start = scrubPreviewMs(f.ms, f.time, 0)
      for (const span of regimeSpans(f.regimeChanges, start, view, f.ms, true)) {
        const from = timeToX(f.bars, span.start / 1000, tail)
        const to = timeToX(f.bars, span.end / 1000, tail)
        if (from == null || to == null) continue
        const left = Math.max(0, from), stop = Math.min(right, Math.max(to, left + 1))
        if (stop <= left) continue
        c.fillStyle = regimeFill[span.regime] ?? fallbackFill
        c.fillRect(left, 0, stop - left, bottom)
        // One hairline marks a change that falls inside the visible range.
        if (span.start > view.from) {
          c.fillStyle = spanEdge
          c.fillRect(Math.round(left), 0, 1, bottom)
        }
      }
    }
    if (display.sessionBands) {
      for (const mark of sessionMarks(f.day.date, view, f.ms, true)) {
        const x = timeToX(f.bars, mark.at / 1000, tail)
        if (x == null || x > right + 1) continue
        c.fillStyle = boundaryInk[mark.kind]
        c.fillRect(Math.min(Math.round(x), Math.floor(right)), 0, 1, bottom)
      }
    }
    // The loop range stays visible while the loop is off, so the marks that the
    // transport set read as a span on the timeline that they came from.
    if (loop) {
      const from = timeToX(f.bars, loop.begin / 1e9, tail)
      const to = timeToX(f.bars, loop.end / 1e9, tail)
      if (from != null && to != null) {
        const left = Math.max(0, from), stop = Math.min(right, to)
        if (stop > left) { c.fillStyle = loopFill; c.fillRect(left, 0, stop - left, bottom) }
        c.fillStyle = loopEdge
        for (const x of [from, to]) if (x >= 0 && x <= right) c.fillRect(Math.round(x), 0, 1, bottom)
      }
    }
    if (marks.length) {
      const playhead = timeToX(f.bars, tail?.at ?? f.ms / 1000, tail)
      carryLines(marks, c, bottom, carryEnd(playhead, right))
    }
    if (!steps.length) {
      fit('overlay', undefined)
      return
    }
    // Fit the scale to the drawn segment before the line draws, so the overlay
    // never leaves the pane. One hairline at a quiet alpha keeps it a reference.
    let low = Infinity, high = -Infinity
    for (const step of steps) {
      low = Math.min(low, step.price)
      high = Math.max(high, step.price)
    }
    fit('overlay', { minValue: low, maxValue: high })
    c.save()
    c.beginPath()
    c.rect(0, 0, right, bottom)
    c.clip()
    c.strokeStyle = overlayInk + 'b3'
    c.lineWidth = 1
    c.lineJoin = 'round'
    c.beginPath()
    let stroking = false
    for (const step of steps) {
      const x = stepX(step.bar)
      const y = candles.priceToCoordinate(step.price)
      if (x == null || y == null) {
        stroking = false
        continue
      }
      if (stroking) c.lineTo(x, y)
      else {
        c.moveTo(x, y)
        stroking = true
      }
    }
    c.stroke()
    c.restore()
  }
  // The carry canvas holds the chips that draw above the candles: one label per
  // prior-session level and the single legend line of the day overlay.
  function drawCarry(f: Frame, display: Display) {
    if (!document.getElementById('carry')) return
    const { c, h, text } = surface('carry')
    const marks = carryMarks(f.carry, display.priorLevels)
    const legend = overlayLegend(lastOverlay, !!display.overlay && f.openPrice != null)
    if (!f.bars.length || (!marks.length && !legend)) return
    c.font = '10px system-ui'
    if (legend) {
      const width = c.measureText(legend).width
      c.fillStyle = '#101722d9'
      c.fillRect(4, 2, width + 8, 15)
      text(8, 9, legend, overlayInk, 'left')
    }
    for (const mark of carryLabels(marks, tick => candles.priceToCoordinate(tick / 4), paneHeight(h))) {
      const width = c.measureText(mark.text).width
      c.fillStyle = '#101722d9'
      c.fillRect(4, mark.y - carryChip / 2, width + 8, carryChip)
      text(8, mark.y, mark.text, mark.ink, 'left')
    }
  }
  function drawVolume(f: Frame, display: Display) {
    if (!document.getElementById('volumeBars')) return
    const { c, w, text } = surface('volumeBars')
    if (!display.volumeBars || !f.bars.length) return
    const canvas = c.canvas
    const bottom = paneHeight(canvas.clientHeight)
    const pane = bottom * .18
    const top = bottom - pane
    const max = Math.max(0, ...f.bars.map(bar => bar[5]))
    if (!max) return
    const width = Math.max(1, chart.timeScale().options().barSpacing * .65)
    const current = barTime(f)
    for (const bar of f.bars) {
      if (bar[0] > current + 1e-9) continue
      const x = chart.timeScale().timeToCoordinate(bar[0])
      if (x == null) continue
      const height = volumeBarHeight(bar[5], max, pane)
      c.fillStyle = volumeColors[volumeDirection(bar)]
      c.fillRect(x - width / 2, bottom - height, width, height)
    }
    c.fillStyle = grid
    c.fillRect(0, top, w, 1)
    c.font = '10px system-ui'
    text(64, top + 7, `Volume \u00b7 ${display.interval}`, muted, 'left')
  }
  // Causal overlays: VWAP on the price scale and realized volatility in its own
  // strip above the volume band. The strip keeps a zero baseline, so a
  // volatility value never reads as a price.
  // One fit per fitted layer, so a repaint with the same range keeps the scale
  // it already has and only a changed range refits the axis.
  const fitted = { vwap: '', overlay: '' }
  function fit(which: keyof typeof fitted, range: { minValue: number; maxValue: number } | undefined) {
    const key = range ? `${range.minValue}:${range.maxValue}` : ''
    if (key === fitted[which]) return
    fitted[which] = key
    if (which === 'vwap') vwapRange = range
    else overlayRange = range
    // The scale refits on the next paint. Redraw the latest lines and labels
    // with the new price coordinates even if playback is paused.
    chart.priceScale('right').setAutoScale(true)
    requestAnimationFrame(() => requestAnimationFrame(() => {
      if (!previous || !lastDisplay) return
      drawBands(previous, lastDisplay)
      drawCarry(previous, lastDisplay)
      drawIndicators(previous, lastDisplay, lastIndicators)
      drawProfile(previous, lastDisplay)
    }))
  }
  function drawIndicators(f: Frame, display: Display, indicators?: Indicators) {
    if (!document.getElementById('indicators')) return
    const { c, w, h, text } = surface('indicators')
    if (!indicators || (!display.vwap && !display.volatility) || !f.bars.length) {
      fit('vwap', undefined)
      return
    }
    const windowBars = volatilityWindows[display.volatilityWindow]
    const bottom = paneHeight(h)
    const right = Math.max(0, w - chart.priceScale('right').width())
    const tailX = chart.timeScale().logicalToCoordinate(f.bars.length as Logical)
    const tail = tailX == null ? undefined : { at: f.ms / 1000, x: tailX }
    const bars: Bars = { interval: f.interval, warmup: f.warmup,
      times: f.bars.map(bar => Math.round(bar[0] * 1000)), closes: f.bars.map(bar => bar[4]) }
    const trace = indicators.trace(bars, f.ms, f.prints,
      { vwap: display.vwap, volatility: display.volatility, window: windowBars })
    const at = (ms: number) => timeToX(f.bars, ms / 1000, tail)
    // A null value or a missing coordinate breaks the line, so a quiet window
    // never joins across its own gap.
    function stroke(samples: Sample[], y: (value: number) => number | null, color: string) {
      c.strokeStyle = color
      c.lineWidth = 1.5
      c.lineJoin = 'round'
      c.beginPath()
      let end: { value: number; x: number; y: number } | undefined
      let open = false
      for (const sample of samples) {
        const x = at(sample.at), py = sample.value == null ? null : y(sample.value)
        if (x == null || py == null || sample.value == null) {
          open = false
          continue
        }
        if (open) c.lineTo(x, py)
        else {
          c.moveTo(x, py)
          open = true
        }
        end = { value: sample.value, x, y: py }
      }
      c.stroke()
      return end
    }
    function tag(dot: { value: number; x: number; y: number }, color: string) {
      const label = dot.value.toFixed(2)
      const width = c.measureText(label).width
      const y = Math.min(bottom - 9, Math.max(9, dot.y))
      c.fillStyle = '#101722d9'
      c.fillRect(dot.x - width - 10, y - 8, width + 8, 16)
      text(dot.x - 6, y, label, color)
    }
    // Fit the scale to the visible line before drawing, so the line and its tag
    // land on a coordinate that the price scale actually holds.
    let low = Infinity, high = -Infinity
    if (display.vwap) for (const sample of trace.vwap) {
      if (sample.value == null) continue
      low = Math.min(low, sample.value)
      high = Math.max(high, sample.value)
    }
    fit('vwap', low <= high ? { minValue: low, maxValue: high } : undefined)
    c.save()
    c.beginPath()
    c.rect(0, 0, right, bottom)
    c.clip()
    if (display.vwap) {
      const dot = stroke(trace.vwap, value => candles.priceToCoordinate(value), vwapInk)
      if (dot) tag(dot, vwapInk)
    }
    if (display.volatility) {
      const pane = bottom * .18, base = bottom - pane, top = base - pane * .8
      let max = 0
      for (const sample of trace.volatility) if (sample.value != null && sample.value > max) max = sample.value
      // The label reads the final sample, so a quiet window cannot leave an
      // earlier value on screen as if it were current.
      const current = trace.volatility.at(-1)?.value ?? null
      c.fillStyle = grid
      c.fillRect(0, Math.round(base), w, 1)
      stroke(trace.volatility, value => base - value / (max || 1) * (base - top), volatilityInk)
      c.font = '10px system-ui'
      // A window without a deviation shows the same missing marker as the
      // probability labels, so an old value cannot pass for the current one.
      const label = `RV ${windowBars} bars · ${current == null ? '-' : `${current.toFixed(2)} ticks`}`
      const width = c.measureText(label).width
      c.fillStyle = '#101722d9'
      c.fillRect(4, top + 1, width + 8, 15)
      text(8, top + 8, label, muted, 'left')
    }
    c.restore()
  }
  function drawProfile(f: Frame, display: Display) {
    if (!document.getElementById('volumeProfile')) return
    const { c, w, h, text } = surface('volumeProfile')
    const profile = f.profile
    if (!display.volumeProfile || !profile?.rows.length) return
    const bottom = paneHeight(h)
    const axis = chart.priceScale('right').width() || 56
    const right = w - axis - 6
    const maxWidth = profileMaxWidth(w, display.profileWidth)
    const widths = profileWidths(profile.rows, maxWidth)
    profile.rows.forEach((row, i) => {
      const yTop = candles.priceToCoordinate(row[1])
      const yBottom = candles.priceToCoordinate(row[0])
      if (yTop == null || yBottom == null) return
      const y0 = Math.max(0, yTop), y1 = Math.min(bottom, yBottom)
      if (y1 <= y0) return
      const shade = profileShade(row, display.valueArea)
      c.fillStyle = shade === 'poc' ? '#eab86699' : shade === 'va' ? bid + '4d' : '#64748b66'
      const width = widths[i] > 0 && widths[i] < 1 ? 1 : widths[i]
      c.fillRect(right - width, y0, width, y1 - y0)
    })
    const levels = profile.levels
    const lines: [string, string][] = []
    if (levels) lines.push([`POC ${carryPrice(levels.poc)}`, '#eab866'])
    if (display.valueArea && levels)
      lines.push([`VA 70% ${carryPrice(levels.val)}-${carryPrice(levels.vah)}`, bid])
    if (!lines.length) lines.push(['Profile', muted])
    c.font = '10px system-ui'
    const textWidth = Math.max(...lines.map(([value]) => c.measureText(value).width))
    const x = profileLegendX(right, maxWidth, textWidth)
    c.fillStyle = '#101722d9'
    c.fillRect(x - 4, 4, textWidth + 8, lines.length * 13 + 5)
    lines.forEach(([value, color], i) => text(x, 11 + i * 13, value, color, 'left'))
  }
  let previous: Frame | undefined
  let lastDisplay: Display | undefined
  let lastIndicators: Indicators | undefined
  let lastSizes: LargeTrades | undefined
  let lastOverlay: OverlaySeries | undefined
  let lastLoop: Range | undefined
  let hadTail = false, wickLinked = false
  chart.timeScale().subscribeVisibleLogicalRangeChange(() => {
    if (!previous || !lastDisplay) return
    drawMarkers(previous, lastDisplay, lastSizes)
    drawBands(previous, lastDisplay)
    drawCarry(previous, lastDisplay)
    drawVolume(previous, lastDisplay)
    drawIndicators(previous, lastDisplay, lastIndicators)
    drawProfile(previous, lastDisplay)
  })
  return {
    draw(f: Frame, links: Links, display: Display, indicators?: Indicators, sizes?: LargeTrades, overlay?: OverlaySeries, loop?: Range) {
      lastIndicators = indicators
      lastSizes = sizes
      lastOverlay = overlay
      lastLoop = loop
      if (previous?.interval !== f.interval) {
        const format = (time: unknown) => clock(Math.round(Number(time)*1000)).slice(0, f.interval === 100 ? 10 : 8)
        chart.applyOptions({ localization: { timeFormatter: format }, timeScale: { tickMarkFormatter: format, tickMarkMaxCharacterLength: f.interval === 100 ? 13 : 10 } })
      }
      const highlight = (time: number) => links.wick && time === barTime(f)
        ? { color: '#a9baff', wickColor: '#a9baff' } : {}
      const latest = f.bars.at(-1)
      // Reserve one logical slot for the playhead without adding a moving
      // whitespace point to the candle series on every frame. The marker strip
      // needs that slot too, so recent marks stay left of the price axis.
      const tail = !!latest && (display.sessionBands || display.regimeBands || display.vwap || display.volatility ||
        (display.priorLevels && !!f.carry) || (!!display.overlay && !!lastOverlay) ||
        markerRows(display, markerAvailability(f)).length > 0) &&
        needsTail(latest[0], scrubPreviewMs(f.ms, f.time, 0), Math.round(f.time * 1e9))
      const same = previous?.interval === f.interval && previous.bars.length === f.bars.length &&
        previous.bars.at(-1)?.[0] === latest?.[0]
      if (!same) {
        candles.setData(f.bars.map(([time, open, high, low, close]) => ({ time, open, high, low, close, ...highlight(time) })))
      } else if (latest && (previous !== f || wickLinked !== links.wick)) {
        const [time, open, high, low, close] = latest
        candles.update({ time, open, high, low, close, ...highlight(time) })
      }
      wickLinked = links.wick
      if (!same || tail !== hadTail) {
        hadTail = tail
        if (latest) chart.timeScale().setVisibleLogicalRange({ from: 0, to: f.bars.length - 1 + Number(tail) })
        // The range applies on the next chart render. Redraw the overlays
        // once that render settles, unless a newer frame has taken over.
        // Read the settings from lastDisplay, because a settings-only redraw
        // keeps the same frame and the display captured here would be stale.
        requestAnimationFrame(() => requestAnimationFrame(() => {
          if (previous === f && lastDisplay) {
            drawMarkers(f, lastDisplay, lastSizes)
            drawBands(f, lastDisplay); drawCarry(f, lastDisplay); drawVolume(f, lastDisplay)
            drawIndicators(f, lastDisplay, lastIndicators)
            drawProfile(f, lastDisplay)
          }
        }))
      }
      drawMarkers(f, display, sizes)
      drawBands(f, display)
      drawCarry(f, display)
      drawVolume(f, display)
      drawIndicators(f, display, indicators)
      drawProfile(f, display)
      depth(f, previous?.depth !== f.depth, linked(links, 'ladder', f))
      probabilities(f, display.probability, linked(links, 'probabilities', f))
      queue(f, linked(links, 'queue', f))
      previous = f
      lastDisplay = display
    },
    remove() {
      strip?.removeEventListener('click', clickMarker)
      previous = undefined
      lastDisplay = undefined
      lastIndicators = undefined
      lastSizes = undefined
      lastOverlay = undefined
      lastLoop = undefined
      chart.remove()
    },
  }
}
