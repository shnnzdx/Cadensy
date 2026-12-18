/**
 * Reproducible V040-D1 full-stack E2E runner (disposable PostgreSQL + live uvicorn + live Trip frontend + Chromium).
 *
 * Explicitly separates:
 *   A. Direct API integration checks against live uvicorn + PostgreSQL (trip lifecycle, invites,
 *      preferences, generation, Chicago replacement-place fixture, direct edits, stale-revision 409,
 *      strict-majority protection, Change Request, Organizer Protected Edit, booking/unbooking,
 *      offline-change summary ack, final-plan approval, and Durable Conversation fake runtime).
 *   B. Browser-driven Playwright Chromium checks (two authenticated sessions loading /#/trip/:id/plan,
 *      legacy /#/trip/:id/conflict -> /updates redirect, two-session SSE realtime DOM sync without reload,
 *      and network-log proof of zero retired legacy API calls and zero /actions 404s).
 *
 * Usage (requires running backend with APP_ENV=test, MOCK_AI=1, CADENSY_E2E_FAKE_RUNTIME=1,
 * CADENSY_DURABLE_CONVERSATION_RUNTIME_ENABLED=1, CADENSY_INVITE_HMAC_KEY, and
 * CONVERSATION_SUBMISSION_HMAC_KEY, plus Trip Vite server and fixture JSON from
 * `python backend/scripts/pr06b4_e2e_fixture.py seed <fixture.json>`):
 *
 *   E2E_API_URL=http://127.0.0.1:8199 \
 *   E2E_FRONTEND_URL=http://127.0.0.1:4199 \
 *   E2E_FIXTURE_PATH=/path/to/fixture.json \
 *   node frontend/tests/v040-fullstack-e2e.mjs
 *
 * Uses deterministic fake runtime only — never invokes paid DeepSeek or production APIs.
 */

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)
const { chromium } = require('playwright')

const API_URL = process.env.E2E_API_URL || 'http://127.0.0.1:8199'
const FRONTEND_URL = process.env.E2E_FRONTEND_URL || 'http://127.0.0.1:4199'
if (!process.env.E2E_FIXTURE_PATH) {
  throw new Error('E2E_FIXTURE_PATH is required (produced by backend/scripts/pr06b4_e2e_fixture.py seed)')
}
const FIXTURE = JSON.parse(readFileSync(process.env.E2E_FIXTURE_PATH, 'utf8'))

const RETIRED_RE = /\/api\/(?:trips\/[^/]+\/)?(?:rounds|proposals|actions|objections|classify)\b|\/api\/plans\/[^/]+\/classify\b/

