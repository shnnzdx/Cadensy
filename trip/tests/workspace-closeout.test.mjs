import assert from 'node:assert/strict'
import test from 'node:test'
import { focusManager, QueryClient, onlineManager } from '@tanstack/react-query'
import {
  assertWorkspaceWriteOnline,
  currentPlanDiscoveryDue,
  independentWorkspaceLanes,
  keepNewestWorkspaceRevision,
  retainCurrentPlanDiscoveryMetadata,
  workspaceSnapshotKey,
  workspaceWriteMutationPolicy,
} from '../src/final/workspaceSnapshot.js'

const deferred = () => {
  let resolve
  let reject
  const promise = new Promise((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

const makeClient = () => new QueryClient({
  defaultOptions: {
    queries: { retry: false, gcTime: 0 },
    mutations: { retry: false, gcTime: 0 },
  },
})

const keyFor = ({ identity = 'account:member-a', membership = 'member-a', trip = 'trip-a', plan = 'plan-a' } = {}) => (
  workspaceSnapshotKey({ sessionIdentity: identity, membershipId: membership, tripId: trip, planId: plan })
)

test('workspace query client coalesces concurrent refreshes for one identity and preserves newer snapshots', async () => {
  const client = makeClient()
  const pending = deferred()
  let calls = 0
  const options = {
    queryKey: keyFor(),
    staleTime: 0,
    structuralSharing: keepNewestWorkspaceRevision,
    queryFn: () => { calls += 1; return pending.promise },
  }
  const first = client.fetchQuery(options)
  const concurrent = client.fetchQuery(options)
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(calls, 1, 'concurrent refreshes must share the in-flight Workspace read')
  pending.resolve({ plan_id: 'plan-a', workspace_revision: 8, approvals: ['current'] })
  await Promise.all([first, concurrent])

  await client.fetchQuery({
    ...options,
    queryFn: async () => ({ plan_id: 'plan-a', workspace_revision: 7, approvals: ['stale'] }),
  })
  const stale = client.getQueryData(options.queryKey)
  assert.equal(stale.workspace_revision, 8)
  assert.deepEqual(stale.approvals, ['current'])
  await client.fetchQuery({
    ...options,
    queryFn: async () => ({ plan_id: 'plan-a', workspace_revision: 8, approvals: ['new approval'] }),
  })
  const equalRevisionCollaborationUpdate = client.getQueryData(options.queryKey)
  assert.deepEqual(equalRevisionCollaborationUpdate.approvals, ['new approval'])
  client.clear()
})

test('delayed old Trip and old authorization failures cannot replace the active identity cache', async () => {
  const client = makeClient()
  const oldResponse = deferred()
  const oldKey = keyFor()
  const newKey = keyFor({ identity: 'account:member-b', membership: 'member-b', trip: 'trip-b' })
  const oldRequest = client.fetchQuery({ queryKey: oldKey, queryFn: () => oldResponse.promise, retry: false })
  const currentRequest = client.fetchQuery({
    queryKey: newKey,
    queryFn: async () => ({ plan_id: 'plan-a', workspace_revision: 2, title: 'Member B workspace' }),
  })
  await currentRequest
  oldResponse.resolve({ plan_id: 'plan-a', workspace_revision: 99, title: 'Member A stale response' })
  await oldRequest
  assert.equal(client.getQueryData(newKey).title, 'Member B workspace')

  const oldAuthFailure = client.fetchQuery({
    queryKey: oldKey,
    queryFn: async () => { const error = new Error('revoked'); error.status = 403; throw error },
    retry: false,
  }).catch(error => error)
  const failure = await oldAuthFailure
  assert.equal(failure.status, 403)
  assert.equal(client.getQueryData(newKey).title, 'Member B workspace')
  assert.equal(client.getQueryData(oldKey).title, 'Member A stale response')
  client.clear()
})

test('plan discovery cadence remains due with no Workspace query and retains stable metadata references', () => {
  assert.equal(currentPlanDiscoveryDue(15000, 0), true)
  assert.equal(currentPlanDiscoveryDue(14999, 0), false)
  const metadata = { plan_id: 'plan-a', tripId: 'trip-a', days: [{ day_index: 1, day_date: '2026-08-15' }], blocked_reason: '', needs_refresh: false }
  const sameMetadata = { ...metadata, days: [...metadata.days] }
  assert.equal(retainCurrentPlanDiscoveryMetadata(metadata, sameMetadata), metadata)
  assert.notEqual(retainCurrentPlanDiscoveryMetadata(metadata, { ...sameMetadata, plan_id: 'plan-b' }), metadata)
})

test('independent lane projection preserves stable IDs, separate position order, duplicate and unknown times, and per-card issues', () => {
  const days = [{
    id: 'day1', label: 'Day 1', dayDate: '2026-08-15', date: 'Sat, Aug 15', title: 'Places',
    items: [
      { id: 'activity-a', activityCardId: 'activity-a', timeCardId: 'time-a', title: 'Gallery', dayDate: '2026-08-15', startHour: 9, durationMin: 60, coords: [1, 2], permissions: { can_edit: true } },
      { id: 'activity-b', activityCardId: 'activity-b', timeCardId: 'time-b', title: 'Market', dayDate: '2026-08-15', startHour: 9, durationMin: null, coords: null, permissions: { can_edit: true } },
    ],
  }]
  const snapshot = {
    time_cards: [
      { id: 'time-a', day_date: '2026-08-15', time_value: 9, position_key: 'a', card_version: 1 },
      { id: 'time-b', day_date: '2026-08-15', time_value: 9, position_key: 'c', card_version: 1 },
      { id: 'time-orphan', day_date: '2026-08-15', time_value: null, position_key: 'b', card_version: 1 },
    ],
    activity_cards: [
      { id: 'activity-a', day_date: '2026-08-15', position_key: 'z', title: 'Gallery', card_version: 2 },
      { id: 'activity-b', day_date: '2026-08-15', position_key: 'a', title: 'Market', card_version: 3 },
      { id: 'activity-orphan', day_date: '2026-08-15', position_key: 'm', title: 'Unpaired activity', card_version: 1, duration_min: null },
    ],
    projection: [
      { activity_card_id: 'activity-a', day_date: '2026-08-15', time_card_id: 'time-a', legacy_item: { id: 'activity-a', title: 'Gallery' } },
      { activity_card_id: 'activity-b', day_date: '2026-08-15', time_card_id: 'time-b', legacy_item: { id: 'activity-b', title: 'Market' } },
    ],
    issues: [
      { code: 'duplicate_time_value', day_date: '2026-08-15', affected_card_ids: ['time-a', 'time-b'] },
      { code: 'time_without_activity', day_date: '2026-08-15', affected_card_ids: ['time-orphan'] },
      { code: 'activity_without_time', day_date: '2026-08-15', affected_card_ids: ['activity-orphan'] },
    ],
  }
  const [day] = independentWorkspaceLanes(days, snapshot)
  assert.deepEqual(day.timeCards.map(card => card.id), ['time-a', 'time-orphan', 'time-b'])
  assert.deepEqual(day.activityCards.map(entry => entry.card.id), ['activity-b', 'activity-orphan', 'activity-a'])
  assert.equal(day.timeCards[0].compatibilityItem.id, 'activity-a')
  assert.equal(day.timeCards[1].compatibilityItem, null)
  assert.equal(day.timeCards[1].time_value, null, 'unknown time stays null and is never coerced to midnight')
  assert.equal(day.activityCards[1].item.permissions.can_edit, false, 'an unprojected activity cannot produce a legacy combined edit')
  assert.equal(day.timeCards[0].issues[0].label, 'Another time card has this same time.')
  assert.equal(day.timeCards[1].issues[0].label, 'Time card has no paired activity.')
  assert.equal(day.activityCards[1].issues[0].label, 'Activity has no paired time card.')
})

test('fractional index lanes use native Base62 ordering for mixed-case keys', () => {
  const laneCard = (id, position_key) => ({ id, day_date: '2026-08-15', time_value: 9, position_key })
  const snapshot = {
    time_cards: ['a0a', 'a0Z', 'a0', 'a1'].map((key, index) => laneCard(`time-${index}`, key)),
    activity_cards: ['a0a', 'a0Z', 'a0', 'a1'].map((key, index) => ({ ...laneCard(`activity-${index}`, key), title: key })),
    projection: [],
    issues: [],
  }
  const [day] = independentWorkspaceLanes([], snapshot)
  assert.deepEqual(day.timeCards.map(card => card.position_key), ['a0', 'a0Z', 'a0a', 'a1'])
  assert.deepEqual(day.activityCards.map(({ card }) => card.position_key), ['a0', 'a0Z', 'a0a', 'a1'])
})

test('late authorization failure from a previous session cannot invalidate the current session', async () => {
  const { createSessionRuntime, SESSION_RUNTIME_CODES, sessionRequestIdentityIsCurrent } = await import('../../shared/session-runtime/index.js')
  const runtime = createSessionRuntime({ storage: null })
  const client = makeClient()
  const oldSession = runtime.adoptAccountAuth({ token: 'account-a', activeTripId: 'trip-a', membershipId: 'member-a' })
  const oldRequest = { facts: oldSession.facts, epoch: runtime.getRequestEpoch() }
  const response = deferred()
  const request = response.promise

  const currentSession = runtime.adoptAccountAuth({ token: 'account-b', activeTripId: 'trip-b', membershipId: 'member-b' })
  const currentRequestIdentity = runtime.requestIdentityFor('trip', currentSession.facts)
  assert.equal(currentRequestIdentity.ok, true)
  const currentKey = workspaceSnapshotKey({ sessionIdentity: 'account:member-b', membershipId: 'member-b', tripId: 'trip-b', planId: 'plan-b' })
  client.setQueryData(currentKey, { plan_id: 'plan-b', workspace_revision: 4, title: 'B workspace' })
  const activeSelection = { cardId: 'activity-b', lane: 'activity' }

  const failure = { status: 403 }
  response.resolve(failure)
  const returned = await request
  assert.equal(returned.status, 403)
  const oldIdentityStillCurrent = sessionRequestIdentityIsCurrent({
    scope: 'trip',
    requestFacts: oldRequest.facts,
    currentFacts: currentSession.facts,
    requestEpoch: oldRequest.epoch,
    currentEpoch: runtime.getRequestEpoch(),
  })
  assert.equal(oldIdentityStillCurrent, false)
  if (oldIdentityStillCurrent) runtime.invalidateTechnicalSession(oldRequest.facts, SESSION_RUNTIME_CODES.invalidation.MEMBERSHIP_CREDENTIALS_INVALID)
  assert.equal(runtime.requestIdentityFor('trip', currentSession.facts).ok, true)
  assert.equal(client.getQueryData(currentKey).title, 'B workspace')
  assert.equal(activeSelection.cardId, 'activity-b')

  const liveEpoch = runtime.getRequestEpoch()
  assert.equal(sessionRequestIdentityIsCurrent({
    scope: 'trip', requestFacts: currentSession.facts, currentFacts: currentSession.facts,
    requestEpoch: liveEpoch, currentEpoch: runtime.getRequestEpoch(),
  }), true, 'a current identity must still process a real authorization revocation')
  const invalidated = runtime.invalidateTechnicalSession(currentSession.facts, SESSION_RUNTIME_CODES.invalidation.MEMBERSHIP_CREDENTIALS_INVALID)
  assert.equal(invalidated.facts.kind, 'account')
  assert.equal(runtime.requestIdentityFor('trip', invalidated.facts).ok, false)
  client.clear()
})

test('offline new writes are rejected before mutation; the write policy cannot pause and auto-resume them', async () => {
  const client = makeClient()
  let executions = 0
  focusManager.setFocused(true)
  onlineManager.setOnline(false)
  try {
    assert.throws(() => assertWorkspaceWriteOnline(), { code: 'workspace-write-offline' })
    const mutation = client.getMutationCache().build(client, {
      mutationKey: ['workspace-write'],
      mutationFn: async () => { executions += 1; return 'sent' },
      ...workspaceWriteMutationPolicy,
    })
    const result = await mutation.execute()
    assert.equal(result, 'sent')
    assert.equal(mutation.state.isPaused, false, 'a race after the online check must fail/settle, not queue for reconnect')
    assert.equal(executions, 1)

    const queuedByOnlineMode = client.getMutationCache().build(client, {
      mutationKey: ['control-online-mode'],
      mutationFn: async () => { executions += 1 },
      retry: false,
      networkMode: 'online',
    })
    const queued = queuedByOnlineMode.execute()
    await new Promise(resolve => setImmediate(resolve))
    assert.equal(queuedByOnlineMode.state.isPaused, true, 'TanStack online mode pauses and would resume this mutation later')
    assert.equal(executions, 1)
    onlineManager.setOnline(true)
    await client.getMutationCache().resumePausedMutations()
    await queued
    assert.equal(executions, 2)
  } finally {
    onlineManager.setOnline(true)
    focusManager.setFocused(true)
    client.clear()
  }
})
