import test from 'node:test'
import { execFile } from 'node:child_process'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { promisify } from 'node:util'
import electron from 'electron'
import { build } from 'vite'
import assert from 'node:assert/strict'

test('Electron startup, frame subscription, transport and operation retries', async t => {
  const dir = await mkdtemp(join(tmpdir(), 'replay-smoke-'))
  t.after(() => rm(dir, { recursive: true, force: true }))
  await build({ logLevel: 'error', build: { outDir: join(dir, 'dist') } })
  const { stdout, stderr } = await promisify(execFile)(electron, ['tests/smoke.cjs', dir], { timeout: 30000 })
  assert.match(stdout, /Replay smoke passed/, stderr)
})
