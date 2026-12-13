import test from 'node:test'
import assert from 'node:assert/strict'
import { command, shortcuts } from '../src/shortcuts.ts'

// Listed here independently of the help table, so a drifted row fails the test.
const inventory = [
  ['Play or pause', [[' ', false, { action: 'play' }]]],
  ['Previous or next event', [['ArrowLeft', false, { action: 'event', step: -1 }], ['ArrowRight', false, { action: 'event', step: 1 }]]],
  ['Previous or next spawn', [['ArrowLeft', true, { action: 'spawn', step: -1 }], ['ArrowRight', true, { action: 'spawn', step: 1 }]]],
  ['Start or end of range', [['Home', false, { action: 'seek', edge: 'begin' }], ['End', false, { action: 'seek', edge: 'end' }]]],
  ['Mark loop start or end', [['[', false, { action: 'mark', edge: 'begin' }], [']', false, { action: 'mark', edge: 'end' }]]],
  ['Loop the marked range', [['l', false, { action: 'loop' }]]],
  ['Previous or next bar', [[',', false, { action: 'bar', step: -1 }], ['.', false, { action: 'bar', step: 1 }]]],
  ['Keyboard shortcuts', [['?', false, { action: 'help' }]]],
]

test('the help table matches the independent binding inventory', () => {
  assert.equal(shortcuts.length, inventory.length)
  for (const [name, bindings] of inventory) {
    const row = shortcuts.find(item => item.name === name)
    assert.ok(row, name)
    assert.ok(row.keys.trim(), name)
    assert.equal(row.bindings.length, bindings.length, name)
    for (const [key, shift, expected] of bindings) {
      const binding = row.bindings.find(item => item.key === key)
      assert.ok(binding, `${name} ${key}`)
      assert.equal(!!binding.shift, shift, `${name} ${key}`)
      assert.deepEqual(binding.command, expected, `${name} ${key}`)
      assert.deepEqual(command({ key, shiftKey: shift }), expected, `${name} ${key}`)
    }
  }
})

test('only listed keys resolve, and shift selects the spawn step', () => {
  const listed = new Set(shortcuts.flatMap(row => row.bindings.map(binding => binding.key)))
  for (const key of [' ', '?', 'ArrowLeft', 'ArrowRight', 'Home', 'End', '[', ']', 'l', ',', '.', 'a', 'Escape']) {
    for (const shiftKey of [false, true]) {
      assert.equal(!!command({ key, shiftKey }), listed.has(key), `${key} shift=${shiftKey}`)
    }
  }
  assert.deepEqual(command({ key: 'ArrowLeft', shiftKey: true }), { action: 'spawn', step: -1 })
  assert.deepEqual(command({ key: 'ArrowLeft', shiftKey: false }), { action: 'event', step: -1 })
  assert.deepEqual(command({ key: 'ArrowRight', shiftKey: true }), { action: 'spawn', step: 1 })
  assert.deepEqual(command({ key: 'Home', shiftKey: true }), { action: 'seek', edge: 'begin' })
  // The loop keys stay clear of the Space and arrow bindings that the transport
  // owns, and each one names its own command.
  assert.deepEqual(command({ key: '[', shiftKey: false }), { action: 'mark', edge: 'begin' })
  assert.deepEqual(command({ key: ']', shiftKey: false }), { action: 'mark', edge: 'end' })
  assert.deepEqual(command({ key: 'l', shiftKey: false }), { action: 'loop' })
  assert.deepEqual(command({ key: ',', shiftKey: false }), { action: 'bar', step: -1 })
  assert.deepEqual(command({ key: '.', shiftKey: false }), { action: 'bar', step: 1 })
  assert.equal(command({ key: 'Escape', shiftKey: false }), undefined)
})
