import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'
import {
  MAX_DIRECT_EDIT_OPERATIONS,
  appliedSnapshotEpoch,
  buildTimeOperation,
  canReapplyIntent,
  canSubmitAgainstSnapshot,
  canvasRecoveryAction,
  classifyAcknowledgement,
  conflictAfterSnapshotAdvance,
  conflictFromStaleAttempt,
  addStopAnchors,
  createIdempotencyKey,
  createWriteAttempt,
  DEFAULT_ADD_DURATION_MIN,
  describeDrop,
  describeNumericFact,
  hourFromDragDelta,
  itemMapCoords,
  interpretDirectEditError,
  isIdempotencyKey,
  localAttemptAfterWrite,
  manualAddAttemptPayload,
  manualAddRequestBody,
  pendingWriteForWorkspace,
  planDayIdentity,
  reapplyExpectedRevision,
  recordAcknowledgement,
  replacementPatch,
  replaceOperation,
  resolvePendingAfterWrite,
  reviewConflictState,
  reuseOrCreateAttempt,
  seedWorkspaceAttempt,
  syncLocalAttemptWithPending,
  shouldApplyPlanSnapshot,
  snapshotPending,
  suggestedAddStartHour,
  summarizeOperations,
  swapOperations,
  terminalWriteResult,
  markTerminalRefreshApplied,
} from '../../trip/src/final/plan-feature/directEditContract.js'

const item = (id, startHour, dayDate, extra = {}) => ({
  id,
  title: id,
  startHour,
  dayDate,
  dayId: dayDate,
  settledness: 'loose',
  ...extra,
})

test('drag time snaps in 15-minute steps and does not change on a tiny move', () => {
  assert.equal(hourFromDragDelta(14, 0), 14)
  assert.equal(hourFromDragDelta(14, 28), 14.25)
  assert.equal(hourFromDragDelta(14, -56), 13.5)
  assert.equal(hourFromDragDelta(10.1, 0), 10.1)
})

test('a time edit is one update and a swap is one atomic pair', () => {
  const first = item('a', 10, '2026-08-15')
  const second = item('b', 14, '2026-08-15')
  assert.deepEqual(buildTimeOperation(first, 11.5), {
    action: 'update',
    item_id: 'a',
    patch: { start_hour: 11.5 },
  })
  assert.equal(buildTimeOperation(first, 10), null)
  const swap = swapOperations(first, second)
  assert.equal(swap.length, 2)
  assert.deepEqual(swap[0].patch, { start_hour: 14 })
  assert.deepEqual(swap[1].patch, { start_hour: 10 })
  assert.deepEqual(describeDrop({
    mode: 'activity',
    sources: [first],
    primary: first,
    targetItem: second,
    deltaHours: 0,
  }).type, 'swap')
})

test('combined same-day move without a new time is a no-op, and cross-day keeps the clock', () => {
  const first = item('a', 14, '2026-08-15')
  const sameDay = describeDrop({
    mode: 'combined',
    sources: [first],
    primary: first,
    targetDay: { id: 'day1', label: 'Day 1', dayDate: '2026-08-15' },
    deltaHours: 0,
  })
  assert.equal(sameDay.type, 'noop')
  const moved = describeDrop({
    mode: 'combined',
    sources: [first],
    primary: first,
    targetDay: { id: 'day2', label: 'Day 2', dayDate: '2026-08-16' },
    deltaHours: 0,
  })
  assert.equal(moved.type, 'cross-day')
  assert.deepEqual(moved.operations, [{
    action: 'update',
    item_id: 'a',
    patch: { day_date: '2026-08-16' },
  }])
})

test('protected items stay labeled protected and still carry the operation for the server', () => {
  const booked = item('a', 10, '2026-08-15', { settledness: 'booked', title: 'Museum' })
  const other = item('b', 12, '2026-08-15')
  const drop = describeDrop({
    mode: 'activity',
    sources: [booked],
    primary: booked,
    targetItem: other,
  })
  assert.equal(drop.type, 'protected')
  assert.equal(drop.operations.length, 2)
  assert.match(drop.label, /Booked/)
})

