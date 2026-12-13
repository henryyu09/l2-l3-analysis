const { app, BrowserWindow, ipcMain, dialog } = require('electron')
const { randomBytes } = require('node:crypto')
const { spawn } = require('node:child_process')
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
  ipcMain.handle('status', async () => {
    for (let i = 0; !base && i < 120 && !stopping; i++) await sleep(250)
    if (!base) throw new Error('Sidecar startup timed out')
    const response = await request('/health', { signal: AbortSignal.timeout(5000) })
    return { ...await response.json(), version: app.getVersion() }
  })
  ipcMain.handle('inventory', async () => (await request('/inventory')).json())
  ipcMain.handle('load', async (_, day) => {
    const response = await request('/load', { method: 'POST', body: JSON.stringify(day) })
    if (!response.ok) throw new Error('Cannot start replay load')
  })
  ipcMain.handle('cancel', async () => {
    const response = await request('/cancel', { method: 'POST' })
    if (!response.ok) throw new Error('Cannot cancel replay load')
  })
  ipcMain.handle('control', async (_, action, value) => {
    const result = await request('/control', { method: 'POST', body: JSON.stringify({ action, value }) })
    if (!result.ok) throw new Error(`Command failed: ${result.status}`)
    return result.json()
  })
  ipcMain.on('unsubscribe', () => stream?.abort())
  ipcMain.on('subscribe', () => {
    stream?.abort()
    stream = new AbortController()
    const { signal } = stream
    forward(signal).catch(error => { if (!signal.aborted) fail(error) })
  })
  if (process.env.REPLAY_DEV === '1') await win.loadURL('http://127.0.0.1:5173')
  else await win.loadFile(path.join(__dirname, '../dist/index.html'))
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
    const timer = setTimeout(() => child.kill('SIGKILL'), 2000)
    child.once('exit', () => { clearTimeout(timer); app.quit() })
    child.kill('SIGTERM')
  })
  for (const signal of ['SIGTERM', 'SIGINT']) process.on(signal, () => app.quit())
  app.whenReady().then(start).catch(fail)
}
