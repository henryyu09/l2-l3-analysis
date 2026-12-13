import assert from 'node:assert/strict'
import test from 'node:test'
import { byNewest, formatBytes, formatDuration } from '../src/cache.ts'

test('bytes format at each unit boundary and at zero', () => {
  assert.equal(formatBytes(0), '0 B')
  assert.equal(formatBytes(0.4), '0 B')
  assert.equal(formatBytes(1), '1 B')
  assert.equal(formatBytes(1023), '1023 B')
  assert.equal(formatBytes(1024), '1.0 KB')
  assert.equal(formatBytes(1587), '1.5 KB')
  assert.equal(formatBytes(10240), '10 KB')
  assert.equal(formatBytes(1024 * 1023), '1023 KB')
  // A value that rounds up to the next step states that unit, not 1024 KB.
  assert.equal(formatBytes(1024 * 1024 - 1), '1.0 MB')
  assert.equal(formatBytes(1024 ** 3 - 1), '1.0 GB')
  assert.equal(formatBytes(1024 ** 4 - 1), '1.0 TB')
  assert.equal(formatBytes(1024 ** 2), '1.0 MB')
  assert.equal(formatBytes(1024 ** 3), '1.0 GB')
  // The largest unit caps the scale, so no cache size grows a new word.
  assert.equal(formatBytes(1024 ** 5), '1024 TB')
  assert.equal(formatBytes(-1), '0 B')
  assert.equal(formatBytes(Number.NaN), '0 B')
})

test('durations format below a minute, below an hour and above', () => {
  assert.equal(formatDuration(0), '0 s')
  assert.equal(formatDuration(-2), '0 s')
  assert.equal(formatDuration(0.02), '0 s')
  assert.equal(formatDuration(0.3), '0.3 s')
  assert.equal(formatDuration(59.9), '59.9 s')
  // The minute and hour shapes take one rounding of the stored seconds.
  assert.equal(formatDuration(59.96), '1m 00s')
  assert.equal(formatDuration(3599.4), '59m 59s')
  assert.equal(formatDuration(3599.6), '1h 00m')
  assert.equal(formatDuration(60), '1m 00s')
  assert.equal(formatDuration(119.9), '2m 00s')
  assert.equal(formatDuration(3599), '59m 59s')
  assert.equal(formatDuration(3600), '1h 00m')
  assert.equal(formatDuration(3661), '1h 01m')
  assert.equal(formatDuration(86399), '23h 59m')
})

test('days sort newest first and an empty list stays empty', () => {
  const days = [
    { id: 'bear:2025-03-10', date: '2025-03-10' },
    { id: 'esu24:2025-03-11', date: '2025-03-11' },
    { id: 'bear:2025-03-11', date: '2025-03-11' },
  ]
  assert.deepEqual(byNewest(days).map(day => day.id), [
    'bear:2025-03-11', 'esu24:2025-03-11', 'bear:2025-03-10'])
  assert.deepEqual(days.map(day => day.id), [
    'bear:2025-03-10', 'esu24:2025-03-11', 'bear:2025-03-11'])
  assert.deepEqual(byNewest([]), [])
})
