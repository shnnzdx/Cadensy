import test from 'node:test'
import assert from 'node:assert/strict'
import {
  beginTimeDraft,
  cancelTimeDraft,
  commitTimeDraft,
  setTimeDraftComposition,
  updateTimeDraft,
} from '../src/final/plan-feature/timeDraftContract.js'

test('typing updates local value while commit keeps the version captured at edit start', () => {
  const started = beginTimeDraft({ id: 'time-1', card_version: 7, time_value: 9 })
  const typed = updateTimeDraft(started, '10:30')
  const committed = commitTimeDraft(typed)
  assert.equal(started.value, '09:00')
  assert.equal(typed.value, '10:30')
  assert.deepEqual(committed.operation, {
    action: 'update_time_card',
    card_id: 'time-1',
    expected_version: 7,
    patch: { time_value: 10.5 },
  })
})

test('unknown time remains blank and a deliberate midnight edit is not treated as zero unchanged', () => {
  const started = beginTimeDraft({ id: 'time-2', card_version: 1, time_value: null })
  assert.equal(started.value, '')
  const committed = commitTimeDraft(updateTimeDraft(started, '00:00'))
  assert.equal(committed.kind, 'submit')
  assert.equal(committed.operation.patch.time_value, 0)
})

test('Enter and the following Blur share one submitted draft; unchanged values do not write', () => {
  const started = beginTimeDraft({ id: 'time-3', card_version: 2, time_value: 9.25 })
  assert.equal(commitTimeDraft(started).kind, 'unchanged')
  const submitted = commitTimeDraft(updateTimeDraft(started, '09:45'))
  assert.equal(submitted.kind, 'submit')
  assert.equal(commitTimeDraft(submitted.draft).kind, 'already_submitted')
})

test('incomplete values are retained with an actionable error and never submit', () => {
  const started = beginTimeDraft({ id: 'time-4', card_version: 1, time_value: 9 })
  const result = commitTimeDraft(updateTimeDraft(started, '2:'))
  assert.equal(result.kind, 'invalid')
  assert.equal(result.draft.value, '2:')
  assert.match(result.draft.error, /valid time/)
  assert.equal(result.draft.submitted, false)
})

test('IME composition postpones commit and Escape cancels only the local draft', () => {
  const started = beginTimeDraft({ id: 'time-5', card_version: 1, time_value: 9 })
  const composing = setTimeDraftComposition(updateTimeDraft(started, '10:15'), true)
  assert.equal(commitTimeDraft(composing).kind, 'composing')
  assert.deepEqual(cancelTimeDraft(composing), { kind: 'cancel', cardId: 'time-5' })
  const submitted = commitTimeDraft(setTimeDraftComposition(composing, false))
  assert.equal(cancelTimeDraft(submitted.draft).kind, 'not_cancellable')
})
