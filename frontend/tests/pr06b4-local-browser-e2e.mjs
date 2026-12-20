/*
 * Real Chromium acceptance runner for the disposable PR-06B.4 database.
 * It uses public HTTP only for organizer-only lifecycle setup where no UI
 * exists; affected users are observed through the actual browser workspace.
 */
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { chromium } from '@playwright/test';

const fixturePath = process.argv[2];
const runtimeOff = process.argv.includes('--runtime-off');
const canvasOnly = process.argv.includes('--canvas-only');
const productWide = process.argv.includes('--product-wide');
if (!fixturePath || !existsSync(fixturePath)) throw new Error('fixture JSON is required');
const fixture = JSON.parse(readFileSync(fixturePath, 'utf8'));
const root = new URL('../..', import.meta.url).pathname.replace(/^\//, '').replace(/\//g, '\\');
const python = `${root}backend\\.venv\\Scripts\\python.exe`;
const base = 'http://127.0.0.1:8000';
const web = process.env.CADENSY_E2E_FRONTEND_URL || 'http://localhost:4499';
const control = process.env.CADENSY_E2E_RUNTIME_CONTROL_DIR;
const artifactDir = process.env.CADENSY_E2E_ARTIFACT_DIR || null;
const evidence = [];
const msPlaywrightDir = path.join(process.env.LOCALAPPDATA || '', 'ms-playwright');
const discoveredChromium = existsSync(msPlaywrightDir)
  ? readdirSync(msPlaywrightDir)
      .filter(entry => /^chromium-\d+$/.test(entry))
      .sort((a, b) => Number(b.split('-')[1]) - Number(a.split('-')[1]))
      .map(entry => path.join(msPlaywrightDir, entry, 'chrome-win64', 'chrome.exe'))
  : [];
const installedChromium = [
  ...discoveredChromium,
  chromium.executablePath?.(),
].find(candidate => candidate && existsSync(candidate));
if (!installedChromium) throw new Error('No preinstalled local Playwright Chromium executable was found');

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const report = (id, status, detail) => console.log(JSON.stringify({ journey: id, status, detail }));
const redactEvidenceRoute = route => route.replace(
  /^\/api\/invites\/[^/]+\/account-join$/,
  '/api/invites/[redacted-invite-token]/account-join',
);
function fixtureAssert(command, ...args) {
  const out = execFileSync(python, ['scripts/pr06b4_e2e_fixture.py', command, ...args.map(String)], {
    cwd: `${root}backend`, env: process.env, encoding: 'utf8',
  }).trim();
  const parsed = JSON.parse(out);
  evidence.push({ database: { command, ...parsed } });
  return parsed;
}
async function waitForHealth() {
  for (let i = 0; i < 80; i += 1) {
    try { if ((await fetch(`${base}/api/health`)).ok) return; } catch {}
    await sleep(125);
  }
  throw new Error('local backend health check timed out');
}
async function waitForFrontend() {
  for (let i = 0; i < 320; i += 1) {
    try { if ((await fetch(`${web}/login`)).ok) return; } catch {}
    await sleep(125);
  }
  throw new Error(`local frontend did not become reachable at ${web}`);
}
async function waitForFile(file) {
  for (let i = 0; i < 200; i += 1) {
    if (existsSync(file)) return;
    await sleep(50);
  }
  throw new Error(`timed out waiting for local runtime control file ${file}`);
}
async function reloadWorkspace(session) {
  // The V0.4 workspace keeps authenticated polling/fetch activity alive after
  // navigation. Its iframe body, followed by the journey's own UI assertion,
  // is the real readiness boundary.
  await session.page.reload({ waitUntil: 'domcontentloaded' });
  await session.frame.locator('body').waitFor();
}
async function api(token, pathName, options = {}) {
  const tripId = options.tripId || fixture.trip_id;
  const response = await fetch(`${base}${pathName}`, {
    ...options,
    headers: { Authorization: `Bearer ${token}`, 'X-Trip-Id': tripId, Accept: 'application/json', ...(options.headers || {}) },
  });
  const body = response.status === 204 ? null : await response.json().catch(() => null);
  evidence.push({ http: `${options.method || 'GET'} ${redactEvidenceRoute(pathName)}`, status: response.status });
  return { response, body };
}
async function browserApi(session, pathName, options = {}) {
  const tripId = options.tripId || fixture.trip_id;
  const result = await session.page.evaluate(async ({ baseUrl, trip, route, init }) => {
    const token = localStorage.getItem('tripsync:authToken');
    const response = await fetch(`${baseUrl}${route}`, {
      ...init,
      headers: { Authorization: `Bearer ${token}`, 'X-Trip-Id': trip, Accept: 'application/json', ...(init.headers || {}) },
    });
    return { status: response.status, body: response.status === 204 ? null : await response.json().catch(() => null) };
  }, { baseUrl: base, trip: tripId, route: pathName, init: options });
  evidence.push({ browserHttp: `${options.method || 'GET'} ${redactEvidenceRoute(pathName)}`, status: result.status });
  return { response: { status: result.status }, body: result.body };
}
async function waitForWorkspaceSseRead(session, sinceAt, timeoutMs = 4_000) {
  return session.frame.locator('body').evaluate(async ({ sinceAt, timeout }) => {
    const deadline = Date.now() + timeout
    while (Date.now() < deadline) {
      const evidence = window.__cw06RealtimeEvidence
      const events = evidence.events.filter(entry => entry.at >= sinceAt && entry.event === 'invalidate'
        && entry.data?.scopes?.includes('workspace'))
      for (const event of events) {
        const read = evidence.workspaceReads.find(
          entry => entry.at >= event.at && entry.completedAt != null,
        )
        if (read) return { event, read }
      }
      await new Promise(resolve => setTimeout(resolve, 25))
    }
    return null
  }, { sinceAt, timeout: timeoutMs })
}
async function waitForRealtimeScope(session, sinceAt, scope, timeoutMs = 6_000) {
  return session.frame.locator('body').evaluate(async (_body, args) => {
    const deadline = Date.now() + args.timeout
    while (Date.now() < deadline) {
      const event = window.__cw06RealtimeEvidence?.events.find(entry => entry.at >= args.sinceAt
        && entry.event === 'invalidate' && entry.data?.scopes?.includes(args.scope))
      if (event) return event
      await new Promise(resolve => setTimeout(resolve, 25))
    }
    return null
  }, { sinceAt, scope, timeout: timeoutMs })
}
async function login(browser, account, contextOptions = {}) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1080 }, ...contextOptions });
  await context.addInitScript(() => {
    window.__cw06RealtimeEvidence = { events: [], workspaceReads: [], presenceReads: [] };
    const originalFetch = window.fetch.bind(window);
    window.fetch = async (...args) => {
      const requestUrl = String(args[0]?.url || args[0] || '');
      const method = String(args[1]?.method || args[0]?.method || 'GET').toUpperCase();
      const at = Date.now();
      const workspaceRead = method === 'GET' && /\/api\/plans\/[^/]+\/workspace(?:\?|$)/.test(requestUrl)
        ? { at, completedAt: null, requestUrl }
        : null
      if (workspaceRead) window.__cw06RealtimeEvidence.workspaceReads.push(workspaceRead)
      if (requestUrl.includes('/workspace-presence') && method === 'GET') {
        window.__cw06RealtimeEvidence.presenceReads.push({ at, requestUrl });
      }
      let response
      try {
        response = await originalFetch(...args)
      } finally {
        if (workspaceRead) workspaceRead.completedAt = Date.now()
      }
      if (requestUrl.includes('/events') && response.body) {
        const reader = response.clone().body.getReader();
        const decoder = new TextDecoder();
        let buffered = '';
        void (async () => {
          try {
            while (true) {
              const { done, value } = await reader.read();
              if (done) break;
              buffered += decoder.decode(value, { stream: true });
              let boundary;
              while ((boundary = buffered.indexOf('\n\n')) >= 0) {
                const frame = buffered.slice(0, boundary);
                buffered = buffered.slice(boundary + 2);
                const event = frame.match(/^event: (.+)$/m)?.[1] || 'message';
                const data = frame.match(/^data: (.+)$/m)?.[1];
                if (!data) continue;
                try {
                  window.__cw06RealtimeEvidence.events.push({ at: Date.now(), event, data: JSON.parse(data) });
                } catch {}
              }
            }
          } catch {}
        })();
      }
      return response;
    };
  });
  const page = await context.newPage();
  const calls = [];
  const requests = [];
  const requestFailures = [];
  const pageErrors = [];
  page.on('request', request => {
    if (request.url().includes('/api/')) requests.push({ url: request.url(), method: request.method() });
  });
  page.on('requestfailed', request => {
    if (request.url().includes('/api/')) requestFailures.push({ url: request.url(), method: request.method(), error: request.failure()?.errorText || 'unknown' });
  });
  page.on('response', response => {
    if (response.url().includes('/api/')) calls.push({ url: response.url(), status: response.status(), method: response.request().method() });
  });
  page.on('pageerror', error => pageErrors.push(error.stack || error.message));
  await page.goto(`${web}/login`, { waitUntil: 'networkidle' });
  await page.locator('#email').fill(account.email);
  await page.locator('#password').fill(account.password);
  await page.getByRole('button', { name: /log in/i }).click();
  await page.waitForURL(`${web}/trip`, { timeout: 20_000 });
  const frame = page.frameLocator('iframe[title="TripSync workspace"]');
  await frame.locator('body').waitFor();
  const token = await page.evaluate(() => localStorage.getItem('tripsync:authToken'));
  assert.ok(token, 'real login must persist an Account token through session runtime');
  return { context, page, frame, token, calls, requests, requestFailures, pageErrors };
}
async function openPersonal(session) {
  try {
    if (await session.frame.getByRole('link', { name: 'Chat', exact: true }).count() === 0) {
      await session.frame.getByText('Review current plan', { exact: false }).first().click();
      await session.frame.getByRole('link', { name: 'Chat', exact: true }).waitFor({ state: 'visible' });
    }
    await session.frame.getByRole('link', { name: 'Chat', exact: true }).click();
  } catch (error) {
    const visibleText = await session.frame.locator('body').innerText().catch(() => '<iframe body unavailable>');
    throw new Error(`Personal chat navigation failed. iframe text: ${visibleText.slice(0, 1_500)}`, { cause: error });
  }
  const input = session.frame.getByPlaceholder('Message Cadensy...');
  await input.waitFor({ state: 'visible', timeout: 20_000 });
  return input;
}
async function openGlobalPlanAssistant(session) {
  const launch = session.frame.getByRole('button', { name: 'Ask Cadensy about this trip', exact: true });
  if (await launch.count() === 0) {
    const planLink = session.frame.getByRole('link', { name: 'Plan', exact: true });
    if (await planLink.count()) await planLink.click();
    else await session.frame.getByText('Review current plan', { exact: false }).first().click();
  }
  await launch.waitFor({ state: 'visible', timeout: 20_000 });
  await launch.click();
  const input = session.frame.getByPlaceholder('Ask Cadensy or request a change...');
  await input.waitFor({ state: 'visible', timeout: 20_000 });
  return input;
}
async function sendGlobalPlanAssistant(session, text) {
  const input = await openGlobalPlanAssistant(session);
  await input.fill(text);
  await input.press('Enter');
  await session.frame.getByText(`E2E assistant completion: ${text}`, { exact: true }).waitFor({ timeout: 25_000 });
}
async function sendPersonal(session, text) {
  const input = await openPersonal(session);
  await input.fill(text);
  await input.press('Enter');
  await session.frame.getByText(`E2E assistant completion: ${text}`, { exact: true }).waitFor({ timeout: 25_000 });
}
async function openItemAssistant(session) {
  if (await session.frame.getByTitle('Ask Cadensy').count() === 0) {
    await session.frame.getByText('Review current plan', { exact: false }).first().click();
  }
  // The plan initially renders day cards as accordions. Open the first closed
  // day through its visible header before interacting with an item action.
  const firstClosedDay = session.frame.locator('button.accordionHead[aria-expanded="false"]').first();
  if (await firstClosedDay.count()) await firstClosedDay.click();
  // Keep the fixture's first item identity, but first scroll its activity
  // card into the middle of the visible list. The sticky workspace header can
  // otherwise cover the button immediately after the dashboard transition.
  const ask = session.frame.locator('button[title="Ask Cadensy"]:visible').first();
  await ask.waitFor({ state: 'visible', timeout: 20_000 });
  await ask.evaluate(element => element.closest('.activityBlock')?.scrollIntoView({ block: 'center' }));
  await sleep(100);
  await ask.click();
  const input = session.frame.getByPlaceholder('Ask about this item or request a change...');
  await input.waitFor({ state: 'visible', timeout: 20_000 });
  return input;
}
async function sendItemAssistant(session, text) {
  const input = await openItemAssistant(session);
  await input.fill(text);
  await input.press('Enter');
  await session.frame.getByText(`E2E assistant completion: ${text}`, { exact: true }).waitFor({ timeout: 25_000 });
}
async function exercisePlanMapLifecycle(session) {
  if (await session.frame.getByRole('link', { name: 'Plan', exact: true }).count()) {
    await session.frame.getByRole('link', { name: 'Plan', exact: true }).click();
  } else {
    await session.frame.getByText('Review current plan', { exact: false }).first().click();
  }
  const map = session.frame.locator('.tripMapRail .tripLeafletMap');
  await map.waitFor({ state: 'visible', timeout: 20_000 });
  const markers = session.frame.locator('.tripMapRail .leaflet-marker-icon');
  await markers.first().waitFor({ state: 'visible', timeout: 20_000 });
  assert.ok(await markers.count() > 0, 'Plan map must render its itinerary markers');
  // Some fixture stops share a visual position; the last marker is the one
  // painted above the stack and therefore receives a real pointer click.
  await markers.last().click();
  await session.frame.locator('.tripMapRail .leafletTripMarker.selected').waitFor({ state: 'visible', timeout: 20_000 });
  const tabs = session.frame.locator('.mapDayTabs button');
  for (let index = 0; index < await tabs.count(); index += 1) {
    await tabs.nth(index).click();
    await sleep(100);
  }
  const firstClosedDay = session.frame.locator('button.accordionHead[aria-expanded="false"]').first();
  if (await firstClosedDay.count()) {
    await firstClosedDay.click();
    await firstClosedDay.click();
  }
  const ask = session.frame.locator('button[title="Ask Cadensy"]:visible').first();
  await ask.waitFor({ state: 'visible', timeout: 20_000 });
  await ask.evaluate(element => element.closest('.activityBlock')?.scrollIntoView({ block: 'center' }));
  await ask.click();
  await session.frame.locator('.assistantDrawer').waitFor({ state: 'visible', timeout: 20_000 });
  await session.frame.locator('.assistantDrawer > header > button').click();
  for (let index = 0; index < 2; index += 1) {
    await session.frame.getByRole('link', { name: 'Chat', exact: true }).click();
    await session.frame.getByRole('link', { name: 'Plan', exact: true }).click();
  }
  await reloadWorkspace(session);
  await sleep(200);
  assert.deepEqual(session.pageErrors, [], 'Plan map lifecycle must not emit browser page errors, including Leaflet _leaflet_pos');
}

async function openPlanCanvas(session) {
  if (await session.frame.getByRole('link', { name: 'Plan', exact: true }).count()) {
    await session.frame.getByRole('link', { name: 'Plan', exact: true }).click();
  } else {
    await session.frame.getByText('Review current plan', { exact: false }).first().click();
  }
  const canvas = session.frame.locator('.itineraryCanvas');
  try {
    await canvas.waitFor({ state: 'visible', timeout: 20_000 });
  } catch (error) {
    throw new Error(`Plan canvas unavailable. Page errors: ${JSON.stringify(session.pageErrors)}. ${error.message}`)
  }
  const firstClosedDay = session.frame.locator('button.accordionHead[aria-expanded="false"]').first();
  if (await firstClosedDay.count()) await firstClosedDay.click();
  await session.frame.locator('.dayCanvasViewport').first().waitFor({ state: 'visible', timeout: 20_000 });
  return canvas;
}

async function openSpecificTripPlan(session, tripId) {
  await session.frame.getByRole('link', { name: /my trips/i }).first().click()
  const title = session.frame.getByText('CW-07 Finalization Browser Acceptance', { exact: true }).first()
  await title.waitFor({ state: 'visible', timeout: 15_000 })
  await title.click()
  await session.frame.getByRole('link', { name: 'Plan', exact: true }).waitFor({ state: 'visible', timeout: 15_000 })
  await session.frame.getByRole('link', { name: 'Plan', exact: true }).click()
  await session.frame.locator('.itineraryCanvas').waitFor({ state: 'visible', timeout: 20_000 })
  await session.frame.locator('.finalPlanPanel').waitFor({ state: 'visible', timeout: 20_000 })
  const firstClosedDay = session.frame.locator('button.accordionHead[aria-expanded="false"]').first()
  if (await firstClosedDay.count()) await firstClosedDay.click()
  await session.frame.locator('body').evaluate(async (_body, expectedTripId) => {
    const deadline = Date.now() + 8_000
    while (Date.now() < deadline) {
      if (window.__cw06RealtimeEvidence?.events.some(entry => entry.event === 'ready' && entry.data?.trip_id === expectedTripId)) return
      await new Promise(resolve => setTimeout(resolve, 25))
    }
    throw new Error(`CW-07 browser context did not establish SSE for ${expectedTripId}; observed=${JSON.stringify(window.__cw06RealtimeEvidence)}`)
  }, tripId)
}

async function exerciseCw07FinalizationAcceptance(browser) {
  const scenario = fixture.finalization
  assert.ok(scenario?.trip_id && scenario?.plan_id, 'the local fixture must include a CW-07 two-member Plan')
  const owner = await login(browser, fixture.owner_a)
  const member = await login(browser, fixture.member)
  await openSpecificTripPlan(owner, scenario.trip_id)
  await openSpecificTripPlan(member, scenario.trip_id)
  let memberMainFrameNavigations = 0
  member.page.on('framenavigated', frame => {
    if (frame === member.page.mainFrame()) memberMainFrameNavigations += 1
  })
  const mainFrameNavigationBaseline = memberMainFrameNavigations

  const tripId = scenario.trip_id
  const planId = scenario.plan_id
  const cardPath = `/api/plans/${planId}/card-operations`
  const workspacePath = `/api/plans/${planId}/workspace`
  const finalPath = `/api/trips/${tripId}/final-plan`
  const initial = await browserApi(owner, workspacePath, { tripId })
  assert.equal(initial.response.status, 200)
  const timeCard = initial.body.time_cards.find(row => row.id === scenario.time_card_ids[1])
  assert.ok(timeCard)

  // A real Account in one authenticated browser context writes through the
  // semantic Card Operations API; record whether the other member's no-reload
  // render was attributable to scoped SSE or to the existing polling fallback.
  const observedAt = Date.now()
  const update = await browserApi(owner, cardPath, {
    tripId,
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Idempotency-Key': `cw07-time-${Date.now()}` },
    body: JSON.stringify({ operations: [{
      action: 'update_time_card',
      card_id: timeCard.id,
      expected_version: timeCard.card_version,
      patch: { time_value: 11.25 },
    }] }),
  })
  assert.equal(update.response.status, 200)
  const observed = await waitForWorkspaceSseRead(member, observedAt, 6_000)
  const observedScopes = await member.frame.locator('body').evaluate((_body, sinceAt) =>
    window.__cw06RealtimeEvidence.events
      .filter(entry => entry.at >= sinceAt && entry.event === 'invalidate')
      .flatMap(entry => entry.data?.scopes || []), observedAt)
  const memberTimeCard = member.frame.locator(`[data-cw-card-id="${timeCard.id}"]`)
  await memberTimeCard.waitFor({ state: 'visible' })
  const renderedTime = await member.frame.locator('body').evaluate(async (_body, cardId) => {
    const deadline = Date.now() + 12_000
    while (Date.now() < deadline) {
      if (document.querySelector(`[data-cw-card-id="${CSS.escape(cardId)}"]`)?.getAttribute('data-cw-time-value') === '11.25') return true
      await new Promise(resolve => setTimeout(resolve, 25))
    }
    return false
  }, timeCard.id)
  assert.equal(renderedTime, true, 'the second member must render the persisted TimeCard value without page reload')

  const approve = async session => {
    const button = session.frame.getByRole('button', { name: 'Approve', exact: true })
    await button.waitFor({ state: 'visible' })
    const responsePromise = session.page.waitForResponse(response =>
      response.request().method() === 'POST' && response.url().includes(`/api/trips/${tripId}/final-plan/approve`),
    )
    await button.click()
    const response = await responsePromise
    const result = await response.json()
    assert.equal(response.status(), 200, `the authenticated member approval must commit successfully: ${JSON.stringify(result)}`)
    return result
  }
  const firstApprovalAt = Date.now()
  const firstApproval = await approve(owner)
  const memberApprovalEvent = await waitForRealtimeScope(member, firstApprovalAt, 'approvals', 1_000)
  if (!memberApprovalEvent) {
    const serverState = await browserApi(member, finalPath, { tripId })
    console.log(JSON.stringify({ cw07ApprovalDiagnostics: { firstApproval, serverState: serverState.body } }))
  }
  await member.frame.getByText('1 of 2 approved', { exact: true }).waitFor({ timeout: 20_000 })
  const finalApprovalAt = Date.now()
  await approve(member)
  const ownerApprovalEvent = await waitForRealtimeScope(owner, finalApprovalAt, 'approvals', 1_000)
  await owner.frame.getByText('All current participants approved this itinerary version.', { exact: true }).waitFor({ timeout: 20_000 })
  await owner.frame.getByText('Validation blocked', { exact: true }).waitFor({ timeout: 20_000 })
  const overlapIssue = owner.frame.locator('[aria-label="Final itinerary validation"] li')
    .filter({ hasText: 'These activities overlap.' })
  await overlapIssue.waitFor()
  assert.ok((await overlapIssue.textContent()).includes(scenario.day_date), 'the validation issue must include its affected day')
  await overlapIssue.getByRole('button', { name: 'Show affected cards' }).click()
  await owner.frame.locator(`.canvasActivity[data-cw-card-id="${scenario.activity_card_ids[0]}"].isHighlighted`).waitFor()
  const blockedExport = await browserApi(owner, `${finalPath}/export`, { tripId })
  assert.equal(blockedExport.response.status, 409, 'overlapping activities must be blocked by the server export gate')
  assert.equal(blockedExport.body.detail, 'final_validation_blocked')

  // Repair only the TimeCard through the same semantic operation. The edit
  // invalidates both approvals; both real members must approve the new version.
  const overlapWorkspace = await browserApi(member, workspacePath, { tripId })
  const repairCard = overlapWorkspace.body.time_cards.find(row => row.id === timeCard.id)
  const repaired = await browserApi(member, cardPath, {
    tripId,
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Idempotency-Key': `cw07-repair-${Date.now()}` },
    body: JSON.stringify({ operations: [{
      action: 'update_time_card',
      card_id: repairCard.id,
      expected_version: repairCard.card_version,
      patch: { time_value: 12.25 },
    }] }),
  })
  assert.equal(repaired.response.status, 200)
  await owner.frame.getByText(/members need re-approval after itinerary updates/).waitFor({ timeout: 8_000 })
  await approve(owner)
  await approve(member)
  await owner.frame.getByText('Validation passed', { exact: true }).waitFor({ timeout: 8_000 })

  const exportResponse = await browserApi(member, `${finalPath}/export`, { tripId })
  assert.equal(exportResponse.response.status, 200)
  assert.match(exportResponse.body.html, /CW-07 Finalization Browser Acceptance/)
  assert.match(exportResponse.body.html, /CW07 First Museum/)
  assert.match(exportResponse.body.html, /CW07 Second Museum/)
  const downloadStarted = owner.page.waitForEvent('download')
  await owner.frame.getByRole('button', { name: 'Download itinerary', exact: true }).click()
  const download = await downloadStarted
  assert.match(download.suggestedFilename(), /^itinerary-.*-r\d+\.html$/)

  const beforeStaleEdit = await browserApi(owner, workspacePath, { tripId })
  const staleCard = beforeStaleEdit.body.time_cards.find(row => row.id === timeCard.id)
  const staleEdit = await browserApi(owner, cardPath, {
    tripId,
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Idempotency-Key': `cw07-stale-${Date.now()}` },
    body: JSON.stringify({ operations: [{
      action: 'update_time_card',
      card_id: staleCard.id,
      expected_version: staleCard.card_version,
      patch: { time_value: 12.5 },
    }] }),
  })
  assert.equal(staleEdit.response.status, 200)
  await owner.frame.getByText(/members need re-approval after itinerary updates/).waitFor({ timeout: 8_000 })
  const staleExport = await browserApi(member, `${finalPath}/export`, { tripId })
  assert.equal(staleExport.response.status, 409)
  assert.equal(staleExport.body.detail, 'final_approval_pending')
  assert.equal(memberMainFrameNavigations, mainFrameNavigationBaseline, 'the second member must not need a top-level page reload')
  assert.deepEqual(owner.pageErrors, [])
  assert.deepEqual(member.pageErrors, [])
  report('CW07-TWO-MEMBER-FINALIZATION', 'PASS', JSON.stringify({
    accounts: 2,
    timeCardSync: observed ? 'workspace SSE followed by authoritative Workspace refetch' : 'polling fallback; no attributable workspace SSE in this trace',
    observedScopes,
    approvalSseAttributed: Boolean(memberApprovalEvent && ownerApprovalEvent),
    approvalObservedScopes: [memberApprovalEvent?.data?.scopes || [], ownerApprovalEvent?.data?.scopes || []],
    authoritativeWorkspaceRead: Boolean(observed),
    browserReloaded: memberMainFrameNavigations !== mainFrameNavigationBaseline,
    overlappingExportBlocked: true,
    editInvalidatedApproval: true,
    reapprovalValidationExport: true,
    staleExportBlocked: true,
    filename: download.suggestedFilename(),
  }))
  await owner.context.close()
  await member.context.close()
}


