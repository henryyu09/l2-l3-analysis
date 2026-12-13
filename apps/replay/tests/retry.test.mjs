import test from 'node:test'
import assert from 'node:assert/strict'
import { failed, idle, retryOnce, start } from '../src/retry.ts'

const day = { id: 'bear:2025-03-11', date: '2025-03-11', replay: true }
const stamp = { dataset: 'bear', date: '2025-03-11' }
const ns = '1741699200123456789'
const record = { index: 9, ns: '1741699200000000000', action: 'T', side: 'B', price: 22450, size: 2, order: 'A-1', flags: 128 }
const operation = { kind: 'export', format: 'csv', day: stamp, target: { kind: 'event', record }, ns }
function store() {
  let state = idle
  return {
    getState: () => ({ retry: state }),
    setState: next => { state = next.retry },
  }
}

test('a failure records the operation and its message', () => {
  assert.deepEqual(failed(operation, new Error('Nothing is selected to export')),
    { state: 'failed', operation, message: 'Nothing is selected to export' })
  assert.equal(failed({ kind: 'copy', day: stamp, ns }, 'denied').message, 'denied')
  assert.equal(failed({ kind: 'screenshot', day: stamp, ns }, '  ').message, 'Operation failed')
  assert.deepEqual(failed({ kind: 'load', day }, 'x').operation, { kind: 'load', day })
})

test('a retry reuses the original request, not the current playback state', () => {
  assert.equal(start(failed(operation, 'x')).operation, operation)
  const load = { kind: 'load', day, cursor: { ns, speed: 'max', sessionOnly: false, source: 'event', event: 9, pin: null } }
  assert.equal(start(failed(load, 'x')).operation, load)
})

test('only a failed state starts a retry', () => {
  assert.deepEqual(start(failed(operation, 'x')), { state: 'running', operation })
  assert.equal(start(idle), idle)
  const running = start(failed(operation, 'x'))
  assert.equal(start(running), running)
})

test('concurrent Retry clicks run the stored operation once', async () => {
  const target = store()
  target.setState({ retry: failed(operation, 'first') })
  let calls = 0
  let release
  const hold = new Promise(resolve => { release = resolve })
  const run = async () => { calls += 1; await hold; return true }
  const first = retryOnce(target, run)
  const second = retryOnce(target, run)
  assert.deepEqual(target.getState().retry, { state: 'running', operation })
  assert.equal(await second, false)
  release()
  assert.equal(await first, true)
  assert.equal(calls, 1)
})
