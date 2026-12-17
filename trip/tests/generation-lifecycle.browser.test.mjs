import test from 'node:test'
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { createServer } from 'vite'

const requireFrontend = createRequire(new URL('../../frontend/package.json', import.meta.url))

test('browser recovers generation status on reload, SSE loss and trip switching', {
  skip: process.env.CADENSY_RUN_GENERATION_BROWSER !== '1',
  timeout: 45000,
}, async () => {
  const { chromium } = requireFrontend('@playwright/test')
  const states = {
    'trip-a': { run_id: 'run-a', state: 'running', phase: 'researching', state_version: 1, created_at: '2026-01-01' },
    'trip-b': { run_id: 'run-b', state: 'queued', phase: 'preparing', state_version: 1, created_at: '2026-01-02' },
  }
  const streams = new Set()
  let revoked = false
  const server = await createServer({
    root: fileURLToPath(new URL('..', import.meta.url)),
    configFile: false,
    server: { host: '127.0.0.1', port: 0, strictPort: true },
    plugins: [{ name: 'generation-browser-fixture', configureServer(vite) {
      vite.middlewares.use((req, res, next) => {
        const path = new URL(req.url, 'http://localhost').pathname
        if (path === '/test-events') {
          res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache' })
          res.write('event: ready\ndata: {}\n\n')
          streams.add(res)
          req.on('close', () => streams.delete(res))
          return
        }
        const match = path.match(/^\/api\/trips\/(trip-[ab])\/generation-runs\/current$/)
        if (match) {
          res.writeHead(revoked ? 403 : 200, { 'Content-Type': 'application/json' })
          res.end(JSON.stringify(revoked ? {} : states[match[1]]))
          return
        }
        next()
      })
    } }],
  })
  await server.listen()
  const address = server.httpServer.address()
  const browser = await chromium.launch({ headless: true })
  try {
    const page = await browser.newPage()
    await page.goto('http://127.0.0.1:' + address.port + '/tests/fixtures/generation-browser.html')
    await page.waitForFunction(() => document.querySelector('#state')?.textContent === 'run-a:running')
    await page.reload()
    await page.waitForFunction(() => document.querySelector('#state')?.textContent === 'run-a:running')
    states['trip-a'] = { ...states['trip-a'], state: 'succeeded', state_version: 2 }
    for (const stream of streams) stream.write('event: invalidate\ndata: {"trip_id":"trip-a","scopes":["generation"]}\n\n')
    await page.waitForFunction(() => document.querySelector('#state')?.textContent === 'run-a:succeeded')
    assert.equal(await page.locator('#successes').textContent(), '1')
    await page.getByRole('button', { name: 'Switch trip' }).click()
    await page.waitForFunction(() => document.querySelector('#state')?.textContent === 'run-b:queued')
    for (const stream of streams) stream.end()
    states['trip-b'] = { ...states['trip-b'], state: 'failed', state_version: 2 }
    await page.waitForFunction(() => document.querySelector('#state')?.textContent === 'run-b:failed', null, { timeout: 12000 })
    revoked = true
    await page.waitForFunction(() => document.querySelector('#state')?.textContent === 'none', null, { timeout: 20000 })
  } finally {
    for (const stream of streams) stream.end()
    await browser.close()
    await server.close()
  }
})
