import assert from 'node:assert/strict'
import test from 'node:test'
import { clampProfileRows, clampProfileWidth, loadDisplay, presets } from '../src/display.ts'
import { profileLegendX, profileMaxWidth, profileShade, profileWidths, volumeBarHeight, volumeColors, volumeDirection } from '../src/plots.ts'

test('volume bars color by direction with the theme accents', () => {
  assert.equal(volumeDirection([0, 100, 110, 90, 105, 50, 3]), 'up')
  assert.equal(volumeDirection([0, 100, 110, 90, 95, 50, 3]), 'down')
  assert.equal(volumeDirection([0, 100, 110, 90, 100, 50, 3]), 'flat')
  assert.match(volumeColors.up, /^#41dac1/)
  assert.match(volumeColors.down, /^#ff807e/)
  assert.match(volumeColors.flat, /^#8a9bb2/)
})

test('partial volume shrinks on rewind and scales to the pane max', () => {
  assert.equal(volumeBarHeight(100, 100, 90), 90)
  assert.equal(volumeBarHeight(40, 100, 90), 36)
  assert.equal(volumeBarHeight(10, 100, 90), 9)
  assert.equal(volumeBarHeight(0, 100, 90), 0)
  assert.equal(volumeBarHeight(10, 0, 90), 0)
  const heights = [100, 40, 10].map(volume => volumeBarHeight(volume, 100, 90))
  assert.ok(heights[0] > heights[1] && heights[1] > heights[2])
})

test('profile widths scale to the POC and shades keep POC distinct', () => {
  const rows = [[0, 1, 0, 0, 0], [1, 2, 50, 1, 0], [2, 3, 100, 1, 1]]
  assert.deepEqual(profileWidths(rows, 190), [0, 95, 190])
  assert.deepEqual(profileWidths([[0, 1, 0, 0, 1]], 190), [0])
  assert.equal(profileShade(rows[2], true), 'poc')
  assert.equal(profileShade(rows[2], false), 'poc')
  assert.equal(profileShade(rows[1], true), 'va')
  assert.equal(profileShade(rows[1], false), 'outside')
  assert.equal(profileShade(rows[0], true), 'outside')
})

test('volume display fields round-trip and old settings gain defaults', () => {
  const day = { ...presets.Default, volumeBars: false, volumeProfile: true, valueArea: false, minimum: '5' }
  const storage = value => () => ({ getItem: () => value })
  assert.deepEqual(loadDisplay('bear:day', storage(JSON.stringify(day))), day)
  const { volumeBars, volumeProfile, valueArea, ...old } = presets.Default
  assert.deepEqual(loadDisplay('bear:day', storage(JSON.stringify(old))),
    { ...old, volumeBars: true, volumeProfile: false, valueArea: true })
  // One invalid field falls back on its own and keeps the other saved fields.
  assert.deepEqual(loadDisplay('bear:day', storage(JSON.stringify({ ...day, volumeProfile: 'yes' }))),
    { ...day, volumeProfile: false })
  for (const preset of Object.values(presets)) {
    assert.equal(preset.volumeBars, true)
    assert.equal(preset.volumeProfile, false)
    assert.equal(preset.valueArea, true)
  }
})

test('profile rows and width round-trip, default when absent and reset by presets', () => {
  const storage = value => () => ({ getItem: () => value })
  const day = { ...presets.Default, profileRows: 120, profileWidth: 50, minimum: '5' }
  assert.deepEqual(loadDisplay('bear:day', storage(JSON.stringify(day))), day)
  const { profileRows, profileWidth, ...old } = presets.Default
  assert.deepEqual(loadDisplay('bear:day', storage(JSON.stringify(old))),
    { ...old, profileRows: 30, profileWidth: 22 })
  for (const preset of Object.values(presets)) {
    assert.equal(preset.profileRows, 30)
    assert.equal(preset.profileWidth, 22)
  }
})

test('profile rows and width clamp out-of-range numbers and fall back when corrupt', () => {
  assert.equal(clampProfileRows(5), 10)
  assert.equal(clampProfileRows(999), 120)
  assert.equal(clampProfileRows(30.4), 30)
  assert.equal(clampProfileRows(30.6), 31)
  assert.equal(clampProfileWidth(0), 10)
  assert.equal(clampProfileWidth(500), 50)
  assert.equal(clampProfileWidth(22.4), 22)
  assert.equal(clampProfileWidth(22.6), 23)
  for (const value of ['40', null, undefined, true, NaN, {}, []]) {
    assert.equal(clampProfileRows(value), 30)
    assert.equal(clampProfileWidth(value), 22)
  }
  const storage = value => () => ({ getItem: () => value })
  const kept = { ...presets.Default, minimum: '7' }
  assert.deepEqual(loadDisplay('bear:day', storage(JSON.stringify({ ...kept, profileRows: 999, profileWidth: 1 }))),
    { ...kept, profileRows: 120, profileWidth: 10 })
  assert.deepEqual(loadDisplay('bear:day', storage(JSON.stringify({ ...kept, profileRows: 'high', profileWidth: null }))),
    kept)
})

test('profile width percent and legend placement stay inside the chart', () => {
  assert.equal(profileMaxWidth(1000, 22), 220)
  assert.equal(profileMaxWidth(1000, 50), 500)
  assert.equal(profileMaxWidth(1000, 10), 100)
  assert.equal(profileMaxWidth(800, undefined), 176)
  assert.equal(profileLegendX(306, 184, 170), 122)
  // A 368px wick canvas is the expanded-Inspector width at the 1100px minimum window.
  for (const w of [368, 625, 1460]) {
    for (const percent of [10, 22, 50]) {
      const right = w - 62, maxWidth = profileMaxWidth(w, percent), textWidth = 170
      const x = profileLegendX(right, maxWidth, textWidth)
      assert.ok(x >= 8 && x + textWidth + 8 <= w, 'legend inside at w=' + w + ' percent=' + percent + ' x=' + x)
    }
  }
})
