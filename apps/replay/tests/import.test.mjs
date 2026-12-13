import assert from 'node:assert/strict'
import test from 'node:test'
import { cancelled, chosen, decided, failed, failure, failures, holds, idle, label, many, note,
  outcomeNote, picked, pickOf, settled, started, summary, toggled } from '../src/import.ts'

const ready = { path: '/bundle/glbx-mdp3-20250311.mbo.dbn.zst', name: 'glbx-mdp3-20250311.mbo.dbn.zst',
  day: '2025-03-11', dataset: 'bear', symbol: 'ESH5', status: 'ready', reason: null }
// One bundle holds whole UTC days, so a second day of the same file is its own row.
const second = { ...ready, day: '2025-03-12' }
const duplicate = { path: '/bundle/glbx-mdp3-20250313.mbo.dbn.zst',
  name: 'glbx-mdp3-20250313.mbo.dbn.zst', day: '2025-03-13', dataset: 'bear', symbol: 'ESH5',
  status: 'duplicate', reason: null }
const invalid = { path: '/bundle/notes.dbn.zst', name: 'notes.dbn.zst', day: null, dataset: null,
  symbol: null, status: 'invalid', reason: 'Not a zstd bundle: notes.dbn.zst' }
const plan = { days: [ready, second, duplicate, invalid] }
const pick = { path: ready.path, day: ready.day }
const other = { path: second.path, day: second.day }
const outcome = { status: 'imported', replay: true, reason: null, name: 'a.dbn.zst', dataset: 'bear' }
const report = (days, extra = {}) => ({ days, cancelled: false, error: null, job: 1, ...extra })
const imported = id => ({ ...outcome, id, day: id.split(':')[1] })

test('a picked bundle selects every day that can convert, of every file', () => {
  assert.deepEqual(picked(plan), { step: 'pick', rows: plan.days, selected: [pick, other],
    message: null })
  // A day that cannot convert starts unselected, so a duplicate is never converted again.
  assert.deepEqual(picked({ days: [] }).selected, [])
  assert.deepEqual(picked({ days: [duplicate, invalid] }).selected, [])
  assert.deepEqual(chosen(picked(plan)), [pick, other])
})

test('a day that cannot convert never enters the selection', () => {
  const state = picked(plan)
  assert.deepEqual(toggled(state, pick).selected, [other])
  // A reselected day joins the end of the selection, and it selects once.
  assert.deepEqual(toggled(toggled(state, pick), pick).selected, [other, pick])
  assert.equal(toggled(state, { path: duplicate.path, day: duplicate.day }), state)
  assert.equal(toggled(state, { path: invalid.path, day: '' }), state)
  assert.equal(toggled(state, { path: '/bundle/absent.dbn.zst', day: '2025-03-11' }), state)
  // A day of the same file is its own pick, so one file can never select another day.
  assert.equal(toggled(state, { path: ready.path, day: '2025-03-12' }).selected.length, 1)
  assert.equal(toggled(started(state, [pick]), pick).step, 'convert')
  assert.equal(pickOf(duplicate), null)
  assert.equal(pickOf(invalid), null)
  assert.deepEqual(pickOf(ready), pick)
  assert.equal(holds(state, other), true)
  assert.equal(holds(settled(state), other), false)
})

test('a run enters the convert step with the picks that it converts', () => {
  const state = picked(plan)
  const converting = started(state, [pick])
  assert.deepEqual(converting, { step: 'convert', rows: plan.days, selected: [pick] })
  // Nothing selected runs no job, so the wizard stays where it is.
  assert.equal(started(state, []).step, 'pick')
  assert.deepEqual(settled(converting), { step: 'done', rows: plan.days })
  assert.deepEqual(chosen(settled(converting)), [])
  assert.equal(started(settled(converting), [pick]).step, 'convert')
})

test('a cancel returns to the pick step and states the days that finished', () => {
  const converting = started(picked(plan), [pick, other])
  assert.deepEqual(cancelled(converting, [pick, other], report([imported('bear:2025-03-11')], {
    cancelled: true })), { step: 'pick', rows: [{ ...ready, status: 'duplicate' }, second, duplicate, invalid], selected: [other],
    message: 'Import cancelled. 1 day finished and stays converted. The unfinished day is discarded.' })
  assert.deepEqual(cancelled(converting, [pick, other], report([], { cancelled: true })), {
    step: 'pick', rows: plan.days, selected: [pick, other],
    message: 'Import cancelled. No converted day was written.' })
  const two = report([imported('bear:2025-03-11'), imported('bear:2025-03-12')], { cancelled: true })
  assert.equal(cancelled(converting, [pick, other], two).message,
    'Import cancelled. 2 days finished and stay converted. The unfinished day is discarded.')
})

