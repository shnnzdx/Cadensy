import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { readFileSync, mkdirSync, writeFileSync, existsSync } from 'node:fs';
import path from 'node:path';
import { chromium } from '@playwright/test';

const accounts = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const web = process.env.CADENSY_E2E_FRONTEND_URL;
const results = [];
const artifactDir = process.env.CADENSY_E2E_ARTIFACT_DIR;
if (!artifactDir) throw new Error('Missing owned acceptance artifact directory');
mkdirSync(artifactDir, { recursive: true });
const git = (...args) => execFileSync('git', args, { cwd: '..', encoding: 'utf8' }).trim();
const sourceSha = git('rev-parse', 'HEAD');
// The runner rebuilds the generated embedded Trip preview before browser startup.
const sourceClean = !git('status', '--porcelain', '--untracked-files=all', '--', '.', ':(exclude)frontend/public/trip-app');
const selection = process.env.PA04D_ONLY || 'ALL';
if (!['ALL', 'A', 'B', 'C', 'D', 'E'].includes(selection)) throw new Error('Invalid scenario selection');
async function screenshot(page, name) {
  await page.screenshot({ path: path.join(artifactDir, name + '.png') });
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
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, acceptDownloads: true });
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
  await page.getByLabel('Trip name').fill('PA04D ' + city);
  await page.getByLabel('Destination').fill(city);
  await page.getByLabel('Expected group size').fill(String(size));
  await page.getByLabel('Start date').fill('2027-07-10');
  await page.getByLabel('End date').fill('2027-07-13');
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
async function preferences(session, interest = 'Culture', budget = '100', shareBudget = false) {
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
function databaseCheck(trip) {
  const out = execFileSync(process.env.CADENSY_PA04D_PYTHON,
    ['scripts/pa04d_fixture.py', 'check', trip.id], { cwd: '../backend', encoding: 'utf8' });
  return JSON.parse(out);
}
async function verifyPublication(session) {
  const { trip } = session;
  const check = databaseCheck(trip);
  assert.ok(check.published && check.activities >= 2 && check.times >= 2);
  assert.ok(check.range_costs >= 1 && check.routes >= 1 && check.hours >= 2);
  assert.ok(check.place_identities >= 2 && check.bound_routes >= 1);
  assert.ok(check.route_buffers.includes(10));
  const workspace = await api(session, '/api/plans/' + trip.plan_id + '/workspace');
  assert.equal(workspace.status, 200);
  assert.ok(workspace.body.activity_cards.length >= 2 && workspace.body.time_cards.length >= 2);
  record('publication-evidence', check);
  return workspace.body;
}
async function openDay(session) {
  const head = session.page.locator('[data-day-head]').first();
  await head.waitFor();
  if (await head.getAttribute('aria-expanded') !== 'true') await head.click();
}
async function editTime(session, index, value) {
  const [hours, minutes] = value.split(':').map(Number);
  const expected = hours + minutes / 60;
  for (let attempt = 0; attempt < 2; attempt++) {
    await session.page.reload({ waitUntil: 'domcontentloaded' });
    const card = session.page.locator('[data-cw-card-type="time"]').nth(index);
    await card.waitFor({ state: 'attached' });
    await openDay(session);
    await card.getByRole('button', { name: /Edit start time/ }).click();
    const input = card.locator('input[type="time"]');
    const saved = session.page.waitForResponse(r => r.request().method() === 'POST'
      && new URL(r.url()).pathname.endsWith('/card-operations'), { timeout: 6000 }).catch(() => null);
    await input.fill(value);
    await input.press('Enter');
    if (await input.count()) await input.blur();
    await saved;
    const read = await api(session, '/api/plans/' + session.trip.plan_id + '/workspace');
    if (read.body.time_cards[index]?.time_value === expected) {
      await session.page.reload({ waitUntil: 'domcontentloaded' });
      record('time-edited', { index });
      return;
    }
  }
  assert.fail('The requested time edit did not persist after refreshing');
}
async function approve(session) {
  // Each participant may still hold a pre-edit revision in their own tab.
  await session.page.reload({ waitUntil: 'domcontentloaded' });
  await session.page.getByRole('button', { name: 'Approve', exact: true }).waitFor();
  const saved = session.page.waitForResponse(r => r.request().method() === 'POST'
    && new URL(r.url()).pathname.endsWith('/final-plan/approve'));
  await session.page.getByRole('button', { name: 'Approve', exact: true }).click();
  assert.equal((await saved).status(), 200, 'Approval must bind the current revision');
}
async function exportPlan(session, city) {
  const promise = session.page.waitForEvent('download', { timeout: 30000 });
  await session.page.getByRole('button', { name: 'Download itinerary', exact: true }).click();
  const download = await promise;
  const html = readFileSync(await download.path(), 'utf8');
  assert.ok(html.includes('PA04D ' + city) && html.includes(city + ' Museum') && html.includes(city + ' Garden'));
  assert.ok(html.indexOf(city + ' Museum') < html.indexOf(city + ' Garden'));
  assert.ok(html.includes('USD 18.00–22.00 per person (verified range)'));
  assert.ok(!html.includes('73.42') && !html.includes('81.73'));
  const workspace = await api(session, '/api/plans/' + session.trip.plan_id + '/workspace');
  for (const card of workspace.body.time_cards) {
    const hour = Math.floor(card.time_value);
    const minute = Math.round((card.time_value % 1) * 60);
    const label = String(hour).padStart(2, '0') + ':' + String(minute).padStart(2, '0');
    assert.ok(html.includes('<time>' + label + '</time>'));
  }
  const final = await api(session, '/api/trips/' + session.trip.id + '/final-plan');
  assert.ok(html.includes('revision ' + final.body.itinerary_revision + '</p>'));
  record('export', { city, extension: path.extname(download.suggestedFilename()) });
}
async function invite(session) {
  await session.page.getByRole('link', { name: 'Invite', exact: true }).click();
  await session.page.getByRole('button', { name: '生成新链接' }).click();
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
  if (!process.env.PA04D_ONLY || process.env.PA04D_ONLY === 'A') {
  const owner = await login(browser, accounts[0]);
  owner.trip = await createTrip(owner, 'Chicago', 1);
  await preferences(owner);
  await generate(owner);
  await verifyPublication(owner);
  await screenshot(owner.page, 'solo-workspace');
  await editTime(owner, 1, '12:15');
  assert.equal(databaseCheck(owner.trip).bound_routes, 0);
  await editTime(owner, 1, '12:00');
  assert.equal(databaseCheck(owner.trip).bound_routes, 1);
  await approve(owner);
  await exportPlan(owner, 'Chicago');
  record('A', { result: 'PASS', level: 'L3' });

  }
  if (!process.env.PA04D_ONLY || process.env.PA04D_ONLY === 'B') {
  const group = await login(browser, accounts[0]);
  group.trip = await createTrip(group, 'New York City', 3);
  const url = await invite(group);
  const a = await join(browser, accounts[1], url);
  const b = await join(browser, accounts[2], url);
  a.trip = b.trip = group.trip;
  await preferences(a, 'Nature', '73.42');
  await preferences(b, 'Food', '81.73');
  await group.page.getByRole('link', { name: /preferences/i }).first().click();
  await preferences(group);
  await generate(group);
  const ws = await verifyPublication(group);
  for (const member of [a, b]) {
    const read = await api(member, '/api/plans/' + group.trip.plan_id + '/workspace');
    assert.equal(read.status, 200);
    assert.deepEqual(read.body.activity_cards.map(x => x.id), ws.activity_cards.map(x => x.id));
    await member.page.goto(web + '/trip-app/index.html#/trip/' + group.trip.id + '/plan');
    await member.page.getByText('Final Plan Approval', { exact: true }).waitFor();
  }
  assert.equal(databaseCheck(group.trip).members, 3);
  record('B-workspace', { result: 'PASS', level: 'L3' });
  for (const member of [a, b]) {
    const shared = await api(member, '/api/plans/' + group.trip.plan_id + '/workspace');
    assert.ok(!JSON.stringify(shared.body).includes('73.42') && !JSON.stringify(shared.body).includes('81.73'));
  }
  const staleCard = ws.time_cards[1];
  await editTime(group, 1, '10:30');
  assert.equal(databaseCheck(group.trip).bound_routes, 0);
  const stale = await api(a, '/api/plans/' + group.trip.plan_id + '/card-operations', {
    method: 'POST', headers: { 'Idempotency-Key': 'pa04d-stale-card-001' },
    body: JSON.stringify({ operations: [{ action: 'update_time_card', card_id: staleCard.id,
      expected_version: staleCard.card_version, patch: { time_value: 11 } }] })
  });
  assert.equal(stale.status, 409);
  await openDay(a);
  await a.page.waitForFunction(() => [...document.querySelectorAll('[data-cw-card-type="time"]')]
    .some(c => c.dataset.cwTimeValue === '10.5'), { timeout: 15000 });
  await approve(group);
  await approve(a);
  await approve(b);
  const blocked = await api(group, '/api/trips/' + group.trip.id + '/final-plan/export');
  assert.equal(blocked.status, 409);
  await editTime(a, 1, '12:00');
  await editTime(b, 0, '10:15');
  await editTime(b, 0, '10:00');
  await approve(group);
  await approve(a);
  await approve(b);
  await exportPlan(group, 'New York City');
  record('F', { result: 'PASS', level: 'L3' });
  record('B', { result: 'PASS', level: 'L3' });
  }
  if (!process.env.PA04D_ONLY || process.env.PA04D_ONLY === 'C') {
    const owner = await login(browser, accounts[0]);
    owner.trip = await createTrip(owner, 'Tokyo', 2);
    const url = await invite(owner);
    const member = await join(browser, accounts[1], url);
    member.trip = owner.trip;
    await owner.page.getByRole('link', { name: /preferences/i }).first().click();
    await preferences(owner);
    await generate(owner);
    const before = await verifyPublication(owner);
    const runPath = '/api/trips/' + owner.trip.id + '/generation-runs/current';
    const status = await api(owner, runPath);
    assert.ok(status.body.disclosures.includes('PREFERENCES_INCOMPLETE'));
    const memberStatus = await api(member, runPath);
    assert.deepEqual(memberStatus.body.disclosures, []);
    await owner.page.reload({ waitUntil: 'domcontentloaded' });
    await owner.page.getByText(/Some members have not submitted preferences/).waitFor();
    await preferences(member, 'Nature');
    await owner.page.reload({ waitUntil: 'domcontentloaded' });
    const after = await api(owner, runPath);
    assert.equal(after.body.run_id, status.body.run_id);
    assert.ok(!after.body.disclosures.includes('PREFERENCES_INCOMPLETE'));
    const refreshed = await api(owner, '/api/plans/' + owner.trip.plan_id + '/workspace');
    assert.deepEqual(refreshed.body.activity_cards.map(c => c.id), before.activity_cards.map(c => c.id));
    record('C', { result: 'PASS', level: 'L3' });
  }
  if (!process.env.PA04D_ONLY || process.env.PA04D_ONLY === 'D') {
    for (const [city, budget] of [['Unverified', '100'], ['Violated', '5'], ['Optional', '']]) {
      const owner = await login(browser, accounts[0]);
      owner.trip = await createTrip(owner, city, 1);
      await preferences(owner, 'Culture', budget, Boolean(budget));
      await startRun(owner);
      const result = await terminal(owner);
      const check = databaseCheck(owner.trip);
      if (city === 'Optional') {
        assert.equal(result.state, 'succeeded');
        assert.ok(check.published);
        assert.ok(check.unknown_costs >= 1);
      } else {
        assert.equal(result.state, 'blocked');
        assert.equal(check.published, false);
        assert.equal(check.activities, 0);
        assert.equal(check.times, 0);
        const response = owner.page.waitForResponse(r => r.request().method() === 'POST' && new URL(r.url()).pathname.endsWith('/retry'));
        await owner.page.getByRole('button', { name: 'Retry generation' }).click();
        assert.equal((await response).status(), 202);
        const retry = await terminal(owner);
        assert.equal(retry.state, 'blocked');
        assert.notEqual(retry.run_id, result.run_id);
        assert.equal(databaseCheck(owner.trip).activities, 0);
      }
      if (city === 'Unverified') assert.equal(result.safe_reason_code, 'REQUIRED_BUDGET_UNVERIFIED');
      if (city === 'Violated') assert.equal(result.safe_reason_code, 'REQUIRED_BUDGET_EXCEEDED');
      record('D-case', { case: city, state: result.state, reason: result.safe_reason_code });
      await owner.context.close();
    }
    record('D', { result: 'PASS', level: 'L3 + L2 + L1', scope: 'budget and optional cost in browser; goal, proof and stale input in integration and contract tests' });
  }
  if (!process.env.PA04D_ONLY || process.env.PA04D_ONLY === 'E') {
    const owner = await login(browser, accounts[0]);
    const otherTrip = await createTrip(owner, 'Chicago', 1);
    await owner.page.goto(web + '/trip-app/index.html#/create');
    owner.trip = await createTrip(owner, 'Lifecycle', 2);
    const inviteUrl = await invite(owner);
    const member = await join(browser, accounts[1], inviteUrl);
    member.trip = owner.trip;
    await owner.page.getByRole('link', { name: /preferences/i }).first().click();
    await preferences(owner);
    const run = await startRun(owner);
    const control = process.env.CADENSY_E2E_RUNTIME_CONTROL_DIR;
    for (let i = 0; i < 200 && !existsSync(path.join(control, 'pa04d-entered')); i++) await sleep(50);
    assert.ok(existsSync(path.join(control, 'pa04d-entered')));
    const currentPath = '/api/trips/' + owner.trip.id + '/generation-runs/current';
    const current = await api(owner, currentPath);
    assert.equal(current.body.run_id, run.run_id);
    assert.equal(current.body.phase, 'researching');
    const duplicate = await api(owner, '/api/trips/' + owner.trip.id + '/plans/generate', {
      method: 'POST', headers: { 'Idempotency-Key': 'pa04d-duplicate-start' }
    });
    assert.equal(duplicate.body.run_id, run.run_id);
    const memberStatus = await api(member, currentPath);
    assert.deepEqual(memberStatus.body.disclosures, []);
    const memberCancel = await api(member, '/api/trips/' + owner.trip.id + '/generation-runs/' + run.run_id + '/cancel', { method: 'POST' });
    assert.ok([403, 404].includes(memberCancel.status));
    await owner.page.reload({ waitUntil: 'domcontentloaded' });
    await owner.page.getByRole('button', { name: 'Cancel generation' }).waitFor();
    await screenshot(owner.page, 'active-generation');
    const url = owner.page.url();
    await owner.page.goto(web + '/trip-app/index.html#/trip/' + otherTrip.id + '/plan');
    await owner.page.getByRole('link', { name: /preferences/i }).first().waitFor();
    await owner.page.goto(url);
    await owner.page.getByRole('button', { name: 'Cancel generation' }).waitFor();

    await owner.page.close();
    owner.page = await owner.context.newPage();
    let connections = 0;
    let statusReads = 0;
    await owner.page.route(/\/api\/trips\/[^/]+\/events(?:\?|$)/, async route => {
      connections++;
      if (connections === 1) await route.abort('failed');
      else await route.continue();
    });
    owner.page.on('response', response => {
      if (new URL(response.url()).pathname.endsWith('/generation-runs/current')) statusReads++;
    });
    await owner.page.goto(url);
    await owner.page.getByRole('button', { name: 'Cancel generation' }).waitFor();
    for (let i = 0; i < 100 && (connections < 2 || statusReads < 2); i++) await sleep(100);
    assert.ok(connections >= 2 && statusReads >= 2);
    await owner.page.getByRole('button', { name: 'Cancel generation' }).click();
    writeFileSync(path.join(control, 'pa04d-release'), 'release');
    const cancelled = await terminal(owner);
    assert.equal(cancelled.state, 'cancelled');
    assert.equal(databaseCheck(owner.trip).published, false);
    const retryResponse = owner.page.waitForResponse(r => r.request().method() === 'POST' && new URL(r.url()).pathname.endsWith('/retry'));
    await owner.page.getByRole('button', { name: 'Retry generation' }).click();
    assert.equal((await retryResponse).status(), 202);
    const retried = await terminal(owner);
    assert.equal(retried.state, 'succeeded');
    assert.notEqual(retried.run_id, run.run_id);
    await verifyPublication(owner);
    const me = await api(member, '/api/me');
    const facts = await api(owner, '/api/trips/' + owner.trip.id + '/preferences/me');
    const removal = await api(owner, '/api/trips/' + owner.trip.id + '/members/' + me.body.membership_id, {
      method: 'DELETE', headers: { 'Idempotency-Key': 'pa04d-remove-member',
        'X-Expected-Trip-Facts-Revision': facts.factsRevision }
    });
    assert.equal(removal.status, 200);
    const revoked = await api(member, currentPath);
    assert.ok([403, 404].includes(revoked.status));
    const revokedCancel = await api(member, '/api/trips/' + owner.trip.id + '/generation-runs/' + retried.run_id + '/cancel', { method: 'POST' });
    assert.ok([403, 404].includes(revokedCancel.status));
    record('E', { result: 'PASS', level: 'L3', connections, statusReads });
  }
} catch (error) {
  record('acceptance-error', { kind: error.name, message: String(error.message).split('\n').slice(0, 4).join(' ')
    .replace(/https?:\/\/\S+/g, '[url]').replace(/73\.42|81\.73/g, '[redacted]') });
  process.exitCode = 1;
} finally {
  await browser.close();
  writeFileSync(path.join(artifactDir, 'acceptance.json'), JSON.stringify({
    source_sha: sourceSha, source_clean_excluding_generated_preview: sourceClean, selection,
    runtime: 'real-next-planner-and-generation-runner', model: 'pa04d-scripted-v1',
    providers: 'pa04d-frozen-v1', browser: 'chromium', results,
    exit_code: process.exitCode || 0
  }, null, 2) + '\n');
}
