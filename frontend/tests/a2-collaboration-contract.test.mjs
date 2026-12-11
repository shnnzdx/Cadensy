import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'
import {
  applyAssistantFollowupPatch,
  approvalControlCopy,
  approvalDesiredState,
  assistantApplyFollowup,
  beginApprovalAction,
  beginApprovalRefresh,
  bindAssistantApplyContext,
  canBeginApprovalAction,
  changeRequestBody,
  changeRequestListCopy,
  classifyAssistantApplyResult,
  completeApprovalAction,
  completeApprovalRefresh,
  createApprovalAttempt,
  decideOfflineSummaryAction,
  directEditOperationsFromChangePatch,
  emptyApprovalControlState,
  interpretApprovalError,
  interpretChangeRequestError,
  itemCanEdit,
  liveEditPermissionRecheck,
  normalizeItemCollaboration,
  normalizeOfflineSummary,
  offlineSummaryCopy,
  protectionFeedbackLabel,
  reconcileApprovalControlState,
  shouldAcknowledgeOfflineSummary,
  shouldApplyChangeRequestList,
  shouldClearDisplayedOfflineSummary,
  shouldCompleteFirstVisibleRead,
  workspaceIdentityMatches,
} from '../../trip/src/final/plan-feature/a2CollaborationContract.js'
import { describeDrop, shouldApplyPlanSnapshot, terminalWriteResult } from '../../trip/src/final/plan-feature/directEditContract.js'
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

const approvedItem = (extra = {}) => normalizeItemCollaboration({
  item_content_version: extra.itemContentVersion ?? 1,
  approval: {
    count: extra.count ?? 1,
    eligible_member_count: extra.eligible ?? 4,
    threshold: extra.threshold ?? 3,
    approved_by_me: extra.approved_by_me ?? true,
  },
  protection: extra.protection || { protected: false, reason: null },
  permissions: extra.permissions || { can_edit: true, can_approve: true, can_request_change: false, can_manage_booking: false },
  booked: false,
})

