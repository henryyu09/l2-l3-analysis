import type { CacheAction } from './cache'
import type { DayStamp, ExportFormat, ExportTarget, SliceRequest } from './export'
import type { Pick } from './import'
import type { Cursor } from './workspace'

export type DayTarget = { id: string; date: string; replay: boolean }
// Preserve the original request once its target is known.
export type Operation =
  | { kind: 'load'; day: DayTarget; cursor?: Cursor }
  | { kind: 'export'; format: ExportFormat; day: DayStamp; target?: ExportTarget; ns: string }
  | { kind: 'slice'; format: ExportFormat; day: DayStamp; request: SliceRequest }
  | { kind: 'cache'; action: CacheAction; day: DayStamp }
  | { kind: 'import'; days: Pick[] }
  | { kind: 'screenshot'; day: DayStamp; ns: string }
  | { kind: 'copy'; day: DayStamp; ns: string }
  | { kind: 'cancel' }
  | { kind: 'refresh' }

export type Retry =
  | { state: 'idle' }
  | { state: 'failed'; operation: Operation; message: string }
  | { state: 'running'; operation: Operation }

export const idle: Retry = { state: 'idle' }

export function failed(operation: Operation, error: unknown): Retry {
  const message = error instanceof Error ? error.message : String(error)
  return { state: 'failed', operation, message: message.trim() || 'Operation failed' }
}

export function start(retry: Retry): Retry {
  return retry.state === 'failed' ? { state: 'running', operation: retry.operation } : retry
}

// The state write is synchronous, so a second concurrent click sees running.
export async function retryOnce(
  store: { getState(): { retry: Retry }; setState(state: { retry: Retry }): void },
  run: (operation: Operation) => Promise<boolean>,
) {
  const state = store.getState().retry
  if (state.state !== 'failed') return false
  store.setState({ retry: start(state) })
  return run(state.operation)
}
