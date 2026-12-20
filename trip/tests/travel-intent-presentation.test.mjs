import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  applyPlaceDraft, cleanPlaceName, EMPTY_PLACE_DRAFT, placeDraftProblem,
  placeResolutionPresentation, parseWalkingDistance, PLANNED_WALKING_EXPLANATION, hydratePlaceRequests, serializePlaceRequests,
} from '../src/final/travelIntentPresentation.js'
import { generationPresentation } from '../src/final/plan-feature/generationPresentation.js'

test('optional place list and independent intent, with no fabricated verified result', () => {
  const first = applyPlaceDraft([], { ...EMPTY_PLACE_DRAFT, name: '  The  Art Institute of Chicago ', intent: 'required' }, 'a')
  assert.deepEqual(first, { places: [{ id: 'a', name: 'The Art Institute of Chicago', intent: 'required', modelDisclosure: false, providerLookup: false, resolution: 'draft' }], error: '' })
  const second = applyPlaceDraft(first.places, { ...EMPTY_PLACE_DRAFT, name: 'Chicago Architecture Center' }, 'b')
  assert.equal(second.places.length, 2)
  assert.equal(second.places[1].intent, 'preferred')
  assert.equal(placeResolutionPresentation(second.places[1]).label, 'Not submitted yet')
})

test('editing invalidates prior match and preserves stable local identity', () => {
  const initial = [{ id: 'a', name: 'Old name', intent: 'required', resolution: 'matched' }]
  assert.equal(applyPlaceDraft(initial, initial[0]).places, initial)
  const renamed = applyPlaceDraft(initial, { id: 'a', name: 'New name', intent: 'preferred' })
  assert.deepEqual(renamed.places, [{ id: 'a', name: 'New name', intent: 'preferred', modelDisclosure: false, providerLookup: false, resolution: 'draft' }])
  assert.equal(initial[0].resolution, 'matched')
  assert.match(placeDraftProblem({ id: 'missing', name: 'New name', intent: 'required' }, initial), /changed/)
})

test('invalid and duplicate input does not mutate existing list', () => {
  const places = [{ id: 'a', name: 'Art Institute', intent: 'required' }]
  for (const name of ['art institute', ' Art   Institute ', 'Ａrt Institute']) {
    assert.match(placeDraftProblem({ ...EMPTY_PLACE_DRAFT, name }, places), /already/)
  }
  assert.equal(applyPlaceDraft(places, { ...EMPTY_PLACE_DRAFT, name: ' ' }, 'b').places, places)
  assert.match(placeDraftProblem({ ...EMPTY_PLACE_DRAFT, name: 'Louvre', intent: 'booked' }, places), /priority|important/)
  assert.ok(applyPlaceDraft(places, { ...EMPTY_PLACE_DRAFT, name: 'Louvre' }, 'a').error)
  assert.equal(cleanPlaceName(' Musée  d’Orsay '), 'Musée d’Orsay')
})

test('unresolved guidance differs by intent and only a matched view claims a match', () => {
  for (const resolution of ['ambiguous', 'notFound', 'unavailable']) {
    assert.match(placeResolutionPresentation({ resolution, intent: 'required' }).guidance, /required stop/)
    assert.match(placeResolutionPresentation({ resolution, intent: 'preferred' }).guidance, /continue without/)
  }
  assert.equal(placeResolutionPresentation({ resolution: 'matched' }).label, 'Matched')
  assert.equal(placeResolutionPresentation({ resolution: 'submitted' }).label, 'Submitted · match not confirmed')
  assert.equal(placeResolutionPresentation({ resolution: '__proto__' }).label, 'Match not confirmed')
})

test('blank, invalid, zero and positive walking limits are distinct', () => {
  for (const raw of ['', ' ', null, undefined, '-1', 'Infinity', 'NaN']) assert.equal(parseWalkingDistance(raw), null)
  assert.equal(parseWalkingDistance('0'), 0)
  assert.equal(parseWalkingDistance('2.5'), 2.5)
  assert.match(PLANNED_WALKING_EXPLANATION, /inside attractions/)
  assert.match(PLANNED_WALKING_EXPLANATION, /actual walking distance may be greater/)
})

test('legacy early finalizing phase does not promise a draft or publishing', () => {
  assert.equal(generationPresentation({ state: 'running', phase: 'finalizing' }).title, 'Working on your itinerary')
  assert.equal(generationPresentation({ state: 'publishing', phase: 'finalizing' }).title, 'Preparing your workspace')
  assert.equal(generationPresentation({ state: 'running', phase: 'finalizing', cancellation_requested: true }).title, 'Cancelling planning')
})

test('D-H32 read-back and save strip client IDs/status and preserve independent explicit authorizations', () => {
  const server = [{ name: 'Art Institute', intent: 'must_visit', model_disclosure: true, provider_lookup: false },
    { name: 'Architecture Center', intent: 'prefer_to_visit', provider_lookup: true }]
  const rows = hydratePlaceRequests({ place_requests: server })
  assert.equal(rows[0].resolution, 'submitted')
  assert.equal(rows[1].modelDisclosure, false)
  assert.deepEqual(serializePlaceRequests(rows), [
    { ...server[0] }, { ...server[1], model_disclosure: false },
  ])
  assert.deepEqual(hydratePlaceRequests(null), [])
  assert.deepEqual(serializePlaceRequests([]), [])
  assert.match(placeDraftProblem({ ...EMPTY_PLACE_DRAFT, name: 'x'.repeat(161) }, []), /160/)
  assert.match(placeDraftProblem({ ...EMPTY_PLACE_DRAFT, name: 'Seventh' }, Array.from({ length: 6 }, (_, i) => ({ id: i, name: String(i) }))), /up to 6/)
})
