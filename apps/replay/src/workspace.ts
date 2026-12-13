import type { Bookmark, Bounds } from './navigation'
import type { Frame, Links, Side } from './plots'

const key = 'replay:workspace:v1'
// The names of the prepared datasets, as the browser and the cache manager show them.
export const datasets = { bear: 'ESH25', esu24: 'ESU24', dataset9: 'June 2026 · dataset9' }
export const bookmarkLimit = 100
export const speeds = [.1, .25, .5, 1, 2, 5, 10, 'max'] as const
export const tabs = ['Spawn', 'Event', 'Day'] as const
export type Tab = typeof tabs[number]
export type Library = { recent: string[]; favorites: string[] }
export type View = { links: Links; inspect: boolean; tab: Tab; bookmarks: Bookmark[] }
export const defaults: View = {
  links: { wick: true, ladder: true, tape: true, queue: true, probabilities: true },
  inspect: true, tab: 'Spawn', bookmarks: [],
}
export type Cursor = {
  ns: string; speed: Frame['speed']; sessionOnly: boolean; source: Frame['selection']['source']
  event: number | null; pin: { index: number; side: Side; ns: string } | null
}
type Snapshot = View & { cursor: Cursor }

export function cursor({ speed, sessionOnly, selection }: Frame): Cursor {
  const { ns, source, event, spawn, pinned } = selection
  const pin = pinned && spawn ? { index: spawn.index, side: spawn.side, ns: spawn.ns } : null
  return { ns, speed, sessionOnly, source, event: event?.index ?? null, pin }
}

export function opened(library: Library, id: string): Library {
  return { ...library, recent: [id, ...library.recent.filter(item => item !== id)].slice(0, 10) }
}

export function favorite(library: Library, id: string): Library {
  const { favorites } = library
  return { ...library, favorites: favorites.includes(id) ? favorites.filter(item => item !== id) : [...favorites, id] }
}

const ids = (list: unknown) => Array.isArray(list) && list.every(id =>
  typeof id === 'string' && /^[a-z0-9_-]+:\d{4}-\d{2}-\d{2}$/.test(id)) && new Set(list).size === list.length
const index = (n: number) => Number.isSafeInteger(n) && n >= 0
const timestamp = (ns: string) => typeof ns === 'string' && /^\d{19}$/.test(ns)

function readCursor(c: Cursor): Cursor | undefined {
  if (!c || !timestamp(c.ns) || !speeds.some(speed => speed === c.speed) || typeof c.sessionOnly !== 'boolean' ||
      !['time', 'spawn', 'event'].includes(c.source) || (c.event !== null && !index(c.event))) return
  const { ns, speed, sessionOnly, source, event, pin } = c
  if (pin !== null && (!pin || !index(pin.index) || !timestamp(pin.ns) || !['BID', 'ASK'].includes(pin.side))) return
  return { ns, speed, sessionOnly, source, event, pin: pin && { index: pin.index, side: pin.side, ns: pin.ns } }
}

export function inStream(bookmarks: Bookmark[], [begin, end]: Bounds) {
  const covered: Bookmark[] = []
  const seen = new Set<number>()
  for (const b of bookmarks) {
    if (b.time < begin || b.time > end || seen.has(b.id)) continue
    seen.add(b.id)
    covered.push(b)
    if (covered.length === bookmarkLimit) break
  }
  return covered.sort((a, b) => a.time - b.time)
}

