import assert from 'node:assert/strict';
import { readFileSync, writeFileSync, mkdirSync, existsSync, renameSync } from 'node:fs';
import path from 'node:path';
import { randomUUID } from 'node:crypto';
import { chromium } from '@playwright/test';

const accounts = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const web = process.env.CADENSY_E2E_FRONTEND_URL;
const results = [];
const artifactDir = process.env.CADENSY_E2E_ARTIFACT_DIR;
if (!artifactDir) throw new Error('Missing owned acceptance artifact directory');
mkdirSync(artifactDir, { recursive: true });
async function screenshot(page, name) {
  await page.screenshot({ path: path.join(artifactDir, name + '.png'), fullPage: true });
}
const record = (step, data = {}) => {
  const entry = { step, ...data };
  results.push(entry);
  console.log(JSON.stringify(entry));
};
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
async function ready(url) {
  for (let i = 0; i < 240; i++) {
    try { if ((await fetch(url)).ok) return; } catch {}
    await sleep(250);
  }
  throw new Error('Local runtime did not become ready');
}
async function login(browser, account, create = true) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, acceptDownloads: true,
    ...(create ? { recordVideo: { dir: artifactDir, size: { width: 960, height: 666 } } } : {}) });
  await context.route('**/*', route => {
    const host = new URL(route.request().url()).hostname;
    return ['localhost', '127.0.0.1'].includes(host) ? route.continue() : route.abort();
  });
  const page = await context.newPage();
  page.setDefaultTimeout(20000);
  await page.goto(web + '/login', { waitUntil: 'networkidle' });
  await page.locator('#email').fill(account.email);
  await page.locator('#password').fill(account.password);
  await page.getByRole('button', { name: /log in/i }).click();
  await page.waitForURL(web + '/trip');
  // Open the same product workspace directly, using the authenticated session.
  if (create) {
    await page.goto(web + '/trip-app/index.html#/create');
    await page.getByRole('heading', { name: 'Create a trip' }).waitFor();
  } else {
    await page.goto(web + '/trip-app/index.html#/');
  }
  record('login');
  return { context, page };
}
async function createTrip(session, city, size) {
  const { page } = session;
  record('create-form');
  if (city === 'Chicago') await screenshot(page, '01-trip-creation-1440');
  await page.getByLabel('Trip name').fill('PA05H2 ' + city);
  await page.getByLabel('Destination').fill(city);
  await page.getByLabel('Expected group size').fill(String(size));
  await page.getByLabel('Start date').fill('2027-07-10');
  await page.getByLabel('End date').fill('2027-07-11');
  const created = page.waitForResponse(r => r.request().method() === 'POST' && new URL(r.url()).pathname === '/api/trips');
  await page.getByRole('button', { name: 'Create trip and continue' }).click();
  const response = await created;
  assert.equal(response.status(), 200);
  const trip = await response.json();
  await page.getByRole('heading', { name: 'My preferences' }).waitFor();
  await page.getByRole('link', { name: 'Invite people' }).click();
  await page.locator('.inviteManager').waitFor();
  record('create', { city, status: response.status() });
  return trip;
}
async function preferences(session, interest = 'Culture', budget = '100', shareBudget = false, shot = null) {
  const { page } = session;
  await page.getByRole('link', { name: /preferences/i }).first().click();
  await page.locator('#pe2-max-budget').fill(budget);
  await page.getByRole('button', { name: new RegExp('^' + interest) }).first().click();
  if (shareBudget) {
    const field = page.locator('.customSelectField').filter({ hasText: 'Who can see my budget' });
    await field.locator('button').first().click();
    await field.getByRole('button', { name: 'Whole group' }).click();
  }
  await page.getByText('No additional requirements', { exact: true }).click();
  if (shot) await screenshot(page, shot);
  const saved = page.waitForResponse(r => r.request().method() === 'PUT' && new URL(r.url()).pathname.endsWith('/preferences/me'));
  await page.getByRole('button', { name: 'Save preferences' }).click();
  assert.equal((await saved).status(), 200);
  record('preferences-saved');
}
async function startRun(session) {
  const { page } = session;
  const responsePromise = page.waitForResponse(r => r.request().method() === 'POST'
    && new URL(r.url()).pathname.endsWith('/plans/generate'), { timeout: 20000 });
  await page.getByRole('button', { name: 'Generate itinerary' }).click();
  const response = await responsePromise;
  assert.equal(response.status(), 202);
  const descriptor = await response.json();
  record('generate-admitted', { status: 202, state: descriptor.state });
  return descriptor;
}
async function terminal(session) {
  for (let i = 0; i < 240; i++) {
    const current = await api(session, '/api/trips/' + session.trip.id + '/generation-runs/current');
    if (['succeeded', 'blocked', 'failed', 'cancelled', 'timed_out', 'interrupted'].includes(current.body?.state)) {
      return current.body;
    }
    await sleep(500);
  }
  throw new Error('Generation did not terminate within the acceptance deadline');
}
async function generate(session) {
  await startRun(session);
  const result = await terminal(session);
  if (result.state !== 'succeeded') {
    const trace = path.join(process.env.CADENSY_E2E_RUNTIME_CONTROL_DIR, 'pa04d-trace.jsonl');
    record('generation-terminal', { state: result.state, reason: result.safe_reason_code,
      trace: existsSync(trace) ? readFileSync(trace, 'utf8').trim().split('\n').map(JSON.parse) : [] });
    throw new Error('Generation terminated without publication');
  }
  await session.page.getByText('Final Plan Approval', { exact: true }).waitFor({ timeout: 30000 });
  record('workspace-visible');
}
async function api(session, suffix, options = {}) {
  const token = await session.page.evaluate(() => localStorage.getItem('tripsync:authToken'));
  const response = await fetch('http://127.0.0.1:8000' + suffix, {
    ...options, headers: { Authorization: 'Bearer ' + token, 'X-Trip-Id': session.trip.id,
      'Content-Type': 'application/json', ...(options.headers || {}) }
  });
  return { status: response.status, factsRevision: response.headers.get('x-trip-facts-revision'), body: await response.json().catch(() => null) };
}

