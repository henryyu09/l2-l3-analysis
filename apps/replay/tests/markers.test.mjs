import assert from 'node:assert/strict'
import test from 'node:test'
import { loadDisplay, presets } from '../src/display.ts'
import { auctionMarkers, chartOffsets, LargeTrades, largeTradeQuantile, markerAvailability, markerCap, markerKinds,
  markerRows, markerStripHeight, markerWidth, outcomeMarkers, packMarkers, regimeMarkers, visibleWindow,
  warmupPrints } from '../src/markers.ts'

// Prints as the sidecar packs them: milliseconds from the open, tick quarters,
// traded size and the nanoseconds inside that millisecond.
const quads = rows => rows.flatMap(([ms, size = 1, ns = 0, price = 8000]) => [ms, price, size, ns])
const minute = 60e9
const hour = 3600e9
// One bar of one second, in nanoseconds from the open.
const bar = 1e9
const view = (from, to) => ({ from, to })
// The bars that the chart draws in a window, as instants from the open.
const drawn = (from, count, step = bar) => Array.from({ length: count }, (_, i) => from + i * step)
const fit = (bars, barSpacing = 6) => ({ bars, barSpacing, firstX: 3 })

// A print of one lot every 50 ms holds the quantile below every threshold, so a
// wide print never hides behind the warm-up fallback.
const steady = Array.from({ length: warmupPrints + 500 }, (_, i) => [i * 50, 1])

test('the threshold and the pack read only the prints at or before the playhead', () => {
  const prints = quads([[0, 1], [1000, 1], [2000, 60], [3000, 900]])
  // Three prints are inside the warm-up, so the transport threshold holds.
  assert.equal(new LargeTrades(prints).threshold(3, 50), 50)
  // The 60-lot print sits at the playhead and the 900-lot print sits after it, so
  // the pack holds the first one only, at its own instant.
  const walked = new LargeTrades(prints)
  walked.threshold(3, 50)
  assert.deepEqual(walked.markers(3, 50, view(0, hour)), [{ at: 2e9, kind: 'large', size: 60, print: 2 }])
  // A playhead past the 900-lot print picks it up, so the bound is the count.
  assert.equal(walked.markers(4, 50, view(0, hour)).length, 2)
})

test('a print that would qualify only with future data is never marked', () => {
  // The prefix of 3000 prints has a 99.9th percentile of 70 lots: 2995 one-lot
  // prints, a 65-lot print, three 70-lot prints and one 100-lot print.
  const rows = Array.from({ length: 2995 }, (_, i) => [i * 50, 1])
  rows.push([149750, 65], [149800, 70], [149850, 70], [149900, 70], [149950, 100])
  // A later crowd of 1000 sixty-lot prints would drag the percentile down to 65
  // and light up the 65-lot print, so any leak of later data changes the pack.
  const future = Array.from({ length: 1000 }, (_, i) => [150000 + i * 10, 60])
  const archive = quads([...rows, ...future])
  const at = rows.length
  const sizes = new LargeTrades(archive)
  assert.equal(sizes.threshold(at, 50), 70)
  const marked = sizes.markers(at, 70, view(0, hour))
  assert.deepEqual(marked.map(marker => marker.size), [70, 70, 70, 100])
  // A walk that reached the end of the tape still answers the earlier instant
  // from the earlier prefix alone.
  sizes.threshold(archive.length / 4, 50)
  assert.equal(sizes.threshold(at, 50), 70)
  assert.deepEqual(sizes.markers(at, 70, view(0, hour)), marked)
  // The future prints never enter the pack at the earlier playhead, however
  // large they are.
  const huge = quads([...rows, [200000, 900]])
  const capped = new LargeTrades(huge)
  assert.equal(capped.threshold(at, 50), 70)
  assert.deepEqual(capped.markers(at, 70, view(0, hour)), marked)
})

test('the causal quantile raises the threshold above the transport value', () => {
  // Every hundredth print is 80 lots, so the 99.9th percentile is 80. The single
  // 60-lot print would pass the transport threshold, so the exclusion below fails
  // if the causal threshold stops applying.
  const rows = Array.from({ length: warmupPrints * 2 }, (_, i) => [i * 50, i % 100 === 0 ? 80 : 1])
  rows[1500][1] = 60
  const heavy = quads(rows)
  const sizes = new LargeTrades(heavy)
  const at = heavy.length / 4
  assert.equal(sizes.threshold(at, 50), 80)
  const marked = sizes.markers(at, sizes.threshold(at, 50), view(0, hour))
  assert.ok(marked.some(marker => marker.size === 80))
  assert.deepEqual(marked.filter(marker => marker.size === 60), [])
  assert.equal(sizes.markers(at, 50, view(0, hour)).filter(marker => marker.size === 60).length, 1)
})