// Cache writes in memory even when the browser refuses storage access.
export function workspaceStore() {
  const memory = new Map<string, string>()
  function read(k: string) {
    try {
      const data = JSON.parse(memory.get(k) ?? localStorage.getItem(k) ?? 'null')
      if (data?.version === 1) return data
    } catch { /* Missing or corrupt. */ }
  }
  function write(k: string, data: object) {
    const json = JSON.stringify({ ...data, version: 1 })
    if (memory.get(k) === json) return
    memory.set(k, json)
    try { localStorage.setItem(k, json) } catch { /* Session only. */ }
  }
  return {
    library(): Library {
      const data = read(key)
      return ids(data?.recent) && ids(data?.favorites)
        ? { recent: data.recent.slice(0, 10), favorites: data.favorites } : { recent: [], favorites: [] }
    },
    organize(library: Library) { write(key, library) },
    saveFrame(id: string, view: View, frame: Frame) {
      // A pause, job or loop clear can publish the same transient position at a new version.
      const held = frame.transientCursor ? this.load(id)?.cursor : undefined
      this.save(id, { ...view, cursor: held ?? cursor(frame) })
    },
    save(id: string, { cursor, inspect, tab, links, bookmarks }: Snapshot) {
      write(`${key}:${id}`, { cursor, inspect, tab, links,
        bookmarks: bookmarks.map(({ time, id, name, note }) => ({ id, name, note, timeNs: Math.round(time * 1e9) })) })
    },
    load(id: string): Snapshot | undefined {
      const data = read(`${key}:${id}`)
      const cursor = readCursor(data?.cursor)
      if (!cursor || typeof data.inspect !== 'boolean' || !tabs.includes(data.tab) ||
          !Object.keys(defaults.links).every(k => typeof data.links?.[k] === 'boolean') || !Array.isArray(data.bookmarks)) return
      const { inspect, tab } = data
      const { wick, ladder, tape, queue, probabilities } = data.links
      const links = { wick, ladder, tape, queue, probabilities }
      const bookmarks: Bookmark[] = []
      for (const b of data.bookmarks) {
        if (b && index(b.id) && b.id < Number.MAX_SAFE_INTEGER &&
            index(b.timeNs) && b.timeNs <= 86400e9 && typeof b.name === 'string' && b.name.trim() &&
            b.name.length <= 80 && typeof b.note === 'string' && b.note.length <= 300) {
          bookmarks.push({ id: b.id, name: b.name, note: b.note, time: b.timeNs / 1e9 })
        }
      }
      return { cursor, inspect, tab, links, bookmarks }
    },
  }
}

const controlTimeoutMs = 5000

export function controlQueue<Args extends unknown[]>(invoke: (...args: Args) => Promise<number>, report: (error?: string) => void) {
  let pending = Promise.resolve()
  function control(...args: Args) {
    const request = pending.then(() => {
      // Race each invoke separately so a late IPC reply cannot advance a retry.
      const reply = invoke(...args)
      let timer: ReturnType<typeof setTimeout>
      const timeout = new Promise<never>((_, reject) => {
        timer = setTimeout(() => reject(new Error('Control timed out')), controlTimeoutMs)
      })
      return Promise.race([reply, timeout]).finally(() => clearTimeout(timer))
    })
    pending = request.then(() => report(), error => report(String(error)))
    return request
  }
  return { control, get pending() { return pending } }
}

// A rejected command or missing frame leaves the workspace open for retry.
export function waitForPause(request: Promise<number>, playback: {
  getState(): { frame?: Frame }
  subscribe(listener: () => void): () => void
}) {
  let unsubscribe: () => void
  let timer: ReturnType<typeof setTimeout>
  return new Promise<void>((resolve, reject) => {
    let version: number | undefined
    function check() {
      const { frame } = playback.getState()
      if (version !== undefined && frame && !frame.playing && frame.version >= version) resolve()
    }
    unsubscribe = playback.subscribe(check)
    timer = setTimeout(() => reject(new Error('Pause timed out')), controlTimeoutMs)
    request.then(result => { version = result; check() }, reject)
  }).finally(() => {
    clearTimeout(timer)
    unsubscribe()
  })
}

export function saveDue(frame: Frame, previous: Frame | undefined, elapsedMs: number) {
  return frame.version !== previous?.version || frame.playing !== previous.playing || (frame.playing && elapsedMs >= 2000)
}
