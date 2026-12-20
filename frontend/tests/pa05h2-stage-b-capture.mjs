// Evidence projection for the Stage B browser journey. Never persist HTTP bodies.
import { spawn, execFileSync } from 'node:child_process';
import { existsSync, readdirSync, writeFileSync, mkdirSync, renameSync } from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';

export const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const pick = (value, keys) => Object.fromEntries(keys.filter(k => value?.[k] !== undefined).map(k => [k, value[k]]));
const safeCode = value => typeof value === 'string' && /^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(value) ? value : null;
const sensitive = /(?:https?:\/\/\S+|[A-Za-z0-9_-]{32,}|[^.!?\n]*(?:\bwalk(?:ing)?\b|mobility|wheelchair|\bkm\b|distance limit)[^.!?\n]*)/gi;
const text = value => typeof value === 'string' ? value.replace(sensitive, '[redacted]').slice(0, 250) : value;
const codes = values => (Array.isArray(values) ? values : []).map(safeCode).filter(Boolean);
const numeric = value => typeof value === 'number' && Number.isFinite(value) ? value : null;

export function publicPreference(body, allowedInterests) {
  const p = body?.preference;
  if (!p) return { submitted: Boolean(body?.submitted), preference: null };
  const visibleBudget = p.budget_visibility === 'everyone';
  return { submitted: Boolean(body.submitted), preference: {
    interests: (p.top_interests || []).filter(i => allowedInterests.includes(i)),
    interest_selections: (p.interest_selections || []).filter(i => allowedInterests.includes(i.label))
      .map(i => ({ kind: safeCode(i.kind), label: text(i.label), semantic_key: safeCode(i.semantic_key),
        parent_categories: codes(i.parent_categories) })),
    travel_style: ['Relaxed', 'Balanced', 'Full schedule', 'No preference'].includes(p.travel_style)
      ? p.travel_style : safeCode(p.travel_style), budget_visibility: safeCode(p.budget_visibility),
    ...(visibleBudget ? { ideal_budget: numeric(p.ideal_budget), maximum_budget: numeric(p.maximum_budget),
      currency: safeCode(p.currency) } : { budget: 'not_public' }),
  } };
}

export function workspaceEvidence(body) {
  const projection = (body.projection || []).map(row => {
    const e = row.evidence || {};
    const price = e.price || {}, route = e.incoming_route || {};
    return { ...pick(row, ['activity_card_id', 'time_card_id', 'day_date', 'position', 'time_value',
      'duration_min', 'activity_card_version', 'content_version', 'settledness']),
      title: text(row.title), place: text(row.place),
      evidence: {
        duration: { minutes: numeric(e.duration?.minutes), source: safeCode(e.duration?.source) },
        price: { state: safeCode(price.state), currency: safeCode(price.currency),
          amount: numeric(price.amount), minimum: numeric(price.minimum), maximum: numeric(price.maximum) },
        opening_hours: { state: safeCode(e.opening_hours?.state) },
        incoming_route: { state: safeCode(route.state), mode: safeCode(route.mode),
          duration_minutes: numeric(route.duration_minutes) },
      },
      approval: pick(row.approval, ['count', 'eligible_member_count', 'threshold', 'approved_by_me']),
      protection: { protected: Boolean(row.protection?.protected), reason: safeCode(row.protection?.reason) },
    };
  });
  const priceCoverage = projection.filter(p => ['verified_exact', 'verified_range'].includes(p.evidence.price.state)).length;
  return { ...pick(body, ['plan_id', 'workspace_revision', 'itinerary_revision', 'status',
    'needs_refresh', 'trip_start_date', 'trip_end_date']),
    estimated_total_per_person: numeric(body.estimated_total_per_person),
    budget_evidence: { verified_price_activities: priceCoverage, scheduled_activities: projection.length,
      complete_price_coverage: projection.length > 0 && priceCoverage === projection.length },
    planning: body.planning ? { planner_outcome: safeCode(body.planning.planner_outcome),
      admission: safeCode(body.planning.admission), review_categories: codes(body.planning.review_categories) } : null,
    time_cards: (body.time_cards || []).map(c => pick(c, ['id', 'day_date', 'position_key', 'time_value', 'card_version'])),
    activity_cards: (body.activity_cards || []).map(c => ({ ...pick(c, ['id', 'day_date', 'position_key',
      'duration_min', 'card_version']), title: text(c.title), place: text(c.place) })),
    projection, issues: (body.issues || []).map(i => ({ code: safeCode(i.code), severity: safeCode(i.severity) })),
  };
}

export async function api(session, suffix, options = {}) {
  const token = await session.page.evaluate(() => localStorage.getItem('tripsync:authToken'));
  const response = await fetch('http://127.0.0.1:8000' + suffix, { ...options,
    headers: { Authorization: 'Bearer ' + token, 'X-Trip-Id': session.trip.id,
      'Content-Type': 'application/json', ...(options.headers || {}) } });
  return { status: response.status, body: await response.json().catch(() => null) };
}

