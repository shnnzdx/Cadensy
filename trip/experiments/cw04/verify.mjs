import assert from 'node:assert/strict'
import { writeFile } from 'node:fs/promises'
import { chromium } from '../../../frontend/node_modules/playwright/index.mjs'

const origin = process.env.CW04_ORIGIN || 'http://127.0.0.1:4174/'
const browser = await chromium.launch({ headless: true })
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
const pageErrors = []
page.on('pageerror', error => pageErrors.push(error.message))
page.on('console', message => { if (message.type() === 'error') pageErrors.push(message.text()) })

const scenarios = {
  reorder: { source: 'activity-001', target: 'activity-003', type: 'activity', day: '2026-09-10' },
  tail: { source: 'activity-009', target: 'activity-010', type: 'activity', day: '2026-09-10', tail: true },
  crossDay: { source: 'activity-001', target: 'activity-011', type: 'activity', day: '2026-09-11' },
  emptyLane: { source: 'activity-001', target: 'empty:2026-09-12:activity', type: 'activity', day: '2026-09-12' },
  timeLane: { source: 'time-001', target: 'time-003', type: 'time', day: '2026-09-10' },
}

const selectorForTarget = target => target.startsWith('empty:')
  ? `[data-cw-lane="${target.slice(6)}"] [data-cw-empty]`
  : `[data-cw-card-id="${target}"]`

async function reset(engine, size = 'small') {
  await page.evaluate(({ engineName, fixtureSize }) => {
    window.__cw04.setEngine(engineName)
    window.__cw04.reset(fixtureSize)
  }, { engineName: engine, fixtureSize: size })
  await page.waitForFunction(engineName => document.querySelector('[data-engine]')?.dataset.engine === engineName, engine)
  await page.waitForTimeout(30)
}

async function performDrag(engine, scenario, { holdMs = 70, remote = 'none', reject = false } = {}) {
  await reset(engine)
  await page.locator('.cw04-remote-control select').selectOption(remote)
  if (reject) await page.getByRole('button', { name: 'Mock rejection: off' }).click()
  await page.locator('[data-cw-scroll-region]').evaluate(node => { node.scrollTop = 0 })
  const source = page.locator(`[data-cw-card-id="${scenario.source}"] .cw04-drag-handle`)
  const target = page.locator(selectorForTarget(scenario.target))
  await source.scrollIntoViewIfNeeded()
  const sourceBox = await source.boundingBox()
  assert.ok(sourceBox, `${engine} source should render`)
  const before = await page.evaluate(() => window.__cw04.getSnapshot())
  const start = { x: sourceBox.x + sourceBox.width / 2, y: sourceBox.y + sourceBox.height / 2 }
  await page.mouse.move(start.x, start.y)
  await page.mouse.down()
  await page.mouse.move(start.x + 8, start.y + 2)
  const region = page.locator('[data-cw-scroll-region]')
  const regionBox = await region.boundingBox()
  const edge = { x: regionBox.x + Math.min(regionBox.width - 32, 600), y: regionBox.y + regionBox.height - 14 }
  const initialTargetBox = await target.boundingBox()
  let targetBox = initialTargetBox
  let revealAttempts = 0
  const initiallyVisible = targetBox && targetBox.y >= regionBox.y + 4 && targetBox.y + targetBox.height <= regionBox.y + regionBox.height - 6
  if (!initiallyVisible) {
    for (let attempt = 0; attempt < 18; attempt += 1) {
      revealAttempts = attempt + 1
      await page.mouse.move(edge.x, edge.y, { steps: 6 })
      await page.waitForTimeout(180)
      targetBox = await target.boundingBox()
      if (targetBox && targetBox.y >= regionBox.y + 4 && targetBox.y + targetBox.height <= regionBox.y + regionBox.height - 6) break
    }
    await page.mouse.move(edge.x, regionBox.y + regionBox.height / 2, { steps: 4 })
    await page.waitForTimeout(180)
    targetBox = await target.boundingBox()
  }
  assert.ok(targetBox && targetBox.y >= regionBox.y - 20 && targetBox.y + targetBox.height <= regionBox.y + regionBox.height + 20, `${engine} auto-scroll should reveal ${scenario.target}; initial=${JSON.stringify(initialTargetBox)} target=${JSON.stringify(targetBox)} region=${JSON.stringify(regionBox)} attempts=${revealAttempts} scroll=${await region.evaluate(node => node.scrollTop)}`)
  const finish = { x: targetBox.x + Math.min(targetBox.width / 2, 500), y: targetBox.y + (scenario.tail ? targetBox.height - 4 : targetBox.height / 2) }
  await page.mouse.move(finish.x, finish.y, { steps: 12 })
  if (holdMs) await page.waitForTimeout(holdMs)
  await page.mouse.up()
  await page.waitForFunction(() => !document.querySelector('[data-drag-active="true"]'), { timeout: 3000 })
  await page.waitForFunction(() => window.__cw04 && window.__cw04.getSnapshot().samples.length > 0, { timeout: 4000 }).catch(() => {})
  const after = await page.evaluate(() => window.__cw04?.getSnapshot() || null)
  if (!after) throw new Error(`${engine} experiment root unmounted after drop; pageErrors=${JSON.stringify(pageErrors)}`)
  return { before, after }
}

