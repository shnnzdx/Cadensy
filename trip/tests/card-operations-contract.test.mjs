import test from 'node:test'
import assert from 'node:assert/strict'
import {
  cardOperationOverlay,
  classifyCardOperationError,
  createActivityCardOperation,
  createCardOperationAttempt,
  createTimeCardOperation,
  deleteActivityCardOperation,
  deleteTimeCardOperation,
  moveActivityCardOperation,
  moveTimeCardOperation,
  replaceActivityCardOperation,
  sendCardOperationAttempt,
  updateTimeCardOperation,
} from '../src/final/plan-feature/cardOperationContract.js'
import { previewCardMove } from '../src/final/plan-feature/cardDragContract.js'

test('TimeCard commands use independent card identity and card version', () => {
  const card = { id: 'time-card-17', card_version: 4, time_value: 9.5 }
  assert.deepEqual(updateTimeCardOperation(card, 10.25), {
    action: 'update_time_card',
    card_id: 'time-card-17',
    expected_version: 4,
    patch: { time_value: 10.25 },
  })
  assert.equal(updateTimeCardOperation(card, 9.5), null)
  assert.deepEqual(moveTimeCardOperation(card, { dayDate: '2026-12-20', beforeCardId: 'time-card-18' }), {
    action: 'move_time_card',
    card_id: 'time-card-17',
    expected_version: 4,
    day_date: '2026-12-20',
    before_card_id: 'time-card-18',
  })
  assert.deepEqual(deleteTimeCardOperation(card), {
    action: 'delete_time_card',
    card_id: 'time-card-17',
    expected_version: 4,
  })
})

test('ActivityCard commands carry semantic content and lane-local anchors', () => {
  const card = { id: 'activity-card-3', card_version: 2 }
  assert.deepEqual(createActivityCardOperation({
    dayDate: '2026-12-20', title: '  Gallery  ', place: ' Gallery ', beforeCardId: null,
  }), {
    action: 'create_activity_card',
    day_date: '2026-12-20',
    title: 'Gallery',
    place: 'Gallery',
    before_card_id: null,
  })
  assert.deepEqual(moveActivityCardOperation(card, { dayDate: '2026-12-21', beforeCardId: 'activity-card-4' }), {
    action: 'move_activity_card',
    card_id: 'activity-card-3',
    expected_version: 2,
    day_date: '2026-12-21',
    before_card_id: 'activity-card-4',
  })
  assert.deepEqual(replaceActivityCardOperation(card, { title: 'New title', place: 'New place' }), {
    action: 'replace_activity_card',
    card_id: 'activity-card-3',
    expected_version: 2,
    patch: { title: 'New title', place: 'New place' },
  })
  assert.deepEqual(deleteActivityCardOperation(card), {
    action: 'delete_activity_card',
    card_id: 'activity-card-3',
    expected_version: 2,
  })
})

test('creates never invent an Activity time or bind Activity and Time identities', () => {
  const activity = createActivityCardOperation({ dayDate: '2026-12-20', title: 'Gallery' })
  const time = createTimeCardOperation({ dayDate: '2026-12-20', timeValue: 10, beforeCardId: 'time-card-2' })
  assert.deepEqual(Object.keys(activity).sort(), ['action', 'before_card_id', 'day_date', 'place', 'title'].sort())
  assert.equal(Object.hasOwn(activity, 'start_hour'), false)
  assert.equal(Object.hasOwn(activity, 'time_value'), false)
  assert.equal(Object.hasOwn(activity, 'duration_min'), false)
  assert.equal(time.action, 'create_time_card')
  assert.equal(Object.hasOwn(time, 'card_id'), false)
  assert.equal(Object.hasOwn(time, 'expected_version'), false)
})

test('attempts freeze immutable payload and bind the complete identity scope', () => {
  const source = [{ action: 'update_time_card', card_id: 't1', expected_version: 1, patch: { time_value: 11 } }]
  const attempt = createCardOperationAttempt({
    operations: source,
    idempotencyKey: 'operation-key-1',
    sessionIdentity: 'account:member-1',
    membershipId: 'member-1',
    tripId: 'trip-1',
    planId: 'plan-1',
    dependencies: ['previous-operation'],
  })
  source[0].patch.time_value = 12
  assert.equal(attempt.payload[0].patch.time_value, 11)
  assert.equal(Object.isFrozen(attempt.payload), true)
  assert.equal(Object.isFrozen(attempt.payload[0].patch), true)
  assert.equal(attempt.status, 'queued')
  assert.deepEqual(attempt.dependencies, ['previous-operation'])
  assert.throws(() => { attempt.payload[0].patch.time_value = 12 }, TypeError)
})

