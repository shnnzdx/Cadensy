// UI-only input preflight against the guarded PA-05H.2 disposable runtime.
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync, mkdirSync, renameSync } from 'node:fs';
import path from 'node:path';
import { chromium } from '@playwright/test';
import { randomUUID } from 'node:crypto';
import { api, executionMetrics, failureCategory, publicPreference, saveEvidence, screenshot, sleep, startRecording,
  visibleProgress, workspaceEvidence } from './pa05h2-stage-b-capture.mjs';

const accounts = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const web = process.env.CADENSY_E2E_FRONTEND_URL;
const out = process.env.CADENSY_E2E_ARTIFACT_DIR;
assert.ok(web?.startsWith('http://localhost:') && out);
async function ready(url) {
  for (let i = 0; i < 240; i++) {
    try { if ((await fetch(url)).ok) return; } catch {}
    await new Promise(resolve => setTimeout(resolve, 250));
  }
  throw new Error('Local runtime did not become ready');
}
await ready(web + '/login');
await ready('http://127.0.0.1:8000/api/health');
mkdirSync(out, { recursive: true });
const browser = await chromium.launch({ headless: true });
const registry = path.join(process.env.CADENSY_E2E_RUNTIME_CONTROL_DIR, 'trip-cities.json');
const mapping = {};
const results = [];
let actionEvents = [];
const record = (step, data = {}) => actionEvents.push({ step, ...data });
const scenarios = [
  { city: 'Chicago', start: '2027-05-15', end: '2027-05-16', currency: 'USD', size: 2,
    organizer: ['Architecture', 'History', 'Museums — The Art Institute of Chicago'],
    member: ['Architecture', 'Culture', 'Chicago Architecture Center'], pace: 'Balanced', max: '240', walking: true },
  { city: 'Lisbon', start: '2027-06-12', end: '2027-06-13', currency: 'EUR', size: 1,
    organizer: ['Local culture', 'Food and cafes', 'Scenic viewpoints and neighborhoods'], pace: 'Relaxed' },
  { city: 'Paris', start: '2027-07-10', end: '2027-07-11', currency: 'EUR', size: 2,
    organizer: ['Art', 'Museums', 'Architecture'], member: ['Neighborhoods', 'Photography', 'Cafes and food'],
    pace: 'Balanced', ideal: '300' },
];
async function session(account) {
  const context = await browser.newContext();
  await context.route('**/*', route => ['localhost', '127.0.0.1'].includes(new URL(route.request().url()).hostname)
    ? route.continue() : route.abort());
  const page = await context.newPage();
  page.setDefaultTimeout(25000);
  await page.goto(web + '/login', { waitUntil: 'networkidle' });
  await page.locator('#email').fill(account.email);
  await page.locator('#password').fill(account.password);
  await page.getByRole('button', { name: /log in/i }).click();
  await page.waitForURL(web + '/trip');
  await page.goto(web + '/trip-app/index.html#/create');
  return { context, page };
}
async function preferences(page, interests, scenario, member = false) {
  await page.getByRole('link', { name: /preferences/i }).first().click();
  if (!member && scenario.max) await page.locator('#pe2-max-budget').fill(scenario.max);
  if (!member && scenario.ideal) await page.locator('#pe2-ideal-budget').fill(scenario.ideal);
  for (const interest of interests) {
    const general = page.locator('[data-section="general-interests"]').getByRole('button', { name: interest, exact: true });
    if (await general.count()) await general.click();
    else {
      await page.getByPlaceholder('e.g. Specialty coffee, indie bookstores').fill(interest);
      await page.locator('.pe2CustomInputGroup').getByRole('button', { name: 'Add' }).click();
    }
  }
  await page.getByRole('radio', { name: new RegExp('^' + scenario.pace) }).check();
  if (member && scenario.walking) {
    await page.getByText('I have specific requirements', { exact: true }).click();
    await page.getByRole('button', { name: /Add something that is not negotiable/ }).click();
    await page.getByRole('button', { name: /I can't walk far/ }).click();
    await page.getByLabel('Km per day').fill('5');
    await page.locator('.needDraftActions').getByRole('button', { name: 'Add' }).click();
    await page.locator('.savedNeed').waitFor();
  } else await page.getByText('No additional requirements', { exact: true }).click();
  const saved = page.waitForResponse(r => r.request().method() === 'PUT' && new URL(r.url()).pathname.endsWith('/preferences/me'));
  await page.getByRole('button', { name: 'Save preferences' }).click();
  try { assert.equal((await saved).status(), 200); }
  catch {
    const errors = await page.locator('.formError, [role="alert"], .needsHint').allTextContents();
    throw new Error('Preference save blocked: ' + errors.filter(t => /required|before|choose|budget|finish|wait|retry/i.test(t))
      .map(t => t.slice(0, 160)).join(' | '));
  }
  await page.getByRole('heading', { name: 'My preferences' }).waitFor({ state: 'hidden' });
}
// Adapted from the existing PA-05H.2 pointer helper. Screenshots use the sanitized capture path.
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

  if (cancel) await page.keyboard.press('Escape')
  if (cancel || invalid) {
    await page.mouse.up()
    await sleep(300)
    return
  }
  const response = page.waitForResponse(r => r.request().method() === 'POST' && r.url().includes('/card-operations'), { timeout: 10000 }).catch(() => null)
  await page.mouse.up()
  await sleep(500)
  record('pointer-drop', { type })
  const result = await response
  assert.ok(result, `${type} pointer move did not submit`)
  assert.equal(result.status(), 200, `${type} pointer move accepted`)
  await page.locator('.itineraryCanvas.isDragging').waitFor({ state: 'hidden' })
}

async function submitted(session, trip, interests) {
  session.trip = trip;
  const response = await api(session, '/api/trips/' + trip.id + '/preferences/me');
  assert.equal(response.status, 200);
  return publicPreference(response.body, interests);
}

async function manualJourney(owner, member, planId, directory) {
  const workspace = '/api/plans/' + planId + '/workspace';
  const read = async () => {
    const r = await api(owner, workspace);
    assert.equal(r.status, 200);
    return r.body;
  };
  const snap = async name => saveEvidence(directory, name, workspaceEvidence(await read()));
  const move = async (...args) => {
    try { await pointerMove(...args); }
    catch (error) {
      await owner.page.keyboard.press('Escape').catch(() => {});
      await owner.page.mouse.up().catch(() => {});
      throw error;
    }
  };
  const step = async (name, work) => {
    try {
      await work();
      await snap('after-' + name);
      await screenshot(owner.page, path.join(directory, 'desktop-' + name + '.png'));
      record(name, { result: 'completed' });
    } catch {
      record(name, { result: 'unavailable_or_failed' });
    }
    saveEvidence(directory, 'manual-actions', actionEvents);
  };
  const card = id => owner.page.locator('[data-cw-card-id="' + id + '"]');
  await step('manual-edit', async () => {
    const before = await read();
    const time = owner.page.locator('[data-cw-card-type="time"]').first();
    await time.getByRole('button', { name: /Edit start time/ }).click();
    const input = time.locator('input[type="time"]');
    const old = await input.inputValue();
    await input.fill(old === '10:15' ? '10:30' : '10:15');
    await input.press('Enter');
    if (await input.count()) await input.blur();
    for (let i = 0; i < 40; i++) {
      if ((await read()).itinerary_revision > before.itinerary_revision) return;
      await sleep(250);
    }
    throw new Error('Time edit was not persisted');
  });
  await step('independent-movement', async () => {
    const before = await read();
    const groups = new Map();
    for (const p of before.projection) {
      if (!groups.has(p.day_date)) groups.set(p.day_date, []);
      groups.get(p.day_date).push(p);
    }
    const pair = [...groups.values()].find(g => g.length >= 2);
    assert.ok(pair);
    const head = owner.page.locator('[data-day-head][data-day-date="' + pair[0].day_date + '"]');
    if (await head.count() && await head.getAttribute('aria-expanded') !== 'true') await head.click();
    await move(owner, pair[1].activity_card_id, card(pair[0].activity_card_id), 'activity');
    const moved = await read();
    assert.deepEqual(lane(moved, 'time'), lane(before, 'time'));
    const times = pair.map(p => p.time_card_id).filter(Boolean);
    assert.ok(times.length >= 2);
    await move(owner, times[1], card(times[0]), 'time');
    const after = await read();
    assert.deepEqual(lane(after, 'activity'), lane(moved, 'activity'));
  });
  await step('collaboration', async () => {
    const row = owner.page.locator('[data-cw-card-type="activity"]').first();
    await row.getByRole('button', { name: /Discuss / }).click();
    await row.getByRole('button', { name: 'Add group note' }).click();
    await row.getByLabel('Group note').fill('Please review this activity together.');
    await row.getByRole('button', { name: 'Post note' }).click();
    await row.getByText('Please review this activity together.').waitFor();
    if (member) {
      await member.page.goto(web + '/trip-app/index.html#/trip/' + owner.trip.id + '/plan');
      await member.page.locator('[data-cw-card-type="activity"]').first().waitFor();
      const current = await read();
      const card = current.activity_cards.at(-1);
      const changed = await api(member, '/api/plans/' + planId + '/card-operations', {
        method: 'POST', headers: { 'Idempotency-Key': randomUUID() },
        body: JSON.stringify({ operations: [{ action: 'replace_activity_card', card_id: card.id,
          expected_version: card.card_version, patch: { title: 'Group review' } }] }),
      });
      assert.equal(changed.status, 200);
    }
  });
  await step('approval', async () => {
    const approve = owner.page.getByRole('button', { name: 'Approve', exact: true });
    if (await approve.count() && await approve.first().isEnabled()) {
      const response = owner.page.waitForResponse(r => r.request().method() === 'POST'
        && new URL(r.url()).pathname.endsWith('/final-plan/approve'));
      await approve.first().click();
      record('final-approval-status', { status: (await response).status() });
    } else {
      const cardApproval = owner.page.locator('[data-cw-card-type="activity"]')
        .getByRole('button', { name: /^Approve/ });
      assert.ok(await cardApproval.count());
      await cardApproval.first().click();
      record('final-approval-status', { status: 'not_available' });
    }
  });
}
const lane = (body, type) => body[type + '_cards'].map(({ id, day_date, position_key, time_value }) =>
  ({ id, day_date, position_key, ...(type === 'time' ? { time_value } : {}) }));

try {
  const owner = await session(accounts[0]);
  const member = await session(accounts[1]);
  for (const s of scenarios.filter(s => !process.argv.includes('--paris-only') || s.city === 'Paris')) {
    await owner.page.goto(web + '/trip-app/index.html#/create', { waitUntil: 'networkidle' });
    await owner.page.getByRole('heading', { name: 'Create a trip' }).waitFor();
    for (const [label, value] of Object.entries({ 'Trip name': 'PA05H2 ' + s.city, Destination: s.city,
      'Start date': s.start, 'End date': s.end, 'Expected group size': String(s.size) }))
      await owner.page.getByLabel(label).fill(value);
    await owner.page.getByLabel('Trip currency').selectOption(s.currency);
    const created = owner.page.waitForResponse(r => r.request().method() === 'POST' && new URL(r.url()).pathname === '/api/trips');
    await owner.page.getByRole('button', { name: 'Create trip and continue' }).click();
    const createdResponse = await created;
    assert.equal(createdResponse.status(), 200);
    const trip = await createdResponse.json();
    await owner.page.getByRole('heading', { name: 'My preferences' }).waitFor();
    await preferences(owner.page, s.organizer, s);
    if (s.member) {
      await owner.page.getByRole('link', { name: 'Invite people' }).click();
      await owner.page.locator('.inviteManager').waitFor();
      await owner.page.getByRole('button', { name: /generate new link/i }).click();
      await owner.page.waitForFunction(() => document.querySelector('.inviteLinkField')?.value.startsWith('http'));
      const target = new URL(await owner.page.locator('.inviteLinkField').inputValue());
      assert.ok(['localhost', '127.0.0.1'].includes(target.hostname));
      target.protocol = new URL(web).protocol;
      target.host = new URL(web).host;
      await member.page.goto(target.href);
      await member.page.getByRole('button', { name: /Join as / }).click();
      await preferences(member.page, s.member, s, true);
    }
    const directory = path.join(out, s.city);
    mkdirSync(directory, { recursive: true });
    const evidence = { city: s.city, public_preferences: {
      organizer: await submitted(owner, trip, s.organizer),
      ...(s.member ? { member: await submitted(member, trip, s.member) } : {}),
    }, progress: [] };
    const save = () => saveEvidence(directory, 'journey', evidence);
    save();
    // Register only the trip just created through the UI. The worker accepts each city once.
    mapping[trip.id] = s.city;
    writeFileSync(registry + '.tmp', JSON.stringify(mapping));
    renameSync(registry + '.tmp', registry);
    await owner.page.getByRole('link', { name: 'Plan', exact: true }).click();
    // Never record the invitation or preference surface.
    await owner.page.getByRole('button', { name: 'Generate itinerary' }).waitFor();
    const stopRecording = startRecording(owner.page, path.join(directory, 'journey.webm'));
    try {
      const admitted = owner.page.waitForResponse(r => r.request().method() === 'POST'
        && new URL(r.url()).pathname.endsWith('/plans/generate'));
      evidence.request_started_at = new Date().toISOString();
      await owner.page.getByRole('button', { name: 'Generate itinerary' }).click();
      const admission = await admitted;
      evidence.admission_status = admission.status();
      evidence.admission_observed_at = new Date().toISOString();
      if (admission.status() !== 202) {
        const body = await admission.json().catch(() => null);
        const reason = typeof body?.detail === 'string' ? body.detail : body?.detail?.code;
        evidence.admission_category = failureCategory(reason, 'admission_rejected');
        await screenshot(owner.page, path.join(directory, 'desktop-admission.png'));
        results.push({ city: s.city, state: 'admission_rejected' });
        saveEvidence(out, 'scenarios', results);
        continue;
      }
      let state, run;
      for (let i = 0; i < 320; i++) {
        const visible = await visibleProgress(owner.page);
        if (visible && evidence.progress.at(-1)?.title !== visible) {
          evidence.progress.push({ observed_at: new Date().toISOString(), title: visible });
          save();
        }
        const response = await api(owner, '/api/trips/' + trip.id + '/generation-runs/current');
        assert.equal(response.status, 200);
        run = response.body;
        state = run.state;
        if (['succeeded', 'blocked', 'failed', 'cancelled', 'timed_out', 'interrupted'].includes(state)) break;
        await sleep(500);
      }
      evidence.terminal_observed_at = new Date().toISOString();
      evidence.state = state;
      try {
        evidence.backend = executionMetrics(trip.id);
        evidence.backend.reason = failureCategory(evidence.backend.reason, null);
      } catch { evidence.backend = { available: false }; }
      evidence.failure_category = state === 'succeeded' ? null : failureCategory(run?.safe_reason_code);
      save();
      await screenshot(owner.page, path.join(directory, 'desktop-terminal.png'));
      assert.ok(['succeeded', 'blocked', 'failed', 'cancelled', 'timed_out', 'interrupted'].includes(state),
        'Generation did not terminate');
      if (state === 'succeeded') {
        await owner.page.getByText('Final Plan Approval', { exact: true }).waitFor({ timeout: 30000 });
        const planId = run.published_plan_id;
        assert.ok(planId);
        const original = await api(owner, '/api/plans/' + planId + '/workspace');
        assert.equal(original.status, 200);
        // Persist the authoritative original before any edit, approval or collaboration.
        saveEvidence(directory, 'original-workspace', workspaceEvidence(original.body));
        await screenshot(owner.page, path.join(directory, 'desktop-workspace.png'));
        const mobile = await browser.newContext({ viewport: { width: 390, height: 844 },
          storageState: await owner.context.storageState() });
        try {
          await mobile.route('**/*', route => ['localhost', '127.0.0.1'].includes(new URL(route.request().url()).hostname)
            ? route.continue() : route.abort());
          const page = await mobile.newPage();
          await page.goto(web + '/trip-app/index.html#/trip/' + trip.id + '/plan');
          await page.getByText('Final Plan Approval', { exact: true }).waitFor({ timeout: 30000 });
          await screenshot(page, path.join(directory, 'mobile-workspace.png'));
        } finally { await mobile.close(); }
        actionEvents = [];
        await manualJourney(owner, s.member ? member : null, planId, directory);
      }
    } finally {
      save();
      evidence.recording = await stopRecording();
      save();
    }
    results.push({ city: s.city, state: evidence.state || 'admission_rejected' });
    saveEvidence(out, 'scenarios', results);
  }
} finally { await browser.close(); }
