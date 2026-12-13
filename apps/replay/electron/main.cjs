const { app, BrowserWindow, clipboard, ipcMain, dialog } = require('electron')
const { randomBytes } = require('node:crypto')
const { spawn } = require('node:child_process')
const { open, rename, rm, writeFile } = require('node:fs/promises')
const { sliceDocument } = require('../src/slice.ts')
const { createInterface } = require('node:readline')
const path = require('node:path')
const { setTimeout: sleep } = require('node:timers/promises')

const root = path.resolve(__dirname, '../../..')
const key = randomBytes(32).toString('hex')
let child, win, base, stream, stopping = false

function request(route, options = {}) {
  return fetch(base + route, { ...options, headers: { 'X-Replay-Key': key } })
}

function fail(message) {
  if (stopping) return
  dialog.showErrorBox('Replay stopped', String(message))
  app.quit()
}

// A request cannot reach the sidecar before it reports its port. Reads that the
// renderer asks for on mount wait here instead of failing with a missing base.
async function ready() {
  for (let i = 0; !base && i < 120 && !stopping; i++) await sleep(250)
  if (!base) throw new Error('Sidecar startup timed out')
}

// Only the app window main frame may invoke a handler.
function trustedFrame(event) {
  return !!win && !win.isDestroyed() && event.sender === win.webContents &&
    event.senderFrame === win.webContents.mainFrame
}

function trusted(event) {
  if (!trustedFrame(event)) throw new Error('Untrusted IPC sender')
}

const dayId = /^[a-z0-9_-]+:\d{4}-\d{2}-\d{2}$/
const isoDay = /^\d{4}-\d{2}-\d{2}$/
const actions = ['play', 'event', 'spawn', 'speed', 'seek', 'move', 'loop', 'reveal', 'session', 'select', 'display']
// The open dialog authorizes the bundle files of one pick. The sidecar then
// reads the days, the datasets and the duplicate state of those files, and an
// import accepts a day only from that pick, including a retry of the same one.
let authorized = new Set()

// Validate a name before any dialog, capture or write uses it.
function checkedName(name, extensions) {
  if (typeof name !== 'string' || !name || path.basename(name) !== name) throw new Error('Invalid file name')
  if (!extensions.includes(path.extname(name).slice(1))) throw new Error('Invalid file extension')
  return name
}

