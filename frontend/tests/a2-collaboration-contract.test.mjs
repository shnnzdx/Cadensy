import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'
import {
  approvalControlCopy,
  changeRequestBody,
  directEditOperationsFromChangePatch,
  hasKnownPlanVisit,
  interpretApprovalError,
  itemCanEdit,
  liveEditPermissionRecheck,
  markPlanVisit,
  normalizeItemCollaboration,
  offlineSummaryCopy,
  protectionFeedbackLabel,
  shouldAcknowledgeOfflineSummary,
} from '../../trip/src/final/plan-feature/a2CollaborationContract.js'
import { describeDrop, shouldApplyPlanSnapshot } from '../../trip/src/final/plan-feature/directEditContract.js'
import {
  freezeGestureContext,
  pointerEndAction,
  resolveGestureFinish,
} from '../../trip/src/final/plan-feature/canvasGestureContract.js'

const item = (id, extra = {}) => ({
  id,
  title: extra.title || id,
  startHour: extra.startHour ?? 10,
  dayDate: extra.dayDate || '2026-08-15',
  dayId: extra.dayId || 'day1',
  settledness: extra.settledness || 'loose',
  ...extra,
})

test('Current Plan A2 fields are preserved without inventing consensus', () => {
  const normalized = normalizeItemCollaboration({
    item_content_version: 2,
    approval: { count: 2, eligible_member_count: 4, threshold: 3, approved_by_me: true },
    protection: { protected: false, reason: null },
    permissions: { can_edit: true, can_approve: true, can_request_change: false, can_manage_booking: false },
    booked: false,
    settledness: 'touched',
  })
  assert.equal(normalized.itemContentVersion, 2)
  assert.equal(normalized.approval.count, 2)
  assert.equal(normalized.approval.threshold, 3)
  assert.equal(normalized.protection.protected, false)
  assert.equal(normalized.permissions.can_edit, true)
  assert.equal(normalized.booked, false)
  assert.equal(approvalControlCopy(normalized).label, 'Approved · 2/4')
  assert.equal(approvalControlCopy({
    ...normalized,
    protection: { protected: true, reason: 'majority_consensus' },
    approval: { ...normalized.approval, count: 3 },
  }).label, 'Group approved · 3/4')
})

test('solo approval is not labeled group approved', () => {
  const copy = approvalControlCopy({
    title: 'Cafe',
    approval: { count: 1, eligible_member_count: 1, threshold: 1, approved_by_me: true },
    protection: { protected: false, reason: null },
  })
  assert.equal(copy.state, 'approved')
  assert.match(copy.label, /Approved · 1\/1/)
  assert.doesNotMatch(copy.label, /Group approved/)
})

test('equal-revision snapshots remain eligible to apply', () => {
  assert.equal(shouldApplyPlanSnapshot({
    requestTripId: 'trip-1',
    currentTripId: 'trip-1',
    requestSeq: 9,
    latestSeq: 9,
    retained: { tripId: 'trip-1', planId: 'plan-1', revision: 4, acknowledgedRevision: 4 },
    incoming: { planId: 'plan-1', revision: 4 },
  }), true)
})

test('organizer can_edit keeps a protected activity movable; members stay blocked atomically', () => {
  const consensus = item('a', {
    title: 'Museum',
    protection: { protected: true, reason: 'majority_consensus' },
    permissions: { can_edit: true, can_approve: false, can_request_change: false },
  })
  const other = item('b', { startHour: 14 })
  const organizerDrop = describeDrop({
    mode: 'activity',
    sources: [consensus],
    primary: consensus,
    targetItem: other,
  })
  assert.equal(organizerDrop.type, 'swap')
  assert.equal(organizerDrop.operations.length, 2)

  const memberItem = item('a', {
    title: 'Museum',
    settledness: 'loose',
    protection: { protected: true, reason: 'majority_consensus' },
    permissions: { can_edit: false, can_approve: false, can_request_change: true },
    startHour: 10,
  })
  const editable = item('c', { startHour: 12 })
  const memberDrop = describeDrop({
    mode: 'time',
    sources: [memberItem, editable],
    primary: memberItem,
    deltaHours: 0.5,
  })
  assert.equal(memberDrop.type, 'protected')
  assert.equal(memberDrop.operations.length, 2)
  assert.match(memberDrop.label, /protected/)
})

test('booked fallback without A2 permissions still blocks the gesture and does not submit', () => {
  const booked = item('a', { settledness: 'booked', title: 'Museum' })
  const other = item('b', { startHour: 12 })
  const drop = describeDrop({
    mode: 'activity',
    sources: [booked],
    primary: booked,
    targetItem: other,
  })
  assert.equal(drop.type, 'protected')
  assert.match(drop.label, /Booked/)
  const frozen = freezeGestureContext({
    tripId: 'trip-1',
    planId: 'plan-1',
    planRevision: 3,
    selection: { times: [], activities: ['a'] },
    itemsById: { a: booked, b: other },
    days: [{ id: 'day1', label: 'Day 1', dayDate: '2026-08-15' }],
  })
  const finish = resolveGestureFinish({
    action: pointerEndAction('pointerup'),
    gesture: { moved: true, frozen },
    drop,
    liveIdentity: frozen.identity,
  })
  assert.equal(finish.submit, false)
  assert.equal(finish.kind, 'protected')
  assert.deepEqual(finish.operations, drop.operations)
})

