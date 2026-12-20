// UI-only input preflight against the guarded PA-05H.2 disposable runtime.
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync, mkdirSync, renameSync } from 'node:fs';
import path from 'node:path';
import { chromium } from '@playwright/test';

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
    // Register only the trip just created through the UI. The worker accepts each city once.
    mapping[trip.id] = s.city;
    writeFileSync(registry + '.tmp', JSON.stringify(mapping));
    renameSync(registry + '.tmp', registry);
    await owner.page.getByRole('link', { name: 'Plan', exact: true }).click();
    const admitted = owner.page.waitForResponse(r => r.request().method() === 'POST'
      && new URL(r.url()).pathname.endsWith('/plans/generate'));
    await owner.page.getByRole('button', { name: 'Generate itinerary' }).click();
    assert.equal((await admitted).status(), 202, 'Generation was not admitted');
    const token = await owner.page.evaluate(() => localStorage.getItem('tripsync:authToken'));
    let state;
    for (let i = 0; i < 320; i++) {
      const response = await fetch('http://127.0.0.1:8000/api/trips/' + trip.id + '/generation-runs/current',
        { headers: { Authorization: 'Bearer ' + token, 'X-Trip-Id': trip.id } });
      assert.equal(response.status, 200);
      state = (await response.json()).state;
      if (['succeeded', 'blocked', 'failed', 'cancelled', 'timed_out', 'interrupted'].includes(state)) break;
      await new Promise(resolve => setTimeout(resolve, 500));
    }
    assert.ok(['succeeded', 'blocked', 'failed', 'cancelled', 'timed_out', 'interrupted'].includes(state),
      'Generation did not reach a terminal state');
    if (state === 'succeeded') {
      await owner.page.getByText('Final Plan Approval', { exact: true }).waitFor({ timeout: 30000 });
    }
    results.push({ city: s.city, admitted: true, state, workspace: state === 'succeeded' });
    writeFileSync(path.join(out, 'scenarios.json'), JSON.stringify(results, null, 2));
    console.log(JSON.stringify(results.at(-1)));
  }
} finally { await browser.close(); }