test('the quantile keeps an exact size above the last histogram bucket', () => {
  // Twelve prints of 512 lots and more sit above the histogram, and the 99.9th
  // percentile is the ninth of them, so a clamped bucket would report 511.
  const tail = [512, 513, 514, 515, 516, 517, 518, 519, 520, 521, 522, 523]
  const rows = Array.from({ length: 2988 }, (_, i) => [i * 10, 1])
  tail.forEach((size, i) => rows.push([30000 + i * 10, size]))
  const sizes = new LargeTrades(quads(rows))
  assert.equal(sizes.threshold(rows.length, 50), 520)
  // A playhead below the tail answers from the histogram again.
  assert.equal(sizes.threshold(2988, 50), 50)
})

test('the quantile is the documented one and never falls under the transport', () => {
  assert.equal(largeTradeQuantile, 0.999)
  const sizes = new LargeTrades(quads(steady))
  assert.equal(sizes.threshold(steady.length, 50), 50)
  // A print beyond the archive bound never raises the count or the threshold.
  assert.equal(sizes.threshold(steady.length + 1000, 50), 50)
  assert.equal(sizes.markers(steady.length + 1000, 1, view(0, hour)).length, steady.length)
  // The first 2048 prints hold the transport threshold, and the print after them
  // is the first to read the quantile.
  const edge = quads(Array.from({ length: warmupPrints + 1 }, (_, i) => [i * 50, i < 2040 ? 1 : 80]))
  const warm = new LargeTrades(edge)
  assert.equal(warm.threshold(warmupPrints, 50), 50)
  assert.equal(warm.threshold(warmupPrints + 1, 50), 80)
})

test('one pack holds each class once per instant and keeps the largest print', () => {
  const pack = packMarkers([
    { at: 5e9, kind: 'regime', size: 0 },
    { at: 2e9, kind: 'large', size: 60 },
    { at: 2e9, kind: 'large', size: 90 },
    { at: 2e9, kind: 'auction', size: 113 },
    { at: 1e9, kind: 'fill', size: 0 },
    { at: 1e9, kind: 'toxic', size: 0 },
    { at: 9e9, kind: 'fill', size: 0 },
  ], view(0, 10e9), markerKinds, fit(drawn(0, 10)))
  assert.deepEqual(pack.map(marker => [marker.at / 1e9, marker.kind, marker.size]), [
    [1, 'fill', 0], [1, 'toxic', 0], [2, 'large', 90], [2, 'auction', 113], [5, 'regime', 0], [9, 'fill', 0],
  ])
})

test('a class that is off draws nothing and the rows follow the toggles', () => {
  const markers = [{ at: 2e9, kind: 'large', size: 60 }, { at: 3e9, kind: 'auction', size: 113 }]
  const all = { large: true, auctions: true, regime: true }
  assert.deepEqual(packMarkers(markers, view(0, minute), [], fit(drawn(0, 60))), [])
  assert.deepEqual(packMarkers(markers, view(0, minute), ['auction'], fit(drawn(0, 60))).map(marker => marker.kind),
    ['auction'])
  assert.deepEqual(markerRows({ markers: false, largeTrades: false, auctions: false, regimeChanges: false }, all), [])
  assert.deepEqual(markerRows({ markers: true, largeTrades: true, auctions: true, regimeChanges: true }, all),
    markerKinds)
  assert.deepEqual(markerRows({ markers: false, largeTrades: true, auctions: false, regimeChanges: false }, all),
    ['large'])
  // A saved toggle for a class that the loaded day cannot produce draws no row.
  assert.deepEqual(markerRows({ markers: false, largeTrades: true, auctions: true, regimeChanges: true },
    { large: false, auctions: false, regime: false }), [])
  assert.deepEqual(markerRows({ markers: false, largeTrades: true, auctions: true, regimeChanges: true },
    { large: true, auctions: false, regime: false }), ['large'])
  assert.equal(markerStripHeight(2), 21)
  assert.ok(markerStripHeight(5) > markerStripHeight(2))
})

test('the pack keeps only the visible window and honours the count cap', () => {
  // Three hundred bars of one mark each: the window holds them all, so the cap
  // spreads its marks over the whole window instead of stopping at its edge.
  const window = drawn(0, 300)
  const markers = window.map(at => ({ at, kind: 'fill', size: 0 }))
  markers.push({ at: -bar, kind: 'auction', size: 0 }, { at: 301 * bar, kind: 'regime', size: 0 })
  const pack = packMarkers(markers, view(0, 300 * bar), markerKinds, fit(window))
  assert.ok(pack.every(marker => marker.at >= 0 && marker.at <= 300 * bar))
  assert.equal(pack.length, markerCap)
  assert.ok(pack.at(-1).at > 290 * bar)
})