export function executionMetrics(tripId) {
  // Read only the owned disposable database. Never select prompts, facts or identities.
  const code = `
import json, os, re, sys
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
u = make_url(os.environ['DATABASE_URL'])
assert os.environ.get('APP_ENV') == 'test' and u.host in ('localhost','127.0.0.1','::1')
assert re.fullmatch(r'cadensy_pr06b4_e2e_[a-z0-9_]+_test', u.database or '')
with create_engine(u).connect() as db:
 r = db.execute(text('SELECT created_at, updated_at, finished_at, reason, metrics FROM planning_generation_run WHERE trip_id=:id ORDER BY created_at DESC LIMIT 1'), {'id':sys.argv[1]}).mappings().first()
 if not r: print('{}')
 else:
  keys = ('queue_wait_ms','first_progress_ms','execution_ms','provider_call_ms','provider_wall_ms','provider_calls','optimization_repair_call_ms','validation_call_ms','model_ms','main_attempts','summary_attempts','cache_hits','input_tokens_reported','output_tokens_reported','publication_precommit_ms')
  m = r['metrics'] if isinstance(r['metrics'],dict) else {}
  print(json.dumps({'created_at':r['created_at'].isoformat(),'updated_at':r['updated_at'].isoformat(),
   'finished_at':r['finished_at'].isoformat() if r['finished_at'] else None,
   'reason':r['reason'] if re.fullmatch(r'[A-Z_]{1,40}',r['reason'] or '') else None,
   'metrics':{k:m[k] for k in keys if k in m and (type(m[k]) in (int,float) or m[k] is None)}}))
`;
  return JSON.parse(execFileSync(process.env.CADENSY_PA04D_PYTHON, ['-c', code, tripId],
    { encoding: 'utf8', windowsHide: true, timeout: 15000 }));
}

const visibleTitles = new Set(['Starting your itinerary', 'Waiting to start', 'Preparing the workspace',
  'Preparing the planning run', 'Researching places and travel facts', 'Planning the itinerary',
  'Optimizing the schedule', 'Checking the itinerary', 'Refining the itinerary', 'Finalizing the itinerary',
  'Working on your itinerary', 'Planning needs your attention', 'We couldn’t finish your itinerary',
  'Planning was interrupted', 'Planning took too long', 'Planning stopped']);
export async function visibleProgress(page) {
  const heading = page.locator('.generationStatus h2');
  if (!(await heading.isVisible().catch(() => false))) return null;
  const title = await heading.innerText().catch(() => '');
  return visibleTitles.has(title) ? title : null;
}

function masks(page) {
  return [page.locator('input, textarea, [contenteditable], .inviteLinkField, [data-private]'),
    page.getByText(/\bwalk(?:ing)?\b|mobility|wheelchair|\bkm\b|distance limit|[A-Za-z0-9_-]{32,}/i)];
}
export async function screenshot(page, file) {
  await page.screenshot({ path: file, fullPage: true, mask: masks(page), animations: 'disabled' });
}

export function saveEvidence(directory, name, value) {
  mkdirSync(directory, { recursive: true });
  const file = path.join(directory, name + '.json');
  writeFileSync(file + '.tmp', JSON.stringify(value, null, 2) + '\n');
  renameSync(file + '.tmp', file);
}

export function failureCategory(value, fallback = 'generation_stopped') {
  const known = new Set(['PREFERENCES_REQUIRED', 'PREFERENCES_INCOMPLETE', 'PLANNING_BLOCKED',
    'EXECUTION_TIMEOUT', 'EXECUTION_INTERRUPTED', 'EXECUTION_FAILED', 'STALE_INPUT',
    'REQUIRED_BUDGET_UNVERIFIED', 'REQUIRED_BUDGET_EXCEEDED', 'REQUIRED_GOAL_INCOMPLETE',
    'ORGANIZER_REQUIRED', 'WORKSPACE_EXISTS', 'RUN_FENCE_REJECTED']);
  return known.has(value) ? value : fallback;
}

// Record only masked Plan screenshots. No login, invitation or preference frames are recorded.
export function startRecording(page, file) {
  const root = process.env.PLAYWRIGHT_BROWSERS_PATH || path.join(process.env.LOCALAPPDATA || '', 'ms-playwright');
  const folder = existsSync(root) && readdirSync(root).filter(n => /^ffmpeg-\d+$/.test(n))
    .sort((a, b) => Number(b.split('-')[1]) - Number(a.split('-')[1]))[0];
  const exe = folder && path.join(root, folder, process.platform === 'win32' ? 'ffmpeg-win64.exe' : 'ffmpeg-linux');
  if (!exe || !existsSync(exe)) throw new Error('Sanitized recording encoder unavailable');
  const encoder = spawn(exe, ['-hide_banner', '-loglevel', 'error', '-y', '-f', 'image2pipe',
    '-framerate', '1', '-vcodec', 'mjpeg', '-i', 'pipe:0', '-an', '-c:v', 'libvpx',
    '-pix_fmt', 'yuv420p', '-r', '1', file], { windowsHide: true, stdio: ['pipe', 'ignore', 'ignore'] });
  let stopped = false, failed = false, frames = 0;
  encoder.on('error', () => { failed = true; });
  encoder.stdin.on('error', () => { failed = true; });
  const exit = new Promise(resolve => encoder.on('close', code => { if (code !== 0) failed = true; resolve(); }));
  const loop = (async () => {
    while (!stopped && !failed) {
      try {
        const frame = await page.screenshot({ type: 'jpeg', quality: 80,
          mask: masks(page), animations: 'disabled', timeout: 5000 });
        if (!encoder.stdin.write(frame)) await new Promise(resolve => {
          encoder.stdin.once('drain', resolve); encoder.stdin.once('error', resolve);
        });
        frames++;
      } catch { failed = true; }
      if (!stopped) await sleep(1000);
    }
    encoder.stdin.end();
  })();
  return async () => {
    stopped = true;
    await loop;
    await exit;
    if (failed || !frames) throw new Error('Sanitized recording failed');
    return { frames, interval_seconds: 1 };
  };
}
