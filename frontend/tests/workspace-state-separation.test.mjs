import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'
import {
  fetchWorkspaceSnapshot,
  keepNewestWorkspaceRevision,
  normalizeWorkspacePlan,
  workspaceQueryIdentity,
  workspaceSnapshotKey,
} from '../../trip/src/final/workspaceSnapshot.js'
import { useWorkspaceUiStore } from '../../trip/src/final/workspaceUiStore.js'

test('workspace query keys fence session, membership, trip, and plan without credentials', () => {
  const identity = { hasAccountSession: true, membershipId: 'membership-incarnation-2' }
  const key = workspaceSnapshotKey({
    sessionIdentity: workspaceQueryIdentity(identity),
    membershipId: identity.membershipId,
    tripId: 'trip-1',
    planId: 'plan-1',
  })
  assert.deepEqual(key, ['workspace-snapshot', 'account:membership-incarnation-2', 'membership-incarnation-2', 'trip-1', 'plan-1'])
  assert.equal(JSON.stringify(key).includes('token'), false)
  assert.notDeepEqual(key, workspaceSnapshotKey({ ...identity, tripId: 'trip-2', planId: 'plan-1' }))
})

test('workspace snapshots reject lower revisions but accept same-revision collaboration changes', () => {
  const retained = { workspace_revision: 8, approvals: ['old'] }
  assert.equal(keepNewestWorkspaceRevision(retained, { workspace_revision: 7 }), retained)
  const sameRevision = { workspace_revision: 8, approvals: ['new'] }
  assert.equal(keepNewestWorkspaceRevision(retained, sameRevision), sameRevision)
})

test('workspace normalization preserves independent card identities, lane rank, null time, and old day facade', () => {
  const current = {
    plan_id: 'plan-1',
    days: [{ day_index: 1, day_date: '2026-08-15', items: [] }, { day_index: 2, day_date: '2026-08-16', items: [] }],
  }
  const snapshot = {
    plan_id: 'plan-1',
    workspace_revision: 12,
    time_cards: [{ id: 'time-a', time_value: null, position_key: 'a' }, { id: 'time-unused', time_value: 0, position_key: 'z' }],
    activity_cards: [{ id: 'activity-a', position_key: 'm' }],
    projection: [{
      activity_card_id: 'activity-a',
      day_date: '2026-08-15',
      position: 0,
      time_card_id: 'time-a',
      time_value: null,
      legacy_item: { id: 'activity-a', day_index: 1, day_date: '2026-08-15', start_hour: null, title: 'Museum' },
    }],
    issues: [{ kind: 'time_without_activity', card_id: 'time-unused' }],
  }
  const normalized = normalizeWorkspacePlan(current, snapshot)
  assert.equal(normalized.plan_revision, 12)
  assert.equal(normalized.workspace, snapshot)
  assert.equal(normalized.days[0].items[0].time_card_id, 'time-a')
  assert.equal(normalized.days[0].items[0].activity_position, 0)
  assert.equal(normalized.days[0].items[0].start_hour, null)
  assert.equal(normalized.days[1].items.length, 0)
  assert.equal(snapshot.time_cards[1].id, 'time-unused')
})

test('workspace API client uses the authorized workspace endpoint', async () => {
  let path
  await fetchWorkspaceSnapshot({
    planId: 'plan/one',
    requestJson: async requested => { path = requested; return { plan_id: 'plan/one' } },
  })
  assert.equal(path, '/api/plans/plan%2Fone/workspace')
})

test('Zustand only stores shared workspace selection and active day, and resets on identity change', () => {
  const store = useWorkspaceUiStore.getState()
  store.selectActivity('activity-a')
  store.setActiveDay('day-2')
  useWorkspaceUiStore.getState().setActiveDay(current => current === 'all' ? current : 'day-3')
  assert.equal(useWorkspaceUiStore.getState().selectedActivityId, 'activity-a')
  assert.equal(useWorkspaceUiStore.getState().activeDayId, 'day-3')
  useWorkspaceUiStore.getState().resetWorkspace()
  assert.equal(useWorkspaceUiStore.getState().selectedActivityId, null)
  assert.equal(useWorkspaceUiStore.getState().activeDayId, 'all')
})

test('TanStack mutation lifecycle does not automatically retry writes', async () => {
  const source = await readFile(new URL('../../trip/src/final/TripAppState.jsx', import.meta.url), 'utf8')
  assert.match(source, /useMutation\(\{\s*mutationKey: \['workspace-write'\],[\s\S]*?retry: false/s)
  assert.match(source, /workspaceWriteMutation\.mutateAsync\(\{\s*path: `\/api\/plans\/\$\{currentPlanId\}\/direct-edits`/)
})

test('Duration editing/display controls are absent from the card and add-stop surfaces', async () => {
  const [canvas, planFeature, canvasHook] = await Promise.all([
    readFile(new URL('../../trip/src/final/plan-feature/ItineraryCanvas.jsx', import.meta.url), 'utf8'),
    readFile(new URL('../../trip/src/final/plan-feature/PlanFeature.jsx', import.meta.url), 'utf8'),
    readFile(new URL('../../trip/src/final/plan-feature/useItineraryCanvas.js', import.meta.url), 'utf8'),
  ])
  assert.doesNotMatch(canvas, /Duration for \$\{item\.title\}|canvas\.onDurationChange|durationMin\s*\?\s*`\s*·\s*\$\{item\.durationMin\}/)
  assert.match(canvas, /key=\{item\.id\}[^>]*item=\{item\}/)
  assert.match(canvas, /data-card-id=\{item\.activityCardId \|\| item\.id\}/)
  assert.match(canvas, /data-time-card-id=\{item\.timeCardId \|\| undefined\}/)
  assert.doesNotMatch(planFeature, /<label[^>]*>Duration|label:\s*'Duration'/)
  assert.doesNotMatch(canvasHook, /onDurationChange|buildDurationOperation/)
})
