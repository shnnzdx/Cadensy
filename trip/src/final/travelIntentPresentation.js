// Local form/presentation helpers only. These are not API enums or a persistence
// schema. An adapter must map the accepted self-scoped backend contract.
export const PLACE_INTENTS = Object.freeze({
  preferred: 'Prefer to visit',
  required: 'Must visit',
})

export const MAX_PLACE_REQUESTS = 6
export const MAX_PLACE_NAME_LENGTH = 160
export const EMPTY_PLACE_DRAFT = Object.freeze({ id: null, name: '', intent: 'preferred', modelDisclosure: false, providerLookup: false })

export function cleanPlaceName(name) {
  return String(name ?? '').trim().replace(/\s+/gu, ' ')
}

function nameKey(name) {
  return cleanPlaceName(name).normalize('NFKC').toLocaleLowerCase('en-US')
}

export function placeDraftProblem(draft, places) {
  const name = cleanPlaceName(draft.name)
  if (!name) return 'Enter a place name.'
  if (name.length > MAX_PLACE_NAME_LENGTH) return 'Keep place names to 160 characters or fewer.'
  if (draft.id == null && places.length >= MAX_PLACE_REQUESTS) return 'You can add up to 6 places. Remove one to add another.'
  if (!Object.hasOwn(PLACE_INTENTS, draft.intent)) return 'Choose how important this visit is.'
  if (draft.id != null && !places.some(place => place.id === draft.id)) {
    return 'This place has changed. Cancel and reopen it before editing.'
  }
  if (places.some(place => place.id !== draft.id && nameKey(place.name) === nameKey(name))) {
    return 'This place is already on your list. Edit that entry instead.'
  }
  return ''
}

// Return a new draft list, not a server write or acknowledgement. Changed
// intent/name must not inherit possibly stale resolution evidence.
export function applyPlaceDraft(places, draft, newId) {
  const error = placeDraftProblem(draft, places)
  if (error) return { places, error }
  const name = cleanPlaceName(draft.name)
  if (draft.id == null && (newId == null || places.some(place => place.id === newId))) {
    return { places, error: 'Could not add this place. Try again.' }
  }
  const previous = places.find(place => place.id === draft.id)
  if (previous && previous.name === name && previous.intent === draft.intent && Boolean(previous.modelDisclosure) === Boolean(draft.modelDisclosure) && Boolean(previous.providerLookup) === Boolean(draft.providerLookup)) return { places, error: '' }
  const next = { id: draft.id ?? newId, name, intent: draft.intent, modelDisclosure: draft.modelDisclosure === true, providerLookup: draft.providerLookup === true, resolution: 'draft' }
  return {
    places: previous ? places.map(place => place.id === draft.id ? next : place) : [...places, next],
    error: '',
  }
}

const labels = Object.freeze({
  draft: 'Not submitted yet',
  submitted: 'Submitted · match not confirmed',
  matched: 'Matched',
  ambiguous: 'More than one match',
  notFound: 'Place not found',
  unavailable: 'Unable to verify',
})

export function placeResolutionPresentation(place) {
  const state = Object.hasOwn(labels, place.resolution) ? place.resolution : null
  const unresolved = ['ambiguous', 'notFound', 'unavailable'].includes(state)
  return {
    label: state ? labels[state] : 'Match not confirmed',
    guidance: unresolved ? (
      place.intent === 'required'
        ? 'Check the name or add the city so this required stop can be identified.'
        : 'Check the name or add the city. Planning can continue without this optional stop.'
    ) : '',
  }
}

export const PLANNED_WALKING_LABEL = 'Maximum planned walking per day'
export const PLANNED_WALKING_EXPLANATION = 'Includes estimated walking between scheduled stops and identifiable walking transfers. Excludes walking inside attractions, unscheduled exploration and unlisted journeys. Your actual walking distance may be greater.'

export function parseWalkingDistance(raw) {
  if (raw == null || String(raw).trim() === '') return null
  const value = Number(raw)
  return Number.isFinite(value) && value >= 0 ? value : null
}

// D-H32/D-H33 contract, pinned early BE contract 8aef14b3. The API has no
// place IDs or resolution state on read-back; IDs below are client-only.
export function hydratePlaceRequests(preference) {
  return (Array.isArray(preference?.place_requests) ? preference.place_requests : []).map((place, index) => ({
    id: 'saved:' + index,
    name: place.name,
    intent: place.intent === 'must_visit' ? 'required' : place.intent === 'prefer_to_visit' ? 'preferred' : '',
    modelDisclosure: place.model_disclosure === true,
    providerLookup: place.provider_lookup === true,
    resolution: 'submitted',
  }))
}

export function serializePlaceRequests(places) {
  return places.map(place => ({
    name: cleanPlaceName(place.name),
    intent: place.intent === 'required' ? 'must_visit' : 'prefer_to_visit',
    model_disclosure: place.modelDisclosure === true,
    provider_lookup: place.providerLookup === true,
  }))
}
