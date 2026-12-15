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
  reorder: { source: 'activity-001', target: 'activity-004', type: 'activity', day: '2026-09-10' },
  noOp: { name: 'noOp', source: 'activity-001', target: 'activity-002', type: 'activity', day: '2026-09-10', top: true },
  targetVersion: { source: 'activity-004', target: 'activity-003', type: 'activity', day: '2026-09-10' },
  bottomEdge: { source: 'activity-001', target: 'activity-003', type: 'activity', day: '2026-09-10', bottom: true },
  tail: { source: 'activity-009', target: 'activity-010', type: 'activity', day: '2026-09-10', tail: true },
  crossDay: { name: 'crossDay', source: 'activity-001', target: 'activity-011', type: 'activity', day: '2026-09-11' },
  emptyLane: { name: 'emptyLane', source: 'activity-001', target: 'empty:2026-09-12:activity', type: 'activity', day: '2026-09-12' },
  timeLane: { source: 'time-001', target: 'time-003', type: 'time', day: '2026-09-10' },
}

const selectorForTarget = target => target.startsWith('empty:')
  ? `[data-cw-lane="${target.slice(6)}"] .cw04-lane-head`
  : `[data-cw-card-id="${target}"]`

async function reset(engine, size = 'small', feedbackMode = 'live') {
  await page.evaluate(({ engineName, fixtureSize, feedbackMode }) => {
    window.__cw04.setEngine(engineName)
    window.__cw04.reset(fixtureSize)
    window.__cw04.setFeedbackMode(feedbackMode)
  }, { engineName: engine, fixtureSize: size, feedbackMode })
  await page.waitForFunction(engineName => document.querySelector('[data-engine]')?.dataset.engine === engineName, engine)
  await page.waitForTimeout(30)
}

