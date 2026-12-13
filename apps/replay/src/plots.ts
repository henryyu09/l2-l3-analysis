import { CandlestickSeries, ColorType, createChart, type UTCTimestamp } from 'lightweight-charts'

const bid = '#41dac1', ask = '#ff807e', ink = '#dce5f3', muted = '#8a9bb2', grid = '#222d3c'
const sides = ['BID', 'ASK'] as const
type Side = typeof sides[number]
type Level = [number | null, number, number]
type Row = [Side, number, number, number, number, string, [number, number][], number]
export type TransportFrame = {
  sessionOnly: boolean; coverage: [number, number]; stream: [number, number]; largeTrade: number
  jumps: Record<string, [number | null, number | null]>
  speed: number | 'max'; playing: boolean; time: number; ms: number; index: number
}
export type Frame = TransportFrame & {
  version: number; reveal: boolean
  regime: string; bid: Level[]; ask: Level[]; queue: Row[]
  tape: [number, string, number, number][]; bars: [UTCTimestamp, number, number, number, number][]
  curves: Record<Side, [number, number, number][]>
}
export const clock = (ms: number) => new Date(ms).toISOString().slice(11, 23)
export function scrubPreviewMs(ms: number, time: number, scrub: number) {
  // Globex sessions start on a whole second. Match the frame's millisecond truncation.
  const elapsedNs = Math.round(time * 1e9)
  const startMs = ms - Math.floor(elapsedNs / 1e6)
  return startMs + Math.round(scrub * 1000)
}
const price = (px: number) => (px / 4).toFixed(2)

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

function depth(f: Frame) {
  const { c, w, h, text } = surface('depth')
  const levels = [...f.ask].reverse().concat(f.bid)
  const max = Math.max(1, ...levels.map(row => row[1]))
  const step = (h - 26) / 20
  for (const [i, [px, size, count]] of levels.entries()) {
    if (!px) continue
    const y = (i + .5) * step + (i < 10 ? 0 : 26)
    const color = i < 10 ? ask : bid
    c.fillStyle = color + '26'
    c.fillRect(w * .45, y - step / 2 + 1, size / max * w * .52, step - 2)
    text(w * .38, y, price(px), color)
    text(w * .68, y, size)
    text(w * .92, y, count, muted)
  }
  c.fillStyle = grid
  c.fillRect(0, h / 2 - 12, w, 24)
  const topAsk = f.ask[0][0], topBid = f.bid[0][0]
  text(w / 2, h / 2, topAsk && topBid ? `${topAsk - topBid} tick spread` : 'No spread', ink, 'center')
}

function tape(f: Frame) {
  const { h, w, text } = surface('tape')
  const step = h / 24
  for (const [i, [ts, side, px, size]] of [...f.tape].reverse().entries()) {
    const y = (i + .5) * step
    text(10, y, clock(ts), muted, 'left')
    text(w - 52, y, price(px), side === 'B' ? bid : side === 'A' ? ask : ink)
    text(w - 10, y, size)
  }
}

function probabilities(f: Frame) {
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
    for (const key of [1, 2] as const) {
      c.strokeStyle = key === 1 ? color : '#eab866'
      c.lineWidth = 1.5
      c.beginPath()
      pts.forEach((p, j) => {
        if (j && p[0] - pts[j-1][0] < 1) c.lineTo(x(p[0]), y(p[key]))
        else c.moveTo(x(p[0]), y(p[key]))
      })
      c.stroke()
      const value = pts.at(-1)?.[key]
      text(w - 12, y(.5) + (key === 1 ? 0 : 17), value == null ? '-' : `${(value*100).toFixed(1)}%`, c.strokeStyle)
    }
  }
  for (let t = -30; t <= 0; t += 5) text(x(t), h-10, t ? `${t}s` : 'Now', muted, 'center')
}

function queue(f: Frame) {
  for (const side of sides) {
    const { c, w, text } = surface(side)
    const color = side === 'BID' ? bid : ask
    const rows = f.queue.filter(r => r[0] === side)
    rows.forEach(([, ts, px, initial, ahead, result, trace, duration], i) => {
      const y = i*23 + 12
      if (i % 2 === 0) { c.fillStyle = '#151e2b'; c.fillRect(0, y-12, w, 23) }
      text(14, y, clock(ts), muted, 'left')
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

export function plots(select: (second: number) => void) {
  const chart = createChart(document.getElementById('candles')!, {
    autoSize: true, handleScroll: false, handleScale: false,
    layout: { background: { type: ColorType.Solid, color: '#101722' }, textColor: muted, fontSize: 12 },
    grid: { vertLines: { color: grid }, horzLines: { color: grid } },
    timeScale: { timeVisible: true, secondsVisible: true, borderVisible: false },
    rightPriceScale: { borderVisible: false },
  })
  const candles = chart.addSeries(CandlestickSeries, { upColor: bid, downColor: ask,
    wickUpColor: bid, wickDownColor: ask, borderVisible: false, priceFormat: { type: 'price', precision: 2, minMove: .25 } })
  chart.subscribeClick(({ time }) => {
    if (typeof time === 'number') select(time)
  })
  let previous: Frame | undefined
  return {
    draw(f: Frame) {
      const latest = f.bars.at(-1)
      const same = latest && previous?.bars.at(-1)?.[0] === latest[0] && f.index >= previous.index
      if (same) {
        const [time, open, high, low, close] = latest
        candles.update({ time, open, high, low, close })
      } else {
        candles.setData(f.bars.map(([time, open, high, low, close]) => ({ time, open, high, low, close })))
        chart.timeScale().fitContent()
      }
      depth(f); tape(f); probabilities(f); queue(f)
      previous = f
    },
    remove: () => chart.remove(),
  }
}