test('plan snapshots ignore stale revisions, old trips, and late requests', () => {
  const retained = { tripId: 'trip-1', planId: 'plan-1', revision: 15 }
  assert.equal(shouldApplyPlanSnapshot({
    requestTripId: 'trip-1',
    currentTripId: 'trip-1',
    requestSeq: 2,
    latestSeq: 2,
    retained,
    incoming: { planId: 'plan-1', revision: 13 },
  }), false)
  assert.equal(shouldApplyPlanSnapshot({
    requestTripId: 'trip-1',
    currentTripId: 'trip-1',
    requestSeq: 2,
    latestSeq: 2,
    retained,
    incoming: { planId: 'plan-1', revision: 16 },
  }), true)
  assert.equal(shouldApplyPlanSnapshot({
    requestTripId: 'trip-1',
    currentTripId: 'trip-2',
    requestSeq: 4,
    latestSeq: 4,
    retained,
    incoming: { planId: 'plan-9', revision: 1 },
  }), false)
  assert.equal(shouldApplyPlanSnapshot({
    requestTripId: 'trip-2',
    currentTripId: 'trip-2',
    requestSeq: 3,
    latestSeq: 4,
    retained: { tripId: 'trip-2', planId: null, revision: null },
    incoming: { planId: 'plan-2', revision: 1 },
  }), false)
})

test('an older acknowledgement is a replay and does not count as a newer plan', () => {
  assert.equal(classifyAcknowledgement(15, 13), 'replay')
  assert.equal(classifyAcknowledgement(15, 16), 'advance')
  assert.equal(classifyAcknowledgement(15, 15), 'current')
})

test('direct-edit errors keep retry keys only when the outcome is unknown', () => {
  const stale = interpretDirectEditError({ status: 409, body: { detail: { code: 'stale_plan_revision', current_plan_revision: 9 } } })
  assert.equal(stale.kind, 'stale')
  assert.equal(stale.retrySameKey, false)
  assert.equal(stale.currentPlanRevision, 9)
  const network = interpretDirectEditError(new TypeError('Failed to fetch'))
  assert.equal(network.kind, 'unknown')
  assert.equal(network.retrySameKey, true)
  const conflict = interpretDirectEditError({ status: 409, body: { detail: { code: 'schedule_conflict', message: 'This time already has another plan' } } })
  assert.equal(conflict.kind, 'schedule_conflict')
  assert.match(conflict.message, /another plan/)
  const key = createIdempotencyKey()
  assert.equal(isIdempotencyKey(key), true)
})

test('manual add and direct edits send the A1 revision headers from TripAppState', async () => {
  const source = await readFile(new URL('../../trip/src/final/TripAppState.jsx', import.meta.url), 'utf8')
  assert.match(source, /\/api\/plans\/\$\{currentPlanId\}\/items/)
  assert.match(source, /\/api\/plans\/\$\{currentPlanId\}\/direct-edits/)
  assert.match(source, /'Idempotency-Key': key/)
  assert.match(source, /'Idempotency-Key': idempotencyKey/)
  assert.match(source, /'X-Expected-Plan-Revision': String\(revision\)/)
  assert.match(source, /day_date: dayDate/)
  assert.match(source, /duration_min: durationMin/)
  assert.doesNotMatch(source, /after_item_id/)
  assert.doesNotMatch(source, /before_item_id/)
  assert.match(source, /shouldApplyPlanSnapshot/)
  assert.match(source, /recordAcknowledgement/)
  assert.match(source, /canSubmitAgainstSnapshot/)
  assert.match(source, /expectedRevision/)
})

test('time-only drag never writes a date, even when the pointer is over another day', () => {
  const first = item('a', 10, '2026-08-15', { dayId: 'day1' })
  const drop = describeDrop({
    mode: 'time',
    sources: [first],
    primary: first,
    targetDay: { id: 'day2', label: 'Day 2', dayDate: '2026-08-16' },
    deltaHours: 0.5,
  })
  assert.equal(drop.type, 'time')
  assert.deepEqual(drop.operations, [{
    action: 'update',
    item_id: 'a',
    patch: { start_hour: 10.5 },
  }])
  assert.equal(Object.prototype.hasOwnProperty.call(drop.operations[0].patch, 'day_date'), false)
})

test('an invalid member of a batch blocks the whole drop', () => {
  const first = item('a', 23.5, '2026-08-15')
  const second = item('b', 10, '2026-08-15')
  const drop = describeDrop({
    mode: 'time',
    sources: [first, second],
    primary: first,
    deltaHours: 1,
  })
  assert.equal(drop.type, 'invalid')
  assert.equal(drop.operations, null)
  assert.match(drop.label, /outside the day/)
})

