export type Bounds = [number, number]
export type Targets = [number | null, number | null]

export function clamp(time: number, [begin, end]: Bounds) {
  return Math.max(begin, Math.min(end, time))
}

export function parseTime(input: string, startMs: number, bounds: Bounds) {
  const match = /^(\+?)(\d{1,2}):([0-5]\d)(?::([0-5]\d)(\.\d{1,9})?)?$/.exec(input.trim())
  if (!match || Number(match[2]) > 23) throw Error('Use HH:MM[:SS.fraction] UTC or +HH:MM[:SS.fraction] elapsed.')
  const [, elapsed, h, m, s = '0', fraction = ''] = match
  const seconds = Number(h)*3600 + Number(m)*60 + Number(s)
  const inputNs = seconds * 1e9 + Number(fraction.slice(1).padEnd(9, '0'))
  const dayNs = 86400 * 1e9
  const startNs = (startMs % 86400000) * 1e6
  const timeNs = elapsed ? inputNs : (inputNs - startNs + dayNs) % dayNs
  if (timeNs < Math.round(bounds[0] * 1e9) || timeNs > Math.round(bounds[1] * 1e9)) {
    throw Error('Time is outside the selected range.')
  }
  return timeNs / 1e9
}

export type Bookmark = { id: number; time: number; name: string; note: string }

export function bookmarkTargets(sorted: Bookmark[], now: number, bounds: Bounds): Targets {
  let before: Bookmark | undefined
  for (const b of sorted) {
    if (b.time >= now) break
    if (b.time >= bounds[0]) before = b
  }
  const after = sorted.find(b => b.time > now && b.time <= bounds[1])
  return [before?.time ?? null, after?.time ?? null]
}
