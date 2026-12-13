// Multi-day overlay geometry for the wick chart. Pure logic only: no DOM and no
// chart imports, so node --test can import this module directly.
//
// The overlay is one earlier session drawn as a single close line. Each day is
// measured from its own session open, so two sessions of different price and
// length compare by shape. The loaded day keeps its own candles and its own
// price axis, and an overlay change maps onto the loaded day's open price.

// The last print's nanoseconds since the overlay open and its fractional price change.
export type OverlayBar = readonly [atNs: number, change: number]
export type OverlaySeries = { day: string; date: string; bars: readonly OverlayBar[] }
export type OverlayDay = { id: string; dataset: string; date: string; converted: boolean }
// The loaded day's chart bars as nanoseconds from its own open, and its own
// open price, which the overlay change is measured against.
export type OverlayView = { base: number; bars: readonly number[] }
// One drawn point: the chart bar it lands on and its price on the loaded axis.
// The final close of a shorter overlay day lands between two bars, so its bar is
// a fraction of the gap between them.
export type OverlayStep = { bar: number; price: number }

// A quiet ink, kept apart from the candle, band and indicator colours.
export const overlayInk = '#8a9bb2'

// The picker offers only earlier prepared days of the same dataset, nearest
// first. A later day would show data that the loaded day has not reached, so it
// never reaches the chart.
export function overlayDays(days: readonly OverlayDay[], loaded: OverlayDay) {
  return days.filter(day => day.converted && day.dataset === loaded.dataset && day.date < loaded.date)
    .sort((a, b) => b.date.localeCompare(a.date))
}

// A saved choice stands only while the picker still offers that day, so a day
// that left the inventory falls back to none alone.
export function overlayPick(candidates: readonly OverlayDay[], id: string) {
  return candidates.some(day => day.id === id) ? id : ''
}

// The single legend line states the normalization, so no other label has to.
export function overlayLegend(series: OverlaySeries | undefined, show: boolean) {
  return show && series ? `${series.date} \u00b7 % change from open` : ''
}

// The last instant the overlay draws, in nanoseconds from the loaded open: its
// own last bar close, never past the given limit. A shorter overlay day ends
// there, so it never runs into the loaded day's empty tail.
export function overlayEnd(series: OverlaySeries | undefined, limit: number) {
  const last = series?.bars.at(-1)?.[0]
  return last == null ? 0 : Math.min(limit, last)
}

// The first bar after one instant, so a window late in the session starts its
// walk at the window instead of at the session open.
function firstAfter(bars: readonly OverlayBar[], at: number) {
  let low = 0, high = bars.length
  while (low < high) {
    const middle = (low + high) >> 1
    if (bars[middle][0] <= at) low = middle + 1
    else high = middle
  }
  return low
}

// The overlay at each chart bar, on the loaded day's own price axis. A bar
// takes the close of the last overlay bar at or before its own elapsed instant,
// so the line reads the second day at the same time since its open. Off, a day
// without a stored print and a loaded day without an open all draw nothing.
export function overlaySteps(series: OverlaySeries | undefined, view: OverlayView, show: boolean): OverlayStep[] {
  const steps: OverlayStep[] = []
  if (!show || !series?.bars.length || !(view.base > 0) || !view.bars.length) return steps
  const close = series.bars[series.bars.length - 1]
  const end = overlayEnd(series, view.bars[view.bars.length - 1])
  let cursor = firstAfter(series.bars, view.bars[0])
  let change = cursor > 0 ? series.bars[cursor - 1][1] : undefined
  let last = -1
  for (const [bar, at] of view.bars.entries()) {
    if (at > end) break
    last = bar
    while (cursor < series.bars.length && series.bars[cursor][0] <= at) {
      change = series.bars[cursor][1]
      cursor += 1
    }
    if (change == null) continue
    steps.push({ bar, price: view.base * (1 + change) })
  }
  // The overlay's own close can fall between two loaded bars. It then lands on
  // the fraction of the gap that its own offset names, so its final change still
  // draws and the line stops there instead of running into the empty tail.
  const after = view.bars[last + 1]
  if (steps.at(-1)?.bar === last && after != null && end > view.bars[last] && end < after) {
    steps.push({ bar: last + (end - view.bars[last]) / (after - view.bars[last]),
      price: view.base * (1 + close[1]) })
  }
  return steps
}
