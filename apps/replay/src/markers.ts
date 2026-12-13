// Event markers for the wick chart. Pure logic only: no DOM and no chart
// imports, so node --test can import this module directly.
//
// An instant is a whole number of nanoseconds from the session open. A double
// holds that value exactly at session length, and it matches the print archive's
// encoding. The session open is a whole second, so one instant alone gives its
// bar index at every interval the chart offers.
import type { Change, View } from './bands.ts'

export const markerKinds = ['fill', 'toxic', 'large', 'auction', 'regime'] as const
export type MarkerKind = typeof markerKinds[number]
// A marker carries its exact instant, its class, and the print size when the
// class comes from a print, so a dense bar keeps the largest one.
type Marker = { at: number; kind: MarkerKind; size: number; print?: number }
// Prints as the sidecar packs them: milliseconds from the open, price in tick
// quarters, traded size and the nanoseconds inside that millisecond.
type Prints = Int32Array | readonly number[]

// The documented causal large-trade rule: the 99.9th percentile of the print
// sizes at or before the playhead, never below the transport's fixed threshold,
// which also covers the warm-up before a quantile means anything.
export const largeTradeQuantile = 0.999
// The first prints of a session use the transport threshold, because a quantile
// of a prefix this short means nothing.
export const warmupPrints = 2048
// One draw call carries at most this many markers, so a dense window cannot
// stall the frame.
export const markerCap = 240
// A print of this many lots or more leaves the histogram and keeps its exact
// size, so the quantile never reports the last bucket in place of the print.
const ceiling = 511
export const markerRowTop = 3
export const markerRowHeight = 10

export function markerWidth(barSpacing: number) {
  return Math.min(5, Math.max(1, barSpacing - .5))
}

// The chart gives consecutive bars equal width even across trading gaps.
// Append the playhead as a final node only when it extends the last bar.
type MarkerFit = { bars: readonly number[]; barSpacing: number; firstX?: number }
type Projected = Marker & { x: number }

function barOffset(seconds: number, startMs: number) {
  return (Math.round(seconds * 1000) - startMs) * 1e6
}

export function needsTail(latest: number, startMs: number, limit: number) {
  return limit > barOffset(latest, startMs)
}

export function chartOffsets(candles: readonly (readonly number[])[], startMs: number, limit: number) {
  const bars = candles.map(([time]) => barOffset(time, startMs))
  const latest = candles.at(-1)
  if (latest && needsTail(latest[0], startMs, limit)) bars.push(limit)
  return bars
}

function project({ bars, barSpacing, firstX = 0 }: MarkerFit, at: number) {
  let low = 0, high = bars.length
  while (low < high) {
    const middle = (low + high) >> 1
    if (bars[middle] <= at) low = middle + 1
    else high = middle
  }
  const i = Math.max(0, low - 1)
  const fraction = i + 1 < bars.length ? (at - bars[i]) / (bars[i + 1] - bars[i]) : 0
  return firstX + (i + fraction) * barSpacing
}

// The classes the loaded day can produce, whatever its saved toggles say.
type MarkerAvailability = { large: boolean; auctions: boolean; regime: boolean }

// The marker classes that draw, in strip order. A class draws only when its
// toggle is on and the loaded day can produce it, so a saved toggle from another
// day leaves no empty row. The two outcome classes share the Outcome Markers
// toggle.
export function markerRows(display: {
  markers: boolean; largeTrades: boolean; auctions: boolean; regimeChanges: boolean
}, available: MarkerAvailability): MarkerKind[] {
  const rows: MarkerKind[] = []
  if (display.markers) rows.push('fill', 'toxic')
  if (display.largeTrades && available.large) rows.push('large')
  if (display.auctions && available.auctions) rows.push('auction')
  if (display.regimeChanges && available.regime) rows.push('regime')
  return rows
}

// One row is ten pixels, so the strip grows with the classes that are on and
// stays at its two-row height for the outcome pair.
export function markerStripHeight(rows: number) {
  return Math.max(21, markerRowTop + (Math.max(1, rows) - 1) * markerRowHeight + 8)
}

// A class the loaded day cannot produce stays out of the header: a large trade
// needs a print of at least the transport threshold, an auction needs a side-less
// auction print, and a regime marker needs a regime name. An absent field offers
// its toggle, because nothing then proves the class is empty.
export function markerAvailability(frame?: {
  auctions?: readonly number[]; regimeChanges?: readonly Change[]; largeTrade?: number; largestTrade?: number
}): MarkerAvailability {
  const trade = frame?.largestTrade, transport = frame?.largeTrade
  return {
    large: trade == null || transport == null || trade >= transport,
    auctions: !!frame?.auctions?.length,
    regime: !!frame?.regimeChanges?.some(([, regime]) => !!regime && regime !== 'unassigned'),
  }
}

// The visible window as this module measures it: nanoseconds from the open. The
// chart reports its range in epoch milliseconds, and the instant of a marker is
// an offset, so one conversion keeps every comparison in one unit. The window
// never ends before the playhead's exact instant, because the chart reports the
// range truncated to the millisecond and a mark on that instant must still draw.
export function visibleWindow(fromMs: number, toMs: number, startMs: number, limit: number): View {
  return { from: (fromMs - startMs) * 1e6, to: Math.max((toMs - startMs) * 1e6, limit) }
}

// Outcome marks belong to a bar, so their instant stays on the millisecond.
export function outcomeMarkers(bars: readonly (readonly [number, boolean])[], startMs: number, limit: number) {
  const markers: Marker[] = []
  for (const [time, toxic] of bars) {
    const at = barOffset(time, startMs)
    if (at > limit) continue
    markers.push({ at, kind: 'fill', size: 0 })
    if (toxic) markers.push({ at, kind: 'toxic', size: 0 })
  }
  return markers
}

