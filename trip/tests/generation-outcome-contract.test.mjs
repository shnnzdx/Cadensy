import test from 'node:test'
import assert from 'node:assert/strict'
import { generateItineraryErrorText, generationDisclosureText } from '../src/final/tripContextClientError.js'

test('generation distinguishes stale inputs from existing workspace history', () => {
  const error = code => ({ status: 409, body: { detail: { code } } })
  assert.match(generateItineraryErrorText(error('STALE_CANDIDATE')), /requirements changed/)
  assert.match(generateItineraryErrorText(error('WORKSPACE_EXISTS')), /workspace history/)
  assert.match(generateItineraryErrorText({ status: 422, body: { detail: { code: 'CANDIDATE_REJECTED' } } }), /verified/)
})

test('generation displays only fixed authorized disclosures', () => {
  assert.match(generationDisclosureText(['PREFERENCES_INCOMPLETE']), /not submitted/)
  assert.match(generationDisclosureText(['REQUIRED_BUDGET_UNVERIFIED']), /could not be verified/)
  assert.match(generationDisclosureText(['REQUIRED_BUDGET_EXCEEDED']), /could not be met/)
  assert.match(generationDisclosureText(['REQUIRED_GOAL_INCOMPLETE']), /required planning task/)
  assert.equal(generationDisclosureText(['private free text', 'toString']), '')
})
