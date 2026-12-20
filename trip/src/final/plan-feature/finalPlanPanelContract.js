const UNSETTLED_MUTATION_STATES = new Set(['queued', 'sending', 'acknowledged', 'unknown'])

export const matchingApprovalRevision = (snapshot, status, validation = null) => {
  if (!snapshot?.plan_id || !Number.isInteger(snapshot.itinerary_revision) ||
      status?.plan_id !== snapshot.plan_id || status.itinerary_revision !== snapshot.itinerary_revision) return null
  if (validation && (validation.plan_id !== snapshot.plan_id ||
      validation.itinerary_revision !== snapshot.itinerary_revision)) return null
  return { planId: snapshot.plan_id, itineraryRevision: snapshot.itinerary_revision }
}

export const hasUnsettledWorkspaceMutations = operations =>
  (operations || []).some(operation => UNSETTLED_MUTATION_STATES.has(operation?.status))

export const hasUnsubmittedTimeEdits = drafts =>
  Object.values(drafts || {}).some(draft => draft
    && !draft.submitted
    && (draft.value !== draft.originalText || ['invalid', 'conflict', 'unknown'].includes(draft.status)))

export const isCurrentFinalPlanRequest = ({
  requestTripId,
  activeTripId,
  requestMembershipId,
  currentMembershipId,
  requestEpoch,
  currentEpoch,
  requestSequence,
  currentSequence,
}) => requestTripId === activeTripId
  && requestMembershipId === currentMembershipId
  && requestEpoch === currentEpoch
  && requestSequence === currentSequence

export const shouldApplyFinalPlanStatus = ({
  requestTripId,
  currentTripId,
  requestPlanId,
  currentPlanId,
  requestSequence,
  currentSequence,
  requestScopeKey,
  currentScopeKey,
  status,
}) => {
  if (!status || requestTripId !== currentTripId || requestSequence !== currentSequence) return false
  if (requestScopeKey !== currentScopeKey) return false
  if (requestPlanId && currentPlanId && requestPlanId !== currentPlanId) return false
  if (requestPlanId && status.plan_id && status.plan_id !== requestPlanId) return false
  return true
}
