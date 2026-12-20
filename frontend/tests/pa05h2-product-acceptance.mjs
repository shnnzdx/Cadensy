import assert from 'node:assert/strict';
import { readFileSync, mkdirSync, existsSync, renameSync } from 'node:fs';
import path from 'node:path';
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
  await page.getByLabel('End date').fill('2027-07-10');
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
  const marker = owner.page.locator('.leafletTripMarker').nth(1);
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
  await owner.page.getByText('Validation blocked', { exact: true }).waitFor();
  await owner.page.getByText('Route outdated after editing', { exact: true }).waitFor();
  await screenshot(owner.page, '09-blocked-approval-1280');
  assert.equal((await api(owner, '/api/trips/' + owner.trip.id + '/final-plan/export')).status, 409);
  assert.ok(await owner.page.getByRole('button', { name: 'Approve', exact: true }).isDisabled());
  const firstId = edited.projection[0].activity_card_id;
  const handle = owner.page.locator('[data-cw-card-type="activity"]').first().getByRole('button', { name: /Drag activity/ });
  await handle.focus();
  await handle.press('ArrowDown');
  let reordered;
  for (let i = 0; i < 80; i++) {
    reordered = (await api(owner, workspacePath)).body;
    if (reordered.projection[0].activity_card_id !== firstId) break;
    await sleep(250);
  }
  assert.notEqual(reordered.projection[0].activity_card_id, firstId);
  assert.deepEqual(reordered.time_cards.map(c => c.id), edited.time_cards.map(c => c.id));
  const row = owner.page.locator('[data-cw-card-type="activity"]').first();
  await row.getByRole('button', { name: /Discuss / }).click();
  await row.getByRole('button', { name: 'Add group note' }).click();
  await row.getByLabel('Group note').fill('Meet here together.');
  await row.getByRole('button', { name: 'Post note' }).click();
  await row.getByText('Meet here together.').waitFor();
  await row.getByRole('button', { name: /Mark .* as booked/ }).click();
  await row.getByRole('button', { name: /Remove booked status/ }).waitFor();
  await member.page.goto(web + '/trip-app/index.html#/trip/' + owner.trip.id + '/plan');
  await member.page.locator('[data-cw-card-type="activity"]').first().waitFor();
  assert.equal(await member.page.getByRole('button', { name: /Mark .* as booked/ }).count(), 0);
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
  const approve = owner.page.getByRole('button', { name: 'Approve', exact: true });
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
  record('approved-export', { result: 'PASS', revision: passed.body.itinerary_revision });
  const video = owner.page.video();
  await owner.context.close();
  if (video) renameSync(await video.path(), path.join(artifactDir, 'product-journey.webm'));
} finally {
  await browser.close();
}