async function start() {
  child = spawn(process.env.REPLAY_PYTHON || path.join(root, '.venv/bin/python'),
    ['-u', '-m', 'apps.replay.sidecar'], {
      cwd: root, env: { ...process.env, REPLAY_KEY: key }, stdio: ['ignore', 'pipe', 'pipe'],
    })
  let errors = ''
  child.stderr.on('data', chunk => { errors = (errors + chunk).slice(-2000) })
  child.once('error', fail)
  child.once('exit', code => fail(errors || `Sidecar exited with code ${code}`))
  createInterface({ input: child.stdout }).on('line', line => {
    if (/^PORT \d+$/.test(line)) base = `http://127.0.0.1:${line.slice(5)}`
    else console.log(line)
  })
  win = new BrowserWindow({
    width: 1460, height: 940, minWidth: 1100, minHeight: 740, backgroundColor: '#0a0e14',
    webPreferences: { preload: path.join(__dirname, 'preload.cjs'), sandbox: true,
      contextIsolation: true, nodeIntegration: false },
  })
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  win.webContents.on('will-navigate', event => event.preventDefault())
  win.webContents.session.setPermissionRequestHandler((_contents, _permission, callback) => callback(false))
  ipcMain.handle('status', async event => {
    trusted(event)
    await ready()
    const response = await request('/health', { signal: AbortSignal.timeout(5000) })
    return { ...await response.json(), version: app.getVersion() }
  })
  ipcMain.handle('inventory', async event => {
    trusted(event)
    return (await request('/inventory')).json()
  })
  ipcMain.handle('cache', async event => {
    trusted(event)
    await ready()
    return (await request('/cache')).json()
  })
  ipcMain.handle('gaps', async event => {
    trusted(event)
    await ready()
    const response = await request('/gaps')
    if (!response.ok) throw new Error(`Cannot read coverage: ${response.statusText || response.status}`)
    return response.json()
  })
  ipcMain.handle('load', async (event, request_) => {
    trusted(event)
    if (!request_ || typeof request_.day !== 'string' || !dayId.test(request_.day)) throw new Error('Invalid day request')
    if (request_.cursor !== undefined && (typeof request_.cursor !== 'object' || request_.cursor === null)) {
      throw new Error('Invalid cursor')
    }
    const { day, cursor } = request_
    const response = await request('/load', { method: 'POST', body: JSON.stringify({ day, cursor }) })
    if (!response.ok) throw new Error('Cannot start replay load')
  })
  ipcMain.handle('prints', async event => {
    trusted(event)
    const response = await request('/prints')
    if (!response.ok) throw new Error('Cannot read the session prints')
    const day = response.headers.get('X-Replay-Day')
    const open = Number(response.headers.get('X-Replay-Start'))
    if (!day || !Number.isSafeInteger(open)) throw new Error('Invalid session prints')
    return { day, open, data: await response.arrayBuffer() }
  })
  // The overlay day is another session, so it names its own day id here.
  ipcMain.handle('overlay', async (event, day) => {
    trusted(event)
    if (typeof day !== 'string' || !dayId.test(day)) throw new Error('Invalid overlay day')
    const response = await request('/overlay', { method: 'POST', body: JSON.stringify({ day }) })
    if (!response.ok) throw new Error('Cannot read the overlay day')
    return response.json()
  })
  ipcMain.handle('cancel', async event => {
    trusted(event)
    const response = await request('/cancel', { method: 'POST' })
    if (!response.ok) throw new Error('Cannot cancel replay load')
  })
  // The open dialog authorizes one bundle pick, and the sidecar then reads the
  // day, the dataset and the duplicate state of every day that the pick holds.
  ipcMain.handle('pickBundle', async event => {
    trusted(event)
    await ready()
    const { canceled, filePaths } = await dialog.showOpenDialog(win, {
      properties: ['openFile', 'multiSelections'],
      filters: [{ name: 'DBN bundle', extensions: ['zst'] }],
    })
    if (canceled || !filePaths.length) return null
    const paths = filePaths.map(file => path.resolve(file))
    authorized = new Set(paths)
    const response = await request('/bundle', { method: 'POST', body: JSON.stringify({ paths }) })
    if (!response.ok) throw new Error('Cannot read the bundle')
    return response.json()
  })
  // An import names days of the authorized pick. A renderer path that the dialog
  // never authorized is refused, and a retry of the same days is accepted.
  ipcMain.handle('importDays', async (event, days) => {
    trusted(event)
    await ready()
    if (!Array.isArray(days) || !days.length || days.length > 256 ||
        days.some(pick => !pick || typeof pick.path !== 'string' || typeof pick.day !== 'string' ||
          !isoDay.test(pick.day) || !authorized.has(path.resolve(pick.path)))) {
      throw new Error('Invalid import request')
    }
    const picks = days.map(pick => ({ path: path.resolve(pick.path), day: pick.day }))
    const response = await request('/import', { method: 'POST', body: JSON.stringify({ days: picks }) })
    if (!response.ok) throw new Error('Cannot start the import')
  })
  ipcMain.handle('importReport', async event => {
    trusted(event)
    await ready()
    return (await request('/import')).json()
  })
  ipcMain.handle('cacheJob', async (event, action, day) => {
    trusted(event)
    await ready()
    if (!['clear', 'rebuild'].includes(action) || typeof day !== 'string' || !dayId.test(day)) {
      throw new Error('Invalid cache action')
    }
    const response = await request('/cache', { method: 'POST', body: JSON.stringify({ action, day }) })
    if (!response.ok) throw new Error('Cannot start the cache action')
  })
  ipcMain.handle('slice', async (event, day, format, request_) => {
    trusted(event)
    const { start, end, side, probability, whole } = request_ ?? {}
    const id = `${day?.dataset}:${day?.date}`
    if (!dayId.test(id) || !['json', 'csv'].includes(format) ||
        !Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start < 0 || end < start ||
        !['BOTH', 'BID', 'ASK'].includes(side) || !['raw', 'calibrated', 'both'].includes(probability) ||
        typeof whole !== 'boolean') throw new Error('Invalid slice request')
    const response = await request('/slice', { method: 'POST',
      body: JSON.stringify({ day: id, start, end, side, probability, whole }) })
    if (!response.ok) throw new Error('Cannot read the day slice')
    const pages = sliceDocument(response.body.pipeThrough(new TextDecoderStream()), day, format)
    try {
      const { value: name } = await pages.next()
      await saveDocument(name, pages)
    } finally {
      await pages.return()
    }
  })
  ipcMain.handle('control', async (event, action, value) => {
    trusted(event)
    if (!actions.includes(action)) throw new Error('Invalid control action')
    const result = await request('/control', { method: 'POST', body: JSON.stringify({ action, value }) })
    if (!result.ok) throw new Error(`Command failed: ${result.status}`)
    return result.json()
  })
  ipcMain.handle('save', async (event, name, content) => {
    trusted(event)
    if (typeof content !== 'string') throw new Error('Invalid export contents')
    await saveDocument(name, [content])
  })
  ipcMain.handle('screenshot', async (event, name) => {
    trusted(event)
    const file = checkedName(name, ['png'])
    // Capture before the dialog opens, so the current replay view is saved.
    const image = await win.webContents.capturePage()
    const target = await chooseFile(file, 'PNG')
    if (!target) return false
    await writeFile(target, image.toPNG())
    return true
  })
  ipcMain.handle('copy', (event, text) => {
    trusted(event)
    if (typeof text !== 'string') throw new Error('Invalid clipboard text')
    clipboard.writeText(text)
    return true
  })
  ipcMain.on('unsubscribe', event => { if (trustedFrame(event)) stream?.abort() })
  ipcMain.on('subscribe', event => {
    if (!trustedFrame(event)) return
    stream?.abort()
    stream = new AbortController()
    const { signal } = stream
    forward(signal).catch(error => { if (!signal.aborted) fail(error) })
  })
  if (process.env.REPLAY_DEV === '1') await win.loadURL('http://127.0.0.1:5173')
  else await win.loadFile(path.join(__dirname, '../dist/index.html'))
}

