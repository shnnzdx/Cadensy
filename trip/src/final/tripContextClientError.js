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
export const generationDisclosureText = codes => {
  const messages = {
    PREFERENCES_INCOMPLETE: 'Some members have not submitted preferences. Their requirements may not be included.',
    REQUIRED_BUDGET_UNVERIFIED: 'A required budget could not be verified from available costs.',
    REQUIRED_BUDGET_EXCEEDED: 'A required budget could not be met.',
    REQUIRED_GOAL_INCOMPLETE: 'A required planning task could not be verified.',
  }
  return [...new Set(Array.isArray(codes) ? codes : [])]
    .filter(code => typeof code === 'string' && Object.hasOwn(messages, code))
    .map(code => messages[code]).join(' ')
}