async function exerciseCwOwnerUx(browser) {
  const session = await login(browser, fixture.organizer)
  const dir = process.env.CADENSY_CW_OWNER_ARTIFACTS
  if (dir) mkdirSync(dir, { recursive: true })
  const moves = []
  try {
    await openPlanCanvas(session)
    const plan = await fetchCurrentPlan(session)
    const read = async () => {
      const result = await browserApi(session, '/api/plans/' + plan.planId + '/workspace')
      assert.equal(result.response.status, 200)
      return result.body
    }
    const snapshot = body => ({
      plan_id: body.plan_id, workspace_revision: body.workspace_revision,
      time_cards: body.time_cards, activity_cards: body.activity_cards,
      projection: body.projection, issues: body.issues,
    })
    const compare = (a, b) => a < b ? -1 : a > b ? 1 : 0
    const sorted = cards => [...cards].sort((a, b) => compare(a.day_date, b.day_date)
      || compare(a.position_key, b.position_key) || compare(a.id, b.id))
    const withoutVersion = ({ card_version, content_version, ...card }) => card
    const content = ({ day_date, position_key, card_version, content_version, ...card }) => card
    for (const [name, width, height] of [['desktop', 1440, 900], ['mobile', 390, 844]]) {
      await session.page.setViewportSize({ width, height })
      await session.frame.locator('.canvasActivity').first().evaluate(node => node.scrollIntoView({ block: 'center' }))
      const layout = await session.frame.locator('.canvasActivity').first().evaluate(node => {
        const title = node.querySelector('.canvasTitleLine h3').getBoundingClientRect()
        const category = node.querySelector('.canvasTitleLine span').getBoundingClientRect()
        const place = node.querySelector('.canvasPlace')?.getBoundingClientRect()
        const handle = node.querySelector('[data-cw-draggable]').getBoundingClientRect()
        const time = document.querySelector('.timeBlock')
        const rect = time.getBoundingClientRect()
        return {
          titleRight: title.right, categoryLeft: category.left, titleTop: title.top, categoryTop: category.top,
          placeTop: place?.top, categoryBottom: category.bottom,
          overlap: category.left < handle.right && category.right > handle.left && category.top < handle.bottom && category.bottom > handle.top,
          timeWidth: rect.width, timeHeight: rect.height, timeText: time.innerText,
          timeHandleHeight: time.querySelector('.timeDragHandle')?.getBoundingClientRect().height,
          timeEditHeight: time.querySelector('.timeEditButton')?.getBoundingClientRect().height,
          overflow: document.documentElement.scrollWidth > window.innerWidth + 1,
        }
      })
      assert.equal(layout.overlap, false)
      assert.equal(layout.overflow, false)
      if (name === 'desktop') {
        assert.ok(layout.categoryLeft - layout.titleRight >= 8 && layout.categoryLeft - layout.titleRight <= 12, JSON.stringify(layout))
        assert.ok(Math.abs(layout.titleTop - layout.categoryTop) <= 4, JSON.stringify(layout))
        assert.ok(layout.timeWidth >= 80 && layout.timeWidth <= 96 && layout.timeHeight >= 40 && layout.timeHeight <= 44, JSON.stringify(layout))
      }
      if (name === 'mobile') {
        assert.ok(layout.timeHeight <= 48 && layout.timeHandleHeight >= 44 && layout.timeEditHeight >= 44, JSON.stringify(layout))
      }
      assert.ok(!layout.timeText.includes('Ends'), 'TimeCard has no duration-derived end')
      if (layout.placeTop != null) assert.ok(layout.placeTop >= layout.categoryBottom - 2)
      if (dir) await session.page.screenshot({ path: path.join(dir, 'owner-plan-' + name + '.png') })
      report('CW-OWNER-LAYOUT-' + name, 'PASS', JSON.stringify(layout))
    }
    await session.page.setViewportSize({ width: 1440, height: 900 })
    const initial = await read()
    const dates = (await session.frame.locator('button.accordionHead').evaluateAll(nodes => nodes.map(node => node.dataset.dayDate)))
      .filter(date => date && !initial.projection.some(row => row.day_date === date && row.legacy_item?.protection?.protected))
      .sort((a, b) => [...initial.time_cards, ...initial.activity_cards].filter(card => card.day_date === a).length
        - [...initial.time_cards, ...initial.activity_cards].filter(card => card.day_date === b).length)
    assert.ok(dates.length >= 2, 'fixture needs two unprotected days: ' + JSON.stringify(dates))
    const [day, destination] = dates
    const post = async operations => {
      const result = await api(session.token, '/api/plans/' + plan.planId + '/card-operations', {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': 'owner-ux-' + Date.now() + '-' + Math.random() },
        body: JSON.stringify({ operations }),
      })
      assert.equal(result.response.status, 200, JSON.stringify(result.body))
      return result.body.results
    }
    const created = await post([
      { action: 'create_activity_card', day_date: day, title: 'Known duration fixture', place: 'Chicago' },
      { action: 'create_activity_card', day_date: day, title: 'Unknown duration fixture', place: 'Chicago' },
      { action: 'create_time_card', day_date: day, time_value: 9 },
      { action: 'create_time_card', day_date: day, time_value: 11 },
    ])
    const [known, unknown, firstTime, secondTime] = created.map(result => result.card_id)
    await post([{ action: 'replace_activity_card', card_id: known, expected_version: created[0].card_version, patch: { duration_min: 45 } }])
    const openDay = async date => {
      const head = session.frame.locator('button.accordionHead[data-day-date="' + date + '"]')
      if (await head.getAttribute('aria-expanded') !== 'true') await head.click()
    }
    await openDay(day)
    await openDay(destination)
    const drag = async ({ type, id, date, anchor = null, label }) => {
      const before = await read()
      const field = type === 'time' ? 'time_cards' : 'activity_cards'
      const opposite = type === 'time' ? 'activity_cards' : 'time_cards'
      const sourceCard = before[field].find(card => card.id === id)
      assert.ok(sourceCard)
      const handle = session.frame.locator('[data-cw-card-id="' + id + '"] [data-cw-draggable]')
      const laneElement = session.frame.locator('.' + (type === 'time' ? 'time' : 'activity') + 'CardLane[data-cw-day="' + date + '"]')
      const laneCards = laneElement.locator('[data-cw-card-id]')
      const target = anchor ? session.frame.locator('[data-cw-card-id="' + anchor + '"]')
        : await laneCards.count() ? laneCards.last() : laneElement.locator('.canvasEmptyDay')
      await handle.scrollIntoViewIfNeeded()
      await handle.hover()
      const start = await handle.boundingBox()
      assert.ok(start)
      await session.page.mouse.down()
      await session.page.mouse.move(start.x + start.width / 2 + 12, start.y + start.height / 2 + 12, { steps: 4 })
      await session.frame.locator('.itineraryCanvas.isDragging').waitFor()
      await target.evaluate(node => node.scrollIntoView({ block: 'center' }))
      let box = await target.boundingBox()
      for (let attempt = 0; attempt < 15; attempt++) {
        if (!anchor) box = await target.boundingBox()
        assert.ok(box)
        await session.page.mouse.move(box.x + box.width / 2 + (attempt % 2),
          anchor ? box.y + 4 : box.y + box.height - Math.min(20, box.height / 4), { steps: attempt ? 1 : 10 })
        await sleep(120)
        if (!anchor && await laneElement.locator('[data-cw-drop-placeholder]').isVisible()) break
      }
      if (!anchor) assert.ok(await laneElement.locator('[data-cw-drop-placeholder]').isVisible(),
        'cross-day preview must appear: ' + JSON.stringify({ box, date, type,
          status: await session.frame.locator('.canvasStatus').innerText(),
          dragging: await session.frame.locator('.itineraryCanvas.isDragging').count(),
          target: await target.evaluate(node => { const r = node.getBoundingClientRect(); return {
            x: r.x, y: r.y, width: r.width, height: r.height, scroll: window.scrollY,
            atPoint: document.elementFromPoint(r.x + r.width / 2, r.bottom - 20)?.closest('[data-cw-card-id]')?.dataset.cwCardId,
            id: node.dataset.cwCardId,
          } }) }))
      const responsePromise = session.page.waitForResponse(response => response.request().method() === 'POST'
        && response.url().includes('/card-operations'), { timeout: 12000 })
      await session.page.mouse.up()
      const response = await responsePromise
      assert.equal(response.status(), 200, 'semantic move accepted')
      const operations = JSON.parse(response.request().postData() || '{}').operations
      assert.equal(operations.length, 1)
      const operation = operations[0]
      assert.deepEqual(operation, {
        action: 'move_' + type + '_card', card_id: id, expected_version: sourceCard.card_version,
        day_date: date, before_card_id: anchor,
      })
      const after = await read()
      assert.deepEqual(sorted(after[opposite]).map(withoutVersion), sorted(before[opposite]).map(withoutVersion),
        'opposite lane IDs, rank, dates and content must remain unchanged')
      if (type === 'activity') assert.deepEqual(sorted(after.time_cards), sorted(before.time_cards), 'TimeCards remain byte-equivalent')
      const moved = after[field].find(card => card.id === id)
      assert.equal(moved.day_date, date)
      assert.deepEqual(content(moved), content(sourceCard), 'moving preserves card content and time value')
      const lane = sorted(after[field].filter(card => card.day_date === date)).map(card => card.id)
      if (anchor) assert.equal(lane.indexOf(id) + 1, lane.indexOf(anchor), 'saved immediately before anchor')
      else assert.equal(lane.at(-1), id, 'saved at end of destination lane')
      moves.push({ label, operation, before: snapshot(before), after: snapshot(after),
        oppositeLaneUnchanged: true, activityVersionsMayReflectScheduleInvalidation: true })
      report('CW-OWNER-' + label, 'PASS', JSON.stringify({ action: operation.action, cardId: id, date, anchor, oppositeLaneUnchanged: true }))
      await sleep(500)
    }
    await drag({ type: 'activity', id: unknown, date: day, anchor: known, label: 'ACTIVITY-UNKNOWN-REORDER' })
    await drag({ type: 'activity', id: known, date: destination, label: 'ACTIVITY-KNOWN-CROSS-DAY' })
    await drag({ type: 'activity', id: unknown, date: destination, anchor: known, label: 'ACTIVITY-UNKNOWN-CROSS-DAY' })
    await drag({ type: 'time', id: secondTime, date: day, anchor: firstTime, label: 'TIME-REORDER' })
    await drag({ type: 'time', id: secondTime, date: destination, label: 'TIME-CROSS-DAY' })
    await session.frame.getByRole('link', { name: 'Invite', exact: true }).click()
    await session.frame.locator('.inviteManager').waitFor()
    assert.ok(await session.frame.getByRole('button', { name: 'Copy for WeChat' }).isVisible())
    await session.frame.getByRole('button', { name: 'Generate new link' }).waitFor({ timeout: 15000 })
    const inviteText = await session.frame.locator('.inviteManager').innerText()
    assert.doesNotMatch(inviteText, /[\u4e00-\u9fff]/, 'invite interface is English for the fixture')
    await session.frame.locator('body').evaluate(() => {
      Object.defineProperty(navigator, 'clipboard', { configurable: true, value: {
        writeText: async value => { window.__ownerCopiedText = value },
      } })
    })
    const wechat = session.frame.getByRole('button', { name: 'Copy for WeChat' })
    if (await wechat.isDisabled()) {
      session.page.once('dialog', dialog => dialog.accept())
      await session.frame.getByRole('button', { name: 'Generate new link' }).click()
      await wechat.waitFor({ state: 'visible' })
    }
    await session.frame.getByRole('button', { name: 'Copy for WeChat' }).waitFor()
    await wechat.click()
    const clipboard = await session.frame.locator('body').evaluate(() => window.__ownerCopiedText || '')
    assert.match(clipboard, /一起来规划/)
    assert.match(clipboard, /打开链接加入/)
    await session.frame.getByText('Copied', { exact: true }).first().waitFor()
    if (dir) await session.page.screenshot({ path: path.join(dir, 'owner-invite.png'), mask: [session.frame.locator('.inviteLinkField')], maskColor: '#e8f0f3' })
    report('CW-OWNER-INVITE', 'PASS', 'English labels and Chinese WeChat clipboard template verified; link masked in screenshot')
    if (dir) writeFileSync(path.join(dir, 'owner-card-operations.json'), JSON.stringify({ moves }, null, 2) + '\n')
    assert.deepEqual(session.pageErrors, [])
  } finally { await session.context.close() }
}

