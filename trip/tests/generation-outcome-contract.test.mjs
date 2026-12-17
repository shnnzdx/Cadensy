import test from 'node:test'
import assert from 'node:assert/strict'
import { generateItineraryErrorText, generationDisclosureText, generationOutcomeText, generationRequestErrorText } from '../src/final/tripContextClientError.js'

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

test('async outcomes use safe product explanations', () => {
  assert.match(generationOutcomeText({ state: 'blocked', disclosures: ['REQUIRED_BUDGET_UNVERIFIED'] }), /could not be verified/)
  assert.match(generationOutcomeText({ state: 'failed', safe_reason_code: 'STALE_INPUT' }), /requirements changed/)
  assert.match(generationOutcomeText({ state: 'interrupted', safe_reason_code: 'LEASE_EXPIRED' }), /worker stopped/)
  assert.match(generationRequestErrorText({ body: { detail: { code: 'QUEUE_FULL' } } }), /queue is full/)
  assert.match(generationRequestErrorText({ body: { detail: { code: 'RETRY_LIMIT_REACHED' } } }), /three attempts/)
  assert.doesNotMatch(generationOutcomeText({ state: 'blocked', safe_reason_code: 'private value' }), /private value/)
})
