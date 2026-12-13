import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useQuery } from '@tanstack/react-query'
import { byNewest, formatBytes, formatDuration, type CacheAction, type CacheDay, type Coverage } from './cache'
import type { Operation, Retry } from './retry'
import type { Job } from './Status'
import { datasets } from './workspace'

const dash = '-'
const count = (value: number) => value.toLocaleString('en-US')
const text = (error: unknown) => error instanceof Error ? error.message : String(error)

// One row states the real artifacts of a day with their write times, so a cache
// that a code change made stale or a rebuild that failed is visible here.
function CacheCell({ day }: { day: CacheDay }) {
  return <>
    <span>{formatBytes(day.bytes)}</span>
    {day.artifacts.map(item => <small key={item.kind}>
      {`${item.kind} · ${formatBytes(item.bytes)} · ${item.modified} UTC`}</small>)}
    {!day.artifacts.length && <small>{day.rebuildable ? 'Not built' : 'No derived cache for this dataset'}</small>}
  </>
}

// The coverage of a day states the breaks that the decision stream carries, the
// largest one by both of its ends, and every missing range below it, so a gap is
// a time interval and never only a count.
function GapCell({ coverage }: { coverage?: Coverage }) {
  if (!coverage) return <>{dash}</>
  return <>
    <span>{`${count(coverage.gaps)} · ${formatDuration(coverage.total)} total`}</span>
    {coverage.largest && <small>{`Largest ${coverage.largest.start} → ${coverage.largest.end} UTC`}</small>}
    {!!coverage.missing.length && <details>
      <summary>{`${count(coverage.missing.length)} missing ranges`}</summary>
      <ol>{coverage.missing.map(range => <li key={range.start}>
        {`${range.start} → ${range.end} UTC`}</li>)}</ol>
    </details>}
  </>
}

const covered = (coverage?: Coverage) => coverage?.covered == null
  ? dash : `${(coverage.covered * 100).toFixed(1)}%`

type Confirm = { action: CacheAction; day: CacheDay }

// The cache manager reads what the sidecar reports per day: the derived
// artifacts, their real sizes and the coverage breaks of the stored decisions.
// Every action runs as a sidecar job, so it reports a stage, cancels and
// retries through the same path as a day load.
export function CacheManager({ run, retry, retryNow, job }: {
  run(operation: Operation): Promise<boolean>
  retry: Retry; retryNow(): void; job?: Job
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const keep = useRef<HTMLButtonElement>(null)
  const [open, setOpen] = useState(false)
  const [confirming, setConfirming] = useState<Confirm | null>(null)
  const listing = useQuery({ queryKey: ['cache'], queryFn: () => window.replay.cache(), retry: false })
  const gaps = useQuery({ queryKey: ['gaps'], queryFn: () => window.replay.gaps(), enabled: open, retry: false })
  const coverage = new Map((gaps.data?.days ?? []).map(item => [item.id, item]))
  // Each confirmation holds the safe action, so Enter on the focused button keeps
  // the cache and the action that replaces artifacts needs a deliberate step.
  useEffect(() => {
    if (confirming) keep.current?.focus()
  }, [confirming])

  function show() {
    setConfirming(null)
    setOpen(true)
    void listing.refetch()
    dialog.current?.showModal()
  }

  async function act(action: CacheAction, day: CacheDay) {
    setConfirming(null)
    // The shared operation path reads the listing and the coverage again when the
    // job settles, so a retry that no action started reads the new sizes too.
    await run({ kind: 'cache', action, day: { dataset: day.dataset, date: day.date } })
  }

  const confirm = confirming && <div className={confirming.action === 'clear' ? 'confirm' : 'confirm safe'}
    role="group" aria-label={`Confirm the cache ${confirming.action}`}>
    <span>{confirming.action === 'clear'
      ? <>Clear the derived cache for <strong>{confirming.day.date}</strong> and
        free {formatBytes(confirming.day.bytes)}. Imported source and converted day files stay.</>
      : <>Rebuild the derived cache for <strong>{confirming.day.date}</strong> and
        replace {formatBytes(confirming.day.bytes)}.</>}</span>
    <button ref={keep} onClick={() => setConfirming(null)}>Keep</button>
    <button className={confirming.action === 'clear' ? 'danger' : undefined}
      onClick={() => void act(confirming.action, confirming.day)}>
      {confirming.action === 'clear' ? 'Clear day' : 'Rebuild day'}</button>
  </div>

  // The dialog is a body child, so a header keeps only its own text and a closed
  // manager never contributes a date to the header that the browser reads.
  return <>
    <button onClick={show}>Cache</button>
    {createPortal(<dialog ref={dialog} className="popup cache" aria-label="Cache manager"
      onClose={() => { setOpen(false); setConfirming(null) }}>
      <div className="head">
        <strong>Derived cache</strong>
        <span className="muted">{!listing.data ? 'Reading the cache'
          : gaps.isFetching ? `${formatBytes(listing.data.total)} · reading coverage`
          : `${formatBytes(listing.data.total)} in derived artifacts`}</span>
        <button onClick={() => dialog.current?.close()}>Close</button>
      </div>
      {job && <div className="line" role="status">
        <span className="bid">{`${job.verb} ${job.label} · ${job.stage}`}</span>
        <button disabled={job.cancelDisabled} onClick={() => run({ kind: 'cancel' })}>Cancel</button>
      </div>}
      {listing.isError && <div className="line"><span role="alert" className="ask">{text(listing.error)}</span>
        <button onClick={() => void listing.refetch()}>Retry</button></div>}
      {gaps.isError && <div className="line"><span role="alert" className="ask">Coverage: {text(gaps.error)}</span>
        <button disabled={gaps.isFetching} onClick={() => void gaps.refetch()}>Retry coverage</button></div>}
      {retry.state === 'failed' && retry.operation.kind === 'cache' && <div className="line">
        <span role="alert" className="ask">{retry.message}</span>
        <button onClick={retryNow}>Retry</button></div>}
      <div className="table">
        <table>
          <thead><tr><th>Day</th><th>Derived cache</th><th>Coverage gaps</th><th>Covered</th>
            <th>Actions</th></tr></thead>
          {listing.data?.datasets.map(dataset => <tbody key={dataset.id}>
            <tr className="group"><th colSpan={5} scope="rowgroup">
              {datasets[dataset.id as keyof typeof datasets] ?? dataset.id}
              <span className="muted">{`${dataset.days.length} days · ${formatBytes(dataset.bytes)}`}</span>
            </th></tr>
            {byNewest(dataset.days).map(day => <tr key={day.id}>
              <th scope="row">{day.date}</th>
              <td><CacheCell day={day}/></td>
              <td><GapCell coverage={coverage.get(day.id)}/></td>
              <td>{covered(coverage.get(day.id))}</td>
              <td className="actions">
                <button disabled={!day.rebuildable || !!job}
                  aria-label={`Rebuild the derived cache for ${day.date}`}
                  onClick={() => setConfirming({ action: 'rebuild', day })}>Rebuild</button>
                <button disabled={!day.bytes || !!job}
                  aria-label={`Clear the derived cache for ${day.date}`}
                  onClick={() => setConfirming({ action: 'clear', day })}>Clear</button>
              </td>
            </tr>)}
          </tbody>)}
        </table>
      </div>
      {confirm}
    </dialog>, document.body)}
  </>
}
