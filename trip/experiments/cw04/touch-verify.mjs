import assert from 'node:assert/strict'
import { chromium } from '../../../frontend/node_modules/playwright/index.mjs'

const origin = process.env.CW04_ORIGIN || 'http://127.0.0.1:4174/'
const browser = await chromium.launch({ headless: true })
const results = []

try {
  for (const engine of ['dnd-kit', 'pragmatic']) {
    const context = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 1 })
    const page = await context.newPage()
    const errors = []
    page.on('pageerror', error => errors.push(error.message))
    page.on('console', message => { if (message.type() === 'error') errors.push(message.text()) })
    await page.goto(origin, { waitUntil: 'networkidle' })
    await page.waitForFunction(() => Boolean(window.__cw04))
    await page.evaluate(engineName => { window.__cw04.setEngine(engineName); window.__cw04.reset('small') }, engine)
    await page.waitForFunction(engineName => document.querySelector('[data-engine]')?.dataset.engine === engineName, engine)
    const handle = page.locator('[data-cw-card-id="activity-001"] .cw04-drag-handle')
    const target = page.locator('[data-cw-card-id="activity-003"]')
    await handle.scrollIntoViewIfNeeded()
    await target.scrollIntoViewIfNeeded()
    const sourceRect = await handle.boundingBox()
    const targetRect = await target.boundingBox()
    assert.ok(sourceRect && targetRect, `${engine} mobile cards must render`)
    const cdp = await context.newCDPSession(page)
    await cdp.send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 1 })
    const point = (x, y) => ({ x: Math.round(x), y: Math.round(y), id: 1, radiusX: 1, radiusY: 1, force: 1 })
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [point(sourceRect.x + 15, sourceRect.y + sourceRect.height / 2)] })
    await page.waitForTimeout(300)
    for (let step = 1; step <= 12; step += 1) {
      const ratio = step / 12
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [point(sourceRect.x + 15 + (targetRect.x + targetRect.width / 2 - sourceRect.x - 15) * ratio, sourceRect.y + sourceRect.height / 2 + (targetRect.y + targetRect.height / 2 - sourceRect.y - sourceRect.height / 2) * ratio)] })
      await page.waitForTimeout(20)
    }
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
    await page.waitForFunction(() => window.__cw04?.getSnapshot().samples.length > 0, { timeout: 5000 }).catch(() => {})
    const snapshot = await page.evaluate(() => window.__cw04?.getSnapshot() || null)
    assert.equal(snapshot?.lastOutcome?.outcome, 'committed', `${engine} emulated touch move did not commit`)
    assert.equal(snapshot.lastIntent.cardId, 'activity-001')
    assert.deepEqual(errors, [], `${engine} mobile page errors`)
    results.push({ engine, outcome: snapshot.lastOutcome.outcome, intent: snapshot.lastIntent, viewport: '390x844' })
    await context.close()
  }
  console.log(JSON.stringify({ status: 'PASS', evidence: 'Chromium CDP touch emulation; not a physical-device test', origin, results }))
} finally {
  await browser.close()
}
