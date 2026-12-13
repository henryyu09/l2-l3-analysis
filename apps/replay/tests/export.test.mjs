import test from 'node:test'
import assert from 'node:assert/strict'
import { csvHeader, csvValue, exportCsv, exportJson, exportName, screenshotName, selected,
  sliceHeader, sliceName, slicePages, sliceRequest, utc, utcClock } from '../src/export.ts'
import { sliceDocument } from '../src/slice.ts'
import { execFileSync } from 'node:child_process'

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

const sliceRows = [
  { index: 7, ns: '1741699200120000000', bar_ns: '1741699200000000000', side: 'BID', price: 22450,
    ahead: 4, spread: 1, bid: 6, ask: 7, regime: 'mid', fill_probability: 0.25,
    raw: [0.3, 0.5, null], calibrated: [0.25, 0.55, 0.2], fill: 1, adverse: 0 },
  { index: 8, ns: '1741699200220000000', bar_ns: '1741699200000000000', side: 'ASK', price: 22453,
    ahead: null, spread: 1, bid: 6, ask: 7, regime: '=mid, "x"', fill_probability: null,
    raw: [null, null, null], calibrated: [null, null, null], fill: null, adverse: null },
]

test('slice CSV has one header row and one escaped row per spawn', () => {
  const text = serialize('csv', sliceRows)
  const lines = text.trimEnd().split('\n')
  assert.equal(lines.length, 3)
  assert.equal(lines[0], sliceHeader)
  assert.equal(lines[0].split(',').length, 19)
  assert.equal(lines[1], 'bear,2025-03-11,7,1741699200120000000,2025-03-11T13:20:00.120000000Z,'
    + '1741699200000000000,2025-03-11T13:20:00.000000000Z,BID,22450,4,1,6,7,mid,0.25,'
    + '"[0.3,0.5,null]","[0.25,0.55,0.2]",1,0')
  // A regime that a spreadsheet would run as a formula stays quoted text, and an
  // absent queue depth, probability or label stays an empty cell.
  assert.equal(lines[2], 'bear,2025-03-11,8,1741699200220000000,2025-03-11T13:20:00.220000000Z,'
    + '1741699200000000000,2025-03-11T13:20:00.000000000Z,ASK,22453,,1,6,7,'
    + '"\'=mid, ""x""",,"[null,null,null]","[null,null,null]",,')
})

function serialize(format, rows) {
  const pages = slicePages(day, format)
  return pages.head() + pages.page(rows) + pages.tail()
}

test('independent sidecar exports produce identical CSV and JSON bytes', async () => {
  function sidecar() {
    return execFileSync(process.env.REPLAY_PYTHON || '.venv/bin/python', ['-c', `
import json
from apps.replay.tests.test_report import Clock, replay, NS
clock = Clock(replay(at=3))
for page in clock.slice_pages('bear:2025-03-11', 0, 2 * NS, 'BOTH', 'both', False):
    print(json.dumps(page))
`], { cwd: '../..', encoding: 'utf8' })
  }
  const first = sidecar(), second = sidecar()
  for (const format of ['csv', 'json']) {
    const a = await Array.fromAsync(sliceDocument([first], day, format))
    const b = await Array.fromAsync(sliceDocument([second.slice(0, 17), second.slice(17)], day, format))
    assert.deepEqual(a, b)
    const text = a.slice(1).join('')
    assert.equal(format === 'csv' ? text.trimEnd().split('\n').length - 1 : JSON.parse(text).length, 8)
  }
})

test('slice JSON is an array with one stable key order per row', () => {
  const text = serialize('json', sliceRows)
  assert.ok(text.endsWith('\n'))
  const rows = JSON.parse(text)
  assert.equal(rows.length, 2)
  assert.deepEqual(Object.keys(rows[0]), ['dataset', 'date', 'index', 'ns', 'utc', 'bar_ns', 'bar_utc',
    'side', 'price', 'ahead', 'spread', 'bid', 'ask', 'regime', 'fill_probability', 'raw', 'calibrated',
    'fill', 'adverse'])
  assert.deepEqual(rows[0].raw, [0.3, 0.5, null])
  assert.equal(rows[0].bar_utc, '2025-03-11T13:20:00.000000000Z')
  assert.equal(rows[1].ahead, null)
  assert.equal(rows[1].fill, null)
})

