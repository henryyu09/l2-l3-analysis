import assert from 'node:assert/strict'
import test from 'node:test'
import { bookmarkTargets, clamp, parseTime } from '../src/navigation.ts'

test('strict bookmark navigation skips ties and excludes inactive coverage', () => {
  const marks = [1,2,2,3].map(time => ({ time }))
  assert.deepEqual(bookmarkTargets(marks, 2, [1,3]), [1,3])
  assert.deepEqual(bookmarkTargets(marks, 2, [2,2]), [null,null])
  assert.deepEqual(bookmarkTargets(marks, 2.5, [2,3]), [2,3])
})

test('Go To resolves UTC across midnight and elapsed time from Globex open', () => {
  const parse = t => parseTime(t, Date.parse('2025-03-10T22:00:00Z'), [0.005673113, 57600])
  assert.equal(parse('22:00:00.005673113'), 0.005673113)
  assert.equal(parse('00:00'), 7200)
  assert.equal(parse('14:00'), 57600)
  assert.equal(parse('+16:00:00'), 57600)
  for (const t of ['22:00', '14:00:00.000000001', '24:00', '+01:60', '10:12:60', '']) assert.throws(() => parse(t))
})

test('session scrub clamps to exact decision instants, not rounded milliseconds', () => {
  const bounds = [0.005673113, 86394.657871569]
  assert.equal(clamp(.005, bounds), bounds[0])
  assert.equal(clamp(57600, bounds), 57600)
  assert.equal(clamp(86394.658, bounds), bounds[1])
})

for (const prefix of ['+', '']) {
  test(`Go To accepts exact ${prefix ? 'elapsed' : 'UTC'} nanosecond bounds`, () => {
    const parse = (fraction, bounds) => parseTime(`${prefix}00:00:01.${fraction}`, 0, bounds)
    assert.equal(parse('100851943', [1.100851943, 2]), 1.100851943)
    assert.equal(parse('100851994', [1, 1.100851994]), 1.100851994)
    assert.equal(parse('5', [1.100851943, 2]), 1.5)
    assert.throws(() => parse('100851942', [1.100851943, 2]), /outside the selected range/)
    assert.throws(() => parse('100851995', [1, 1.100851994]), /outside the selected range/)
  })
}