test('a failure keeps the picks and the retry enters the same step', () => {
  const converting = started(picked(plan), [pick, other])
  const broken = failed(converting, [pick, other], 'Import did not start')
  assert.equal(broken.step, 'pick')
  assert.equal(broken.message, 'Import did not start')
  assert.deepEqual(broken.rows, plan.days)
  assert.deepEqual(chosen(broken), [pick, other])
  // The retry runs the same days, which is what started reads again.
  assert.deepEqual(started(broken, chosen(broken)), converting)
})

test('one decision settles the run from the report of its own job', () => {
  const converting = started(picked(plan), [pick])
  // A report of a later job states what landed.
  assert.equal(decided(converting, [pick], 0, true, report([imported('bear:2025-03-11')])).step,
    'done')
  // A cancelled job returns to the pick step and keeps the days that finished.
  const stop = decided(converting, [pick], 0, true,
    report([imported('bear:2025-03-11')], { cancelled: true }))
  assert.equal(stop.step, 'pick')
  assert.match(stop.message, /Import cancelled. 1 day finished/)
  assert.deepEqual(chosen(stop), [])
  const pending = cancelled(converting, [pick], report([{ ...imported('bear:2025-03-11'),
    replay: false, sessionPending: true }], { cancelled: true }))
  assert.deepEqual(chosen(pending), [pick])
  assert.equal(pending.rows[0].status, 'session')
  assert.deepEqual(pickOf(pending.rows[0]), pick)
  // The report of the job that ran before this one is not this run's result.
  const stale = decided(converting, [pick], 4, false, report([imported('bear:2025-03-10')],
    { job: 4 }))
  assert.equal(stale.step, 'pick')
  assert.equal(stale.message, 'Import did not start')
  // A failed job names its own reason.
  const broken = decided(converting, [pick], 0, false, report([], { error: 'Another job is running' }))
  assert.equal(broken.message, 'Another job is running')
  assert.equal(decided(converting, [pick], 0, false, report([])).message, 'Import failed')
})

test('a duplicate day states which day is already converted', () => {
  assert.equal(label(duplicate), 'bear · 2025-03-13')
  assert.equal(note(duplicate), 'bear · 2025-03-13 is already converted')
  assert.equal(note(ready), null)
  assert.equal(note(invalid), 'Not a zstd bundle: notes.dbn.zst')
  assert.equal(note({ ...invalid, reason: null }), 'Cannot read notes.dbn.zst')
  // A bundle that names no dataset states its own file name.
  assert.equal(label(invalid), 'notes.dbn.zst')
})

test('the error path names every failed day with its reason', () => {
  const days = [
    { id: 'bear:2025-03-11', name: 'a.dbn.zst', dataset: 'bear', day: '2025-03-11', status: 'imported',
      reason: null, replay: true },
    { id: 'bear:2025-03-12', name: 'b.dbn.zst', dataset: 'bear', day: '2025-03-12', status: 'failed',
      reason: 'Disk full', replay: false },
    { id: 'bear:2025-03-13', name: 'c.dbn.zst', dataset: 'bear', day: '2025-03-13', status: 'skipped',
      reason: 'Already converted', replay: false },
  ]
  const failureReport = report(days)
  assert.deepEqual(failures(failureReport).map(day => day.day), ['2025-03-12'])
  assert.equal(failure(failures(failureReport)), 'bear · 2025-03-12 failed: Disk full')
  assert.equal(failure([...failures(failureReport), { ...days[2], status: 'failed', reason: null }]),
    '2 days failed: bear · 2025-03-12 (Disk full), bear · 2025-03-13 (unknown error)')
  assert.equal(failure([]), '')
  assert.equal(summary(failureReport), '1 imported, 1 skipped, 1 failed')
  assert.equal(summary(report([])), '0 imported')
  assert.equal(summary(report([days[0]])), '1 imported')
})

test('a converted day states whether it can open for replay', () => {
  const day = { ...outcome, id: 'bear:2025-03-11', day: '2025-03-11' }
  assert.equal(outcomeNote(day), 'Opens for replay')
  // A day that still needs a file names that file instead of a generic note.
  assert.equal(outcomeNote({ ...day, replay: false, reason: 'bear 2025-03-11 needs 20250310.parquet, '
    + 'the previous UTC day, to build its session' }),
  'bear 2025-03-11 needs 20250310.parquet, the previous UTC day, to build its session')
  assert.equal(outcomeNote({ ...day, replay: false, reason: null }),
    'Converted. This day needs its stored session to open for replay')
  assert.equal(outcomeNote({ ...day, status: 'failed', reason: 'Disk full' }), 'Disk full')
  assert.equal(outcomeNote({ ...day, status: 'skipped', reason: null }), 'Already converted')
})

test('the day count reads as a singular or a plural', () => {
  assert.equal(many(0, 'day'), '0 days')
  assert.equal(many(1, 'day'), '1 day')
  assert.equal(many(2, 'day'), '2 days')
})
