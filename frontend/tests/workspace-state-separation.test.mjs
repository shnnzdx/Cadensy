import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'
import {
  fetchWorkspaceSnapshot,
  formatDayCardCounts,
  independentWorkspaceLanes,
  keepNewestWorkspaceRevision,
  normalizeWorkspacePlan,
  resolveLegacyTimeEditCompatibility,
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

test('an older byte-equivalent workspace read retains its reference while equal-revision collaboration data can advance', () => {
  const retained = { workspace_revision: 4, approvals: [{ member: 'a', approved: true }] }
  assert.equal(keepNewestWorkspaceRevision(retained, { workspace_revision: 4, approvals: [{ member: 'a', approved: true }] }), retained)
  const collaborationUpdate = { workspace_revision: 4, approvals: [{ member: 'a', approved: false }] }
  assert.equal(keepNewestWorkspaceRevision(retained, collaborationUpdate), collaborationUpdate)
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

test('legacy Time edit compatibility is available only for the current projection pair', () => {
  const activity = { id: 'activity-a', timeCardId: 'time-a' }
  const byId = new Map([[activity.id, activity]])
  assert.equal(resolveLegacyTimeEditCompatibility({
    projection: [{ activity_card_id: 'activity-a', time_card_id: 'time-a', legacy_item: { id: 'activity-a' } }],
  }, 'time-a', byId), activity)
  assert.equal(resolveLegacyTimeEditCompatibility({
    projection: [{ activity_card_id: 'activity-a', time_card_id: 'time-b', legacy_item: { id: 'activity-a' } }],
  }, 'time-a', byId), null)
  assert.equal(resolveLegacyTimeEditCompatibility({ projection: [] }, 'time-orphan', byId), null)
})

test('independent lane view keeps uneven lists, duplicate and unknown times, and issue ownership', () => {
  const days = [{ id: 'day1', label: 'Day 1', dayDate: '2026-08-15', items: [
    { id: 'a', activityCardId: 'a', timeCardId: 'ta', title: 'A', dayDate: '2026-08-15', startHour: 9 },
  ] }]
  const snapshot = {
    time_cards: [
      { id: 'ta', day_date: '2026-08-15', time_value: 9, position_key: 'b' },
      { id: 'orphan-time', day_date: '2026-08-15', time_value: null, position_key: 'a' },
    ],
    activity_cards: [
      { id: 'a', day_date: '2026-08-15', position_key: 'b', title: 'A' },
      { id: 'orphan-activity', day_date: '2026-08-15', position_key: 'a', title: 'Loose activity' },
    ],
    projection: [{ activity_card_id: 'a', day_date: '2026-08-15', time_card_id: 'ta', legacy_item: { id: 'a' } }],
    issues: [
      { code: 'time_without_activity', day_date: '2026-08-15', affected_card_ids: ['orphan-time'] },
      { code: 'activity_without_time', day_date: '2026-08-15', affected_card_ids: ['orphan-activity'] },
      { code: 'duplicate_time_value', day_date: '2026-08-15', affected_card_ids: ['ta'] },
    ],
  }
  const [day] = independentWorkspaceLanes(days, snapshot)
  assert.deepEqual(day.timeCards.map(card => card.id), ['orphan-time', 'ta'])
  assert.deepEqual(day.activityCards.map(({ card }) => card.id), ['orphan-activity', 'a'])
  assert.equal(day.timeCards[0].time_value, null)
  assert.equal(day.timeCards[0].compatibilityItem, null)
  assert.equal(day.activityCards[0].item.permissions.can_edit, false)
  assert.equal(day.timeCards[1].issues[0].label, 'Another time card has this same time.')
  assert.equal(day.activityCards[0].issues[0].label, 'Activity has no paired time card.')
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

test('workspace mutations use the exported non-retrying always mode to avoid paused offline writes', async () => {
  const source = await readFile(new URL('../../trip/src/final/TripAppState.jsx', import.meta.url), 'utf8')
  assert.match(source, /useMutation\(\{\s*mutationKey: \['workspace-write'\],[\s\S]*?\.\.\.workspaceWriteMutationPolicy/s)
  assert.match(source, /workspaceWriteMutation\.mutateAsync\(\{\s*path: `\/api\/plans\/\$\{currentPlanId\}\/direct-edits`/)
})

test('Duration editing/display controls are absent from the card and add-stop surfaces', async () => {
  const [canvas, planFeature, canvasHook] = await Promise.all([
    readFile(new URL('../../trip/src/final/plan-feature/ItineraryCanvas.jsx', import.meta.url), 'utf8'),
    readFile(new URL('../../trip/src/final/plan-feature/PlanFeature.jsx', import.meta.url), 'utf8'),
    readFile(new URL('../../trip/src/final/plan-feature/useItineraryCanvas.js', import.meta.url), 'utf8'),
  ])
  assert.doesNotMatch(canvas, /Duration for \$\{item\.title\}|canvas\.onDurationChange|durationMin\s*\?\s*`\s*·\s*\$\{item\.durationMin\}/)
  assert.match(canvas, /day\.timeCards\.map\(card => <TimeCardLaneItem key=\{card\.id\}/)
  assert.match(canvas, /day\.activityCards\.map\(\(\{ card, item, issues = \[\] \}, index\) => <CanvasRow key=\{card\.id\}/)
  assert.match(canvas, /data-card-id=\{item\.activityCardId \|\| item\.id\}/)
  assert.match(canvas, /data-time-card-id=\{card\.id\}/)
  assert.doesNotMatch(planFeature, /<label[^>]*>Duration|label:\s*'Duration'/)
  assert.doesNotMatch(canvasHook, /onDurationChange|buildDurationOperation/)
})

test('day counts use English singular and plural labels', () => {
  assert.equal(formatDayCardCounts(4, 4), '4 activities · 4 time slots')
  assert.equal(formatDayCardCounts(1, 1), '1 activity · 1 time slot')
  assert.equal(formatDayCardCounts(0, 2), '0 activities · 2 time slots')
})