test('a dense window keeps every class, because the cap is shared across classes', () => {
  // One hundred and fifty bars that each carry a fill and a toxic mark leave three
  // hundred entries, so a stride over the whole list would keep the fills only.
  const markers = drawn(0, 150).flatMap(at => [
    { at, kind: 'fill', size: 0 }, { at, kind: 'toxic', size: 0 }])
  const pack = packMarkers(markers, view(0, 150 * bar), ['fill', 'toxic'], fit(drawn(0, 150)))
  assert.equal(pack.length, markerCap)
  assert.equal(pack.filter(marker => marker.kind === 'fill').length, markerCap / 2)
  assert.equal(pack.filter(marker => marker.kind === 'toxic').length, markerCap / 2)
  assert.ok(pack.at(-1).at > 140 * bar)
})

test('a dominant class cannot spend the slots reserved for sparse classes', () => {
  const bars = drawn(0, 500)
  const markers = bars.map(at => ({ at, kind: 'large', size: 60 }))
  markers.push({ at: bar, kind: 'auction', size: 0 }, { at: bar, kind: 'regime', size: 0 })
  const pack = packMarkers(markers, view(0, 500 * bar), markerKinds, fit(bars))
  assert.equal(pack.length, markerCap)
  assert.deepEqual(pack.filter(m => m.kind !== 'large').map(m => m.kind), ['auction', 'regime'])
})

test('the largest simultaneous trade keeps its archive index through packing', () => {
  const trades = new LargeTrades(quads([[0, 1], [1000, 100], [1000, 60]]))
  const window = view(0, 2 * bar)
  const pack = packMarkers(trades.markers(3, 50, window), window, markerKinds, fit(drawn(0, 3)))
  assert.deepEqual(pack, [{ at: bar, size: 100, kind: 'large', print: 1, x: 9 }])
})

test('density follows the drawn bars, so a trading gap cannot inflate the room', () => {
  // Two bars two hours apart: fifty marks in between draw inside one bar of width,
  // because the chart presses the empty hours to nothing.
  const markers = Array.from({ length: 50 }, (_, i) => ({ at: i * 10e9, kind: 'large', size: 60 }))
  const gap = packMarkers(markers, view(0, 2 * hour), ['large'], fit(drawn(0, 2, 2 * hour)))
  assert.equal(gap.length, 1)
  assert.equal(gap[0].at, 0)
  const times = drawn(0, 50, hour)
  const roomy = packMarkers(times.map(at => ({ at, kind: 'large', size: 60 })),
    view(0, 50 * hour), ['large'], fit(times))
  assert.deepEqual(roomy.map(m => m.x), times.map((_, i) => 3 + i * 6))
})

test('clustered prints and adjacent bar edges never overlap within a row', () => {
  const bars = drawn(0, 150)
  const cluster = Array.from({ length: 295 }, (_, i) => ({ at: i, kind: 'large', size: 60 + i }))
  const markers = [...cluster, ...markerKinds.flatMap(kind => [
    { at: 2 * bar - 1, kind, size: 70 }, { at: 2 * bar + 1, kind, size: 80 },
    { at: 4 * bar, kind, size: 60 },
  ])]
  const pack = packMarkers(markers, view(0, 150 * bar), markerKinds, fit(bars, 2.5))
  assert.equal(markerWidth(2.5), 2)
  for (const kind of markerKinds) {
    const row = pack.filter(m => m.kind === kind)
    const times = kind === 'large' ? [294, 2 * bar + 1, 4 * bar] : [2 * bar + 1, 4 * bar]
    assert.deepEqual(row.map(m => m.at), times)
    for (let i = 1; i < row.length; i++) assert.ok(row[i].x - row[i - 1].x >= markerWidth(2.5))
  }
})

test('the first 500 microseconds of a bar reserve the trailing chart slot', () => {
  const start = Date.UTC(2025, 2, 10, 22)
  const times = [[start / 1000], [start / 1000 + 1]]
  assert.deepEqual(chartOffsets(times, start, bar), [0, bar])
  const limit = bar + 500_000
  const bars = chartOffsets(times, start, limit)
  assert.deepEqual(bars, [0, bar, limit])
  const mark = { at: limit, kind: 'large', size: 60 }
  assert.equal(packMarkers([mark], view(0, limit), markerKinds, fit(bars))[0].x, 15)
})

test('the window ends on the exact playhead instant, so a mark on it still draws', () => {
  const startMs = Date.UTC(2025, 2, 10, 22)
  const limit = 1234567890
  const mark = { at: limit, kind: 'large', size: 60 }
  const layout = fit(drawn(0, 2))
  // The chart reports the window truncated to the millisecond, and the mark sits
  // on the exact instant inside it.
  assert.deepEqual(visibleWindow(startMs, startMs + 1234, startMs, 0), { from: 0, to: 1234e6 })
  assert.equal(packMarkers([mark], visibleWindow(startMs, startMs + 1234, startMs, 0), ['large'], layout).length, 0)
  assert.deepEqual(visibleWindow(startMs, startMs + 1234, startMs, limit), { from: 0, to: limit })
  assert.equal(packMarkers([mark], visibleWindow(startMs, startMs + 1234, startMs, limit), ['large'], layout).length, 1)
})