async function exerciseCwFrontendUx(browser) {
  const session = await login(browser, fixture.organizer)
  try {
    await openPlanCanvas(session)
    const plan = await fetchCurrentPlan(session)
    const workspace = await browserApi(session, '/api/plans/' + plan.planId + '/workspace')
    assert.equal(workspace.response.status, 200)
    const baseline = process.env.CADENSY_CW_UX_ONLY === 'baseline'
    const dir = process.env.CADENSY_CW_UX_ARTIFACTS || artifactDir
    if (dir) mkdirSync(dir, { recursive: true })
    for (const [name, width, height] of [['desktop', 1440, 900], ['tablet', 1024, 850], ['mobile', 390, 844]]) {
      await session.page.setViewportSize({ width, height })
      await session.frame.locator('.canvasActivity').first().evaluate(node => node.scrollIntoView({ block: 'center' }))
      await sleep(250)
      const layout = await session.frame.locator('.dayCanvasViewport').first().evaluate(node => {
        const activity = node.querySelector('.canvasActivity')
        const time = node.querySelector('.timeBlock')
        const rect = el => el && ({ x: el.getBoundingClientRect().x, y: el.getBoundingClientRect().y,
          width: el.getBoundingClientRect().width, height: el.getBoundingClientRect().height })
        return { activity: rect(activity), time: rect(time), viewport: rect(node),
          overflow: document.documentElement.scrollWidth > window.innerWidth + 1,
          dayScroll: getComputedStyle(node).overflowY, timeRadius: time && getComputedStyle(time).borderRadius }
      })
      report('CW-UX-LAYOUT-' + name, 'OBSERVED', JSON.stringify(layout))
      if (!baseline) {
        assert.equal(layout.overflow, false, 'no horizontal document overflow')
        assert.notEqual(layout.dayScroll, 'auto', 'day has no independent scrolling')
        assert.ok(name === 'mobile' ? layout.activity.width >= layout.time.width - 1 : layout.activity.width > layout.time.width, 'activity has usable width')
        assert.notEqual(layout.timeRadius, '50%')
      }
      if (dir) await session.page.screenshot({ path: path.join(dir, (baseline ? 'before' : 'after') + '-' + name + '.png') })
    }
    if (baseline) return
    await session.page.setViewportSize({ width: 1440, height: 900 })
    const distanceCards = session.frame.locator('.canvasActivity:has(.canvasDistance)')
    const coordinateRows = workspace.body.projection.filter(row => Array.isArray(row.legacy_item?.coords)
      && row.legacy_item.coords.length >= 2)
    const coordinateDays = Map.groupBy(coordinateRows, row => row.day_date)
    if ([...coordinateDays.values()].some(rows => rows.length >= 2)) {
      assert.ok(await distanceCards.count() > 0, 'existing coordinates show straight-line distance')
      assert.match(await distanceCards.first().locator('.canvasDistance').innerText(), /mi apart, straight line/)
    }
    const firstActivity = session.frame.locator('.canvasActivity').first()
    const firstTime = session.frame.locator('.independentTimeCard').first()
    await firstActivity.getByText('Schedule details', { exact: true }).click()
    await firstActivity.locator('button[aria-expanded]').first().click()
    const timeBounds = await firstTime.boundingBox()
    const activityBounds = await firstActivity.boundingBox()
    assert.ok(Math.abs(timeBounds.y - activityBounds.y) <= 2, 'expanded cards retain row alignment')
    await firstActivity.locator('button[aria-expanded]').first().click()
    await firstActivity.getByText('Schedule details', { exact: true }).click()
    const cards = workspace.body.activity_cards.filter(card => card.settledness !== 'booked')
    const groups = Map.groupBy(cards, card => card.day_date)
    const group = [...groups].find(([, lane]) => lane.length >= 2)
    assert.ok(group, 'fixture needs two editable activities')
    const ordered = group[1].sort((a, b) => a.position_key < b.position_key ? -1 : 1)
    const source = ordered[1], anchor = ordered[0]
    const head = session.frame.locator('button.accordionHead[data-day-date="' + source.day_date + '"]')
    if (await head.getAttribute('aria-expanded') !== 'true') await head.click()
    const handle = session.frame.locator('[data-cw-card-id="' + source.id + '"] [data-cw-draggable]')
    const target = session.frame.locator('[data-cw-card-id="' + anchor.id + '"]')
    await handle.scrollIntoViewIfNeeded()
    await target.evaluate(node => node.scrollIntoView({ block: 'center' }))
    await handle.hover()
    const start = await handle.boundingBox(), end = await target.boundingBox()
    assert.ok(start && end)
    const writes = () => session.requests.filter(r => r.method === 'POST' && r.url.includes('/card-operations')).length
    const count = writes()
    await session.page.mouse.down()
    await session.page.mouse.move(start.x + start.width / 2, start.y + start.height / 2 + 12, { steps: 3 })
    await sleep(250)
    await session.page.mouse.move(start.x + start.width / 2 + 3, start.y + start.height / 2 + 15)
    await sleep(400)
    const order = () => session.frame.locator('[data-cw-card-type="activity"]').evaluateAll(nodes => nodes.slice().sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top).map(n => n.dataset.cwCardId))
    const held = await order()
    if (dir) await session.page.screenshot({ path: path.join(dir, 'drag-held.png') })
    await sleep(450)
    assert.deepEqual(await order(), held, 'stationary pointer must not reorder repeatedly')
    const boundary = end.y + end.height / 2
    // Native dragover events may be coalesced. Nudge within the target region
    // until the preview has actually crossed the boundary.
    let crossed = held
    for (let attempt = 0; attempt < 12; attempt++) {
      await session.page.mouse.move(end.x + end.width / 2, boundary - 20 + (attempt % 2), { steps: attempt ? 1 : 10 })
      await sleep(120)
      crossed = await order()
      if (crossed.indexOf(source.id) < crossed.indexOf(anchor.id)) break
    }
    assert.ok(crossed.indexOf(source.id) < crossed.indexOf(anchor.id), 'preview crosses the anchor')
    if (dir) await session.page.screenshot({ path: path.join(dir, 'drag-boundary.png') })
    for (const offset of [-3, 3, -2, 2, 0]) {
      await session.page.mouse.move(end.x + end.width / 2, boundary - 20 + offset)
      await sleep(150)
      assert.deepEqual(await order(), crossed, 'small boundary movements must remain stable')
    }
    assert.equal(writes(), count, 'preview must not write')
    if (dir) await session.page.screenshot({ path: path.join(dir, 'drag-preview.png') })
    await session.page.mouse.up()
    await sleep(1200)
    const after = await browserApi(session, '/api/plans/' + plan.planId + '/workspace')
    const saved = after.body.activity_cards.filter(c => c.day_date === source.day_date)
      .sort((a, b) => a.position_key < b.position_key ? -1 : 1).map(c => c.id)
    assert.equal(writes() - count, 1, 'one semantic write on drop')
    assert.ok(saved.indexOf(source.id) < saved.indexOf(anchor.id), 'authoritative order matches intended anchor')
    report('CW-UX-DRAG', 'PASS', JSON.stringify({ source: source.id, before: anchor.id, day: source.day_date,
      writes: writes() - count, saved, stationaryStable: true, boundaryStable: true }))
    const beforeKeyboard = writes()
    await handle.focus()
    await handle.press('ArrowDown')
    await sleep(1000)
    assert.equal(writes() - beforeKeyboard, 1, 'keyboard movement sends one operation')
    report('CW-UX-KEYBOARD', 'PASS', JSON.stringify({ source: source.id, writes: writes() - beforeKeyboard }))

    const begin = async (card, type) => {
      const h = session.frame.locator('[data-cw-card-id="' + card.id + '"] [data-cw-draggable]')
      await h.scrollIntoViewIfNeeded()
      await h.hover()
      const box = await h.boundingBox()
      assert.ok(box)
      await session.page.mouse.down()
      await session.page.mouse.move(box.x + box.width / 2 + 12, box.y + box.height / 2 + 12, { steps: 4 })
      await sleep(200)
      return h
    }
    const invalidDrop = async (destination, label, previewDestination = null, card = source, type = 'activity') => {
      await destination.scrollIntoViewIfNeeded()
      await begin(card, type)
      await session.frame.locator('.itineraryCanvas.isDragging').waitFor()
      if (previewDestination) {
        await previewDestination.evaluate(node => node.scrollIntoView({ block: 'center' }))
        const previewBox = await previewDestination.boundingBox()
        const placeholder = session.frame.locator('[data-cw-drop-placeholder="activity"]')
        // Native dragover events can be coalesced after scrolling.
        for (let attempt = 0; attempt < 12 && !await placeholder.isVisible(); attempt++) {
          await session.page.mouse.move(previewBox.x + previewBox.width / 2 + (attempt % 2),
            previewBox.y + previewBox.height / 2, { steps: attempt ? 1 : 12 })
          await sleep(120)
        }
        await placeholder.waitFor({ timeout: 3000 })
      }
      await destination.evaluate(node => node.scrollIntoView({ block: 'center' }))
      const box = await destination.boundingBox()
      assert.ok(box)
      const before = writes()
      await session.page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, { steps: 10 })
      await sleep(200)
      await session.page.mouse.up()
      await sleep(350)
      assert.equal(writes(), before, label + ' must send no semantic operation')
      report('CW-UX-INVALID-' + label, 'PASS', JSON.stringify({ source: card.id, writes: 0 }))
    }
    const oppositeTime = session.frame.locator('.timeCardLane[data-cw-day="' + source.day_date + '"] [data-cw-card-id]').first()
    await invalidDrop(oppositeTime, 'OPPOSITE-LANE')
    const oppositeTimeId = await oppositeTime.getAttribute('data-cw-card-id')
    const reverseTime = workspace.body.time_cards.find(card => card.id === oppositeTimeId)
    assert.ok(reverseTime)
    await invalidDrop(target, 'OPPOSITE-ACTIVITY', null, reverseTime, 'time')
    const collapsedDate = (await session.frame.locator('button.accordionHead').evaluateAll(nodes => nodes.map(n => n.dataset.dayDate)))
      .find(date => date && date !== source.day_date)
    const collapsedHead = session.frame.locator('button.accordionHead[data-day-date="' + collapsedDate + '"]')
    if (await collapsedHead.getAttribute('aria-expanded') === 'true') await collapsedHead.click()
    await invalidDrop(collapsedHead, 'COLLAPSED-HEADER')
    await collapsedHead.click()
    const previewActivity = session.frame.locator('.activityCardLane[data-cw-day="' + collapsedDate + '"] [data-cw-card-id]').last()
    const previewTime = session.frame.locator('.timeCardLane[data-cw-day="' + collapsedDate + '"] [data-cw-card-id]').first()
    await previewActivity.waitFor()
    await previewTime.waitFor()
    await invalidDrop(previewTime, 'CROSS-PREVIEW-OPPOSITE', previewActivity)

    const cancelCount = writes()
    await begin(source, 'activity')
    await session.page.keyboard.press('Escape')
    await session.page.mouse.up()
    await sleep(300)
    assert.equal(writes(), cancelCount, 'Escape sends no operation')
    const timeGroups = Map.groupBy(workspace.body.time_cards, card => card.day_date)
    const timeGroup = [...timeGroups].find(([, lane]) => lane.length >= 2)
    assert.ok(timeGroup)
    const timeLane = timeGroup[1].sort((a, b) => a.position_key < b.position_key ? -1 : 1)
    const timeSource = timeLane[1], timeAnchor = timeLane[0]
    const timeHead = session.frame.locator('button.accordionHead[data-day-date="' + timeSource.day_date + '"]')
    if (await timeHead.getAttribute('aria-expanded') !== 'true') await timeHead.click()
    const timeTarget = session.frame.locator('[data-cw-card-id="' + timeAnchor.id + '"]')
    await timeTarget.scrollIntoViewIfNeeded()
    const timeBox = await timeTarget.boundingBox()
    const timeBefore = writes()
    await begin(timeSource, 'time')
    await session.page.mouse.move(timeBox.x + timeBox.width / 2, timeBox.y + 5, { steps: 12 })
    await sleep(300)
    await session.page.mouse.up()
    await sleep(1000)
    const timeSaved = await browserApi(session, '/api/plans/' + plan.planId + '/workspace')
    const timeOrder = timeSaved.body.time_cards.filter(c => c.day_date === timeSource.day_date)
      .sort((a, b) => a.position_key < b.position_key ? -1 : 1).map(c => c.id)
    assert.equal(writes() - timeBefore, 1, 'time move sends one operation')
    assert.ok(timeOrder.indexOf(timeSource.id) < timeOrder.indexOf(timeAnchor.id))
    report('CW-UX-TIME', 'PASS', JSON.stringify({ source: timeSource.id, before: timeAnchor.id, writes: 1, saved: timeOrder }))

    const otherDay = (await session.frame.locator('button.accordionHead').evaluateAll(nodes => nodes.map(n => n.dataset.dayDate)))
      .find(date => date && date !== source.day_date)
    assert.ok(otherDay)
    const otherHead = session.frame.locator('button.accordionHead[data-day-date="' + otherDay + '"]')
    if (await otherHead.getAttribute('aria-expanded') !== 'true') await otherHead.click()
    const created = await api(session.token, '/api/plans/' + plan.planId + '/card-operations', {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': 'cw-ux-create-' + Date.now() },
      body: JSON.stringify({ operations: [{ action: 'create_activity_card', day_date: source.day_date,
        title: 'Cross-day test stop', place: 'Chicago' }] }),
    })
    assert.equal(created.response.status, 200)
    const crossSource = { id: created.body.results[0].card_id }
    await session.frame.locator('[data-cw-card-id="' + crossSource.id + '"]').waitFor()
    await begin(crossSource, 'activity')
    const otherLane = session.frame.locator('.activityCardLane[data-cw-day="' + otherDay + '"]')
    const otherCards = otherLane.locator('[data-cw-card-id]')
    const otherDestination = await otherCards.count() ? otherCards.last() : otherLane.locator('.canvasEmptyDay')
    await otherDestination.evaluate(node => node.scrollIntoView({ block: 'center' }))
    const otherBox = await otherDestination.boundingBox()
    const crossBefore = writes()
    await session.page.mouse.move(otherBox.x + otherBox.width / 2, otherBox.y + otherBox.height - 3, { steps: 15 })
    await sleep(350)
    const crossResponsePromise = session.page.waitForResponse(r => r.url().includes('/card-operations') && r.request().method() === 'POST')
    await session.page.mouse.up()
    const crossResponse = await crossResponsePromise
    assert.equal(crossResponse.status(), 200)
    await sleep(500)
    const crossSaved = await browserApi(session, '/api/plans/' + plan.planId + '/workspace')
    const moved = crossSaved.body.activity_cards.find(c => c.id === crossSource.id)
    assert.equal(writes() - crossBefore, 1, 'cross-day sends one operation')
    assert.equal(moved.day_date, otherDay)
    report('CW-UX-CROSS-DAY', 'PASS', JSON.stringify({ source: crossSource.id, day: otherDay, writes: 1, savedDay: moved.day_date }))

    const newHead = session.frame.locator('button.accordionHead[data-day-date="' + otherDay + '"]')
    if (await newHead.getAttribute('aria-expanded') !== 'true') await newHead.click()
    const remoteBefore = writes()
    await begin(moved, 'activity')
    const remote = await api(session.token, '/api/plans/' + plan.planId + '/card-operations', {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': 'cw-ux-remote-' + Date.now() },
      body: JSON.stringify({ operations: [{ action: 'replace_activity_card', card_id: moved.id,
        expected_version: moved.card_version, patch: { title: 'Remote updated activity with a long descriptive title that wraps across several lines on mobile screens' } }] }),
    })
    assert.equal(remote.response.status, 200)
    await session.frame.getByRole('heading', { name: 'Remote updated activity with a long descriptive title that wraps across several lines on mobile screens', exact: true }).waitFor({ timeout: 12000 })
    const longCard = session.frame.locator('[data-cw-card-id="' + moved.id + '"]')
    const longLayout = await longCard.evaluate(node => ({ scroll: node.scrollWidth, client: node.clientWidth }))
    assert.ok(longLayout.scroll <= longLayout.client + 1, 'long activity title does not overflow')
    await session.page.mouse.up()
    await sleep(300)
    assert.equal(writes(), remoteBefore, 'remote update cancels frozen drag without a write')
    report('CW-UX-CANCEL', 'PASS', JSON.stringify({ escapeWrites: 0, remoteWritesFromBrowser: 0, source: moved.id }))
    await session.page.setViewportSize({ width: 390, height: 844 })
    await longCard.scrollIntoViewIfNeeded()
    const mobileLong = await longCard.evaluate(node => {
      const category = node.querySelector('.canvasTitleLine span').getBoundingClientRect()
      const handle = node.querySelector('[data-cw-draggable]').getBoundingClientRect()
      const overlaps = category.left < handle.right && category.right > handle.left && category.top < handle.bottom && category.bottom > handle.top
      const title = node.querySelector('h3')
      const range = document.createRange()
      range.selectNodeContents(title)
      return {
        lines: range.getClientRects().length, overlaps, scroll: node.scrollWidth, client: node.clientWidth,
        controls: [...node.querySelectorAll('.canvasActivityBody > .canvasActions button, :scope > [data-cw-draggable]')].map(button => ({
          name: button.getAttribute('aria-label') || button.textContent.trim(),
          title: button.getAttribute('title'), width: button.getBoundingClientRect().width,
          height: button.getBoundingClientRect().height,
        })),
      }
    })
    assert.ok(mobileLong.lines > 1 && mobileLong.scroll <= mobileLong.client + 1, 'long mobile title wraps')
    assert.equal(mobileLong.overlaps, false, 'category does not overlap the drag handle')
    const authoritative = await browserApi(session, '/api/plans/' + plan.planId + '/workspace')
    const approval = authoritative.body.projection.find(row => row.activity_card_id === moved.id)?.legacy_item?.approval
    const ratio = [Number(approval?.count) || 0, Number(approval?.eligible_member_count) || 0].join('/')
    assert.ok(approval && Number.isFinite(Number(approval.eligible_member_count)), 'approval eligibility is present')
    assert.equal((await longCard.locator('.canvasApproval').innerText()).trim(), ratio, 'approval uses server count and eligibility')

    assert.ok(mobileLong.controls.every(control => control.name && control.title && control.width >= 44 && control.height >= 44),
      'mobile icon controls have names, tooltips and touch targets: ' + JSON.stringify(mobileLong.controls))
    if (dir) await session.page.screenshot({ path: path.join(dir, 'review-mobile-detail.png') })
    report('CW-UX-MOBILE-DETAIL', 'PASS', JSON.stringify({ lines: mobileLong.lines, controls: mobileLong.controls.length, approval: ratio, categoryOverlapsHandle: mobileLong.overlaps, distanceIndicators: await distanceCards.count() }))
    await session.page.setViewportSize({ width: 1440, height: 900 })

    await session.page.emulateMedia({ reducedMotion: 'reduce' })
    assert.equal(await session.frame.locator('body').evaluate(() => matchMedia('(prefers-reduced-motion: reduce)').matches), true)
    const motionHandle = session.frame.locator('[data-cw-card-id="' + moved.id + '"] [data-cw-draggable]')
    await begin(moved, 'activity')
    const animations = await session.frame.locator('.itineraryCanvas').evaluate(node => node.getAnimations({ subtree: true }).length)
    assert.equal(animations, 0, 'reduced motion skips FLIP animations')
    await session.page.keyboard.press('Escape')
    await session.page.mouse.up()
    assert.equal(writes(), remoteBefore)
    report('CW-UX-REDUCED-MOTION', 'PASS', 'No FLIP animations; Escape sent no operation')

    const touch = await login(browser, fixture.organizer, { viewport: { width: 1024, height: 1800 }, hasTouch: true })
    try {
      await openPlanCanvas(touch)
      const touchWorkspace = await browserApi(touch, '/api/plans/' + plan.planId + '/workspace')
      const lanes = Map.groupBy(touchWorkspace.body.time_cards, card => card.day_date)
      const lane = [...lanes].find(([, cards]) => cards.length >= 2)
      const times = lane[1].sort((a, b) => a.position_key < b.position_key ? -1 : 1)
      const head = touch.frame.locator('button.accordionHead[data-day-date="' + lane[0] + '"]')
      if (await head.getAttribute('aria-expanded') !== 'true') await head.click()
      const handle = touch.frame.locator('[data-cw-card-id="' + times[1].id + '"] [data-cw-draggable]')
      const target = touch.frame.locator('[data-cw-card-id="' + times[0].id + '"]')
      await handle.scrollIntoViewIfNeeded()
      const touchWrites = () => touch.requests.filter(r => r.method === 'POST' && r.url.includes('/card-operations')).length
      const gesture = await beginTouchDrag(touch, handle)
      const box = await target.boundingBox()
      await gesture.cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: Math.round(box.x + 10), y: Math.round(box.y + 3), id: 1 }] })
      await gesture.cdp.send('Input.dispatchTouchEvent', { type: 'touchCancel', touchPoints: [] })
      await sleep(250)
      assert.equal(touchWrites(), 0, 'pointer cancellation sends no operation')
      await handle.scrollIntoViewIfNeeded()
      const touchTargetBox = await target.boundingBox()
      await dispatchTouchDrag(touch, handle, { x: Math.round(touchTargetBox.x + 10), y: Math.round(touchTargetBox.y + 3) })
      await sleep(900)
      const saved = await browserApi(touch, '/api/plans/' + plan.planId + '/workspace')
      const order = saved.body.time_cards.filter(c => c.day_date === lane[0]).sort((a, b) => a.position_key < b.position_key ? -1 : 1).map(c => c.id)
      assert.equal(touchWrites(), 1)
      assert.ok(order.indexOf(times[1].id) < order.indexOf(times[0].id))
      report('CW-UX-TOUCH', 'PASS', JSON.stringify({ source: times[1].id, before: times[0].id, writes: 1, saved: order, canceledWrites: 0 }))
      const scrollGesture = await beginTouchDrag(touch, handle)
      const scrollBefore = await touch.frame.locator('body').evaluate(() => window.scrollY)
      await scrollGesture.cdp.send('Input.dispatchTouchEvent', { type: 'touchMove',
        touchPoints: [{ x: scrollGesture.startX, y: 1770, id: 1 }] })
      await sleep(900)
      const scrollAfter = await touch.frame.locator('body').evaluate(() => window.scrollY)
      await scrollGesture.cdp.send('Input.dispatchTouchEvent', { type: 'touchCancel', touchPoints: [] })
      assert.ok(scrollAfter > scrollBefore, 'touch edge scroll advances the itinerary')
      assert.equal(touchWrites(), 1, 'cancel after autoscroll sends no additional operation')
      report('CW-UX-AUTOSCROLL', 'PASS', JSON.stringify({ scrollBefore, scrollAfter, canceledWrites: 0 }))

    } finally { await touch.context.close() }

    // Empty an unprotected fixture time lane, then drag into it and back.
    const latest = await browserApi(session, '/api/plans/' + plan.planId + '/workspace')
    const safeDay = [...new Set(latest.body.time_cards.map(c => c.day_date))].find(date =>
      date !== source.day_date && latest.body.projection.filter(row => row.day_date === date)
        .every(row => !row.legacy_item?.booked && !row.legacy_item?.protection?.protected))
    assert.ok(safeDay, 'fixture needs an unprotected day for the empty-lane test')
    const postOperations = async (operations, label) => {
      const result = await api(session.token, '/api/plans/' + plan.planId + '/card-operations', {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': label + '-' + Date.now() },
        body: JSON.stringify({ operations }),
      })
      assert.equal(result.response.status, 200, JSON.stringify(result.body))
      return result.body
    }
    await postOperations(latest.body.time_cards.filter(c => c.day_date === safeDay).map(c => ({
      action: 'delete_time_card', card_id: c.id, expected_version: c.card_version,
    })), 'cw-ux-empty')
    const afterTimeDeletion = await browserApi(session, '/api/plans/' + plan.planId + '/workspace')
    const safeActivities = afterTimeDeletion.body.activity_cards.filter(c => c.day_date === safeDay)
    if (safeActivities.length) await postOperations(safeActivities.map(c => ({
      action: 'delete_activity_card', card_id: c.id, expected_version: c.card_version,
    })), 'cw-ux-empty-activities')
    await session.page.setViewportSize({ width: 390, height: 844 })
    const mobileEmptyHead = session.frame.locator('button.accordionHead[data-day-date="' + safeDay + '"]')
    if (await mobileEmptyHead.getAttribute('aria-expanded') !== 'true') await mobileEmptyHead.click()
    const emptyLanes = session.frame.locator('.canvasDay[data-cw-day-section="' + safeDay + '"] .canvasEmptyDay')
    await emptyLanes.nth(1).waitFor()
    const mobileEmpty = await emptyLanes.evaluateAll(nodes =>
      nodes.map(node => { const r = node.getBoundingClientRect(); return { x: r.x, y: r.y, width: r.width, height: r.height } }))
    assert.equal(mobileEmpty.length, 2, 'both empty lanes render')
    assert.ok(Math.abs(mobileEmpty[0].x - mobileEmpty[1].x) < 2 && Math.abs(mobileEmpty[0].width - mobileEmpty[1].width) < 2
      && mobileEmpty[0].y + mobileEmpty[0].height <= mobileEmpty[1].y, 'empty lanes stack in one mobile column')
    if (dir) {
      await mobileEmptyHead.scrollIntoViewIfNeeded()
      await session.page.screenshot({ path: path.join(dir, 'review-mobile-empty.png') })
    }
    await session.page.setViewportSize({ width: 1440, height: 900 })
    report('CW-UX-MOBILE-EMPTY', 'PASS', JSON.stringify({ lanes: mobileEmpty.length, stacked: true }))
    const createdTime = await postOperations([
      { action: 'create_time_card', day_date: source.day_date, time_value: 23 },
      { action: 'create_time_card', day_date: source.day_date, time_value: 23.5 },
    ], 'cw-ux-empty-source')
    const emptySource = { id: createdTime.results[1].card_id }
    const secondSource = { id: createdTime.results[0].card_id }
    await session.frame.locator('[data-cw-card-id="' + emptySource.id + '"]').waitFor()
    const emptyHead = session.frame.locator('button.accordionHead[data-day-date="' + safeDay + '"]')
    if (await emptyHead.getAttribute('aria-expanded') !== 'true') await emptyHead.click()
    await session.frame.locator('.timeCardLane[data-cw-day="' + safeDay + '"] .canvasEmptyDay').waitFor()
    const emptyBefore = writes()
    await begin(emptySource, 'time')
    const emptyLane = session.frame.locator('.timeCardLane[data-cw-day="' + safeDay + '"]')
    const emptyDestination = emptyLane.locator('.canvasEmptyDay')
    await emptyDestination.evaluate(node => node.scrollIntoView({ block: 'center' }))
    const emptyBox = await emptyDestination.boundingBox()
    await session.page.mouse.move(emptyBox.x + emptyBox.width / 2, emptyBox.y + emptyBox.height / 2, { steps: 12 })
    const emptyResponse = session.page.waitForResponse(r => r.url().includes('/card-operations') && r.request().method() === 'POST')
    await session.page.mouse.up()
    assert.equal((await emptyResponse).status(), 200)
    let emptySaved = await browserApi(session, '/api/plans/' + plan.planId + '/workspace')
    assert.equal(emptySaved.body.time_cards.find(c => c.id === emptySource.id).day_date, safeDay)
    assert.equal(writes() - emptyBefore, 1)
    await begin(secondSource, 'time')
    const secondDestination = emptyLane.locator('[data-cw-card-id]').last()
    await secondDestination.evaluate(node => node.scrollIntoView({ block: 'center' }))
    const secondBox = await secondDestination.boundingBox()
    await session.page.mouse.move(secondBox.x + secondBox.width / 2, secondBox.y + secondBox.height / 2, { steps: 12 })
    const returnResponse = session.page.waitForResponse(r => r.url().includes('/card-operations') && r.request().method() === 'POST')
    await session.page.mouse.up()
    assert.equal((await returnResponse).status(), 200)
    emptySaved = await browserApi(session, '/api/plans/' + plan.planId + '/workspace')
    assert.equal(emptySaved.body.time_cards.find(c => c.id === secondSource.id).day_date, safeDay)
    assert.equal(writes() - emptyBefore, 2)
    report('CW-UX-EMPTY-CONSECUTIVE', 'PASS', JSON.stringify({ source: emptySource.id, destination: safeDay,
      secondSource: secondSource.id, writes: 2, savedDay: safeDay }))
    const createdActivity = await postOperations([
      { action: 'create_activity_card', day_date: source.day_date, title: 'Empty activity lane test', place: 'Chicago' },
    ], 'cw-ux-empty-activity-source')
    const activitySource = { id: createdActivity.results[0].card_id }
    await session.frame.locator('[data-cw-card-id="' + activitySource.id + '"]').waitFor()
    const activityDestination = session.frame.locator('.activityCardLane[data-cw-day="' + safeDay + '"] .canvasEmptyDay')
    await activityDestination.waitFor()
    const activityBefore = writes()
    await begin(activitySource, 'activity')
    await activityDestination.evaluate(node => node.scrollIntoView({ block: 'center' }))
    const activityBox = await activityDestination.boundingBox()
    await session.page.mouse.move(activityBox.x + activityBox.width / 2, activityBox.y + activityBox.height / 2, { steps: 12 })
    const activityResponse = session.page.waitForResponse(r => r.url().includes('/card-operations') && r.request().method() === 'POST')
    await session.page.mouse.up()
    assert.equal((await activityResponse).status(), 200)
    const activitySaved = await browserApi(session, '/api/plans/' + plan.planId + '/workspace')
    assert.equal(activitySaved.body.activity_cards.find(c => c.id === activitySource.id).day_date, safeDay)
    assert.equal(writes() - activityBefore, 1)
    report('CW-UX-EMPTY-ACTIVITY', 'PASS', JSON.stringify({ writes: 1, savedDay: safeDay }))
    await postOperations([
      { action: 'create_time_card', day_date: safeDay, time_value: 23 },
      { action: 'create_time_card', day_date: safeDay, time_value: 23 },
    ], 'cw-ux-warnings')
    const warningSnapshot = await browserApi(session, '/api/plans/' + plan.planId + '/workspace')
    const duplicates = warningSnapshot.body.issues.filter(issue => issue.day_date === safeDay && issue.code === 'duplicate_time_value')
    const affected = new Set(duplicates.flatMap(issue => issue.affected_card_ids || [])).size
    assert.ok(affected >= 2, 'fixture has repeated duplicate-time warnings')
    const warningDay = session.frame.locator('.canvasDay[data-cw-day-section="' + safeDay + '"]')
    const warningSummary = warningDay.locator('.dayScheduleAdvisories summary').filter({ hasText: 'Duplicate time' })
    await warningSummary.waitFor()
    assert.equal(await warningSummary.count(), 1)
    assert.match(await warningSummary.innerText(), new RegExp(affected + ' affected'))
    await warningSummary.click()
    assert.equal(await warningDay.locator('.dayScheduleAdvisories details[open]').count() >= 1, true)
    report('CW-UX-WARNINGS', 'PASS', JSON.stringify({ categories: 1, affected, sourceIssues: duplicates.length }))
    const unmountBefore = writes()
    await begin(source, 'activity')
    await session.frame.locator('.itineraryCanvas.isDragging').waitFor({ state: 'visible' })
    await session.frame.getByRole('link', { name: 'Preferences', exact: true }).evaluate(node => node.click())
    await session.frame.locator('.preferenceWrap').waitFor({ state: 'visible' })
    await session.page.mouse.up()
    await sleep(250)
    assert.equal(writes(), unmountBefore, 'unmount during a drag sends no operation')
    report('CW-UX-UNMOUNT', 'PASS', JSON.stringify({ source: source.id, writes: 0 }))
    assert.deepEqual(session.pageErrors, [])
  } finally { await session.context.close() }
}

async function pointerDrag(session, source, destination) {
  const box = await source.boundingBox();
  assert.ok(box, 'drag source must have a browser layout box');
  // Let Playwright perform the iframe-aware hit test for the initial pointer
  // location; subsequent moves are real Chromium mouse input at viewport coords.
  await source.hover();
  const target = typeof destination?.boundingBox === 'function'
    ? await destination.boundingBox()
    : null;
  const point = target
    ? { x: target.x + target.width / 2, y: target.y + target.height / 2 }
    : destination;
  assert.ok(point, 'drag destination must have a browser layout box');
  await session.page.mouse.down();
  await session.page.mouse.move(point.x, point.y, { steps: 5 });
  await session.frame.locator('.dragOverlay').waitFor({ state: 'visible', timeout: 5_000 });
}

async function capture(page, filename, options = {}) {
  if (!artifactDir) return null;
  mkdirSync(artifactDir, { recursive: true });
  const screenshot = path.join(artifactDir, filename);
  await page.screenshot({ path: screenshot, fullPage: options.fullPage ?? false });
  return screenshot;
}

async function fetchCurrentPlan(session) {
  const result = await browserApi(session, `/api/trips/${fixture.trip_id}/plans/current`);
  assert.equal(result.response.status, 200, 'authoritative current plan read must succeed');
  const raw = result.body || {};
  const days = raw.days || raw.plan?.days || [];
  const items = [];
  for (const day of days) {
    for (const item of day.items || []) {
      items.push({
        ...item,
        day_date: item.day_date || item.dayDate || day.day_date || day.date,
        start_hour: item.start_hour ?? item.startHour,
        duration_min: item.duration_min ?? item.durationMin,
      });
    }
  }
  const revision = Number(raw.plan_revision ?? raw.revision ?? raw.plan?.revision);
  assert.ok(Number.isFinite(revision), `plan_revision must be numeric (got ${JSON.stringify(raw.plan_revision)})`);
  return {
    revision,
    planId: raw.plan_id || raw.plan?.id || fixture.plan_id,
    days,
    itemsById: Object.fromEntries(items.map(item => [item.id, item])),
  };
}

async function beginTouchDrag(session, source) {
  const cdp = await session.page.context().newCDPSession(session.page);
  const box = await source.boundingBox();
  assert.ok(box, 'touch drag handle must have a browser layout box');
  const startX = Math.round(box.x + box.width / 2);
  const startY = Math.round(box.y + box.height / 2);
  await cdp.send('Input.dispatchTouchEvent', {
    type: 'touchStart',
    touchPoints: [{ x: startX, y: startY, id: 1 }],
  });
  await sleep(260); // Cadensy's configured 220ms long-press activation.
  try {
    await session.frame.locator('.itineraryCanvas.isDragging').waitFor({ state: 'visible', timeout: 5_000 });
  } catch (error) {
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchCancel', touchPoints: [] }).catch(() => {})
    await cdp.detach().catch(() => {})
    throw error
  }
  return { cdp, startX, startY };
}

async function dispatchTouchDrag(session, source, destination, { onOverlayVisible } = {}) {
  const gesture = await beginTouchDrag(session, source);
  const targetBox = typeof destination?.boundingBox === 'function' ? await destination.boundingBox() : null;
  const end = targetBox
    ? { x: Math.round(targetBox.x + targetBox.width / 2), y: Math.round(targetBox.y + targetBox.height / 2) }
    : destination;
  assert.ok(end && Number.isFinite(end.x) && Number.isFinite(end.y), 'touch drag needs a browser coordinate destination');
  const steps = 7;
  for (let step = 1; step <= steps; step += 1) {
    const nextX = Math.round(gesture.startX + ((end.x - gesture.startX) * step) / steps);
    const nextY = Math.round(gesture.startY + ((end.y - gesture.startY) * step) / steps);
    await gesture.cdp.send('Input.dispatchTouchEvent', {
      type: 'touchMove',
      touchPoints: [{ x: nextX, y: nextY, id: 1 }],
    });
    await sleep(30);
  }
  await session.frame.locator('.itineraryCanvas.isDragging').waitFor({ state: 'visible', timeout: 5_000 });
  if (onOverlayVisible) await onOverlayVisible();
  await gesture.cdp.send('Input.dispatchTouchEvent', {
    type: 'touchEnd',
    touchPoints: [],
  });
  await gesture.cdp.detach();
}

async function cancelTouchDrag(session, source, destination) {
  const gesture = await beginTouchDrag(session, source);
  const end = destination || { x: gesture.startX + 4, y: gesture.startY + 4 };
  await gesture.cdp.send('Input.dispatchTouchEvent', {
    type: 'touchMove',
    touchPoints: [{ x: Math.round(end.x), y: Math.round(end.y), id: 1 }],
  });
  await sleep(320);
  await gesture.cdp.send('Input.dispatchTouchEvent', { type: 'touchCancel', touchPoints: [] });
  await gesture.cdp.detach();
}

