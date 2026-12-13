import { volatilityWindows, type VolatilityWindow } from './indicators.ts'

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
  sessionBands: boolean; regimeBands: boolean
  vwap: boolean; volatility: boolean; volatilityWindow: VolatilityWindow
  largeTrades: boolean; auctions: boolean; regimeChanges: boolean; priorLevels: boolean
  // The overlay day as a day id, or an empty string while the overlay is off.
  overlay: string
}
const defaults: Display = {
  interval: '1s', markers: false, depth: 'Top 10', queue: 'Both', probability: 'Calibrated',
  mode: 'Tape', sort: 'Time', minimum: '', sideFilter: 'All', aggressor: true, accumulated: true,
  volumeBars: true, volumeProfile: false, valueArea: true,
  profileRows: PROFILE_ROWS_DEFAULT, profileWidth: PROFILE_WIDTH_DEFAULT,
  sessionBands: false, regimeBands: false,
  vwap: false, volatility: false, volatilityWindow: '20 bars',
  largeTrades: false, auctions: false, regimeChanges: false, priorLevels: false,
  overlay: '',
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

// One invalid field falls back on its own, so the other saved fields survive.
function toggle(value: unknown, fallback: boolean) {
  return typeof value === 'boolean' ? value : fallback
}

function windowOf(value: unknown, fallback: VolatilityWindow) {
  return typeof value === 'string' && value in volatilityWindows ? value as VolatilityWindow : fallback
}

// The overlay names another day of the same dataset, so an invalid record falls
// back to off and the loaded day keeps its own single-day axis.
function overlayOf(value: unknown) {
  return typeof value === 'string' && /^[a-z0-9_-]+:\d{4}-\d{2}-\d{2}$/.test(value) ? value : defaults.overlay
}

export function loadDisplay(key: string, storage = () => window.localStorage): Display {
  try {
    const d = JSON.parse(storage().getItem(key) ?? 'null')
    if (d && Object.keys(intervals).includes(d.interval) && Object.keys(depths).includes(d.depth) &&
        queues.includes(d.queue) && probabilities.includes(d.probability) && ['Tape','Bar','Spawn'].includes(d.mode) &&
        ['Time','Price','Size','Accumulated'].includes(d.sort) && ['All','Buy','Sell'].includes(d.sideFilter) &&
        typeof d.minimum === 'string' && validMinimum(d.minimum) &&
        [d.markers, d.aggressor, d.accumulated].every(v => typeof v === 'boolean'))
      return { ...d, volumeBars: toggle(d.volumeBars, defaults.volumeBars),
        volumeProfile: toggle(d.volumeProfile, defaults.volumeProfile), valueArea: toggle(d.valueArea, defaults.valueArea),
        profileRows: clampProfileRows(d.profileRows), profileWidth: clampProfileWidth(d.profileWidth),
        sessionBands: toggle(d.sessionBands, defaults.sessionBands), regimeBands: toggle(d.regimeBands, defaults.regimeBands),
        vwap: toggle(d.vwap, defaults.vwap), volatility: toggle(d.volatility, defaults.volatility),
        volatilityWindow: windowOf(d.volatilityWindow, defaults.volatilityWindow),
        largeTrades: toggle(d.largeTrades, defaults.largeTrades), auctions: toggle(d.auctions, defaults.auctions),
        regimeChanges: toggle(d.regimeChanges, defaults.regimeChanges),
        priorLevels: toggle(d.priorLevels, defaults.priorLevels), overlay: overlayOf(d.overlay) }
  } catch { /* Invalid JSON or unavailable storage. */ }
  return defaults
}