// The sidecar sends one instant per side-less auction trade execution, and the
// pack still keeps a repeated instant once per class.
export function auctionMarkers(instants: readonly number[], limit: number): Marker[] {
  return instants.map(seconds => Math.round(seconds * 1e9)).filter(at => at <= limit)
    .map(at => ({ at, kind: 'auction' as const, size: 0 }))
}

// A regime the exporter could not assign is no change, so it draws no mark.
export function regimeMarkers(changes: readonly Change[], limit: number): Marker[] {
  return changes.filter(([, regime]) => !!regime && regime !== 'unassigned')
    .map(([seconds]) => Math.round(seconds * 1e9)).filter(at => at <= limit)
    .map(at => ({ at, kind: 'regime' as const, size: 0 }))
}

// Place the largest prints first. Only the same cell and its neighbours can
// contain an overlapping centre, including across a bar boundary.
export function packMarkers(markers: readonly Marker[], view: View, rows: readonly MarkerKind[], fit: MarkerFit) {
  const width = markerWidth(fit.barSpacing)
  const groups: Projected[][] = []
  let total = 0
  for (const kind of rows) {
    const candidates = markers.filter(m => m.kind === kind && m.at >= view.from && m.at <= view.to)
      .sort((a, b) => b.size - a.size || a.at - b.at)
    const cells = new Map<number, Projected>()
    for (const marker of candidates) {
      const x = project(fit, marker.at)
      const cell = Math.floor(x / width)
      if (cells.has(cell) || x - (cells.get(cell - 1)?.x ?? -Infinity) < width ||
        (cells.get(cell + 1)?.x ?? Infinity) - x < width) continue
      cells.set(cell, { ...marker, x })
    }
    if (!cells.size) continue
    groups.push([...cells.values()].sort((a, b) => a.at - b.at))
    total += cells.size
  }
  // Reserve one slot per nonempty class. Apportion the rest from the remaining
  // budget so rounding never loses a class or exceeds the frame cap.
  let left = Math.min(total, markerCap) - groups.length
  let extra = total - groups.length
  return groups.flatMap(group => {
    const share = extra ? Math.round(left * (group.length - 1) / extra) : 0
    left -= share
    extra -= group.length - 1
    return share + 1 === group.length ? group : spread(group, share + 1)
  }).sort((a, b) => a.at - b.at || markerKinds.indexOf(a.kind) - markerKinds.indexOf(b.kind))
}

// A class that must give way keeps an even spread of its own marks, so a window
// still shows its first and last mark rather than one crowded stretch.
function spread(group: readonly Projected[], share: number) {
  const kept: Projected[] = []
  for (let i = 0; i < share; i++) kept.push(group[Math.round(i * (group.length - 1) / Math.max(1, share - 1))])
  return kept
}

// The large-trade class. The threshold comes from the sizes of the prints at or
// before the playhead only, so a later print can never make an earlier one a
// large trade. A histogram of whole lots answers the quantile in one pass, and a
// backward step rebuilds it, because the prefix it covers shrank.
export class LargeTrades {
  private readonly prints: Prints
  private readonly counts = new Uint32Array(ceiling)
  // The prints at or above the last bucket, so the upper tail keeps exact sizes.
  private readonly upper: number[] = []
  private ordered = true
  private count = 0

  constructor(prints: Prints) {
    this.prints = prints
  }

  private get total() {
    return Math.floor(this.prints.length / 4)
  }

  private advance(limit: number) {
    const stop = Math.min(limit, this.total)
    if (stop < this.count) {
      this.counts.fill(0)
      this.upper.length = 0
      this.ordered = true
      this.count = 0
    }
    while (this.count < stop) {
      const size = this.prints[this.count * 4 + 2]
      if (size >= ceiling) {
        this.upper.push(size)
        this.ordered = false
      } else ++this.counts[size > 0 ? size : 0]
      ++this.count
    }
  }

  // The documented quantile of the sizes at or before the playhead, in whole
  // lots, and never below the transport's fixed threshold.
  threshold(limit: number, transport: number) {
    this.advance(limit)
    if (this.count <= warmupPrints) return transport
    const rank = Math.ceil(largeTradeQuantile * this.count)
    let seen = 0
    for (let lot = 0; lot < ceiling; lot++) {
      seen += this.counts[lot]
      if (seen >= rank) return Math.max(transport, lot)
    }
    // The quantile sits in the upper tail, which the histogram does not hold.
    if (!this.ordered) {
      this.upper.sort((a, b) => a - b)
      this.ordered = true
    }
    return Math.max(transport, this.upper[rank - seen - 1])
  }

  // The prints at or before the playhead, inside the visible window, at or above
  // the threshold. A binary search starts the scan at the window instead of the
  // open of the day.
  markers(limit: number, threshold: number, view: View): Marker[] {
    const stop = Math.min(limit, this.total)
    const last = Math.floor(view.to / 1e6)
    const markers: Marker[] = []
    for (let i = this.seek(Math.floor(view.from / 1e6), stop); i < stop; i++) {
      const ms = this.prints[i * 4]
      if (ms > last) break
      const size = this.prints[i * 4 + 2]
      if (size >= threshold) markers.push({ at: ms * 1e6 + this.prints[i * 4 + 3], kind: 'large', size, print: i })
    }
    return markers
  }

  // The first print of the window. Print instants are ordered, so the scan never
  // starts at the open of the session.
  private seek(ms: number, stop: number) {
    let low = 0, high = stop
    while (low < high) {
      const middle = (low + high) >> 1
      if (this.prints[middle * 4] < ms) low = middle + 1
      else high = middle
    }
    return low
  }
}
