import test from 'node:test'
import assert from 'node:assert/strict'
import { createStore } from 'zustand/vanilla'
import { controlQueue, cursor, defaults, favorite, inStream, opened, saveDue, waitForPause, workspaceStore } from '../src/workspace.ts'

const key = 'replay:workspace:v1'
const day = 'bear:2025-03-11'
const pin = { index: 331250, side: 'ASK', ns: '1741708800027757743' }
const frame = {
  version: 12, playing: true, reveal: true, speed: 'max', sessionOnly: false,
  selection: { ns: pin.ns, source: 'spawn', pinned: true, spawn: { ...pin, status: 'Toxic' }, event: { index: 13938842 } },
}
const snapshot = {
  ...defaults, cursor: cursor(frame), tab: 'Event', inspect: false, links: { ...defaults.links, queue: false },
  bookmarks: [{ id: 2, name: 'first', note: 'note', time: 64800.123456789 }, { id: 1, name: 'next', note: '', time: 64800.123456790 }],
}

test.beforeEach(() => {
  const values = new Map()
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: {
    getItem: k => values.get(k), setItem: (k,v) => values.set(k,v),
  } })
})

test('restore exact identities and bookmarks without saving playback, Reveal, outcomes or display', () => {
  workspaceStore().save(day, snapshot)
  assert.deepEqual(workspaceStore().load(day), snapshot)
  assert.equal(workspaceStore().load('esu24:2025-03-11'), undefined)
  assert.deepEqual(snapshot.cursor, { ns: pin.ns, speed: 'max', source: 'spawn', event: 13938842, pin, sessionOnly: false })
  assert.deepEqual(inStream(snapshot.bookmarks, [0, 64800.123456789]), snapshot.bookmarks.slice(0,1))
  assert.equal(cursor({ ...frame, selection: { ...frame.selection, pinned: false } }).pin, null)
})

test('corrupt and future formats do not affect display keys', () => {
  const display = `replay:display:v1:${day}`
  localStorage.setItem(display, 'untouched')
  for (const value of ['{', 'null', '[]', '{"version":1}', JSON.stringify({ ...snapshot, version: 2 }),
    JSON.stringify({ ...snapshot, version: 1, cursor: { ...snapshot.cursor, ns: 123 } })]) {
    localStorage.setItem(key, value)
    localStorage.setItem(`${key}:${day}`, value)
    assert.deepEqual(workspaceStore().library(), { recent: [], favorites: [] })
    assert.equal(workspaceStore().load(day), undefined)
  }
  assert.equal(localStorage.getItem(display), 'untouched')
})

test('recents move to front, cap at ten and do not evict snapshots or favorites', () => {
  const store = workspaceStore()
  store.save(day, snapshot)
  let library = favorite(opened(store.library(), day), day)
  for (let n=12; n<=22; n++) library = opened(library, `bear:2025-03-${n}`)
  library = opened(library, 'bear:2025-03-15')
  store.organize(library)
  const loaded = workspaceStore().library()
  assert.equal(loaded.recent.length, 10)
  assert.deepEqual(loaded.recent.slice(0,2), ['bear:2025-03-15', 'bear:2025-03-22'])
  assert.equal(loaded.recent.at(-1), 'bear:2025-03-13')
  assert.deepEqual(loaded.favorites, [day])
  store.organize(favorite(loaded, day))
  assert.deepEqual(workspaceStore().library().favorites, [])
  assert.deepEqual(workspaceStore().load(day), snapshot)
})

test('blocked storage keeps session changes and repeated writes coalesce', () => {
  let attempts = 0
  localStorage.setItem = () => { attempts++; throw Error('quota') }
  const store = workspaceStore()
  store.save(day, snapshot)
  store.save(day, snapshot)
  assert.deepEqual(store.load(day), snapshot)
  assert.equal(attempts, 1)
})

test('uninterrupted playback saves at two seconds, commands and pauses bypass throttle', () => {
  assert.equal(saveDue(frame, undefined, 0), true)
  assert.equal(saveDue(frame, frame, 1999), false)
  assert.equal(saveDue(frame, frame, 2000), true)
  assert.equal(saveDue({ ...frame, playing: false }, frame, 1), true)
  assert.equal(saveDue({ ...frame, version: 13 }, frame, 1), true)
})

test('invalid and duplicate bookmarks cannot displace valid entries or exceed the cap', () => {
  const bookmarks = Array.from({ length: 105 }, (_, id) => ({ id, timeNs: id, name: 'tick', note: '' }))
  bookmarks.unshift(null, { ...bookmarks[0], timeNs: -1 }, bookmarks[0])
  localStorage.setItem(`${key}:${day}`, JSON.stringify({ ...snapshot, version: 1, bookmarks }))
  const loaded = inStream(workspaceStore().load(day).bookmarks, [0, 3])
  assert.equal(loaded.length, 100)
  assert.equal(loaded.at(-1).id, 99)
})

