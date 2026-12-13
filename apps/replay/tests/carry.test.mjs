import assert from 'node:assert/strict'
import test from 'node:test'
import { carryChip, carryEnd, carryLabels, carryMarks, carryPrice } from '../src/carry.ts'

const levels = { date: '2025-03-10', poc: 23976, vah: 24001, val: 23951 }

test('one label per level, each named for the prior session, and none while off', () => {
  // The toggle off, or a day with no prior session, draws no line and no label.
  assert.deepEqual(carryMarks(levels, false), [])
  assert.deepEqual(carryMarks(null, true), [])
  assert.equal(carryPrice(23976), '5994.00')
  assert.deepEqual(carryMarks(levels, true).map(mark => mark.text),
    ['2025-03-10 POC 5994.00', '2025-03-10 VAH 6000.25', '2025-03-10 VAL 5987.75'])
})

test('labels four pixels apart separate and stay inside the pane', () => {
  const marks = carryMarks(levels, true)
  // The POC and the Value Area high are 25 ticks apart in price but 4 pixels
  // apart on screen, so the lower label gives way by exactly one chip.
  const rows = carryLabels(marks, tick => tick === 24001 ? 100 : tick === 23976 ? 104 : 160, 200)
  assert.deepEqual(rows.map(row => [row.role, row.y]), [['VAH', 100], ['POC', 100 + carryChip], ['VAL', 160]])
  // A level on the bottom edge moves only its own label up, so the labels above
  // it keep the coordinates of their prices.
  const low = carryLabels(marks, tick => tick === 24001 ? 40 : tick === 23976 ? 44 : 198, 200)
  assert.deepEqual(low.map(row => row.y), [40, 40 + carryChip, 193])
  // A level outside the visible price range draws no label at all.
  assert.deepEqual(carryLabels(marks, () => null, 200), [])
  assert.deepEqual(carryLabels(marks, tick => tick === 23951 ? 900 : tick === 24001 ? 90 : 100, 200)
    .map(row => row.role), ['VAH', 'POC'])
})

test('labels on both pane edges stay inside the pane', () => {
  const marks = carryMarks(levels, true)
  // Coordinates 0, 100 and 199 in a 200 pixel pane. Moving the group down from
  // the top edge and then up from the bottom edge used to leave the last label
  // at 206, outside the pane. Each label clamps on its own, then the group
  // resolves downward and back up.
  assert.deepEqual(carryLabels(marks, tick => tick === 24001 ? 0 : tick === 23976 ? 100 : 199, 200)
    .map(row => row.y), [7, 100, 193])
  // Three labels crowded at the bottom edge move up together, one chip apart,
  // and the lowest one stops on the bottom inset.
  assert.deepEqual(carryLabels(marks, tick => tick === 24001 ? 190 : tick === 23976 ? 195 : 199, 200)
    .map(row => row.y), [165, 179, 193])
})

test('carry endpoints clamp to the pane', () => {
  assert.equal(carryEnd(-3, 900), 0)
  assert.equal(carryEnd(903, 900), 900)
  assert.equal(carryEnd(null, 900), 900)
})
