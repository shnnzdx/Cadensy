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

test('PA-05H.3.2 final named-place codes are actionable, deduplicated and privacy safe', () => {
  const required = 'REQUIRED_PLACE_UNRESOLVED'
  const unscheduled = 'REQUIRED_PLACE_NOT_SCHEDULED'
  const optional = 'OPTIONAL_PLACE_UNRESOLVED'
  const privateName = 'Private member venue canary'
  const unresolved = generationDisclosureText([required, privateName, required, 'constructor'])
  assert.match(unresolved, /review their own requested place names and lookup permissions/)
  assert.equal(unresolved, generationDisclosureText([required]))
  assert.doesNotMatch(unresolved, /Private member venue canary|REQUIRED_PLACE_UNRESOLVED/)
  assert.match(generationDisclosureText([unscheduled]), /could not be included/)
  assert.match(generationDisclosureText([optional]), /optional requested place.*may have been omitted/)
  assert.doesNotMatch(generationDisclosureText([optional]), /block|published|success/)
  assert.equal(generationOutcomeText({ state: 'blocked', disclosures: [required], safe_reason_code: 'PLANNING_BLOCKED' }), unresolved)
  assert.equal(generationOutcomeText({ state: 'blocked', disclosures: [], safe_reason_code: required }), unresolved)
  assert.match(generationOutcomeText({ state: 'blocked', safe_reason_code: 'REQUIRED_PLACE_UNVERIFIED' }), /cannot be verified in this planning mode/)
  assert.match(generationOutcomeText({ state: 'blocked', disclosures: [optional], safe_reason_code: 'PLANNING_BLOCKED' }), /Planning could not produce a verified itinerary.*optional requested place/)
  assert.match(generationOutcomeText({ state: 'blocked', safe_reason_code: optional }), /Planning could not produce a verified itinerary.*optional requested place/)
  assert.match(generationOutcomeText({ state: 'blocked', disclosures: [], safe_reason_code: 'PLANNING_BLOCKED' }), /Review the trip requirements/)
})
