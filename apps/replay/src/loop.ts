import { clamp, type Bounds } from './navigation.ts'

// A loop range marks two instants of the loaded day's clock in nanoseconds from
// the session open, which is the exact clock that the wick bars use. Either end
// may be unset while the transport still has to mark it. The whole range is
// transient: no part of it is saved.
export type Range = { begin: number; end: number }
export type Loop = { begin?: number; end?: number; active: boolean }

export const noLoop: Loop = { active: false }

// One check states the whole range: the marks that are set, the range that can
// play, and the reason that it cannot. The transport reads its own marks, its
// refusal and its readout from this one result, so the three never disagree.
export type Checked = { begin?: number; end?: number; range?: Range; refusal?: string }

export function check({ begin, end }: Loop, [from, to]: Bounds): Checked {
  const marks = { begin, end }
  if (begin === undefined || end === undefined) return marks
  // A start at or after its end gives the wrap no direction, so it is refused.
  if (!(begin < end)) return { ...marks, refusal: 'Loop start must be before its end.' }
  // Both ends must lie inside the active bounds, or a wrap has nowhere to land.
  if (begin < from || end > to) return { ...marks, refusal: 'Loop range is outside the active bounds.' }
  return { ...marks, range: { begin, end } }
}

// One bar of the active interval from the playhead: the next boundary of the
// interval forward, or the boundary below it backward. A loop range wraps at its
// own ends, and without one the step clamps to the session bounds instead. The
// boundary arithmetic stays on whole nanoseconds, so a step never carries the
// sub-millisecond remainder of the cursor that it started from.
export function step(at: number, direction: -1 | 1, interval: number, bounds: Bounds, range?: Range) {
  const base = at - at % interval
  const next = direction === 1 ? base + interval : (base === at ? at - interval : base)
  if (range && (direction === 1 ? next > range.end : next < range.begin)) {
    return clamp(direction === 1 ? range.begin : range.end, bounds)
  }
  return clamp(next, bounds)
}

// The spanned duration of the range: seconds alone under a minute, then minutes
// and seconds, so a long range keeps the same reading as a short one.
export function duration({ begin, end }: Range) {
  const seconds = (end - begin) / 1e9
  return seconds < 60 ? `${seconds.toFixed(3)} s`
    : `${Math.floor(seconds / 60)}:${(seconds % 60).toFixed(3).padStart(6, '0')}`
}
