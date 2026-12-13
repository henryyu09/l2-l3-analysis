import assert from 'node:assert/strict'
import test from 'node:test'
import { frameBuffer } from '../src/frameBuffer.ts'

test('playback buffers one frame but shows the final pause without a command', () => {
  const select = frameBuffer()
  const first = { version: 1, playing: true, time: 86399.94 }
  const next = { ...first, time: 86399.976 }
  const end = { ...next, playing: false, time: 86399.999999999 }
  assert.equal(select(first), first)
  assert.equal(select(next), first)
  assert.equal(select(end), end)
  assert.equal(select(first), first)
  const seek = { ...first, version: 2, time: 0 }
  assert.equal(select(seek), seek)
})
