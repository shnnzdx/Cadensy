import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'

import { parseOptionalBudget, preferenceBudgetError } from '../src/final/preferenceBudget.js'
import {
  ADDITIONAL_CONSTRAINT_KINDS,
  ALL_CONSTRAINT_KINDS,
  PREFERENCE_VISIBILITY_OPTIONS,
  PRIVACY_NOTICE_BODY,
  buildPreferenceSavePayload,
  formatBudgetFieldValue,
  hydratePreferenceForm,
  normalizeVisibility,
  preferenceConfirmationError,
  preferenceSavedNotice,
  toggleInterestSelection,
  visibilityLabel,
} from '../src/final/preferenceContract.js'

const toISODate = value => {
  if (!value) return null
  const d = new Date(value)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

test('budget parsing and validation preserve explicit 0 vs blank and reject ideal > max', () => {
  assert.equal(parseOptionalBudget(''), null)
  assert.equal(parseOptionalBudget('   '), null)
  assert.equal(parseOptionalBudget(null), null)
  assert.equal(parseOptionalBudget(0), 0)
  assert.equal(parseOptionalBudget('0'), 0)
  assert.equal(parseOptionalBudget('$0'), 0)
  assert.equal(parseOptionalBudget('250'), 250)

  assert.equal(preferenceBudgetError('', ''), null)
  assert.equal(preferenceBudgetError('0', '0'), null)
  assert.equal(preferenceBudgetError('', '0'), null)
  assert.equal(preferenceBudgetError('10', '0'), 'ideal_budget_exceeds_maximum')
  assert.equal(preferenceBudgetError('800', '500'), 'ideal_budget_exceeds_maximum')
  assert.equal(preferenceBudgetError('-5', '100'), 'budget_negative')
  assert.equal(formatBudgetFieldValue(0), '0')
  assert.equal(formatBudgetFieldValue(null), '')
})

test('empty-interest restoration clears stale local interests and blank pace stays neutral', () => {
  const tripRange = { start: new Date(2026, 8, 10), end: new Date(2026, 8, 13) }
  const current = {
    preferredRange: tripRange,
    availableRange: tripRange,
    idealBudget: '300',
    maxBudget: '500',
    budgetVisibility: 'everyone',
    pace: 'Balanced',
    interests: ['Food', 'Culture'],
    hardConstraintsConfirmation: 'specific',
  }

  const hydratedEmpty = hydratePreferenceForm({
    current,
    preference: {
      ideal_budget: 0,
      maximum_budget: null,
      budget_visibility: 'organizer',
      travel_style: null,
      top_interests: [],
      hard_constraints_confirmation: null,
    },
    savedAvailability: tripRange,
    tripRange,
  })

  assert.deepEqual(hydratedEmpty.interests, [])
  assert.equal(hydratedEmpty.pace, '')
  assert.equal(hydratedEmpty.idealBudget, '0')
  assert.equal(hydratedEmpty.maxBudget, '')
  assert.equal(hydratedEmpty.budgetVisibility, 'planning_only')
  assert.equal(hydratedEmpty.hardConstraintsConfirmation, '')

  const hydratedUnsaved = hydratePreferenceForm({
    current,
    preference: null,
    savedAvailability: tripRange,
    tripRange,
  })
  assert.deepEqual(hydratedUnsaved.interests, [])
  assert.equal(hydratedUnsaved.pace, '')
  assert.equal(hydratedUnsaved.budgetVisibility, 'planning_only')
})

test('3-interest cap blocks a 4th selection without silent FIFO replacement', () => {
  const s1 = toggleInterestSelection([], 'Food')
  assert.deepEqual(s1, { interests: ['Food'], capped: false })
  const s2 = toggleInterestSelection(s1.interests, 'Culture')
  const s3 = toggleInterestSelection(s2.interests, 'Nature')
  assert.deepEqual(s3, { interests: ['Food', 'Culture', 'Nature'], capped: false })

  const s4 = toggleInterestSelection(s3.interests, 'Relaxed')
  assert.deepEqual(s4, { interests: ['Food', 'Culture', 'Nature'], capped: true })

  // Deselecting an existing interest works cleanly.
  const removed = toggleInterestSelection(s4.interests, 'Culture')
  assert.deepEqual(removed, { interests: ['Food', 'Nature'], capped: false })
})

test('additional constraint creation excludes duplicate budget_ceiling and date_range while keeping legacy labels', () => {
  const creationKinds = ADDITIONAL_CONSTRAINT_KINDS.map(entry => entry.kind)
  assert.equal(creationKinds.includes('budget_ceiling'), false)
  assert.equal(creationKinds.includes('date_range'), false)
  assert.deepEqual(creationKinds, ['time_window', 'walk_limit', 'dietary', 'avoid_tag'])

  const allKinds = ALL_CONSTRAINT_KINDS.map(entry => entry.kind)
  assert.equal(allKinds.includes('budget_ceiling'), true)
  assert.equal(allKinds.includes('date_range'), true)
})

test('mandatory hard-constraint confirmation blocks missing or empty specific confirmation', () => {
  assert.notEqual(preferenceConfirmationError('', []), '')
  assert.notEqual(preferenceConfirmationError('specific', []), '')
  assert.notEqual(
    preferenceConfirmationError('specific', [{ id: 'c1', importance: 'flexible' }]),
    ''
  )
  assert.equal(
    preferenceConfirmationError('specific', [{ id: 'c2', importance: 'required' }]),
    ''
  )
  assert.equal(preferenceConfirmationError('none', []), '')
  assert.equal(preferenceConfirmationError('none', [{ id: 'c2', importance: 'required' }]), '')
})

test('two-level visibility mapping, truthful copy, and non-USD payload propagation', () => {
  assert.deepEqual(
    PREFERENCE_VISIBILITY_OPTIONS.map(o => o.value),
    ['planning_only', 'everyone']
  )
  assert.equal(normalizeVisibility('organizer'), 'planning_only')
  assert.equal(normalizeVisibility('planning'), 'planning_only')
  assert.equal(normalizeVisibility('everyone'), 'everyone')
  assert.equal(visibilityLabel('organizer'), 'Only Cadensy')
  assert.equal(visibilityLabel('everyone'), 'Whole group')

  assert.doesNotMatch(PRIVACY_NOTICE_BODY, /Nobody sees this/i)
  assert.ok(
    PRIVACY_NOTICE_BODY.includes(
      'In small groups, itinerary adjustments may still indirectly reflect member preferences — your private values are never shown, but absolute anonymity cannot be guaranteed.'
    )
  )
  assert.doesNotMatch(preferenceSavedNotice('planning_only'), /shared anonymously/i)
  assert.match(preferenceSavedNotice('everyone'), /whole group/i)

  const tripRange = { start: new Date(2026, 8, 10), end: new Date(2026, 8, 13) }
  const payload = buildPreferenceSavePayload({
    form: {
      idealBudget: '0',
      maxBudget: '500',
      budgetVisibility: 'planning_only',
      pace: '',
      interests: [],
      hardConstraintsConfirmation: 'none',
    },
    availability: tripRange,
    tripRange,
    tripCurrency: 'cad',
    toISODate,
  })
  assert.equal(payload.currency, 'CAD')
  assert.equal(payload.ideal_budget, 0)
  assert.equal(payload.maximum_budget, 500)
  assert.equal(payload.travel_style, null)
  assert.deepEqual(payload.top_interests, [])
  assert.equal(payload.budget_visibility, 'planning_only')
  assert.equal(payload.hard_constraints_confirmation, 'none')
})

test('FinalApp and TripAppState wire Slice 1 defaults and remove legacy organizer/misleading copy', async () => {
  const finalApp = await readFile(new URL('../src/final/FinalApp.jsx', import.meta.url), 'utf8')
  const appState = await readFile(new URL('../src/final/TripAppState.jsx', import.meta.url), 'utf8')

  assert.doesNotMatch(finalApp, /Organizer too/)
  assert.doesNotMatch(finalApp, /Nobody sees this — not even the organizer/)
  assert.doesNotMatch(finalApp, /shared anonymously/)
  assert.match(finalApp, /No additional requirements/)
  assert.match(finalApp, /I have specific requirements/)
  assert.match(finalApp, /ADDITIONAL_CONSTRAINT_KINDS/)

  assert.match(appState, /pace:\s*''/)
  assert.match(appState, /budgetVisibility:\s*'planning_only'/)
  assert.doesNotMatch(appState, /budgetVisibility:\s*'organizer'/)
})
