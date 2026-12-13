import test from 'node:test'
import assert from 'node:assert/strict'
import { csvHeader, csvValue, exportCsv, exportJson, exportName, screenshotName, selected, utc, utcClock } from '../src/export.ts'

const day = { dataset: 'bear', date: '2025-03-11' }
const ns = '1741699200123456789'
const spawn = { index: 7, ns: '1741699199000000000', side: 'ASK', status: 'Open, "held"', price: 22453,
  ahead: 3, spread: 1, bid: 4, ask: 6, regime: 'high', raw: [0.1, 0.25, null], calibrated: [0.2, 0.3, 0.05] }
const event = { index: 9, ns: '1741699200000000000', action: 'T', side: 'B', price: 22450, size: 2, order: 'A-1', flags: 128 }
const selection = { pinned: true, source: 'spawn', ns, spawn, event }

test('the selection picks the pinned spawn or the chosen event', () => {
  assert.equal(selected(selection).kind, 'spawn')
  assert.equal(selected({ ...selection, source: 'event' }).kind, 'event')
  assert.equal(selected({ ...selection, pinned: false, source: 'time', spawn: null }).kind, 'event')
  assert.equal(selected({ ...selection, event: null }).kind, 'spawn')
  assert.equal(selected({ ...selection, event: null, spawn: null }), undefined)
  assert.equal(selected(null), undefined)
})

test('JSON export is stable, ordered and carries the exact arrays', () => {
  const text = exportJson(day, { kind: 'spawn', record: spawn }, ns)
  assert.equal(text, exportJson(day, { kind: 'spawn', record: { ...spawn } }, ns))
  assert.ok(text.endsWith('\n'))
  const data = JSON.parse(text)
  assert.deepEqual(Object.keys(data), ['dataset', 'date', 'cursor_ns', 'cursor_utc', 'kind', 'spawn'])
  assert.deepEqual(Object.keys(data.spawn), ['index', 'ns', 'side', 'status', 'price', 'ahead', 'spread', 'bid', 'ask', 'regime', 'raw', 'calibrated'])
  assert.deepEqual(data.spawn.raw, [0.1, 0.25, null])
  assert.deepEqual(data.spawn.calibrated, [0.2, 0.3, 0.05])
  assert.equal(data.cursor_utc, '2025-03-11T13:20:00.123456789Z')
  const ticks = JSON.parse(exportJson(day, { kind: 'event', record: event }, ns))
  assert.deepEqual(Object.keys(ticks.event), ['index', 'ns', 'action', 'side', 'price', 'size', 'order', 'flags'])
  assert.equal(ticks.event.action, 'T')
})

test('CSV has a header row and one escaped row per selection', () => {
  const lines = exportCsv(day, { kind: 'spawn', record: spawn }, ns).trimEnd().split('\n')
  assert.equal(lines.length, 2)
  assert.equal(lines[0], csvHeader)
  assert.equal(lines[0].split(',').length, 21)
  assert.match(lines[1], /^spawn,bear,2025-03-11,1741699200123456789,2025-03-11T13:20:00.123456789Z,7,/)
  assert.match(lines[1], /"Open, ""held"""/)
  assert.match(lines[1], /"\[0\.1,0\.25,null\]"/)
  assert.match(lines[1], /"\[0\.2,0\.3,0\.05\]"/)
  const tick = exportCsv(day, { kind: 'event', record: event }, ns).trimEnd().split('\n')[1]
  assert.match(tick, /,9,1741699200000000000,B,22450,,,,,,,T,2,A-1,128,,$/)
})

test('CSV quotes commas, quotes and line breaks', () => {
  assert.equal(csvValue('Open, "held"'), '"Open, ""held"""')
  assert.equal(csvValue('line\nbreak'), '"line\nbreak"')
  assert.equal(csvValue(null), '')
  assert.equal(csvValue(undefined), '')
  assert.equal(csvValue(0), '0')
  assert.equal(csvValue('plain'), 'plain')
})

test('CSV neutralizes values a spreadsheet would run as a formula', () => {
  assert.equal(csvValue('=1+1'), "'=1+1")
  assert.equal(csvValue('@SUM'), "'@SUM")
  assert.equal(csvValue('+1'), "'+1")
  assert.equal(csvValue('-cmd'), "'-cmd")
  assert.equal(csvValue('=SUM(A1,"x")'), '"\'=SUM(A1,""x"")"')
  assert.equal(csvValue(-5), '-5')
  assert.equal(csvValue(5), '5')
  const row = exportCsv(day, { kind: 'event', record: { ...event, order: '=HYPERLINK("x")' } }, ns).trimEnd().split('\n')[1]
  assert.match(row, /"'=HYPERLINK\(""x""\)"/)
})

test('default names carry dataset, date, cursor time and kind', () => {
  assert.equal(utc(ns), '2025-03-11T13:20:00.123456789Z')
  assert.equal(utcClock(ns), '13:20:00.123456789')
  assert.equal(exportName(day, 'spawn', 'json', ns), 'bear-2025-03-11-13-20-00.123456789-spawn.json')
  assert.equal(exportName(day, 'event', 'csv', ns), 'bear-2025-03-11-13-20-00.123456789-event.csv')
  assert.equal(screenshotName(day, ns), 'bear-2025-03-11-13-20-00.123456789.png')
})

test('names stay unique for cursors one nanosecond apart', () => {
  const next = '1741699200123456790'
  assert.notEqual(screenshotName(day, next), screenshotName(day, ns))
  assert.notEqual(exportName(day, 'spawn', 'json', next), exportName(day, 'spawn', 'json', ns))
})