test('a permission change during drag keeps the original operations and blocks submit', () => {
  const frozenItem = item('a', {
    itemContentVersion: 1,
    permissions: { can_edit: true },
  })
  const liveItem = item('a', {
    itemContentVersion: 1,
    protection: { protected: true, reason: 'majority_consensus' },
    permissions: { can_edit: false, can_request_change: true },
  })
  const check = liveEditPermissionRecheck({
    operations: [{ action: 'update', item_id: 'a', patch: { start_hour: 11 } }],
    liveItemsById: { a: liveItem },
    frozenItemsById: { a: frozenItem },
  })
  assert.equal(check.kind, 'blocked')
  assert.match(check.label, /protected/)
  assert.equal(itemCanEdit(liveItem), false)
  assert.match(protectionFeedbackLabel(liveItem), /Request a change/)
})

test('stale item content during drag does not rewrite the original operations', () => {
  const check = liveEditPermissionRecheck({
    operations: [{ action: 'update', item_id: 'a', patch: { start_hour: 11 } }],
    liveItemsById: { a: item('a', { itemContentVersion: 2, permissions: { can_edit: true } }) },
    frozenItemsById: { a: item('a', { itemContentVersion: 1, permissions: { can_edit: true } }) },
  })
  assert.equal(check.kind, 'stale')
  assert.match(check.label, /changed/)
})

test('change request bodies are trimmed and bounded; AI apply reuses typed operations', () => {
  assert.equal(changeRequestBody('  hello  '), 'hello')
  assert.equal(changeRequestBody('   '), null)
  assert.equal(changeRequestBody('x'.repeat(1001)), null)
  assert.deepEqual(directEditOperationsFromChangePatch('item-1', { start_hour: 15, request: 'ignore' }), [{
    action: 'update',
    item_id: 'item-1',
    patch: { start_hour: 15 },
  }])
  assert.deepEqual(directEditOperationsFromChangePatch('item-1', { remove: true }), [{
    action: 'delete',
    item_id: 'item-1',
  }])
})

test('offline summary copy distinguishes first visit from return and never acks a later through', () => {
  assert.equal(offlineSummaryCopy({ count: 3, knownReturn: false }), '3 itinerary changes to review')
  assert.equal(offlineSummaryCopy({ count: 3, knownReturn: true }), '3 changes while you were away')
  assert.equal(shouldAcknowledgeOfflineSummary({
    displayed: { through: '2026-12-09T12:00:00Z' },
    requestedThrough: '2026-12-09T13:00:00Z',
  }), false)
  assert.equal(shouldAcknowledgeOfflineSummary({
    displayed: { through: '2026-12-09T12:00:00Z' },
    requestedThrough: '2026-12-09T12:00:00Z',
  }), true)
  const storage = new Map()
  const fake = {
    getItem: key => (storage.has(key) ? storage.get(key) : null),
    setItem: (key, value) => { storage.set(key, value) },
  }
  assert.equal(hasKnownPlanVisit('trip-1', 'mem-1', fake), false)
  markPlanVisit('trip-1', 'mem-1', fake)
  assert.equal(hasKnownPlanVisit('trip-1', 'mem-1', fake), true)
  assert.equal(hasKnownPlanVisit('trip-2', 'mem-1', fake), false)
})

test('stale approval desired-state is not retried on a new content version', () => {
  const failure = interpretApprovalError({
    status: 409,
    body: { detail: { code: 'stale_item_content_version', current_item_content_version: 4 } },
  })
  assert.equal(failure.kind, 'stale')
  assert.equal(failure.retrySameState, false)
  const unknown = interpretApprovalError({ status: 0 })
  assert.equal(unknown.retrySameState, true)
})

test('TripAppState consumes A2 fields and routes new writes through Direct Editing', async () => {
  const source = await readFile(new URL('../../trip/src/final/TripAppState.jsx', import.meta.url), 'utf8')
  assert.match(source, /itemContentVersion: collaboration\.itemContentVersion/)
  assert.match(source, /\/api\/plan-items\/\$\{itemId\}\/approval/)
  assert.match(source, /item_content_version: version/)
  assert.match(source, /directEditOperationsFromChangePatch/)
  assert.match(source, /kind: 'assistant_apply'/)
  assert.doesNotMatch(source, /window\.prompt/)
  assert.doesNotMatch(source, /\/api\/plans\/items\/\$\{item\.id\}\/changes/)
  assert.match(source, /offline-change-summary/)
  assert.match(source, /change-requests/)
})