test('a missing selected source blocks partial submission', () => {
  const first = item('a', 10, '2026-08-15')
  const drop = describeDrop({
    mode: 'time',
    sources: [first, null],
    primary: first,
    deltaHours: 0.5,
  })
  assert.equal(drop.type, 'invalid')
  assert.equal(drop.operations, null)
})

test('more than 20 operations is rejected as one batch, not split', () => {
  const sources = Array.from({ length: MAX_DIRECT_EDIT_OPERATIONS + 1 }, (_, index) => item(`item-${index}`, 8, '2026-08-15'))
  const drop = describeDrop({
    mode: 'time',
    sources,
    primary: sources[0],
    deltaHours: 0.25,
  })
  assert.equal(drop.type, 'invalid')
  assert.equal(drop.operations, null)
  assert.match(drop.label, /20/)
})

test('replacement patch keeps a known price and does not invent zero', () => {
  const withPrice = replacementPatch({
    title: 'Field Museum',
    place: 'Museum Campus',
    local_title: 'Campo',
    price_per_person: 28,
    lat: 41.86,
    lng: -87.61,
  })
  assert.equal(withPrice.price_per_person, 28)
  const unknown = replacementPatch({
    title: 'Field Museum',
    place: 'Museum Campus',
  })
  assert.equal(Object.prototype.hasOwnProperty.call(unknown, 'price_per_person'), false)
  const operation = replaceOperation('item-1', withPrice)
  assert.equal(operation.patch.price_per_person, 28)
})

test('an unknown write retries the same key, revision, payload, and trip/plan', () => {
  const first = createWriteAttempt({
    kind: 'manual_add',
    tripId: 'trip-1',
    planId: 'plan-1',
    expectedRevision: 7,
    payload: { title: 'Cafe', dayDate: '2026-08-15', startHour: 11.75, durationMin: 90 },
  })
  const retry = reuseOrCreateAttempt(first, {
    kind: 'manual_add',
    tripId: 'trip-1',
    planId: 'plan-1',
    expectedRevision: 7,
    payload: { title: 'Cafe', dayDate: '2026-08-15', startHour: 11.75, durationMin: 90 },
  })
  assert.equal(retry.reused, true)
  assert.equal(retry.attempt.idempotencyKey, first.idempotencyKey)
  assert.equal(retry.attempt.expectedRevision, 7)
  const other = reuseOrCreateAttempt(first, {
    kind: 'replace',
    tripId: 'trip-1',
    planId: 'plan-1',
    expectedRevision: 7,
    payload: [{ action: 'update', item_id: 'a', patch: { title: 'X', place: 'Y' } }],
  })
  assert.equal(other.blocked, true)
  assert.equal(other.attempt.idempotencyKey, first.idempotencyKey)
})

test('replacement retry keeps the exact payload when the live revision moved', () => {
  const payload = [{ action: 'update', item_id: 'a', patch: replacementPatch({ title: 'Art Institute', place: 'Michigan Ave', price_per_person: 12 }) }]
  const first = createWriteAttempt({
    kind: 'replace',
    tripId: 'trip-1',
    planId: 'plan-1',
    expectedRevision: 4,
    payload,
  })
  const retry = reuseOrCreateAttempt(first, {
    kind: 'replace',
    tripId: 'trip-1',
    planId: 'plan-1',
    expectedRevision: 4,
    payload,
  })
  assert.equal(retry.reused, true)
  assert.deepEqual(retry.attempt.payload[0].patch.price_per_person, 12)
  assert.equal(retry.attempt.expectedRevision, 4)
})

test('ACK advances the acknowledged revision without applying the snapshot', () => {
  const epoch = { tripId: 'trip-1', planId: 'plan-1', revision: 7, acknowledgedRevision: null }
  const recorded = recordAcknowledgement(epoch, { plan_id: 'plan-1', plan_revision: 8 }, 'plan-1', 'trip-1')
  assert.equal(recorded.kind, 'advance')
  assert.equal(recorded.epoch.revision, 7)
  assert.equal(recorded.epoch.acknowledgedRevision, 8)
  assert.equal(snapshotPending(recorded.epoch), true)
  assert.equal(canSubmitAgainstSnapshot({
    appliedRevision: recorded.epoch.revision,
    acknowledgedRevision: recorded.epoch.acknowledgedRevision,
    tripId: 'trip-1',
    planId: 'plan-1',
  }).ok, false)
  assert.equal(shouldApplyPlanSnapshot({
    requestTripId: 'trip-1',
    currentTripId: 'trip-1',
    requestSeq: 3,
    latestSeq: 3,
    retained: recorded.epoch,
    incoming: { planId: 'plan-1', revision: 7 },
  }), false)
  const applied = appliedSnapshotEpoch(recorded.epoch, { planId: 'plan-1', revision: 8 }, 'trip-1')
  assert.equal(applied.revision, 8)
  assert.equal(applied.acknowledgedRevision, null)
  assert.equal(snapshotPending(applied), false)
})

