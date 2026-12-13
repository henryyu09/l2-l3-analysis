import test from 'node:test'
import assert from 'node:assert/strict'
import { copyLink, formatLink, parseLink } from '../src/link.ts'

test('timestamp links round-trip dataset, date and exact nanoseconds', () => {
  const link = formatLink('bear', '2025-03-11', '1741699200123456789')
  assert.equal(link, 'esreplay://bear:2025-03-11?ns=1741699200123456789')
  assert.deepEqual(parseLink(link), { dataset: 'bear', date: '2025-03-11', ns: '1741699200123456789' })
  const other = formatLink('dataset9', '2026-06-18', '0000000000000000001')
  assert.deepEqual(parseLink(other), { dataset: 'dataset9', date: '2026-06-18', ns: '0000000000000000001' })
})

test('values that are not exact timestamp links are rejected', () => {
  for (const value of [
    '', 'esreplay://bear:2025-03-11', 'esreplay://bear:2025-03-11?ns=123',
    'esreplay://Bear:2025-03-11?ns=1741699200123456789',
    'esreplay://bear:2025-3-11?ns=1741699200123456789',
    'https://bear:2025-03-11?ns=1741699200123456789',
    'esreplay://bear:2025-03-11?ns=1741699200123456789&x=1',
    'esreplay://bear:2025-03-11?ns=17416992001234567890',
    'esreplay://bear:2025-02-30?ns=1741699200123456789',
    'esreplay://bear:2025-04-31?ns=1741699200123456789',
    'esreplay://bear:2023-02-29?ns=1741699200123456789',
    'esreplay://bear:2025-13-01?ns=1741699200123456789',
    'esreplay://bear:2025-00-10?ns=1741699200123456789',
  ]) assert.equal(parseLink(value), undefined, value)
})

test('a real calendar date passes, including a leap day', () => {
  const leap = formatLink('bear', '2024-02-29', '1741699200123456789')
  assert.deepEqual(parseLink(leap), { dataset: 'bear', date: '2024-02-29', ns: '1741699200123456789' })
})

test('copy uses the browser clipboard when the Electron bridge is absent', async t => {
  let copied
  globalThis.window = {}
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: text => { copied = text } } })
  t.after(() => { delete globalThis.window; delete navigator.clipboard })
  await copyLink('bear', '2025-03-11', '1741699200123456789')
  assert.equal(copied, 'esreplay://bear:2025-03-11?ns=1741699200123456789')
})
