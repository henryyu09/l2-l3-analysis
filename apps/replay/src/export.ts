import type { Selection } from './plots'

export type ExportFormat = 'json' | 'csv'
export type DayStamp = { dataset: string; date: string }
export type Spawn = NonNullable<Selection['spawn']>
export type Event = NonNullable<Selection['event']>
export type ExportTarget =
  | { kind: 'spawn'; record: Spawn }
  | { kind: 'event'; record: Event }

export const csvHeader = 'kind,dataset,date,cursor_ns,cursor_utc,index,ns,side,price,status,ahead,spread,bid,ask,regime,action,size,order,flags,raw,calibrated'

export function selected(selection?: Selection | null): ExportTarget | undefined {
  if (!selection) return
  if (selection.spawn && (selection.source === 'spawn' || !selection.event)) return { kind: 'spawn', record: selection.spawn }
  if (selection.event) return { kind: 'event', record: selection.event }
  if (selection.spawn) return { kind: 'spawn', record: selection.spawn }
}

export function utc(ns: string) {
  const digits = ns.padStart(19, '0').slice(-19)
  const seconds = Number(digits.slice(0, -9))
  return `${new Date(seconds * 1000).toISOString().slice(0, 19)}.${digits.slice(-9)}Z`
}

// Exact clock with all nine fractional digits, so cursors one nanosecond apart differ.
export function utcClock(ns: string) {
  return utc(ns).slice(11, 29)
}

function filenameTime(ns: string) {
  return utcClock(ns).replaceAll(':', '-')
}

export function exportName(day: DayStamp, kind: ExportTarget['kind'], format: ExportFormat, ns: string) {
  return `${day.dataset}-${day.date}-${filenameTime(ns)}-${kind}.${format}`
}

export function screenshotName(day: DayStamp, ns: string) {
  return `${day.dataset}-${day.date}-${filenameTime(ns)}.png`
}

export function exportJson(day: DayStamp, target: ExportTarget, ns: string) {
  const record = target.kind === 'spawn' ? {
    index: target.record.index, ns: target.record.ns, side: target.record.side, status: target.record.status,
    price: target.record.price, ahead: target.record.ahead, spread: target.record.spread,
    bid: target.record.bid, ask: target.record.ask, regime: target.record.regime,
    raw: target.record.raw, calibrated: target.record.calibrated,
  } : {
    index: target.record.index, ns: target.record.ns, action: target.record.action, side: target.record.side,
    price: target.record.price, size: target.record.size, order: target.record.order, flags: target.record.flags,
  }
  return JSON.stringify({
    dataset: day.dataset, date: day.date, cursor_ns: ns, cursor_utc: utc(ns),
    kind: target.kind, [target.kind]: record,
  }, null, 2) + '\n'
}

// A leading formula character would execute in a spreadsheet, so mark the cell as text.
export function csvValue(value: unknown) {
  if (value == null) return ''
  const text = String(value)
  const safe = typeof value === 'string' && /^[=+\-@\t\r]/.test(text) ? `'${text}` : text
  return /[",\n\r]/.test(safe) ? `"${safe.replaceAll('"', '""')}"` : safe
}

function cells(day: DayStamp, target: ExportTarget, ns: string) {
  const common = [target.kind, day.dataset, day.date, ns, utc(ns)]
  if (target.kind === 'spawn') {
    const r = target.record
    return [...common, r.index, r.ns, r.side, r.price, r.status, r.ahead, r.spread, r.bid, r.ask, r.regime,
      null, null, null, null, JSON.stringify(r.raw), JSON.stringify(r.calibrated)]
  }
  const r = target.record
  return [...common, r.index, r.ns, r.side, r.price, null, null, null, null, null, null,
    r.action, r.size, r.order, r.flags, null, null]
}

export function exportCsv(day: DayStamp, target: ExportTarget, ns: string) {
  return [csvHeader, cells(day, target, ns).map(csvValue).join(',')].join('\n') + '\n'
}
