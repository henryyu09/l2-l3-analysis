export const intervals = { '100ms': 100, '1s': 1000, '5s': 5000, '15s': 15000, '1m': 60000 }
export const depths = { 'Top 5': 5, 'Top 10': 10, 'Top 25': 25, 'All': 0 }
export const queues = ['Bid', 'Ask', 'Both'] as const
export const probabilities = ['Raw', 'Calibrated', 'Both'] as const
const PROFILE_ROWS_DEFAULT = 30
export const PROFILE_ROWS_MIN = 10
export const PROFILE_ROWS_MAX = 120
const PROFILE_WIDTH_DEFAULT = 22
export const PROFILE_WIDTH_MIN = 10
export const PROFILE_WIDTH_MAX = 50
export type Display = {
  interval: keyof typeof intervals; markers: boolean; depth: keyof typeof depths
  queue: typeof queues[number]; probability: typeof probabilities[number]
  mode: string; sort: string; minimum: string; sideFilter: string; aggressor: boolean; accumulated: boolean
  volumeBars: boolean; volumeProfile: boolean; valueArea: boolean
  profileRows: number; profileWidth: number
}
const defaults: Display = {
  interval: '1s', markers: false, depth: 'Top 10', queue: 'Both', probability: 'Calibrated',
  mode: 'Tape', sort: 'Time', minimum: '', sideFilter: 'All', aggressor: true, accumulated: true,
  volumeBars: true, volumeProfile: false, valueArea: true,
  profileRows: PROFILE_ROWS_DEFAULT, profileWidth: PROFILE_WIDTH_DEFAULT,
}
export const presets: Record<string, Display> = {
  Default: defaults,
  'Ladder Focus': { ...defaults, depth: 'Top 25', mode: 'Spawn' },
  'Chart Review': { ...defaults, interval: '15s', depth: 'Top 5', markers: true, probability: 'Both', mode: 'Bar' },
}

export const validMinimum = (value: string) => value === '' || (/^\d+$/.test(value) && Number.isSafeInteger(+value))

function clampProfile(value: unknown, min: number, max: number, fallback: number) {
  return typeof value === 'number' && Number.isFinite(value)
    ? Math.min(max, Math.max(min, Math.round(value))) : fallback
}
export const clampProfileRows = (value: unknown) => clampProfile(value, PROFILE_ROWS_MIN, PROFILE_ROWS_MAX, PROFILE_ROWS_DEFAULT)
export const clampProfileWidth = (value: unknown) => clampProfile(value, PROFILE_WIDTH_MIN, PROFILE_WIDTH_MAX, PROFILE_WIDTH_DEFAULT)

export function loadDisplay(key: string, storage = () => window.localStorage): Display {
  try {
    const d = JSON.parse(storage().getItem(key) ?? 'null')
    if (d && Object.keys(intervals).includes(d.interval) && Object.keys(depths).includes(d.depth) &&
        queues.includes(d.queue) && probabilities.includes(d.probability) && ['Tape','Bar','Spawn'].includes(d.mode) &&
        ['Time','Price','Size','Accumulated'].includes(d.sort) && ['All','Buy','Sell'].includes(d.sideFilter) &&
        typeof d.minimum === 'string' && validMinimum(d.minimum) &&
        [d.markers, d.aggressor, d.accumulated].every(v => typeof v === 'boolean') &&
        [d.volumeBars, d.volumeProfile, d.valueArea].every(v => v === undefined || typeof v === 'boolean'))
      return { ...d, volumeBars: d.volumeBars ?? defaults.volumeBars,
        volumeProfile: d.volumeProfile ?? defaults.volumeProfile, valueArea: d.valueArea ?? defaults.valueArea,
        profileRows: clampProfileRows(d.profileRows), profileWidth: clampProfileWidth(d.profileWidth) }
  } catch { /* Invalid JSON or unavailable storage. */ }
  return defaults
}
