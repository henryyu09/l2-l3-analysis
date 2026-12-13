const { app, dialog, clipboard } = require('electron')
const assert = require('node:assert/strict')
const path = require('node:path')
const { readFile, readdir } = require('node:fs/promises')
const dir = process.argv[2]
app.setPath('userData', dir)
const day = { dataset: 'bear', date: '2025-03-11', id: 'bear:2025-03-11', replay: true,
  spawns: 2, fills: 1, toxic: 0 }
const other = { ...day, date: '2025-03-10', id: 'bear:2025-03-10' }
const frame = {
  // The sidecar stamps every frame with its clock version, and the workspace
  // waits for a settled frame at that version before it opens a new drawer.
  version: 1, day, selection: { ns: '1741699200123456789', source: 'time' },
  index: 1, prints: 3, time: 0, ms: 1741699200123, speed: 1, playing: false, sessionOnly: false,
  stream: [0, 2], coverage: [0, 2], bid: [], ask: [], queue: [], tape: [], bars: [],
  curves: { BID: [], ASK: [] }, interval: 1000, depth: 10, markers: [],
  // One named regime change two seconds before the close, so the strip has a
  // marker inside the four-bar window that the band checks send.
  regimeChanges: [[82798, 'mid']], auctions: [],
  // The day report that a loaded frame carries. Empty levels and no labels keep
  // the dash paths on screen, as a day that cannot supply them would.
  report: {
    session: { open: '2025-03-10 22:00:00', close: '2025-03-11 21:00:00' },
    prints: 3, volume: 4, ticks: { high: 304, low: 300, span: 4 }, vwap: 300.5,
    levels: null, spawns: 2, gaps: 0,
    brier: { samples: 0, raw: null, calibrated: null },
    regimes: { named: [['mid', 2]], decisions: 2, missing: 0 },
  },
}
const close = Date.UTC(2025, 2, 11, 21)
// Three prints over the two minutes before the close: (ms from the open, price
// in tick quarters, size, nanoseconds inside that millisecond). Their VWAP sits
// well below the candle range, so the price scale has to fit the overlay for the
// line to land inside the pane.
const prints = new Int32Array([0, 300, 1, 0, 60000, 304, 2, 0, 119000, 300, 1, 0])
// Two prepared days of derived cache, as the sidecar reports them: real sizes,
// write times and the coverage breaks of the stored decisions.
const artifacts = () => [
  { kind: 'Fill probabilities', bytes: 3145728, modified: '2025-03-11 13:00:00' },
  { kind: 'FIFO checkpoints', bytes: 2097152, modified: '2025-03-11 13:00:01' },
]
const cached = [
  { id: 'bear:2025-03-11', dataset: 'bear', date: '2025-03-11', bytes: 5242880,
    rebuildable: true, artifacts: artifacts() },
  { id: 'bear:2025-03-10', dataset: 'bear', date: '2025-03-10', bytes: 0, rebuildable: true, artifacts: [] },
]
const gaps = { days: [{ id: 'bear:2025-03-11', gaps: 2, total: 3600.5,
  largest: { start: '2025-03-11 08:14:03.250000000', end: '2025-03-11 09:14:03.750000000' },
  missing: [
    { start: '2025-03-11 08:14:03.250000000', end: '2025-03-11 09:14:03.750000000' },
    { start: '2025-03-11 10:00:00.000000000', end: '2025-03-11 10:00:00.500000000' },
  ], covered: 0.9643 }] }
