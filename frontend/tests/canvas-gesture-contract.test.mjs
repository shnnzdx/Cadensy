import assert from 'node:assert/strict'
import test from 'node:test'
import {
  freezeGestureContext,
  pointerEndAction,
  pointerGesturePolicy,
  resetWorkspaceEditingState,
  resolveGestureFinish,
  resolveTargetDay,
  workspaceIdentityChanged,
} from '../../trip/src/final/plan-feature/canvasGestureContract.js'
import { describeDrop } from '../../trip/src/final/plan-feature/directEditContract.js'

const item = (id, startHour, dayDate, extra = {}) => ({
  id,
  title: id,
  startHour,
  dayDate,
  dayId: extra.dayId || 'day1',
  settledness: 'loose',
  ...extra,
})

test('only a drag handle initiates drag; card text and form controls retain their native intent', () => {
  assert.equal(pointerGesturePolicy({ isHandle: true, isInteractive: true, pointerType: 'mouse' }), 'drag')
  assert.equal(pointerGesturePolicy({ isHandle: false, isInteractive: false, pointerType: 'mouse' }), 'select')
  assert.equal(pointerGesturePolicy({ isHandle: false, isInteractive: true, pointerType: 'mouse' }), 'ignore')
  assert.equal(pointerGesturePolicy({ isHandle: false, isInteractive: false, pointerType: 'touch' }), 'ignore')
})

test('pointercancel, lostpointercapture, Escape, and unmount never submit', () => {
  const frozen = freezeGestureContext({
    tripId: 'trip-1',
    planId: 'plan-1',
    planRevision: 3,
    selection: { times: ['a'], activities: [] },
    itemsById: { a: item('a', 10, '2026-08-15') },
    days: [{ id: 'day1', label: 'Day 1', dayDate: '2026-08-15' }],
  })
  const gesture = {
    moved: true,
    frozen,
  }
  const drop = describeDrop({
    mode: 'time',
    sources: [frozen.itemsById.a],
    primary: frozen.itemsById.a,
    deltaHours: 0.5,
  })
  for (const eventType of ['pointercancel', 'lostpointercapture', 'escape', 'unmount']) {
    assert.equal(pointerEndAction(eventType), 'cancel')
    const finish = resolveGestureFinish({
      action: pointerEndAction(eventType),
      gesture,
      drop,
      liveIdentity: frozen.identity,
    })
    assert.equal(finish.submit, false)
    assert.equal(finish.kind, 'cancel')
  }
})

test('pointerup after a real drag submits the frozen operations', () => {
  const frozen = freezeGestureContext({
    tripId: 'trip-1',
    planId: 'plan-1',
    planRevision: 3,
    selection: { times: ['a'], activities: [] },
    itemsById: { a: item('a', 10, '2026-08-15') },
    days: [{ id: 'day1', label: 'Day 1', dayDate: '2026-08-15' }],
  })
  const drop = describeDrop({
    mode: 'time',
    sources: [frozen.itemsById.a],
    primary: frozen.itemsById.a,
    deltaHours: 0.5,
  })
  const finish = resolveGestureFinish({
    action: pointerEndAction('pointerup'),
    gesture: { moved: true, frozen },
    drop,
    liveIdentity: frozen.identity,
  })
  assert.equal(finish.submit, true)
  assert.equal(finish.attempt.expectedRevision, 3)
  assert.deepEqual(finish.operations, drop.operations)
})

