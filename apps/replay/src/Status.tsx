import { useEffect, useState, type RefObject } from 'react'
import type { Frame } from './plots'
import { selected, utcClock } from './export'
import type { Operation, Retry } from './retry'
import { shortcuts } from './shortcuts'

export type Job = { verb: string; label: string; stage: string; cancelDisabled: boolean }

export function StatusBar({ frame, day, model, sidecar, job, retry, run, retryNow, onHelp }: {
  frame?: Frame; day: { id: string }; model: string | null; sidecar: string; job?: Job
  retry: Retry; run(operation: Operation): Promise<boolean>; retryNow(): void; onHelp(): void
}) {
  const target = frame && selected(frame.selection)
  // The stamp and cursor are captured now, so a retry repeats this request.
  const base = frame && { day: { dataset: frame.day.dataset, date: frame.day.date }, ns: frame.selection.ns }
  const [copied, setCopied] = useState(false)
  useEffect(() => {
    if (!copied) return
    const timer = setTimeout(() => setCopied(false), 1500)
    return () => clearTimeout(timer)
  }, [copied])
  return <div className="status">
    <div className="info">
    <span className="keep">{frame ? frame.playing ? 'Playing' : 'Paused' : 'Waiting'}</span>
    <span className="compact">{frame ? frame.speed === 'max' ? 'Max' : `${frame.speed}×` : '-'}</span>
    <span className="optional">{day.id}</span>
    <span className="keep font-mono">{frame ? `${utcClock(frame.selection.ns)} UTC` : 'No cursor'}</span>
    <span className="optional">Model {model ?? 'Unavailable'}</span>
    <span className={'keep ' + (sidecar === 'Online' ? 'bid' : 'ask')}>Sidecar {sidecar}</span>
    {job && <>
      <span role="status" className="bid job">{`${job.verb} ${job.label} · ${job.stage}`}</span>
      <button aria-label="Cancel job" disabled={job.cancelDisabled} onClick={() => run({ kind: 'cancel' })}>Cancel</button>
    </>}
    {retry.state === 'failed' && <>
      <span role="alert" className="ask error" title={retry.message}>{retry.message}</span>
      <button className="keep" onClick={retryNow}>Retry</button>
    </>}
    {retry.state === 'running' && <span role="status" className="bid keep">Retrying…</span>}
    </div>
    <div className="actions">
      <button disabled={!base} onClick={() => base && run({ kind: 'screenshot', ...base })}>Screenshot</button>
      <button disabled={!base} onClick={async () => { if (base && await run({ kind: 'copy', ...base })) setCopied(true) }}>{copied ? 'Copied' : 'Copy link'}</button>
      <span className="muted">Export</span>
      {(['json', 'csv'] as const).map(format => <button key={format} disabled={!base}
        aria-label={target ? `Export ${target.kind} as ${format.toUpperCase()}` : `Export as ${format.toUpperCase()}`}
        onClick={() => base && run({ kind: 'export', format, ns: base.ns, day: base.day, target })}>{format.toUpperCase()}</button>)}
      <button onClick={onHelp}>Help</button>
    </div>
  </div>
}

export function HelpDialog({ dialog }: { dialog: RefObject<HTMLDialogElement | null> }) {
  return <dialog ref={dialog} className="popup help" aria-label="Keyboard shortcuts">
    <strong>Keyboard shortcuts</strong>
    <dl>{shortcuts.map(({ keys, name }) => <div key={name}><dt>{name}</dt><dd><kbd>{keys}</kbd></dd></div>)}</dl>
    <div className="flex justify-end"><button onClick={() => dialog.current?.close()}>Close</button></div>
  </dialog>
}
