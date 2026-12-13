// Import wizard vocabulary and state machine: the three steps of one import, the
// text of a bundle day and the text of a converted day. Pure, so node --test
// reads every transition without a DOM.

// One day of one bundle is the unit that an import converts, because a bundle
// holds whole UTC days and each of them lands as its own converted file.
export type Pick = { path: string; day: string }
export type BundleRow = {
  path: string; name: string; day: string | null; dataset: string | null
  symbol: string | null; status: 'ready' | 'session' | 'duplicate' | 'invalid'; reason: string | null
}
export type Plan = { days: BundleRow[] }
export type Outcome = {
  id: string; name: string; dataset: string | null; day: string | null
  status: 'imported' | 'failed' | 'skipped'; reason: string | null; replay: boolean; sessionPending?: boolean
}
// The report of one import job. The job id names the job, so the wizard never
// reads the report of an earlier one, and cancelled is the terminal result of
// the sidecar, never a guess from the renderer.
export type Report = { days: Outcome[]; cancelled: boolean; error: string | null; job: number }

export const many = (count: number, name: string) => `${count} ${name}${count === 1 ? '' : 's'}`
export const same = (one: Pick, other: Pick) => one.path === other.path && one.day === other.day

// A wizard holds one visible step. A picked bundle keeps its rows and its picks
// across a cancel and a failure, so a retry needs no new pick.
export type Wizard =
  | { step: 'pick'; rows: BundleRow[]; selected: Pick[]; message: string | null }
  | { step: 'convert'; rows: BundleRow[]; selected: Pick[] }
  | { step: 'done'; rows: BundleRow[] }

export const idle: Wizard = { step: 'pick', rows: [], selected: [], message: null }

// The day that one row converts, or null when the row cannot convert. A file
// that holds several days gains one row per day, so each day is its own pick.
export function pickOf(row: BundleRow): Pick | null {
  return (row.status === 'ready' || row.status === 'session') && row.day ? { path: row.path, day: row.day } : null
}

// Every day that can convert starts selected, so one pick and one click import
// the days of a bundle, and a day that cannot convert is never offered.
export function picked(plan: Plan): Wizard {
  const rows = plan.days ?? []
  return { step: 'pick', rows, selected: rows.flatMap(row => pickOf(row) ?? []), message: null }
}

export function holds(state: Wizard, pick: Pick): boolean {
  return state.step !== 'done' && state.selected.some(item => same(item, pick))
}

// The picks that a run of this step converts. A finished run holds none.
export function chosen(state: Wizard): Pick[] {
  return state.step === 'done' ? [] : state.selected
}

export function toggled(state: Wizard, pick: Pick): Wizard {
  if (state.step !== 'pick') return state
  if (!state.rows.some(row => { const own = pickOf(row); return !!own && same(own, pick) })) return state
  const rest = state.selected.filter(item => !same(item, pick))
  const selected = rest.length === state.selected.length ? [...state.selected, pick] : rest
  return { step: 'pick', rows: state.rows, selected, message: null }
}

// A run holds the picks that it converts. The first click passes the selection
// and a retry passes the picks of its own stored operation, so both enter the
// same step with the same rows and the same report.
export function started(state: Wizard, picks: Pick[]): Wizard {
  if (!picks.length) return state
  return { step: 'convert', rows: state.rows, selected: picks }
}

export function settled(state: Wizard): Wizard {
  return { step: 'done', rows: state.rows }
}

// A cancel keeps the days that finished, because each one linked into place as
// a whole file, and it discards the day that was still writing. The picks stay,
// so a second click converts only the days that did not land.
export function cancelled(state: Wizard, picks: Pick[], report?: Report): Wizard {
  const done = report ? outcomes(report).filter(day => day.status === 'imported').length : 0
  const message = done
    ? `Import cancelled. ${many(done, 'day')} finished and ${done === 1 ? 'stays' : 'stay'} `
      + 'converted. The unfinished day is discarded.'
    : 'Import cancelled. No converted day was written.'
  const landed = new Map(report?.days.filter(day => day.status !== 'failed').map(day => [day.id, day]))
  const rows = state.rows.map((row): BundleRow => {
    const day = landed.get(`${row.dataset}:${row.day}`)
    if (!day) return row
    return { ...row, status: day.sessionPending ? 'session' : 'duplicate',
      reason: day.replay ? null : day.reason }
  })
  const selected = picks.filter(pick => rows.some(row => {
    const own = pickOf(row)
    return own && same(own, pick)
  }))
  return { step: 'pick', rows, selected, message }
}

// A failure keeps the picked rows and their picks, which is what the retry runs
// again with the same days.
export function failed(state: Wizard, picks: Pick[], message: string): Wizard {
  return { step: 'pick', rows: state.rows, selected: picks, message }
}

// The one decision of an import run, for the first click and for a retry. The
// report must belong to the job that this run started, because a start that
// failed leaves the report of an earlier job in place. A cancelled job returns
// to the pick step with the picks that it kept, so a second click converts only
// the days that did not land.
export function decided(state: Wizard, picks: Pick[], before: number, ok: boolean,
                        report?: Report): Wizard {
  const terminal = report && report.job > before ? report : undefined
  if (!terminal) return failed(state, picks, 'Import did not start')
  if (terminal.cancelled) return cancelled(state, picks, terminal)
  if (ok || terminal.days.length) return settled(state)
  return failed(state, picks, terminal.error ?? 'Import failed')
}

// A row states the dataset it belongs to and the day it holds. A bundle that no
// dataset can take states its own file name instead.
export function label(row: BundleRow): string {
  return row.dataset && row.day ? `${row.dataset} · ${row.day}` : row.name
}

// One sentence per row that cannot convert. A converted day names itself, so the
// pick step never hides which day a duplicate refusal is about.
export function note(row: BundleRow): string | null {
  if (row.status === 'session') return 'Converted. Prepare session only'
  if (row.status === 'duplicate') return row.reason ?? `${label(row)} is already converted`
  if (row.status === 'invalid') return row.reason ?? `Cannot read ${row.name}`
  return null
}

export function outcomes(report: Report): Outcome[] {
  return report.days ?? []
}

export function failures(report: Report): Outcome[] {
  return outcomes(report).filter(day => day.status === 'failed')
}

export function summary(report: Report): string {
  const count = (status: Outcome['status']) => outcomes(report).filter(day => day.status === status).length
  const parts = [`${count('imported')} imported`]
  if (count('skipped')) parts.push(`${count('skipped')} skipped`)
  if (count('failed')) parts.push(`${count('failed')} failed`)
  return parts.join(', ')
}

export function outcomeLabel(day: Outcome): string {
  return day.dataset && day.day ? `${day.dataset} · ${day.day}` : day.name
}

// A failed day carries its reason, and a converted day states whether the day can
// open for replay, so the last step never claims a replay that cannot start. A
// day that needs a file states which one.
export function outcomeNote(day: Outcome): string {
  if (day.status === 'failed') return day.reason ?? 'Conversion failed'
  if (day.status === 'skipped') return day.reason ?? 'Already converted'
  if (day.replay) return 'Opens for replay'
  return day.reason ?? 'Converted. This day needs its stored session to open for replay'
}

// The message that the retry operation reports, with every failed day and why.
export function failure(failed: readonly Outcome[]): string {
  if (!failed.length) return ''
  const named = failed.map(day => `${outcomeLabel(day)} (${day.reason ?? 'unknown error'})`)
  return failed.length === 1
    ? `${outcomeLabel(failed[0])} failed: ${failed[0].reason ?? 'unknown error'}`
    : `${failed.length} days failed: ${named.join(', ')}`
}