test('unknown outcome preserves a same-key recovery; conflicts and domain rejection are distinct', () => {
  assert.deepEqual(classifyCardOperationError(new TypeError('network disconnected')), {
    kind: 'unknown', code: null, retrySameKey: true, message: 'network disconnected',
  })
  assert.deepEqual(classifyCardOperationError({
    status: 409,
    body: { detail: { code: 'stale_card_version', current_version: 8, message: 'stale' } },
  }), {
    kind: 'conflict', code: 'stale_card_version', retrySameKey: false,
    currentVersion: 8, message: 'stale',
  })
  assert.equal(classifyCardOperationError({
    status: 403, body: { detail: { code: 'protected_item', message: 'protected' } },
  }).kind, 'protected')
  assert.equal(classifyCardOperationError({
    status: 422, body: { detail: { code: 'invalid_card_operation' } },
  }).kind, 'invalid')
  assert.equal(classifyCardOperationError({
    status: 409, body: { detail: { code: 'idempotency_conflict' } },
  }).kind, 'idempotency_conflict')
})

test('time edit overlay is derived without mutating Query confirmed data', () => {
  const snapshot = {
    plan_id: 'plan-1',
    workspace_revision: 3,
    time_cards: [{ id: 'time-card-1', time_value: 9, card_version: 1 }],
  }
  const pending = [{
    planId: 'plan-1', status: 'sending',
    payload: [{ action: 'update_time_card', card_id: 'time-card-1', patch: { time_value: 10.5 } }],
  }]
  const rendered = cardOperationOverlay(snapshot, pending)
  assert.equal(snapshot.time_cards[0].time_value, 9)
  assert.equal(rendered.time_cards[0].time_value, 10.5)
  assert.notEqual(rendered, snapshot)
  assert.equal(cardOperationOverlay(snapshot, [{ ...pending[0], status: 'rejected' }]), snapshot)
})

test('pending moves and creates project independent lanes without changing the confirmed snapshot', () => {
  const snapshot = {
    plan_id: 'plan-1', workspace_revision: 3,
    time_cards: [{ id: 'time-1', day_date: '2026-12-20', time_value: 9, position_key: 'a0', card_version: 1 }],
    activity_cards: [
      { id: 'activity-1', day_date: '2026-12-20', position_key: 'a0', card_version: 1, title: 'Old' },
      { id: 'activity-2', day_date: '2026-12-20', position_key: 'a1', card_version: 1, title: 'Next' },
    ],
    projection: [{ activity_card_id: 'activity-1', time_card_id: 'time-1', day_date: '2026-12-20', legacy_item: { id: 'activity-1', day_date: '2026-12-20', start_hour: 9 } }],
    issues: [],
  }
  const rendered = cardOperationOverlay(snapshot, [{
    id: 'attempt-1', planId: 'plan-1', status: 'sending',
    payload: [
      { action: 'move_activity_card', card_id: 'activity-1', day_date: '2026-12-21', before_card_id: null },
      { action: 'create_time_card', day_date: '2026-12-21', time_value: 10, before_card_id: null },
    ],
  }])
  assert.equal(snapshot.activity_cards[0].day_date, '2026-12-20')
  assert.equal(snapshot.time_cards.length, 1)
  assert.equal(rendered.activity_cards.find(card => card.id === 'activity-1').day_date, '2026-12-21')
  assert.equal(rendered.projection[0].legacy_item.day_date, '2026-12-21')
  assert.equal(rendered.time_cards.length, 2)
  assert.equal(rendered.time_cards[1].id, 'pending:attempt-1:time')
})

test('semantic transport posts the immutable payload to Card Operations with the same idempotency key', async () => {
  const calls = []
  const attempt = createCardOperationAttempt({
    operations: [{ action: 'update_time_card', card_id: 'time/1', expected_version: 3, patch: { time_value: 11 } }],
    idempotencyKey: 'retry-key-42',
    sessionIdentity: 'account:member-1',
    membershipId: 'member-1',
    tripId: 'trip-1',
    planId: 'plan/1',
  })
  const ack = await sendCardOperationAttempt({
    attempt,
    requestJson: async (...args) => { calls.push(args); return { workspace_revision: 9 } },
  })
  assert.deepEqual(ack, { workspace_revision: 9 })
  assert.equal(calls[0][0], '/api/plans/plan%2F1/card-operations')
  assert.equal(calls[0][1].method, 'POST')
  assert.equal(calls[0][1].headers['Idempotency-Key'], 'retry-key-42')
  assert.deepEqual(JSON.parse(calls[0][1].body), { operations: attempt.payload })
})