async function apiJson(path, { method = 'GET', token = null, body = null, headers = {} } = {}) {
  const res = await fetch(`${API_URL}${path}`, {
    method,
    headers: {
      ...(body ? { 'Content-Type': 'application/json' } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...headers,
    },
    body: body ? JSON.stringify(body) : undefined,
  })
  const text = await res.text()
  let data = null
  try { data = text ? JSON.parse(text) : null } catch { data = text }
  return { status: res.status, data }
}

async function login(email, password) {
  const res = await apiJson('/api/auth/login', { method: 'POST', body: { email, password } })
  assert.equal(res.status, 200, `login failed for ${email}: ${JSON.stringify(res)}`)
  return res.data.token
}

const planRev = d => {
  const p = d?.plan || d || {}
  return p.plan_revision ?? p.revision ?? 0
}

async function run() {
  const apiChecks = {}
  const browserChecks = {}

  const orgToken = await login(FIXTURE.organizer.email, FIXTURE.organizer.password)
  const memToken = await login(FIXTURE.member.email, FIXTURE.member.password)

  // --- A. Direct API integration checks against live uvicorn + PostgreSQL ---

  // A1. Create trip + invite + second-account join + preferences + itinerary generation
  const created = await apiJson('/api/trips', {
    method: 'POST',
    token: orgToken,
    body: {
      name: 'V040 D1 E2E Trip',
      destination: 'Chicago',
      preferred_start_date: '2026-09-10',
      preferred_end_date: '2026-09-12',
    },
  })
  assert.ok([200, 201].includes(created.status), `create trip failed: ${JSON.stringify(created)}`)
  const freshTripId = created.data.id
  const freshTh = { 'X-Trip-Id': freshTripId }

  const invite = await apiJson(`/api/trips/${freshTripId}/invite`, { method: 'POST', token: orgToken, headers: freshTh, body: {} })
  assert.ok([200, 201].includes(invite.status), `create invite failed: ${JSON.stringify(invite)}`)
  const joined = await apiJson(`/api/invites/${invite.data.token}/account-join`, { method: 'POST', token: memToken, body: {} })
  assert.ok([200, 201].includes(joined.status), `join invite failed: ${JSON.stringify(joined)}`)

  for (const tok of [orgToken, memToken]) {
    const pref = await apiJson(`/api/trips/${freshTripId}/preferences/me`, {
      method: 'PUT',
      token: tok,
      headers: freshTh,
      body: { travel_style: 'Balanced', top_interests: ['Culture', 'Food'], hard_constraints_confirmation: 'none' },
    })
    assert.equal(pref.status, 200, `save prefs failed: ${JSON.stringify(pref)}`)
  }
  const gen = await apiJson(`/api/trips/${freshTripId}/plans/generate`, { method: 'POST', token: orgToken, headers: freshTh, body: {} })
  assert.equal(gen.status, 200, `generate plan failed: ${JSON.stringify(gen)}`)
  assert.ok(gen.data.days.flatMap(d => d.items).length >= 2, 'generated plan has items')
  apiChecks.trip_create_join_prefs_generate = 'PASS'

  // A2. Reproducible Chicago replacement-place search (seeded by pr06b4_e2e_fixture.py)
  const tripId = FIXTURE.trip_id
  const th = { 'X-Trip-Id': tripId }
  const planRes = await apiJson(`/api/trips/${tripId}/plans/current`, { token: orgToken, headers: th })
  assert.equal(planRes.status, 200)
  const planId = planRes.data.plan_id || planRes.data.id || FIXTURE.plan_id
  let rev = planRev(planRes.data)
  const targetItem = planRes.data.days.flatMap(d => d.items)[0]
  assert.ok(targetItem, 'seeded plan has at least 1 item')

  const placesRes = await apiJson(`/api/plans/items/${targetItem.id}/replacement-places?q=Shedd`, { token: orgToken, headers: th })
  assert.equal(placesRes.status, 200, `replacement-places failed: ${JSON.stringify(placesRes)}`)
  const shedd = (placesRes.data.candidates || []).find(c => /Shedd Aquarium/i.test(c.title))
  assert.ok(shedd, `Shedd Aquarium not found in replacement-places: ${JSON.stringify(placesRes.data)}`)
  apiChecks.reproducible_chicago_replacement_fixture = 'PASS'

  // A3. Manual add, stale-revision 409, replace with seeded Shedd Aquarium, delete
  const lastDay = planRes.data.days[planRes.data.days.length - 1]
  const emptyDayDate = lastDay.day_date || lastDay.date || targetItem.day_date
  const addRes = await apiJson(`/api/plans/${planId}/items`, {
    method: 'POST',
    token: orgToken,
    headers: { ...th, 'Idempotency-Key': 'v040-d1-add-1', 'X-Expected-Plan-Revision': String(rev) },
    body: { title: 'D1 Manual Walk', day_date: emptyDayDate, start_hour: 16.0, duration_min: 60 },
  })
  assert.ok([200, 201].includes(addRes.status), `manual add failed: ${JSON.stringify(addRes)}`)
  const afterAddPlan = await apiJson(`/api/trips/${tripId}/plans/current`, { token: orgToken, headers: th })
  const addedItem = afterAddPlan.data.days.flatMap(d => d.items).find(i => i.title === 'D1 Manual Walk')
  assert.ok(addedItem, 'added item present')
  const staleRev = rev
  rev = planRev(afterAddPlan.data)

  const staleRes = await apiJson(`/api/plans/${planId}/direct-edits`, {
    method: 'POST',
    token: orgToken,
    headers: { ...th, 'Idempotency-Key': 'v040-d1-stale-1', 'X-Expected-Plan-Revision': String(staleRev) },
    body: { operations: [{ action: 'update', item_id: addedItem.id, patch: { duration_min: 90 } }] },
  })
  assert.equal(staleRes.status, 409, `expected 409 stale revision, got ${staleRes.status}`)
  apiChecks.stale_revision_rejection = 'PASS'

  const repRes = await apiJson(`/api/plans/${planId}/direct-edits`, {
    method: 'POST',
    token: orgToken,
    headers: { ...th, 'Idempotency-Key': 'v040-d1-replace-1', 'X-Expected-Plan-Revision': String(rev) },
    body: {
      operations: [{
        action: 'update',
        item_id: addedItem.id,
        patch: { title: shedd.title, place: shedd.place, lat: shedd.lat, lng: shedd.lng },
      }],
    },
  })
  assert.equal(repRes.status, 200, `replace failed: ${JSON.stringify(repRes)}`)
  rev = planRev(repRes.data)

  const remRes = await apiJson(`/api/plans/${planId}/direct-edits`, {
    method: 'POST',
    token: orgToken,
    headers: { ...th, 'Idempotency-Key': 'v040-d1-remove-1', 'X-Expected-Plan-Revision': String(rev) },
    body: { operations: [{ action: 'delete', item_id: addedItem.id }] },
  })
  assert.equal(remRes.status, 200, `delete failed: ${JSON.stringify(remRes)}`)
  rev = planRev(remRes.data)
  apiChecks.add_replace_delete_direct_edits = 'PASS'

  // A4. Strict-majority protection (2/2), member 409 block, Change Request, Organizer Protected Edit, booking/unbooking
  const freshPlanRes = await apiJson(`/api/trips/${freshTripId}/plans/current`, { token: orgToken, headers: freshTh })
  const freshPlanId = freshPlanRes.data.plan_id || freshPlanRes.data.id
  const freshItem = freshPlanRes.data.days.flatMap(d => d.items)[0]
  for (const tok of [orgToken, memToken]) {
    const appRes = await apiJson(`/api/plan-items/${freshItem.id}/approval`, {
      method: 'PUT',
      token: tok,
      headers: freshTh,
      body: { approved: true, item_content_version: freshItem.item_content_version },
    })
    assert.equal(appRes.status, 200, `approval failed: ${JSON.stringify(appRes)}`)
  }
  const afterProt = await apiJson(`/api/trips/${freshTripId}/plans/current`, { token: memToken, headers: freshTh })
  const protItem = afterProt.data.days.flatMap(d => d.items).find(i => i.id === freshItem.id)
  assert.equal(protItem.protection.protected, true)
  assert.equal(protItem.permissions.can_edit, false)
  assert.equal(protItem.permissions.can_request_change, true)

  const blockedEdit = await apiJson(`/api/plans/${freshPlanId}/direct-edits`, {
    method: 'POST',
    token: memToken,
    headers: { ...freshTh, 'Idempotency-Key': 'v040-d1-member-blocked-1', 'X-Expected-Plan-Revision': String(planRev(afterProt.data)) },
    body: { operations: [{ action: 'update', item_id: freshItem.id, patch: { duration_min: 75 } }] },
  })
  assert.ok([403, 409].includes(blockedEdit.status), `expected 403/409, got ${blockedEdit.status}`)

  const crCreate = await apiJson(`/api/plan-items/${freshItem.id}/change-requests`, {
    method: 'POST',
    token: memToken,
    headers: freshTh,
    body: { body: 'Could we shift this 30 minutes later?' },
  })
  assert.ok([200, 201].includes(crCreate.status), `change request failed: ${JSON.stringify(crCreate)}`)
  const crHandle = await apiJson(`/api/change-requests/${crCreate.data.id}`, {
    method: 'PATCH',
    token: orgToken,
    headers: freshTh,
    body: { handled: true },
  })
  assert.equal(crHandle.status, 200)

  const orgEdit = await apiJson(`/api/plans/${freshPlanId}/direct-edits`, {
    method: 'POST',
    token: orgToken,
    headers: { ...freshTh, 'Idempotency-Key': 'v040-d1-org-protected-1', 'X-Expected-Plan-Revision': String(planRev(afterProt.data)) },
    body: { operations: [{ action: 'update', item_id: freshItem.id, patch: { duration_min: 105 } }] },
  })
  assert.equal(orgEdit.status, 200)
  const freshRev = planRev(orgEdit.data)

  const bookRes = await apiJson(`/api/plans/items/${freshItem.id}/booking`, {
    method: 'PATCH',
    token: orgToken,
    headers: { ...freshTh, 'X-Expected-Plan-Revision': String(freshRev) },
    body: { booked: true },
  })
  assert.equal(bookRes.status, 200)
  const afterBook = await apiJson(`/api/trips/${freshTripId}/plans/current`, { token: orgToken, headers: freshTh })
  const unbookRes = await apiJson(`/api/plans/items/${freshItem.id}/booking`, {
    method: 'PATCH',
    token: orgToken,
    headers: { ...freshTh, 'X-Expected-Plan-Revision': String(planRev(afterBook.data)) },
    body: { booked: false },
  })
  assert.equal(unbookRes.status, 200)
  apiChecks.governance_protection_cr_booking = 'PASS'

  // A5. Offline summary ack + Final Plan Approval + Durable Conversation (fake runtime)
  const offFirst = await apiJson(`/api/trips/${tripId}/offline-change-summary`, { token: memToken, headers: th })
  assert.equal(offFirst.status, 200)
  const offAck = await apiJson(`/api/trips/${tripId}/offline-change-summary/acknowledge`, {
    method: 'POST',
    token: memToken,
    headers: th,
    body: { through: offFirst.data.through ?? null },
  })
  assert.equal(offAck.status, 200)

  const fpState = await apiJson(`/api/trips/${tripId}/final-plan`, { token: orgToken, headers: th })
  assert.equal(fpState.status, 200)
  const finalApprove = await apiJson(`/api/trips/${tripId}/final-plan/approve`, {
    method: 'POST',
    token: orgToken,
    headers: th,
    body: { plan_id: fpState.data.plan_id, itinerary_revision: fpState.data.itinerary_revision },
  })
  assert.equal(finalApprove.status, 200)
  apiChecks.offline_summary_and_final_approval = 'PASS'

  const convCreate = await apiJson(`/api/trips/${tripId}/conversations`, {
    method: 'POST',
    token: orgToken,
    headers: th,
    body: { scope: 'plan_assistant', context_key: 'global' },
  })
  assert.ok([200, 201].includes(convCreate.status))
  const convSubmit = await apiJson(`/api/trips/${tripId}/conversations/${convCreate.data.id}/messages`, {
    method: 'POST',
    token: orgToken,
    headers: { ...th, 'Idempotency-Key': 'v040-d1-conv-1' },
    body: {
      text: `[E2E-DIRECT-CANDIDATE] Move ${targetItem.title} slightly`,
      selected_plan_item_id: targetItem.id,
    },
  })
  assert.ok([200, 201, 202].includes(convSubmit.status))
  apiChecks.durable_conversation_fake_runtime = 'PASS'

  // --- B. Browser-driven Playwright Chromium checks ---

  const browser = await chromium.launch({ headless: true })
  const retiredCalls = []
  const actions404s = []
  try {
    const ctx1 = await browser.newContext()
    const ctx2 = await browser.newContext()
    const page1 = await ctx1.newPage()
    const page2 = await ctx2.newPage()

    for (const p of [page1, page2]) {
      p.on('request', req => {
        if (RETIRED_RE.test(req.url())) retiredCalls.push(req.url())
      })
      p.on('response', res => {
        if (res.url().includes('/actions') && res.status() === 404) actions404s.push(res.url())
      })
    }

    for (const [page, tok] of [[page1, orgToken], [page2, memToken]]) {
      await page.goto(`${FRONTEND_URL}/`, { waitUntil: 'domcontentloaded' })
      await page.evaluate(({ token, tid }) => {
        localStorage.setItem('tripsync:authToken', token)
        localStorage.setItem('tripsync:tripId', tid)
      }, { token: tok, tid: tripId })
      await page.goto(`${FRONTEND_URL}/#/trip/${tripId}/plan`, { waitUntil: 'domcontentloaded' })
      await page.waitForSelector('text=' + targetItem.title, { timeout: 15000 })
    }
    browserChecks.two_authenticated_sessions_loaded_plan = 'PASS'

    await page2.goto(`${FRONTEND_URL}/#/trip/${tripId}/conflict`, { waitUntil: 'domcontentloaded' })
    await page2.waitForURL(url => url.hash.endsWith(`/trip/${tripId}/updates`), { timeout: 10000 })
    browserChecks.legacy_conflict_redirect_to_updates = 'PASS'

    await page2.goto(`${FRONTEND_URL}/#/trip/${tripId}/plan`, { waitUntil: 'domcontentloaded' })
    const syncMarkerTitle = 'V040 Realtime Sync Verified'
    const syncEdit = await apiJson(`/api/plans/${planId}/direct-edits`, {
      method: 'POST',
      token: orgToken,
      headers: { ...th, 'Idempotency-Key': 'v040-d1-realtime-sync-1', 'X-Expected-Plan-Revision': String(rev) },
      body: { operations: [{ action: 'update', item_id: targetItem.id, patch: { title: syncMarkerTitle } }] },
    })
    assert.equal(syncEdit.status, 200)
    await page2.waitForSelector(`text=${syncMarkerTitle}`, { timeout: 15000 })
    browserChecks.two_session_sse_realtime_dom_sync = 'PASS'

    assert.deepEqual(retiredCalls, [], `Unexpected retired API calls: ${JSON.stringify(retiredCalls)}`)
    assert.deepEqual(actions404s, [], `Unexpected /actions 404s: ${JSON.stringify(actions404s)}`)
    browserChecks.zero_retired_api_calls_and_actions_404s = 'PASS'
  } finally {
    await browser.close()
  }

  console.log(JSON.stringify({ ok: true, apiChecks, browserChecks }, null, 2))
}

run().catch(err => {
  console.error(err)
  process.exit(1)
})
