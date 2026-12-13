import assert from 'node:assert/strict'
import test from 'node:test'
import { loadDisplay, presets } from '../src/display.ts'
import { Indicators, realizedVolatility, volatilityWindows } from '../src/indicators.ts'

const open = Date.UTC(2025, 2, 10, 22)
// Prints as the sidecar packs them: milliseconds from the open, tick quarters,
// traded size and the nanoseconds inside that millisecond.
const quads = rows => rows.flatMap(([ms, price, size, ns = 0]) => [ms, price, size, ns])
// A steady cadence of prints with drifting prices and sizes: 50 ms apart, so
// the 6000 print prefix spans 300 seconds and passes three anchor strides.
const rows = Array.from({ length: 6000 },
  (_, i) => [i * 50, 400 + (i * 37) % 21 - 10, 1 + (i * 53) % 9])
const prints = quads(rows)
const total = rows.length
// Trace times are absolute UTC milliseconds, as the chart bar times are.
const clock = ms => open + ms

// The causal bars of one interval: a bar starts on its interval boundary and
// closes on the last print it holds.
function barsOf(source, interval) {
  const times = [], closes = []
  for (let i = 0; i < source.length / 4; i++) {
    const ms = source[i * 4], start = open + ms - ms % interval
    if (times.at(-1) === start) closes[closes.length - 1] = source[i * 4 + 1] / 4
    else { times.push(start); closes.push(source[i * 4 + 1] / 4) }
  }
  return { times, closes, interval }
}

// The expected values, computed from the raw slice with no state, no
// checkpoints and a two-pass deviation, so neither a shared prefix nor a shared
// formula can hide a regression.
function prefixVwap(source, count) {
  let tqSize = 0, size = 0
  for (let i = 0; i < count; i++) {
    tqSize += source[i * 4 + 1] * source[i * 4 + 2]
    size += source[i * 4 + 2]
  }
  return size ? tqSize / size / 4 : null
}
function prefixVolatility(history, window) {
  const closes = history.slice(-window)
  const returns = closes.slice(1).map((price, i) => Math.log(price / closes[i]))
  if (returns.length < 2) return null
  const mean = returns.reduce((sum, value) => sum + value, 0) / returns.length
  const variance = returns.reduce((sum, value) => sum + (value - mean) ** 2, 0) / returns.length
  return Math.sqrt(variance) * closes.at(-1) * 4
}
// The prints known at one exact instant: earlier milliseconds and the instant
// itself, never a print later in the same millisecond.
function atInstant(source, at, limit) {
  const ms = at - open
  let count = 0
  for (let i = 0; i < source.length / 4 && count < limit; i++) {
    if (source[i * 4] > ms) break
    if (source[i * 4] < ms || source[i * 4 + 3] === 0) count++
  }
  return count
}
// Group the processed prints independently by their closing boundary.
function expected(source, interval, playhead, window) {
  const count = source.length / 4
  const completed = new Map()
  for (let i = 0; i < source.length; i += 4) {
    const boundary = clock((Math.floor(source[i] / interval) + 1) * interval)
    completed.set(boundary, source[i + 1] / 4)
  }
  const vwap = [], volatility = [], history = []
  for (const [end, price] of completed) {
    const at = end - interval
    if (at < playhead) vwap.push({ at, value: prefixVwap(source, atInstant(source, at, count)) })
    history.push(price)
    if (end < playhead) volatility.push({ at: end, value: prefixVolatility(history, window) })
  }
  vwap.push({ at: playhead, value: prefixVwap(source, count) })
  if (history.length) volatility.push({ at: playhead, value: prefixVolatility(history, window) })
  return { vwap, volatility }
}
function matches(actual, want, label) {
  assert.equal(actual.length, want.length, `${label} length`)
  actual.forEach((sample, i) => {
    assert.equal(sample.at, want[i].at, `${label} ${i} at`)
    if (want[i].value == null) assert.equal(sample.value, null, `${label} ${i} value`)
    else assert.ok(Math.abs(sample.value - want[i].value) < 1e-9, `${label} ${i}: ${sample.value} != ${want[i].value}`)
  })
}

test('VWAP and realized volatility match the hand-computed slice', () => {
  // Three prints of 1, 3 and 1 lots at 100.00, 101.00 and 100.00 points, and
  // bars whose closes repeat those prices.
  // VWAP = (400*1 + 404*3 + 400*1) / 5 = 402.4 ticks = 100.60 points.
  // The log returns are ln(1.01) and -ln(1.01), so the population deviation is
  // ln(1.01) = 0.0099503, which is 3.980 ticks at the last close of 400 ticks.
  const slice = quads([[0, 400, 1], [1000, 404, 3], [2000, 400, 1]])
  const bars = barsOf(slice, 1000)
  const trace = new Indicators(slice, open).trace(bars, clock(2000), 3,
    { vwap: true, volatility: true, window: 20 })
  assert.deepEqual(trace.vwap.map(sample => sample.value.toFixed(2)), ['100.00', '100.75', '100.60'])
  assert.deepEqual(trace.volatility.map(sample => sample.at), [clock(1000), clock(2000)])
  assert.equal(trace.volatility[0].value, null)
  assert.ok(Math.abs(trace.volatility.at(-1).value - 3.98) < 0.001)
  assert.ok(Math.abs(realizedVolatility([100, 101, 100], 2, 20) - 3.98) < 0.001)
})