test('card operation builders reject invalid identities, times, dates, and anchors', () => {
  assert.throws(() => updateTimeCardOperation({ id: 'time-1', card_version: 0 }, 10), /positive card version/)
  assert.throws(() => updateTimeCardOperation({ id: 'time-1', card_version: 1 }, 24), /between 00:00/)
  assert.throws(() => moveActivityCardOperation({ id: 'activity-1', card_version: 1 }, { dayDate: '12/20/2026' }), /YYYY-MM-DD/)
  assert.throws(() => createTimeCardOperation({ dayDate: '2026-12-20', timeValue: 10, beforeCardId: '' }), /anchor/)
  assert.throws(() => updateTimeCardOperation({ id: 'pending:attempt:time', card_version: 1, pending: true }, 10), /finish saving/)
  assert.throws(() => createActivityCardOperation({ dayDate: '2026-12-20', title: 'New', beforeCardId: 'pending:attempt:activity' }), /pending card/)
})

test('create reconciliation uses ACK identity and never overlays a duplicate after Query wins the race', () => {
  const operation = createActivityCardOperation({ dayDate: '2026-12-20', title: 'Cafe', place: 'Cafe' })
  const attempt = {
    id: 'create-cafe', planId: 'plan-1', baseRevision: 3, status: 'unknown', payload: [operation],
  }
  const snapshotFirst = {
    plan_id: 'plan-1', workspace_revision: 4,
    activity_cards: [{ id: 'real-card-9', day_date: operation.day_date, position_key: 'a0V', card_version: 1, title: 'Cafe', place: 'Cafe' }],
    projection: [],
  }
  const beforeAck = cardOperationOverlay(snapshotFirst, [attempt])
  assert.deepEqual(beforeAck.activity_cards.map(card => card.id), ['real-card-9'], 'a newer Query snapshot must not retain an unidentified temp create')
  assert.deepEqual(beforeAck.pendingCardCreations, [{ operationId: 'create-cafe', action: 'create_activity_card' }], 'the create stays visibly awaiting confirmation')

  const ackFirst = {
    ...attempt,
    status: 'acknowledged',
    acknowledgement: { workspace_revision: 4, results: [{ action: 'create_activity_card', card_id: 'real-card-9', card_version: 1 }] },
  }
  const beforeSnapshot = cardOperationOverlay({ ...snapshotFirst, workspace_revision: 3, activity_cards: [] }, [ackFirst])
  assert.equal(beforeSnapshot.activity_cards.length, 1)
  assert.equal(beforeSnapshot.activity_cards[0].id, 'real-card-9', 'ACK identity replaces the temporary identity without guessing from content')
  assert.equal(beforeSnapshot.activity_cards[0].pending, true, 'an ACKed card remains non-editable until authority loads its rank')
  const afterSnapshot = cardOperationOverlay(snapshotFirst, [ackFirst])
  assert.deepEqual(afterSnapshot.activity_cards.map(card => card.id), ['real-card-9'])
})

test('temporary ordering preserves server rank keys and sorts by a lane-local preview rank', () => {
  const snapshot = {
    plan_id: 'plan-1', workspace_revision: 8,
    time_cards: [
      { id: 't-low', day_date: '2026-12-20', position_key: 'a0', card_version: 1 },
      { id: 't-mixed', day_date: '2026-12-20', position_key: 'a0Z', card_version: 1 },
      { id: 't-upper', day_date: '2026-12-20', position_key: 'a0a', card_version: 1 },
    ],
    activity_cards: [], projection: [],
  }
  const preview = previewCardMove(snapshot, { cardType: 'time', cardId: 't-upper', cardVersion: 1, dayDate: '2026-12-20' }, {
    cardType: 'time', cardId: 't-low', dayDate: '2026-12-20', edge: 'top',
  })
  assert.deepEqual(preview.time_cards.map(card => card.position_key), ['a0', 'a0Z', 'a0a'], 'preview must not fabricate authoritative rank keys')
  assert.deepEqual(preview.time_cards.sort((a, b) => a.preview_position - b.preview_position).map(card => card.id), ['t-upper', 't-low', 't-mixed'])
})

test('an acknowledged overlay stops applying once an equal or newer authoritative snapshot arrives', () => {
  const snapshot = {
    plan_id: 'plan-1', workspace_revision: 12,
    time_cards: [{ id: 'time-1', day_date: '2026-12-20', time_value: 11.5, position_key: 'a0', card_version: 3 }],
  }
  const attempt = {
    id: 'old-time-edit', planId: 'plan-1', status: 'acknowledged', acknowledgedRevision: 11,
    payload: [{ action: 'update_time_card', card_id: 'time-1', patch: { time_value: 10 } }],
  }
  assert.equal(cardOperationOverlay(snapshot, [attempt]), snapshot, 'a member update after the ACK remains authoritative')
})