test('a late GET from another trip cannot apply after ACK', () => {
  const epoch = { tripId: 'trip-2', planId: 'plan-9', revision: 1, acknowledgedRevision: 2 }
  assert.equal(shouldApplyPlanSnapshot({
    requestTripId: 'trip-1',
    currentTripId: 'trip-2',
    requestSeq: 4,
    latestSeq: 4,
    retained: epoch,
    incoming: { planId: 'plan-1', revision: 9 },
  }), false)
})

test('ACK then failed GET is refresh-only recovery, not retry of the same POST', () => {
  const attempt = createWriteAttempt({
    kind: 'direct_edit',
    tripId: 'trip-1',
    planId: 'plan-1',
    expectedRevision: 8,
    payload: [{ action: 'update', item_id: 'a', patch: { start_hour: 11 } }],
  })
  const pending = resolvePendingAfterWrite({
    attempt,
    outcome: 'committed',
    refresh: 'failed',
    currentTripId: 'trip-1',
    currentPlanId: 'plan-1',
  })
  assert.equal(pending.status, 'refresh_pending')
  assert.equal(canvasRecoveryAction({ pending }).type, 'refresh')
  assert.equal(canvasRecoveryAction({ pending }).label, 'Refresh itinerary')
  const retry = seedWorkspaceAttempt(pending, pending, {
    kind: 'direct_edit',
    tripId: 'trip-1',
    planId: 'plan-1',
    expectedRevision: 8,
    payload: attempt.payload,
  })
  assert.equal(retry.blocked, true)
  assert.equal(retry.reason, 'snapshot_pending')
})

test('unknown write stays pending and blocks a different editing entry', () => {
  const add = {
    ...createWriteAttempt({
      kind: 'manual_add',
      tripId: 'trip-1',
      planId: 'plan-1',
      expectedRevision: 4,
      payload: { title: 'Cafe', dayDate: '2026-08-15', startHour: 11, durationMin: 30 },
    }),
    status: 'unknown',
  }
  const unknown = resolvePendingAfterWrite({
    attempt: add,
    outcome: 'unknown',
    currentTripId: 'trip-1',
    currentPlanId: 'plan-1',
  })
  assert.equal(unknown.status, 'unknown')
  assert.equal(unknown.done, false)
  assert.equal(unknown.idempotencyKey, add.idempotencyKey)
  assert.equal(pendingWriteForWorkspace(unknown, { tripId: 'trip-1', planId: 'plan-1' }).payload.title, 'Cafe')
  assert.equal(pendingWriteForWorkspace(unknown, { tripId: 'trip-1', planId: 'plan-2' }), null)
  assert.equal(pendingWriteForWorkspace(unknown, { tripId: 'trip-2', planId: 'plan-1' }), null)
  const other = seedWorkspaceAttempt(unknown, null, {
    kind: 'replace',
    tripId: 'trip-1',
    planId: 'plan-1',
    expectedRevision: 4,
    payload: [{ action: 'update', item_id: 'a', patch: { title: 'Art Institute' } }],
  })
  assert.equal(other.blocked, true)
  assert.equal(other.attempt.idempotencyKey, add.idempotencyKey)
  const same = seedWorkspaceAttempt(unknown, null, {
    kind: 'manual_add',
    tripId: 'trip-1',
    planId: 'plan-1',
    expectedRevision: 4,
    payload: add.payload,
  })
  assert.equal(same.reused, true)
  assert.equal(same.attempt.idempotencyKey, add.idempotencyKey)
})