test('forward play and backward seeks match physically truncated prefixes', () => {
  const walked = new Indicators(prints, open)
  const overlays = { vwap: true, volatility: true, window: 20 }
  function check(ms) {
    const past = quads(rows.filter(row => row[0] <= ms))
    const want = expected(past, 1000, clock(ms), 20)
    const trace = walked.trace(barsOf(past, 1000), clock(ms), past.length / 4, overlays)
    matches(trace.vwap, want.vwap, `VWAP at ${ms}`)
    matches(trace.volatility, want.volatility, `volatility at ${ms}`)
  }
  for (let ms = 0; ms <= 300000; ms += 2500) check(ms)
  for (let ms = 299999; ms > 0; ms -= 2731) check(ms)
  assert.ok(walked.anchors.length <= Math.ceil(total / 2048))
})

test('overlapping 150-bar charts preserve the full 60-close window', () => {
  const indicators = new Indicators(prints, open)
  function viewport(ms) {
    const past = quads(rows.filter(row => row[0] <= ms))
    const { times, closes } = barsOf(past, 1000)
    const bars = { times: times.slice(-150), closes: closes.slice(-150), interval: 1000,
      warmup: closes.slice(-209, -150) }
    const trace = indicators.trace(bars, clock(ms), past.length / 4, { vwap: false, volatility: true, window: 60 })
    matches(trace.volatility, expected(past, 1000, clock(ms), 60).volatility.slice(-150), 'viewport')
    return trace.volatility
  }
  const first = viewport(220500), second = viewport(230500)
  assert.deepEqual(first.slice(10, -1), second.slice(0, 139))
  assert.equal(realizedVolatility([50, 100, 100, 100, 100, 100], 5, 5), 0)
})

test('a step inside one millisecond never reads a print from later in it', () => {
  const at = clock(1000)
  const same = quads([[1000, 400, 1], [1000, 800, 1]])
  assert.equal(new Indicators(same, open).at(at, 1), 100)
  assert.equal(new Indicators(same, open).at(at, 2), 150)
  // A print past the instant stays out of the sample at that instant.
  const late = quads([[1000, 400, 1], [1000, 800, 1, 1]])
  assert.equal(new Indicators(late, open).at(at), 100)
  // The cursor has processed both prints, so it reports both.
  const walked = new Indicators(late, open)
  for (const count of [1, 2, 1]) {
    const bars = barsOf(late.slice(0, count * 4), 1000)
    const trace = walked.trace(bars, at, count, { vwap: true, volatility: false, window: 20 })
    assert.deepEqual(trace.vwap, [{ at, value: count === 1 ? 100 : 150 }])
  }
  // Identical timestamps stay in execution order.
  const tied = quads([[1000, 400, 1], [1000, 800, 1], [1000, 400, 2]])
  assert.equal(new Indicators(tied, open).at(at, 2), 150)
  assert.equal(new Indicators(tied, open).at(at, 3), 125)
  assert.equal(new Indicators(tied, open).at(at, 1), 100)
})

test('a backward step inside one millisecond drops the later prints again', () => {
  const at = clock(1000)
  const same = quads([[1000, 400, 1], [1000, 800, 1, 1], [1000, 400, 2, 2]])
  const bars = { times: [at], closes: [100] }
  const overlays = { vwap: true, volatility: false, window: 20 }
  const walked = new Indicators(same, open)
  const reading = (limit, playhead) => walked.trace(bars, playhead, limit, overlays).vwap.at(-1).value
  assert.equal(reading(3, clock(1001)), 125)
  assert.equal(reading(2, clock(1001)), 150)
  assert.equal(reading(1, clock(1001)), 100)
  assert.equal(reading(3, clock(1001)), 125)
})

test('appending future bars and later executions never changes the plotted prefix', () => {
  const cut = 120000
  const past = quads(rows.filter(row => row[0] <= cut))
  const bars = barsOf(past, 1000)
  const playhead = clock(cut)
  const overlays = { vwap: true, volatility: true, window: 20 }
  const prefix = new Indicators(past, open).trace(bars, playhead, past.length / 4, overlays)
  const future = [...past, ...quads([[cut, 500, 3, 1], [cut, 900, 4, 2], [cut + 1000, 600, 1]])]
  const walked = new Indicators(future, open)
  const ahead = barsOf(future, 1000)
  assert.notEqual(ahead.closes.at(-2), bars.closes.at(-1))
  walked.trace(ahead, clock(cut + 1000), future.length / 4, overlays)
  const whole = walked.trace(barsOf(future.slice(0, past.length), 1000), playhead, past.length / 4, overlays)
  assert.deepEqual(whole, prefix)
  assert.ok(prefix.vwap.length > 2 && prefix.volatility.length > 2)
})