test('first frame restores and re-saves 100 covered bookmarks despite an earlier stale duplicate', () => {
  const valid = Array.from({ length: 100 }, (_, i) => ({ id: i + 1, time: 2, name: 'tick', note: '' }))
  workspaceStore().save(day, { ...snapshot, bookmarks: [{ ...valid[0], time: 0 }, ...valid] })
  const store = workspaceStore()
  const restored = store.load(day)
  store.save(day, { ...restored, bookmarks: inStream(restored.bookmarks, [1, 3]) })
  const saved = workspaceStore().load(day).bookmarks
  assert.equal(saved.length, 100)
  assert.deepEqual(saved, valid)
})

test('Home ignores an earlier control error and waits for the current pause frame', async () => {
  const playback = createStore(() => ({ frame }))
  await Promise.reject(Error('display rejected')).catch(error => playback.setState({ error: String(error) }))
  const pause = Promise.withResolvers()
  let home = false
  const leaving = waitForPause(pause.promise, playback).then(() => { home = true })
  playback.setState({ frame: { ...frame, version: 13, playing: false } }) // queued seek
  pause.resolve(14)
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(home, false)
  playback.setState({ frame: { ...frame, version: 14, playing: false } })
  await leaving
  assert.equal(home, true)
})

test('a failed pause leaves Home available for a retry even if the next frame arrives first', async () => {
  const playback = createStore(() => ({ frame }))
  let attempts = 0
  const { control } = controlQueue(async () => {
    if (++attempts === 1) throw Error('pause rejected')
    return 13
  }, error => playback.setState({ error }))
  await assert.rejects(waitForPause(control('play', false), playback), /pause rejected/)
  playback.setState({ frame: { ...frame, version: 13, playing: false } })
  await waitForPause(control('play', false), playback)
  assert.equal(playback.getState().error, undefined)
})

test('Home retries a hung pause and ignores its late reply and stale frame', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const playback = createStore(() => ({ frame }))
  const requests = []
  const { control } = controlQueue(() => {
    const request = Promise.withResolvers()
    requests.push(request)
    return request.promise
  }, error => playback.setState({ error }))
  const home = () => waitForPause(control('play', false), playback)
  const flush = () => new Promise(resolve => setImmediate(resolve))
  const first = assert.rejects(home(), /timed out/)
  await flush()
  t.mock.timers.tick(5000)
  await first
  let left = false
  const retry = home().then(() => { left = true })
  await flush()
  assert.equal(requests.length, 2)
  const paused = { ...frame, version: 13, playing: false }
  playback.setState({ frame: paused })
  requests[0].resolve(13)
  await flush()
  assert.equal(left, false)
  assert.equal(playback.getState().frame, paused)
  assert.match(playback.getState().error, /timed out/)
  t.mock.timers.tick(4500)
  requests[1].resolve(14)
  await flush()
  assert.equal(left, false)
  playback.setState({ frame: { ...paused, version: 14 } })
  await retry
  assert.equal(left, true)
  assert.equal(playback.getState().error, undefined)
})

test('restore and re-save only the five panel links', () => {
  const k = `${key}:${day}`
  workspaceStore().save(day, snapshot)
  const data = JSON.parse(localStorage.getItem(k))
  data.links.outcome = true
  localStorage.setItem(k, JSON.stringify(data))
  const store = workspaceStore()
  const restored = store.load(day)
  assert.deepEqual(restored.links, snapshot.links)
  store.save(day, restored)
  assert.deepEqual(JSON.parse(localStorage.getItem(k)).links, snapshot.links)
})

test('a transient frame keeps the stored day cursor through saves and a workspace reload', () => {
  const store = workspaceStore()
  store.saveFrame(day, snapshot, frame)
  const wrapped = { ...frame, transientCursor: true, playing: false, version: 13,
    selection: { ns: '1741708800999999999', source: 'time' } }
  store.saveFrame(day, { ...snapshot, inspect: true }, wrapped)
  assert.deepEqual(workspaceStore().load(day), { ...snapshot, inspect: true })
  const other = 'esu24:2025-03-11'
  workspaceStore().saveFrame(other, defaults, { ...wrapped, transientCursor: false })
  assert.deepEqual(workspaceStore().load(other).cursor, cursor(wrapped))
  assert.deepEqual(workspaceStore().load(day).cursor, snapshot.cursor)
  store.saveFrame(day, snapshot, { ...wrapped, transientCursor: false })
  assert.deepEqual(workspaceStore().load(day).cursor, cursor(wrapped))
})