test('polling during a drag does not silently rewrite the frozen revision', () => {
  const original = item('a', 10, '2026-08-15', { title: 'Riverwalk' })
  const frozen = freezeGestureContext({
    tripId: 'trip-1',
    planId: 'plan-1',
    planRevision: 3,
    selection: { times: ['a'], activities: ['a'] },
    itemsById: { a: original },
    days: [
      { id: 'day1', label: 'Day 1', dayDate: '2026-08-15' },
      { id: 'day2', label: 'Day 2', dayDate: '2026-08-16' },
    ],
  })
  const polled = item('a', 12, '2026-08-16', { title: 'Riverwalk moved by poll' })
  const liveDrop = describeDrop({
    mode: 'combined',
    sources: [polled],
    primary: polled,
    targetDay: { id: 'day2', label: 'Day 2', dayDate: '2026-08-16' },
    deltaHours: 0,
  })
  const frozenDrop = describeDrop({
    mode: 'combined',
    sources: [frozen.itemsById.a],
    primary: frozen.itemsById.a,
    targetDay: resolveTargetDay('day2', frozen, {}),
    deltaHours: 0,
  })
  assert.equal(frozenDrop.type, 'cross-day')
  assert.equal(frozenDrop.operations[0].patch.day_date, '2026-08-16')
  assert.equal(Object.prototype.hasOwnProperty.call(frozenDrop.operations[0].patch, 'start_hour'), false)
  const finish = resolveGestureFinish({
    action: 'commit',
    gesture: { moved: true, frozen },
    drop: frozenDrop,
    liveIdentity: { tripId: 'trip-1', planId: 'plan-1', planRevision: 4 },
  })
  assert.equal(finish.submit, false)
  assert.equal(finish.kind, 'stale')
  assert.equal(finish.frozenRevision, 3)
  assert.deepEqual(finish.operations, frozenDrop.operations)
  assert.notDeepEqual(frozenDrop.operations, liveDrop.operations)
})

test('a trip switch discards the old gesture instead of writing into the new workspace', () => {
  const frozen = freezeGestureContext({
    tripId: 'trip-1',
    planId: 'plan-1',
    planRevision: 3,
    selection: { times: ['a'], activities: [] },
    itemsById: { a: item('a', 10, '2026-08-15') },
    days: [{ id: 'day1', label: 'Day 1', dayDate: '2026-08-15' }],
  })
  const drop = describeDrop({
    mode: 'time',
    sources: [frozen.itemsById.a],
    primary: frozen.itemsById.a,
    deltaHours: 0.5,
  })
  const finish = resolveGestureFinish({
    action: 'commit',
    gesture: { moved: true, frozen },
    drop,
    liveIdentity: { tripId: 'trip-2', planId: 'plan-9', planRevision: 1 },
  })
  assert.equal(finish.submit, false)
  assert.equal(finish.kind, 'abandoned')
})

test('trip switch and same-trip plan replacement clear editing state', () => {
  assert.equal(workspaceIdentityChanged(
    { tripId: 'trip-1', planId: 'plan-1' },
    { tripId: 'trip-2', planId: 'plan-1' },
  ), true)
  assert.equal(workspaceIdentityChanged(
    { tripId: 'trip-1', planId: 'plan-1' },
    { tripId: 'trip-1', planId: 'plan-2' },
  ), true)
  assert.equal(workspaceIdentityChanged(
    { tripId: 'trip-1', planId: 'plan-1', membershipId: 'member-a' },
    { tripId: 'trip-1', planId: 'plan-1', membershipId: 'member-b' },
  ), true)
  assert.equal(workspaceIdentityChanged(
    { tripId: 'trip-1', planId: 'plan-1' },
    { tripId: 'trip-1', planId: 'plan-1' },
  ), false)
  const cleared = resetWorkspaceEditingState()
  assert.deepEqual(cleared.selection, { times: [], activities: [] })
  assert.equal(cleared.feedback, null)
  assert.equal(cleared.conflict, null)
  assert.equal(cleared.replaceItemId, null)
  assert.equal(cleared.confirmRemoveId, null)
  assert.equal(cleared.addStopContext, null)
  assert.equal(cleared.attempt, null)
})

test('day identity comes from the day, not from the first item', () => {
  const frozen = freezeGestureContext({
    tripId: 'trip-1',
    planId: 'plan-1',
    planRevision: 1,
    selection: {},
    itemsById: {},
    days: [{ id: 'day2', label: 'Day 2', dayDate: '2026-08-16' }],
  })
  const target = resolveTargetDay('day2', frozen, {
    day2: { id: 'day2', label: 'Day 2', items: [] },
  })
  assert.equal(target.dayDate, '2026-08-16')
})