function summarize(runs) {
  const keys = ['pickupResponseMs', 'frameP50Ms', 'frameP95Ms', 'longFramePct', 'longTaskCount', 'dropSettlingMs', 'reactRenders']
  const percentile = (values, p) => {
    const ordered = [...values].sort((a, b) => a - b)
    return ordered.length ? Number(ordered[Math.min(ordered.length - 1, Math.ceil(ordered.length * p) - 1)].toFixed(2)) : null
  }
  return Object.fromEntries(keys.map(key => {
    const values = runs.map(run => run.sample[key]).filter(Number.isFinite)
    return [key, { n: values.length, median: percentile(values, 0.5), p95: percentile(values, 0.95), min: values.length ? Math.min(...values) : null, max: values.length ? Math.max(...values) : null }]
  }))
}

try {
  await page.goto(origin, { waitUntil: 'networkidle' })
  await page.waitForFunction(() => Boolean(window.__cw04))
  const initial = await page.evaluate(() => window.__cw04.getSnapshot())
  assert.equal(initial.cards.filter(card => card.cardType === 'activity').length, 20)
  assert.equal(initial.cards.filter(card => card.cardType === 'time').length, 16)
  assert.equal(await page.locator('[data-cw-day-section]').count(), 3)
  assert.equal(await page.locator('[data-cw-lane="2026-09-12:activity"] [data-cw-empty]').count(), 1)
  assert.deepEqual(pageErrors, [])
  const fixtureSizes = []
  for (const [size, activities, times, days] of [['typical', 50, 40, 5], ['stress', 150, 120, 10]]) {
    await page.evaluate(fixtureSize => window.__cw04.reset(fixtureSize), size)
    await page.waitForFunction(fixtureSize => window.__cw04.getSnapshot().size === fixtureSize, size)
    const snapshot = await page.evaluate(() => window.__cw04.getSnapshot())
    assert.equal(snapshot.cards.filter(card => card.cardType === 'activity').length, activities)
    assert.equal(snapshot.cards.filter(card => card.cardType === 'time').length, times)
    assert.equal(await page.locator('[data-cw-day-section]').count(), days)
    fixtureSizes.push({ size, activities, times, days })
  }
  await page.evaluate(() => window.__cw04.reset('small'))
  await page.waitForFunction(() => window.__cw04.getSnapshot().size === 'small')

  // Warm both candidates, then alternate ten identical production-build drags.
  const warmup = []
  for (const engine of (process.env.CW04_QUICK ? [] : ['dnd-kit', 'pragmatic'])) {
    const result = await performDrag(engine, scenarios.reorder)
    assert.equal(result.after.lastOutcome?.outcome, 'committed', `${engine} warmup`)
    warmup.push({ engine, sample: result.after.samples.at(-1) })
  }
  const benchmarkRuns = { 'dnd-kit': [], pragmatic: [] }
  for (let iteration = 0; iteration < (process.env.CW04_QUICK ? 0 : 10); iteration += 1) {
    for (const engine of iteration % 2 === 0 ? ['dnd-kit', 'pragmatic'] : ['pragmatic', 'dnd-kit']) {
      const result = await performDrag(engine, scenarios.reorder)
      assert.equal(result.after.lastOutcome?.outcome, 'committed', `${engine} repetition ${iteration + 1}`)
      assert.equal(result.after.lastIntent?.cardId, scenarios.reorder.source)
      assert.equal(result.after.lastIntent?.beforeCardId, 'activity-003')
      assert.notDeepEqual(result.after.cards.map(card => [card.id, card.dayDate, card.order]), result.before.cards.map(card => [card.id, card.dayDate, card.order]))
      benchmarkRuns[engine].push({ sample: result.after.samples.at(-1) })
    }
  }

  const scenariosVerified = []
  for (const engine of ['dnd-kit', 'pragmatic']) {
    for (const [name, scenario] of Object.entries(scenarios).filter(([name]) => name !== 'reorder' && (!process.env.CW04_QUICK || process.env.CW04_SCENARIO === 'all' || name === (process.env.CW04_SCENARIO || 'tail')))) {
      const result = await performDrag(engine, scenario)
      assert.equal(result.after.lastOutcome?.outcome, 'committed', `${engine} ${name}; snapshot=${JSON.stringify({ intent: result.after.lastIntent, outcome: result.after.lastOutcome?.outcome, status: await page.locator('.cw04-status').innerText(), samples: result.after.samples.length, beforeSource: result.before.cards.find(card => card.id === scenario.source), afterSource: result.after.cards.find(card => card.id === scenario.source) })}`)
      if (scenario.tail) assert.equal(result.after.lastIntent.beforeCardId, null, `${engine} tail intent should append`)
      assert.equal(result.after.lastIntent?.cardType, scenario.type)
      assert.equal(result.after.lastIntent?.targetDayDate, scenario.day, `${engine} ${name} intent=${JSON.stringify(result.after.lastIntent)} outcome=${result.after.lastOutcome?.reason}`)
      if (scenario.type === 'time') {
        assert.deepEqual(result.after.cards.filter(card => card.cardType === 'activity'), result.before.cards.filter(card => card.cardType === 'activity'), 'TimeCard movement must leave ActivityCards untouched')
      } else {
        assert.deepEqual(result.after.cards.filter(card => card.cardType === 'time'), result.before.cards.filter(card => card.cardType === 'time'), 'ActivityCard movement must leave TimeCards untouched')
      }
      scenariosVerified.push({ engine, name, intent: result.after.lastIntent })
    }

  }

  if (!process.env.CW04_QUICK) {
    for (const engine of ['dnd-kit', 'pragmatic']) {
      const protectedMove = await performDrag(engine, { ...scenarios.reorder, source: 'activity-005' })
      assert.equal(protectedMove.after.lastOutcome?.outcome, 'rejected', `${engine} protected move should be rejected`)
      const mockedReject = await performDrag(engine, scenarios.reorder, { reject: true })
      assert.equal(mockedReject.after.lastOutcome?.outcome, 'rejected', `${engine} mock rejection should recover`)
      const unrelated = await performDrag(engine, scenarios.reorder, { remote: 'unrelated', holdMs: 420 })
      assert.equal(unrelated.after.lastOutcome?.outcome, 'committed', `${engine} unrelated remote change should not block`)
      const staleSource = await performDrag(engine, scenarios.reorder, { remote: 'change-source', holdMs: 420 })
      assert.equal(staleSource.after.lastOutcome?.outcome, 'rejected', `${engine} stale source version should be rejected`)
      assert.equal(staleSource.after.lastOutcome?.cards.find(card => card.id === scenarios.reorder.source)?.order, staleSource.before.cards.find(card => card.id === scenarios.reorder.source)?.order, 'Rejected stale drag must not reorder source')
    }
  }

  // The common Move controls provide a keyboard alternative for both candidates.
  const keyboard = []
  for (const engine of ['dnd-kit', 'pragmatic']) {
    await reset(engine)
    await page.getByRole('button', { name: 'Open keyboard move controls for Harbor Museum' }).first().click()
    await page.locator('.cw04-keyboard-panel select').nth(1).selectOption('activity-003')
    await page.getByRole('button', { name: 'Apply move' }).click()
    await page.waitForFunction(() => window.__cw04.getSnapshot().lastOutcome !== null)
    assert.equal((await page.evaluate(() => window.__cw04.getSnapshot())).lastOutcome.outcome, 'committed')
    await page.waitForFunction(() => document.activeElement?.dataset.cwMoveCardId === 'activity-001')
    keyboard.push(engine)
  }

  const safetyChecks = ['protected move rejected', 'mock rejection recovered', 'unrelated remote update committed', 'stale dragged-card version rejected']
  if (!process.env.CW04_QUICK) {
    for (const engine of ['dnd-kit', 'pragmatic']) {
      await reset(engine)
      const beforeCancel = await page.evaluate(() => window.__cw04.getSnapshot())
      const source = page.locator('[data-cw-card-id="activity-001"] .cw04-drag-handle')
      const box = await source.boundingBox()
      await page.mouse.move(box.x + 12, box.y + 24)
      await page.mouse.down()
      await page.mouse.move(box.x + 28, box.y + 24)
      await page.keyboard.press('Escape')
      await page.mouse.up()
      await page.waitForFunction(() => !document.querySelector('[data-drag-active="true"]'))
      await page.waitForTimeout(120)
      const afterCancel = await page.evaluate(() => window.__cw04.getSnapshot())
      assert.equal(afterCancel.lastIntent, null, `${engine} Escape cancel must not create a write`)
      assert.deepEqual(afterCancel.cards, beforeCancel.cards)

      await reset(engine)
      const beforeInvalid = await page.evaluate(() => window.__cw04.getSnapshot())
      const activityHandle = page.locator('[data-cw-card-id="activity-001"] .cw04-drag-handle')
      const timeTarget = page.locator('[data-cw-card-id="time-003"]')
      const activityBox = await activityHandle.boundingBox()
      const timeBox = await timeTarget.boundingBox()
      await page.mouse.move(activityBox.x + 12, activityBox.y + 24)
      await page.mouse.down()
      await page.mouse.move(activityBox.x + 24, activityBox.y + 24)
      await page.mouse.move(timeBox.x + timeBox.width / 2, timeBox.y + timeBox.height / 2, { steps: 8 })
      await page.mouse.up()
      await page.waitForTimeout(150)
      const afterInvalid = await page.evaluate(() => window.__cw04.getSnapshot())
      assert.equal(afterInvalid.lastIntent, null, `${engine} cross-lane target must not create an operation`)
      assert.deepEqual(afterInvalid.cards, beforeInvalid.cards)

      for (const remote of ['remove-target', 'move-target']) {
        const result = await performDrag(engine, scenarios.reorder, { remote, holdMs: 420 })
        assert.ok(['committed', 'rejected'].includes(result.after.lastOutcome?.outcome), `${engine} ${remote} must settle safely`)
        if (result.after.lastOutcome.outcome === 'committed' && result.after.lastIntent.beforeCardId) {
          const targetNow = result.after.cards.find(card => card.id === result.after.lastIntent.beforeCardId)
          assert.ok(targetNow && targetNow.cardType === result.after.lastIntent.cardType && targetNow.dayDate === result.after.lastIntent.targetDayDate, `${engine} ${remote} cannot commit against a missing or stale target`)
        }
      }
    }
    safetyChecks.push('Escape cancellation created no intent', 'cross-lane drop created no intent', 'deleted/moved targets settled safely')
  }

  assert.deepEqual(pageErrors, [])
  const report = {
    status: 'PASS',
    url: origin,
    browser: await page.evaluate(() => navigator.userAgent),
    viewport: '1440x1000',
    productionBuild: origin.includes(':4174'),
    initialFixture: { cards: initial.cards.length, activities: 20, times: 16, days: 3 },
    fixtureSizes,
    alternatingReorderBenchmark: { repetitionsPerEngine: 10, warmupPerEngine: 1, runs: benchmarkRuns, summary: Object.fromEntries(Object.entries(benchmarkRuns).map(([engine, runs]) => [engine, summarize(runs)])) },
    scenariosVerified,
    safetyChecks,
    keyboardMove: keyboard,
    browserErrors: pageErrors,
  }
  await writeFile(new URL('./production-results.json', import.meta.url), `${JSON.stringify(report, null, 2)}\n`)
  console.log(JSON.stringify(report))
} finally {
  await browser.close()
}
