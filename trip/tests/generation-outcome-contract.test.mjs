import test from 'node:test'
import assert from 'node:assert/strict'
import { generateItineraryErrorText } from '../src/final/tripContextClientError.js'

test('generation distinguishes stale inputs from existing workspace history', () => {
  const error = code => ({ status: 409, body: { detail: { code } } })
  assert.match(generateItineraryErrorText(error('STALE_CANDIDATE')), /requirements changed/)
  assert.match(generateItineraryErrorText(error('WORKSPACE_EXISTS')), /workspace history/)
  assert.match(generateItineraryErrorText({ status: 422, body: { detail: { code: 'CANDIDATE_REJECTED' } } }), /verified/)
})
