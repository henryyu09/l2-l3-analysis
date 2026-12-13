// Cache manager vocabulary: what the sidecar reports per day, and the two pure
// formatters that the manager and the day browser share.

export type Artifact = { kind: string; bytes: number; modified: string }
export type CacheDay = {
  id: string; dataset: string; date: string; bytes: number; artifacts: Artifact[]; rebuildable: boolean
}
export type CacheDataset = { id: string; bytes: number; days: CacheDay[] }
export type CacheReport = { total: number; datasets: CacheDataset[] }
export type GapRange = { start: string; end: string }
export type Coverage = {
  id: string; gaps: number; total: number; largest: GapRange | null; missing: GapRange[]; covered: number | null
}
export type CoverageReport = { days: Coverage[] }
export type CacheAction = 'clear' | 'rebuild'

const units = ['B', 'KB', 'MB', 'GB', 'TB']

// Sizes are file sizes, so the units keep the binary step but state it plainly.
// A value that rounds up to the next step moves there, so no size reads 1024 KB
// beside the 1.0 MB that holds the same bytes.
const shown = (value: number) => value < 10 ? value.toFixed(1) : String(Math.round(value))

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 1) return '0 B'
  let value = bytes, unit = 0
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024
    unit += 1
  }
  while (unit < units.length - 1 && Number(shown(value)) >= 1024) {
    value /= 1024
    unit += 1
  }
  return `${unit ? shown(value) : Math.round(value)} ${units[unit]}`
}

// Gap durations run from part of a second to most of a session, so tenths stay
// below a minute and minutes take over from there. Each unit reads from one
// rounding of the stored seconds, so no value rounds twice.
export function formatDuration(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return '0 s'
  const tenths = Math.round(seconds * 10)
  if (tenths < 1) return '0 s'
  if (tenths < 600) return `${(tenths / 10).toFixed(1)} s`
  const total = Math.round(seconds)
  const hours = Math.floor(total / 3600), minutes = Math.floor((total % 3600) / 60), rest = total % 60
  return hours
    ? `${hours}h ${String(minutes).padStart(2, '0')}m`
    : `${minutes}m ${String(rest).padStart(2, '0')}s`
}

// The manager opens on the newest day, because the day that was just used is the
// one whose cache is usually in question. A tie keeps a stable id order.
export function byNewest<T extends { id: string; date: string }>(days: readonly T[]): T[] {
  return [...days].sort((a, b) => b.date.localeCompare(a.date) || a.id.localeCompare(b.id))
}
