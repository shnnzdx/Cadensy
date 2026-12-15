import test from 'node:test'
import assert from 'node:assert/strict'
import { cardMoveIsNoop, createCardMoveOperation, normalizeCardDropTarget, previewCardMove } from '../src/final/plan-feature/cardDragContract.js'

const snapshot = () => ({
  plan_id: 'plan-1',
  time_cards: [
    { id: 't1', day_date: '2026-07-01', time_value: 9, position_key: 'a0', card_version: 1 },
    { id: 't2', day_date: '2026-07-01', time_value: 10, position_key: 'a0Z', card_version: 2 },
    { id: 't3', day_date: '2026-07-01', time_value: 11, position_key: 'a0a', card_version: 1 },
  ],
  activity_cards: [
    { id: 'a1', day_date: '2026-07-01', position_key: 'a0', card_version: 1 },
    { id: 'a2', day_date: '2026-07-02', position_key: 'a0', card_version: 1 },
  ],
  projection: [], issues: [],
})

const source = { cardType: 'time', cardId: 't1', cardVersion: 1, dayDate: '2026-07-01' }

test('normalizes a bottom edge once against the lane with the source removed', () => {
  const current = snapshot()
  const target = normalizeCardDropTarget({ cardType: 'time', cardId: 't2', dayDate: '2026-07-01', edge: 'bottom' }, current, source)
  assert.equal(target.beforeCardId, 't3')
  const operation = createCardMoveOperation(current, source, { cardType: 'time', cardId: 't2', dayDate: '2026-07-01', edge: 'bottom' })
  assert.equal(operation.before_card_id, 't3')
})

test('rejects drops outside lanes and cross-lane card types', () => {
  const current = snapshot()
  assert.equal(normalizeCardDropTarget(null, current, source), null)
  assert.equal(normalizeCardDropTarget({ cardType: 'activity', cardId: 'a1', dayDate: '2026-07-01', edge: 'top' }, current, source), null)
})

test('does not submit a no-op and preserves the stable card version in semantic moves', () => {
  const current = snapshot()
  const noOpTarget = { cardType: 'time', cardId: 't2', dayDate: '2026-07-01', edge: 'top' }
  assert.equal(cardMoveIsNoop(current, source, normalizeCardDropTarget(noOpTarget, current, source)), true)
  assert.equal(createCardMoveOperation(current, source, noOpTarget), null)
  const crossDay = { cardType: 'time', cardId: null, dayDate: '2026-07-02' }
  assert.deepEqual(createCardMoveOperation(current, source, crossDay), {
    action: 'move_time_card', card_id: 't1', expected_version: 1, day_date: '2026-07-02', before_card_id: null,
  })
})

test('preview reorders only a derived snapshot and supports empty lanes', () => {
  const current = snapshot()
  const target = { cardType: 'activity', cardId: null, dayDate: '2026-07-03' }
  const preview = previewCardMove(current, { cardType: 'activity', cardId: 'a1', cardVersion: 1, dayDate: '2026-07-01' }, target)
  assert.notEqual(preview, current)
  assert.equal(current.activity_cards[0].day_date, '2026-07-01')
  assert.equal(preview.activity_cards.find(card => card.id === 'a1').day_date, '2026-07-03')
  assert.equal(previewCardMove(current, source, null), current)
})
