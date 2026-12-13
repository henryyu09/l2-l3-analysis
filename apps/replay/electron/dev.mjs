import { spawn } from 'node:child_process'
import electron from 'electron'
import { createServer } from 'vite'

const server = await createServer({ server: { host: '127.0.0.1', port: 5173, strictPort: true } })
await server.listen()
const shell = spawn(electron, ['.'], { env: { ...process.env, REPLAY_DEV: '1' }, stdio: 'inherit' })
shell.once('exit', async code => {
  await server.close()
  process.exitCode = code ?? 1
})