test('Review keeps proposed operations; Discard is explicit; Reapply needs a fresh snapshot', () => {
  const operations = [{ action: 'update', item_id: 'a', patch: { start_hour: 11.25 } }]
  const conflict = {
    message: 'The plan changed.',
    operations,
    tripId: 'trip-1',
    planId: 'plan-1',
    reviewed: false,
    refreshFailed: true,
  }
  const reviewed = reviewConflictState(conflict, 9)
  assert.equal(reviewed.reviewed, true)
  assert.equal(reviewed.reviewedRevision, 9)
  assert.equal(reviewed.operations, operations)
  assert.match(reviewed.summary, /11:15 AM|11:15/)
  assert.equal(summarizeOperations(operations).includes('time'), true)
  assert.equal(canReapplyIntent({
    conflict: reviewed,
    pending: null,
    planSnapshotPending: false,
    appliedRevision: 9,
    tripId: 'trip-1',
    planId: 'plan-1',
  }).ok, false)
  assert.equal(canReapplyIntent({
    conflict: reviewed,
    pending: null,
    planSnapshotPending: false,
    appliedRevision: 9,
    tripId: 'trip-1',
    planId: 'plan-1',
  }).reason, 'refresh_required')
  const ready = canReapplyIntent({
    conflict: { ...reviewed, refreshFailed: false },
    pending: null,
    planSnapshotPending: false,
    appliedRevision: 9,
    tripId: 'trip-1',
    planId: 'plan-1',
  })
  assert.equal(ready.ok, true)
  assert.equal(reapplyExpectedRevision(reviewed), 9)
  const blockedByUnknown = canReapplyIntent({
    conflict: { ...reviewed, refreshFailed: false },
    pending: { status: 'unknown' },
    planSnapshotPending: false,
    appliedRevision: 9,
    tripId: 'trip-1',
    planId: 'plan-1',
  })
  assert.equal(blockedByUnknown.ok, false)
  assert.equal(blockedByUnknown.reason, 'unresolved')
})

test('unknown retry that the backend rejects settles local attempts and unblocks a new edit', () => {
  const workspace = { tripId: 'trip-1', planId: 'plan-1' }
  const operations = [{ action: 'update', item_id: 'a', patch: { start_hour: 11.25 } }]
  const attempt = createWriteAttempt({
    kind: 'direct_edit',
    ...workspace,
    expectedRevision: 4,
    payload: operations,
  })
  const pendingUnknown = resolvePendingAfterWrite({
    attempt,
    outcome: 'unknown',
    currentTripId: workspace.tripId,
    currentPlanId: workspace.planId,
  })
  assert.equal(pendingUnknown.status, 'unknown')
  assert.equal(pendingUnknown.done, false)

  const staleResult = {
    outcome: 'rejected',
    failure: {
      kind: 'stale',
      retrySameKey: false,
      message: 'The plan changed.',
      refreshFailed: false,
    },
  }
  const afterStale = localAttemptAfterWrite(attempt, staleResult)
  assert.equal(afterStale.done, true)
  assert.equal(resolvePendingAfterWrite({
    attempt,
    outcome: 'rejected',
    currentTripId: workspace.tripId,
    currentPlanId: workspace.planId,
  }), null)
  const staleConflict = conflictFromStaleAttempt(attempt, staleResult.failure)
  assert.equal(staleConflict.reviewed, false)
  assert.equal(staleConflict.reviewedRevision, null)
  assert.deepEqual(staleConflict.operations, operations)
  const reviewedStale = reviewConflictState(staleConflict, 5)
  assert.equal(reviewedStale.reviewedRevision, 5)
  assert.equal(reapplyExpectedRevision(reviewedStale), 5)
  assert.equal(canReapplyIntent({
    conflict: { ...reviewedStale, refreshFailed: false },
    pending: null,
    planSnapshotPending: false,
    appliedRevision: 5,
    ...workspace,
  }).ok, true)

  const overlap = localAttemptAfterWrite(attempt, {
    outcome: 'rejected',
    failure: { kind: 'schedule_conflict', retrySameKey: false, message: 'That time overlaps another stop.' },
  })
  assert.equal(overlap.done, true)
  const settled = syncLocalAttemptWithPending(null, attempt, workspace)
  assert.equal(settled.done, true)
  const nextEdit = seedWorkspaceAttempt(null, settled, {
    kind: 'direct_edit',
    ...workspace,
    expectedRevision: 5,
    payload: [{ action: 'update', item_id: 'a', patch: { start_hour: 12 } }],
  })
  assert.equal(nextEdit.blocked, false)
  assert.notEqual(nextEdit.attempt.idempotencyKey, attempt.idempotencyKey)

  const addAttempt = createWriteAttempt({
    kind: 'manual_add',
    ...workspace,
    expectedRevision: 4,
    payload: { title: 'Cafe stop', dayDate: '2026-08-15', startHour: 10.5, durationMin: 30 },
  })
  assert.equal(conflictFromStaleAttempt(addAttempt, { kind: 'stale', retrySameKey: false }), null)
  const addSettled = syncLocalAttemptWithPending(null, addAttempt, workspace)
  assert.equal(addSettled.done, true)
  const nextAdd = seedWorkspaceAttempt(null, addSettled, {
    kind: 'manual_add',
    ...workspace,
    expectedRevision: 5,
    payload: { title: 'Cafe stop', dayDate: '2026-08-15', startHour: 11, durationMin: 45 },
  })
  assert.equal(nextAdd.blocked, false)

  const replaceAttempt = createWriteAttempt({
    kind: 'replace',
    ...workspace,
    expectedRevision: 4,
    payload: [{ action: 'update', item_id: 'a', patch: { title: 'Art Institute' } }],
  })
  const replaceSettled = localAttemptAfterWrite(replaceAttempt, {
    outcome: 'rejected',
    failure: { kind: 'protected_item', retrySameKey: false },
  })
  assert.equal(replaceSettled.done, true)
  const nextReplace = seedWorkspaceAttempt(null, replaceSettled, {
    kind: 'replace',
    ...workspace,
    expectedRevision: 5,
    payload: [{ action: 'update', item_id: 'a', patch: { title: 'Cloud Gate' } }],
  })
  assert.equal(nextReplace.blocked, false)
})