test('an interval or window change recomputes from the new bars', () => {
  const indicators = new Indicators(prints, open)
  const playhead = clock(200000)
  const past = quads(rows.filter(row => clock(row[0]) <= playhead))
  const count = past.length / 4
  const overlays = window => ({ vwap: false, volatility: true, window })
  const fast = indicators.trace(barsOf(past, 1000), playhead, count, overlays(20))
  const slow = indicators.trace(barsOf(past, 5000), playhead, count, overlays(20))
  const short = indicators.trace(barsOf(past, 1000), playhead, count, overlays(5))
  assert.notEqual(fast.volatility.at(-1).value, slow.volatility.at(-1).value)
  assert.notEqual(fast.volatility.at(-1).value, short.volatility.at(-1).value)
  for (const [interval, window] of [[1000, 20], [5000, 20], [1000, 5], [100, 60]]) {
    const bars = barsOf(past, interval)
    matches(indicators.trace(bars, playhead, count, overlays(window)).volatility,
      expected(past, interval, playhead, window).volatility, `${interval}ms window of ${window}`)
  }
})

test('a prefix without traded size reports no VWAP point instead of a flat zero', () => {
  assert.equal(new Indicators(quads([[0, 400, 0], [1000, 404, 0]]), open).at(clock(1000)), null)
  assert.equal(new Indicators([], open).at(clock(1000)), null)
  assert.equal(new Indicators(quads([[0, 400, 1]]), open).at(clock(-1)), null)
})

test('a window with one print and a one bar window report no volatility', () => {
  assert.equal(realizedVolatility([100], 0, 20), null)
  assert.equal(realizedVolatility([100, 101], 1, 20), null)
  assert.equal(realizedVolatility([100, 101, 102], 2, 1), null)
  assert.equal(realizedVolatility([100, 100, 100], 2, 3), 0)
  const single = { times: [clock(0)], closes: [100], interval: 1000 }
  const trace = new Indicators(quads([[0, 400, 2]]), open).trace(single, clock(1000), 1,
    { vwap: true, volatility: true, window: 20 })
  assert.deepEqual(trace.vwap, [{ at: clock(0), value: 100 }, { at: clock(1000), value: 100 }])
  assert.deepEqual(trace.volatility, [{ at: clock(1000), value: null }])
})

test('an unavailable final close breaks the strip after a valid reading', () => {
  const bars = { times: [0, 1000, 2000, 3000].map(clock), closes: [100, 101, 101, 0], interval: 1000 }
  const trace = new Indicators([], open).trace(bars, clock(3500), 0,
    { vwap: false, volatility: true, window: 5 })
  assert.deepEqual(trace.volatility.map(sample => sample.value == null), [true, true, false, true])
})

test('both overlays draw nothing while their toggles are off', () => {
  const bars = barsOf(prints, 1000)
  const indicators = new Indicators(prints, open)
  assert.deepEqual(indicators.trace(bars, clock(120000), total, { vwap: false, volatility: false, window: 20 }),
    { vwap: [], volatility: [] })
  const shown = indicators.trace(bars, clock(120000), total, { vwap: false, volatility: true, window: 20 })
  assert.deepEqual(shown.vwap, [])
  assert.ok(shown.volatility.length > 1)
})

test('indicator toggles load by day key and default off', () => {
  const saved = new Map()
  const storage = () => ({
    getItem: key => saved.get(key) ?? null,
    setItem: (key, value) => saved.set(key, value),
  })
  const key = date => `replay:display:v1:bear:${date}`
  const day = { ...presets.Default, vwap: true, volatility: true, volatilityWindow: '60 bars' }
  storage().setItem(key('2025-03-11'), JSON.stringify(day))
  assert.deepEqual(loadDisplay(key('2025-03-11'), storage), day)
  assert.deepEqual(loadDisplay(key('2025-03-12'), storage), presets.Default)
  const { vwap, volatility, volatilityWindow, ...old } = presets.Default
  assert.deepEqual(loadDisplay(key('2025-03-12'), () => ({ getItem: () => JSON.stringify(old) })),
    { ...old, vwap: false, volatility: false, volatilityWindow: '20 bars' })
  // One invalid field falls back alone and keeps every other saved field.
  const bad = value => () => ({ getItem: () => JSON.stringify({ ...day, ...value }) })
  assert.deepEqual(loadDisplay(key('2025-03-11'), bad({ volatility: 'yes' })), { ...day, volatility: false })
  assert.deepEqual(loadDisplay(key('2025-03-11'), bad({ volatilityWindow: '7 bars' })), { ...day, volatilityWindow: '20 bars' })
  for (const preset of Object.values(presets)) {
    assert.equal(preset.vwap, false)
    assert.equal(preset.volatility, false)
    assert.equal(preset.volatilityWindow, '20 bars')
  }
  assert.ok('20 bars' in volatilityWindows)
})
