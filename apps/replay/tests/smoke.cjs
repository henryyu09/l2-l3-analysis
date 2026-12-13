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
  day, selection: { ns: '1741699200123456789', source: 'time' },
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
const commands = [], slices = []
let current = null, copied, saved, inventoryReads = 0
const output = path.join(dir, 'slice.json')
let truncate = false
dialog.showSaveDialog = async (_, options) => {
  saved = options.defaultPath
  return saved.endsWith('-slice.json') ? { canceled: false, filePath: output } : { canceled: true }
}
clipboard.writeText = text => { copied = text; throw Error('Copy failed') }
dialog.showErrorBox = (_, message) => { console.error(message); app.quit() }
// Keep the real preload, IPC handlers and frame stream. No market data is required.
global.fetch = async (url, options) => {
  switch (new URL(url).pathname) {
    case '/health': return Response.json({ current })
    case '/inventory': return Response.json({ days: [{ ...day, replay: ++inventoryReads >= 3 }, other], model: 'test' })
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
        button('Copy link').click()
        await wait(() => document.body.innerText.includes('Copy failed'))
        button('CSV').click()
        await wait(() => document.body.innerText.includes('Nothing is selected'))
        if (document.body.innerText.includes('Copy failed') || !button('Retry')) throw Error('Stale failure')
      })
      assert.deepEqual(commands.filter(c => c.action !== 'display'), [{ action: 'event', value: 1 }, { action: 'spawn', value: -1 }])
      assert.equal(copied, 'esreplay://bear:2025-03-11?ns=1741699200123456789')
      const ns = '1741699200123456790'
      const event = { index: 2, ns, action: 'T', side: 'B', price: 22450, size: 2, order: null, flags: 128 }
      win.webContents.send('frame', JSON.stringify({ ...frame, selection: { source: 'event', ns, event } }))
      await run(async () => {
        while (!document.querySelector('[aria-label="Export event as CSV"]')) await new Promise(requestAnimationFrame)
        document.querySelector('.status .info button').click()
        while (document.querySelector('.status .info button, .status [role=status]')) await new Promise(requestAnimationFrame)
      })
      assert.match(saved, /123456790-event\.csv$/)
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
      await run(() => [...document.querySelectorAll('button')].find(b => b.textContent === 'Open a day').click())
      assert.equal(await run(() => window.openDate('2025-03-10')), false, 'carry leaked to another day')
      console.log('Replay smoke passed')
    } catch (error) {
      console.error(error)
      app.exit(1)
    }
    finally { app.quit() }
  }
})
require('../electron/main.cjs')