async function exerciseCw05CanvasAcceptance(browser, owner) {
  const member = await login(browser, fixture.member)
  await openPlanCanvas(owner)
  await openPlanCanvas(member)
  let plan = await fetchCurrentPlan(owner)
  let initialWorkspace = await browserApi(owner, `/api/plans/${plan.planId}/workspace`)
  assert.equal(initialWorkspace.response.status, 200)
  await owner.frame.locator('body').evaluate(async () => {
    const deadline = Date.now() + 8_000
    while (Date.now() < deadline) {
      if (window.__cw06RealtimeEvidence?.events.some(entry => entry.event === 'ready')) return
      await new Promise(resolve => setTimeout(resolve, 50))
    }
    throw new Error('Owner browser did not establish its authenticated SSE stream')
  })
  const remoteActivity = initialWorkspace.body.activity_cards?.find(card => card.title && card.card_version)
  assert.ok(remoteActivity, 'CW-06 fixture needs an editable ActivityCard for realtime synchronization')
  const realtimeDayHeader = owner.frame.locator(`button.accordionHead[data-day-date="${remoteActivity.day_date}"]`)
  if (await realtimeDayHeader.count() && await realtimeDayHeader.getAttribute('aria-expanded') !== 'true') {
    await realtimeDayHeader.click()
  }
  const remoteTitle = `CW06 no-refresh ${Date.now()}`
  const realtimeBaseline = await owner.frame.locator('body').evaluate(() => ({
    eventCount: window.__cw06RealtimeEvidence.events.length,
    workspaceReadCount: window.__cw06RealtimeEvidence.workspaceReads.length,
  }))
  const mutationStartedAt = Date.now()
  const remoteMutation = await browserApi(member, `/api/plans/${plan.planId}/card-operations`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Idempotency-Key': `cw06-realtime-${Date.now()}` },
    body: JSON.stringify({ operations: [{
      action: 'replace_activity_card',
      card_id: remoteActivity.id,
      expected_version: remoteActivity.card_version,
      patch: { title: remoteTitle },
    }] }),
  })
  assert.equal(remoteMutation.response.status, 200, `member Card Operations update should commit: ${JSON.stringify(remoteMutation.body)}`)
  const remoteAckAt = Date.now()
  await owner.frame.getByRole('heading', { name: remoteTitle, exact: true })
    .waitFor({ state: 'visible', timeout: 4_500 })
  const browserVisibleAt = Date.now()
  const realtimeProof = await owner.frame.locator('body').evaluate(async baseline => {
    const deadline = Date.now() + 1_000
    while (Date.now() < deadline) {
      const evidence = window.__cw06RealtimeEvidence
      const event = evidence?.events.slice(baseline.eventCount).find(entry => entry.event === 'invalidate'
        && entry.data?.scopes?.includes('workspace'))
      const read = event && evidence.workspaceReads.slice(baseline.workspaceReadCount).find(entry => entry.at >= event.at)
      if (read) return { event, read }
      await new Promise(resolve => setTimeout(resolve, 25))
    }
    return null
  }, realtimeBaseline)
  if (!realtimeProof) {
    const diagnostic = await owner.frame.locator('body').evaluate(() => window.__cw06RealtimeEvidence)
    throw new Error(`workspace-scoped SSE did not cause an authoritative Workspace read after the baseline: ${JSON.stringify({ mutationStartedAt, realtimeBaseline, diagnostic })}`)
  }
  assert.ok(realtimeProof.event.at >= mutationStartedAt, 'the observed workspace invalidation must follow the remote commit request')
  assert.ok(realtimeProof.read.at - mutationStartedAt < 4_500, 'SSE-driven refresh must beat the 5-second polling fallback')
  plan = await fetchCurrentPlan(owner)
  initialWorkspace = await browserApi(owner, `/api/plans/${plan.planId}/workspace`)
  report('CW06-NO-REFRESH-SSE', 'PASS', JSON.stringify({
    remoteRequestToSseDrivenReadStartMs: realtimeProof.read.at - mutationStartedAt,
    remoteAckToBrowserVisibleMs: browserVisibleAt - remoteAckAt,
    scope: realtimeProof.event.data.scopes,
    workspaceReadAfterSse: true,
    browserReloaded: false,
  }))

  const timeDay = initialWorkspace.body.time_cards?.[0]?.day_date
    || initialWorkspace.body.activity_cards?.[0]?.day_date
  assert.ok(timeDay, 'CW-06 fixture needs a workspace day for an independent TimeCard')
  const timeCreate = await browserApi(owner, `/api/plans/${plan.planId}/card-operations`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Idempotency-Key': `cw06-time-create-${Date.now()}` },
    body: JSON.stringify({ operations: [{ action: 'create_time_card', day_date: timeDay, time_value: 10 }] }),
  })
  assert.equal(timeCreate.response.status, 200, `organizer should create independent TimeCard: ${JSON.stringify(timeCreate.body)}`)
  const createdTime = timeCreate.body.results?.[0]
  assert.ok(createdTime?.card_id && createdTime.card_version, 'create response should provide the independent TimeCard identity and version')
  const timeCard = {
    id: createdTime.card_id,
    card_version: createdTime.card_version,
    day_date: timeDay,
    time_value: 10,
  }
  const timeDayHeader = owner.frame.locator(`button.accordionHead[data-day-date="${timeCard.day_date}"]`)
  if (await timeDayHeader.count() && await timeDayHeader.getAttribute('aria-expanded') !== 'true') await timeDayHeader.click()
  const nextTime = timeCard.time_value < 23.5 ? timeCard.time_value + 0.25 : timeCard.time_value - 0.25
  const timeMutationStartedAt = Date.now()
  const timeMutation = await browserApi(member, `/api/plans/${plan.planId}/card-operations`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Idempotency-Key': `cw06-time-${Date.now()}` },
    body: JSON.stringify({ operations: [{
      action: 'update_time_card',
      card_id: timeCard.id,
      expected_version: timeCard.card_version,
      patch: { time_value: nextTime },
    }] }),
  })
  assert.equal(timeMutation.response.status, 200, `member TimeCard update should commit: ${JSON.stringify(timeMutation.body)}`)
  const timeAckAt = Date.now()
  const timeSyncEvent = await waitForWorkspaceSseRead(owner, timeMutationStartedAt, 1_500)
  const updatedTimeCard = owner.frame.locator(
    `[data-cw-card-type="time"][data-cw-card-id="${timeCard.id}"][data-cw-time-value="${nextTime}"]`,
  )
  await updatedTimeCard.waitFor({ state: 'attached', timeout: 7_500 })
  const timeRenderedAt = Date.now()
  report('CW06-TIMECARD-NO-REFRESH', 'PASS', JSON.stringify({
    scope: timeSyncEvent?.event.data.scopes || null,
    workspaceReadAfterEvent: timeSyncEvent?.read != null,
    syncPath: timeSyncEvent ? 'SSE refetch' : 'automatic update; SSE not attributable in this trace',
    sseToWorkspaceReadStartMs: timeSyncEvent ? timeSyncEvent.read.at - timeSyncEvent.event.at : null,
    ackToVisibleMs: timeRenderedAt - timeAckAt,
    serverValueRendered: true,
    browserReloaded: false,
  }))

  const workspaceAfterTime = await browserApi(owner, `/api/plans/${plan.planId}/workspace`)
  const activitiesByDate = new Map()
  for (const card of workspaceAfterTime.body.activity_cards || []) {
    const lane = activitiesByDate.get(card.day_date) || []
    lane.push(card)
    activitiesByDate.set(card.day_date, lane)
  }
  const movableActivityLane = [...activitiesByDate].find(([, cards]) => cards.filter(card => card.settledness !== 'booked').length >= 2)
  assert.ok(movableActivityLane, 'CW-06 fixture needs two ActivityCards in one independent lane')
  const [activityDate, activityLane] = movableActivityLane
  const orderedActivities = activityLane.filter(card => card.settledness !== 'booked').sort((left, right) => left.position_key < right.position_key ? -1 : left.position_key > right.position_key ? 1 : 0)
  const activitySource = orderedActivities.at(-1)
  const activityAnchor = orderedActivities[0]
  const activityDayHeader = member.frame.locator(`button.accordionHead[data-day-date="${activityDate}"]`)
  if (await activityDayHeader.count() && await activityDayHeader.getAttribute('aria-expanded') !== 'true') await activityDayHeader.click()
  const activityMoveStartedAt = Date.now()
  const activityMove = await browserApi(owner, `/api/plans/${plan.planId}/card-operations`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Idempotency-Key': `cw06-activity-move-${Date.now()}` },
    body: JSON.stringify({ operations: [{
      action: 'move_activity_card',
      card_id: activitySource.id,
      expected_version: activitySource.card_version,
      day_date: activityDate,
      before_card_id: activityAnchor.id,
    }] }),
  })
  assert.equal(activityMove.response.status, 200, `organizer ActivityCard move should commit: ${JSON.stringify(activityMove.body)}`)
  const activityMoveProof = await waitForWorkspaceSseRead(member, activityMoveStartedAt, 1_500)
  const activityCardsLocator = member.frame.locator('[data-cw-card-type="activity"]')
  const activityDeadline = Date.now() + 7_500
  let observedActivityOrder = []
  while (Date.now() < activityDeadline) {
    observedActivityOrder = (await activityCardsLocator.evaluateAll(nodes => nodes.map(node => ({
      dayDate: node.getAttribute('data-cw-day'),
      cardId: node.getAttribute('data-cw-card-id'),
    })))).filter(card => card.dayDate === activityDate).map(card => card.cardId)
    const sourceIndex = observedActivityOrder.indexOf(activitySource.id)
    if (sourceIndex >= 0 && observedActivityOrder.indexOf(activityAnchor.id) === sourceIndex + 1) break
    await sleep(25)
  }
  const movedSourceIndex = observedActivityOrder.indexOf(activitySource.id)
  assert.ok(
    movedSourceIndex >= 0 && observedActivityOrder.indexOf(activityAnchor.id) === movedSourceIndex + 1,
    `Activity lane ${activityDate} did not render server order ${activitySource.id}, ${activityAnchor.id}: ${JSON.stringify(observedActivityOrder)}`,
  )
  report('CW06-ACTIVITY-MOVE-NO-REFRESH-SSE', 'PASS', JSON.stringify({
    scope: activityMoveProof?.event.data.scopes || null,
    workspaceReadAfterEvent: activityMoveProof?.read != null,
    syncPath: activityMoveProof ? 'SSE refetch' : 'automatic update; SSE not attributable in this trace',
    sseToWorkspaceReadStartMs: activityMoveProof ? activityMoveProof.read.at - activityMoveProof.event.at : null,
    serverRankOrderRendered: true,
    browserReloaded: false,
  }))

  plan = await fetchCurrentPlan(owner)
  initialWorkspace = await browserApi(owner, `/api/plans/${plan.planId}/workspace`)
  const recoveryCard = initialWorkspace.body.activity_cards.find(card => card.id === activitySource.id)
  assert.ok(recoveryCard, 'reconnect fixture must retain the moved ActivityCard')
  const recoveryTitle = `CW06 reconnect ${Date.now()}`
  const reconnectBaseline = await member.frame.locator('body').evaluate(() => ({
    eventCount: window.__cw06RealtimeEvidence.events.length,
    workspaceReadCount: window.__cw06RealtimeEvidence.workspaceReads.length,
  }))
  const memberUrlBeforeReconnect = member.page.url()
  const ownerCardOperationsBeforeRecovery = owner.calls.filter(call => call.method === 'POST' && call.url.includes('/card-operations')).length
  const reconnectRoute = '**/api/trips/*/events'
  const blockReconnect = route => route.abort()
  await member.page.route(reconnectRoute, blockReconnect)
  const reconnectCdp = await member.context.newCDPSession(member.page)
  await reconnectCdp.send('Page.stopLoading')
  const offlineDeadline = Date.now() + 4_000
  while (Date.now() < offlineDeadline && !member.requestFailures.some(request => request.url.includes('/events'))) {
    await sleep(25)
  }
  assert.ok(member.requestFailures.some(request => request.url.includes('/events')), 'disconnecting the observer context must fail its live SSE request')
  const recoveryMutation = await browserApi(owner, `/api/plans/${plan.planId}/card-operations`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Idempotency-Key': `cw06-reconnect-${Date.now()}` },
    body: JSON.stringify({ operations: [{
      action: 'replace_activity_card',
      card_id: recoveryCard.id,
      expected_version: recoveryCard.card_version,
      patch: { title: recoveryTitle },
    }] }),
  })
  assert.equal(recoveryMutation.response.status, 200, `reconnect mutation should commit: ${JSON.stringify(recoveryMutation.body)}`)
  await member.page.unroute(reconnectRoute, blockReconnect)
  await reconnectCdp.detach()
  const recoveryDeadline = Date.now() + 15_000
  let recoveryProof = null
  while (Date.now() < recoveryDeadline) {
    const evidence = await member.frame.locator('body').evaluate(() => ({
      events: window.__cw06RealtimeEvidence.events,
      workspaceReads: window.__cw06RealtimeEvidence.workspaceReads,
    }))
    const ready = evidence.events.slice(reconnectBaseline.eventCount).find(entry => entry.event === 'ready')
    const read = ready && evidence.workspaceReads.slice(reconnectBaseline.workspaceReadCount)
      .find(entry => entry.at >= ready.at && entry.completedAt != null)
    if (read) {
      recoveryProof = { ready, read }
      break
    }
    await sleep(50)
  }
  assert.ok(recoveryProof, 'reconnected SSE ready must trigger an authoritative Workspace read')
  const recoveryDayHeader = member.frame.locator(`button.accordionHead[data-day-date="${recoveryCard.day_date}"]`)
  if (await recoveryDayHeader.count() && await recoveryDayHeader.getAttribute('aria-expanded') !== 'true') await recoveryDayHeader.click()
  await member.frame.getByRole('heading', { name: recoveryTitle, exact: true }).waitFor({ state: 'visible', timeout: 4_000 })
  assert.equal(member.page.url(), memberUrlBeforeReconnect, 'reconnection must not reload or navigate the browser context')
  assert.equal(owner.calls.filter(call => call.method === 'POST' && call.url.includes('/card-operations')).length, ownerCardOperationsBeforeRecovery + 1, 'recovery must not duplicate a business write')
  report('CW06-SSE-RECONNECT-RECOVERY', 'PASS', JSON.stringify({
    event: recoveryProof.ready.event,
    readyToWorkspaceReadStartMs: recoveryProof.read.at - recoveryProof.ready.at,
    disconnectedMutationApplied: true,
    browserReloaded: false,
    duplicateWrites: false,
  }))
  plan = await fetchCurrentPlan(owner)
  initialWorkspace = await browserApi(owner, `/api/plans/${plan.planId}/workspace`)
  const byDate = new Map()
  for (const card of initialWorkspace.body.time_cards || []) {
    const lane = byDate.get(card.day_date) || []
    lane.push(card)
    byDate.set(card.day_date, lane)
  }
  const movableTimeLane = [...byDate].find(([, cards]) => cards.length >= 2)
  assert.ok(movableTimeLane, 'CW-05 fixture needs a date with two TimeCards')
  const [moveDate, moveLane] = movableTimeLane
  const orderedTimes = [...moveLane].sort((left, right) => left.position_key < right.position_key ? -1 : left.position_key > right.position_key ? 1 : 0)
  const moveSource = orderedTimes[0]
  const moveTarget = orderedTimes[1]
  const openDate = async session => {
    const head = session.frame.locator(`button.accordionHead[data-day-date="${moveDate}"]`)
    if (await head.getAttribute('aria-expanded') !== 'true') await head.click()
  }
  await openDate(owner)
  await openDate(member)
  const presenceActivity = initialWorkspace.body.activity_cards.find(card => card.day_date === moveDate)
  assert.ok(presenceActivity, 'CW-06 presence fixture needs an activity on the open day')
  const presenceBaseline = await member.frame.locator('body').evaluate(
    () => ({
      eventCount: window.__cw06RealtimeEvidence.events.length,
      presenceReadCount: window.__cw06RealtimeEvidence.presenceReads.length,
    }),
  )
  const presenceSessionId = '018f1f3a-3333-4333-8333-333333333333'
  const workspaceBeforePresence = await browserApi(owner, `/api/plans/${plan.planId}/workspace`)
  const revisionBeforePresence = workspaceBeforePresence.body.workspace_revision
  const presenceStart = await browserApi(owner, `/api/trips/${fixture.trip_id}/workspace-presence`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      session_id: presenceSessionId,
      plan_id: plan.planId,
      card_type: 'activity',
      card_id: presenceActivity.id,
      activity_kind: 'editing',
    }),
  })
  assert.equal(presenceStart.response.status, 200, `authorized presence should start: ${JSON.stringify(presenceStart.body)}`)
  const memberPresenceHint = member.frame.locator(`[data-cw-card-id="${presenceActivity.id}"] .workspacePresenceHint`)
  await memberPresenceHint.getByText(/is editing/).waitFor({ state: 'visible', timeout: 3_500 })
  const presenceRefreshEvidence = await member.frame.locator('body').evaluate(async baseline => {
    const deadline = Date.now() + 1_000
    while (Date.now() < deadline) {
      const evidence = window.__cw06RealtimeEvidence
      const event = evidence.events.slice(baseline.eventCount).find(entry => entry.event === 'invalidate'
        && JSON.stringify(entry.data?.scopes) === '["presence"]')
      const read = evidence.presenceReads.slice(baseline.presenceReadCount).find(entry => event && entry.at >= event.at)
      if (event && read) return { event, read }
      await new Promise(resolve => setTimeout(resolve, 25))
    }
    return null
  }, presenceBaseline)
  assert.ok(presenceRefreshEvidence, 'Presence must receive its own SSE scope and refetch its independent Query')
  const presenceStop = await browserApi(owner, `/api/trips/${fixture.trip_id}/workspace-presence`, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: presenceSessionId }),
  })
  assert.equal(presenceStop.response.status, 200)
  await memberPresenceHint.waitFor({ state: 'detached', timeout: 3_500 })
  const revisionAfterPresence = await api(owner.token, `/api/plans/${plan.planId}/workspace`)
  assert.equal(revisionAfterPresence.body.workspace_revision, revisionBeforePresence, 'presence start/end must not change the business workspace revision')
  report('CW06-PRESENCE-LIFECYCLE', 'PASS', JSON.stringify({
    exactScope: presenceRefreshEvidence.event.data.scopes,
    presenceSseToReadStartMs: presenceRefreshEvidence.read.at - presenceRefreshEvidence.event.at,
    advisoryHintObserved: true,
    endRemovedHint: true,
    workspaceRevisionUnchanged: true,
  }))
  const timeSourceHandle = owner.frame.locator(`[data-cw-card-id="${moveSource.id}"] [data-cw-draggable]`)
  const timeTarget = owner.frame.locator(`[data-cw-card-id="${moveTarget.id}"]`)
  await timeSourceHandle.scrollIntoViewIfNeeded()
  await timeTarget.evaluate(node => node.scrollIntoView({ block: 'center', inline: 'nearest' }))
  const cardOpsPath = `/api/plans/${plan.planId}/card-operations`
  const writes = () => owner.calls.filter(call => call.method === 'POST' && call.url.includes('/card-operations'))
  const dragDiagnostics = []
  owner.page.on('request', request => {
    if (request.method() === 'POST' && request.url().includes('/card-operations')) dragDiagnostics.push({ url: request.url(), body: request.postData() })
  })
  const directWritesBefore = owner.calls.filter(call => call.method === 'POST' && call.url.includes('/direct-edits')).length
  const moveResponsePromise = owner.page.waitForResponse(response => response.request().method() === 'POST' && response.url().includes('/card-operations')).catch(error => ({ waitError: error.message }))
  const sourceBox = await timeSourceHandle.boundingBox()
  const targetBox = await timeTarget.boundingBox()
  const frameBox = await owner.page.locator('iframe[title="TripSync workspace"]').boundingBox()
  const localTargetBox = await timeTarget.evaluate(node => {
    const rect = node.getBoundingClientRect()
    return { x: rect.left, y: rect.top, width: rect.width, height: rect.height }
  })
  assert.ok(sourceBox && targetBox)
  assert.ok(frameBox)
  await timeSourceHandle.hover()
  await owner.page.mouse.down()
  await owner.page.mouse.move(frameBox.x + localTargetBox.x + 10, frameBox.y + localTargetBox.y + localTargetBox.height - 5, { steps: 8 })
  await sleep(120)
  const liveTargetBox = await timeTarget.evaluate(node => {
    const rect = node.getBoundingClientRect()
    return { x: rect.left, y: rect.top, width: rect.width, height: rect.height }
  })
  // Cross the frozen midpoint by more than the drag hysteresis.
  await owner.page.mouse.move(targetBox.x + targetBox.width / 2, targetBox.y + targetBox.height - 3, { steps: 8 })
  await sleep(160)
  await owner.page.mouse.up()
  const moveResponse = await Promise.race([moveResponsePromise, sleep(2_500).then(() => null)])
  if (!moveResponse || moveResponse.waitError) {
    const diagnostics = await owner.frame.locator('.itineraryCanvas').evaluate(node => ({
      dragClass: node.className,
      sourceCount: node.querySelectorAll('[data-cw-draggable]').length,
      sourceType: node.querySelector('[data-cw-draggable]')?.closest('[data-cw-card-id]')?.dataset.cwCardType || null,
      sourceDraggable: node.querySelector('[data-cw-draggable]')?.draggable ?? null,
      feedback: node.querySelector('.canvasStatus')?.innerText || '',
    }))
    throw new Error(`Pragmatic native DnD did not send a semantic operation. source=${moveSource.id} target=${moveTarget.id} layout=${JSON.stringify({ frameBox, sourceBox, targetBox, liveTargetBox })} diagnostics=${JSON.stringify(diagnostics)} requests=${JSON.stringify(dragDiagnostics)} errors=${JSON.stringify(owner.pageErrors)}`)
  }
  assert.equal(moveResponse.status(), 200, 'same-lane TimeCard move must use the real Card Operations API')
  const moveBody = await moveResponse.json()
  const moveRequest = JSON.parse(moveResponse.request().postData() || '{}')
  assert.deepEqual(moveRequest.operations.map(operation => operation.action), ['move_time_card'])
  assert.equal(moveRequest.operations[0].card_id, moveSource.id)
  assert.equal(moveRequest.operations[0].expected_version, moveSource.card_version)
  assert.equal(owner.calls.filter(call => call.method === 'POST' && call.url.includes('/direct-edits')).length, directWritesBefore, 'Canvas card movement must not use the legacy direct-edits endpoint')
  assert.equal(Number(moveBody.workspace_revision), plan.revision + 1)
  const movedWorkspace = await api(owner.token, `/api/plans/${plan.planId}/workspace`)
  assert.equal(movedWorkspace.response.status, 200)
  const movedLaneOrder = movedWorkspace.body.time_cards.filter(card => card.day_date === moveDate)
    .sort((left, right) => left.position_key < right.position_key ? -1 : left.position_key > right.position_key ? 1 : 0)
    .map(card => card.id)
  const laneWithoutSource = orderedTimes.filter(card => card.id !== moveSource.id)
  const dropTargetIndex = laneWithoutSource.findIndex(card => card.id === moveTarget.id)
  const expectedBeforeId = laneWithoutSource[dropTargetIndex + 1]?.id || null
  assert.equal(moveRequest.operations[0].before_card_id ?? null, expectedBeforeId, 'bottom-edge drop must use the authoritative next-card anchor')
  const sourceIndex = movedLaneOrder.indexOf(moveSource.id)
  const anchorIndex = expectedBeforeId ? movedLaneOrder.indexOf(expectedBeforeId) : movedLaneOrder.length
  assert.equal(sourceIndex, anchorIndex - 1, `the dropped TimeCard must persist before its semantic anchor; body=${JSON.stringify(moveRequest.operations[0])} order=${JSON.stringify(movedLaneOrder)}`)
  await reloadWorkspace(member)
  await openPlanCanvas(member)
  await openDate(member)
  await member.frame.locator(`[data-cw-card-id="${moveSource.id}"]`).waitFor({ state: 'visible', timeout: 10_000 })
  assert.equal(await member.frame.locator(`[data-cw-card-id="${moveSource.id}"]`).evaluate(node => node.dataset.cwCardType), 'time', 'the second member must load the same independent TimeCard identity')
  report('CW05-TWO-MEMBER-MOVE', 'PASS', 'Owner moved one TimeCard through Card Operations; PostgreSQL lane order changed; a second real member context reloaded the same card without a paired Activity mutation')

  // The keyboard path shares the same semantic operation and is a no-op at a lane edge.
  const writeCountBeforeNoop = writes().length
  const firstTimeRoot = owner.frame.locator(`.timeCardLane[data-cw-day="${moveDate}"] [data-cw-card-id]`).first()
  await firstTimeRoot.locator('[data-cw-draggable]').press('ArrowUp')
  await sleep(100)
  assert.equal(writes().length, writeCountBeforeNoop, 'moving the first TimeCard earlier is a no-op with no server request')

  // A delayed response keeps the local editor stable; aborting the response after
  // the database commits exercises unknown-outcome recovery with an identical key.
  const selectedTimeRoot = owner.frame.locator(`.timeCardLane[data-cw-day="${moveDate}"] [data-cw-card-id]`).nth(1)
  const selectedTimeId = await selectedTimeRoot.getAttribute('data-cw-card-id')

  // A remote edit to a different ActivityCard must refresh the Workspace without
  // replacing an active local TimeCard draft, its focus, or its lane scroll.
  const draftSnapshot = await browserApi(owner, `/api/plans/${plan.planId}/workspace`)
  const draftActivity = draftSnapshot.body.activity_cards.find(card => card.id === remoteActivity.id)
  assert.ok(draftActivity && draftActivity.settledness !== 'booked', 'draft preservation needs the editable remote ActivityCard')
  const draftTimeCard = draftSnapshot.body.time_cards.find(card => card.day_date === draftActivity.day_date && Number.isFinite(card.time_value))
  assert.ok(draftTimeCard, 'draft preservation needs a known TimeCard on the remote Activity lane')
  const draftDayHead = owner.frame.locator(`button.accordionHead[data-day-date="${draftActivity.day_date}"]`)
  if (await draftDayHead.getAttribute('aria-expanded') !== 'true') await draftDayHead.click()
  const draftTimeRoot = owner.frame.locator(`.timeCardLane[data-cw-day="${draftActivity.day_date}"] [data-cw-card-id="${draftTimeCard.id}"]`)
  await draftTimeRoot.getByRole('button', { name: /Edit start time/ }).click()
  const preservedDraftInput = draftTimeRoot.locator('input[type="time"]')
  await preservedDraftInput.waitFor({ state: 'visible' })
  const originalDraftText = await preservedDraftInput.inputValue()
  const [draftHour, draftMinute] = originalDraftText.split(':').map(Number)
  const typedDraftMinutes = (draftHour * 60 + draftMinute + 15) % (24 * 60)
  const typedDraft = `${String(Math.floor(typedDraftMinutes / 60)).padStart(2, '0')}:${String(typedDraftMinutes % 60).padStart(2, '0')}`
  await preservedDraftInput.fill(typedDraft)
  const draftViewport = owner.frame.locator(`.dayCanvasViewport[data-day-date="${draftActivity.day_date}"]`)
  const scrollBeforeRemote = await draftViewport.evaluate(node => node.scrollTop)
  assert.equal(await preservedDraftInput.evaluate(node => document.activeElement === node), true)
  const draftWriteCountBefore = writes().length
  const unrelatedTitle = `CW06 unrelated ${Date.now()}`
  const unrelatedUpdateStartedAt = Date.now()
  const unrelatedUpdate = await browserApi(member, `/api/plans/${plan.planId}/card-operations`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Idempotency-Key': `cw06-draft-preserve-${Date.now()}` },
    body: JSON.stringify({ operations: [{
      action: 'replace_activity_card',
      card_id: draftActivity.id,
      expected_version: draftActivity.card_version,
      patch: { title: unrelatedTitle },
    }] }),
  })
  assert.equal(unrelatedUpdate.response.status, 200, `member's unrelated Activity edit should commit: ${JSON.stringify(unrelatedUpdate.body)}`)
  const unrelatedAckAt = Date.now()
  const draftSyncProof = await waitForWorkspaceSseRead(owner, unrelatedUpdateStartedAt, 1_500)
  await owner.frame.getByRole('heading', { name: unrelatedTitle, exact: true }).waitFor({ state: 'visible', timeout: 7_500 })
  assert.equal(await preservedDraftInput.inputValue(), typedDraft, 'remote snapshot preserves the unsaved TimeCard draft')
  assert.equal(await preservedDraftInput.evaluate(node => document.activeElement === node), true, 'remote snapshot preserves input focus')
  assert.equal(await draftViewport.evaluate(node => node.scrollTop), scrollBeforeRemote, 'remote snapshot preserves lane scroll position')
  assert.equal(writes().length, draftWriteCountBefore, 'remote unrelated edit does not submit the local draft')
  await preservedDraftInput.press('Escape')
  await preservedDraftInput.waitFor({ state: 'detached' })
  assert.equal(writes().length, draftWriteCountBefore, 'cancelling the preserved unsent draft does not write')
  if (draftActivity.day_date !== moveDate) await openDate(owner)
  report('CW06-REMOTE-UPDATE-PRESERVES-DRAFT', 'PASS', JSON.stringify({
    remoteAckToVisibleMs: Date.now() - unrelatedAckAt,
    syncPath: draftSyncProof ? 'SSE refetch' : 'automatic update; SSE not attributable in this trace',
    remoteRequestToSseReadStartMs: draftSyncProof ? draftSyncProof.read.at - unrelatedUpdateStartedAt : null,
    draftValuePreserved: true,
    focusPreserved: true,
    laneScrollPreserved: true,
    localWrites: 0,
  }))

  const routeAttempts = []
  let abortFirstResponse = true
  await owner.page.route(/\/api\/plans\/[^/]+\/card-operations$/, async route => {
    const request = route.request()
    routeAttempts.push({ key: request.headers()['idempotency-key'], body: request.postData() })
    const response = await route.fetch()
    await response.body()
    if (abortFirstResponse) {
      abortFirstResponse = false
      await sleep(450)
      await route.abort('failed')
    } else await route.fulfill({ response })
  })
  const timeEdit = selectedTimeRoot.getByRole('button', { name: /Edit start time/ })
  await timeEdit.click()
  const timeInput = selectedTimeRoot.locator('input[type="time"]')
  await timeInput.waitFor({ state: 'visible' })
  const oldValue = await timeInput.inputValue()
  const [oldHour, oldMinute] = oldValue.split(':').map(Number)
  const nextMinuteTotal = (oldHour * 60 + oldMinute + 15) % (24 * 60)
  const editedTime = `${String(Math.floor(nextMinuteTotal / 60)).padStart(2, '0')}:${String(nextMinuteTotal % 60).padStart(2, '0')}`
  await timeInput.fill(editedTime)
  const firstTimePost = owner.page.waitForRequest(request => request.method() === 'POST' && request.url().includes('/card-operations'))
  await timeInput.press('Enter')
  await firstTimePost
  await sleep(120)
  assert.equal(await timeInput.isVisible(), true, 'the local draft stays mounted while the delayed save is unresolved')
  assert.equal(await timeInput.inputValue(), editedTime, 'the draft value does not flicker during a delayed response')
  await timeInput.evaluate(node => node.blur())
  await selectedTimeRoot.getByText(/Connection lost/, { exact: false }).waitFor({ state: 'visible', timeout: 8_000 })
  assert.equal(routeAttempts.length, 1, 'Enter followed by Blur submits exactly one request')
  const retryResponse = owner.page.waitForResponse(response => response.request().method() === 'POST' && response.url().includes('/card-operations'))
  await selectedTimeRoot.getByRole('button', { name: 'Retry same save' }).click()
  assert.equal((await retryResponse).status(), 200)
  assert.equal(routeAttempts.length, 2)
  assert.equal(routeAttempts[0].key, routeAttempts[1].key, 'unknown-outcome retry reuses the original idempotency key')
  assert.equal(routeAttempts[0].body, routeAttempts[1].body, 'unknown-outcome retry resends the identical immutable payload')
  await owner.page.unroute(/\/api\/plans\/[^/]+\/card-operations$/)
  const afterRetry = await api(owner.token, `/api/plans/${plan.planId}/workspace`)
  assert.equal(afterRetry.body.time_cards.find(card => card.id === selectedTimeId).time_value, nextMinuteTotal / 60)

  // Real two-member stale-card conflict: freeze the Owner's confirmed snapshot,
  // let Member advance the same card version, then explicitly reapply after refresh.
  await reloadWorkspace(owner)
  await openPlanCanvas(owner)
  const conflictBaseline = await api(owner.token, `/api/plans/${plan.planId}/workspace`)
  const conflictCard = conflictBaseline.body.time_cards.find(card => card.id === selectedTimeId)
  assert.ok(conflictCard)
  await owner.page.route(/\/api\/plans\/[^/]+\/workspace$/, route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify(conflictBaseline.body),
  }))
  const externalTime = Math.round(((conflictCard.time_value + 0.5) % 24) * 100) / 100
  const conflictOperationLog = []
  const recordConflictOperation = request => {
    if (request.method() !== 'POST' || !request.url().includes('/card-operations')) return
    try {
      const body = JSON.parse(request.postData() || '{}')
      conflictOperationLog.push((body.operations || []).map(operation => ({
        action: operation.action,
        card_id: operation.card_id,
        expected_version: operation.expected_version,
      })))
    } catch {}
  }
  owner.page.on('request', recordConflictOperation)
  const memberAdvance = await api(member.token, `/api/plans/${plan.planId}/card-operations`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Idempotency-Key': `cw05-member-${Date.now()}` },
    body: JSON.stringify({ operations: [{
      action: 'update_time_card', card_id: conflictCard.id,
      expected_version: conflictCard.card_version, patch: { time_value: externalTime },
    }] }),
  })
  assert.equal(memberAdvance.response.status, 200, 'second member must be able to advance the card version')
  const staleEditorRoot = owner.frame.locator(`[data-cw-card-id="${selectedTimeId}"]`)
  await staleEditorRoot.getByRole('button', { name: /Edit start time/ }).click()
  const staleInput = staleEditorRoot.locator('input[type="time"]')
  await staleInput.waitFor({ state: 'visible' })
  const conflictValue = (externalTime + 0.25) % 24
  const conflictMinute = Math.round(conflictValue * 60)
  const conflictText = `${String(Math.floor(conflictMinute / 60)).padStart(2, '0')}:${String(conflictMinute % 60).padStart(2, '0')}`
  await staleInput.fill(conflictText)
  const conflictResponsePromise = owner.page.waitForResponse(response => response.request().method() === 'POST' && response.url().includes('/card-operations'), { timeout: 8_000 }).catch(() => null)
  await staleInput.press('Enter')
  const conflictResponse = await conflictResponsePromise
  if (!conflictResponse) {
    const conflictDiagnostics = await staleEditorRoot.evaluate(node => ({
      text: node.innerText,
      input: node.querySelector('input[type="time"]')?.value || null,
      inputStatus: node.querySelector('input[type="time"]')?.getAttribute('aria-invalid') || null,
    }))
    throw new Error(`Stale TimeCard edit did not send a Card Operations request. dom=${JSON.stringify(conflictDiagnostics)} calls=${JSON.stringify(owner.calls.filter(call => call.url.includes('/card-operations')).slice(-5))}`)
  }
  assert.equal(conflictResponse.status(), 409, 'stale card version must be rejected by PostgreSQL Card Operations')
  await staleEditorRoot.getByRole('button', { name: 'Reapply my time' }).waitFor({ state: 'visible', timeout: 8_000 })
  const authoritativeConflictState = await api(owner.token, `/api/plans/${plan.planId}/workspace`)
  const authoritativeConflictCard = authoritativeConflictState.body.time_cards.find(card => card.id === selectedTimeId)
  assert.ok(authoritativeConflictCard?.card_version > conflictCard.card_version)
  await owner.page.unroute(/\/api\/plans\/[^/]+\/workspace$/)
  const versionDeadline = Date.now() + 6_000
  let renderedConflictVersion = Number(await staleEditorRoot.getAttribute('data-cw-card-version'))
  while (renderedConflictVersion < authoritativeConflictCard.card_version && Date.now() < versionDeadline) {
    await sleep(25)
    renderedConflictVersion = Number(await staleEditorRoot.getAttribute('data-cw-card-version'))
  }
  assert.equal(
    renderedConflictVersion,
    authoritativeConflictCard.card_version,
    'the authoritative Workspace version must reach the editor before explicit reapply is offered as ready',
  )
  const reapplyResponsePromise = owner.page.waitForResponse(response => response.request().method() === 'POST' && response.url().includes('/card-operations'), { timeout: 8_000 }).catch(() => null)
  await staleEditorRoot.getByRole('button', { name: 'Reapply my time' }).click()
  const reapplyResponse = await reapplyResponsePromise
  if (!reapplyResponse) {
    const reapplyDiagnostics = await staleEditorRoot.evaluate(node => ({ text: node.innerText, input: node.querySelector('input[type="time"]')?.value || null }))
    throw new Error(`Explicit TimeCard reapply did not send a Card Operations request. dom=${JSON.stringify(reapplyDiagnostics)} calls=${JSON.stringify(owner.calls.filter(call => call.url.includes('/card-operations')).slice(-5))}`)
  }
  const reapplyResponseBody = await reapplyResponse.json().catch(() => null)
  const finalWorkspace = await api(owner.token, `/api/plans/${plan.planId}/workspace`)
  const finalCard = finalWorkspace.body.time_cards.find(card => card.id === selectedTimeId)
  assert.equal(reapplyResponse.status(), 200, `explicit reapply must use the latest TimeCard version: ${JSON.stringify({ body: reapplyResponseBody, request: reapplyResponse.request().postData(), observedVersion: finalCard?.card_version, operationLog: conflictOperationLog })}`)
  assert.equal(finalCard.time_value, conflictMinute / 60)
  assert.equal(finalCard.card_version, conflictCard.card_version + 2)
  owner.page.off('request', recordConflictOperation)

  // Online policy is strict for new writes: an offline draft is retained locally
  // and no Card Operations POST starts.
  const postsBeforeOffline = writes().length
  const offlineRoot = owner.frame.locator(`[data-cw-card-id="${selectedTimeId}"]`)
  await offlineRoot.getByRole('button', { name: /Edit start time/ }).click()
  const offlineInput = offlineRoot.locator('input[type="time"]')
  await offlineInput.waitFor({ state: 'visible' })
  await owner.context.setOffline(true)
  const offlineMinute = (conflictMinute + 15) % (24 * 60)
  await offlineInput.fill(`${String(Math.floor(offlineMinute / 60)).padStart(2, '0')}:${String(offlineMinute % 60).padStart(2, '0')}`)
  await offlineInput.press('Enter')
  await sleep(200)
  assert.equal(writes().length, postsBeforeOffline, 'offline edit must not start a server mutation')
  await owner.context.setOffline(false)
  await offlineRoot.locator('input[type="time"]').press('Escape').catch(() => null)

  assert.equal(owner.calls.filter(call => call.method === 'POST' && call.url.includes('/direct-edits')).length, directWritesBefore, 'all tested Canvas edits must stay on semantic Card Operations')
  assert.deepEqual(owner.pageErrors, [], 'CW-05 Canvas browser session must not emit page errors')
  report('CW05-TWO-MEMBER-CANVAS', 'PASS', 'real PostgreSQL Card move, delayed draft, Enter/Blur de-duplication, unknown same-key recovery, two-member stale-version conflict and explicit reapply, no-op and offline no-write verified; physical handset touch remains NOT RUN')
  await member.context.close()
}