test('outcome, auction and regime marks never pass the playhead', () => {
  const startMs = Date.UTC(2025, 2, 10, 22)
  const startNs = startMs * 1e6
  const bars = [[startMs / 1000, false], [startMs / 1000 + 1, true], [startMs / 1000 + 2, false]]
  assert.deepEqual(outcomeMarkers(bars, startMs, 1.5e9).map(marker => [marker.at, marker.kind]), [
    [0, 'fill'], [bar, 'fill'], [bar, 'toxic'],
  ])
  assert.deepEqual(outcomeMarkers(bars, startMs, 1.5e9).map(marker => marker.at + startNs),
    [startNs, startNs + bar, startNs + bar])
  assert.deepEqual(auctionMarkers([0, 120], 60 * bar).map(marker => marker.at), [0])
  assert.deepEqual(regimeMarkers([[0, 'low'], [600, 'mid'], [900, null], [1200, 'unassigned']], 300 * bar)
    .map(marker => [marker.at, marker.kind]), [[0, 'regime']])
  assert.equal(regimeMarkers([[600, 'mid']], 300 * bar).length, 0)
})

test('the visible window converts from epoch milliseconds to nanoseconds from the open', () => {
  // The chart reports its range in epoch milliseconds and every marker instant is
  // an offset, so the two units meet in this one conversion.
  const startMs = Date.UTC(2025, 2, 10, 22)
  assert.deepEqual(visibleWindow(startMs + 1000, startMs + 9000, startMs, 0), { from: 1e9, to: 9e9 })
  const markers = [{ at: 5e9, kind: 'large', size: 60 }]
  const rows = ['large']
  const bars = fit(drawn(0, 10))
  assert.equal(packMarkers(markers, visibleWindow(startMs, startMs + 10e3, startMs, 0), rows, bars).length, 1)
  assert.equal(packMarkers(markers, visibleWindow(startMs, startMs + 6e3, startMs, 0), rows, bars).length, 1)
  assert.equal(packMarkers(markers, visibleWindow(startMs, startMs + 4e3, startMs, 0), rows, bars).length, 0)
})

test('a class without a source in the loaded day stays off the header', () => {
  const frame = (auctions, regimeChanges, largestTrade) => ({ auctions, regimeChanges, largeTrade: 50, largestTrade })
  assert.deepEqual(markerAvailability(frame([], [[0, 'mid']], 60)), { large: true, auctions: false, regime: true })
  assert.deepEqual(markerAvailability(frame([0], [[0, null], [60, 'unassigned']], 49)),
    { large: false, auctions: true, regime: false })
  // A print of exactly the transport threshold can still be marked.
  assert.deepEqual(markerAvailability(frame([], [], 50)), { large: true, auctions: false, regime: false })
  // A frame that carries no field offers the class instead of failing.
  assert.deepEqual(markerAvailability({}), { large: true, auctions: false, regime: false })
  assert.deepEqual(markerAvailability(), { large: true, auctions: false, regime: false })
})

test('marker toggles load by day key, fall back per field and default off', () => {
  const saved = new Map()
  const storage = () => ({
    getItem: key => saved.get(key) ?? null,
    setItem: (key, value) => saved.set(key, value),
  })
  const key = date => `replay:display:v1:bear:${date}`
  const day = { ...presets.Default, largeTrades: true, auctions: true, regimeChanges: true }
  storage().setItem(key('2025-03-11'), JSON.stringify(day))
  assert.deepEqual(loadDisplay(key('2025-03-11'), storage), day)
  assert.deepEqual(loadDisplay(key('2025-03-12'), storage), presets.Default)
  const { largeTrades, auctions, regimeChanges, ...old } = presets.Default
  assert.deepEqual(loadDisplay(key('2025-03-12'), () => ({ getItem: () => JSON.stringify(old) })),
    { ...old, largeTrades: false, auctions: false, regimeChanges: false })
  // One invalid toggle falls back alone and keeps every other saved field.
  const bad = value => () => ({ getItem: () => JSON.stringify({ ...day, ...value }) })
  assert.deepEqual(loadDisplay(key('2025-03-11'), bad({ auctions: 'yes' })), { ...day, auctions: false })
  assert.deepEqual(loadDisplay(key('2025-03-11'), bad({ regimeChanges: 1 })), { ...day, regimeChanges: false })
  for (const preset of Object.values(presets)) {
    assert.equal(preset.largeTrades, false)
    assert.equal(preset.auctions, false)
    assert.equal(preset.regimeChanges, false)
  }
})
