export type TimestampLink = { dataset: string; date: string; ns: string }

export function formatLink(dataset: string, date: string, ns: string) {
  return `esreplay://${dataset}:${date}?ns=${ns}`
}

// A round trip rejects impossible calendar dates such as 2025-02-30.
function calendarDate(date: string) {
  const time = Date.parse(`${date}T00:00:00Z`)
  return Number.isFinite(time) && new Date(time).toISOString().startsWith(date)
}

export function parseLink(value: string): TimestampLink | undefined {
  const match = /^esreplay:\/\/([a-z0-9_-]+):(\d{4}-\d{2}-\d{2})\?ns=(\d{19})$/.exec(value.trim())
  return match && calendarDate(match[2]) ? { dataset: match[1], date: match[2], ns: match[3] } : undefined
}

export async function copyLink(dataset: string, date: string, ns: string) {
  const text = formatLink(dataset, date, ns)
  if (window.replay?.copy) await window.replay.copy(text)
  else await navigator.clipboard.writeText(text)
}