async function exerciseCanvasBrowserAcceptance(session) {
  const canvas = await openPlanCanvas(session);
  const firstViewport = session.frame.locator('.dayCanvasViewport').first();
  const firstStop = session.frame.locator('.canvasStop').first();
  const secondStop = session.frame.locator('.canvasStop').nth(1);
  await firstStop.waitFor({ state: 'visible', timeout: 20_000 });
  await secondStop.waitFor({ state: 'visible', timeout: 20_000 });
  const firstItemId = await firstStop.locator('.canvasActivity').getAttribute('data-item-id');
  const secondItemId = await secondStop.locator('.canvasActivity').getAttribute('data-item-id');
  const timeNodeFor = itemId => session.frame.locator(`.timeBlock[data-item-id="${itemId}"]`);
  await session.frame.locator('.tripMapRail .leaflet-marker-icon').first().waitFor({ state: 'visible', timeout: 20_000 });
  await session.frame.locator('.finalPlanPanel h2').waitFor({ state: 'visible', timeout: 20_000 });

  // Verify Global Visual Foundation, Typography, Fonts, and Map Visual System.
  const visualFoundation = await session.frame.locator('body').evaluate(async () => {
    await document.fonts.ready;
    const loadedFamilies = [...new Set([...document.fonts].filter(font => font.status === 'loaded').map(font => font.family.replace(/^"|"$/g, '')))];
    const header = document.querySelector('.tripUnifiedHeader');
    const navLink = document.querySelector('.tripUnifiedTabs a.active') || document.querySelector('.tripUnifiedTabs a');
    const tripPage = document.querySelector('.tripPage');
    const dayTitle = document.querySelector('.canvasDay .dayHeaderMain h2');
    const activityTitle = document.querySelector('.canvasTitleLine h3');
    const timeInput = document.querySelector('.timeEditButton, .activityStartTime');
    const heroTitle = document.querySelector('.planSummaryIntro h1');
    const tilePane = document.querySelector('.tripLeafletMap.realMap .leaflet-tile-pane');
    const day3MarkerSpan = document.querySelector('.tripLeafletMap .leafletTripMarker.day2 span');
    const firstStopRect = document.querySelector('.canvasStop')?.getBoundingClientRect();
    return {
      loadedFamilies,
      dmSansLoaded: document.fonts.check('700 16px "DM Sans"') || loadedFamilies.includes('DM Sans'),
      instrumentSerifLoaded: document.fonts.check('400 32px "Instrument Serif"') || loadedFamilies.includes('Instrument Serif'),
      navBg: header ? getComputedStyle(header).backgroundColor : null,
      navColor: navLink ? getComputedStyle(navLink).color : null,
      canvasBg: tripPage ? getComputedStyle(tripPage).backgroundColor : null,
      dayTitleFont: dayTitle ? getComputedStyle(dayTitle).fontFamily : null,
      dayTitleWeight: dayTitle ? getComputedStyle(dayTitle).fontWeight : null,
      activityTitleFont: activityTitle ? getComputedStyle(activityTitle).fontFamily : null,
      activityTitleWeight: activityTitle ? getComputedStyle(activityTitle).fontWeight : null,
      timeFont: timeInput ? getComputedStyle(timeInput).fontFamily : null,
      timeWeight: timeInput ? getComputedStyle(timeInput).fontWeight : null,
      heroTitleFont: heroTitle ? getComputedStyle(heroTitle).fontFamily : null,
      tileFilter: tilePane ? getComputedStyle(tilePane).filter : null,
      day3MarkerBg: day3MarkerSpan ? getComputedStyle(day3MarkerSpan).backgroundColor : null,
      firstStopTop: firstStopRect ? Math.round(firstStopRect.top) : null,
    };
  });
  evidence.push({ visualFoundation });
  assert.equal(visualFoundation.navBg, 'rgb(57, 120, 141)', 'Glacier Navigation #39788D must be applied globally');
  assert.equal(visualFoundation.navColor, 'rgb(255, 255, 255)', 'Navigation text must be white');
  assert.equal(visualFoundation.canvasBg, 'rgb(241, 244, 245)', 'Canvas background must be #F1F4F5');
  assert.match(visualFoundation.dayTitleFont || '', /DM Sans/i, 'Day Title must use DM Sans');
  assert.equal(visualFoundation.dayTitleWeight, '700', 'Day Title must be Bold 700');
  assert.match(visualFoundation.activityTitleFont || '', /DM Sans/i, 'Activity Title must use DM Sans');
  assert.equal(visualFoundation.activityTitleWeight, '600', 'Activity Title must be Semibold 600');
  assert.match(visualFoundation.timeFont || '', /DM Sans/i, 'Time must use DM Sans');
  assert.equal(visualFoundation.timeWeight, '700', 'Time must be Bold 700');
  assert.match(visualFoundation.heroTitleFont || '', /Instrument Serif/i, 'Trip Display Title must use Instrument Serif');
  assert.equal(visualFoundation.tileFilter, 'none', 'Map tiles must not use destructive grayscale filters');
  assert.equal(visualFoundation.day3MarkerBg, 'rgb(163, 97, 73)', 'Day 3 map marker must use high-contrast #A36149 against white text');

  // Clean scrollTop=0 screenshots across Desktop 1440, Desktop 1920, Laptop 1280, and Expanded Day Canvas.
  await session.page.setViewportSize({ width: 1440, height: 900 });
  await session.frame.locator('body').evaluate(() => { window.scrollTo(0, 0); });
  await firstViewport.evaluate(node => { node.scrollTop = 0; });
  await sleep(250);
  const aboveFoldTop = await firstStop.evaluate(node => Math.round(node.getBoundingClientRect().top));
  assert.ok(aboveFoldTop < 760, `Day Canvas first stop must be visible at scrollTop=0 on 1440x900 (top=${aboveFoldTop})`);
  const desktop1440 = await capture(session.page, 'desktop-1440-top.png');

  await session.page.setViewportSize({ width: 1920, height: 1080 });
  await session.frame.locator('body').evaluate(() => { window.scrollTo(0, 0); });
  await sleep(200);
  const desktop1920 = await capture(session.page, 'desktop-1920-top.png');

  await session.page.setViewportSize({ width: 1280, height: 800 });
  await session.frame.locator('body').evaluate(() => { window.scrollTo(0, 0); });
  await sleep(200);
  const laptop1280 = await capture(session.page, 'laptop-1280-top.png');

  await session.page.setViewportSize({ width: 1440, height: 1080 });
  await session.frame.locator('body').evaluate(() => { window.scrollTo(0, 0); });
  await sleep(200);
  const expandedDayCanvas = await capture(session.page, 'day-canvas-expanded.png', { fullPage: true });

  // Final Plan Approval: verify default collapsed state, expanded roster, and accessibility when Drawer is open.
  const detailsToggle = session.frame.locator('.finalPlanDetailsToggle');
  await detailsToggle.waitFor({ state: 'visible', timeout: 10_000 });
  assert.equal(await detailsToggle.getAttribute('aria-expanded'), 'false', 'Final Plan Approval must start compact/collapsed');
  assert.equal(await session.frame.locator('.finalPlanRoster').count(), 0, 'Roster must be hidden while collapsed');
  const finalPlanCollapsed = await capture(session.page, 'final-plan-collapsed.png');
  await detailsToggle.click();
  assert.equal(await detailsToggle.getAttribute('aria-expanded'), 'true', 'Final Plan Approval must expand on toggle');
  await session.frame.locator('.finalPlanRoster li').first().waitFor({ state: 'visible', timeout: 5_000 });
  const finalPlanExpanded = await capture(session.page, 'final-plan-expanded.png');
  await detailsToggle.click();
  assert.equal(await detailsToggle.getAttribute('aria-expanded'), 'false');

  // Selected Activity & Map Marker synchronization.
  const firstActivity = firstStop.locator('.canvasActivity');
  await firstActivity.click({ position: { x: 80, y: 18 } });
  await session.frame.locator('.tripMapRail .leafletTripMarker.selected').waitFor({ state: 'visible', timeout: 10_000 });
  const selectedActivityMapSync = await capture(session.page, 'selected-activity-map-sync.png');

  // Assistant Drawer open: verify Delete chat is in header, Composer has zero clipping, and Final Plan Approval remains accessible.
  await session.frame.getByRole('button', { name: 'Ask Cadensy about this trip', exact: true }).click();
  await session.frame.locator('.assistantDrawer').waitFor({ state: 'visible', timeout: 10_000 });
  await session.frame.locator('.planAssistantRail .finalPlanPanel').waitFor({ state: 'visible', timeout: 10_000 });
  const drawerLayout = await session.frame.locator('.assistantDrawer').evaluate(drawer => {
    const deleteInHeader = Boolean(drawer.querySelector('header .drawerDeleteBtn'));
    const deleteInComposer = Boolean(drawer.querySelector('.drawerComposer [aria-label*="Delete"]'));
    const composer = drawer.querySelector('.drawerComposer');
    const drawerRect = drawer.getBoundingClientRect();
    const composerOverflow = composer ? composer.scrollWidth > composer.clientWidth + 1 : false;
    const sendBtn = composer?.querySelector('.drawerSendBtn');
    const sendClipped = sendBtn ? sendBtn.getBoundingClientRect().right > drawerRect.right + 1 : false;
    return { deleteInHeader, deleteInComposer, composerOverflow, sendClipped };
  });
  assert.equal(drawerLayout.deleteInHeader, true, 'Delete chat button must live in Drawer Header');
  assert.equal(drawerLayout.deleteInComposer, false, 'Delete chat button must not clutter Drawer Composer');
  assert.equal(drawerLayout.composerOverflow, false, 'Drawer Composer must not overflow horizontally');
  assert.equal(drawerLayout.sendClipped, false, 'Drawer Send button must not clip outside Drawer');
  const assistantDrawerOpen = await capture(session.page, 'assistant-drawer-open.png');
  await session.frame.locator('.assistantDrawer > header > button').click();
  await session.frame.locator('.tripMapRail .tripLeafletMap').waitFor({ state: 'visible', timeout: 10_000 });

  // Time and Activity card identities render in separate independently ordered lanes.
  const timeline = await firstViewport.evaluate(node => {
    const timeLane = node.querySelector('.timeCardLane');
    const activityLane = node.querySelector('.activityCardLane');
    const time = timeLane?.querySelector('.timeBlock');
    const activity = activityLane?.querySelector('.canvasActivity');
    return {
      separateLanes: Boolean(timeLane && activityLane && timeLane !== activityLane),
      stableTimeCardId: time?.closest('.independentTimeCard')?.dataset.cardId || null,
      stableActivityCardId: activity?.dataset.cardId || null,
      timeHeight: time?.getBoundingClientRect().height || 0,
      activityHeight: activity?.getBoundingClientRect().height || 0,
    };
  });
  assert.equal(timeline.separateLanes, true, 'TimeCard and ActivityCard must have separate lane containers');
  assert.equal(timeline.stableTimeCardId, await firstViewport.locator('.independentTimeCard').first().getAttribute('data-time-card-id'));
  assert.equal(timeline.stableActivityCardId, firstItemId);
  assert.ok(timeline.timeHeight > 0 && timeline.activityHeight > 0, 'both independent card lanes must render visible cards');

  // Time Node Selection, Time Editing, and Time Dragging remain separate
  // interactions. The exposed input owns editing; the circular ring owns
  // selection; only the dedicated handle begins a drag.
  const firstTimeNode = timeNodeFor(firstItemId);
  const secondTimeNode = timeNodeFor(secondItemId);
  const selectionPosition = await firstTimeNode.evaluate(node => {
    const input = node.querySelector('.activityStartTime')?.getBoundingClientRect();
    const rect = node.getBoundingClientRect();
    return {
      x: Math.max(4, Math.floor((input?.left || rect.left) - rect.left - 5)),
      y: Math.floor(rect.height / 2),
    };
  });
  await firstTimeNode.click({ position: selectionPosition });
  assert.equal(await firstTimeNode.evaluate(node => node.classList.contains('isSelected')), true, 'clicking the visible time-node ring must select its time block');
  await secondTimeNode.click({ modifiers: ['Control'], position: selectionPosition });
  assert.equal(await secondTimeNode.evaluate(node => node.classList.contains('isSelected')), true, 'Ctrl-clicking a second time-node ring must add it to the time selection');
  await session.frame.locator('body').press('Escape');
  assert.equal(await session.frame.locator('.timeBlock.isSelected').count(), 0, 'Escape must clear time-node selection before a standalone drag');

  const timeEditControl = firstTimeNode.locator('.timeEditButton');
  const timeEditControlPresentation = await timeEditControl.evaluate(node => {
    const style = getComputedStyle(node);
    const rect = node.getBoundingClientRect();
    return { opacity: style.opacity, width: rect.width, height: rect.height };
  });
  assert.equal(timeEditControlPresentation.opacity, '1', 'time editing entry point must be visible, not an invisible click overlay');
  assert.ok(timeEditControlPresentation.width > 30 && timeEditControlPresentation.height > 16, 'time editing entry point must provide a real target');
  await timeEditControl.click();
  const visibleTimeEditor = firstTimeNode.locator('.activityStartTime');
  await visibleTimeEditor.waitFor({ state: 'visible' });
  const timeEditorPresentation = await visibleTimeEditor.evaluate(node => {
    const style = getComputedStyle(node);
    const rect = node.getBoundingClientRect();
    return { opacity: style.opacity, width: rect.width, height: rect.height, pointerEvents: style.pointerEvents };
  });
  assert.equal(timeEditorPresentation.opacity, '1', 'opened time editing control must be visible');
  assert.ok(timeEditorPresentation.width > 40 && timeEditorPresentation.height > 20, 'time editing control must provide a real focusable target');
  await visibleTimeEditor.focus();
  assert.equal(await visibleTimeEditor.evaluate(node => document.activeElement === node), true, 'time editing must focus the native time control');

  // The retired combined Pointer Runtime is selection-only. Dedicated Pragmatic
  // and touch acceptance below exercise actual independent semantic card moves.
  const directWritesBeforePointerChecks = session.calls.filter(call => call.method === 'POST' && call.url.includes('/direct-edits')).length;
  const selectionBeforeNative = await session.frame.locator('body').evaluate(() => ({
    selectedBlocks: [...document.querySelectorAll('[data-canvas-block].isSelected')].map(n => n.dataset.canvasBlock + ':' + n.dataset.itemId),
    mapFocused: document.querySelector('.canvasActivity.isMapSelected')?.dataset.itemId || null,
  }));
  const title = session.frame.locator('.canvasActivity h3').nth(1);
  const titleBox = await title.boundingBox();
  assert.ok(titleBox);
  await session.page.mouse.move(titleBox.x + titleBox.width - 2, titleBox.y + titleBox.height / 2);
  await session.page.mouse.down();
  await session.page.mouse.move(titleBox.x + 2, titleBox.y + titleBox.height / 2, { steps: 4 });
  await session.page.mouse.up();
  const nativeSelection = await title.evaluate(() => window.getSelection()?.toString() || '');
  assert.ok(nativeSelection.trim().length > 0, 'card title must retain native text selection');
  const selectionAfterNative = await session.frame.locator('body').evaluate(() => ({
    selectedBlocks: [...document.querySelectorAll('[data-canvas-block].isSelected')].map(n => n.dataset.canvasBlock + ':' + n.dataset.itemId),
    mapFocused: document.querySelector('.canvasActivity.isMapSelected')?.dataset.itemId || null,
  }));
  assert.deepEqual(selectionAfterNative, selectionBeforeNative, 'native text selection must not change Canvas selection or Map focus');
  assert.equal(session.calls.filter(call => call.method === 'POST' && call.url.includes('/direct-edits')).length, directWritesBeforePointerChecks, 'card text selection must not write');

  const vpBox = await firstViewport.boundingBox();
  const secondStopBox = await session.frame.locator('.canvasStop').nth(1).boundingBox();
  assert.ok(vpBox && secondStopBox);
  await session.page.mouse.move(vpBox.x + 6, vpBox.y + 8);
  await session.page.mouse.down();
  await session.page.mouse.move(vpBox.x + 220, secondStopBox.y + 40, { steps: 6 });
  await session.frame.locator('.marqueeBox').waitFor({ state: 'visible', timeout: 5_000 });
  await session.page.mouse.up();
  await session.frame.locator('.marqueeBox').waitFor({ state: 'hidden', timeout: 5_000 });
  const marqueeSelectedCount = await session.frame.locator('[data-canvas-block].isSelected').count();
  assert.ok(marqueeSelectedCount >= 2, 'marquee selection must select multiple blocks');
  assert.equal(session.calls.filter(call => call.method === 'POST' && call.url.includes('/direct-edits')).length, directWritesBeforePointerChecks, 'marquee selection must not enter Direct Edit');

  // 10. The itinerary uses the document scroll owner across days.
  await session.page.setViewportSize({ width: 1440, height: 640 })
  const scrollTargetViewport = session.frame.locator('.dayCanvasViewport').first()
  await scrollTargetViewport.evaluate(node => node.scrollIntoView({ block: 'center' }))
  const internalScroll = await scrollTargetViewport.evaluate(node => ({
    day: node.scrollTop, document: window.scrollY, overflow: getComputedStyle(node).overflowY,
  }))
  assert.notEqual(internalScroll.overflow, 'auto', 'days must not own vertical scrolling')
  const scrollBox = await scrollTargetViewport.boundingBox()
  assert.ok(scrollBox)
  await session.page.mouse.move(scrollBox.x + scrollBox.width / 2, Math.min(550, scrollBox.y + 100))
  await session.page.mouse.wheel(0, 240)
  await sleep(200)
  const scrolled = await scrollTargetViewport.evaluate(node => ({ day: node.scrollTop, document: window.scrollY }))
  assert.ok(scrolled.document > internalScroll.document, 'wheel must scroll the itinerary document')
  assert.equal(scrolled.day, internalScroll.day, 'day must not scroll independently')

  // 11. Keyboard time edit hits authoritative API and advances revision.
  await session.page.setViewportSize({ width: 1440, height: 1080 });
  await sleep(150);
  const planBeforeKeyboard = await fetchCurrentPlan(session);
  const keyboardTimeStop = session.frame.locator('.canvasStop').first();
  const keyboardItemId = await keyboardTimeStop.locator('.canvasActivity').getAttribute('data-item-id');
  const keyboardTimeCard = timeNodeFor(keyboardItemId);
  await keyboardTimeCard.locator('.timeEditButton').click();
  const keyboardTime = keyboardTimeCard.locator('.activityStartTime');
  await keyboardTime.focus();
  const keyboardWrite = session.page.waitForResponse(response => response.request().method() === 'POST' && response.url().includes('/direct-edits'));
  await keyboardTime.press('ArrowDown');
  assert.equal((await keyboardWrite).status(), 200);
  await sleep(700);
  const planAfterKeyboard = await fetchCurrentPlan(session);
  assert.equal(planAfterKeyboard.revision, planBeforeKeyboard.revision + 1, 'keyboard edit must advance authoritative plan revision');

  // 12. Mobile 390px in a dedicated touch-enabled Chromium context (distinct from desktop mouse evidence).
  const mobile = await login(browser, fixture.organizer, {
    viewport: { width: 390, height: 844 },
    hasTouch: true,
    isMobile: true,
  });
  await openPlanCanvas(mobile);
  await mobile.frame.locator('body').evaluate(() => { window.scrollTo(0, 0); });
  await sleep(250);
  const mobileLayout = await mobile.frame.locator('body').evaluate(() => {
    const selectors = ['body', '.tripUnifiedHeader', '.planIdentityShell', '.dayCanvasViewport', '.canvasRow', '.timeBlock', '.canvasActivity', '.canvasFacts'];
    const overflows = selectors.flatMap(selector => {
      const node = document.querySelector(selector);
      if (!node) return [];
      return node.scrollWidth > node.clientWidth + 1 ? [{ selector, scrollWidth: node.scrollWidth, clientWidth: node.clientWidth }] : [];
    });
    const laneRoot = document.querySelector('[data-independent-card-lanes]');
    const timeLane = laneRoot?.querySelector('.timeCardLane');
    const activityLane = laneRoot?.querySelector('.activityCardLane');
    const timeRect = timeLane?.querySelector('.timeBlock')?.getBoundingClientRect();
    const activityRect = activityLane?.querySelector('.canvasActivity')?.getBoundingClientRect();
    const clippedControls = [...(laneRoot?.querySelectorAll('button, input, select') || [])]
      .filter(el => {
        const rect = el.getBoundingClientRect();
        return rect.width > 0 && (rect.right > window.innerWidth + 1 || rect.left < -1);
      })
      .map(el => ({ tag: el.tagName, label: el.getAttribute('aria-label') || el.textContent?.trim(), right: Math.round(el.getBoundingClientRect().right) }));
    return {
      overflows,
      clippedControls,
      lanesIndependent: Boolean(timeLane && activityLane && timeLane !== activityLane),
      timeRect: timeRect ? { left: Math.round(timeRect.left), right: Math.round(timeRect.right), top: Math.round(timeRect.top), bottom: Math.round(timeRect.bottom) } : null,
      activityRect: activityRect ? { left: Math.round(activityRect.left), right: Math.round(activityRect.right), top: Math.round(activityRect.top), bottom: Math.round(activityRect.bottom) } : null,
    };
  });
  evidence.push({ mobileLayout });
  assert.deepEqual(mobileLayout.overflows, [], `mobile 390px containers must not overflow horizontally: ${JSON.stringify(mobileLayout.overflows)}`);
  assert.deepEqual(mobileLayout.clippedControls, [], `mobile 390px controls must stay within viewport: ${JSON.stringify(mobileLayout.clippedControls)}`);
  assert.equal(mobileLayout.lanesIndependent, true, 'mobile 390px keeps separately rendered TimeCard and ActivityCard lanes');

  const mobileHeaderShot = await capture(mobile.page, 'mobile-390-header.png');
  // Verify Invite tab in mobile horizontal nav can scroll completely into view without page overflow.
  const mobileInviteScroll = await mobile.frame.locator('.tripUnifiedTabs').evaluate(nav => {
    const invite = [...nav.querySelectorAll('a')].find(link => link.textContent?.trim() === 'Invite');
    if (!invite) return { found: false };
    invite.scrollIntoView({ inline: 'end', block: 'nearest' });
    const navRect = nav.getBoundingClientRect();
    const inviteRect = invite.getBoundingClientRect();
    const pageOverflow = document.body.scrollWidth > document.body.clientWidth + 1;
    nav.scrollLeft = 0;
    return {
      found: true,
      fullyVisible: inviteRect.left >= navRect.left - 1 && inviteRect.right <= navRect.right + 1,
      pageOverflow,
    };
  });
  assert.equal(mobileInviteScroll.found, true, 'Invite tab must exist in mobile nav');
  assert.equal(mobileInviteScroll.fullyVisible, true, 'Invite tab must scroll completely into view on 390px');
  assert.equal(mobileInviteScroll.pageOverflow, false, 'scrolling mobile nav must not introduce page overflow');
  await mobile.frame.locator('.canvasStop').first().scrollIntoViewIfNeeded();
  await sleep(200);
  const mobileActivityShot = await capture(mobile.page, 'mobile-390-activity-block.png');

  // Chromium CDP touch input validates the custom long-press adapter and its
  // semantic Card Operations route. This is simulated input, not handset evidence.
  await mobile.page.setViewportSize({ width: 390, height: 640 });
  const touchPlan = await fetchCurrentPlan(mobile);
  const touchWorkspace = await browserApi(mobile, `/api/plans/${touchPlan.planId}/workspace`);
  assert.equal(touchWorkspace.response.status, 200);
  const touchLanes = new Map();
  for (const card of touchWorkspace.body.time_cards || []) {
    const cards = touchLanes.get(card.day_date) || [];
    cards.push(card);
    touchLanes.set(card.day_date, cards);
  }
  const touchLane = [...touchLanes].find(([, cards]) => cards.length >= 2);
  assert.ok(touchLane, 'touch acceptance needs two independent TimeCards in one lane');
  const [touchDate, touchCards] = touchLane;
  const orderedTouchCards = [...touchCards].sort((a, b) => a.position_key < b.position_key ? -1 : a.position_key > b.position_key ? 1 : 0);
  const touchSource = orderedTouchCards.at(-1);
  const touchTarget = orderedTouchCards[0];
  const touchDayHead = mobile.frame.locator(`button.accordionHead[data-day-date="${touchDate}"]`);
  if (await touchDayHead.getAttribute('aria-expanded') !== 'true') await touchDayHead.click();
  const touchSourceHandle = mobile.frame.locator(`[data-cw-card-id="${touchSource.id}"] [data-cw-draggable]`);
  const touchTargetCard = mobile.frame.locator(`[data-cw-card-id="${touchTarget.id}"]`);
  await touchSourceHandle.scrollIntoViewIfNeeded();
  await touchTargetCard.evaluate(node => node.scrollIntoView({ block: 'center' }));

  const mobileWrites = () => mobile.calls.filter(call => call.method === 'POST' && call.url.includes('/card-operations'));
  const postsBeforeTouchCancel = mobileWrites().length;
  await touchSourceHandle.scrollIntoViewIfNeeded()
  const touchScrollBefore = await mobile.frame.locator('body').evaluate(() => ({ y: window.scrollY, height: window.innerHeight }))
  const gesture = await beginTouchDrag(mobile, touchSourceHandle)
  await gesture.cdp.send('Input.dispatchTouchEvent', {
    type: 'touchMove',
    touchPoints: [{ x: gesture.startX, y: Math.round(frameBox.y + touchScrollBefore.height - 20), id: 1 }],
  })
  await sleep(700)
  const touchScrollAfter = await mobile.frame.locator('body').evaluate(() => window.scrollY)
  await gesture.cdp.send('Input.dispatchTouchEvent', { type: 'touchCancel', touchPoints: [] })
  await gesture.cdp.detach()
  await mobile.frame.locator('.itineraryCanvas.isDragging').waitFor({ state: 'hidden', timeout: 5_000 })
  assert.ok(touchScrollAfter > touchScrollBefore.y, 'touch edge scroll must advance the itinerary')
  assert.equal(mobileWrites().length, postsBeforeTouchCancel, 'touch cancellation after auto-scroll must not submit a mutation')

  const directWritesBeforeTouch = mobile.calls.filter(call => call.method === 'POST' && call.url.includes('/direct-edits')).length;
  const touchMoveResponsePromise = mobile.page.waitForResponse(response => response.request().method() === 'POST' && response.url().includes('/card-operations'), { timeout: 8_000 }).catch(() => null);
  let mobileTouchShot = null;
  await dispatchTouchDrag(mobile, touchSourceHandle, touchTargetCard, {
    onOverlayVisible: async () => {
      await mobile.frame.locator(`[data-cw-card-id="${touchSource.id}"].isSource`).waitFor({ state: 'visible', timeout: 5_000 });
      mobileTouchShot = await capture(mobile.page, 'mobile-390-touch-drag.png');
    },
  });
  const touchMoveResponse = await touchMoveResponsePromise;
  if (!touchMoveResponse) {
    throw new Error(`long-press touch release did not send Card Operations; requests=${JSON.stringify(mobile.calls.filter(call => call.url.includes('/card-operations')).slice(-4))} errors=${JSON.stringify(mobile.pageErrors)}`);
  }
  assert.equal(touchMoveResponse.status(), 200, 'mobile touch move must commit through semantic Card Operations');
  const touchRequest = JSON.parse(touchMoveResponse.request().postData() || '{}');
  assert.deepEqual(touchRequest.operations.map(operation => operation.action), ['move_time_card']);
  assert.equal(touchRequest.operations[0].card_id, touchSource.id);
  assert.equal(mobile.calls.filter(call => call.method === 'POST' && call.url.includes('/direct-edits')).length, directWritesBeforeTouch, 'touch card movement must never call legacy Direct Edit');
  const touchAfterWorkspace = await browserApi(mobile, `/api/plans/${touchPlan.planId}/workspace`);
  assert.equal(touchAfterWorkspace.response.status, 200);
  const touchAfterLane = touchAfterWorkspace.body.time_cards.filter(card => card.day_date === touchDate)
    .sort((a, b) => a.position_key < b.position_key ? -1 : a.position_key > b.position_key ? 1 : 0);
  assert.equal(touchAfterLane[0].id, touchSource.id, 'touch release must persist the independent TimeCard at the selected rank');
  assert.equal(touchAfterWorkspace.body.activity_cards.length, touchWorkspace.body.activity_cards.length, 'TimeCard touch movement must not mutate ActivityCards');
  assert.deepEqual(mobile.pageErrors, [], 'mobile Chromium touch session must emit zero page errors');
  await mobile.context.close();
  await mobile.context.close();

  // Exercise actual unmatched cards through the semantic API and verify that
  // query refresh preserves existing React card nodes by their own IDs.
  const closeoutPlan = await fetchCurrentPlan(session);
  const workspaceBeforeLanes = await browserApi(session, `/api/plans/${closeoutPlan.planId}/workspace`);
  assert.equal(workspaceBeforeLanes.response.status, 200);
  const renderedDay = await session.frame.locator('.dayCanvasViewport').evaluateAll(nodes => {
    const node = nodes.find(day => day.querySelector('.independentCardLanes'));
    if (!node) return null;
    return {
      dayDate: node.dataset.dayDate,
      timeCardIds: [...node.querySelectorAll('.timeCardLane .independentTimeCard')].map(card => card.dataset.timeCardId),
      activityCardIds: [...node.querySelectorAll('.activityCardLane .canvasActivity')].map(card => card.dataset.cardId),
    };
  });
  assert.ok(renderedDay?.dayDate, 'Canvas must render a day with independent card lanes');
  const expectedTimeIds = (workspaceBeforeLanes.body.time_cards || [])
    .filter(card => card.day_date === renderedDay.dayDate)
    .sort((left, right) => left.position_key < right.position_key ? -1 : left.position_key > right.position_key ? 1 : left.id < right.id ? -1 : left.id > right.id ? 1 : 0)
    .map(card => card.id);
  const expectedActivityIds = (workspaceBeforeLanes.body.activity_cards || [])
    .filter(card => card.day_date === renderedDay.dayDate)
    .sort((left, right) => left.position_key < right.position_key ? -1 : left.position_key > right.position_key ? 1 : left.id < right.id ? -1 : left.id > right.id ? 1 : 0)
    .map(card => card.id);
  assert.deepEqual(renderedDay.timeCardIds, expectedTimeIds, 'TimeCard DOM order must match native PostgreSQL C-collation key order');
  assert.deepEqual(renderedDay.activityCardIds, expectedActivityIds, 'ActivityCard DOM order must match native PostgreSQL C-collation key order');
  const laneCounts = new Map();
  for (const card of workspaceBeforeLanes.body.time_cards || []) {
    const counts = laneCounts.get(card.day_date) || { times: 0, activities: 0 };
    counts.times += 1;
    laneCounts.set(card.day_date, counts);
  }
  for (const card of workspaceBeforeLanes.body.activity_cards || []) {
    const counts = laneCounts.get(card.day_date) || { times: 0, activities: 0 };
    counts.activities += 1;
    laneCounts.set(card.day_date, counts);
  }
  const balancedDates = [...laneCounts].filter(([, counts]) => counts.times === counts.activities).map(([date]) => date);
  assert.ok(balancedDates.length >= 2, 'browser fixture needs two dates with balanced lanes for isolated unmatched-card checks');
  const stableTimeNode = await session.frame.locator('.independentTimeCard').first().elementHandle();
  const stableActivityNode = await session.frame.locator('.canvasActivity').first().elementHandle();
  const unmatchedActivityResponse = await api(session.token, `/api/plans/${closeoutPlan.planId}/card-operations`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Idempotency-Key': `cw03-unpaired-activity-${Date.now()}` },
    body: JSON.stringify({ operations: [{
      action: 'create_activity_card',
      day_date: balancedDates[0],
      title: 'CW-03 Unmatched Activity',
      place: 'CW-03 Unmatched Activity',
    }] }),
  });
  assert.equal(unmatchedActivityResponse.response.status, 200, `semantic API must accept the incomplete ActivityCard: ${JSON.stringify(unmatchedActivityResponse.body)}`);
  const unmatchedActivityId = unmatchedActivityResponse.body.results[0].card_id;
  const unmatchedActivityNode = session.frame.locator(`.canvasActivity[data-card-id="${unmatchedActivityId}"]`);
  await unmatchedActivityNode.waitFor({ state: 'visible', timeout: 10_000 });
  assert.equal(await unmatchedActivityNode.getAttribute('data-projected-time-card-id'), null);
  assert.equal(await unmatchedActivityNode.getByText('Activity has no paired time card.').count(), 0);
  const unmatchedActivityIssue = session.frame.locator(`.canvasStop:has([data-card-id="${unmatchedActivityId}"])`).getByText('Activity has no paired time card.');
  await session.frame.locator(`.canvasStop:has([data-card-id="${unmatchedActivityId}"])`).getByText('Schedule advisory', { exact: true }).click()
  await unmatchedActivityIssue.waitFor({ state: 'visible', timeout: 10_000 });
  assert.equal(await unmatchedActivityNode.getByText('00:00').count(), 0, 'an unpaired ActivityCard must not fabricate a midnight time');
  assert.equal(await stableTimeNode.evaluate(node => node.isConnected), true, 'an unrelated Query refresh must preserve the TimeCard React node');
  assert.equal(await stableActivityNode.evaluate(node => node.isConnected), true, 'an unrelated Query refresh must preserve the ActivityCard React node');

  const duplicateDate = balancedDates[1];
  const duplicateValue = workspaceBeforeLanes.body.time_cards.find(card => card.day_date === duplicateDate)?.time_value;
  assert.ok(duplicateValue != null, 'browser fixture needs a known time for duplicate-time evidence');
  const unmatchedTimeResponse = await api(session.token, `/api/plans/${closeoutPlan.planId}/card-operations`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Idempotency-Key': `cw03-unpaired-time-${Date.now()}` },
    body: JSON.stringify({ operations: [{ action: 'create_time_card', day_date: duplicateDate, time_value: duplicateValue }] }),
  });
  assert.equal(unmatchedTimeResponse.response.status, 200, 'semantic API must accept the unmatched duplicate TimeCard');
  const unmatchedTimeId = unmatchedTimeResponse.body.results[0].card_id;
  const unmatchedTimeNode = session.frame.locator(`.independentTimeCard[data-card-id="${unmatchedTimeId}"]`);
  await unmatchedTimeNode.waitFor({ state: 'visible', timeout: 10_000 });
  await unmatchedTimeNode.getByText('Time card has no paired activity.').waitFor({ state: 'visible', timeout: 10_000 });
  await unmatchedTimeNode.getByText('Another time card has this same time.').waitFor({ state: 'visible', timeout: 10_000 });
  assert.equal(await unmatchedTimeNode.getByText('Time card has no paired activity.').count(), 1);
  assert.equal(await unmatchedTimeNode.getByText('Another time card has this same time.').count(), 1);

  assert.deepEqual(session.pageErrors, [], 'desktop canvas session must emit zero page errors');

  const capturedShots = [
    desktop1440, desktop1920, laptop1280, expandedDayCanvas,
    selectedActivityMapSync, finalPlanCollapsed, finalPlanExpanded, assistantDrawerOpen,
    mobileHeaderShot, mobileActivityShot, mobileTouchShot,
  ].filter(Boolean);
  report('CANVAS-BROWSER', 'PASS', `visual foundation & typography, native text selection, marquee, independent day scroll, semantic keyboard edit, mobile 390px layout, and CDP-simulated long-press touch cancellation/auto-scroll/Card Operations move (${capturedShots.length} screenshots captured); physical handset NOT RUN`);
}