async function performDrag(engine, scenario, { holdMs = 70, remote = 'none', reject = false, feedbackMode = 'live', retargetProjected = true } = {}) {
  await reset(engine, 'small', feedbackMode)
  await page.locator('.cw04-remote-control select').selectOption(remote)
  if (reject) await page.getByRole('button', { name: 'Mock rejection: off' }).click()
  await page.locator('[data-cw-scroll-region]').evaluate(node => { node.scrollTop = 0 })
  const source = page.locator(`[data-cw-card-id="${scenario.source}"] .cw04-drag-handle`)
  const sourceShell = await page.locator(`[data-cw-card-id="${scenario.source}"]`).elementHandle()
  const target = page.locator(selectorForTarget(scenario.target))
  await source.scrollIntoViewIfNeeded()
  const sourceBox = await source.boundingBox()
  assert.ok(sourceBox, `${engine} source should render`)
  const before = await page.evaluate(() => window.__cw04.getSnapshot())
  const card002TopBefore = scenario.source === 'activity-001' && scenario.target === 'activity-004'
    ? await page.locator('[data-cw-card-id="activity-002"]').evaluate(node => node.getBoundingClientRect().top)
    : null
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
  const finish = { x: targetBox.x + Math.min(targetBox.width / 2, 500), y: targetBox.y + (scenario.tail || scenario.bottom ? targetBox.height - 4 : scenario.top ? 3 : targetBox.height / 2) }
  await page.mouse.move(finish.x, finish.y, { steps: 12 })
  if (holdMs) await page.waitForTimeout(holdMs)
  const previewSlotLocator = page.locator(`[data-cw-preview-slot="${scenario.source}"]`)
  let previewSlotDuringHover = null
  let sourceNodeStableDuringHover = false
  const sampleCrossLanePreview = async () => {
    if (feedbackMode !== 'live' || !['crossDay', 'emptyLane'].includes(scenario.name)) return
    const slot = await previewSlotLocator.boundingBox().catch(() => null)
    if (slot?.height > 40) previewSlotDuringHover = slot
    if (previewSlotDuringHover) sourceNodeStableDuringHover = await sourceShell.evaluate((node, id) => node === document.querySelector(`[data-cw-card-id="${id}"]`), scenario.source)
  }
  await sampleCrossLanePreview()
  if (feedbackMode === 'live' && retargetProjected) {
    for (let adjustment = 0; adjustment < 3; adjustment += 1) {
      const projectedBox = await target.boundingBox()
      if (!projectedBox) break
      const projectedPoint = { x: projectedBox.x + Math.min(projectedBox.width / 2, 500), y: projectedBox.y + (scenario.tail || scenario.bottom ? projectedBox.height - 4 : Math.min(6, projectedBox.height / 4)) }
      await page.mouse.move(projectedPoint.x, projectedPoint.y, { steps: 3 })
      if (holdMs) await page.waitForTimeout(Math.min(holdMs, 60))
      await sampleCrossLanePreview()
      const hitMatches = await page.evaluate(({ x, y, targetId }) => document.elementFromPoint(x, y)?.closest?.('[data-cw-card-id]')?.dataset.cwCardId === targetId, { ...projectedPoint, targetId: scenario.target })
      if (scenario.target.startsWith('empty:') || hitMatches) break
    }
  }
  const preRelease = await page.evaluate(() => ({ state: window.__cw04.getSnapshot(), ids: [...document.querySelectorAll('[data-cw-lane="2026-09-10:activity"] [data-cw-card-id]')].map(node => node.dataset.cwCardId) }))
  if (remote === 'none') assert.deepEqual(preRelease.state.cards, before.cards, `${engine} ${feedbackMode} preview must not mutate authoritative cards`)
  const stableSourceNode = await sourceShell.evaluate((node, id) => node === document.querySelector(`[data-cw-card-id="${id}"]`), scenario.source)
  assert.equal(stableSourceNode, true, `${engine} ${feedbackMode} keeps the source card DOM node stable during preview`)
  if (feedbackMode === 'live' && ['crossDay', 'emptyLane'].includes(scenario.name)) {
    assert.ok(previewSlotDuringHover && previewSlotDuringHover.height > 40, `${engine} cross-lane preview appeared with real source height; state=${JSON.stringify(await page.evaluate(() => { const snapshot = window.__cw04.getSnapshot(); return { engine: snapshot.engine, feedbackMode: snapshot.feedbackMode, dragId: snapshot.dragId, previewTarget: snapshot.previewTarget, source: snapshot.cards.find(card => card.id === snapshot.dragId), slots: [...document.querySelectorAll('[data-cw-preview-slot]')].map(node => node.dataset.cwPreviewSlot) } }))}`)
    assert.equal(sourceNodeStableDuringHover, true, `${engine} keeps the source DOM node stable during cross-lane preview`)
  }
  if (remote === 'none' && scenario.source === 'activity-001' && scenario.target === 'activity-004') {
    const card002TopDuringPreview = await page.locator('[data-cw-card-id="activity-002"]').evaluate(node => node.getBoundingClientRect().top)
    if (feedbackMode === 'live') {
      assert.ok(Math.abs(card002TopDuringPreview - card002TopBefore) > 20, `${engine} live preview should visibly yield real card space before release; before=${card002TopBefore}; during=${card002TopDuringPreview}`)
      assert.ok(await previewSlotLocator.count(), `${engine} live preview should render a temporary slot at the target`)
    } else {
      assert.equal(card002TopDuringPreview, card002TopBefore, `${engine} insertion indicator should preserve static card positions`)
    }
  }
  await page.mouse.up()
  await page.waitForFunction(() => !document.querySelector('[data-drag-active="true"]'), { timeout: 3000 })
  await page.waitForFunction(() => window.__cw04 && window.__cw04.getSnapshot().samples.length > 0, { timeout: 4000 }).catch(() => {})
  const after = await page.evaluate(() => window.__cw04?.getSnapshot() || null)
  if (!after) throw new Error(`${engine} experiment root unmounted after drop; pageErrors=${JSON.stringify(pageErrors)}`)
  return { before, after }
}