test('polling cannot silently replace the reviewed revision used for Reapply', () => {
  const operations = [{ action: 'update', item_id: 'a', patch: { duration_min: 90 } }]
  const conflict = conflictFromStaleAttempt({
    payload: operations,
    tripId: 'trip-1',
    planId: 'plan-1',
  }, { kind: 'stale', message: 'The plan changed.' })
  const reviewed = reviewConflictState(conflict, 9)
  assert.equal(reviewed.reviewedRevision, 9)
  assert.equal(reapplyExpectedRevision(reviewed), 9)
  const advanced = conflictAfterSnapshotAdvance(reviewed, 10)
  assert.equal(advanced.reviewed, false)
  assert.equal(advanced.confirming, false)
  assert.equal(reapplyExpectedRevision(advanced), 9)
  assert.equal(canReapplyIntent({
    conflict: advanced,
    pending: null,
    planSnapshotPending: false,
    appliedRevision: 10,
    tripId: 'trip-1',
    planId: 'plan-1',
  }).reason, 'review_required')
  assert.equal(canReapplyIntent({
    conflict: { ...reviewed, confirming: true },
    pending: null,
    planSnapshotPending: false,
    appliedRevision: 10,
    tripId: 'trip-1',
    planId: 'plan-1',
  }).reason, 'revision_changed')
  const rereviewed = reviewConflictState(advanced, 10)
  assert.equal(rereviewed.reviewedRevision, 10)
  assert.equal(reapplyExpectedRevision(rereviewed), 10)
  assert.notEqual(reapplyExpectedRevision(reviewed), reapplyExpectedRevision(rereviewed))
})

test('canvas retry reuses mutation handling and pins Reapply to the reviewed revision', async () => {
  const canvas = await readFile(new URL('../../trip/src/final/plan-feature/useItineraryCanvas.js', import.meta.url), 'utf8')
  assert.match(canvas, /applyWriteResult/)
  assert.match(canvas, /submitOperations\(pending\.payload, pending\)/)
  assert.match(canvas, /return applyWriteResult\(pending, result\)/)
  assert.match(canvas, /reviewConflictState\(current, appRef\.current\.planRevision\)/)
  assert.match(canvas, /conflictAfterSnapshotAdvance\(current, app\.planRevision\)/)
  assert.match(canvas, /const expectedRevision = reapplyExpectedRevision\(conflict\)/)
  assert.match(canvas, /expectedRevision,/)
  assert.doesNotMatch(canvas, /expectedRevision:\s*live\.planRevision/)
  const add = await readFile(new URL('../../trip/src/final/plan-feature/PlanFeature.jsx', import.meta.url), 'utf8')
  assert.match(add, /syncLocalAttemptWithPending/)
  const replace = await readFile(new URL('../../trip/src/final/plan-feature/ItineraryCanvas.jsx', import.meta.url), 'utf8')
  assert.match(replace, /logicalDropTarget/)
  assert.match(replace, /finishCardDrag\(target, !valid\)/)
  assert.match(replace, /position: 'empty'/)
  assert.match(replace, /position: 'before'/)
  assert.match(replace, /position: 'after'/)
  assert.doesNotMatch(replace, /Add stop needs a gap/)
})

