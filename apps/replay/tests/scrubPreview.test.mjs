import assert from 'node:assert/strict'
import test from 'node:test'
import { clock, scrubPreviewMs } from '../src/plots.ts'

test('March 10 scrub preview keeps exact UTC boundaries from any frame', () => {
  assert.equal(clock(scrubPreviewMs(1741557605026, 5.026564961, 57600)), '14:00:00.000')
  assert.equal(clock(scrubPreviewMs(1741557606000, 6, 0)), '22:00:00.000')
})
