import test from 'node:test'
import assert from 'node:assert/strict'
import { cardMoveIsNoop, createCardMoveOperation, dragLaneSignature, logicalDropTarget, normalizeCardDropTarget, previewCardMove } from '../src/final/plan-feature/cardDragContract.js'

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


test('frozen hit boundaries retain the previous anchor through small pointer movements', () => {
  const days = [{ dayDate: 'd1', regions: [{ top: 20, bottom: 400, left: 0, right: 100 }],
    cards: [{ id: 't1', top: 30, bottom: 70 }, { id: 't2', top: 120, bottom: 180 },
      { id: 't3', top: 220, bottom: 280 }] },
    { dayDate: 'd2', regions: [{ top: 420, bottom: 470, left: 0, right: 100 }], cards: [] }]
  const hit = (y, previous) => logicalDropTarget({ days, source, x: 50, y, previous })
  const initial = hit(140)
  assert.equal(initial.target.cardId, 't2')
  for (const y of [151, 154, 148, 155]) assert.equal(hit(y, initial).target.cardId, 't2')
  const crossed = hit(159, initial)
  assert.equal(crossed.target.cardId, 't3')
  for (const y of [149, 153, 157]) assert.equal(hit(y, crossed).target.cardId, 't3')
  assert.equal(hit(140, crossed).target.cardId, 't2')
  assert.deepEqual(hit(440, crossed).target, { cardType: 'time', dayDate: 'd2', cardId: null })
  assert.equal(hit(500, crossed), null)
  assert.equal(logicalDropTarget({ days, source, x: 150, y: 140 }), null, 'opposite lane is invalid')
  assert.equal(hit(10, crossed), null, 'header is invalid')
  assert.equal(logicalDropTarget({ days: [], source, x: 50, y: 440 }), null, 'collapsed days have no region')

})

test('drag signatures ignore array order and unrelated card types but detect version and rank changes', () => {
  const current = snapshot()
  const signature = dragLaneSignature(current, 'time')
  current.time_cards.reverse()
  current.activity_cards[0].card_version++
  assert.equal(dragLaneSignature(current, 'time'), signature)
  current.time_cards[0].card_version++
  assert.notEqual(dragLaneSignature(current, 'time'), signature)
})

test('cross-day preview maps moved layout slots back to frozen anchors', () => {
  const days = [{ dayDate: 'd2', regions: [{ left: 0, right: 100, top: 300, bottom: 650 }],
    cards: [{ id: 't2', top: 320, bottom: 360 }, { id: 't3', top: 400, bottom: 440 }],
    layoutCards: [{ id: 't2', top: 380, bottom: 420 }, { id: 't3', top: 460, bottom: 500 }],
    placeholder: { left: 0, right: 100, top: 310, bottom: 370 } }]
  const previous = { dayDate: 'd2', index: 0, target: { cardType: 'time', dayDate: 'd2', cardId: 't2', edge: 'top' } }
  assert.equal(logicalDropTarget({ days, source, x: 50, y: 340, previous }), previous)
  assert.equal(logicalDropTarget({ days, source, x: 50, y: 470 }).target.cardId, 't3')
  assert.equal(logicalDropTarget({ days, source, x: 50, y: 510 }).target.edge, 'bottom')
})

test('activity and time previews and operations leave the opposite lane intact', () => {
  for (const duration of [null, 90]) {
    const current = snapshot()
    current.activity_cards[0].duration_min = duration
    const activity = { cardType: 'activity', cardId: 'a1', cardVersion: 1, dayDate: '2026-07-01' }
    const activityTarget = { cardType: 'activity', dayDate: '2026-07-02', cardId: null }
    const activityPreview = previewCardMove(current, activity, activityTarget)
    assert.deepEqual(activityPreview.time_cards, current.time_cards)
    assert.equal(activityPreview.activity_cards.find(card => card.id === 'a1').duration_min, duration)
    assert.deepEqual(createCardMoveOperation(current, activity, activityTarget), {
      action: 'move_activity_card', card_id: 'a1', expected_version: 1, day_date: '2026-07-02', before_card_id: null,
    })
    const timeTarget = { cardType: 'time', dayDate: '2026-07-02', cardId: null }
    assert.deepEqual(previewCardMove(current, source, timeTarget).activity_cards, current.activity_cards)
    assert.equal(createCardMoveOperation(current, source, timeTarget).action, 'move_time_card')
  }
})