test('explicit Manual Add placement covers empty, before, between, and after', () => {
  const empty = { dayDate: '2026-08-15', items: [] }
  assert.deepEqual(addStopAnchors(empty).map(anchor => anchor.position), ['empty'])
  assert.equal(planDayIdentity({ day_date: '2026-08-15', items: [] }).empty, true)
  assert.equal(planDayIdentity({ day_date: '2026-08-15', items: [] }).dayDate, '2026-08-15')
  assert.equal(planDayIdentity({ items: [{ dayDate: '2026-08-16' }] }).dayDate, null)
  const first = item('a', 10, '2026-08-15', { durationMin: 60 })
  const second = item('b', 14, '2026-08-15', { durationMin: 90 })
  const filled = { dayDate: '2026-08-15', items: [first, second] }
  assert.deepEqual(addStopAnchors(filled).map(anchor => anchor.position), ['before', 'between', 'after'])
  assert.equal(suggestedAddStartHour({ position: 'empty' }), 10)
  assert.equal(suggestedAddStartHour({ position: 'before', beforeItem: first }), 9.5)
  assert.equal(suggestedAddStartHour({ position: 'after', afterItem: second }), 15.5)
  assert.equal(suggestedAddStartHour({
    position: 'between',
    afterItem: first,
    beforeItem: second,
  }), 12.5)
  const body = manualAddRequestBody({
    title: ' Tokyo Tower ',
    dayDate: '2026-08-15',
    startHour: 10.5,
    durationMin: 90,
  })
  assert.deepEqual(body, {
    title: 'Tokyo Tower',
    day_date: '2026-08-15',
    start_hour: 10.5,
    duration_min: 90,
  })
  assert.deepEqual(manualAddRequestBody({
    title: 'Clock Cafe',
    dayDate: '2026-08-15',
    startHour: '10:00',
    durationMin: '90',
  }), {
    title: 'Clock Cafe',
    day_date: '2026-08-15',
    start_hour: 10,
    duration_min: 90,
  })
  assert.equal(Object.prototype.hasOwnProperty.call(body, 'after_item_id'), false)
  assert.equal(Object.prototype.hasOwnProperty.call(body, 'before_item_id'), false)
  assert.equal(manualAddRequestBody({ title: 'X', dayDate: '2026-08-15', startHour: 23.75, durationMin: 60 }), null)
  const payload = manualAddAttemptPayload(body)
  const attempt = createWriteAttempt({
    kind: 'manual_add',
    tripId: 'trip-1',
    planId: 'plan-1',
    expectedRevision: 7,
    payload,
  })
  const retry = reuseOrCreateAttempt(attempt, {
    kind: 'manual_add',
    tripId: 'trip-1',
    planId: 'plan-1',
    expectedRevision: 7,
    payload,
  })
  assert.equal(retry.reused, true)
  assert.equal(retry.attempt.payload.durationMin, 90)
  assert.equal(retry.attempt.payload.dayDate, '2026-08-15')
  assert.equal(DEFAULT_ADD_DURATION_MIN, 30)
})

test('null replacement facts are unknown, not zero, and drop map coordinates', () => {
  assert.equal(itemMapCoords({ coords: null }), null)
  assert.equal(itemMapCoords({ coords: [null, null] }), null)
  assert.equal(itemMapCoords({ coords: [41.88] }), null)
  assert.deepEqual(itemMapCoords({ coords: [41.8796, -87.6237] }), [41.8796, -87.6237])
  assert.equal(describeNumericFact(null).kind, 'unknown')
  assert.equal(describeNumericFact(0).kind, 'zero')
  assert.equal(describeNumericFact(28).kind, 'known')
  const omitted = replacementPatch({ title: 'Unknown Cafe', place: 'Somewhere' })
  assert.equal(Object.prototype.hasOwnProperty.call(omitted, 'price_per_person'), false)
  assert.equal(Object.prototype.hasOwnProperty.call(omitted, 'lat'), false)
  assert.equal(Object.prototype.hasOwnProperty.call(omitted, 'photo_url'), false)
  const scheduleOnly = buildTimeOperation(item('a', 10, '2026-08-15'), 11)
  assert.deepEqual(scheduleOnly.patch, { start_hour: 11 })
  assert.equal(Object.prototype.hasOwnProperty.call(scheduleOnly.patch, 'title'), false)
  assert.equal(Object.prototype.hasOwnProperty.call(scheduleOnly.patch, 'place'), false)
  assert.equal(Object.prototype.hasOwnProperty.call(scheduleOnly.patch, 'price_per_person'), false)
  const emptyDayMove = describeDrop({
    mode: 'combined',
    sources: [item('a', 10, '2026-08-15')],
    primary: item('a', 10, '2026-08-15'),
    targetDay: { id: 'day3', label: 'Day 3', dayDate: '2026-08-17' },
    deltaHours: 0,
  })
  assert.equal(emptyDayMove.type, 'cross-day')
  assert.equal(emptyDayMove.operations[0].patch.day_date, '2026-08-17')
  assert.equal(Object.prototype.hasOwnProperty.call(emptyDayMove.operations[0].patch, 'start_hour'), false)
})

