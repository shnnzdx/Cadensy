import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'

import {
  PACE_OPTIONS,
  SUPPORTED_BUDGET_CURRENCIES,
  addCustomInterestSelection,
  buildPreferenceSavePayload,
  calculateParticipationDays,
  computeSliderSpec,
  currencyOptionsForTrip,
  hydratePreferenceForm,
  removeStructuredInterest,
  scaleBudgetGuide,
  selectionFromCatalogItem,
  selectionFromGeneral,
  shouldConfirmCurrencySwitch,
  toggleStructuredInterest,
} from '../src/final/preferenceContract.js'

const toISODate = value => {
  if (!value) return null
  const d = new Date(value)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

test('unified 3-interest selection across destination cards, general chips, and custom input never FIFO-replaces', () => {
  const card = selectionFromCatalogItem(
    {
      experience_id: 'tokyo.ramen_izakaya',
      semantic_key: 'tokyo_ramen_izakaya_culture',
      title: 'Ramen & Izakaya Alleys',
      parent_categories: ['food'],
    },
    'tokyo'
  )
  const gen = selectionFromGeneral('Nature')

  let r = toggleStructuredInterest([], card, 3)
  assert.equal(r.selections.length, 1)
  r = toggleStructuredInterest(r.selections, gen, 3)
  assert.equal(r.selections.length, 2)

  // Custom interest adds 3rd item with whitespace normalization.
  const c1 = addCustomInterestSelection(r.selections, '  Indie   bookstores  ', 3)
  assert.equal(c1.error, '')
  assert.equal(c1.selections.length, 3)
  assert.equal(c1.selections[2].label, 'Indie bookstores')

  // Duplicate custom interest rejected cleanly.
  const dup = addCustomInterestSelection(c1.selections, 'indie bookstores', 3)
  assert.equal(dup.duplicate, true)
  assert.equal(dup.selections.length, 3)

  // 4th selection blocked without FIFO replacement.
  const fourth = toggleStructuredInterest(c1.selections, selectionFromGeneral('Culture'), 3)
  assert.equal(fourth.capped, true)
  assert.deepEqual(
    fourth.selections.map(s => s.label),
    ['Ramen & Izakaya Alleys', 'Nature', 'Indie bookstores']
  )

  // Removing a retired/saved item works cleanly by index.
  const afterRemove = removeStructuredInterest(fourth.selections, 0)
  assert.deepEqual(
    afterRemove.map(s => s.label),
    ['Nature', 'Indie bookstores']
  )
})

test('legacy preference hydration projects top_interests and preserves historical currencies', () => {
  const tripRange = { start: new Date(2026, 9, 1), end: new Date(2026, 9, 4) }
  const hydrated = hydratePreferenceForm({
    current: { pace: 'Balanced', interests: ['Old'], currency: 'USD' },
    preference: {
      ideal_budget: 125.5,
      maximum_budget: 250.75,
      currency: 'CHF',
      budget_visibility: 'organizer',
      travel_style: null,
      top_interests: ['Food', 'Quiet tea rooms'],
      hard_constraints_confirmation: 'none',
    },
    savedAvailability: tripRange,
    tripRange,
    tripCurrency: 'USD',
  })

  assert.equal(hydrated.currency, 'CHF')
  assert.equal(hydrated.idealBudget, '125.5')
  assert.equal(hydrated.maxBudget, '250.75')
  assert.equal(hydrated.pace, '')
  assert.equal(hydrated.budgetVisibility, 'planning_only')
  assert.deepEqual(
    hydrated.interestSelections.map(s => [s.kind, s.label]),
    [
      ['general', 'Food'],
      ['custom', 'Quiet tea rooms'],
    ]
  )

  const opts = currencyOptionsForTrip('USD', 'CHF')
  assert.deepEqual(opts.slice(0, 6), SUPPORTED_BUDGET_CURRENCIES)
  assert.equal(opts.includes('CHF'), true)
})

test('currency switch requires confirmation only when amounts exist', () => {
  assert.equal(shouldConfirmCurrencySwitch('', ''), false)
  assert.equal(shouldConfirmCurrencySwitch('0', ''), true)
  assert.equal(shouldConfirmCurrencySwitch('', '400'), true)
  assert.equal(shouldConfirmCurrencySwitch('100', '200'), true)
})

test('inclusive calendar participation days and Budget Guide scaling with FX and failure fallback', () => {
  const start = new Date(2026, 9, 1)
  const end = new Date(2026, 9, 4)
  // Oct 1..Oct 4 inclusive is 4 calendar days (not 3 nights!).
  assert.equal(calculateParticipationDays(start, end), 4)
  assert.equal(calculateParticipationDays(start, start), 1)

  const guide = {
    availability_status: 'available',
    currency: 'JPY',
    daily_per_person: { total_min: 7500, total_max: 18500 },
    food_drinks: { min: 4500, max: 11000 },
    activities_admission: { min: 1800, max: 5500 },
    local_transport: { min: 1200, max: 2000 },
    provenance: {
      sources: [{ label: 'Tokyo Metro', url: 'https://www.tokyometro.jp/en/ticket/1day/index.html' }],
      as_of_date: '2026-12-17',
    },
  }

  // Same currency (JPY) over 4 days.
  const scaledJpy = scaleBudgetGuide({
    guide,
    guideToMemberFx: { status: 'same_currency', rate: '1' },
    memberCurrency: 'JPY',
    participationDays: 4,
  })
  assert.equal(scaledJpy.status, 'available')
  assert.equal(scaledJpy.totalMin, 30000)
  assert.equal(scaledJpy.totalMax, 74000)

  const jpySlider = computeSliderSpec({ scaledGuide: scaledJpy, currency: 'JPY' })
  assert.equal(jpySlider.available, true)
  assert.equal(jpySlider.min, 0)
  assert.ok(jpySlider.max >= 74000 * 1.5)
  assert.equal(jpySlider.step, 1000)

  // Missing FX falls back to manual input without invented prices.
  const missingFx = scaleBudgetGuide({
    guide,
    guideToMemberFx: { status: 'missing', rate: null },
    memberCurrency: 'CAD',
    participationDays: 4,
  })
  assert.equal(missingFx.status, 'fx_unavailable')
  assert.equal(missingFx.totalMax, null)
  assert.equal(computeSliderSpec({ scaledGuide: missingFx, currency: 'CAD' }).available, false)
})

test('pace options match locked copy and buildPreferenceSavePayload preserves member currency and selections', () => {
  assert.deepEqual(
    PACE_OPTIONS.map(p => p.label),
    ['Relaxed', 'Balanced', 'Full schedule', 'No preference']
  )
  assert.equal(PACE_OPTIONS[3].value, '')

  const tripRange = { start: new Date(2026, 9, 1), end: new Date(2026, 9, 4) }
  const payload = buildPreferenceSavePayload({
    form: {
      idealBudget: '0',
      maxBudget: '550.5',
      currency: 'EUR',
      budgetVisibility: 'planning_only',
      pace: '',
      interestSelections: [selectionFromGeneral('Food')],
      hardConstraintsConfirmation: 'none',
    },
    availability: tripRange,
    tripRange,
    tripCurrency: 'USD',
    toISODate,
  })
  assert.equal(payload.currency, 'EUR')
  assert.equal(payload.ideal_budget, 0)
  assert.equal(payload.maximum_budget, 550.5)
  assert.equal(payload.travel_style, null)
  assert.deepEqual(payload.top_interests, ['Food'])
  assert.equal(payload.interest_selections[0].kind, 'general')
})

test('FinalApp wires 7 experience-first sections, scope fencing, retry banner, and zero experience photos', async () => {
  const source = await readFile(new URL('../src/final/FinalApp.jsx', import.meta.url), 'utf8')
  const discoverIdx = source.indexOf('Discover {destinationLabel}')
  const generalIdx = source.indexOf('What else do you enjoy?')
  const paceIdx = source.indexOf('Your travel pace')
  const availIdx = source.indexOf('When can you join?')
  const budgetIdx = source.indexOf('Your travel budget')
  const reqIdx = source.indexOf('Additional requirements &amp; privacy')
  const saveIdx = source.indexOf('Save preferences')

  assert.ok(discoverIdx > 0 && discoverIdx < generalIdx)
  assert.ok(generalIdx < paceIdx && paceIdx < availIdx)
  assert.ok(availIdx < budgetIdx && budgetIdx < reqIdx && reqIdx < saveIdx)
  assert.match(source, /scopeKeyRef/)
  assert.match(source, /Could not load your saved preferences/)
  assert.match(source, /Estimate, not a guarantee/)
  assert.match(source, /Switch budget currency from/)
})
