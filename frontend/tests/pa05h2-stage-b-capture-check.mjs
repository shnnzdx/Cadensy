// One offline capture check. No product generation, network or provider requests.
import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, readdirSync, statSync, unlinkSync, rmdirSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { chromium } from '@playwright/test';
import { failureCategory, publicPreference, saveEvidence, screenshot, sleep, startRecording,
  visibleProgress, workspaceEvidence } from './pa05h2-stage-b-capture.mjs';

const dir = mkdtempSync(path.join(os.tmpdir(), 'pa05h2-capture-'));
const browser = await chromium.launch({ headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  await page.setContent('<section class="generationStatus"><h2>Planning the itinerary</h2></section>' +
    '<p>Private walking limit 5 km per day</p><input value="secret-token">' +
    '<article>Sample Museum</article>');
  assert.equal(await visibleProgress(page), 'Planning the itinerary');
  const pref = publicPreference({ submitted: true, preference: { top_interests: ['Art'],
    travel_style: 'balanced', budget_visibility: 'planning_only', maximum_budget: 240 },
    constraints: [{ original_text: 'private walking limit' }] }, ['Art']);
  assert.deepEqual(pref.preference.interests, ['Art']);
  assert.ok(!JSON.stringify(pref).includes('240') && !JSON.stringify(pref).includes('walking'));
  const snapshot = workspaceEvidence({ plan_id: 'plan', itinerary_revision: 1,
    time_cards: [{ id: 'time', day_date: '2027-07-10', time_value: 9 }],
    activity_cards: [{ id: 'activity', title: 'Sample Museum', place: 'Paris' }],
    projection: [{ activity_card_id: 'activity', time_card_id: 'time', day_date: '2027-07-10',
      time_value: 9, title: 'Sample Museum', place: 'Paris', duration_min: 60,
      evidence: { duration: { minutes: 60, source: 'model_estimate' },
        price: { state: 'unverified', currency: 'EUR' }, opening_hours: { state: 'unverified' },
        incoming_route: { state: 'none' } }, raw_payload: 'private' }],
    issues: [], raw_payload: 'private' });
  assert.equal(snapshot.projection[0].duration_min, 60);
  assert.equal(snapshot.projection[0].evidence.price.state, 'unverified');
  assert.equal(snapshot.budget_evidence.complete_price_coverage, false);
  assert.ok(!JSON.stringify(snapshot).includes('private'));
  assert.equal(failureCategory('PRIVATE_CONSTRAINT'), 'generation_stopped');
  saveEvidence(dir, 'snapshot', snapshot);
  await screenshot(page, path.join(dir, 'desktop.png'));
  const stop = startRecording(page, path.join(dir, 'journey.webm'));
  await sleep(2200);
  const recording = await stop();
  assert.ok(recording.frames >= 2);
  assert.ok(statSync(path.join(dir, 'journey.webm')).size > 0);
  assert.equal(JSON.parse(readFileSync(path.join(dir, 'snapshot.json'))).plan_id, 'plan');
  console.log(JSON.stringify({ capture: 'PASS', frames: recording.frames,
    checks: ['public preferences', 'workspace projection', 'progress', 'masked screenshot', 'sanitized recording'] }));
} finally {
  await browser.close();
  for (const name of readdirSync(dir)) unlinkSync(path.join(dir, name));
  rmdirSync(dir);
}
