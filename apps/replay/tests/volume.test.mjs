import assert from 'node:assert/strict'
import test from 'node:test'
import { loadDisplay, presets } from '../src/display.ts'
import { profileShade, profileWidths, volumeBarHeight, volumeColors, volumeDirection } from '../src/plots.ts'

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
  assert.deepEqual(loadDisplay('bear:day', storage(JSON.stringify({ ...day, volumeProfile: 'yes' }))),
    presets.Default)
  for (const preset of Object.values(presets)) {
    assert.equal(preset.volumeBars, true)
    assert.equal(preset.volumeProfile, false)
    assert.equal(preset.valueArea, true)
  }
})
