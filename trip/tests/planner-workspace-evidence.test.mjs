import test from 'node:test'
import assert from 'node:assert/strict'
import {
  workspaceActivityEvidence, workspaceAttentionIssues, currentValidation, validationIssueLabel,
} from '../src/final/plan-feature/plannerWorkspaceEvidence.js'
import { durationEvidence, priceEvidence, hoursEvidence, routeEvidence } from '../src/final/plan-feature/plannerEvidencePresentation.js'

const snapshot = {
  plan_id: 'p', itinerary_revision: 4,
  planning: { planner_outcome: 'incomplete', admission: 'provisional', review_categories: ['required_budget_unverified', 'private'] },
  projection: [{ activity_card_id: 'a', day_date: '2027-01-01', evidence: {
    duration: { minutes: 60, source: 'place_fact' },
    price: { state: 'verified_exact', amount: 0, currency: 'USD' },
    opening_hours: { state: 'verified_open' },
    incoming_route: { state: 'verified', mode: 'walk', duration_minutes: 12 },
  } }],
}

test('maps current API evidence without promoting missing or invalidated facts', () => {
  const evidence = workspaceActivityEvidence(snapshot, 'a')
  assert.equal(durationEvidence(evidence.duration).tone, 'verified')
  assert.equal(priceEvidence(evidence.price).tone, 'verified')
  assert.equal(hoursEvidence(evidence.openingHours).tone, 'verified')
  assert.equal(routeEvidence(evidence.route).text, '12 min walk · verified')
  assert.equal(workspaceActivityEvidence(snapshot, 'missing'), null)
  const changed = structuredClone(snapshot)
  changed.projection[0].evidence = {
    duration: { minutes: 60, source: 'unknown' }, price: { state: 'unverified' },
    opening_hours: { state: 'unverified' }, incoming_route: { state: 'invalidated' },
  }
  const stale = workspaceActivityEvidence(changed, 'a')
  assert.equal(durationEvidence(stale.duration).text, 'Duration unknown')
  assert.equal(priceEvidence(stale.price).text, 'Price unverified')
  assert.equal(routeEvidence(stale.route).text, 'Route outdated after editing')
  assert.ok(workspaceAttentionIssues(changed).some(i => i.category === 'route_stale'))
  assert.ok(!JSON.stringify(workspaceAttentionIssues(changed)).includes('private'))
})

test('approval requires an explicit validation for the current plan and revision', () => {
  const validation = { plan_id: 'p', itinerary_revision: 4, validation_status: 'passed', issues: [], blocking_issues: [] }
  assert.equal(currentValidation(validation, snapshot), validation)
  assert.equal(currentValidation({ ...validation, itinerary_revision: 3 }, snapshot), null)
  assert.equal(currentValidation({ ...validation, plan_id: 'other' }, snapshot), null)
  assert.equal(currentValidation({ issues: [] }, snapshot), null)
  assert.equal(currentValidation({ ...validation, blocking_issues: [{}] }, snapshot), null)
  assert.equal(validationIssueLabel({ code: 'private', message: 'secret' }), 'A group planning check needs attention.')
})