async function exercisePublicSignupToCreateTrip(browser) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  const pageErrors = [];
  page.on('pageerror', error => pageErrors.push(error.stack || error.message));
  const email = `public-signup-${Date.now()}@example.test`;

  await page.goto(web, { waitUntil: 'networkidle' });
  const createLink = page.getByRole('link', { name: /create a trip/i }).first();
  await createLink.click();
  await page.waitForURL(url => url.pathname === '/signup' && url.searchParams.get('next') === '/trip-app/index.html#/create', { timeout: 15_000 });
  await page.locator('#name').fill('Public Signup Organizer');
  await page.locator('#signup-email').fill(email);
  await page.locator('#signup-password').fill('PublicSignup123!');
  await page.locator('#confirm-password').fill('PublicSignup123!');
  await page.locator('.signup-consent input[type="checkbox"]').check();
  const registered = page.waitForResponse(response => response.request().method() === 'POST' && new URL(response.url()).pathname === '/api/auth/register');
  await page.getByRole('button', { name: /create account/i }).click();
  assert.equal((await registered).status(), 201, 'public signup must create an account');
  await page.waitForURL(url => url.pathname === '/trip-app/index.html' && url.hash === '#/create', { timeout: 20_000 });
  await page.getByRole('heading', { name: 'Create a trip' }).waitFor({ state: 'visible', timeout: 20_000 });
  assert.ok(await page.evaluate(() => localStorage.getItem('tripsync:authToken')), 'signup must persist the account session for the workspace');
  await capture(page, 'public-signup-create-trip.png');

  const createTrip = page.getByRole('button', { name: 'Create trip and continue' });
  await page.getByLabel('Trip name').fill('Public Signup Create Trip');
  await page.getByLabel('Destination').fill('Seattle, Washington');
  await page.getByLabel('Start date').fill('2027-07-10');
  await page.getByLabel('End date').fill('2027-07-13');
  await page.getByLabel('Expected group size').fill('4');
  const created = page.waitForResponse(response => response.request().method() === 'POST' && /^\/api\/trips\/?$/.test(new URL(response.url()).pathname));
  await createTrip.click();
  assert.ok([200, 201].includes((await created).status()), 'public signup Create trip must persist through the live API');
  await page.getByRole('heading', { name: 'My preferences' }).waitFor({ state: 'visible', timeout: 20_000 });
  await page.getByRole('link', { name: 'Invite people' }).click();
  await page.locator('.inviteManager').waitFor({ state: 'visible', timeout: 20_000 });
  await capture(page, 'public-signup-trip-created.png');
  assert.deepEqual(pageErrors, [], 'public signup-to-create-trip flow must emit zero page errors');
  await context.close();
  report('PUBLIC-SIGNUP-CREATE-TRIP', 'PASS', 'landing Create a trip, real registration, persisted session, workspace create form, and POST /api/trips completed in Chromium');
}

