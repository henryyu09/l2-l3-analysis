import assert from 'node:assert/strict'
import test from 'node:test'
import { chartOffsets } from '../src/markers.ts'
import { overlayDays, overlayEnd, overlayLegend, overlayPick, overlaySteps } from '../src/overlay.ts'

const day = (id, converted = true) => {
  const [dataset, date] = id.split(':')
  return { id, dataset, date, converted }
}
const series = bars => ({ day: 'bear:2025-03-10', date: '2025-03-10', bars })

test('the picker offers only earlier prepared days of the loaded dataset, nearest first', () => {
  const loaded = day('bear:2025-03-11')
  const days = [
    day('bear:2025-03-06'), day('bear:2025-03-07', false), day('bear:2025-03-10'),
    loaded, day('bear:2025-03-12'), day('esu24:2025-03-10'),
  ]
  // The later day, the loaded day, the day without a converted file and the
  // other dataset never reach the picker.
  assert.deepEqual(overlayDays(days, loaded).map(item => item.id), ['bear:2025-03-10', 'bear:2025-03-06'])
})

test('a saved overlay day stands only while the picker still offers it', () => {
  const offered = [day('bear:2025-03-10')]
  assert.equal(overlayPick(offered, 'bear:2025-03-10'), 'bear:2025-03-10')
  for (const id of ['bear:2025-03-12', 'bear:2025-03-05', '']) assert.equal(overlayPick(offered, id), '')
})

test('the overlay draws nothing while off and nothing for an empty day', () => {
  const view = { base: 6000, bars: [0, 2e9] }
  assert.deepEqual(overlaySteps(series([[0, 0], [1e9, 0.5]]), view, false), [])
  assert.deepEqual(overlaySteps(undefined, view, true), [])
  assert.deepEqual(overlaySteps(series([]), view, true), [])
  // A loaded day without an open price has no origin to scale from either.
  assert.deepEqual(overlaySteps(series([[0, 0]]), { base: 0, bars: [0] }, true), [])
  assert.equal(overlayLegend(series([[0, 0]]), false), '')
  assert.equal(overlayLegend(undefined, true), '')
  assert.equal(overlayLegend(series([[0, 0]]), true), '2025-03-10 \u00b7 % change from open')
})

test('each chart bar carries the overlay close at its own elapsed offset', () => {
  // The chart bars sit at 0 and 2 seconds from the loaded open, so the second
  // one takes the 2 second close of the overlay and not the 1 second one. The
  // bar index is the x coordinate, and the price stays on the loaded day's axis.
  const steps = overlaySteps(series([[0, 0], [1e9, 0.5], [2e9, -0.25]]), { base: 6000, bars: [0, 2e9, 3e9] }, true)
  assert.deepEqual(steps, [{ bar: 0, price: 6000 }, { bar: 1, price: 4500 }])
})

test('a shorter overlay day ends at its own close and never in the loaded tail', () => {
  // The overlay session holds one hour of prints while the loaded day runs on.
  const short = series([[0, 0], [1800e9, 0.5], [3600e9, -0.5]])
  assert.equal(overlayEnd(short, 86400e9), 3600e9)
  const steps = overlaySteps(short, { base: 6000, bars: [0, 1800e9, 3600e9, 5400e9] }, true)
  assert.deepEqual(steps.map(step => [step.bar, step.price]), [[0, 6000], [1, 9000], [2, 3000]])
})

test('a playhead inside a second never shows an overlay close from later in it', () => {
  // The overlay closes at 1.9 seconds, and the clock stands at 1.1. Every bar at
  // or before the playhead keeps the 0.2 second close, so a trade the clock has
  // not reached cannot appear early. A whole-second close timestamp would show
  // the 1.9 second price here.
  const line = view => overlaySteps(series([[0.2e9, 0], [1.9e9, 0.5]]), { base: 6000, bars: view }, true)
  assert.deepEqual(line([0, 1e9, 1.1e9]), [{ bar: 1, price: 6000 }, { bar: 2, price: 6000 }])
  // The same bar takes the new price once the clock reaches the close.
  assert.deepEqual(line([0, 1e9, 1.9e9]).at(-1), { bar: 2, price: 9000 })
})

test('an overlay that closes between two loaded bars draws its final change at that gap', () => {
  // The loaded day runs to 120 seconds and the overlay ends at 119, so its final
  // close has no bar of its own. It lands 59/60 of the way from the 60 second bar
  // to the 120 second bar, and the line stops there instead of running on.
  const steps = overlaySteps(series([[0, 0], [60e9, 0.5], [119e9, -0.5]]), { base: 6000, bars: [0, 60e9, 120e9] }, true)
  assert.deepEqual(steps, [
    { bar: 0, price: 6000 },
    { bar: 1, price: 9000 },
    { bar: 1 + 59 / 60, price: 3000 },
  ])
})

test('a close stays hidden until the exact nanosecond of its last print', () => {
  const close = 1_100_000_400
  const data = series([[0, 0], [close, 0.5]])
  const price = bars => overlaySteps(data, { base: 6000, bars }, true).at(-1).price
  assert.equal(price([0, 1_100_000_000]), 6000)
  assert.equal(price([close - 1]), 6000)
  assert.equal(price([close]), 9000)
  assert.equal(price([0, close]), 9000)
})

test('chart offsets align the same overlay across the March DST change', () => {
  const opens = [Date.UTC(2025, 2, 6, 23), Date.UTC(2025, 2, 9, 22)]
  const data = series([[0.25e9, 0], [1800.5e9, 0.5], [3600.75e9, -0.25]])
  for (const openMs of opens) {
    const candles = [0, 1800, 3600, 5400].map(at => [openMs / 1000 + at, 1, 1, 1, 1])
    const bars = chartOffsets(candles, openMs, 5400e9)
    const steps = overlaySteps(data, { base: 6000, bars }, true)
    assert.deepEqual(steps.map(step => step.price), [6000, 9000, 4500])
    assert.deepEqual(steps.map(step => step.bar), [1, 2, 2 + 0.75 / 1800])
  }
})