test('a new Plan does not inherit another Plan acknowledgement floor', () => {
  const old = { tripId: 'trip-1', planId: 'plan-old', revision: 14, acknowledgedRevision: 15 }
  assert.equal(shouldApplyPlanSnapshot({
    requestTripId: 'trip-1',
    currentTripId: 'trip-1',
    requestSeq: 8,
    latestSeq: 8,
    retained: old,
    incoming: { planId: 'plan-new', revision: 1 },
  }), true)
  const applied = appliedSnapshotEpoch(old, { planId: 'plan-new', revision: 1 }, 'trip-1')
  assert.equal(applied.planId, 'plan-new')
  assert.equal(applied.revision, 1)
  assert.equal(applied.acknowledgedRevision, null)
  assert.equal(snapshotPending(applied), false)
  const ignoredAck = recordAcknowledgement(applied, { plan_id: 'plan-old', plan_revision: 16 }, 'plan-old', 'trip-1')
  assert.equal(ignoredAck.kind, 'ignored')
  assert.equal(ignoredAck.epoch.acknowledgedRevision, null)
})

test('blank Manual Add start time does not become midnight', () => {
  assert.equal(manualAddRequestBody({ title: 'X', dayDate: '2026-08-15', startHour: '', durationMin: 30 }), null)
  assert.equal(manualAddRequestBody({ title: 'X', dayDate: '2026-08-15', startHour: '   ', durationMin: 30 }), null)
  assert.equal(manualAddRequestBody({ title: 'X', dayDate: '2026-08-15', durationMin: 30 }), null)
  assert.equal(manualAddRequestBody({ title: 'Midnight Cafe', dayDate: '2026-08-15', startHour: '00:00', durationMin: 30 }).start_hour, 0)
  assert.equal(manualAddRequestBody({ title: 'Midnight Cafe', dayDate: '2026-08-15', startHour: 0, durationMin: 30 }).start_hour, 0)
})

test('A1 terminal write result distinguishes committed, rejected, and discarded outcomes', () => {
  const attempt = createWriteAttempt({
    kind: 'assistant_apply',
    tripId: 'trip-1',
    planId: 'plan-1',
    expectedRevision: 7,
    payload: [{ action: 'update', item_id: 'a', patch: { start_hour: 11 } }],
    idempotencyKey: 'apply-keep',
  })
  const committed = terminalWriteResult({ attempt, outcome: 'committed', refresh: 'failed' })
  assert.equal(committed.idempotencyKey, 'apply-keep')
  assert.equal(committed.expectedRevision, 7)
  assert.deepEqual(committed.payload, attempt.payload)
  const applied = markTerminalRefreshApplied(committed, { tripId: 'trip-1', planId: 'plan-1' })
  assert.equal(applied.refresh, 'applied')
  const rejected = terminalWriteResult({
    attempt,
    outcome: 'rejected',
    failure: { kind: 'stale', message: 'The plan changed.' },
  })
  assert.equal(rejected.outcome, 'rejected')
  assert.equal(terminalWriteResult({ attempt, outcome: 'discarded' }).outcome, 'discarded')
})

test('TripAppState exposes Current Plan refresh and keeps unresolved writes in source', async () => {
  const source = await readFile(new URL('../../trip/src/final/TripAppState.jsx', import.meta.url), 'utf8')
  assert.match(source, /refreshPlan,/)
  assert.match(source, /refreshPlanRecovery,/)
  assert.match(source, /pendingA1Write/)
  assert.match(source, /lastA1WriteResult/)
  assert.match(source, /retryPendingA1Write/)
  assert.match(source, /nextPending\?\.status !== 'unknown'/)
  assert.doesNotMatch(source, /appRef\.current\.refreshPlan/)
})
