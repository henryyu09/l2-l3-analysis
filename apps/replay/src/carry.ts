// Prior-session reference levels for the wick chart. Pure logic only: no DOM and
// no chart imports, so node --test can import this module directly.
//
// The sidecar sends the POC and the Value Area bounds as integer ticks, so a
// level is the same price at every zoom and never drifts with a float. It
// computes them once, so the profile legend and the carry lines share one
// definition.
export type Levels = { poc: number; vah: number; val: number }
export type PriorLevels = Levels & { date: string }
export type CarryMark = { role: 'POC' | 'VAH' | 'VAL'; ink: string; tick: number; text: string }

// One ink per role, taken from the profile: gold marks the POC and teal marks
// both Value Area bounds, so a carry line introduces no new colour.
export const carryInk = { POC: '#eab866', VAH: '#41dac1', VAL: '#41dac1' } as const
// The lines sit under the candles, so they stay faint and dashed like a
// reference rather than a drawn level.
export const carryAlpha = '80'
// One label chip, in pixels. Two chips stay this far apart at least.
export const carryChip = 14
const roles = [['POC', 'poc'], ['VAH', 'vah'], ['VAL', 'val']] as const

export const carryPrice = (tick: number) => (tick / 4).toFixed(2)

// One label per level, each named for the session it comes from. The toggle off
// and a day without a prior session both produce no marks at all.
export function carryMarks(levels: PriorLevels | null | undefined, show: boolean): CarryMark[] {
  if (!show || !levels) return []
  return roles.map(([role, field]) => ({ role, ink: carryInk[role], tick: levels[field],
    text: `${levels.date} ${role} ${carryPrice(levels[field])}` }))
}

// A reference line covers the visible range up to the playhead and no further, so
// a prior-session level never draws into time the replay has not reached.
export function carryEnd(playhead: number | null, right: number) {
  return Math.max(0, Math.min(right, playhead ?? right))
}

// One chip per level, moved only as far as a neighbouring chip needs and kept
// inside the pane, so two levels a tick apart still read as two labels. A level
// outside the visible price range draws no chip and keeps its line unlabelled.
export function carryLabels(marks: readonly CarryMark[], at: (tick: number) => number | null, bottom: number) {
  const rows = marks.flatMap(mark => {
    const y = at(mark.tick)
    return y == null || y < 0 || y > bottom ? [] : [{ ...mark, y }]
  }).sort((a, b) => a.y - b.y)
  // Each label clamps into the pane on its own, so a level on one edge never
  // pushes another label past the opposite edge. Collisions then resolve
  // downward from the top and, if the group still reaches past the bottom,
  // upward from there.
  const low = carryChip / 2, high = bottom - carryChip / 2
  for (const row of rows) row.y = Math.min(high, Math.max(low, row.y))
  rows.forEach((row, i) => { if (i) row.y = Math.max(row.y, rows[i - 1].y + carryChip) })
  const last = rows.at(-1)
  if (last && last.y > high) {
    last.y = high
    for (let i = rows.length - 2; i >= 0; i--) rows[i].y = Math.min(rows[i].y, rows[i + 1].y - carryChip)
  }
  return rows
}