const commands = [], slices = [], cacheActions = [], cacheFails = [], imports = []
// The one bundle that the open dialog hands over, and the path that it never did.
const bundle = '/tmp/replay-smoke-day.dbn.zst'
let current = null, copied, saved, inventoryReads = 0, cacheRunning = 0, cacheError = null
const output = path.join(dir, 'slice.json')
let truncate = false, failCoverage = true, importReports = 0
// The job that the transport gate waits on runs longer than the one that the
// cache manager tests use, so a key press lands inside it.
let cacheDelay = 800
dialog.showSaveDialog = async (_, options) => {
  saved = options.defaultPath
  return saved.endsWith('-slice.json') ? { canceled: false, filePath: output } : { canceled: true }
}
dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [bundle] })
clipboard.writeText = text => { copied = text; throw Error('Copy failed') }
dialog.showErrorBox = (_, message) => { console.error(message); app.quit() }
// Keep the real preload, IPC handlers and frame stream. No market data is required.
global.fetch = async (url, options) => {
  switch (new URL(url).pathname) {
    case '/health': {
      // A cache job reports the same health shape as a load while it runs.
      const running = Date.now() < cacheRunning
      const action = cacheActions.at(-1)?.action
      return Response.json({ current, job: running ? action : null, loading: running ? day.id : null,
        error: running ? null : cacheError,
        progress: running ? (action === 'rebuild' ? 'Building FIFO checkpoints' : 'Clearing FIFO checkpoints') : null })
    }
    case '/gaps':
      if (failCoverage) {
        failCoverage = false
        return new Response(null, { status: 422, statusText: 'Expected paired spawns' })
      }
      return Response.json(gaps)
    case '/cache': {
      if (options?.method === 'POST') {
        const body = JSON.parse(options.body)
        cacheActions.push(body)
        cacheRunning = Date.now() + cacheDelay
        cacheError = cacheFails.shift() ?? null
        // A failed job changes nothing and reports through the retry operation.
        if (cacheError) return Response.json({})
        // A clear removes that day's derived artifacts and a rebuild writes them.
        for (const item of cached) {
          if (item.id !== body.day) continue
          item.artifacts = body.action === 'clear' ? [] : artifacts()
          item.bytes = item.artifacts.reduce((sum, artifact) => sum + artifact.bytes, 0)
        }
        return Response.json({})
      }
      const total = cached.reduce((sum, item) => sum + item.bytes, 0)
      return Response.json({ total, datasets: [
        { id: 'bear', bytes: total, days: cached.map(item => ({ ...item, artifacts: [...item.artifacts] })) },
        { id: 'esu24', bytes: 0, days: [] }, { id: 'dataset9', bytes: 0, days: [] }] })
    }
    case '/inventory': return Response.json({ days: [{ ...day, replay: ++inventoryReads >= 3 }, other], model: 'test' })
    case '/bundle': return Response.json({ days: [{ path: bundle, name: 'replay-smoke-day.dbn.zst',
      day: '2025-03-11', dataset: 'bear', symbol: 'ESH5', status: 'ready', reason: null }] })
    case '/import': {
      if (options?.method === 'POST') {
        imports.push(JSON.parse(options.body))
        return Response.json({})
      }
      importReports++
      const failed = imports.length === 2
      return Response.json({ job: imports.length, error: null, cancelled: !failed, days: [{
        id: day.id, dataset: day.dataset, day: day.date, name: 'replay-smoke-day.dbn.zst',
        status: failed ? 'failed' : 'imported', reason: failed ? 'Disk full' : null,
        replay: false, sessionPending: true }] })
    }
    case '/load': current = JSON.parse(options.body).day; return Response.json({})
    case '/prints': return new Response(prints.buffer, { headers: {
      'X-Replay-Day': day.id, 'X-Replay-Start': String(close - 120000),
    } })
    case '/control': commands.push(JSON.parse(options.body)); return Response.json(1)
    case '/slice':
      slices.push(JSON.parse(options.body))
      return new Response([0, 1].slice(0, truncate ? 1 : 2).map(index => {
        const ns = String(1741699200000000000n + BigInt(index) * 1000000000n)
        const row = { index, ns, bar_ns: ns, side: index ? 'ASK' : 'BID', price: 100 + index,
          ahead: null, spread: 1, bid: 4, ask: 2, regime: 'mid', fill_probability: null,
          raw: [null, null, null], calibrated: [null, null, null], fill: null, adverse: null }
        return JSON.stringify({ start: '1741699200000000000', end: '1741699202000000000',
          next: index ? null : 1000000000, rows: [row] }) + '\n'
      }).join(''))
    case '/frames': return new Response(new ReadableStream({ start(controller) {
      controller.enqueue(new TextEncoder().encode(`data: ${JSON.stringify({ ...frame, day: current === other.id ? other : day })}\n\n`))
    } }))
    default: throw Error(url)
  }
}
app.once('browser-window-created', (_, win) => {
  win.hide()
  win.loadFile = async () => {
    await win.loadURL(require('node:url').pathToFileURL(path.join(dir, 'dist/index.html')).href)
    const run = fn => win.webContents.executeJavaScript(`(${fn})()`)
    const press = text => win.webContents.executeJavaScript(`(() => {
      const button = [...document.querySelectorAll('button')].find(b => b.textContent === ${JSON.stringify(text)} || b.getAttribute('aria-label') === ${JSON.stringify(text)})
      if (!button) throw Error('Missing button ' + ${JSON.stringify(text)})
      button.click()
      return new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => done(button.textContent))))
    })()`)
    // The mocked sidecar reports one clock value, so every loop phase hands the
    // renderer its own frame and lets that frame settle before the next press.
    const frameAt = async (ms, time, playing = true) => {
      win.webContents.send('frame', JSON.stringify({ ...frame, playing, ms, time }))
      await new Promise(resolve => setTimeout(resolve, 120))
    }
    try {
      assert.equal((await run(() => window.replay.status())).current, null)
      await run(async () => {
        const wait = async check => {
          for (let i = 0; i < 150; i++) {
            if (check()) return
            await new Promise(resolve => setTimeout(resolve, 20))
          }
          throw Error(document.body.innerText)
        }
        const button = text => [...document.querySelectorAll('button')].find(b => b.textContent === text)
        await wait(() => document.querySelector('button.day'))
        Array.from(document.querySelectorAll('button.day')).find(b => b.textContent.includes('2025-03-11')).click()
        await wait(() => document.body.innerText.includes('Inspector unavailable'))
        button('Retry').click()
        await wait(() => document.querySelector('footer'))
        const key = (key, target = document.body, options = {}) => {
          const event = new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, ...options })
          target.dispatchEvent(event)
          return event.defaultPrevented
        }
        if (key(' ', document.querySelector('select')) || key(' ', document.body, { ctrlKey: true }) ||
          !key('ArrowRight') || !key('ArrowLeft', document.body, { shiftKey: true }) || !key('?') ||
          !document.querySelector('.help[open]') || key(' ')) throw Error('Keyboard dispatch failed')
        document.querySelector('.help').close()
        // The loop keys mark the range at the cursor, and two marks at one
        // cursor cannot loop, so the transport states why it refused.
        if (!key('[') || !key(']') || !key('l')) throw Error('Loop keys failed')
        await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))
        const refused = document.querySelector('.transport.loop [role=alert]')
        if (!refused || !/before its end/.test(refused.textContent)) throw Error('Loop refusal missing')
        const loopButtons = [...document.querySelectorAll('.transport.loop button, [aria-label="Previous bar"], [aria-label="Next bar"]')]
          .map(b => [b.textContent, b.getAttribute('aria-label') || b.textContent, b.getClientRects().length > 0])
        if (JSON.stringify(loopButtons) !== JSON.stringify([
          ['‹', 'Previous bar', true], ['Bar ›', 'Next bar', true],
          ['Set A', 'Set A', true], ['Set B', 'Set B', true], ['Loop', 'Loop', true]])) {
          throw Error('Loop controls: ' + JSON.stringify(loopButtons))
        }
        button('Copy link').click()
        await wait(() => document.body.innerText.includes('Copy failed'))
        button('CSV').click()
        await wait(() => document.body.innerText.includes('Nothing is selected'))
        if (document.body.innerText.includes('Copy failed') || !button('Retry')) throw Error('Stale failure')
        // The open dialog authorizes the files of one pick, so an import runs a
        // day of that pick and refuses every path that the pick never named.
        const plan = await window.replay.pickBundle()
        await window.replay.importDays([{ path: plan.days[0].path, day: '2025-03-11' }])
        for (const days of [[{ path: '/tmp/planted.dbn.zst', day: '2025-03-11' }],
          [{ path: plan.days[0].path, day: '2025-03-11x' }],
          [{ path: plan.days[0].path, day: '2025-03-11' }, { path: '/tmp/planted.dbn.zst', day: '2025-03-11' }],
          []]) {
          try {
            await window.replay.importDays(days)
          } catch (error) {
            if (/Invalid import request/.test(String(error))) continue
            throw error
          }
          throw Error(`untrusted import request was accepted: ${JSON.stringify(days)}`)
        }
      })
      assert.deepEqual(imports, [{ days: [{ path: bundle, day: '2025-03-11' }] }])
      assert.deepEqual(commands.filter(c => !['display', 'move', 'loop'].includes(c.action)),
        [{ action: 'event', value: 1 }, { action: 'spawn', value: -1 }])
      // A mounted transport sends its empty range to the clock once.
      assert.deepEqual(commands.filter(c => c.action === 'loop'), [{ action: 'loop', value: { day: day.id, value: null } }])
      // The range travels to the sidecar clock, which owns the wrap before it
      // publishes a frame, so the renderer never asks for one of its own.
      await frameAt(frame.ms + 1000, 1, false)
      await press('Set B')
      await press('Loop')
      assert.match(await run(() => document.querySelector('.transport.loop .font-mono').textContent),
        /^A \d\d:\d\d:\d\d\.123 → B \d\d:\d\d:\d\d\.123 UTC · 1\.000 s$/)
      assert.equal(await run(() => document.querySelector('.transport.loop button[aria-pressed=true]').textContent), 'Loop')
      assert.equal(await run(() => !!document.querySelector('.transport.loop [role=alert]')), false)
      assert.deepEqual(commands.filter(c => c.action === 'loop').at(-1),
        { action: 'loop', value: { day: day.id, value: [0, 1, true] } })
      const moved = () => commands.filter(c => c.action === 'move')
      const savedPosition = () => run(() => JSON.parse(localStorage.getItem('replay:workspace:v1:bear:2025-03-11')).cursor.ns)
      const transient = async version => {
        win.webContents.send('frame', JSON.stringify({ ...frame, version, transientCursor: true,
          selection: { ns: '1741699200000000001', source: 'time' } }))
        await new Promise(resolve => setTimeout(resolve, 120))
      }
      await transient(2)
      await press('Loop')
      await transient(3)
      assert.equal(await savedPosition(), frame.selection.ns)
      await run(() => { window.dispatchEvent(new Event('beforeunload')) })
      assert.equal(await savedPosition(), frame.selection.ns)
      assert.equal(moved().length, 0)
      // One forward step from 1.234567890 s lands on the exact two-second boundary.
      await frameAt(frame.ms + 2000, 2, false)
      await press('Set B')
      await frameAt(frame.ms + 1234, 1.23456789, false)
      await press('Next bar')
      assert.deepEqual(moved().at(-1), { action: 'move', value: { day: day.id, value: 2 } })
      await frameAt(frame.ms + 2000, 2, false)
      await press('Previous bar')
      assert.deepEqual(moved().at(-1), { action: 'move', value: { day: day.id, value: 1 } })
      assert.equal(copied, 'esreplay://bear:2025-03-11?ns=1741699200123456789')
      const ns = '1741699200123456790'
      const event = { index: 2, ns, action: 'T', side: 'B', price: 22450, size: 2, order: null, flags: 128 }
      win.webContents.send('frame', JSON.stringify({ ...frame, version: 4, selection: { source: 'event', ns, event } }))
      await run(async () => {
        while (!document.querySelector('[aria-label="Export event as CSV"]')) await new Promise(requestAnimationFrame)
        document.querySelector('.status .info button').click()
        while (document.querySelector('.status .info button, .status [role=status]')) await new Promise(requestAnimationFrame)
      })
      assert.match(saved, /123456790-event\.csv$/)
      await press('Loop')
      await transient(5)
      // Retry outside the closed wizard must restore the selection and show the new report.
      await run(async () => {
        const wait = async check => {
          for (let i = 0; i < 150; i++) {
            if (check()) return
            await new Promise(resolve => setTimeout(resolve, 20))
          }
          throw Error(document.body.innerText)
        }
        const button = text => [...document.querySelectorAll('button')].find(b =>
          b.textContent === text && b.getClientRects().length)
        button('Import').click()
        button('Choose a .dbn.zst bundle').click()
        await wait(() => button('Import 1 day'))
        button('Import 1 day').click()
        const wizard = document.querySelector('.wizard')
        await wait(() => wizard.innerText.includes('Disk full') && wizard.innerText.includes('1 failed'))
        wizard.close()
        button('Retry').click()
        await wait(() => wizard.open && wizard.innerText.includes('Import cancelled') &&
          wizard.innerText.includes('Prepare session only') && wizard.querySelector('input:checked'))
        wizard.close()
      })
      assert.equal(importReports, 2)
      await transient(6)
      assert.equal(await savedPosition(), ns)
      assert.deepEqual(imports[2], imports[1])
      // The session report reads the frame, and its slice export meets the bridge,
      // the request filters and the serializer in one pass.
      await run(async () => {
        const wait = async check => {
          for (let i = 0; i < 150; i++) {
            if (check()) return
            await new Promise(requestAnimationFrame)
          }
          throw Error(document.body.innerText)
        }
        ;[...document.querySelectorAll('button')].find(b => b.textContent === 'Session report').click()
        await wait(() => document.querySelector('[aria-label="Session report"]'))
        const panel = document.querySelector('[aria-label="Session report"]').innerText
        for (const field of ['Open UTC', '2025-03-10 22:00:00', 'Print', 'Coverage gaps',
          'Brier calibrated', 'Include data after the cursor']) {
          if (!panel.includes(field)) throw Error(`report missing ${field}: ${panel}`)
        }
        // The rail holds one panel at a time: the Inspector button switches the
        // panel, and opening the report while the rail is collapsed must refit the
        // chart, whose width changed with the rail.
        const state = () => [!!document.querySelector('[aria-label="Session report"]'),
          !!document.querySelector('.inspector:not(.report)')]
        const header = text => [...document.querySelectorAll('header button')].find(b => b.textContent === text)
        // A drawn overlay canvas fills its own element, so a stale width means that
        // the rail changed the chart and nothing redrew it.
        const fitted = () => {
          const canvas = document.getElementById('probabilities')
          return canvas.width === Math.round(canvas.clientWidth * devicePixelRatio)
        }
        if (!document.querySelector('[aria-label="Session report"]') || state()[1]) {
          throw Error('the report did not replace the Inspector')
        }
        header('Inspector').click()
        await wait(() => !state()[0] && state()[1])
        header('Inspector').click()
        await wait(() => !state()[0] && !state()[1])
        await wait(fitted)
        header('Session report').click()
        await wait(() => state()[0] && !state()[1])
        await wait(fitted)
        document.querySelector('[aria-label="Close session report"]').click()
        await wait(() => !state()[0])
        header('Session report').click()
        await wait(() => state()[0])
        document.querySelector('.whole input').click()
        document.querySelector('[aria-label="Export slice as JSON"]').click()
        await wait(() => !document.querySelector('[aria-label="Export slice as JSON"]').disabled)
        document.querySelector('[aria-label="Close session report"]').click()
        await wait(() => !document.querySelector('[aria-label="Session report"]'))
      })
      assert.deepEqual(slices, [{ day: day.id, start: 0, end: 2000000000, side: 'BOTH', probability: 'calibrated', whole: true }])
      assert.match(saved, /13-20-02\.000000000-slice\.json$/)
      const bytes = await readFile(output, 'utf8')
      assert.ok(bytes.endsWith(']\n'))
      assert.deepEqual(JSON.parse(bytes).map(row => [row.index, row.side, row.utc]), [
        [0, 'BID', '2025-03-11T13:20:00.000000000Z'], [1, 'ASK', '2025-03-11T13:20:01.000000000Z']])
      truncate = true
      await assert.rejects(run(() => window.replay.slice({ dataset: 'bear', date: '2025-03-11' }, 'json',
        { start: 0, end: 2000000000, side: 'BOTH', probability: 'both', whole: true })), /Incomplete day slice/)
      assert.equal(await readFile(output, 'utf8'), bytes)
      assert.ok(!(await readdir(dir)).some(file => file.startsWith('.replay-')))
      // The cache manager lists the real artifacts of each day, names the day and
      // the bytes that a clear frees, and runs the clear as a sidecar job.
      await run(async () => {
        const wait = async check => {
          for (let i = 0; i < 180; i++) {
            if (check()) return
            await new Promise(requestAnimationFrame)
          }
          throw Error(document.body.innerText)
        }
        const header = text => [...document.querySelectorAll('header button')].find(b => b.textContent === text)
        const drawer = () => [...document.querySelectorAll('dialog[open]')].find(item => !item.classList.contains('cache'))
        const dayRow = date => [...document.querySelectorAll('dialog[open] button.day')]
          .find(item => item.textContent.includes(date))
        // Column five of a browser row is the derived cache of that day.
        const cachedCell = date => dayRow(date).querySelectorAll('span')[3].textContent
        header('Open a day').click()
        await wait(() => dayRow('2025-03-11'))
        if (cachedCell('2025-03-11') !== '5.0 MB') throw Error(`browser cache: ${cachedCell('2025-03-11')}`)
        drawer().close()
        await wait(() => !dayRow('2025-03-11'))

        header('Cache').click()
        const manager = () => document.querySelector('dialog.cache[open]')
        await wait(() => manager() && manager().innerText.includes('5.0 MB'))
        const rows = () => [...manager().querySelectorAll('tbody tr:not(.group)')]
        await wait(() => rows().length === 2)
        // Every artifact states its own size and write time, newest day first.
        const first = rows()[0].innerText
        for (const field of ['2025-03-11', 'Fill probabilities · 3.0 MB · 2025-03-11 13:00:00 UTC',
          'FIFO checkpoints · 2.0 MB · 2025-03-11 13:00:01 UTC']) {
          if (!first.includes(field)) throw Error(`row missing ${field}: ${first}`)
        }
        await wait(() => manager().querySelector('[role=alert]')?.innerText.includes('Expected paired spawns'))
        ;[...manager().querySelectorAll('button')].find(b => b.textContent === 'Retry coverage').click()
        // The coverage detail names the largest break by both of its ends.
        await wait(() => manager().innerText.includes('2 · 1h 00m total'))
        for (const field of ['Largest 2025-03-11 08:14:03.250000000 → 2025-03-11 09:14:03.750000000 UTC', '96.4%']) {
          if (!manager().innerText.includes(field)) throw Error(`coverage missing ${field}`)
        }
        // Every missing range unfolds below the summary, to the nanosecond.
        manager().querySelector('details summary').click()
        const entries = [...rows()[0].querySelectorAll('details[open] ol li')].map(li => li.innerText)
        for (const range of [
          '2025-03-11 08:14:03.250000000 → 2025-03-11 09:14:03.750000000 UTC',
          '2025-03-11 10:00:00.000000000 → 2025-03-11 10:00:00.500000000 UTC',
        ]) {
          if (!entries.includes(range)) throw Error(`Missing list entry: ${range}`)
        }
        // A table that overflows its dialog would clip the actions column.
        const table = manager().querySelector('.table')
        if (table.scrollWidth > table.clientWidth + 1) {
          throw Error(`cache table overflows: ${table.scrollWidth} in ${table.clientWidth}`)
        }
        // Clearing asks first, names the day and the bytes, and holds the safe
        // action, so the destructive button is never the default focus.
        rows()[0].querySelector('[aria-label^="Clear the derived cache"]').click()
        await wait(() => manager().innerText.includes('free 5.0 MB'))
        if (document.activeElement?.textContent !== 'Keep') {
          throw Error(`focused ${document.activeElement?.textContent}`)
        }
        ;[...manager().querySelectorAll('.confirm button')].find(b => b.textContent === 'Clear day').click()
        await wait(() => manager().innerText.includes('Clearing 2025-03-11 · Clearing FIFO checkpoints'))
        await wait(() => rows()[0].innerText.includes('0 B'))
        if (manager().innerText.includes('5.0 MB')) throw Error('stale size after the clear')
        manager().close()
        await wait(() => !manager())

        // The day browser states the new cache, so a clear shows there too.
        header('Open a day').click()
        await wait(() => dayRow('2025-03-11') && cachedCell('2025-03-11') === '-')
        drawer().close()
        await wait(() => !dayRow('2025-03-11'))

        // A rebuild asks too, then runs as the same kind of job and restores the bytes.
        header('Cache').click()
        await wait(() => manager() && rows().length === 2)
        rows()[0].querySelector('[aria-label^="Rebuild the derived cache"]').click()
        await wait(() => manager().innerText.includes('replace 0 B'))
        if (document.activeElement?.textContent !== 'Keep') {
          throw Error(`focused ${document.activeElement?.textContent}`)
        }
        ;[...manager().querySelectorAll('.confirm button')].find(b => b.textContent === 'Rebuild day').click()
        await wait(() => manager().innerText.includes('Rebuilding 2025-03-11 · Building FIFO checkpoints'))
        await wait(() => rows()[0].innerText.includes('5.0 MB'))
        manager().close()
        await wait(() => !manager())
        header('Open a day').click()
        await wait(() => dayRow('2025-03-11') && cachedCell('2025-03-11') === '5.0 MB')
        drawer().close()
        await wait(() => !dayRow('2025-03-11'))
      })
      // A failed clear reports through Retry, and the retry reads the new sizes in
      // the manager and in the browser, which no action refreshed before.
      cacheFails.push('Cache directory is read only')
      await run(async () => {
        const wait = async check => {
          for (let i = 0; i < 180; i++) {
            if (check()) return
            await new Promise(requestAnimationFrame)
          }
          throw Error(document.body.innerText)
        }
        const header = text => [...document.querySelectorAll('header button')].find(b => b.textContent === text)
        const drawer = () => [...document.querySelectorAll('dialog[open]')].find(item => !item.classList.contains('cache'))
        const dayRow = date => [...document.querySelectorAll('dialog[open] button.day')]
          .find(item => item.textContent.includes(date))
        const cachedCell = date => dayRow(date).querySelectorAll('span')[3].textContent
        const manager = () => document.querySelector('dialog.cache[open]')
        const rows = () => [...manager().querySelectorAll('tbody tr:not(.group)')]
        const retry = () => [...manager().querySelectorAll('.line button')].find(b => b.textContent === 'Retry')
        header('Cache').click()
        await wait(() => manager() && rows().length === 2 && rows()[0].innerText.includes('5.0 MB'))
        rows()[0].querySelector('[aria-label^="Clear the derived cache"]').click()
        await wait(() => manager().innerText.includes('free 5.0 MB'))
        ;[...manager().querySelectorAll('.confirm button')].find(b => b.textContent === 'Clear day').click()
        await wait(() => manager().innerText.includes('Cache directory is read only'))
        if (!rows()[0].innerText.includes('5.0 MB')) throw Error('a failed clear changed the cache')
        retry().click()
        await wait(() => rows()[0].innerText.includes('0 B'))
        manager().close()
        await wait(() => !manager())
        header('Open a day').click()
        await wait(() => dayRow('2025-03-11') && cachedCell('2025-03-11') === '-')
        drawer().close()
        await wait(() => !dayRow('2025-03-11'))
      })
      // A failed rebuild keeps the empty cache, and its retry writes the bytes.
      cacheFails.push('Cache directory is read only')
      await run(async () => {
        const wait = async check => {
          for (let i = 0; i < 180; i++) {
            if (check()) return
            await new Promise(requestAnimationFrame)
          }
          throw Error(document.body.innerText)
        }
        const header = text => [...document.querySelectorAll('header button')].find(b => b.textContent === text)
        const drawer = () => [...document.querySelectorAll('dialog[open]')].find(item => !item.classList.contains('cache'))
        const dayRow = date => [...document.querySelectorAll('dialog[open] button.day')]
          .find(item => item.textContent.includes(date))
        const cachedCell = date => dayRow(date).querySelectorAll('span')[3].textContent
        const manager = () => document.querySelector('dialog.cache[open]')
        const rows = () => [...manager().querySelectorAll('tbody tr:not(.group)')]
        const retry = () => [...manager().querySelectorAll('.line button')].find(b => b.textContent === 'Retry')
        header('Cache').click()
        await wait(() => manager() && rows().length === 2 && rows()[0].innerText.includes('0 B'))
        rows()[0].querySelector('[aria-label^="Rebuild the derived cache"]').click()
        await wait(() => manager().innerText.includes('replace 0 B'))
        ;[...manager().querySelectorAll('.confirm button')].find(b => b.textContent === 'Rebuild day').click()
        await wait(() => manager().innerText.includes('Cache directory is read only'))
        if (!rows()[0].innerText.includes('0 B')) throw Error('a failed rebuild changed the cache')
        retry().click()
        await wait(() => rows()[0].innerText.includes('5.0 MB'))
        manager().close()
        await wait(() => !manager())
        header('Open a day').click()
        await wait(() => dayRow('2025-03-11') && cachedCell('2025-03-11') === '5.0 MB')
        drawer().close()
        await wait(() => !dayRow('2025-03-11'))
      })
      assert.deepEqual(cacheActions, [
        { action: 'clear', day: day.id }, { action: 'rebuild', day: day.id },
        { action: 'clear', day: day.id }, { action: 'clear', day: day.id },
        { action: 'rebuild', day: day.id }, { action: 'rebuild', day: day.id }])
      win.webContents.setBackgroundThrottling(false)
      await run(() => document.querySelector('[aria-label="Session bands"]').click())
      const bars = [4, 3, 2, 1].map(s => [close / 1000 - s, 100, 101, 99, 101, 1, 1])
      // Prior-session levels ten points apart on the fitted price scale, which
      // the fake prints stretch down to 75 points, so each line and each label
      // lands on its own visible coordinate: 98.00, 88.00 and 78.00 points.
      const levels = { date: '2025-03-10', poc: 352, vah: 392, val: 312 }
      async function closeVisible(ms) {
        win.webContents.send('frame', JSON.stringify({ ...frame, carry: levels, bars, ms, time: 82800 + (ms - close) / 1000 }))
        return run(async () => {
          // Wait for the workspace draw, chart fit and deferred overlay repaint.
          for (let i = 0; i < 4; i++) await new Promise(requestAnimationFrame)
          const canvas = document.getElementById('bands')
          const pixels = canvas.getContext('2d').getImageData(0, 1, canvas.width, 1).data
          return pixels.some((value, i) => i % 4 === 3 && value > 0)
        })
      }
      assert.equal(await closeVisible(close - 1000), false)
      assert.equal(await closeVisible(close - 500), false)
      assert.equal(await closeVisible(close), true, 'Close after the last trade must be visible')
      assert.equal(await closeVisible(close - 1000), false)
      // Gold pixels only: a green or blue dominant pixel is other ink and the
      // dark tag backdrop passes neither test, so a hit is the VWAP line or its
      // label. The canvas is split, because the tag sits at the right end.
      await run(() => {
        window.vwapInk = async () => {
          for (let i = 0; i < 4; i++) await new Promise(requestAnimationFrame)
          const canvas = document.getElementById('indicators')
          const { data, width } = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height)
          let line = 0, right = -1
          for (let i = 0; i < data.length; i += 4) {
            const [r, g, b, a] = [data[i], data[i + 1], data[i + 2], data[i + 3]]
            if (a < 90 || r < 120 || g < 90 || r < b || g < b) continue
            const x = (i / 4) % width
            if (x < width / 2) line++
            if (x > right) right = x
          }
          return { line, right }
        }
        document.querySelector('[aria-label="VWAP"]').click()
      })
      let ink = { line: 0, right: -1 }
      for (let i = 0; i < 150 && !ink.line; i++) ink = await run(() => window.vwapInk())
      assert.ok(ink.line > 0, 'VWAP line missing away from its tag')
      // Two seconds before the close the playhead has passed one bar less, so
      // the causal line ends one bar further left.
      await closeVisible(close - 2000)
      const back = await run(() => window.vwapInk())
      assert.ok(back.line > 0 && back.right >= 0, 'VWAP line missing after backward seek')
      // Four equal slots put the third and fourth centers at 5/8 and 7/8.
      assert.ok(Math.abs(back.right - ink.right * 5 / 7) < 5, `VWAP endpoint after seek: ${back.right} from ${ink.right}`)
      // The marker strip draws each class in its own row at its own instant, and
      // a click on a marker selects that exact instant for the Inspector.
      await closeVisible(close)
      await run(() => document.querySelector('[aria-label="Regime change markers"]').click())
      const marked = await run(async () => {
        for (let i = 0; i < 4; i++) await new Promise(requestAnimationFrame)
        const canvas = document.getElementById('markers')
        const width = canvas.width, scale = width / canvas.clientWidth
        const { data } = canvas.getContext('2d').getImageData(0, 0, width, canvas.height)
        // Row zero of the strip holds a five-pixel rect three CSS pixels from the
        // top, so the scan covers that band in device pixels and stops before the
        // right-aligned legend.
        let column = -1
        for (let y = Math.floor(3 * scale); y < Math.ceil(8 * scale) && column < 0; y++) {
          for (let x = 0; x < width * .9; x++) if (data[(y * width + x) * 4 + 3] > 0) { column = x; break }
        }
        if (column < 0) return null
        const box = canvas.getBoundingClientRect()
        canvas.dispatchEvent(new MouseEvent('click', { bubbles: true,
          clientX: box.left + (column + 0.5) / scale, clientY: box.top + 5 }))
        return column
      })
      assert.ok(marked != null, 'regime change marker missing from the strip')
      await run(async () => { for (let i = 0; i < 4; i++) await new Promise(requestAnimationFrame) })
      assert.deepEqual(commands.filter(c => c.action === 'select'),
        [{ action: 'select', value: { at: 82798000000000, kind: 'regime' } }])
      // Prior-session levels: three hairlines under the candles and one label each
      // above them. Scan the overlay rows for the gold POC ink and the teal bounds.
      await run(() => document.querySelector('[aria-label="Session bands"]').click())
      const cluster = found => found.reduce((out, y) => {
        const last = out.at(-1)
        if (last && y - last.at(-1) <= 1.5) last.push(y)
        else out.push([y])
        return out
      }, []).map(group => group.reduce((a, b) => a + b) / group.length)
      const carryInk = async () => {
        const rows = await run(async () => {
          for (let i = 0; i < 4; i++) await new Promise(requestAnimationFrame)
          const scan = (id, test) => {
            const canvas = document.getElementById(id)
            const scale = canvas.width / canvas.clientWidth
            const { data, width, height } = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height)
            const found = []
            for (let y = 0; y < height; y++) {
              for (let x = 0; x < width; x++) {
                const i = (y * width + x) * 4
                if (data[i + 3] > 90 && test(data[i], data[i + 1], data[i + 2])) { found.push(y / scale); break }
              }
            }
            return found
          }
          const gold = (r, g, b) => r > 150 && g > 120 && b < 140
          const teal = (r, g, b) => g > 150 && b > 120 && r < 120
          return { gold: scan('bands', gold), teal: scan('bands', teal),
            poc: scan('carry', gold), bounds: scan('carry', teal) }
        })
        // A chip paints its level colour into the text, so one gold band names the
        // POC and two teal bands name the Value Area bounds.
        return { gold: cluster(rows.gold), teal: cluster(rows.teal),
          poc: cluster(rows.poc), bounds: cluster(rows.bounds) }
      }
      assert.equal(await run(() => !document.querySelector('[aria-label="Prior session levels"]')), false)
      await run(() => document.querySelector('[aria-label="Prior session levels"]').click())
      let carry = await carryInk()
      assert.equal(carry.gold.length, 1, 'POC line missing')
      assert.equal(carry.teal.length, 2, 'Value Area lines missing')
      // A higher price sits higher on the pane, so the bounds surround the POC.
      assert.ok(carry.gold[0] > carry.teal[0] && carry.gold[0] < carry.teal[1], `carry order: ${carry}`)
      // One label per level: the gold chip names the POC, the teal chips the
      // Value Area bounds.
      assert.equal(carry.poc.length, 1, 'POC label missing')
      assert.equal(carry.bounds.length, 2, 'Value Area labels missing')
      // Without VWAP the candle range excludes all three levels. No new frame
      // should be necessary to clear them or restore their fitted coordinates.
      await run(() => document.querySelector('[aria-label="VWAP"]').click())
      assert.deepEqual(await carryInk(), { gold: [], teal: [], poc: [], bounds: [] }, 'stale carry after VWAP off')
      await run(() => document.querySelector('[aria-label="VWAP"]').click())
      assert.deepEqual(await carryInk(), carry, 'carry coordinates after VWAP refit')
      await run(() => document.querySelector('[aria-label="Prior session levels"]').click())
      carry = await carryInk()
      assert.deepEqual(carry, { gold: [], teal: [], poc: [], bounds: [] }, 'carry drew while off')
      // Capture actual path ends, not the last painted dash. Volume bars give
      // independent candle centers on the same chart, including at browser zoom.
      await run(() => {
        document.querySelector('[aria-label="VWAP"]').click()
        document.querySelector('[aria-label="Regime change markers"]').click()
        const bands = document.getElementById('bands').getContext('2d')
        const volume = document.getElementById('volumeBars').getContext('2d')
        const line = bands.lineTo.bind(bands), rect = volume.fillRect.bind(volume)
        bands.lineTo = (x, y) => { window.ends.push(x); line(x, y) }
        volume.fillRect = (x, y, w, h) => {
          if (w < 20) window.centers.push(x + w / 2)
          rect(x, y, w, h)
        }
        window.ends = []; window.centers = []
      })
      const full = Array.from({ length: 150 }, (_, i) => [close / 1000 - 150 + i, 100, 101, 99, 101, 1, 1])
      const checkEnd = async tail => {
        await run(() => { window.ends = []; window.centers = [] })
        const ms = close - (tail ? 0 : 1000)
        win.webContents.send('frame', JSON.stringify({ ...frame, bars: full, ms, time: tail ? 82800 : 82799,
          carry: { ...levels, poc: 400, vah: 404, val: 396 } }))
        const { ends, centers } = await run(async () => {
          for (let i = 0; i < 5; i++) await new Promise(requestAnimationFrame)
          return { ends: window.ends.slice(-3), centers: window.centers.slice(-150) }
        })
        assert.equal(centers.length, 150)
        assert.equal(ends.length, 3)
        const last = centers.at(-1), step = last - centers.at(-2)
        const expected = tail ? last + step : last
        for (const x of ends) assert.ok(Math.abs(x - expected) < 0.1, `carry endpoint ${x}, expected ${expected}`)
        return step
      }
      await run(() => document.querySelector('[aria-label="Prior session levels"]').click())
      const spacing = await checkEnd(false)
      assert.ok(await checkEnd(true) < spacing, 'carry did not reserve a playhead slot')
      win.webContents.setZoomFactor(1.25)
      await checkEnd(false)
      await checkEnd(true)
      win.webContents.setZoomFactor(1)
      // A day without a prior session clears the ink while the control is still on.
      win.webContents.send('frame', JSON.stringify({ ...frame, carry: null, bars, ms: close, time: 82800 }))
      carry = await carryInk()
      assert.deepEqual(carry, { gold: [], teal: [], poc: [], bounds: [] }, 'carry drew without a prior session')
      assert.ok(await run(() => !document.querySelector('[aria-label="Prior session levels"]')))
      assert.ok(await run(() => document.body.innerText.includes('No prior session')))
      assert.equal(await run(() => JSON.parse(localStorage.getItem('replay:display:v1:bear:2025-03-11')).priorLevels), true)
      frame.carry = levels
      await win.loadURL(win.webContents.getURL())
      await run(() => {
        window.openDate = async date => {
          const wait = async check => {
            for (let i = 0; i < 180; i++) {
              if (check()) return
              await new Promise(requestAnimationFrame)
            }
            throw Error(document.body.innerText)
          }
          const button = () => [...document.querySelectorAll('button.day')].find(b => b.textContent.includes(date))
          await wait(() => button() && !button().disabled)
          button().click()
          const toggle = () => document.querySelector('[aria-label="Prior session levels"]')
          await wait(() => document.querySelector('header')?.textContent.includes(date) && toggle())
          return toggle().checked
        }
      })
      assert.equal(await run(() => window.openDate('2025-03-11')), true, 'reload must restore carry')
      await run(async () => {
        for (let i = 0; i < 180 && !document.querySelector('.transport.loop button'); i++) {
          await new Promise(requestAnimationFrame)
        }
      })
      // A job owns the sidecar: the loop turns off, the range and bar controls
      // disable, and their keys cannot queue a command onto the running job.
      await frameAt(frame.ms, 0, false)
      await press('Set A')
      await frameAt(frame.ms + 1000, 1, false)
      await press('Set B')
      await press('Loop')
      assert.equal(await run(() => document.querySelector('.transport.loop button[aria-pressed=true]').textContent), 'Loop')
      const steps = moved().length
      cacheDelay = 2500
      await run(async () => {
        const wait = async check => {
          for (let i = 0; i < 360; i++) {
            if (check()) return
            await new Promise(requestAnimationFrame)
          }
          throw Error(document.body.innerText)
        }
        const manager = () => document.querySelector('dialog.cache[open]')
        const rows = () => [...manager().querySelectorAll('tbody tr:not(.group)')]
        const controls = () => [...document.querySelectorAll(
          '.transport.loop button, [aria-label="Previous bar"], [aria-label="Next bar"]')]
        const busy = () => controls().length === 5 && controls().every(button => button.disabled) &&
          !document.querySelector('.transport.loop button[aria-pressed=true]')
        ;[...document.querySelectorAll('header button')].find(b => b.textContent === 'Cache').click()
        await wait(() => manager() && rows().length === 2)
        rows()[0].querySelector('[aria-label^="Rebuild the derived cache"]').click()
        await wait(() => manager().innerText.includes('replace'))
        ;[...manager().querySelectorAll('.confirm button')].find(b => b.textContent === 'Rebuild day').click()
        await wait(busy)
        // The manager closes so the keys reach the transport, which still gates them.
        manager().close()
        await new Promise(resolve => setTimeout(resolve, 50))
        if (!busy()) throw Error('the loop stayed live during a job')
        for (const key of ['[', ']', 'l', '.', ',']) {
          document.body.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }))
        }
        await new Promise(resolve => setTimeout(resolve, 200))
        if (!busy()) throw Error('the job ended before the keys landed')
        await wait(() => controls().some(button => !button.disabled))
      })
      assert.equal(moved().length, steps, 'a key queued a move onto the job: ' + JSON.stringify(moved()))
      assert.deepEqual(commands.filter(c => c.action === 'loop').at(-1),
        { action: 'loop', value: { day: day.id, value: [0, 1, false] } })
      await transient(7)
      assert.equal(await savedPosition(), frame.selection.ns)
      cacheDelay = 800
      // A day change clears the transient range: the next day opens with none.
      await press('Loop')
      await run(() => [...document.querySelectorAll('button')].find(b => b.textContent === 'Open a day').click())
      assert.equal(await run(() => window.openDate('2025-03-10')), false, 'carry leaked to another day')
      assert.deepEqual(await run(async () => {
        for (let i = 0; i < 180; i++) {
          const label = document.querySelector('.transport.loop .font-mono')
          if (label) return [label.textContent, !!document.querySelector('.transport.loop button[aria-pressed=true]')]
          await new Promise(requestAnimationFrame)
        }
        throw Error(document.body.innerText)
      }), ['No range', false], 'a day change kept the loop range')
      assert.equal(await savedPosition(), frame.selection.ns)
      console.log('Replay smoke passed')
    } catch (error) {
      console.error(error)
      app.exit(1)
    }
    finally { app.quit() }
  }
})
require('../electron/main.cjs')
