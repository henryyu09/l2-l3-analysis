// Session and regime bands for the wick chart. Pure logic only: no DOM and no
// chart imports, so node --test can import this module directly.
type Span = { start: number; end: number; regime: string }
type Boundary = { at: number; kind: 'Open' | 'Settlement' | 'Close' }
export type View = { from: number; to: number }
// One regime change: elapsed seconds from the session open and the regime name.
export type Change = readonly [number, string | null]

const zone = 'America/Chicago'
const clock = new Intl.DateTimeFormat('en-US', {
  timeZone: zone, hourCycle: 'h23', year: 'numeric', month: '2-digit',
  day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit',
})
// A trading day opens at 17:00 Chicago time on the prior date. Equity index
// futures settle on the 14:59:30 to 15:00:00 CT settlement period and stop
// trading at 16:00 CT, before the daily maintenance break.
const openHour = 17
const settlementHour = 15
const closeHour = 16

// Zone offset at one instant, in milliseconds.
function offset(ms: number) {
  const at = Math.floor(ms / 1000) * 1000
  const parts = clock.formatToParts(at)
  const part = (type: string) => Number(parts.find(p => p.type === type)!.value)
  const wall = Date.UTC(part('year'), part('month') - 1, part('day'), part('hour'), part('minute'), part('second'))
  return wall - at
}

// UTC milliseconds of one Chicago wall clock time. The second pass settles the
// daylight saving offset, because the first guess can land in the other one.
function zoned(year: number, month: number, day: number, hour: number) {
  const wall = Date.UTC(year, month - 1, day, hour)
  const guess = wall - offset(wall)
  return wall - offset(guess)
}

function tradingDate(date: string) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(date)
  if (!match) return
  const [year, month, day] = match.slice(1).map(Number)
  const first = new Date(Date.UTC(year, month - 1, day))
  if (first.getUTCFullYear() !== year || first.getUTCMonth() !== month - 1 || first.getUTCDate() !== day) return
  return { year, month, day, weekday: first.getUTCDay() }
}

type Bounds = { open: number; settlement: number; close: number }

// True session instants for one trading date. Sunday is not a trading date
// label, because the Monday session opens on Sunday evening in Chicago time.
// The weekend carries no session at all.
function bounds(date: string): Bounds | undefined {
  const day = tradingDate(date)
  if (!day || day.weekday === 0 || day.weekday === 6) return
  const prior = new Date(Date.UTC(day.year, day.month - 1, day.day) - 86400000)
  return {
    open: zoned(prior.getUTCFullYear(), prior.getUTCMonth() + 1, prior.getUTCDate(), openHour),
    settlement: zoned(day.year, day.month, day.day, settlementHour),
    close: zoned(day.year, day.month, day.day, closeHour),
  }
}

// The layers repaint many times per second for one loaded day, so the last
// date keeps its instants and a repaint formats no zone offsets.
let loadedDate: string | undefined
let loadedBounds: Bounds | undefined

export function sessionBounds(date: string) {
  if (date !== loadedDate) {
    loadedDate = date
    loadedBounds = bounds(date)
  }
  return loadedBounds
}

// Boundaries inside the visible range that the playhead has already reached.
export function sessionMarks(date: string, view: View, playhead: number, show: boolean): Boundary[] {
  const marks: Boundary[] = []
  if (!show) return marks
  const bounds = sessionBounds(date)
  if (!bounds) return marks
  const limit = Math.min(view.to, playhead)
  const { open, settlement, close } = bounds
  const inside = (at: number) => at >= view.from && at <= limit
  if (inside(open)) marks.push({ at: open, kind: 'Open' })
  if (inside(settlement)) marks.push({ at: settlement, kind: 'Settlement' })
  if (inside(close)) marks.push({ at: close, kind: 'Close' })
  return marks
}

// Merged regime spans for one day, clipped to the visible range and the
// playhead. Consecutive equal regimes join, a missing regime ends a span.
export function regimeSpans(changes: readonly Change[], startMs: number, view: View, playhead: number, show: boolean) {
  const spans: Span[] = []
  if (!show) return spans
  const limit = Math.min(view.to, playhead)
  if (limit < view.from) return spans
  changes.forEach(([seconds, named], i) => {
    // A regime the exporter could not assign leaves a gap, so it never smooths.
    if (!named || named === 'unassigned') return
    const start = startMs + Math.round(seconds * 1000)
    const next = changes[i + 1]
    const end = next ? startMs + Math.round(next[0] * 1000) : Infinity
    if (end <= view.from || start > limit) return
    const span = { start: Math.max(start, view.from), end: Math.min(end, limit), regime: named }
    if (span.end <= span.start) return
    const last = spans.at(-1)
    if (last && last.end === span.start && last.regime === span.regime) last.end = span.end
    else spans.push(span)
  })
  return spans
}