test('Current Plan A2 fields are preserved without inventing consensus', () => {
  const normalized = normalizeItemCollaboration({
    item_content_version: 2,
    approval: { count: 2, eligible_member_count: 4, threshold: 3, approved_by_me: true },
    protection: { protected: false, reason: null },
    permissions: { can_edit: true, can_approve: true, can_request_change: false, can_manage_booking: false },
    booked: false,
    settledness: 'loose',
  })
  assert.equal(normalized.itemContentVersion, 2)
  assert.equal(normalized.approval.count, 2)
  assert.equal(normalized.approval.threshold, 3)
  assert.equal(normalized.protection.protected, false)
  assert.equal(normalized.permissions.can_edit, true)
  assert.equal(normalized.booked, false)
  assert.equal(normalizeItemCollaboration({
    protection: { protected: false, reason: null },
    permissions: { can_edit: true, can_approve: false, can_request_change: false, can_manage_booking: false },
    settledness: 'settled',
  }).protection.protected, false)
  assert.equal(normalizeItemCollaboration({
    settledness: 'booked',
  }).protection.protected, true)
  assert.equal(normalizeItemCollaboration({
    settledness: 'settled',
  }).protection.protected, false)
  assert.equal(itemCanEdit({ settledness: 'loose' }), true)
  assert.equal(itemCanEdit({ settledness: 'removed' }), false)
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

test('successful approval followed by withdrawal uses a new desired state on the same control', () => {
  const identity = { tripId: 'trip-1', membershipId: 'mem-1', itemId: 'item-1' }
  let state = emptyApprovalControlState()
  const idle = { ...approvedItem({ approved_by_me: false, count: 0 }), id: 'item-1', title: 'Museum' }
  const approve = createApprovalAttempt({
    itemId: idle.id,
    approved: approvalDesiredState(idle),
    itemContentVersion: idle.itemContentVersion,
    tripId: identity.tripId,
    membershipId: identity.membershipId,
  })
  assert.equal(approve.approved, true)
  assert.equal(canBeginApprovalAction(state, { canApprove: true }), true)
  state = beginApprovalAction(state, approve)
  assert.equal(state.pending, true)
  assert.equal(canBeginApprovalAction(state, { canApprove: true }), false)
  state = completeApprovalAction(state, { seq: state.seq, identity, result: { approval: { approved_by_me: true } } })
  assert.equal(state.pending, false)
  assert.equal(state.inflight, null)
  assert.equal(state.recovery, null)

  const live = { ...approvedItem({ approved_by_me: true, count: 1 }), id: 'item-1' }
  const withdraw = createApprovalAttempt({
    itemId: live.id,
    approved: approvalDesiredState(live),
    itemContentVersion: live.itemContentVersion,
    tripId: identity.tripId,
    membershipId: identity.membershipId,
  })
  assert.equal(withdraw.approved, false)
  assert.equal(canBeginApprovalAction(state, { canApprove: true }), true)
  state = beginApprovalAction(state, withdraw)
  state = completeApprovalAction(state, { seq: state.seq, identity, result: { approval: { approved_by_me: false } } })
  assert.equal(state.inflight, null)
  assert.equal(state.message, '')
})

test('unknown approval retried with identical desired state and content version', () => {
  const identity = { tripId: 'trip-1', membershipId: 'mem-1', itemId: 'item-1' }
  const live = { ...approvedItem({ approved_by_me: false, count: 0, itemContentVersion: 2 }), id: 'item-1' }
  let state = beginApprovalAction(emptyApprovalControlState(), createApprovalAttempt({
    itemId: live.id,
    approved: true,
    itemContentVersion: 2,
    tripId: identity.tripId,
    membershipId: identity.membershipId,
  }))
  const frozen = state.inflight
  state = completeApprovalAction(state, {
    seq: state.seq,
    identity,
    error: { status: 0 },
  })
  assert.equal(state.recovery.kind, 'retry')
  assert.deepEqual(state.recovery.attempt, frozen)
  assert.equal(state.recovery.attempt.approved, true)
  assert.equal(state.recovery.attempt.itemContentVersion, 2)
  const laterLive = { ...live, itemContentVersion: 3, approval: { ...live.approval, count: 0 } }
  assert.equal(approvalDesiredState(laterLive), true)
  assert.notEqual(laterLive.itemContentVersion, state.recovery.attempt.itemContentVersion)
  state = beginApprovalAction(state, state.recovery.attempt)
  assert.equal(state.inflight.itemContentVersion, 2)
  assert.equal(state.inflight.approved, true)
})

test('successful approval followed by GET failure offers refresh-only recovery', () => {
  const identity = { tripId: 'trip-1', membershipId: 'mem-1' }
  let state = beginApprovalAction(emptyApprovalControlState(), createApprovalAttempt({
    itemId: 'item-1',
    approved: true,
    itemContentVersion: 1,
    tripId: 'trip-1',
    membershipId: 'mem-1',
  }))
  const frozen = state.inflight
  state = completeApprovalAction(state, {
    seq: state.seq,
    identity,
    error: {
      approval: {
        kind: 'refresh_failed',
        retrySameState: false,
        refreshOnly: true,
        message: 'Approval saved. Refresh the itinerary to see it.',
      },
    },
  })
  assert.equal(state.recovery.kind, 'refresh')
  assert.equal(state.inflight, null)
  assert.notEqual(state.recovery.kind, 'retry')
  assert.equal(frozen.approved, true)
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

test('first visit initialized=false with through=null is silent ack, not a banner', () => {
  const summary = normalizeOfflineSummary({ initialized: false, count: 0, through: null })
  assert.equal(summary.initialized, false)
  assert.equal(summary.through, null)
  const decision = decideOfflineSummaryAction({
    summary,
    planPresented: true,
    planPending: false,
    workspaceVisible: true,
    identityMatches: true,
    displayedUnread: null,
    isFirstVisibleRead: true,
    ackInFlight: false,
  })
  assert.equal(decision.kind, 'silent_ack')
  assert.equal(decision.through, null)
  assert.equal(shouldAcknowledgeOfflineSummary({ displayedThrough: null, requestedThrough: null }), true)
  assert.equal(offlineSummaryCopy({ count: 0 }), null)
})

test('first visit initialized=false with an existing committed boundary still suppresses the banner', () => {
  const through = '2026-09-01T09:50:00.123456+00:00'
  const summary = normalizeOfflineSummary({ initialized: false, count: 0, through })
  const decision = decideOfflineSummaryAction({
    summary,
    planPresented: true,
    planPending: false,
    workspaceVisible: true,
    identityMatches: true,
    displayedUnread: null,
    isFirstVisibleRead: true,
    ackInFlight: false,
  })
  assert.equal(decision.kind, 'silent_ack')
  assert.equal(decision.through, through)
  assert.equal(offlineSummaryCopy({ count: 0 }), null)
})

test('active browsing advances the boundary; a displayed unread through A cannot ack B', () => {
  const throughA = '2026-09-01T14:00:00.000000+00:00'
  const throughB = '2026-09-01T15:00:00.000000+00:00'
  const returnVisit = decideOfflineSummaryAction({
    summary: { initialized: true, count: 1, through: throughA },
    planPresented: true,
    planPending: false,
    workspaceVisible: true,
    identityMatches: true,
    displayedUnread: null,
    isFirstVisibleRead: true,
    ackInFlight: false,
  })
  assert.equal(returnVisit.kind, 'show_banner')
  assert.equal(returnVisit.through, throughA)
  assert.equal(offlineSummaryCopy({ count: 1 }), '1 change while you were away')

  const whileUnread = decideOfflineSummaryAction({
    summary: { initialized: true, count: 2, through: throughB },
    planPresented: true,
    planPending: false,
    workspaceVisible: true,
    identityMatches: true,
    displayedUnread: { through: throughA, count: 1 },
    isFirstVisibleRead: false,
    ackInFlight: false,
  })
  assert.equal(whileUnread.kind, 'keep_banner')
  assert.equal(whileUnread.through, throughA)
  assert.equal(shouldAcknowledgeOfflineSummary({
    displayedThrough: throughA,
    requestedThrough: throughB,
  }), false)

  const browsing = decideOfflineSummaryAction({
    summary: { initialized: true, count: 1, through: throughB },
    planPresented: true,
    planPending: false,
    workspaceVisible: true,
    identityMatches: true,
    displayedUnread: null,
    isFirstVisibleRead: false,
    ackInFlight: false,
  })
  assert.equal(browsing.kind, 'silent_ack')
  assert.equal(browsing.through, throughB)
})

test('organizer request list and requester-only member view stay role-correct', () => {
  assert.equal(changeRequestListCopy('organizer').title, 'Change requests')
  assert.equal(changeRequestListCopy('participant').title, 'My change requests')
  assert.match(changeRequestListCopy('participant').hint, /does not mean the itinerary changed/)
  assert.equal(shouldApplyChangeRequestList({
    request: { tripId: 'trip-1', membershipId: 'mem-1', status: 'open', seq: 2 },
    current: { tripId: 'trip-1', membershipId: 'mem-1', status: 'handled', latestSeq: 2 },
  }), false)
  assert.equal(shouldApplyChangeRequestList({
    request: { tripId: 'trip-1', membershipId: 'mem-1', status: 'open', seq: 2 },
    current: { tripId: 'trip-1', membershipId: 'mem-1', status: 'open', latestSeq: 2 },
  }), true)
})

test('request handling reflected in the member view does not imply itinerary change', () => {
  const memberCopy = changeRequestListCopy('guest')
  assert.equal(memberCopy.title, 'My change requests')
  assert.doesNotMatch(memberCopy.hint, /Approved/)
  assert.match(memberCopy.hint, /reviewed/)
})

test('late A2 results after workspace switch are ignored', () => {
  const identity = { tripId: 'trip-1', membershipId: 'mem-1' }
  let state = beginApprovalAction(emptyApprovalControlState(), createApprovalAttempt({
    itemId: 'item-1',
    approved: true,
    itemContentVersion: 1,
    tripId: 'trip-1',
    membershipId: 'mem-1',
  }))
  const seq = state.seq
  state = completeApprovalAction(state, {
    seq,
    identity: { tripId: 'trip-2', membershipId: 'mem-9' },
    result: { ignored: true },
  })
  assert.equal(state.pending, false)
  assert.equal(state.message, '')
  assert.equal(workspaceIdentityMatches({ tripId: 'trip-1', membershipId: 'mem-1' }, { tripId: 'trip-2', membershipId: 'mem-9' }), false)
  assert.equal(shouldApplyChangeRequestList({
    request: { tripId: 'trip-1', membershipId: 'mem-1', status: 'open', seq: 1 },
    current: { tripId: 'trip-2', membershipId: 'mem-1', status: 'open', latestSeq: 1 },
  }), false)
})

test('unknown AI Apply uses the A1 terminal result, not pending-write disappearance', () => {
  const attempt = {
    kind: 'assistant_apply',
    idempotencyKey: 'apply-1',
    tripId: 'trip-1',
    planId: 'plan-1',
    membershipId: 'mem-1',
    expectedRevision: 4,
    payload: [{ action: 'update', item_id: 'item-1', patch: { start_hour: 11 } }],
    status: 'unknown',
  }
  const workspace = { tripId: 'trip-1', planId: 'plan-1', membershipId: 'mem-1' }
  assert.equal(assistantApplyFollowup({
    pending: attempt,
    attempt,
    workspace,
  }).kind, 'unknown')
  assert.equal(assistantApplyFollowup({
    pending: null,
    attempt,
    workspace,
  }).kind, 'idle')

  const committed = terminalWriteResult({ attempt, outcome: 'committed', refresh: 'applied' })
  assert.equal(assistantApplyFollowup({
    pending: null,
    attempt,
    workspace,
    terminal: committed,
  }).kind, 'applied')
  assert.equal(applyAssistantFollowupPatch({ applyAttempt: attempt, applied: false }, { kind: 'applied' }).applied, true)

  const rejected = terminalWriteResult({
    attempt,
    outcome: 'rejected',
    failure: { kind: 'stale', message: 'The plan changed. Review the latest itinerary, then reapply this edit if you still want it.' },
  })
  const rejectedFollowup = assistantApplyFollowup({
    pending: null,
    attempt,
    workspace,
    terminal: rejected,
  })
  assert.equal(rejectedFollowup.kind, 'rejected')
  const rejectedPatch = applyAssistantFollowupPatch({ applyAttempt: attempt, applied: false, applying: false }, rejectedFollowup)
  assert.equal(rejectedPatch.applied, false)
  assert.match(rejectedPatch.applyError, /Review the latest itinerary/)

  const refreshTerminal = terminalWriteResult({ attempt, outcome: 'committed', refresh: 'failed' })
  assert.equal(assistantApplyFollowup({
    pending: null,
    attempt,
    workspace,
    terminal: refreshTerminal,
  }).kind, 'refresh')
  assert.equal(applyAssistantFollowupPatch({ applyAttempt: attempt, applied: false }, { kind: 'refresh' }).applied, false)

  assert.equal(assistantApplyFollowup({
    pending: null,
    attempt,
    workspace: { tripId: 'trip-2', planId: 'plan-9', membershipId: 'mem-9' },
    terminal: committed,
  }).kind, 'discarded')
})

test('rejected mutation followed by failed refresh is not displayed as saved', () => {
  const result = classifyAssistantApplyResult({
    outcome: 'rejected',
    refresh: 'failed',
    failure: { message: 'This stop is protected, so the plan was not changed.' },
  })
  assert.equal(result.kind, 'rejected')
  const patch = applyAssistantFollowupPatch({
    applyAttempt: { idempotencyKey: 'apply-1', status: 'unknown' },
    applied: false,
    applying: true,
  }, result)
  assert.equal(patch.applied, false)
  assert.match(patch.applyError, /protected/)
  assert.doesNotMatch(patch.applyError, /saved/)
})

test('committed mutation with ignored or missing refresh is not applied', () => {
  const ignored = classifyAssistantApplyResult({ outcome: 'committed', refresh: 'ignored' })
  assert.equal(ignored.kind, 'discarded')
  const ignoredPatch = applyAssistantFollowupPatch({
    applyAttempt: { idempotencyKey: 'apply-1' },
    applied: false,
  }, ignored)
  assert.equal(ignoredPatch.applied, false)
  assert.doesNotMatch(ignoredPatch.applyError || '', /saved/)
  assert.equal(classifyAssistantApplyResult({ outcome: 'replayed' }).kind, 'discarded')
})

test('committed mutation with an applied snapshot is applied', () => {
  const result = classifyAssistantApplyResult({ outcome: 'committed', refresh: 'applied' })
  assert.equal(result.kind, 'applied')
  assert.equal(applyAssistantFollowupPatch({
    applyAttempt: { idempotencyKey: 'apply-1' },
    applied: false,
  }, result).applied, true)
  assert.equal(classifyAssistantApplyResult({ outcome: 'replayed', refresh: 'applied' }).kind, 'applied')
  assert.equal(classifyAssistantApplyResult({ outcome: 'committed', refresh: 'failed' }).kind, 'refresh')
})

test('change-request 409 item_not_protected is not a vote or written-reason prompt', () => {
  const result = interpretChangeRequestError({
    status: 409,
    body: { detail: { code: 'item_not_protected' } },
  })
  assert.equal(result.kind, 'not_protected')
  assert.doesNotMatch(result.message, /vote/)
  assert.doesNotMatch(result.message, /written reason/)
})

test('stale AI proposal cannot silently use a newer revision', () => {
  assert.equal(bindAssistantApplyContext({
    itemId: 'item-1',
    patch: { start_hour: 11 },
    itemContentVersion: 2,
    capturedPlanRevision: null,
    tripId: 'trip-1',
    planId: 'plan-1',
    membershipId: 'mem-1',
  }).ok, false)
  assert.equal(bindAssistantApplyContext({
    itemId: 'item-1',
    patch: { start_hour: 11 },
    itemContentVersion: 2,
    capturedPlanRevision: 4,
    tripId: 'trip-1',
    planId: 'plan-1',
    membershipId: 'mem-1',
  }).capturedPlanRevision, 4)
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

test('unsuccessful approval refresh keeps refresh-only recovery', () => {
  const identity = { tripId: 'trip-1', membershipId: 'mem-1' }
  let state = beginApprovalAction(emptyApprovalControlState(), createApprovalAttempt({
    itemId: 'item-1',
    approved: true,
    itemContentVersion: 1,
    tripId: 'trip-1',
    membershipId: 'mem-1',
  }))
  const frozen = state.inflight
  state = completeApprovalAction(state, {
    seq: state.seq,
    identity,
    error: {
      approval: {
        kind: 'refresh_failed',
        retrySameState: false,
        refreshOnly: true,
        message: 'Approval saved. Refresh the itinerary to see it.',
      },
    },
  })
  assert.equal(state.recovery.kind, 'refresh')
  assert.deepEqual(state.recovery.attempt, frozen)
  state = beginApprovalRefresh(state)
  assert.equal(state.pending, true)
  state = completeApprovalRefresh(state, { seq: state.seq, identity, result: { ok: false } })
  assert.equal(state.recovery.kind, 'refresh')
  assert.deepEqual(state.recovery.attempt, frozen)
  assert.match(state.message, /Refresh the itinerary/)
  assert.equal(canBeginApprovalAction(state, {
    canApprove: true,
    attempt: createApprovalAttempt({
      itemId: 'item-1',
      approved: false,
      itemContentVersion: 1,
      tripId: 'trip-1',
      membershipId: 'mem-1',
    }),
  }), false)
})

test('unresolved approval retry is not replaced by a new desired state', () => {
  const identity = { tripId: 'trip-1', membershipId: 'mem-1' }
  const original = createApprovalAttempt({
    itemId: 'item-1',
    approved: true,
    itemContentVersion: 2,
    tripId: 'trip-1',
    membershipId: 'mem-1',
  })
  let state = beginApprovalAction(emptyApprovalControlState(), original)
  state = completeApprovalAction(state, { seq: state.seq, identity, error: { status: 0 } })
  assert.equal(state.recovery.kind, 'retry')
  assert.equal(state.recovery.attempt.approved, true)
  assert.equal(state.recovery.attempt.itemContentVersion, 2)
  const replacement = createApprovalAttempt({
    itemId: 'item-1',
    approved: false,
    itemContentVersion: 3,
    tripId: 'trip-1',
    membershipId: 'mem-1',
  })
  assert.equal(canBeginApprovalAction(state, { canApprove: true, attempt: replacement }), false)
  const blocked = beginApprovalAction(state, replacement)
  assert.equal(blocked, state)
  assert.equal(canBeginApprovalAction(state, { canApprove: true, attempt: original }), true)
  const retried = beginApprovalAction(state, original)
  assert.equal(retried.inflight.approved, true)
  assert.equal(retried.inflight.itemContentVersion, 2)

  const liveNewer = {
    id: 'item-1',
    itemContentVersion: 3,
    approval: { approved_by_me: false, count: 0, eligible_member_count: 4, threshold: 3 },
    permissions: { can_approve: true, can_edit: true },
  }
  const afterPoll = reconcileApprovalControlState(state, { item: liveNewer, identity })
  assert.equal(afterPoll.recovery.kind, 'retry')
  assert.equal(afterPoll.recovery.attempt.itemContentVersion, 2)
})

test('failed Current Plan presentation does not complete the first visible offline read', () => {
  const through = '2026-09-01T14:00:00.000000+00:00'
  const waiting = decideOfflineSummaryAction({
    summary: { initialized: true, count: 2, through },
    planPresented: false,
    planPending: false,
    workspaceVisible: true,
    identityMatches: true,
    displayedUnread: null,
    isFirstVisibleRead: true,
    ackInFlight: false,
  })
  assert.equal(waiting.kind, 'wait_for_plan')
  assert.equal(shouldCompleteFirstVisibleRead({ planPresented: false, decision: waiting }), false)

  const later = decideOfflineSummaryAction({
    summary: { initialized: true, count: 2, through },
    planPresented: true,
    planPending: false,
    workspaceVisible: true,
    identityMatches: true,
    displayedUnread: null,
    isFirstVisibleRead: true,
    ackInFlight: false,
  })
  assert.equal(later.kind, 'show_banner')
  assert.equal(shouldCompleteFirstVisibleRead({ planPresented: true, decision: later }), true)
  assert.equal(shouldClearDisplayedOfflineSummary({
    displayed: { through, count: 2 },
    acknowledgedThrough: '2026-09-01T15:00:00.000000+00:00',
    requestIdentity: { tripId: 'trip-1', membershipId: 'mem-1' },
    currentIdentity: { tripId: 'trip-1', membershipId: 'mem-1' },
  }), false)
  assert.equal(shouldClearDisplayedOfflineSummary({
    displayed: { through, count: 2 },
    acknowledgedThrough: through,
    requestIdentity: { tripId: 'trip-1', membershipId: 'mem-1' },
    currentIdentity: { tripId: 'trip-1', membershipId: 'mem-1' },
  }), true)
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
  assert.match(source, /listChangeRequests = useCallback\(async \(\{ status = 'open' \} = \{\}\) => \{/)
  assert.match(source, /initialized: false/)
  assert.match(source, /through: through === undefined \? null : through/)
  assert.match(source, /lastA1WriteResult/)
  assert.match(source, /terminalWriteResult/)
  assert.match(source, /applied: result\.refresh === 'applied'/)
  assert.match(source, /interpretChangeRequestError\(err\)\.message/)
})
