import assert from 'node:assert/strict'
import test from 'node:test'
import { ladderHighlight, linked, pick, tapeRows } from '../src/plots.ts'

test('unlink hides only the chosen panel selection and never changes the clock', () => {
  const frame = { time: 12, selection: { ns: '1741651200000000001' } }
  const panels = ['wick', 'ladder', 'queue', 'probabilities', 'tape']
  const links = Object.fromEntries(panels.map(panel => [panel, true]))
  for (const panel of panels) {
    links[panel] = false
    for (const other of panels) {
      assert.equal(linked(links, other, frame), panel === other ? undefined : frame.selection)
    }
    links[panel] = true
    assert.equal(linked(links, panel, frame), frame.selection)
    assert.equal(frame.time, 12)
  }
})

test('plots pick source indices, not rounded chart timestamps', () => {
  const frame = { curves: { ASK: [[-15, .4, .1, 120, 6]] },
    queue: [['ASK', 0, 100, 4, 2, 'Open', [[0, 4, 120], [500, 2, 127]], 600, 6]] }
  const canvas = { clientWidth: 500, clientHeight: 222 }
  assert.deepEqual(pick(frame, { ...canvas, id: 'probabilities' }, 234, 145), { event: 120, side: 'ASK', spawn: 6 })
  assert.deepEqual(pick(frame, { ...canvas, id: 'ASK' }, 340, 12), { event: 127, side: 'ASK', spawn: 6, source: 'event' })
  assert.deepEqual(pick(frame, { ...canvas, id: 'ASK' }, 80, 12), { event: 120, side: 'ASK', spawn: 6 })
})

test('ladder follows the explicit spawn side and price, not the boundary event', () => {
  const book = { bid: [[22450]], ask: [[22453]] }
  const selection = { source: 'spawn', spawn: { side: 'ASK', price: 22453 }, event: { price: 22450 } }
  assert.deepEqual(ladderHighlight(book, selection), { side: 'ASK', price: 22453, outside: false })
  selection.spawn.price = 22488
  assert.deepEqual(ladderHighlight(book, selection), { side: 'ASK', price: 22488, outside: true })
  selection.spawn.side = 'BID'
  selection.spawn.price = 22453
  assert.deepEqual(ladderHighlight(book, selection), { side: 'BID', price: 22453, outside: true })
  for (const source of ['event', 'time']) {
    assert.equal(ladderHighlight(book, { ...selection, source }).price, 22450)
  }
  assert.equal(ladderHighlight(book, undefined), undefined)
})

test('tape filters trade aggressors and sorts window totals without changing the feed', () => {
  const rows = [[1,'B',100,2,20,0], [1,'A',101,5,5,1], [1,'N',99,9,9,2], [1,'B',100,1,21,3]]
  const events = (side, sort, min = 0) => tapeRows(rows, min, side, sort).map(row => row[5])
  assert.deepEqual(events('All', 'Time'), [3,2,1,0])
  assert.deepEqual(events('Buy', 'Accumulated'), [3,0])
  assert.deepEqual(events('Sell', 'Size'), [1])
  assert.deepEqual(events('All', 'Accumulated', 2), [0,2,1])
  assert.deepEqual(events('Buy', 'Price', 2), [0])
  assert.deepEqual(rows.map(row => row[5]), [0,1,2,3])
})
