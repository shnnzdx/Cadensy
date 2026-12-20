/**
 * Presentation for the decided trip-context detail strings.
 *
 * The HTTP body field is a string `detail`. These helpers key off that
 * string after it has been copied onto `error.message`. They do not read a
 * nested code field, and they do not invalidate a technical session.
 */

export const TRIP_CONTEXT_REQUIRED_DETAIL = 'trip_context_required'
export const TRIP_CONTEXT_MISMATCH_DETAIL = 'trip_context_mismatch'

const TRIP_CONTEXT_REQUIRED_TEXT = 'This action needs a selected trip.'
const TRIP_CONTEXT_MISMATCH_TEXT = 'The selected trip does not match this page.'

export const messageFromResponseBody = (body, status) => (
  typeof body?.detail === 'string' ? body.detail : `Request failed (${status})`
)

export const tripContextClientText = error => {
  if (error?.status === 400 && error?.message === TRIP_CONTEXT_REQUIRED_DETAIL) {
    return TRIP_CONTEXT_REQUIRED_TEXT
  }
  if (error?.status === 409 && error?.message === TRIP_CONTEXT_MISMATCH_DETAIL) {
    return TRIP_CONTEXT_MISMATCH_TEXT
  }
  return null
}

export const friendlyError = err => {
  const tripContext = tripContextClientText(err)
  if (tripContext) return tripContext
  if (err?.message === 'ideal_budget_exceeds_maximum') {
    return 'Ideal budget must be less than or equal to the maximum budget.'
  }
  if (err?.status === 409) return err.message || 'The trip changed before this request finished. Refresh and try again.'
  if (err?.status === 422) return err.message || 'This request needs a correction before it can be saved.'
  if (err?.status >= 500) return err.message || 'The backend hit an error while processing this request.'
  if (!err?.status) return 'Could not reach the backend.'
  return err.message || 'Something went wrong.'
}

export const assistantChangeErrorText = err => {
  const tripContext = tripContextClientText(err)
  if (tripContext) return tripContext
  if (err?.status === 409) return err.message || 'The plan changed before this request finished. Refresh and try again.'
  if (err?.status === 422) return err.message || 'This change needs a correction before it can be applied.'
  if (err?.status >= 500) return 'The backend hit an error while applying this change. Try again or check the backend logs.'
  return 'I could not reach the backend. Try again in a moment.'
}

export const addStopWarningText = error => {
  const tripContext = tripContextClientText(error)
  if (tripContext) return tripContext
  if (error?.status === 409) return error.message || "This stop may affect the next activity's time."
  return null
}

export const generateItineraryErrorText = err => {
  const code = err?.body?.detail?.code
  if (code === 'STALE_CANDIDATE') return 'Trip requirements changed. Generate the itinerary again.'
  if (code === 'WORKSPACE_EXISTS') return 'This trip already has workspace history.'
  if (code === 'PREFERENCES_REQUIRED') return 'Fill your preferences before generating the first itinerary.'
  if (code === 'CANCELLED') return 'Generation was cancelled.'
  if (code === 'ROUTE_EVIDENCE_REQUIRED') return 'Travel times could not be verified. Try generating again.'
  if (code === 'CANDIDATE_REJECTED') return 'The itinerary could not be verified. Try generating again.'
  const tripContext = tripContextClientText(err)
  if (tripContext) return tripContext
  if (err?.code === 'organizer_preference_missing' || err?.status === 422) {
    return 'Fill your preferences before generating the first itinerary.'
  }
  if (err?.status === 409) return 'An itinerary already exists.'
  return 'Could not generate the itinerary. Try again in a moment.'
}

