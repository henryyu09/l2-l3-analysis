import { useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useQueryClient } from '@tanstack/react-query'
import { chosen, decided, holds, idle, label, many, note, outcomeLabel, outcomeNote, picked,
  pickOf, started, summary, toggled, outcomes, type Pick, type Report, type Wizard } from './import'
import type { Operation, Retry } from './retry'
import type { Job } from './Status'

const steps = ['Pick a file', 'Convert', 'Done']
const text = (error: unknown) => error instanceof Error ? error.message : String(error)

// The import wizard runs the picked days of one bundle pick through the sidecar
// job path: it reads the days that the files hold, converts the picked days with
// per-day progress, builds the stored session of each converted day, and states
// what landed. A converted day joins the day browser without a restart, and a day
// whose previous UTC day is missing states that prerequisite instead of claiming
// a replay. A cancelled import keeps the days that finished and discards the day
// that was still writing.
export function useImportWizard({ run, retry, retryNow, job }: {
  run(operation: Operation): Promise<boolean>
  retry: Retry; retryNow(): Promise<boolean>; job?: Job
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const client = useQueryClient()
  const [wizard, setWizard] = useState<Wizard>(idle)
  const [reading, setReading] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [report, setReport] = useState<Report>()
  const trouble = retry.state === 'failed' && retry.operation.kind === 'import'
  const at = wizard.step === 'pick' ? 0 : wizard.step === 'convert' ? 1 : 2
  const picks = chosen(wizard)
  const ready = wizard.rows.filter(pickOf)

  function show() {
    setProblem(null)
    if (!dialog.current?.open) dialog.current?.showModal()
  }

  async function pick() {
    setReading(true)
    setProblem(null)
    try {
      const plan = await window.replay.pickBundle()
      if (plan) setWizard(picked(plan))
    } catch (error) {
      setProblem(text(error))
    } finally {
      setReading(false)
    }
  }

  // One lifecycle serves the first click and a retry. The shared run path starts
  // the job and refreshes the inventory, and the report of that job states the
  // terminal result: the job id must be newer than the report that this run
  // started with, so a failed start never shows the days of an earlier import.
  async function lifecycle(days: Pick[]) {
    const before = client.getQueryData<Report>(['import'])?.job ?? 0
    show()
    setWizard(current => started(current, days))
    const ok = await run({ kind: 'import', days })
    const answer = client.getQueryData<Report>(['import'])
    setReport(answer)
    setWizard(current => decided(current, days, before, ok, answer))
    return ok
  }

  function begin() {
    if (!picks.length || job) return
    void lifecycle(picks)
  }

  function stop() {
    void run({ kind: 'cancel' })
  }

  // The dialog is a body child, so a closed wizard never contributes a file name
  // to a header, as the cache manager keeps its own dates out.
  const view = <>
    <button onClick={show}>Import</button>
    {createPortal(<dialog ref={dialog} className="popup wizard" aria-label="Import a bundle">
      <div className="head">
        <strong>Import a bundle</strong>
        <span className="muted">Dates come from bundle metadata. Conversion checks for records.</span>
        <button onClick={() => dialog.current?.close()}>Close</button>
      </div>
      <ol className="steps">{steps.map((name, index) => <li key={name}
        aria-current={index === at ? 'step' : undefined}>{name}</li>)}</ol>
      {job && <div className="line" role="status">
        <span className="bid">{`${job.verb} ${job.label} · ${job.stage}`}</span>
        <button disabled={job.cancelDisabled} onClick={stop}>Cancel</button>
      </div>}
      {problem && <div className="line"><span role="alert" className="ask">{problem}</span></div>}
      {wizard.step === 'pick' && wizard.message && <div className="line">
        <span role="status" className="gold">{wizard.message}</span></div>}
      {trouble && <div className="line">
        <span role="alert" className="ask">{retry.message}</span>
        <button disabled={!!job} onClick={retryNow}>Retry</button>
      </div>}
      {wizard.step === 'pick' && <>
        <div className="line">
          <span className="muted">{wizard.rows.length
            ? `${many(wizard.rows.length, 'day')} in the picked files`
            : 'No bundle picked'}</span>
          <button disabled={reading || !!job} onClick={() => void pick()}>
            {reading ? 'Reading the bundle' : 'Choose a .dbn.zst bundle'}</button>
        </div>
        {!!wizard.rows.length && <ul className="rows">{wizard.rows.map(row => {
          const own = pickOf(row)
          return <li key={`${row.path}:${row.day ?? row.name}`}>
            <label>
              <input type="checkbox" checked={!!own && holds(wizard, own)}
                disabled={!own || !!job}
                aria-label={label(row)}
                onChange={() => own && setWizard(current => toggled(current, own))}/>
              <span>{label(row)}</span>
            </label>
            {note(row) && <small>{note(row)}</small>}
          </li>
        })}</ul>}
      </>}
      {wizard.step === 'convert' && <div className="line">
        <span className="muted">{`${many(picks.length, 'day')} picked.`} A stop keeps the days that
          finished and discards the day that was writing.</span>
      </div>}
      {wizard.step === 'done' && report && <>
        <div className="line">
          <span>{summary(report)}</span>
          <button onClick={() => setWizard(idle)}>Import another</button>
        </div>
        <ul className="rows">{outcomes(report).map(day => <li key={`${day.id}:${day.name}`}>
          <span className={day.status === 'imported' ? 'bid' : day.status === 'failed' ? 'ask' : 'muted'}>
            {outcomeLabel(day)}</span>
          <small>{outcomeNote(day)}</small>
        </li>)}</ul>
      </>}
      {wizard.step === 'pick' && !!ready.length && <div className="line">
        <span className="muted">{`${picks.length} of ${many(ready.length, 'day')} selected`}</span>
        <button className="primary" disabled={!picks.length || !!job} onClick={begin}>
          {`Import ${many(picks.length, 'day')}`}</button>
      </div>}
    </dialog>, document.body)}
  </>
  return { view, lifecycle }
}
