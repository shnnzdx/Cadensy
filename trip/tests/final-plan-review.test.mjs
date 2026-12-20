import test from 'node:test'
import assert from 'node:assert/strict'
import { matchingApprovalRevision, hasUnsettledWorkspaceMutations, isCurrentFinalPlanRequest } from '../src/final/plan-feature/finalPlanPanelContract.js'
import { routeEvidence } from '../src/final/plan-feature/plannerEvidencePresentation.js'

const workspace = { plan_id: 'p', itinerary_revision: 7 }
const v = revision => ({ plan_id: 'p', itinerary_revision: revision })

test('approval and export require the displayed revision in all three sources', () => {
  assert.equal(matchingApprovalRevision(workspace, v(8), v(7)), null)
  assert.equal(matchingApprovalRevision(workspace, v(7), v(8)), null)
  assert.equal(matchingApprovalRevision(workspace, { ...v(7), plan_id: 'other' }, v(7)), null)
  assert.equal(matchingApprovalRevision(workspace, v(7), { ...v(7), plan_id: 'other' }), null)
  assert.deepEqual(matchingApprovalRevision(workspace, v(7), v(7)), { planId: 'p', itineraryRevision: 7 })
  // A collaborator changes the itinerary after review. A new review is required.
  assert.equal(matchingApprovalRevision(v(8), v(8), v(7)), null)
  assert.deepEqual(matchingApprovalRevision(v(8), v(8), v(8)), { planId: 'p', itineraryRevision: 8 })
  for (const status of ['queued', 'sending', 'acknowledged', 'unknown']) {
    assert.ok(hasUnsettledWorkspaceMutations([{ status }]))
  }
  assert.equal(hasUnsettledWorkspaceMutations([]), false)
})

test('older responses cannot replace a newer review request', () => {
  const scope = { requestTripId: 't', activeTripId: 't', requestMembershipId: 'm', currentMembershipId: 'm',
    requestEpoch: 1, currentEpoch: 1, requestSequence: 2, currentSequence: 3 }
  assert.equal(isCurrentFinalPlanRequest(scope), false)
  assert.equal(isCurrentFinalPlanRequest({ ...scope, requestSequence: 3 }), true)
})

test('route display rounds up without changing evidence', () => {
  const route = { state: 'verified_walking', walkingMinutes: 13.583333333333334 }
  assert.equal(routeEvidence(route).text, '14 min walk · verified')
  assert.equal(route.walkingMinutes, 13.583333333333334)
  assert.equal(routeEvidence({ state: 'verified', mode: 'drive', minutes: 2.2 }).text, '3 min drive · verified route')
})