// Only fixed product messages are displayed. Unknown codes are ignored.
const generationDisclosureMessages = Object.freeze({
    PREFERENCES_INCOMPLETE: 'Some members have not submitted preferences. Their requirements may not be included.',
    REQUIRED_BUDGET_UNVERIFIED: 'A required budget could not be verified from available costs.',
    REQUIRED_BUDGET_EXCEEDED: 'A required budget could not be met.',
    REQUIRED_GOAL_INCOMPLETE: 'A required planning task could not be verified.',
    REQUIRED_PLACE_UNRESOLVED: 'A must-visit place could not be identified. Ask participants to review their own requested place names and lookup permissions before retrying.',
    REQUIRED_PLACE_NOT_SCHEDULED: 'A must-visit place could not be included. Review requested places and trip constraints before retrying.',
    OPTIONAL_PLACE_UNRESOLVED: 'An optional requested place could not be verified and may have been omitted.',
})
const knownGenerationDisclosures = codes => [...new Set(Array.isArray(codes) ? codes : [])]
  .filter(code => typeof code === 'string' && Object.hasOwn(generationDisclosureMessages, code))
export const generationDisclosureText = codes => knownGenerationDisclosures(codes)
  .map(code => generationDisclosureMessages[code]).join(' ')

// Run reasons are fixed server codes. Unknown values receive a safe explanation.
export const generationOutcomeText = run => {
  if (!run) return ''
  const codes = knownGenerationDisclosures([
    ...(Array.isArray(run.disclosures) ? run.disclosures : []), run.safe_reason_code,
  ])
  const statusDisclosure = generationDisclosureText(codes)
  // An optional omission is not itself a reason for a blocked itinerary.
  const optionalOnlyBlocked = run.state === 'blocked' && codes.length === 1 && codes[0] === 'OPTIONAL_PLACE_UNRESOLVED'
  if (statusDisclosure && !optionalOnlyBlocked) return statusDisclosure
  const messages = {
    PLANNING_BLOCKED: 'Planning could not produce a verified itinerary. Review the trip requirements before retrying.',
    REQUIRED_PLACE_UNVERIFIED: 'A must-visit place cannot be verified in this planning mode. Review the requested places.',
    STALE_INPUT: 'Trip requirements changed during planning. Retry with the latest information.',
    STALE_CANDIDATE: 'Trip requirements changed during planning. Retry with the latest information.',
    EXECUTION_TIMEOUT: 'Planning reached its time limit. You can retry if attempts remain.',
    QUEUE_EXPIRED: 'Planning waited too long in the queue. You can retry if attempts remain.',
    LEASE_EXPIRED: 'The planning worker stopped responding. Retry to start a new run.',
    SHUTDOWN: 'Planning was interrupted when the service stopped. Retry to start a new run.',
    CANCELLED: 'Generation was cancelled.',
    EXECUTION_FAILED: 'Planning failed before a verified itinerary was published.',
    RUN_FENCE_REJECTED: 'The planning run lost authorization to publish.',
    ORGANIZER_REQUIRED: 'Planning authorization changed. Ask the current organizer to review the trip.',
    WORKSPACE_EXISTS: 'This trip already has workspace history.',
    EXECUTION_INTERRUPTED: 'Planning stopped before a verified itinerary was published.',
  }
  if (optionalOnlyBlocked) {
    const reason = Object.hasOwn(messages, run.safe_reason_code) ? messages[run.safe_reason_code] : messages.PLANNING_BLOCKED
    return reason + ' ' + statusDisclosure
  }
  if (Object.hasOwn(messages, run.safe_reason_code)) return messages[run.safe_reason_code]
  return ({ blocked: messages.PLANNING_BLOCKED, cancelled: messages.CANCELLED,
    interrupted: messages.LEASE_EXPIRED, timed_out: messages.EXECUTION_TIMEOUT,
    failed: messages.EXECUTION_FAILED })[run.state] || ''
}

export const generationRequestErrorText = err => {
  const code = err?.body?.detail?.code || err?.code
  const messages = {
    RETRY_LIMIT_REACHED: 'This planning run has reached its limit of three attempts.',
    QUEUE_FULL: 'The planning queue is full. Try again later.',
    RETRY_NOT_AVAILABLE: 'This run can no longer be retried. Refresh the planning status.',
    RETRY_REQUIRED: 'Use Retry generation to start another attempt.',
  }
  return Object.hasOwn(messages, code) ? messages[code] : generateItineraryErrorText(err)
}