async function exerciseProductWideAcceptance(browser) {
  const desktop = await login(browser, fixture.organizer, { viewport: { width: 1440, height: 900 } });
  const verifyShell = async (session, label, headerSelector) => {
    const check = await session.frame.locator('body').evaluate(async (_body, sel) => {
      await document.fonts.ready;
      const header = document.querySelector(sel);
      const navBg = header ? getComputedStyle(header).backgroundColor : null;
      const overflow = document.body.scrollWidth > document.body.clientWidth + 1;
      const loadedFamilies = [...new Set([...document.fonts].filter(f => f.status === 'loaded').map(f => f.family.replace(/^"|"$/g, '')))];
      const unlabeledIconButtons = [...document.querySelectorAll('button')]
        .filter(btn => {
          const rect = btn.getBoundingClientRect();
          if (rect.width === 0 || rect.height === 0) return false;
          const text = (btn.textContent || '').trim();
          const aria = (btn.getAttribute('aria-label') || '').trim();
          return !text && !aria;
        }).length;
      return { navBg, overflow, loadedFamilies, unlabeledIconButtons };
    }, headerSelector);
    assert.equal(check.navBg, 'rgb(57, 120, 141)', `${label}: Glacier Navigation #39788D must be applied`);
    assert.equal(check.overflow, false, `${label}: must not overflow horizontally`);
    assert.ok(check.loadedFamilies.includes('DM Sans'), `${label}: DM Sans must be loaded`);
    assert.equal(check.unlabeledIconButtons, 0, `${label}: icon buttons must have accessible names`);
  };

  // 1. My Trips (Multi-trip Collection: real cover + Cartographic Placeholder + long name + 1440/1280)
  await desktop.frame.locator('.dashboardMasthead h1').waitFor({ state: 'visible', timeout: 20_000 });
  await desktop.frame.locator('.dashboardGrid .dashboardTripCard').first().waitFor({ state: 'visible', timeout: 15_000 });
  const collectionCount = await desktop.frame.locator('.dashboardGrid .dashboardTripCard').count();
  assert.ok(collectionCount >= 3, `My Trips must display multi-trip Collection grid (got ${collectionCount})`);
  const placeholderCount = await desktop.frame.locator('.dashboardGrid .cartographicPlaceholder').count();
  assert.ok(placeholderCount >= 2, `My Trips must render CartographicPlaceholder for trips without cover photos (got ${placeholderCount})`);
  await verifyShell(desktop, 'My Trips 1440', '.editorialNav');
  await capture(desktop.page, 'my-trips-1440.png');
  await desktop.page.setViewportSize({ width: 1280, height: 800 });
  await sleep(150);
  await verifyShell(desktop, 'My Trips 1280', '.editorialNav');
  await capture(desktop.page, 'my-trips-1280.png');
  await desktop.page.setViewportSize({ width: 1440, height: 900 });

  // 2. New Trip (Real validation + date selection + creation API + My Trips persistence)
  await desktop.frame.getByRole('link', { name: /new trip/i }).first().click();
  await desktop.frame.getByRole('heading', { name: 'Create a trip' }).waitFor({ state: 'visible', timeout: 15_000 });
  await verifyShell(desktop, 'New Trip 1440', '.editorialNav');
  const createBtn = desktop.frame.getByRole('button', { name: 'Create trip and continue' });
  await createBtn.click();
  await desktop.frame.getByText('Enter a trip name.').waitFor();
  await desktop.frame.getByLabel('Trip name').fill('Lisbon Coastal Design Week');
  await desktop.frame.getByLabel('Destination').fill('Lisbon, Portugal');
  await desktop.frame.getByLabel('Start date').fill('2027-07-10');
  await desktop.frame.getByLabel('End date').fill('2027-07-13');
  await desktop.frame.getByLabel('Expected group size').fill('4');
  await capture(desktop.page, 'new-trip-1440.png');
  await desktop.page.setViewportSize({ width: 1280, height: 800 });
  await sleep(120);
  await verifyShell(desktop, 'New Trip 1280', '.editorialNav');
  await capture(desktop.page, 'new-trip-1280.png');
  await desktop.page.setViewportSize({ width: 1440, height: 900 });
  const createTripResponse = desktop.page.waitForResponse(r => r.request().method() === 'POST' && /\/api\/trips\/?$/.test(new URL(r.url()).pathname));
  await createBtn.click();
  const createdStatus = (await createTripResponse).status();
  assert.ok([200, 201].includes(createdStatus), `POST /api/trips must succeed (got ${createdStatus})`);
  await desktop.frame.getByRole('heading', { name: 'My preferences' }).waitFor({ state: 'visible', timeout: 20_000 });
  await desktop.frame.getByRole('link', { name: 'Invite people' }).click();
  await desktop.frame.locator('.inviteManager').waitFor({ state: 'visible', timeout: 20_000 });
  await capture(desktop.page, 'new-trip-created-1440.png');

  // Return to My Trips, confirm new trip appears, then reopen Chicago fixture workspace
  await desktop.frame.getByRole('link', { name: /my trips/i }).first().click();
  await desktop.frame.getByText('Lisbon Coastal Design Week', { exact: false }).first().waitFor({ state: 'visible', timeout: 15_000 });
  await desktop.frame.getByText("Mia's 30th in Chicago", { exact: false }).first().click();
  await desktop.frame.getByRole('link', { name: 'Chat', exact: true }).waitFor({ state: 'visible', timeout: 20_000 });

  // 3. Chat (Send + reply + Delete chat enabled in header + 1440/1280)
  await desktop.frame.getByRole('link', { name: 'Chat', exact: true }).click();
  const chatInput = desktop.frame.getByPlaceholder('Message Cadensy...');
  await chatInput.waitFor({ state: 'visible', timeout: 15_000 });
  await verifyShell(desktop, 'Chat 1440', '.tripUnifiedHeader');
  await chatInput.fill('Quick visual unification check with a longer sentence to verify wrapping inside the focused conversation bubble.');
  await chatInput.press('Enter');
  await desktop.frame.getByText('E2E assistant completion: Quick visual unification check with a longer sentence to verify wrapping inside the focused conversation bubble.', { exact: true }).waitFor({ timeout: 20_000 });
  await desktop.frame.locator('button[aria-label="Delete personal Cadensy conversation"]:not(:disabled)').waitFor({ state: 'visible', timeout: 10_000 });
  await capture(desktop.page, 'chat-1440.png');
  await desktop.page.setViewportSize({ width: 1280, height: 800 });
  await sleep(120);
  await verifyShell(desktop, 'Chat 1280', '.tripUnifiedHeader');
  await capture(desktop.page, 'chat-1280.png');
  await desktop.page.setViewportSize({ width: 1440, height: 900 });

  // 4. Updates (Real notices + real open Change Request + truthful All/Change requests/Activity tabs + View activity)
  await desktop.frame.getByRole('link', { name: 'Updates', exact: true }).click();
  await desktop.frame.locator('.updatesFilterBar').waitFor({ state: 'visible', timeout: 15_000 });
  await verifyShell(desktop, 'Updates 1440', '.tripUnifiedHeader');
  await desktop.frame.getByText('Itinerary stop updated', { exact: true }).waitFor({ state: 'visible', timeout: 10_000 });
  await desktop.frame.getByText('Preference reminder', { exact: true }).waitFor({ state: 'visible', timeout: 10_000 });
  await desktop.frame.getByText('Could we shift this stop 30 minutes later so everyone arrives together?', { exact: true }).waitFor({ state: 'visible', timeout: 10_000 });
  await desktop.frame.getByRole('button', { name: 'Mark handled', exact: true }).first().waitFor({ state: 'visible', timeout: 10_000 });
  await capture(desktop.page, 'updates-1440.png');
  await desktop.frame.getByRole('tab', { name: 'Change requests', exact: true }).click();
  assert.equal(await desktop.frame.locator('.updatesFeedCard').count(), 0, 'Change requests view must focus on change requests');
  await desktop.frame.getByRole('tab', { name: /^Activity/, exact: false }).click();
  assert.equal(await desktop.frame.locator('.changeRequestList').count(), 0, 'Activity view must focus on update notices');
  await desktop.frame.getByRole('tab', { name: 'All', exact: true }).click();
  await desktop.page.setViewportSize({ width: 1280, height: 800 });
  await sleep(120);
  await verifyShell(desktop, 'Updates 1280', '.tripUnifiedHeader');
  await capture(desktop.page, 'updates-1280.png');
  await desktop.page.setViewportSize({ width: 1440, height: 900 });

  // Verify View activity navigation jumps to Plan
  await desktop.frame.getByRole('link', { name: 'View activity →', exact: true }).first().click();
  await desktop.frame.locator('.itineraryCanvas').waitFor({ state: 'visible', timeout: 15_000 });

  // 5. Preferences V2 Slice 2 (Experience cards + 3-cap + Currency switch confirm/cancel + Budget Guide & Sliders + Mandatory confirmation + reload persistence)
  await desktop.frame.getByRole('link', { name: 'Preferences', exact: true }).click();
  await desktop.frame.locator('.preferenceWrap').waitFor({ state: 'visible', timeout: 15_000 });
  await verifyShell(desktop, 'Preferences 1440', '.tripUnifiedHeader');
  // Seeded city (Chicago) renders compact experience cards + source-backed Budget Guide
  await desktop.frame.locator('.pe2ExpCard').first().waitFor({ state: 'visible', timeout: 10_000 });
  await desktop.frame.locator('.pe2GuideCard[data-guide-status="available"]').waitFor({ state: 'visible', timeout: 10_000 });
  // Clear any pre-seeded interests first, then exercise unified 3-interest cap & remove/re-pick
  while ((await desktop.frame.locator('.pe2PillRemove').count()) > 0) {
    await desktop.frame.locator('.pe2PillRemove').first().click();
  }
  const expCards = desktop.frame.locator('.pe2ExpCard');
  await expCards.nth(0).click();
  await expCards.nth(1).click();
  await expCards.nth(2).click();
  assert.equal(await expCards.nth(3).isDisabled(), true, '4th experience card must be disabled at 3-interest cap');
  await expCards.nth(2).click();
  assert.equal(await expCards.nth(3).isDisabled(), false, 'Removing one interest must re-enable unselected cards');
  await expCards.nth(3).click();
  // FE-04: Incomplete limited availability shows daily-only guide (never falls back to full trip days)
  await desktop.frame.getByText('Yes, all dates', { exact: true }).click();
  await desktop.frame.getByText('No, I have limited availability', { exact: true }).click();
  await desktop.frame.locator('.pe2GuideCard[data-guide-mode="daily_only"]').waitFor({ state: 'visible', timeout: 5_000 });
  await desktop.frame.getByText('Yes, all dates', { exact: true }).click();
  await desktop.frame.locator('.pe2GuideCard[data-guide-mode="total"]').waitFor({ state: 'visible', timeout: 5_000 });
  // FE-01 & FE-05: Invalid budget text blocks save; out-of-range exact amount is preserved; ideal > max rejected
  const idealInput = desktop.frame.locator('#pe2-ideal-budget');
  const maxInput = desktop.frame.locator('#pe2-max-budget');
  await idealInput.fill('12abc');
  await desktop.frame.getByRole('button', { name: 'Save preferences', exact: true }).click();
  await desktop.frame.getByText(/valid non-negative budget/i).waitFor({ state: 'visible', timeout: 5_000 });
  await idealInput.fill('900');
  await maxInput.fill('9999');
  await desktop.frame.locator('[data-testid="max-above-slider"]').waitFor({ state: 'visible', timeout: 5_000 });
  assert.equal(await maxInput.inputValue(), '9999', 'Out-of-range exact amount must be preserved');
  await maxInput.fill('500');
  await desktop.frame.getByRole('button', { name: 'Save preferences', exact: true }).click();
  await desktop.frame.getByText('Ideal budget must be less than or equal to the maximum budget.', { exact: true }).waitFor({ state: 'visible', timeout: 5_000 });
  // FE-06: Unresolved currency switch confirmation blocks save; cancel preserves amounts
  await desktop.frame.getByLabel('Budget currency').selectOption('CAD');
  await desktop.frame.locator('.pe2CurrencyConfirm').waitFor({ state: 'visible', timeout: 5_000 });
  await desktop.frame.getByRole('button', { name: 'Save preferences', exact: true }).click();
  await desktop.frame.getByRole('alert').filter({ hasText: /Confirm or cancel switching your budget currency/i }).waitFor({ state: 'visible', timeout: 5_000 });
  await desktop.frame.getByRole('button', { name: /^Keep / }).click();
  assert.equal(await idealInput.inputValue(), '900', 'Cancelling currency switch must preserve ideal budget');
  // Confirming switch clears amounts; then switch back to USD and enter valid decimal amount (FE-01)
  await desktop.frame.getByLabel('Budget currency').selectOption('CAD');
  await desktop.frame.getByRole('button', { name: 'Switch & clear amounts', exact: true }).click();
  assert.equal(await idealInput.inputValue(), '', 'Confirmed currency switch must clear ideal budget');
  await desktop.frame.getByLabel('Budget currency').selectOption('USD');
  await desktop.frame.locator('input[name="travelPace"][value="Relaxed"]').check();
  await desktop.frame.getByText('Yes, all dates', { exact: true }).click();
  await idealInput.fill('450.5');
  await maxInput.fill('750');
  // FE-06: Unresolved constraint draft blocks save; cancelling draft unblocks save
  await desktop.frame.getByText('I have specific requirements', { exact: true }).click();
  await desktop.frame.getByText('Private by default', { exact: true }).waitFor({ state: 'visible', timeout: 5_000 });
  await desktop.frame.locator('.needAdd').click();
  await desktop.frame.locator('.needPicker button').first().click();
  await desktop.frame.locator('.needDraft').waitFor({ state: 'visible', timeout: 5_000 });
  await desktop.frame.getByRole('button', { name: 'Save preferences', exact: true }).click();
  await desktop.frame.getByRole('alert').filter({ hasText: /Finish adding or cancel your in-progress requirement draft/i }).waitFor({ state: 'visible', timeout: 5_000 });
  await desktop.frame.locator('.needDraftActions').getByRole('button', { name: 'Cancel', exact: true }).click();
  await desktop.frame.getByText('No additional requirements', { exact: true }).click();
  await capture(desktop.page, 'preferences-1440.png');
  await desktop.page.setViewportSize({ width: 1280, height: 800 });
  await sleep(120);
  await verifyShell(desktop, 'Preferences 1280', '.tripUnifiedHeader');
  await capture(desktop.page, 'preferences-1280.png');
  // 390px mobile responsive & overflow check on Preferences V2
  await desktop.page.setViewportSize({ width: 390, height: 844 });
  await sleep(150);
  await verifyShell(desktop, 'Preferences 390', '.tripUnifiedHeader');
  await capture(desktop.page, 'preferences-390.png');
  await desktop.page.setViewportSize({ width: 1440, height: 900 });
  const prefSaveResponse = desktop.page.waitForResponse(r => ['PUT', 'POST'].includes(r.request().method()) && r.url().includes('/preferences'));
  await desktop.frame.getByRole('button', { name: 'Save preferences', exact: true }).click();
  assert.equal((await prefSaveResponse).status(), 200, 'Preferences save must return HTTP 200');
  await desktop.frame.locator('.itineraryCanvas').waitFor({ state: 'visible', timeout: 15_000 });

  // FE-02 Regression: Delay initial GET /preferences/me; verify form is non-editable/non-saveable during load,
  // hydrates saved budget + pace upon release, and editing only one interest preserves original budget & pace.
  let releaseDelayedPrefGet = null;
  const delayedPrefGate = new Promise(resolve => { releaseDelayedPrefGet = resolve; });
  let delayedPrefIntercepted = false;
  const delayRouteHandler = async route => {
    if (route.request().method() === 'GET' && !delayedPrefIntercepted) {
      delayedPrefIntercepted = true;
      await delayedPrefGate;
    }
    await route.continue();
  };
  await desktop.page.route('**/preferences/me', delayRouteHandler);
  await desktop.frame.getByRole('link', { name: 'Preferences', exact: true }).click();
  await desktop.frame.locator('.pe2FormFieldset[data-hydrated="false"]').waitFor({ state: 'visible', timeout: 10_000 });
  assert.equal(await desktop.frame.locator('#pe2-ideal-budget').isDisabled(), true, 'Budget input must be disabled during initial hydration');
  assert.equal(await desktop.frame.locator('.pe2ExpCard').first().isDisabled(), true, 'Experience cards must be disabled during initial hydration');
  assert.equal(await desktop.frame.locator('input[name="travelPace"][value="Relaxed"]').isDisabled(), true, 'Pace radios must be disabled during initial hydration');
  assert.equal(await desktop.frame.getByRole('button', { name: 'Save preferences', exact: true }).isDisabled(), true, 'Save must be disabled during initial hydration');
  releaseDelayedPrefGet();
  await desktop.frame.locator('.pe2FormFieldset[data-hydrated="true"]').waitFor({ state: 'visible', timeout: 10_000 });
  await desktop.page.unroute('**/preferences/me', delayRouteHandler);
  assert.equal(await desktop.frame.locator('#pe2-ideal-budget').inputValue(), '450.5', 'Saved decimal ideal budget must hydrate after delayed load');
  assert.equal(await desktop.frame.locator('#pe2-max-budget').inputValue(), '750', 'Saved max budget must hydrate after delayed load');
  assert.equal(await desktop.frame.locator('input[name="travelPace"][value="Relaxed"]').isChecked(), true, 'Saved travel pace must hydrate after delayed load');
  assert.equal(await desktop.frame.locator('.pe2SelectedPill').count(), 3, 'Saved 3 structured interests must hydrate after delayed load');
  // Modify ONLY one interest and save; verify original budget and pace remain unchanged.
  await desktop.frame.locator('.pe2PillRemove').first().click();
  await desktop.frame.locator('.pe2ExpCard[aria-pressed="false"]').first().click();
  const secondPrefSave = desktop.page.waitForResponse(r => r.request().method() === 'PUT' && r.url().includes('/preferences/me'));
  await desktop.frame.getByRole('button', { name: 'Save preferences', exact: true }).click();
  assert.equal((await secondPrefSave).status(), 200, 'Second preferences save after single-interest edit must return HTTP 200');
  await desktop.frame.locator('.itineraryCanvas').waitFor({ state: 'visible', timeout: 15_000 });
  await desktop.frame.getByRole('link', { name: 'Preferences', exact: true }).click();
  await desktop.frame.locator('.pe2FormFieldset[data-hydrated="true"]').waitFor({ state: 'visible', timeout: 15_000 });
  assert.equal(await desktop.frame.locator('#pe2-ideal-budget').inputValue(), '450.5', 'Original ideal budget must remain unchanged after single-interest edit');
  assert.equal(await desktop.frame.locator('#pe2-max-budget').inputValue(), '750', 'Original max budget must remain unchanged after single-interest edit');
  assert.equal(await desktop.frame.locator('input[name="travelPace"][value="Relaxed"]').isChecked(), true, 'Original travel pace must remain unchanged after single-interest edit');

  // 6. Members (Real roster + Remind + Organizer limits + 1440/1280)
  await desktop.frame.getByRole('link', { name: 'Members', exact: true }).click();
  await desktop.frame.locator('.memberStats').waitFor({ state: 'visible', timeout: 15_000 });
  await desktop.frame.getByText('What you cannot do here', { exact: true }).waitFor({ state: 'visible', timeout: 10_000 });
  await verifyShell(desktop, 'Members 1440', '.tripUnifiedHeader');
  await capture(desktop.page, 'members-1440.png');
  await desktop.page.setViewportSize({ width: 1280, height: 800 });
  await sleep(120);
  await verifyShell(desktop, 'Members 1280', '.tripUnifiedHeader');
  await capture(desktop.page, 'members-1280.png');
  await desktop.page.setViewportSize({ width: 1440, height: 900 });

  // 7. Invite (Generate real link + Copy + Guest Join in isolated context + 1440/1280)
  await desktop.frame.getByRole('link', { name: 'Invite', exact: true }).click();
  await desktop.frame.locator('.inviteManager').waitFor({ state: 'visible', timeout: 15_000 });
  await verifyShell(desktop, 'Invite 1440', '.tripUnifiedHeader');
  await desktop.frame.locator('.inviteLinkField').waitFor({ state: 'visible', timeout: 15_000 });
  let inviteUrl = '';
  for (let i = 0; i < 40; i += 1) {
    inviteUrl = (await desktop.frame.locator('.inviteLinkField').inputValue()).trim();
    if (/\/join\//.test(inviteUrl)) break;
    const genBtn = desktop.frame.getByRole('button', { name: '生成新链接', exact: true });
    if (i === 5 && await genBtn.count() && !(await genBtn.isDisabled())) {
      await genBtn.click();
    }
    await sleep(250);
  }
  assert.match(inviteUrl, /\/join\//, `Invite page must produce a real /join/ link (got ${inviteUrl})`);
  await capture(desktop.page, 'invite-1440.png');
  await desktop.page.setViewportSize({ width: 1280, height: 800 });
  await sleep(120);
  await verifyShell(desktop, 'Invite 1280', '.tripUnifiedHeader');
  await capture(desktop.page, 'invite-1280.png');
  await desktop.page.setViewportSize({ width: 1440, height: 900 });

  // Auxiliary surface: Account / Profile page
  await desktop.frame.getByRole('button', { name: 'Profile menu' }).click();
  await desktop.frame.locator('.profileMenuItem').first().click();
  await desktop.frame.locator('.accountShell').waitFor({ state: 'visible', timeout: 15_000 });
  await verifyShell(desktop, 'Account Profile 1440', '.editorialNav');

  // Guest Join Invite flow in isolated anonymous Chromium context
  const guestContext = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const guestPage = await guestContext.newPage();
  const guestErrors = [];
  guestPage.on('pageerror', err => guestErrors.push(err.stack || err.message));
  await guestPage.goto(inviteUrl, { waitUntil: 'domcontentloaded' });
  await guestPage.locator('.invitePanel').waitFor({ state: 'visible', timeout: 20_000 });
  await capture(guestPage, 'join-invite-1440.png');
  await guestPage.getByPlaceholder('Name shown in this trip').fill('Jordan Guest');
  await guestPage.getByRole('button', { name: 'Continue as guest', exact: true }).click();
  await guestPage.locator('.preferenceWrap, .itineraryCanvas').first().waitFor({ state: 'visible', timeout: 20_000 });
  assert.deepEqual(guestErrors, [], 'Guest Join Invite flow must emit zero page errors');
  await guestContext.close();

  // Participant permission check on Updates (sees own change request, cannot Mark handled)
  const participant = await login(browser, fixture.member, { viewport: { width: 1440, height: 900 } });
  await participant.frame.getByText("Mia's 30th in Chicago", { exact: false }).first().click();
  await participant.frame.getByRole('link', { name: 'Updates', exact: true }).click();
  await participant.frame.locator('.updatesFilterBar').waitFor({ state: 'visible', timeout: 15_000 });
  await participant.frame.getByText('Could we shift this stop 30 minutes later so everyone arrives together?', { exact: true }).waitFor({ state: 'visible', timeout: 10_000 });
  assert.equal(await participant.frame.getByRole('button', { name: 'Mark handled', exact: true }).count(), 0, 'Participant must not see Organizer-only Mark handled control');
  assert.deepEqual(participant.pageErrors, [], 'Participant Updates check must emit zero page errors');
  await participant.context.close();

  assert.deepEqual(desktop.pageErrors, [], 'product-wide desktop tour must emit zero page errors');
  await desktop.context.close();

  // Mobile 390px tour across all 7 pages (zero overflow + nav scroll end-fade clears Invite)
  const mobile = await login(browser, fixture.organizer, {
    viewport: { width: 390, height: 844 },
    hasTouch: true,
    isMobile: true,
  });
  await mobile.frame.locator('.dashboardMasthead h1').waitFor({ state: 'visible', timeout: 20_000 });
  await verifyShell(mobile, 'My Trips 390', '.editorialNav');
  await capture(mobile.page, 'my-trips-390.png');

  await mobile.frame.getByRole('link', { name: /new trip/i }).first().click();
  await mobile.frame.getByRole('heading', { name: 'Create a trip' }).waitFor({ state: 'visible', timeout: 15_000 });
  await verifyShell(mobile, 'New Trip 390', '.editorialNav');
  await capture(mobile.page, 'new-trip-390.png');

  await mobile.frame.getByRole('link', { name: /my trips/i }).first().click();
  await mobile.frame.getByText("Mia's 30th in Chicago", { exact: false }).first().click();
  await mobile.frame.getByRole('link', { name: 'Chat', exact: true }).waitFor({ state: 'visible', timeout: 20_000 });

  for (const [tabName, selector, shot] of [
    ['Chat', '.chatPanel', 'chat-390.png'],
    ['Updates', '.updatesFilterBar', 'updates-390.png'],
    ['Preferences', '.preferenceWrap', 'preferences-390.png'],
    ['Members', '.memberStats', 'members-390.png'],
    ['Invite', '.inviteManager', 'invite-390.png'],
  ]) {
    const link = mobile.frame.getByRole('link', { name: tabName, exact: true });
    await link.scrollIntoViewIfNeeded();
    await link.click();
    await mobile.frame.locator(selector).waitFor({ state: 'visible', timeout: 15_000 });
    await verifyShell(mobile, `${tabName} 390`, '.tripUnifiedHeader');
    if (tabName === 'Invite') {
      const fadeHiddenAtEnd = await mobile.frame.locator('.tripUnifiedTabsWrap').getAttribute('data-scroll-end');
      assert.equal(fadeHiddenAtEnd, 'true', 'right-edge scroll fade must hide when scrolled to Invite tab');
    }
    await capture(mobile.page, shot);
  }
  assert.deepEqual(mobile.pageErrors, [], 'product-wide mobile tour must emit zero page errors');
  await mobile.context.close();
  report('PRODUCT-WIDE-BROWSER', 'PASS', 'My Trips multi-trip Collection & Cartographic Placeholder, New Trip creation, Chat, Updates truthful filters & permissions, Preferences validation & persistence, Members, Invite & Guest Join, Account auxiliary page verified across 1440px, 1280px, and 390px');
}

async function exerciseAs03TargetedBrowserAcceptance(browser) {
  // 1. BUG-07 & BUG-09: Dual-member real Chromium verification
  const owner = await login(browser, fixture.organizer, { viewport: { width: 1440, height: 900 }, hasTouch: true })
  const member = await login(browser, fixture.member, { viewport: { width: 1440, height: 900 } })
  await openPlanCanvas(owner)
  await openPlanCanvas(member)
  const plan = await fetchCurrentPlan(owner)
  const initialWorkspace = await browserApi(owner, `/api/plans/${plan.planId}/workspace`)
  assert.equal(initialWorkspace.response.status, 200)

  // Ensure Day 1 is open on both owner and member
  const timeCardsByDate = new Map()
  for (const card of initialWorkspace.body.time_cards || []) {
    const lane = timeCardsByDate.get(card.day_date) || []
    lane.push(card)
    timeCardsByDate.set(card.day_date, lane)
  }
  const timeDateEntry = [...timeCardsByDate].find(([, cards]) => cards.length >= 2)
  assert.ok(timeDateEntry, 'AS-03 verification needs a day with at least two TimeCards')
  const [dayDate, dayTimeCards] = timeDateEntry
  const orderedTimes = [...dayTimeCards].sort((a, b) => (a.position_key < b.position_key ? -1 : a.position_key > b.position_key ? 1 : 0))
  const openDay = async session => {
    const head = session.frame.locator(`button.accordionHead[data-day-date="${dayDate}"]`)
    if (await head.count() && await head.getAttribute('aria-expanded') !== 'true') await head.click()
  }
  await openDay(owner)
  await openDay(member)

  // BUG-07: Real TimeCard edit via Enter -> ACK exits sending/editor state -> zero errors -> persists after reload
  const bug07Card = orderedTimes[0]
  const bug07Root = owner.frame.locator(`[data-cw-card-type="time"][data-cw-card-id="${bug07Card.id}"]`)
  await bug07Root.getByRole('button', { name: /Edit start time/ }).click()
  const bug07Input = bug07Root.locator('input[type="time"]')
  await bug07Input.waitFor({ state: 'visible', timeout: 5_000 })
  const bug07Old = await bug07Input.inputValue()
  const [b07H, b07M] = bug07Old.split(':').map(Number)
  const b07NextMin = (b07H * 60 + b07M + 15) % (24 * 60)
  const b07NextVal = `${String(Math.floor(b07NextMin / 60)).padStart(2, '0')}:${String(b07NextMin % 60).padStart(2, '0')}`
  const bug07AckPromise = owner.page.waitForResponse(res => res.request().method() === 'POST' && res.url().includes('/card-operations'))
  await bug07Input.fill(b07NextVal)
  await bug07Input.press('Enter')
  const bug07Ack = await bug07AckPromise
  assert.equal(bug07Ack.status(), 200, 'BUG-07 TimeCard edit must be acknowledged with 200')
  await bug07Input.waitFor({ state: 'detached', timeout: 5_000 })
  assert.deepEqual(owner.pageErrors, [], 'BUG-07 TimeCard ACK must not throw ReferenceError or unhandled rejection')
  await reloadWorkspace(owner)
  await openPlanCanvas(owner)
  await openDay(owner)
  const bug07Persisted = await owner.frame.locator(`[data-cw-card-type="time"][data-cw-card-id="${bug07Card.id}"]`).getAttribute('data-cw-time-value')
  assert.equal(Number(bug07Persisted), b07NextMin / 60, 'BUG-07 edited TimeCard value must persist after reload')
  report('AS03-BUG07-TIMECARD-BROWSER', 'PASS', JSON.stringify({
    cardId: bug07Card.id,
    editedTo: b07NextVal,
    exitedSendingState: true,
    persistedAfterReload: true,
    pageErrors: 0,
  }))

  // BUG-09: Activity drag presence starts and ends without a mutation.
  const replaceActivity = (initialWorkspace.body.activity_cards || []).find(card => card.day_date === dayDate && card.settledness !== 'booked')
  assert.ok(replaceActivity)
  const memberActivityHint = member.frame.locator(`[data-cw-card-id="${replaceActivity.id}"] .workspacePresenceHint`)
  const startActivityPresence = async () => {
    const handle = owner.frame.locator(`[data-cw-card-id="${replaceActivity.id}"] [data-cw-draggable]`)
    await owner.page.bringToFront()
    await handle.scrollIntoViewIfNeeded()
    await sleep(400)
    const gesture = await beginTouchDrag(owner, handle)
    await memberActivityHint.filter({ hasText: /is moving/ }).waitFor({ state: 'visible', timeout: 8000 })
    return gesture
  }
  const cancelActivityPresence = async gesture => {
    await gesture.cdp.send('Input.dispatchTouchEvent', { type: 'touchCancel', touchPoints: [] })
    await gesture.cdp.detach()
  }
  const firstPresence = await startActivityPresence()
  const closeDeletePromise = owner.page.waitForResponse(res => res.request().method() === 'DELETE' && res.url().includes('/workspace-presence'))
  await cancelActivityPresence(firstPresence)
  assert.equal((await closeDeletePromise).status(), 200)
  await memberActivityHint.waitFor({ state: 'detached', timeout: 5000 })

  // Navigate to same-Trip Preferences while actively editing a TimeCard -> presence must end
  const bug09TimeRoot = owner.frame.locator(`[data-cw-card-type="time"][data-cw-card-id="${bug07Card.id}"]`)
  const memberTimeHint = member.frame.locator(`[data-cw-card-id="${bug07Card.id}"] .workspacePresenceHint`)
  await bug09TimeRoot.getByRole('button', { name: /Edit start time/ }).click()
  await memberTimeHint.getByText(/is editing/).waitFor({ state: 'visible', timeout: 5_000 })
  const navDeletePromise = owner.page.waitForResponse(res => res.request().method() === 'DELETE' && res.url().includes('/workspace-presence'))
  await owner.frame.getByRole('link', { name: 'Preferences', exact: true }).click()
  await owner.frame.locator('.preferenceWrap').waitFor({ state: 'visible', timeout: 10_000 })
  assert.equal((await navDeletePromise).status(), 200, 'navigating to same-Trip Preferences while editing must send DELETE /workspace-presence')
  await memberTimeHint.waitFor({ state: 'detached', timeout: 5_000 })

  // Return to Plan workspace and verify new presence can be established cleanly
  await owner.frame.getByRole('link', { name: 'Plan', exact: true }).click()
  await owner.frame.locator('.itineraryCanvas').waitFor({ state: 'visible', timeout: 10_000 })
  await openDay(owner)
  const secondPresence = await startActivityPresence()
  await cancelActivityPresence(secondPresence)
  await memberActivityHint.waitFor({ state: 'detached', timeout: 5_000 })
  assert.deepEqual(owner.pageErrors, [])
  assert.deepEqual(member.pageErrors, [])
  report('AS03-BUG09-PRESENCE-BROWSER', 'PASS', JSON.stringify({
    activityDragPresenceStartAndCancel: true,
    sameTripPreferencesNavCleanup: true,
    reenterWorkspaceNewPresence: true,
    pageErrors: 0,
  }))
  await owner.context.close()
  await member.context.close()

  // 2. BUG-08: Chromium Touch Emulation (explicitly NOT physical handset evidence)
  const mobile = await login(browser, fixture.organizer, {
    viewport: { width: 390, height: 844 },
    hasTouch: true,
    isMobile: true,
  })
  await openPlanCanvas(mobile)
  const touchPlan = await fetchCurrentPlan(mobile)
  const touchWs = await browserApi(mobile, `/api/plans/${touchPlan.planId}/workspace`)
  assert.equal(touchWs.response.status, 200)
  const mobileWrites = () => mobile.calls.filter(call => call.method === 'POST' && call.url.includes('/card-operations'))
  const frameBox = await mobile.page.locator('iframe[title="TripSync workspace"]').boundingBox()
  assert.ok(frameBox)

  // Group time cards by day
  const touchDays = new Map()
  for (const card of touchWs.body.time_cards || []) {
    const lane = touchDays.get(card.day_date) || []
    lane.push(card)
    touchDays.set(card.day_date, lane)
  }
  const dayEntries = [...touchDays].sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
  const multiCardDay = dayEntries.find(([, cards]) => cards.length >= 2)
  assert.ok(multiCardDay, 'BUG-08 touch emulation needs a day with at least 2 TimeCards')
  const [sameLaneDate, sameLaneCards] = multiCardDay
  const sortedSameLane = [...sameLaneCards].sort((a, b) => (a.position_key < b.position_key ? -1 : a.position_key > b.position_key ? 1 : 0))
  const sameSource = sortedSameLane[0]
  const sameTarget = sortedSameLane[1]
  const sameDayHead = mobile.frame.locator(`button.accordionHead[data-day-date="${sameLaneDate}"]`)
  if (await sameDayHead.getAttribute('aria-expanded') !== 'true') await sameDayHead.click()

  // (a) Same-lane touch drag where FLIP preview moves source under finger -> pointerup submits move -> persists on reload
  const sourceHandle = mobile.frame.locator(`[data-cw-card-id="${sameSource.id}"] [data-cw-draggable]`)
  const targetCard = mobile.frame.locator(`[data-cw-card-id="${sameTarget.id}"]`)
  await sourceHandle.scrollIntoViewIfNeeded()
  await targetCard.evaluate(node => node.scrollIntoView({ block: 'center' }))
  const targetBox = await targetCard.boundingBox()
  assert.ok(targetBox)
  const dropPoint = { x: Math.round(targetBox.x + targetBox.width / 2), y: Math.round(targetBox.y + targetBox.height * 0.78) }
  let previewStable = false
  const sameMovePromise = mobile.page.waitForResponse(res => res.request().method() === 'POST' && res.url().includes('/card-operations'), { timeout: 8_000 }).catch(() => null)
  const sameGesture = await beginTouchDrag(mobile, sourceHandle)
  for (let step = 1; step <= 6; step += 1) {
    const nx = Math.round(sameGesture.startX + ((dropPoint.x - sameGesture.startX) * step) / 6)
    const ny = Math.round(sameGesture.startY + ((dropPoint.y - sameGesture.startY) * step) / 6)
    await sameGesture.cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: nx, y: ny, id: 1 }] })
    await sleep(35)
  }
  // Repeating the pointer coordinate must keep the same logical preview.
  const previewOrder = () => mobile.frame.locator('[data-cw-card-type="time"]').evaluateAll(nodes =>
    nodes.slice().sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top).map(n => n.dataset.cwCardId))
  await sleep(250)
  const beforeRepeat = await previewOrder()
  await sameGesture.cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: dropPoint.x, y: dropPoint.y, id: 1 }] })
  await sleep(250)
  previewStable = JSON.stringify(await previewOrder()) === JSON.stringify(beforeRepeat)
  assert.equal(previewStable, true, 'stationary touch preview must remain stable')
  await sameGesture.cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
  await sameGesture.cdp.detach()
  const sameMoveResp = await sameMovePromise
  assert.ok(sameMoveResp, 'BUG-08 same-lane touch release over FLIP-previewed source must still submit Card Operations')
  assert.equal(sameMoveResp.status(), 200)
  await reloadWorkspace(mobile)
  await openPlanCanvas(mobile)
  const afterSameReload = await browserApi(mobile, `/api/plans/${touchPlan.planId}/workspace`)
  const reloadedSameOrder = afterSameReload.body.time_cards
    .filter(c => c.day_date === sameLaneDate)
    .sort((a, b) => (a.position_key < b.position_key ? -1 : a.position_key > b.position_key ? 1 : 0))
    .map(c => c.id)
  assert.ok(reloadedSameOrder.indexOf(sameSource.id) > reloadedSameOrder.indexOf(sameTarget.id), `same-lane touch move must persist after reload; order=${JSON.stringify(reloadedSameOrder)}`)

  // (b) Drag outside lane -> touchEnd must NOT submit a mutation
  const sameHead2 = mobile.frame.locator(`button.accordionHead[data-day-date="${sameLaneDate}"]`)
  if (await sameHead2.getAttribute('aria-expanded') !== 'true') await sameHead2.click()
  const writesBeforeOutside = mobileWrites().length
  const outsideHandle = mobile.frame.locator(`[data-cw-card-id="${sameSource.id}"] [data-cw-draggable]`)
  await outsideHandle.scrollIntoViewIfNeeded()
  const outsideGesture = await beginTouchDrag(mobile, outsideHandle)
  await outsideGesture.cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: 10, y: 10, id: 1 }] })
  await sleep(80)
  await outsideGesture.cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
  await outsideGesture.cdp.detach()
  await mobile.frame.locator('.itineraryCanvas.isDragging').waitFor({ state: 'hidden', timeout: 5_000 })
  await sleep(150)
  assert.equal(mobileWrites().length, writesBeforeOutside, 'dragging outside all lanes must not submit a mutation')

  // (c) Pointer cancel -> no mutation, no residual dragging class
  const writesBeforeCancel = mobileWrites().length
  await cancelTouchDrag(mobile, outsideHandle, { x: outsideHandle ? 100 : 100, y: 300 })
  await mobile.frame.locator('.itineraryCanvas.isDragging').waitFor({ state: 'hidden', timeout: 5_000 })
  await sleep(150)
  assert.equal(mobileWrites().length, writesBeforeCancel, 'touchCancel must not submit a mutation')

  // (d) Cross-day touch drag -> submits move_time_card to target day -> persists after reload
  let crossDayVerified = false
  const otherDayEntry = dayEntries.find(([d]) => d !== sameLaneDate)
  assert.ok(otherDayEntry, 'BUG-08 cross-day touch verification requires a fixture with at least two days')
  const [otherDate] = otherDayEntry
  // Use a taller tablet-width touch viewport so Day 1 and Day 2 time lanes are both in-viewport simultaneously.
  await mobile.page.setViewportSize({ width: 1024, height: 2100 })
  await sleep(120)
  const otherDayHead = mobile.frame.locator(`button.accordionHead[data-day-date="${otherDate}"]`)
  if (await otherDayHead.getAttribute('aria-expanded') !== 'true') await otherDayHead.click()
  await sleep(100)
  // A new unmatched time avoids changing a booked activity when leaving Day 1.
  const crossCreated = await api(mobile.token, `/api/plans/${touchPlan.planId}/card-operations`, {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': 'bug08-cross-' + Date.now() },
    body: JSON.stringify({ operations: [{ action: 'create_time_card', day_date: sameLaneDate, time_value: 23 }] }),
  })
  assert.equal(crossCreated.response.status, 200)
  const crossSource = { id: crossCreated.body.results[0].card_id }
  await mobile.frame.locator(`[data-cw-card-id="${crossSource.id}"]`).waitFor()
  const crossSourceHandle = mobile.frame.locator(`[data-cw-card-id="${crossSource.id}"] [data-cw-draggable]`)
  const otherLane = mobile.frame.locator(`.canvasDay[data-cw-day-section="${otherDate}"] .dayCanvasViewport`)
  await crossSourceHandle.scrollIntoViewIfNeeded()
  await sleep(100)
  const srcBox = await crossSourceHandle.boundingBox()
  const otherLaneBox = await otherLane.boundingBox()
  assert.ok(srcBox && otherLaneBox, `cross-day touch requires visible boxes: ${JSON.stringify({ srcBox, otherLaneBox })}`)
  const lastTime = mobile.frame.locator(`[data-cw-card-type="time"][data-cw-day="${otherDate}"]`).last()
  const lastTimeBox = await lastTime.boundingBox()
  assert.ok(lastTimeBox)
  const crossDrop = { x: Math.round(lastTimeBox.x + lastTimeBox.width / 2), y: Math.round(lastTimeBox.y + lastTimeBox.height - 3) }
  const crossRespPromise = mobile.page.waitForResponse(res => res.request().method() === 'POST' && res.url().includes('/card-operations'), { timeout: 8_000 }).catch(() => null)
  await dispatchTouchDrag(mobile, crossSourceHandle, crossDrop)
  const crossResp = await crossRespPromise
  const crossBody = crossResp ? await crossResp.text().catch(() => '') : ''
  assert.ok(crossResp && crossResp.status() === 200, `BUG-08 cross-day touch drag must commit with 200: ${JSON.stringify({ srcBox, otherLaneBox, crossDrop, status: crossResp?.status() || null, body: crossBody })}`)
  await reloadWorkspace(mobile)
  await openPlanCanvas(mobile)
  const afterCrossReload = await browserApi(mobile, `/api/plans/${touchPlan.planId}/workspace`)
  const movedCard = afterCrossReload.body.time_cards.find(c => c.id === crossSource.id)
  assert.equal(movedCard?.day_date, otherDate, 'BUG-08 cross-day touch move must persist target day_date after reload')
  crossDayVerified = true
  assert.equal(crossDayVerified, true, 'BUG-08 cross-day touch drag must execute and persist')
  assert.deepEqual(mobile.pageErrors, [], 'BUG-08 Chromium Touch Emulation session must emit zero page errors')
  report('AS03-BUG08-TOUCH-EMULATION', 'PASS', JSON.stringify({
    environment: 'Chromium Touch Emulation (CDP Input.dispatchTouchEvent; distinct from physical mobile device)',
    sameLaneMovePersisted: true,
    previewStable,
    outsideLaneNoMutation: true,
    pointerCancelClean: true,
    crossDayMovePersisted: crossDayVerified,
    pageErrors: 0,
  }))
  await mobile.context.close()
}