// A dialog authorizes one document. No path or writable handle leaves this scope.
async function saveDocument(name, chunks) {
  const file = checkedName(name, ['json', 'csv'])
  const chosen = await chooseFile(file, file.endsWith('.json') ? 'JSON' : 'CSV')
  if (!chosen) return
  const temp = path.join(path.dirname(chosen), `.replay-${randomBytes(16).toString('hex')}.tmp`)
  const handle = await open(temp, 'wx', 0o600)
  try {
    try {
      for await (const chunk of chunks) await handle.writeFile(chunk)
    } finally {
      await handle.close()
    }
    await rename(temp, chosen)
  } catch (error) {
    await rm(temp, { force: true })
    throw error
  }
}

async function chooseFile(file, label) {
  const { canceled, filePath } = await dialog.showSaveDialog(win, {
    defaultPath: path.join(app.getPath('documents'), file),
    filters: [{ name: label, extensions: [path.extname(file).slice(1)] }],
  })
  return canceled ? undefined : filePath
}

async function forward(signal) {
  const response = await request('/frames', { signal })
  if (!response.ok) throw new Error('Cannot open frame stream')
  let buffer = ''
  for await (const chunk of response.body.pipeThrough(new TextDecoderStream())) {
    buffer += chunk
    const records = buffer.split('\n\n')
    buffer = records.pop()
    for (const record of records) {
      if (record.startsWith('data: ') && !signal.aborted && !win.isDestroyed()) {
        win.webContents.send('frame', record.slice(6))
      }
    }
  }
  if (!signal.aborted) throw new Error('Frame stream closed')
}

if (!app.requestSingleInstanceLock()) app.quit()
else {
  app.on('second-instance', () => { if (win?.isMinimized()) win.restore(); win?.focus() })
  app.on('window-all-closed', () => app.quit())
  app.on('before-quit', event => {
    if (stopping || !child?.pid || child.exitCode !== null || child.signalCode) return
    event.preventDefault()
    stopping = true
    stream?.abort()
    const timer = setTimeout(() => child.kill('SIGKILL'), 10000)
    child.once('exit', () => { clearTimeout(timer); app.quit() })
    child.kill('SIGTERM')
  })
  for (const signal of ['SIGTERM', 'SIGINT']) process.on(signal, () => app.quit())
  app.whenReady().then(start).catch(fail)
}