async function invite(session) {
  await session.page.getByRole('link', { name: 'Invite', exact: true }).click();
  await session.page.locator('.inviteLinkField').waitFor();
  await session.page.addStyleTag({ content: '.inviteLinkField { color: transparent !important; }' });
  await session.page.getByRole('button', { name: 'Generate new link' }).click();
  const field = session.page.locator('.inviteLinkField');
  await session.page.waitForFunction(() => document.querySelector('.inviteLinkField')?.value.startsWith('http'));
  return await field.inputValue();
}

async function join(browser, account, url) {
  const session = await login(browser, account, false);
  const target = new URL(url);
  assert.ok(['localhost', '127.0.0.1'].includes(target.hostname));
  target.protocol = new URL(web).protocol;
  target.host = new URL(web).host;
  await session.page.goto(target.href);
  await session.page.getByRole('button', { name: /Join as / }).click();
  await session.page.getByRole('link', { name: /preferences/i }).first().waitFor();
  record('member-joined');
  return session;
}

function evidenceSnapshot(name, body) {
  const compact = { plan_id: body.plan_id, itinerary_revision: body.itinerary_revision,
    workspace_revision: body.workspace_revision,
    time_cards: body.time_cards.map(({ id, day_date, position_key, time_value }) => ({ id, day_date, position_key, time_value })),
    activity_cards: body.activity_cards.map(({ id, day_date, position_key }) => ({ id, day_date, position_key })),
    projection: body.projection.map(({ activity_card_id, evidence }) => ({ activity_card_id, evidence })) }
  writeFileSync(path.join(artifactDir, name + '.json'), JSON.stringify(compact, null, 2))
}
const lane = (body, type) => body[type + '_cards'].map(({ id, day_date, position_key, time_value }) => ({ id, day_date, position_key, ...(type === 'time' ? { time_value } : {}) }))
async function pointerMove(session, sourceId, target, type, { empty = false, bottom = false, cancel = false, invalid = false, checkGeometry = false } = {}) {
  const { page } = session
  record('pointer-start', { type, sourceId, bottom, cancel, invalid })
  const handle = page.locator(`[data-cw-card-id="${sourceId}"] [data-cw-draggable]`)
  const sourceCard = page.locator(`[data-cw-card-id="${sourceId}"]`)
  const initialBox = checkGeometry ? await sourceCard.boundingBox() : null
  await handle.scrollIntoViewIfNeeded()
  await handle.hover()
  const start = await handle.boundingBox()
  assert.ok(start)
  await page.mouse.move(start.x + start.width / 2, start.y + start.height / 2)
  await page.mouse.down()
  await page.mouse.move(start.x + start.width / 2 + 28, start.y + start.height / 2 + 16, { steps: 6 })
  await page.locator('.itineraryCanvas.isDragging').waitFor()
  if (initialBox) {
    const dragBox = await sourceCard.boundingBox()
    assert.ok(dragBox && Math.abs(dragBox.height - initialBox.height) <= 2 && Math.abs(dragBox.width - initialBox.width) <= 2,
      'expanded activity retains its dimensions during pickup')
  }
  await target.evaluate(node => node.scrollIntoView({ block: 'center', behavior: 'instant' }))
  await sleep(150)
  const box = await target.boundingBox()
  assert.ok(box)
  const point = { x: box.x + box.width / 2, y: box.y + (bottom ? box.height - 8 : empty || invalid ? box.height / 2 : 5) }
  await page.mouse.move(point.x, point.y, { steps: 15 })
  await sleep(350)
  const preview = await page.locator(`[data-cw-card-type="${type}"]`).evaluateAll(nodes => nodes.map(n => n.dataset.cwCardId))
  const hit = await page.evaluate(({ x, y }) => ({ card: document.elementFromPoint(x, y)?.closest('[data-cw-card-id]')?.dataset.cwCardId,
    element: document.elementFromPoint(x, y)?.className, viewport: [innerWidth, innerHeight] }), point)
  record('pointer-preview', { type, preview, hit, point })
  if (type === 'time' && !bottom) await page.screenshot({ path: path.join(artifactDir, '13-pointer-preview.png') })
  if (cancel) await page.keyboard.press('Escape')
  if (cancel || invalid) {
    await page.mouse.up()
    await sleep(300)
    return
  }
  const response = page.waitForResponse(r => r.request().method() === 'POST' && r.url().includes('/card-operations'), { timeout: 10000 }).catch(() => null)
  await page.mouse.up()
  await sleep(500)
  record('pointer-drop', { type, status: await page.locator('.canvasStatus').innerText() })
  const result = await response
  assert.ok(result, `${type} pointer move did not submit`)
  assert.equal(result.status(), 200, `${type} pointer move accepted`)
  await page.locator('.itineraryCanvas.isDragging').waitFor({ state: 'hidden' })
}