await waitForHealth();
await waitForFrontend();
const browser = await chromium.launch({ headless: true, executablePath: installedChromium });
try {
  if (productWide) {
    await exercisePublicSignupToCreateTrip(browser);
    await exerciseProductWideAcceptance(browser);
  } else if (canvasOnly && process.env.CADENSY_CW_UX_ONLY === 'owner') {
    await exerciseCwOwnerUx(browser)
  } else if (canvasOnly && process.env.CADENSY_CW_UX_ONLY === 'as03') {
    await exerciseAs03TargetedBrowserAcceptance(browser)
  } else if (canvasOnly && process.env.CADENSY_CW_UX_ONLY) {
    await exerciseCwFrontendUx(browser);
  } else if (canvasOnly) {
    const session = await login(browser, fixture.organizer);
    await exerciseCw05CanvasAcceptance(browser, session);
    await session.context.close();
    await exerciseAs03TargetedBrowserAcceptance(browser);
    await exerciseCw07FinalizationAcceptance(browser);
  } else if (runtimeOff) {
    const session = await login(browser, fixture.organizer);
    await openPersonal(session);
    await session.frame.getByText('Assistant delivery is unavailable here. You can review saved history, but new messages cannot be sent.').waitFor();
    assert.equal(await session.frame.getByPlaceholder('Message Cadensy...').isDisabled(), true);
    assert.equal(session.calls.some(call => call.url.includes(`/api/trips/${fixture.trip_id}/chat`)), false, 'durable UI must not fall back to legacy chat');
    report('RUNTIME-OFF', 'PASS', 'history UI loaded, composer disabled, no legacy chat request');
    await session.context.close();
  } else {
    // J01-J03 retain the original browser-only personal-history proof.
    const org = await login(browser, fixture.organizer);
    await exercisePlanMapLifecycle(org);
    report('J11', 'PASS', 'All/day map switches, accordion, drawer, route switches, and rapid Plan/Chat navigation emit no Leaflet page error');
    await sendPersonal(org, 'J01 browser durable message');
    const orgMe = (await browserApi(org, '/api/me')).body;
    fixtureAssert('assert-scope', (await browserApi(org, `/api/trips/${fixture.trip_id}/conversations`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ scope: 'personal', context_key: 'personal' }) })).body.id, orgMe.membership_id, 'J01 browser durable message');
    await reloadWorkspace(org);
    await openPersonal(org);
    await org.frame.getByText('J01 browser durable message', { exact: true }).waitFor();
    report('J01', 'PASS', 'UI login/send/refresh; server-owned messages and owner identity asserted through PostgreSQL');

    await org.frame.getByRole('button', { name: 'Profile menu' }).click();
    await org.frame.locator('button.profileMenuSignOut').click();
    await org.page.waitForURL(/\/login(?:\?|$)/, { timeout: 20_000 });
    await org.page.goto(`${web}/login`, { waitUntil: 'networkidle' });
    await org.page.locator('#email').fill(fixture.organizer.email);
    await org.page.locator('#password').fill(fixture.organizer.password);
    await org.page.getByRole('button', { name: /log in/i }).click();
    await org.page.waitForURL(`${web}/trip`);
    await openPersonal(org);
    await org.frame.getByText('J01 browser durable message', { exact: true }).waitFor();
    report('J02', 'PASS', 'new Account Session restores server-owned history');

    const second = await login(browser, fixture.organizer);
    await openPersonal(second);
    await second.frame.getByText('J01 browser durable message', { exact: true }).waitFor();
    report('J03', 'PASS', 'isolated Chromium context, separate bearer, same Account history');

    // J06 snapshots the exact idempotency namespace before and after replay.
    const personal = await browserApi(second, `/api/trips/${fixture.trip_id}/conversations`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ scope: 'personal', context_key: 'personal' }) });
    const replayKey = 'e2e-network-replay-key';
    fixtureAssert('assert-submission', personal.body.id, replayKey, 0);
    const one = await browserApi(second, `/api/trips/${fixture.trip_id}/conversations/${personal.body.id}/messages`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': replayKey }, body: JSON.stringify({ text: 'J06 replay survives an interrupted client' }) });
    const replay = await browserApi(second, `/api/trips/${fixture.trip_id}/conversations/${personal.body.id}/messages`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': replayKey }, body: JSON.stringify({ text: 'J06 replay survives an interrupted client' }) });
    assert.equal(one.response.status, 202);
    assert.equal(replay.body.submission_id, one.body.submission_id);
    fixtureAssert('assert-submission', personal.body.id, replayKey, 1);
    report('J06', 'PASS', 'specific Conversation/key snapshots prove replay created one Submission and one User Message');

    // J07 writes distinguishable content in all identities, refreshes, and checks owner-scoped histories.
    const global = await browserApi(second, `/api/trips/${fixture.trip_id}/conversations`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ scope: 'plan_assistant', context_key: 'global' }) });
    const item = await browserApi(second, `/api/trips/${fixture.trip_id}/conversations`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ scope: 'plan_assistant', context_key: `item:${fixture.plan_item_id}` }) });
    assert.notEqual(personal.body.id, global.body.id);
    assert.notEqual(global.body.id, item.body.id);
    const scopeWrites = [[personal.body.id, 'J07 personal identity'], [global.body.id, 'J07 global identity'], [item.body.id, 'J07 item identity']];
    for (const [conversationId, text] of scopeWrites) {
      const sent = await browserApi(second, `/api/trips/${fixture.trip_id}/conversations/${conversationId}/messages`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': `e2e-${conversationId}` }, body: JSON.stringify({ text, selected_plan_item_id: conversationId === item.body.id ? fixture.plan_item_id : null }) });
      assert.equal(sent.response.status, 202);
      fixtureAssert('assert-scope', conversationId, orgMe.membership_id, text);
    }
    await sendGlobalPlanAssistant(second, 'J07 global drawer identity');
    await second.frame.locator('.assistantDrawer > header > button').click();
    await openGlobalPlanAssistant(second);
    await second.frame.getByText('J07 global drawer identity', { exact: true }).waitFor();
    assert.equal(await second.frame.getByText('J07 item identity', { exact: true }).count(), 0);
    assert.equal(await second.frame.getByText('J07 personal identity', { exact: true }).count(), 0);
    await reloadWorkspace(second);
    await openGlobalPlanAssistant(second);
    await second.frame.getByText('J07 global drawer identity', { exact: true }).waitFor();
    await reloadWorkspace(second);
    await openPersonal(second);
    await second.frame.getByText('J07 personal identity', { exact: true }).waitFor();
    assert.equal(await second.frame.getByText('J07 global identity', { exact: true }).count(), 0);
    assert.equal(await second.frame.getByText('J07 global drawer identity', { exact: true }).count(), 0);
    report('J07', 'PASS', 'Global Drawer launches with global identity, restores after close/refresh, and remains isolated from Personal and Item history');

    // J09 verifies the server deletion is still effective after a real reload and login-backed read.
    await browserApi(second, `/api/trips/${fixture.trip_id}/conversations/${personal.body.id}`, { method: 'DELETE' });
    await reloadWorkspace(second);
    const deleted = await browserApi(second, `/api/trips/${fixture.trip_id}/conversations/${personal.body.id}`);
    assert.equal(deleted.response.status, 404);
    report('J09', 'PASS', 'deleted conversation remains unavailable after browser reload');

    // J10 proves the retired non-durable chat route is gone and created no durable Conversation.
    const beforeLegacy = fixtureAssert('count-conversations', fixture.trip_id, orgMe.membership_id);
    const legacy = await browserApi(second, `/api/trips/${fixture.trip_id}/chat`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ message: 'J10 retired chat request', history: [] }) });
    assert.equal(legacy.response.status, 404);
    const afterLegacy = fixtureAssert('count-conversations', fixture.trip_id, orgMe.membership_id);
    assert.equal(afterLegacy.conversation_count, beforeLegacy.conversation_count);
    report('J10', 'PASS', 'retired POST /chat returns 404 and created no durable Conversation rows');

    // J04: remove Membership A through the protected writer and rejoin as fresh Membership B.
    const owner = await login(browser, fixture.owner_a);
    await sendPersonal(owner, 'J04 Membership A private history');
    const ownerConversation = (await browserApi(owner, `/api/trips/${fixture.trip_id}/conversations`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ scope: 'personal', context_key: 'personal' }) })).body;
    const remove = await api(second.token, `/api/trips/${fixture.trip_id}/members/${fixture.owner_a.membership_id}`, { method: 'DELETE', headers: { 'Idempotency-Key': 'e2e-remove-owner-a', 'X-Expected-Trip-Facts-Revision': String(fixture.trip_facts_revision) } });
    assert.equal(remove.response.status, 200);
    const factsAfterRemove = Number(remove.response.headers.get('x-trip-facts-revision'));
    assert.equal(factsAfterRemove, fixture.trip_facts_revision + 1);
    const removedRead = await browserApi(owner, `/api/trips/${fixture.trip_id}/conversations/${ownerConversation.id}`);
    assert.ok([403, 404].includes(removedRead.response.status));
    const invite = await api(second.token, `/api/trips/${fixture.trip_id}/invite`, { method: 'POST' });
    assert.equal(invite.response.status, 200);
    const rejoin = await browserApi(owner, `/api/invites/${invite.body.token}/account-join`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    assert.equal(rejoin.response.status, 200);
    assert.notEqual(rejoin.body.membership_id, fixture.owner_a.membership_id);
    await reloadWorkspace(owner);
    const rejoinedMe = await browserApi(owner, '/api/me');
    assert.equal(rejoinedMe.body.membership_id, rejoin.body.membership_id);
    const oldReadByB = await browserApi(owner, `/api/trips/${fixture.trip_id}/conversations/${ownerConversation.id}`);
    assert.equal(oldReadByB.response.status, 404);
    const ownerBody = await owner.frame.locator('body').innerText();
    assert.equal(ownerBody.includes('J04 Membership A private history'), false);
    fixtureAssert('assert-lifecycle', fixture.trip_id, fixture.owner_a.membership_id, rejoin.body.membership_id, fixture.owner_a.user_id, ownerConversation.id);
    const ownerFresh = await login(browser, fixture.owner_a);
    const freshOldRead = await browserApi(ownerFresh, `/api/trips/${fixture.trip_id}/conversations/${ownerConversation.id}`);
    assert.equal(freshOldRead.response.status, 404);
    await openPersonal(ownerFresh);
    const freshOwnerBody = await ownerFresh.frame.locator('body').innerText();
    assert.equal(freshOwnerBody.includes('J04 Membership A private history'), false);
    report('J04', 'PASS', 'fresh Chromium context for Membership B cannot discover Membership A private history');

    // J08: the test-only Direct Candidate crosses the real Preview/Coordinator
    // persistence path. Resolve it once while current, then make it historical.
    const member = await login(browser, fixture.member);
    const memberMe = (await browserApi(member, '/api/me')).body;
    await sendItemAssistant(member, '[E2E-DIRECT-CANDIDATE] J08 durable direct candidate');
    const assistantConversations = (await browserApi(member, `/api/trips/${fixture.trip_id}/conversations?scope=plan_assistant`)).body.conversations;
    const histories = await Promise.all(assistantConversations.map(async conversation => ({
      conversation,
      history: await browserApi(member, `/api/trips/${fixture.trip_id}/conversations/${conversation.id}/messages`),
    })));
    const isDirectOption = option => option.target_plan_item_id === fixture.plan_item_id
      && option.safe_patch?.start_hour === 15
      && option.title.startsWith('Suggested change for ');
    const persisted = histories.find(({ history }) => history.body.messages.flatMap(message => message.options || []).some(isDirectOption));
    assert.ok(persisted, 'Direct Candidate option must be returned by the durable history contract');
    const itemConversation = persisted.conversation;
    const persistedAssistant = persisted.history.body.messages.find(message => (message.options || []).some(isDirectOption));
    assert.ok(persistedAssistant, 'Direct Candidate option must retain its assistant parent identity');
    const persistedOption = persistedAssistant.options.find(isDirectOption);
    assert.ok(persistedOption, 'Direct Candidate option must be returned by durable history');
    fixtureAssert('assert-option', itemConversation.id, persistedOption.target_plan_item_id);
    const directSubmissionPath = `/api/trips/${fixture.trip_id}/conversations/${itemConversation.id}/messages`;
    const submissionsBeforeRecovery = member.calls.filter(call => call.method === 'POST' && call.url.endsWith(directSubmissionPath)).length;
    assert.equal(submissionsBeforeRecovery, 1, 'Direct Candidate journey must have one initial submission');

    // Refresh and a real sign-out/login must both restore the same server-owned
    // option before the current-revision Resolve. Neither action may resubmit.
    await reloadWorkspace(member);
    await openItemAssistant(member);
    await member.frame.getByRole('button', { name: persistedOption.title, exact: true }).waitFor({ state: 'visible' });
    await member.frame.getByRole('button', { name: 'Profile menu' }).click();
    await member.frame.locator('button.profileMenuSignOut').click();
    await member.page.waitForURL(/\/login(?:\?|$)/, { timeout: 20_000 });
    await member.page.goto(`${web}/login`, { waitUntil: 'networkidle' });
    await member.page.locator('#email').fill(fixture.member.email);
    await member.page.locator('#password').fill(fixture.member.password);
    await member.page.getByRole('button', { name: /log in/i }).click();
    await member.page.waitForURL(`${web}/trip`, { timeout: 20_000 });
    await openItemAssistant(member);
    let optionButton = member.frame.getByRole('button', { name: persistedOption.title, exact: true });
    await optionButton.waitFor({ state: 'visible' });
    const submissionsAfterRelogin = member.calls.filter(call => call.method === 'POST' && call.url.endsWith(directSubmissionPath)).length;
    assert.equal(submissionsAfterRelogin, submissionsBeforeRecovery, 'refresh/re-login must not resubmit the saved User Message');

    const changesBeforeCurrentResolve = member.calls.filter(call => call.method === 'POST' && call.url.includes('/changes')).length;
    const currentResolveResponse = member.page.waitForResponse(response => response.request().method() === 'POST' && response.url().includes(
      `/api/trips/${fixture.trip_id}/conversations/${itemConversation.id}/messages/${persistedAssistant.id}/options/${persistedOption.id}/resolve`,
    ));
    await optionButton.click();
    const currentResolution = await currentResolveResponse;
    assert.equal(currentResolution.status(), 200);
    const currentResolutionBody = await currentResolution.json();
    assert.equal(currentResolutionBody.ready, true);
    assert.equal(currentResolutionBody.item_id, fixture.plan_item_id);
    assert.equal(currentResolutionBody.patch.start_hour, 15);
    await member.frame.locator('button.changePrimaryAction').waitFor({ state: 'visible', timeout: 20_000 });
    const changesAfterCurrentResolve = member.calls.filter(call => call.method === 'POST' && call.url.includes('/changes')).length;
    assert.equal(changesAfterCurrentResolve, changesBeforeCurrentResolve, 'current historical Resolve must not directly Apply');
    fixtureAssert('assert-plan-state', fixture.plan_id, fixture.plan_item_id, persistedOption.plan_revision, fixture.plan_item_start_hour);
    report('J08-CURRENT', 'PASS', 'Direct Candidate persisted; refresh/re-login restored it; current Resolve returned ready without Apply or Plan mutation');

    const booked = await api(second.token, `/api/plans/items/${persistedOption.target_plan_item_id}/booking`, { method: 'PATCH', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': 'e2e-j08-booking', 'X-Expected-Plan-Revision': String(persistedOption.plan_revision) }, body: JSON.stringify({ booked: true }) });
    assert.equal(booked.response.status, 200);
    const planAfter = fixtureAssert('assert-plan-revision', fixture.plan_id, persistedOption.plan_revision);
    await reloadWorkspace(member);
    await openItemAssistant(member);
    optionButton = member.frame.getByRole('button', { name: persistedOption.title, exact: true });
    await optionButton.waitFor({ state: 'visible' });
    const callsBeforeSelection = member.calls.filter(call => call.method === 'POST' && call.url.includes('/changes')).length;
    const resolveResponse = member.page.waitForResponse(response => response.request().method() === 'POST' && response.url().includes(
      `/api/trips/${fixture.trip_id}/conversations/${itemConversation.id}/messages/${persistedAssistant.id}/options/${persistedOption.id}/resolve`,
    ));
    await optionButton.click();
    assert.equal((await resolveResponse).status(), 200);
    await member.frame.getByText('Checking that option...').waitFor({ state: 'hidden', timeout: 20_000 });
    await member.frame.getByText('That suggestion is out of date. Please ask Cadensy for a current option.').waitFor({ state: 'visible' });
    const callsAfterSelection = member.calls.filter(call => call.method === 'POST' && call.url.includes('/changes')).length;
    assert.equal(callsAfterSelection, callsBeforeSelection, 'selecting a historical option must not directly Apply');
    const planAfterSelection = fixtureAssert('assert-plan-revision', fixture.plan_id, persistedOption.plan_revision);
    assert.equal(planAfterSelection.current_revision, planAfter.current_revision);
    report('J08-STALE', 'PASS', 'the same Direct Candidate Option remains visible and owner-scoped Resolve rejects it after the Plan revision changes');

    // J05: the same legitimate participant is fenced at completion by a real protected quarantine transaction.
    const quarantineConversation = (await browserApi(member, `/api/trips/${fixture.trip_id}/conversations`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ scope: 'personal', context_key: 'personal' }) })).body;
    const quarantineKey = 'e2e-j05-runtime-barrier';
    const pendingAdmission = browserApi(member, `/api/trips/${fixture.trip_id}/conversations/${quarantineConversation.id}/messages`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': quarantineKey }, body: JSON.stringify({ text: '[E2E-BLOCK] J05 durable admission before quarantine' }) });
    assert.ok(control, 'local runtime control directory must be configured only for this E2E process');
    await waitForFile(path.join(control, 'started'));
    fixtureAssert('assert-submission', quarantineConversation.id, quarantineKey, 1);
    const sentinelInvite = await api(second.token, `/api/trips/${fixture.trip_id}/invite`, { method: 'POST' });
    assert.equal(sentinelInvite.response.status, 200);
    const quarantined = await api(second.token, `/api/trips/${fixture.trip_id}/members/${memberMe.membership_id}/quarantine`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': 'e2e-quarantine-member', 'X-Expected-Trip-Facts-Revision': String(factsAfterRemove + 1) }, body: JSON.stringify({ reason: 'security_incident' }) });
    assert.equal(quarantined.response.status, 200);
    assert.equal(Number(quarantined.response.headers.get('x-trip-facts-revision')), factsAfterRemove + 2);
    writeFileSync(path.join(control, 'release'), '1', 'ascii');
    const admission = await pendingAdmission;
    assert.equal(admission.response.status, 202);
    fixtureAssert('assert-quarantine', fixture.trip_id, memberMe.membership_id, quarantineConversation.id, sentinelInvite.body.id);
    const denied = await browserApi(member, `/api/trips/${fixture.trip_id}/conversations/${quarantineConversation.id}`);
    assert.ok([403, 404].includes(denied.response.status));
    await reloadWorkspace(member);
    const globalAccount = await member.page.evaluate(async baseUrl => (await fetch(`${baseUrl}/api/account`, { headers: { Authorization: `Bearer ${localStorage.getItem('tripsync:authToken')}` } })).status, base);
    assert.equal(globalAccount, 200);
    const unrelatedTrip = await browserApi(member, `/api/trips/${fixture.unrelated_trip_id}`, { tripId: fixture.unrelated_trip_id });
    assert.equal(unrelatedTrip.response.status, 200);
    report('J05', 'PASS', 'submission committed -> runtime barrier -> protected quarantine -> release -> no assistant/option; browser loses Trip X while Account remains valid for another Trip');

    await member.context.close();
    await ownerFresh.context.close();
    await owner.context.close();
    await second.context.close();
    await org.context.close();
  }
  console.log(JSON.stringify({ evidence }));
} finally {
  await browser.close();
}