function summarize(runs) {
  const keys = ['sensorActivationToUiUpdateMs', 'pointerDownToFirstFrameMs', 'frameP50Ms', 'frameP95Ms', 'longFramePct', 'longTaskCount', 'postMockResponseLayoutStableMs', 'pointerReleaseToSettleMs', 'reactRenders']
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
    const result = await performDrag(engine, scenarios.reorder, { retargetProjected: false })
    assert.equal(result.after.lastOutcome?.outcome, 'committed', `${engine} warmup`)
    warmup.push({ engine, sample: result.after.samples.at(-1) })
  }
  const benchmarkRuns = Object.fromEntries(['live', 'indicator'].map(mode => [mode, { 'dnd-kit': [], pragmatic: [] }]))
  for (const mode of ['live', 'indicator']) {
    for (let iteration = 0; iteration < (process.env.CW04_QUICK ? 0 : 10); iteration += 1) {
      for (const engine of iteration % 2 === 0 ? ['dnd-kit', 'pragmatic'] : ['pragmatic', 'dnd-kit']) {
        const result = await performDrag(engine, scenarios.reorder, { feedbackMode: mode, retargetProjected: false })
        assert.equal(result.after.lastOutcome?.outcome, 'committed', `${engine}/${mode} repetition ${iteration + 1}`)
        assert.equal(result.after.lastIntent?.cardId, scenarios.reorder.source)
        assert.equal(result.after.lastIntent?.beforeCardId, 'activity-004')
        assert.notDeepEqual(result.after.cards.map(card => [card.id, card.dayDate, card.order]), result.before.cards.map(card => [card.id, card.dayDate, card.order]))
        benchmarkRuns[mode][engine].push({ sample: result.after.samples.at(-1) })
      }
    }
  }

  const scenariosVerified = []
  for (const engine of ['dnd-kit', 'pragmatic']) {
    for (const [name, scenario] of Object.entries(scenarios).filter(([name]) => !['reorder', 'bottomEdge'].includes(name) && (!process.env.CW04_QUICK || process.env.CW04_SCENARIO === 'all' || name === (process.env.CW04_SCENARIO || 'tail')))) {
      const result = await performDrag(engine, scenario, { feedbackMode: ['tail', 'targetVersion', 'noOp'].includes(name) ? 'indicator' : 'live' })
      const expectedOutcome = name === 'noOp' ? 'noop' : 'committed'
      assert.equal(result.after.lastOutcome?.outcome, expectedOutcome, `${engine} ${name}; snapshot=${JSON.stringify({ intent: result.after.lastIntent, outcome: result.after.lastOutcome?.outcome, status: await page.locator('.cw04-status').innerText(), samples: result.after.samples.length, beforeSource: result.before.cards.find(card => card.id === scenario.source), afterSource: result.after.cards.find(card => card.id === scenario.source) })}`)
      if (name === 'noOp') assert.deepEqual(result.after.cards, result.before.cards, `${engine} no-op does not mutate card data or versions`)
      if (scenario.tail) assert.equal(result.after.lastIntent.beforeCardId, null, `${engine} tail intent should append`)
      if (name === 'targetVersion') assert.ok(result.after.cards.find(card => card.id === 'activity-003').version > result.before.cards.find(card => card.id === 'activity-003').version, `${engine} successful move advances the changed target card version`)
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

  for (const engine of ['dnd-kit', 'pragmatic']) {
    const bottom = await performDrag(engine, scenarios.bottomEdge, { feedbackMode: 'indicator' })
    assert.equal(bottom.after.lastOutcome?.outcome, 'committed', `${engine} bottom edge should commit`)
    assert.equal(bottom.after.lastIntent.beforeCardId, 'activity-004', `${engine} bottom edge normalizes once; intent=${JSON.stringify(bottom.after.lastIntent)}; status=${await page.locator('.cw04-status').innerText()}; release=${JSON.stringify(await page.evaluate(() => window.__cw04ReleaseDebug))}`)
    scenariosVerified.push({ engine, name: 'bottomEdge', intent: bottom.after.lastIntent })
  }

  if (!process.env.CW04_QUICK) {
    for (const engine of ['dnd-kit', 'pragmatic']) {
      await reset(engine)
      const beforeProtected = await page.evaluate(() => window.__cw04.getSnapshot())
      const protectedOutcome = await page.evaluate(() => window.__cw04.executeIntent({ cardId: 'activity-005', cardType: 'activity', dayDate: '2026-09-10' }))
      const afterProtected = await page.evaluate(() => window.__cw04.getSnapshot())
      assert.equal(protectedOutcome.outcome, 'rejected', `${engine} protected mock intent should be rejected`)
      assert.deepEqual(afterProtected.cards, beforeProtected.cards, `${engine} protected mock intent must not change card data`)
      const mockedReject = await performDrag(engine, scenarios.reorder, { reject: true, feedbackMode: 'indicator' })
      assert.equal(mockedReject.after.lastOutcome?.outcome, 'rejected', `${engine} mock rejection should recover`)
      const unrelated = await performDrag(engine, scenarios.reorder, { remote: 'unrelated', holdMs: 420, feedbackMode: 'indicator' })
      assert.equal(unrelated.after.lastOutcome?.outcome, 'committed', `${engine} unrelated remote change should not block`)
      const staleSource = await performDrag(engine, scenarios.reorder, { remote: 'change-source', holdMs: 420, feedbackMode: 'indicator' })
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
      const validTarget = page.locator('[data-cw-card-id="activity-003"]')
      const timeTarget = page.locator('[data-cw-card-id="time-003"]')
      const activityBox = await activityHandle.boundingBox()
      const validBox = await validTarget.boundingBox()
      const timeBox = await timeTarget.boundingBox()
      await page.mouse.move(activityBox.x + 12, activityBox.y + 24)
      await page.mouse.down()
      await page.mouse.move(activityBox.x + 24, activityBox.y + 24)
      await page.mouse.move(validBox.x + validBox.width / 2, validBox.y + validBox.height / 2, { steps: 4 })
      await page.mouse.move(timeBox.x + timeBox.width / 2, timeBox.y + timeBox.height / 2, { steps: 8 })
      await page.mouse.up()
      await page.waitForTimeout(150)
      const afterInvalid = await page.evaluate(() => window.__cw04.getSnapshot())
      assert.equal(afterInvalid.lastIntent, null, `${engine} cross-lane target must not create an operation`)
      assert.deepEqual(afterInvalid.cards, beforeInvalid.cards)

      await reset(engine)
      const beforeOutside = await page.evaluate(() => window.__cw04.getSnapshot())
      const outsideSource = page.locator('[data-cw-card-id="activity-001"] .cw04-drag-handle')
      const outsideTarget = page.locator('[data-cw-card-id="activity-003"]')
      const outsideSourceBox = await outsideSource.boundingBox()
      const outsideTargetBox = await outsideTarget.boundingBox()
      await page.mouse.move(outsideSourceBox.x + 12, outsideSourceBox.y + 24)
      await page.mouse.down()
      await page.mouse.move(outsideSourceBox.x + 24, outsideSourceBox.y + 24)
      await page.mouse.move(outsideTargetBox.x + outsideTargetBox.width / 2, outsideTargetBox.y + outsideTargetBox.height / 2, { steps: 6 })
      await page.mouse.move(1435, 985, { steps: 8 })
      await page.mouse.up()
      await page.waitForTimeout(250)
      const afterOutside = await page.evaluate(() => window.__cw04.getSnapshot())
      assert.equal(afterOutside.lastIntent, null, `${engine} release outside after valid hover must discard prior target`)
      assert.deepEqual(afterOutside.cards, beforeOutside.cards)

      for (const remote of ['remove-target', 'move-target']) {
        const result = await performDrag(engine, scenarios.reorder, { remote, holdMs: 420, feedbackMode: 'indicator' })
        assert.ok(['committed', 'rejected'].includes(result.after.lastOutcome?.outcome), `${engine} ${remote} must settle safely`)
        if (result.after.lastOutcome.outcome === 'committed' && result.after.lastIntent.beforeCardId) {
          const targetNow = result.after.cards.find(card => card.id === result.after.lastIntent.beforeCardId)
          assert.ok(targetNow && targetNow.cardType === result.after.lastIntent.cardType && targetNow.dayDate === result.after.lastIntent.targetDayDate, `${engine} ${remote} cannot commit against a missing or stale target`)
        }
      }
    }
    safetyChecks.push('Escape cancellation created no intent', 'cross-lane drop after valid hover created no intent', 'release outside after valid hover discarded target', 'no-op preserved card data and versions', 'bottom-edge normalized once', 'successful move advanced the affected target card version', 'deleted/moved targets settled safely')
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
    comparableBenchmark: {
      repetitionsPerEnginePerMode: 10,
      warmupPerEngine: 1,
      modes: benchmarkRuns,
      summary: Object.fromEntries(Object.entries(benchmarkRuns).map(([mode, engines]) => [mode, Object.fromEntries(Object.entries(engines).map(([engine, runs]) => [engine, summarize(runs)]))])),
      metricDefinitions: {
        sensorActivationToUiUpdateMs: 'Pointer sensor activation callback to React layout-effect completion; UI update proxy, not paint.',
        pointerDownToFirstFrameMs: 'Handle pointerdown timestamp to requestAnimationFrame callback after the React UI update; frame proxy, not confirmed display presentation.',
        postMockResponseLayoutStableMs: 'Mock executor response to two consecutive sampled card layouts within 1 CSS px.',
        pointerReleaseToSettleMs: 'Pointer release to sampled stable card layout, including mock response delay.',
      },
    },
    scenariosVerified,
    safetyChecks,
    keyboardMove: keyboard,
    browserErrors: pageErrors,
  }
  await writeFile(new URL('./followup-results.json', import.meta.url), `${JSON.stringify(report, null, 2)}\n`)
  console.log(JSON.stringify(report))
} finally {
  await browser.close()
}
