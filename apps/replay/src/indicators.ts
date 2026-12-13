// Session VWAP and realized volatility for the wick chart. Pure logic only: no
// DOM and no chart imports, so node --test can import this module directly.
//
// Prints are interleaved quads in execution order: milliseconds from the
// session open, price in tick quarters, traded size and the nanoseconds inside
// that millisecond. The app keeps one Int32Array for the loaded day, and tests
// can pass plain numbers.

// Realized volatility windows, in bars of the selected interval. A bar count
// keeps the horizon in screen units, so the same window reads the same way at
// every interval.
export const volatilityWindows = { '5 bars': 5, '10 bars': 10, '20 bars': 20, '60 bars': 60 } as const
export type VolatilityWindow = keyof typeof volatilityWindows

// One chart sample. A null value breaks a line instead of faking a level.
export type Sample = { at: number; value: number | null }
export type Trace = { vwap: Sample[]; volatility: Sample[] }
export type Overlays = { vwap: boolean; volatility: boolean; window: number }
export type Prints = Int32Array | readonly number[]
// Bar starts in absolute milliseconds and their causal closes in points.
export type Bars = { times: readonly number[]; closes: readonly number[]; interval: number; warmup?: readonly number[] }

const stride = 4
const millisecond = 1_000_000
// One ES tick is one price unit in the source data, which is a quarter point.
const tickQuarters = 4
// The VWAP sums are checkpointed every anchorStride prints, so a backward seek
// rebuilds from at most that many prints instead of the whole prefix.
const anchorStride = 2048

// The population deviation of the log returns of consecutive closes inside the
// window, in ticks, so it compares with price spacing without annualizing.
// Fewer than two returns reports no value.
export function realizedVolatility(closes: readonly number[], end: number, window: number): number | null {
  const last = closes[end]
  if (!(last > 0)) return null
  let sum = 0, squares = 0, returns = 0
  for (let index = Math.max(1, end - window + 2); index <= end; index++) {
    const ratio = closes[index] / closes[index - 1]
    if (!(ratio > 0)) continue
    const value = Math.log(ratio)
    sum += value
    squares += value * value
    ++returns
  }
  if (returns < 2) return null
  const mean = sum / returns
  return Math.sqrt(Math.max(0, squares / returns - mean * mean)) * last * tickQuarters
}

export class Indicators {
  private readonly prints: Prints
  private readonly open: number
  // The sums cover the first count prints only, so the clock cannot read ahead.
  private count = 0
  private tqSize = 0
  private size = 0
  // One checkpoint per stride boundary, kept in its own slot, so a walk back
  // and forth never stores a duplicate and the seek bound holds.
  private readonly anchors: ({ count: number; tqSize: number; size: number } | undefined)[] = []
  // A reading depends on nothing but the count of prints it covers, so the
  // count is the key and two instants in one millisecond never share a value.
  private readings = new Map<number, number | null>()
  private latest?: { stop: number; value: number | null }

  constructor(prints: Prints, open: number) {
    this.prints = prints
    this.open = open
  }

  // The count of prints before one exclusive nanosecond bound, never past the
  // count of prints the frame has processed.
  private prefix(bound: number, limit: number) {
    let low = 0, high = Math.min(Math.floor(limit), this.prints.length / stride)
    while (low < high) {
      const middle = (low + high) >> 1
      const print = middle * stride
      if (this.prints[print] * millisecond + this.prints[print + 3] < bound) low = middle + 1
      else high = middle
    }
    return low
  }

  // Forward play adds the new prints only.
  private advance(stop: number) {
    while (this.count < stop) {
      const print = this.count * stride
      this.tqSize += this.prints[print + 1] * this.prints[print + 2]
      this.size += this.prints[print + 2]
      ++this.count
      if (this.count % anchorStride) continue
      this.anchors[this.count / anchorStride - 1] = { count: this.count, tqSize: this.tqSize, size: this.size }
    }
  }

  // A backward seek drops every print after the nearest earlier checkpoint, so
  // no sum can keep a print from beyond the new playhead.
  private rewind(stop: number) {
    const base = Math.floor(stop / anchorStride) * anchorStride
    const anchor = base ? this.anchors[base / anchorStride - 1] : undefined
    this.count = anchor?.count ?? 0
    this.tqSize = anchor?.tqSize ?? 0
    this.size = anchor?.size ?? 0
  }

  // Move the prefix totals to one print count, forward or backward.
  private move(stop: number) {
    if (stop < this.count) this.rewind(stop)
    this.advance(stop)
  }

  private reading(stop: number): number | null {
    if (this.latest?.stop === stop) return this.latest.value
    const held = this.readings.get(stop)
    if (held !== undefined) return held
    this.move(stop)
    return this.size ? this.tqSize / this.size / tickQuarters : null
  }

  private startCount(ms: number, limit: number) {
    return this.prefix((ms - this.open) * millisecond + 1, limit)
  }

  at(ms: number, limit = Infinity): number | null {
    return this.reading(this.startCount(ms, limit))
  }

  private cursor(playhead: number, limit: number): number | null {
    const stop = this.prefix((playhead + 1 - this.open) * millisecond, limit)
    const value = this.reading(stop)
    this.latest = { stop, value }
    return value
  }

  // Samples for the causal bar starts and the cursor. Nothing later than the
  // cursor is returned, a toggle that is off costs no work, and every reading
  // comes from the bars and prints of this draw, so an interval or a window
  // change can never inherit a stale value.
  trace(bars: Bars, playhead: number, limit: number, overlays: Overlays): Trace {
    const trace: Trace = { vwap: [], volatility: [] }
    if (!overlays.vwap && !overlays.volatility) return trace
    const { times, closes, interval, warmup = [] } = bars
    let started = 0
    while (started < times.length && times[started] <= playhead) ++started
    if (overlays.vwap) {
      // Retain only the visible historical prefixes and one cursor reading.
      const visible = new Map<number, number | null>()
      for (let i = 0; i < started && times[i] < playhead; i++) {
        const stop = this.startCount(times[i], limit)
        const value = this.reading(stop)
        visible.set(stop, value)
        trace.vwap.push({ at: times[i], value })
      }
      trace.vwap.push({ at: playhead, value: this.cursor(playhead, limit) })
      this.readings = visible
    }
    if (overlays.volatility && started) {
      const history = [...warmup, ...closes]
      for (let i = 0; i < started; i++) {
        const at = times[i] + interval
        if (at >= playhead) break
        trace.volatility.push({ at, value: realizedVolatility(history, warmup.length + i, overlays.window) })
      }
      trace.volatility.push({ at: playhead,
        value: realizedVolatility(history, warmup.length + started - 1, overlays.window) })
    }
    return trace
  }
}