test('an empty slice and a one row slice still write their headers', () => {
  assert.equal(serialize('csv', []), sliceHeader + '\n')
  assert.equal(serialize('json', []), '[]\n')
  const one = serialize('csv', [sliceRows[0]]).trimEnd().split('\n')
  assert.equal(one.length, 2)
  assert.equal(one[0], sliceHeader)
  assert.equal(JSON.parse(serialize('json', [sliceRows[0]])).length, 1)
})

test('page boundaries and empty pages do not change the document', () => {
  const rows = [...sliceRows, ...sliceRows]
  for (const format of ['csv', 'json']) {
    const whole = serialize(format, rows)
    const pages = slicePages(day, format)
    assert.equal(pages.head() + pages.page(rows.slice(0, 2)) + pages.page(rows.slice(2)) + pages.tail(), whole)
    // A page without rows adds no bytes and no stray JSON separator.
    const split = slicePages(day, format)
    assert.equal(split.head() + split.page([]) + split.page(rows.slice(0, 1)) + split.page([]) +
      split.page(rows.slice(1)) + split.page([]) + split.tail(), whole)
    // An empty slice still writes its header row, or its empty array.
    const none = slicePages(day, format)
    assert.equal(none.head() + none.page([]) + none.tail(), format === 'csv' ? sliceHeader + '\n' : '[]\n')
  }
})

test('cancelling at the save dialog closes the sidecar stream', async () => {
  const page = JSON.stringify({ start: ns, end: ns, next: 1, rows: sliceRows }) + '\n'
  let closed = false
  async function* chunks() {
    try {
      yield page
      assert.fail('read a page after cancellation')
    } finally {
      closed = true
    }
  }
  const document = sliceDocument(chunks(), day, 'csv')
  assert.equal((await document.next()).value, sliceName(day, 'csv', ns, ns))
  await document.return()
  assert.ok(closed)
})

test('a truncated stream cannot close a slice document', async () => {
  const page = JSON.stringify({ start: ns, end: ns, next: 1, rows: sliceRows }) + '\n'
  await assert.rejects(Array.fromAsync(sliceDocument([page], day, 'json')), /Incomplete day slice/)
})

test('slice names carry both bounds, the dataset, the date and the kind', () => {
  assert.equal(sliceName(day, 'csv', '1741699200000000000', '1741699200123456789'),
    'bear-2025-03-11-13-20-00.000000000-13-20-00.123456789-slice.csv')
  assert.equal(sliceName(day, 'json', '1741699200000000000', '1741699200123456789'),
    'bear-2025-03-11-13-20-00.000000000-13-20-00.123456789-slice.json')
})

test('a slice request carries the active side and probability filters', () => {
  assert.deepEqual(sliceRequest(0, 10, 'Bid', 'Raw', false),
    { start: 0, end: 10, side: 'BID', probability: 'raw', whole: false })
  assert.equal(sliceRequest(0, 10, 'Ask', 'Calibrated', false).side, 'ASK')
  assert.equal(sliceRequest(0, 10, 'Both', 'Both', true).side, 'BOTH')
  assert.equal(sliceRequest(0, 10, 'Both', 'Both', true).probability, 'both')
  assert.equal(sliceRequest(0, 10, 'Both', 'Calibrated', true).probability, 'calibrated')
  // The whole-day switch travels to the sidecar, which owns the cursor clamp.
  assert.deepEqual(sliceRequest(0, 900, 'Both', 'Both', false),
    { start: 0, end: 900, side: 'BOTH', probability: 'both', whole: false })
  assert.equal(sliceRequest(0, 900, 'Both', 'Both', true).whole, true)
})

test('names stay unique for cursors one nanosecond apart', () => {
  const next = '1741699200123456790'
  assert.notEqual(screenshotName(day, next), screenshotName(day, ns))
  assert.notEqual(exportName(day, 'spawn', 'json', next), exportName(day, 'spawn', 'json', ns))
})
