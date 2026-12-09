import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'
import {
  buildTimeOperation,
  classifyAcknowledgement,
  createIdempotencyKey,
  describeDrop,
  hourFromDragDelta,
  interpretDirectEditError,
  isIdempotencyKey,
  shouldApplyPlanSnapshot,
  swapOperations,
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
  assert.match(source, /shouldApplyPlanSnapshot/)
  assert.match(source, /classifyAcknowledgement/)
})
