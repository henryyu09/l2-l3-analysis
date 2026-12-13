import type { Selection } from './plots'

export type ExportFormat = 'json' | 'csv'
export type DayStamp = { dataset: string; date: string }
export type Spawn = NonNullable<Selection['spawn']>
export type Event = NonNullable<Selection['event']>
export type ExportTarget =
  | { kind: 'spawn'; record: Spawn }
  | { kind: 'event'; record: Event }

// One spawn row of an exported slice. The sidecar resolves the row, its bar
// time, its queue depth and both probability series, so this file only writes
// them out.
export type SliceRow = {
  index: number; ns: string; bar_ns: string; side: string; price: number; ahead: number | null
  spread: number; bid: number; ask: number; regime: string | null
  fill_probability: number | null; raw: (number | null)[]; calibrated: (number | null)[]
  fill: number | null; adverse: number | null
}
export type ExportSide = 'BOTH' | 'BID' | 'ASK'
export type ExportSeries = 'raw' | 'calibrated' | 'both'
export type SliceRequest = {
  start: number; end: number; side: ExportSide; probability: ExportSeries; whole: boolean
}
// A page of one slice: the bounds of the whole slice, the first instant of the
// following page, and the rows of this page alone.
export type Slice = { start: string; end: string; next: number | null; rows: SliceRow[] }

export const csvHeader = 'kind,dataset,date,cursor_ns,cursor_utc,index,ns,side,price,status,ahead,spread,bid,ask,regime,action,size,order,flags,raw,calibrated'
export const sliceHeader = 'dataset,date,index,ns,utc,bar_ns,bar_utc,side,price,ahead,spread,bid,ask,regime,fill_probability,raw,calibrated,fill,adverse'

// The queue side and the probability series of one slice, read from the display
// filters. The caller clamps the end to the playhead, and the sidecar clamps it
// again, so both own the causal bound of an export.
export function sliceSide(queue: string): ExportSide {
  return queue === 'Bid' ? 'BID' : queue === 'Ask' ? 'ASK' : 'BOTH'
}
export function sliceSeries(probability: string): ExportSeries {
  return probability === 'Raw' ? 'raw' : probability === 'Both' ? 'both' : 'calibrated'
}
export function sliceRequest(start: number, end: number, queue: string, probability: string, whole: boolean): SliceRequest {
  return { start, end, side: sliceSide(queue), probability: sliceSeries(probability), whole }
}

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

// A slice name states the range that the export actually covers, so a clamped
// end never reads as the range that was asked for.
export function sliceName(day: DayStamp, format: ExportFormat, start: string, end: string) {
  return `${day.dataset}-${day.date}-${filenameTime(start)}-${filenameTime(end)}-slice.${format}`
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

// One row with one stable key order, so the same slice always writes the same
// bytes.
function sliceRecord(day: DayStamp, row: SliceRow) {
  return { dataset: day.dataset, date: day.date, index: row.index, ns: row.ns, utc: utc(row.ns),
    bar_ns: row.bar_ns, bar_utc: utc(row.bar_ns), side: row.side, price: row.price, ahead: row.ahead,
    spread: row.spread, bid: row.bid, ask: row.ask, regime: row.regime,
    fill_probability: row.fill_probability, raw: row.raw, calibrated: row.calibrated,
    fill: row.fill, adverse: row.adverse }
}

// The rows of one page, joined for the array body. It stays unindented because a
// whole day holds almost a million rows, and indentation would triple the file.
function sliceJsonPage(day: DayStamp, rows: readonly SliceRow[]) {
  return rows.map(row => JSON.stringify(sliceRecord(day, row))).join(',')
}

// One row per line, written the way the header names its columns.
function sliceLine(day: DayStamp, row: SliceRow) {
  return sliceCells(day, row).map(csvValue).join(',')
}

// The rows of one page, one line each, with the newline that the next page
// continues after.
function sliceCsvPage(day: DayStamp, rows: readonly SliceRow[]) {
  return rows.length ? rows.map(row => sliceLine(day, row)).join('\n') + '\n' : ''
}

// A leading formula character would execute in a spreadsheet, so mark the cell as text.
export function csvValue(value: unknown) {
  if (value == null) return ''
  const text = String(value)
  const safe = typeof value === 'string' && /^[=+\-@\t\r]/.test(text) ? `'${text}` : text
  return /[",\n\r]/.test(safe) ? `"${safe.replaceAll('"', '""')}"` : safe
}

// One header row and one written line per record, for both export paths.
function csv(header: string, lines: readonly string[]) {
  return [header, ...lines].join('\n') + '\n'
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
  return csv(csvHeader, [cells(day, target, ns).map(csvValue).join(',')])
}

function sliceCells(day: DayStamp, row: SliceRow) {
  return [day.dataset, day.date, row.index, row.ns, utc(row.ns), row.bar_ns, utc(row.bar_ns),
    row.side, row.price, row.ahead, row.spread, row.bid, row.ask, row.regime,
    row.fill_probability, JSON.stringify(row.raw), JSON.stringify(row.calibrated), row.fill, row.adverse]
}

// One slice document assembled from bounded pages. The head opens the document,
// each page appends its own rows, and the tail closes the array, so a whole day
// never has to become one string on the renderer heap.
export function slicePages(day: DayStamp, format: ExportFormat) {
  let empty = true
  return {
    head: () => format === 'csv' ? sliceHeader + '\n' : '[',
    page(rows: readonly SliceRow[]) {
      const body = format === 'csv' ? sliceCsvPage(day, rows) : sliceJsonPage(day, rows)
      if (format === 'csv' || !body) return body
      const text = empty ? body : `,${body}`
      empty = false
      return text
    },
    tail: () => format === 'csv' ? '' : ']\n',
  }
}
