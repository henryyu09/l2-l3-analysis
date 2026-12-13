import test from 'node:test'
import assert from 'node:assert/strict'
import { check, duration, noLoop, step } from '../src/loop.ts'

// Session nanoseconds, the clock that the marks and the bars share, and one hour
// of a session that opens on a whole second.
const second = 1e9
const bounds = [0, 3600 * second]

test('a range is refused when its end is at or before its start', () => {
  assert.equal(check({ active: false }, bounds).refusal, undefined)
  assert.equal(check({ begin: 5 * second, active: false }, bounds).refusal, undefined)
  assert.equal(check({ begin: second, end: 5 * second, active: false }, bounds).refusal, undefined)
  // Equal ends and an inverted range both have no play order, so both are named.
  assert.match(check({ begin: 5 * second, end: 5 * second, active: false }, bounds).refusal, /before its end/)
  assert.match(check({ begin: 9 * second, end: 5 * second, active: false }, bounds).refusal, /before its end/)
})

test('a range outside the active bounds is refused at either end', () => {
  assert.match(check({ begin: -1, end: 5 * second, active: false }, bounds).refusal, /outside the active bounds/)
  assert.match(check({ begin: second, end: 3601 * second, active: false }, bounds).refusal, /outside the active bounds/)
  // The same marks play once the bounds widen to hold both of their ends.
  assert.deepEqual(check({ begin: second, end: 3601 * second, active: false }, [0, 3700 * second]).range,
    { begin: second, end: 3601 * second })
})

test('one check states the marks, the range and the refusal', () => {
  assert.deepEqual(check(noLoop, bounds), { begin: undefined, end: undefined })
  assert.deepEqual(check({ begin: 3 * second, active: true }, bounds), { begin: 3 * second, end: undefined })
  assert.deepEqual(check({ end: 3 * second, active: true }, bounds), { begin: undefined, end: 3 * second })
  assert.deepEqual(check({ begin: second, end: 3 * second, active: true }, bounds),
    { begin: second, end: 3 * second, range: { begin: second, end: 3 * second } })
  // A refused range still names its marks, so they read back as they were set.
  assert.equal(check({ begin: 3 * second, end: 3 * second, active: true }, bounds).begin, 3 * second)
})

test('a step lands on the adjacent boundary of the active interval', () => {
  // One millisecond past a 100 ms boundary and one second past the last one.
  const at = 3_501_000_000
  for (const interval of [100, 1000, 5000, 15000, 60000].map(ms => ms * 1e6)) {
    const forward = step(at, 1, interval, bounds)
    const back = step(at, -1, interval, bounds)
    assert.equal(forward, at - at % interval + interval, `${interval}`)
    assert.equal(back, at - at % interval, `${interval}`)
    // One step moves at most one interval, so the interval change is the only
    // thing that changes the distance.
    assert.ok(forward > at && forward - at <= interval, `${interval} forward`)
    assert.ok(back < at && at - back <= interval, `${interval} back`)
  }
})

test('a step from a boundary moves exactly one interval', () => {
  for (const interval of [100, 1000, 5000, 15000, 60000].map(ms => ms * 1e6)) {
    const at = 12 * interval
    assert.equal(step(at, 1, interval, bounds), at + interval, `${interval}`)
    assert.equal(step(at, -1, interval, bounds), at - interval, `${interval}`)
  }
})

test('a step lands on the boundary without the cursor remainder', () => {
  // The playhead sits 0.234567890 s past the second, so a one-second step
  // forward lands on the next whole second, not on 2.234567890.
  const at = 1_234_567_890
  assert.equal(step(at, 1, second, bounds), 2 * second)
  assert.equal(step(at, -1, second, bounds), second)
  assert.equal(step(2 * second, 1, second, bounds), 3 * second)
  assert.equal(step(2 * second, -1, second, bounds), second)
  assert.equal(step(at, 1, 100 * 1e6, bounds), 1_300_000_000)
})

test('a step clamps at the session bounds when no range is marked', () => {
  // The last traded instant is usually not a boundary of the interval.
  assert.equal(step(bounds[1] - 200 * 1e6, 1, second, bounds), bounds[1])
  assert.equal(step(bounds[1], 1, second, bounds), bounds[1])
  assert.equal(step(0, -1, second, bounds), 0)
  assert.equal(step(200 * 1e6, -1, second, bounds), 0)
  // A boundary that the bounds exclude clamps instead of snapping outside them.
  const tight = [250 * 1e6, 750 * 1e6]
  assert.equal(step(300 * 1e6, 1, second, tight), tight[1])
  assert.equal(step(700 * 1e6, -1, second, tight), tight[0])
})

test('a step that leaves a marked range re-enters at its other end', () => {
  const range = { begin: 2 * second, end: 10 * second }
  assert.equal(step(10 * second, 1, second, bounds, range), 2 * second)
  assert.equal(step(10 * second + 500 * 1e6, 1, second, bounds, range), 2 * second)
  assert.equal(step(2 * second, -1, second, bounds, range), 10 * second)
  assert.equal(step(1500 * 1e6, -1, second, bounds, range), 10 * second)
  // Inside the range the step keeps to the adjacent boundary of the interval.
  assert.equal(step(4 * second, 1, second, bounds, range), 5 * second)
  assert.equal(step(4 * second, -1, second, bounds, range), 3 * second)
  // The wrap target is clamped to the bounds, so a range outside them cannot
  // aim a step outside the session.
  assert.equal(step(10 * second, 1, second, [3 * second, 9 * second], range), 3 * second)
})

test('the readout states the spanned duration', () => {
  assert.equal(duration({ begin: 0, end: 16_750_000_000 }), '16.750 s')
  assert.equal(duration({ begin: 0, end: 63_500_000_000 }), '1:03.500')
})
