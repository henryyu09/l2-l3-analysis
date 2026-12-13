import assert from 'node:assert/strict'
import test from 'node:test'
import { loadDisplay, presets } from '../src/display.ts'
import { barTime, ladderHighlight, ladderLayout, series, visibleDepth } from '../src/plots.ts'

test('day settings survive serialization and fail closed on malformed storage', () => {
  const day = { ...presets['Chart Review'], minimum: '10', sort: 'Accumulated', aggressor: false }
  const storage = () => ({ getItem: key => key === 'bear:day' ? JSON.stringify(day) : null })
  assert.deepEqual(loadDisplay('bear:day', storage), day)
  assert.deepEqual(loadDisplay('other:day', storage), presets.Default)
  for (const value of ['{', '{}', 'null', JSON.stringify({ ...day, markers: 'yes' }), JSON.stringify({ ...day, interval: '2s' })]) {
    assert.deepEqual(loadDisplay('x', () => ({ getItem: () => value })), presets.Default)
  }
})

test('ladder pins selected prices outside the visible slice at any depth', () => {
  const selection = { source: 'spawn', spawn: { side: 'ASK', price: 106 } }
  for (const depth of [5, 10, 25, 1000]) {
    const levels = Array.from({length: depth}, (_, i) => [100+i, 1, 1])
    const outside = edge => ladderHighlight({ ask: visibleDepth(levels, 20, 200, edge).rows }, selection).outside
    assert.equal(outside(100), true)
    assert.equal(outside(200), depth === 5)
    assert.equal(outside(400), true)
  }
})

test('a pinned spawn reserves complete live rows only on its side at 366px', () => {
  for (const depth of [5, 10, 25, 0]) {
    const levels = Array.from({ length: depth || 1000 }, (_, i) => [100+i, 1, 1])
    const book = { ask: levels, bid: levels }
    const step = depth === 5 ? 34 : 17
    const layout = selected => ladderLayout(book, step, 366, 170, selected)
    const full = layout()
    for (const side of ['ASK', 'BID']) {
      const [same, opposite] = side === 'ASK' ? ['asks', 'bids'] : ['bids', 'asks']
      const spawn = price => layout({ source: 'spawn', spawn: { side, price } })
      assert.equal(full[same].rows.length, depth === 5 ? 5 : 10)
      assert.deepEqual(spawn(100).highlight, { side, price: 100, outside: false })
      assert.deepEqual(spawn(100)[same], full[same])
      const pinned = spawn(9999)
      assert.deepEqual(pinned.highlight, { side, price: 9999, outside: true })
      assert.deepEqual(pinned[opposite], full[opposite])
      const { rows, offset } = pinned[same]
      // Both sides have 170px from the spread to the outer canvas edge.
      assert.ok(170 - offset - rows.length * step >= 22)
      assert.deepEqual(rows, levels.slice(0, depth === 5 ? 4 : 8))
    }
  }
})

for (const side of ['ASK', 'BID']) {
  test(`${side} pin clears opposite-side rows at full scroll in Top 25`, () => {
    const ask = Array.from({ length: 25 }, (_, i) => [101+i, 1, 1])
    const bid = Array.from({ length: 25 }, (_, i) => [100-i, 1, 1])
    const h = 366, step = 17, spread = 26
    const down = side === 'ASK'
    const middle = down ? h - spread - bid.length * step : ask.length * step
    const price = down ? ask[0][0] : bid[0][0]
    const { asks, bids, highlight } = ladderLayout({ ask, bid }, step, h, middle, {
      source: 'spawn', spawn: { side, price },
    })
    assert.deepEqual(highlight, { side, price, outside: true })
    const centers = [
      ...asks.rows.map((_, i) => middle - asks.offset - (i+.5)*step),
      ...bids.rows.map((_, i) => middle + spread + bids.offset + (i+.5)*step),
    ]
    const [top, bottom] = down ? [22, h] : [0, h-22]
    for (const y of centers) assert.ok(y-step/2 >= top && y+step/2 <= bottom, `row at y=${y}`)
    const count = Math.floor((bottom-top)/step)
    assert.equal((down ? asks : bids).rows.length, 0)
    assert.deepEqual((down ? bids : asks).rows, (down ? bid : ask).slice(-count))
  })
}

test('probability modes pair fill with joint toxic fill', () => {
  assert.deepEqual(series('Calibrated'), [1, 2])
  assert.deepEqual(series('Raw'), [5, 6])
  assert.deepEqual(series('Both'), [1, 2, 5, 6])
})

test('bar selection floors UTC milliseconds without rounding to a later candle', () => {
  assert.equal(barTime({ms: 1741701597399, interval: 100}), 1741701597.3)
  assert.equal(barTime({ms: 1741701597400, interval: 100}), 1741701597.4)
})

test('the overlay day saves per day and falls back to off alone', () => {
  // Volume bars start on, so saving them off proves the other fields survive.
  const saved = { ...presets.Default, volumeBars: false, overlay: 'bear:2025-03-10' }
  const days = { 'bear:2025-03-11': saved }
  const storage = () => ({ getItem: key => key in days ? JSON.stringify(days[key]) : null })
  // The choice belongs to the day it was set on, and the presets keep it off.
  assert.equal(loadDisplay('bear:2025-03-11', storage).overlay, 'bear:2025-03-10')
  assert.equal(loadDisplay('bear:2025-03-12', storage).overlay, '')
  assert.equal(presets.Default.overlay, '')
  // A saved value that is not a day id falls back alone, as every field does.
  for (const value of [null, 7, 'toggle', 'bear', 'bear:2025-3-10']) {
    const loaded = loadDisplay('x', () => ({ getItem: () => JSON.stringify({ ...saved, overlay: value }) }))
    assert.equal(loaded.overlay, '')
    assert.equal(loaded.volumeBars, saved.volumeBars)
  }
})

test('prior session levels save per day and fall back field by field', () => {
  const saved = { ...presets.Default, priorLevels: true }
  const days = { 'bear:2025-03-11': saved }
  const storage = () => ({ getItem: key => key in days ? JSON.stringify(days[key]) : null })
  // The toggle belongs to the day it was set on.
  assert.equal(loadDisplay('bear:2025-03-11', storage).priorLevels, true)
  assert.equal(loadDisplay('bear:2025-03-12', storage).priorLevels, false)
  assert.equal(presets.Default.priorLevels, false)
  // A saved value that is not a boolean falls back alone, as every toggle does.
  for (const value of [null, 'on', 1, 'true']) {
    const loaded = loadDisplay('x', () => ({ getItem: () => JSON.stringify({ ...saved, priorLevels: value }) }))
    assert.equal(loaded.priorLevels, false)
    assert.equal(loaded.volumeBars, saved.volumeBars)
  }
})
