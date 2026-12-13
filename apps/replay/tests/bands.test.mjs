import assert from 'node:assert/strict'
import test from 'node:test'
import { loadDisplay, presets } from '../src/display.ts'
import { regimeSpans, sessionBounds, sessionMarks } from '../src/bands.ts'

const utc = (year, month, day, hour) => Date.UTC(year, month - 1, day, hour)
const hour = 3600000

test('session instants follow Chicago wall clock time in both DST offsets', () => {
  // Standard time: 17:00 CT is 23:00 UTC and 16:00 CT is 22:00 UTC.
  assert.deepEqual(sessionBounds('2025-02-26'), {
    open: utc(2025, 2, 25, 23), settlement: utc(2025, 2, 26, 21), close: utc(2025, 2, 26, 22),
  })
  // Daylight time: one hour earlier in UTC for every boundary.
  assert.deepEqual(sessionBounds('2025-03-11'), {
    open: utc(2025, 3, 10, 22), settlement: utc(2025, 3, 11, 20), close: utc(2025, 3, 11, 21),
  })
  // The 2025 transition sits between these two closes, so the gap is 71 hours.
  assert.equal(sessionBounds('2025-03-10').close - sessionBounds('2025-03-07').close, 71 * hour)
  assert.equal(sessionBounds('2025-03-07').close, utc(2025, 3, 7, 22))
  // The autumn transition restores standard time for the Monday close.
  assert.equal(sessionBounds('2024-11-04').close - sessionBounds('2024-11-01').close, 73 * hour)
  assert.equal(sessionBounds('2024-11-04').close, utc(2024, 11, 4, 22))
})

test('Monday opens at the Sunday evening Globex open and settlement sits one hour before the close', () => {
  const monday = sessionBounds('2025-03-10')
  assert.equal(monday.open, utc(2025, 3, 9, 22))
  assert.equal(new Date(monday.open).getUTCDay(), 0)
  for (const date of ['2025-02-26', '2025-03-10', '2025-03-11', '2024-11-04']) {
    const bounds = sessionBounds(date)
    assert.ok(bounds.open < bounds.settlement && bounds.settlement < bounds.close, date)
    assert.equal(bounds.close - bounds.settlement, hour)
    // The session runs 17:00 to 16:00 Chicago time, so it lasts 23 hours.
    assert.equal(bounds.close - bounds.open, 23 * hour)
    assert.equal(bounds.settlement - bounds.open, 22 * hour)
  }
})

test('weekend dates and impossible calendar dates carry no session', () => {
  for (const date of ['2025-03-09', '2025-03-08', '2025-02-30', '2025-2-9', '2025-03-11T00']) {
    assert.equal(sessionBounds(date), undefined, date)
  }
})

test('session marks stay inside the visible range and behind the playhead', () => {
  const bounds = sessionBounds('2025-03-11')
  const day = { from: bounds.open, to: bounds.close }
  assert.deepEqual(sessionMarks('2025-03-11', day, bounds.open + hour, true),
    [{ at: bounds.open, kind: 'Open' }])
  assert.deepEqual(sessionMarks('2025-03-11', day, bounds.settlement, true),
    [{ at: bounds.open, kind: 'Open' }, { at: bounds.settlement, kind: 'Settlement' }])
  // Scrubbing forward reveals the remaining context in order.
  assert.deepEqual(sessionMarks('2025-03-11', day, bounds.close, true).map(mark => mark.kind),
    ['Open', 'Settlement', 'Close'])
  // A boundary outside the visible range is not drawn.
  assert.deepEqual(sessionMarks('2025-03-11', { from: bounds.settlement, to: bounds.close }, bounds.close, true)
    .map(mark => mark.kind), ['Settlement', 'Close'])
  assert.deepEqual(sessionMarks('2025-03-11', day, bounds.close, false), [])
  assert.deepEqual(sessionMarks('2025-03-09', day, bounds.close, true), [])
})

const start = utc(2025, 2, 25, 23)
const minute = 60000

test('regime spans merge equal neighbours and clip to the visible range', () => {
  const changes = [[0, 'low'], [600, 'low'], [1200, 'mid']]
  const view = { from: start, to: start + hour }
  assert.deepEqual(regimeSpans(changes, start, view, start + hour, true), [
    { start, end: start + 20 * minute, regime: 'low' },
    { start: start + 20 * minute, end: start + hour, regime: 'mid' },
  ])
  // A view that starts inside the first span clamps its left edge.
  assert.deepEqual(regimeSpans(changes, start, { from: start + 25 * minute, to: start + hour }, start + hour, true), [
    { start: start + 25 * minute, end: start + hour, regime: 'mid' },
  ])
})

test('a missing regime ends the band instead of smoothing across it', () => {
  const view = { from: start, to: start + hour }
  for (const gap of [null, 'unassigned', '']) {
    const spans = regimeSpans([[0, 'low'], [600, gap], [1200, 'low']], start, view, start + hour, true)
    assert.deepEqual(spans, [
      { start, end: start + 10 * minute, regime: 'low' },
      { start: start + 20 * minute, end: start + hour, regime: 'low' },
    ])
  }
  assert.deepEqual(regimeSpans([[0, null]], start, view, start + hour, true), [])
})

test('regime spans never pass the playhead and drop later spans', () => {
  const view = { from: start, to: start + hour }
  assert.deepEqual(regimeSpans([[0, 'mid']], start, view, start + 5 * minute, true),
    [{ start, end: start + 5 * minute, regime: 'mid' }])
  assert.deepEqual(regimeSpans([[0, 'low'], [1800, 'high']], start, view, start + 30 * minute, true),
    [{ start, end: start + 30 * minute, regime: 'low' }])
})

test('both layers return no bands while their toggle is off', () => {
  const view = { from: start, to: start + hour }
  assert.deepEqual(regimeSpans([[0, 'mid']], start, view, start + hour, false), [])
  assert.deepEqual(sessionMarks('2025-02-26', { from: start, to: start + hour }, start + hour, false), [])
})

test('band toggles load by day key and default off', () => {
  const saved = new Map()
  const storage = () => ({
    getItem: key => saved.get(key) ?? null,
    setItem: (key, value) => saved.set(key, value),
  })
  const key = date => `replay:display:v1:bear:${date}`
  const day = { ...presets.Default, sessionBands: true, regimeBands: true }
  const save = (date, value) => storage().setItem(key(date), JSON.stringify(value))
  save('2025-03-11', day)
  save('2025-03-10', { ...day, regimeBands: false })
  assert.deepEqual(loadDisplay(key('2025-03-11'), storage), day)
  assert.deepEqual(loadDisplay(key('2025-03-10'), storage), { ...day, regimeBands: false })
  assert.deepEqual(loadDisplay(key('2025-03-12'), storage), presets.Default)
  const { sessionBands, regimeBands, ...old } = presets.Default
  assert.deepEqual(loadDisplay(key('2025-03-12'), () => ({ getItem: () => JSON.stringify(old) })),
    { ...old, sessionBands: false, regimeBands: false })
  // One invalid toggle falls back alone and keeps the other saved fields.
  assert.deepEqual(loadDisplay(key('2025-03-11'), () => ({ getItem: () => JSON.stringify({ ...day, regimeBands: 'yes' }) })),
    { ...day, regimeBands: false })
  for (const preset of Object.values(presets)) {
    assert.equal(preset.sessionBands, false)
    assert.equal(preset.regimeBands, false)
  }
})