await ready(web + '/login');
await ready('http://127.0.0.1:8000/api/health');
const executable = chromium.executablePath();
const browser = await chromium.launch({ headless: true, ...(existsSync(executable) ? { executablePath: executable } : {}) });
try {
  const owner = await login(browser, accounts[0]);
  owner.trip = await createTrip(owner, 'Chicago', 2);
  await preferences(owner, 'Culture', '100', false, '02-organizer-preferences-1440');
  await owner.page.getByRole('button', { name: 'Generate itinerary' }).waitFor();
  const member = await join(browser, accounts[1], await invite(owner));
  member.trip = owner.trip;
  await preferences(member, 'Nature', '100', false, '03-member-preferences-1440');
  await owner.page.getByRole('link', { name: 'Plan', exact: true }).click();
  await startRun(owner);
  await screenshot(owner.page, '04-generation-1440');
  await owner.page.getByRole('button', { name: 'Cancel generation' }).click();
  const cancelled = await terminal(owner);
  assert.equal(cancelled.state, 'cancelled');
  const retryResponse = owner.page.waitForResponse(r => r.request().method() === 'POST'
    && new URL(r.url()).pathname.endsWith('/retry'));
  await owner.page.getByRole('button', { name: 'Retry generation' }).click();
  assert.equal((await retryResponse).status(), 202);
  const result = await terminal(owner);
  assert.equal(result.state, 'succeeded', JSON.stringify({ state: result.state, reason: result.safe_reason_code }));
  await owner.page.getByText('Final Plan Approval', { exact: true }).waitFor({ timeout: 30000 });
  const workspacePath = '/api/plans/' + owner.trip.plan_id + '/workspace';
  const initial = await api(owner, workspacePath);
  assert.equal(initial.status, 200);
  assert.ok(initial.body.planning && initial.body.projection.length);
  assert.ok(initial.body.projection[0].evidence);
  assert.equal(initial.body.projection[1].evidence.incoming_route.state, 'verified');
  assert.equal(initial.body.projection[0].evidence.price.state, 'unverified');
  const shared = await api(member, workspacePath);
  assert.deepEqual(shared.body.projection.map(r => r.activity_card_id), initial.body.projection.map(r => r.activity_card_id));
  await screenshot(owner.page, '05-workspace-1440');
  await owner.page.getByRole('tab', { name: 'Day 1' }).click();
  const marker = owner.page.locator('.leafletTripMarker').last();
  await marker.click();
  await owner.page.locator('.canvasActivity.isMapSelected').waitFor();
  await owner.page.setViewportSize({ width: 1280, height: 900 });
  await owner.page.getByText('Planning evidence and review items', { exact: true }).click();
  await screenshot(owner.page, '06-attention-1280');
  await owner.page.getByText('Activity details', { exact: true }).first().click();
  await owner.page.getByText('Activity details', { exact: true }).first().locator('..').getByText('Activity details', { exact: true }).count();
  await screenshot(owner.page, '07-evidence-1280');
  await owner.page.setViewportSize({ width: 390, height: 844 });
  await screenshot(owner.page, '10-mobile-workspace-390');
  assert.ok(await owner.page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1));
  await owner.page.setViewportSize({ width: 1280, height: 900 });
  const head = owner.page.locator('[data-day-head]').first();
  if (await head.getAttribute('aria-expanded') !== 'true') await head.click();
  const time = owner.page.locator('[data-cw-card-type="time"]').first();
  await time.getByRole('button', { name: /Edit start time/ }).click();
  const input = time.locator('input[type="time"]');
  await input.fill('10:00');
  await screenshot(owner.page, '08-manual-edit-1280');
  await input.press('Enter');
  if (await input.count()) await input.blur();
  const waitSaved = async () => {
    for (let i = 0; i < 80; i++) {
      const response = await api(owner, workspacePath);
      if (response.body.time_cards[0]?.time_value === 10) return response.body;
      await sleep(250);
    }
    const response = await api(owner, workspacePath);
    throw new Error('Time edit did not persist: ' + JSON.stringify(response.body.time_cards.map(c => c.time_value)));
  };
  const edited = await waitSaved();
  assert.ok(edited.itinerary_revision > initial.body.itinerary_revision);
  assert.deepEqual(edited.activity_cards.map(c => c.id), initial.body.activity_cards.map(c => c.id));
  assert.equal(edited.projection[0].evidence.duration.source, 'unknown');
  assert.equal(edited.projection[1].evidence.incoming_route.state, 'invalidated');
  const validation = await api(owner, '/api/trips/' + owner.trip.id + '/final-plan/validate');
  assert.equal(validation.body.itinerary_revision, edited.itinerary_revision);
  assert.equal(validation.body.validation_status, 'blocked');
  await owner.page.getByRole('button', { name: 'Check approval readiness' }).click();
  await owner.page.getByText('Validation blocked', { exact: true }).waitFor();
  await owner.page.getByText('Route outdated after editing', { exact: true }).waitFor();
  await screenshot(owner.page, '09-blocked-approval-1280');
  assert.equal((await api(owner, '/api/trips/' + owner.trip.id + '/final-plan/export')).status, 409);
  assert.ok(await owner.page.getByRole('button', { name: 'Approve', exact: true }).isDisabled());
  await owner.page.setViewportSize({ width: 1280, height: 1600 });
  const requests = [];
  const passiveValidations = [];
  owner.page.on('request', r => { if (r.method() === 'POST' && r.url().includes('/card-operations')) requests.push(r.url()) });
  owner.page.on('request', r => { if (r.url().endsWith('/final-plan/validate')) passiveValidations.push(r.url()) });
  const read = async () => (await api(owner, workspacePath)).body;
  const card = id => owner.page.locator(`[data-cw-card-id="${id}"]`);
  const activities = edited.activity_cards.map(c => c.id);
  const times = edited.time_cards.map(c => c.id);
  assert.ok(activities.length >= 3 && times.length >= 3);
  evidenceSnapshot('11-before-pointer', edited);
  // Keep the details expanded while moving a card through the real preview.
  await card(activities[1]).getByText('Activity details', { exact: true }).click();
  await pointerMove(owner, activities[1], card(activities[0]), 'activity', { checkGeometry: true });
  let reordered = await read();
  assert.deepEqual(lane(reordered, 'time'), lane(edited, 'time'));
  assert.notDeepEqual(reordered.activity_cards.map(c => c.id), activities);
  await pointerMove(owner, activities[2], card(activities[1]), 'activity');
  let repeated = await read();
  evidenceSnapshot('11a-after-activity-moves', repeated);
  assert.deepEqual(lane(repeated, 'time'), lane(edited, 'time'));
  assert.equal(repeated.activity_cards[0].id, activities[2]);
  await pointerMove(owner, times[1], card(times[0]), 'time');
  const timeMoved = await read();
  evidenceSnapshot('11b-after-time-move', timeMoved);
  assert.deepEqual(lane(timeMoved, 'activity'), lane(repeated, 'activity'));
  assert.deepEqual(Object.fromEntries(timeMoved.time_cards.map(c => [c.id, c.time_value])),
    Object.fromEntries(repeated.time_cards.map(c => [c.id, c.time_value])));
  assert.notDeepEqual(timeMoved.time_cards.map(c => c.id), repeated.time_cards.map(c => c.id));
  const day2 = owner.page.locator('[data-day-head]').nth(1);
  if (await day2.getAttribute('aria-expanded') !== 'true') await day2.click();
  const day2Date = await day2.getAttribute('data-day-date');
  const day2Activity = edited.activity_cards.find(c => c.day_date === day2Date);
  const day2Time = edited.time_cards.find(c => c.day_date === day2Date);
  assert.ok(day2Activity && day2Time);
  await pointerMove(owner, activities[2], card(day2Activity.id), 'activity', { bottom: true });
  const crossActivity = await read();
  evidenceSnapshot('11c-after-cross-day-activity', crossActivity);
  assert.notEqual(crossActivity.activity_cards.find(c => c.id === activities[2]).day_date, edited.activity_cards[0].day_date);
  assert.deepEqual(lane(crossActivity, 'time'), lane(timeMoved, 'time'));
  await pointerMove(owner, times[1], card(day2Time.id), 'time', { bottom: true });
  const crossTime = await read();
  evidenceSnapshot('11d-after-cross-day-time', crossTime);
  assert.notEqual(crossTime.time_cards.find(c => c.id === times[1]).day_date, edited.time_cards[0].day_date);
  assert.deepEqual(lane(crossTime, 'activity'), lane(crossActivity, 'activity'));
  const writesBefore = requests.length;
  await pointerMove(owner, activities[0], card(activities[1]), 'activity', { cancel: true });
  await pointerMove(owner, activities[0], card(times[0]), 'activity', { invalid: true });
  assert.equal(requests.length, writesBefore, 'cancel and invalid target send no writes');
  const afterCancel = await read();
  assert.deepEqual(lane(afterCancel, 'activity'), lane(crossTime, 'activity'));
  assert.deepEqual(lane(afterCancel, 'time'), lane(crossTime, 'time'));
  evidenceSnapshot('12-after-pointer', afterCancel);
  record('pointer-drag', { result: 'PASS', before: edited.itinerary_revision, after: afterCancel.itinerary_revision,
    writes: requests.length });
  const row = owner.page.locator('[data-cw-card-type="activity"]').first();
  await row.getByRole('button', { name: /Discuss / }).click();
  await row.getByRole('button', { name: 'Add group note' }).click();
  await row.getByLabel('Group note').fill('Meet here together.');
  await row.getByRole('button', { name: 'Post note' }).click();
  await row.getByText('Meet here together.').waitFor();
  await row.getByRole('button', { name: 'Add group note' }).click();
  await row.getByLabel('Group note').fill('Second group note.');
  await row.getByRole('button', { name: 'Post note' }).click();
  await row.getByText('Second group note.').waitFor();
  await sleep(1500);
  assert.equal(passiveValidations.length, 0, 'collaboration must not reload validation');
  await row.getByRole('button', { name: /Mark .* as booked/ }).click();
  await row.getByRole('button', { name: /Remove booked status/ }).waitFor();
  await member.page.goto(web + '/trip-app/index.html#/trip/' + owner.trip.id + '/plan');
  await member.page.locator('[data-cw-card-type="activity"]').first().waitFor();
  assert.equal(await member.page.getByRole('button', { name: /Mark .* as booked/ }).count(), 0);
  const beforeMemberEdit = await read();
  const memberCard = beforeMemberEdit.activity_cards.at(-1);
  const memberEdit = await api(member, '/api/plans/' + owner.trip.plan_id + '/card-operations', {
    method: 'POST', headers: { 'Idempotency-Key': randomUUID() },
    body: JSON.stringify({ operations: [{ action: 'replace_activity_card', card_id: memberCard.id,
      expected_version: memberCard.card_version, patch: { title: 'Member updated fixture' } }] }),
  });
  assert.equal(memberEdit.status, 200);
  const staleApproval = await api(owner, '/api/trips/' + owner.trip.id + '/final-plan/approve', {
    method: 'POST', body: JSON.stringify({ plan_id: beforeMemberEdit.plan_id,
      itinerary_revision: beforeMemberEdit.itinerary_revision }),
  });
  assert.equal(staleApproval.status, 409);
  assert.ok((await read()).itinerary_revision > beforeMemberEdit.itinerary_revision);
  record('member-edit-stale-approval', { result: 'PASS', status: staleApproval.status });
  record('acceptance', { result: 'PASS', initialRevision: initial.body.itinerary_revision,
    editedRevision: edited.itinerary_revision, validation: validation.body.validation_status,
    blockers: validation.body.blocking_issues.map(i => i.code) });
  await owner.page.goto(web + '/trip-app/index.html#/create');
  const control = await createTrip(owner, 'Lisbon', 1);
  owner.trip = control;
  await preferences(owner);
  await owner.page.getByRole('button', { name: 'Generate itinerary' }).waitFor();
  await generate(owner);
  const passed = await api(owner, '/api/trips/' + control.id + '/final-plan/validate');
  assert.equal(passed.body.validation_status, 'passed', JSON.stringify(passed.body.blocking_issues));
  const controlStatus = (await api(owner, '/api/trips/' + control.id + '/final-plan')).body;
  const controlWorkspace = (await api(owner, '/api/plans/' + control.plan_id + '/workspace')).body;
  writeFileSync(path.join(artifactDir, '14-lisbon-revision.json'), JSON.stringify({
    workspace: { plan_id: controlWorkspace.plan_id, itinerary_revision: controlWorkspace.itinerary_revision },
    status: { plan_id: controlStatus.plan_id, itinerary_revision: controlStatus.itinerary_revision },
    validation: { plan_id: passed.body.plan_id, itinerary_revision: passed.body.itinerary_revision,
      validation_status: passed.body.validation_status },
  }, null, 2));
  // Perturb real responses only for the revision-race check. The product
  // journey and all writes still use the real local API.
  const approve = owner.page.getByRole('button', { name: 'Approve', exact: true });
  const exportButton = owner.page.getByRole('button', { name: 'Download itinerary' });
  const check = owner.page.getByRole('button', { name: 'Check approval readiness' });
  for (const endpoint of ['status', 'validation']) {
    const pattern = endpoint === 'status' ? /\/final-plan$/ : /\/final-plan\/validate$/;
    let intercepted = false;
    let observed
    const observedResponse = new Promise(resolve => { observed = resolve })
    const handler = async route => {
      if (intercepted) return route.continue();
      intercepted = true;
      const response = await route.fetch();
      const body = await response.json();
      body.itinerary_revision += 1;
      await route.fulfill({ response, json: body });
      observed();
    };
    await owner.page.route(pattern, handler);
    await check.click();
    await observedResponse;
    await owner.page.getByText('The itinerary and approval status need to sync.', { exact: false }).first().waitFor();
    for (let i = 0; i < 80 && !(await check.isVisible() && await check.isEnabled()); i++) await sleep(250);
    assert.ok(intercepted);
    assert.ok(await approve.isDisabled() && await exportButton.isDisabled());
    await owner.page.unroute(pattern, handler);
    await check.waitFor();
    record('revision-mismatch', { endpoint, result: 'PASS' });
  }
  await owner.page.getByRole('button', { name: 'Check approval readiness' }).click();
  for (let i = 0; i < 80 && !(await approve.isEnabled()); i++) await sleep(250);
  assert.ok(await approve.isEnabled());
  const approved = owner.page.waitForResponse(r => r.request().method() === 'POST'
    && new URL(r.url()).pathname.endsWith('/final-plan/approve'));
  await approve.click();
  assert.equal((await approved).status(), 200);
  const download = owner.page.waitForEvent('download');
  await owner.page.getByRole('button', { name: 'Download itinerary' }).click();
  const file = await download;
  assert.ok((await file.suggestedFilename()).endsWith('.html'));
  await screenshot(owner.page, '15-lisbon-approved-desktop');
  record('approved-export', { result: 'PASS', revision: passed.body.itinerary_revision });
  const video = owner.page.video();
  await owner.context.close();
  if (video) renameSync(await video.path(), path.join(artifactDir, 'product-journey.webm'));
} finally {
  await browser.close();
}
