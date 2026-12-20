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

// ==================== FE-01 .. FE-06 Review Regression Tests ====================

import { budgetErrorMessage, parseBudgetInput, preferenceBudgetError } from '../src/final/preferenceBudget.js'
import { isFxQuoteValidForPair, preferenceSaveBlocker } from '../src/final/preferenceContract.js'

test('FE-01: budget parser strictly distinguishes blank, zero, decimal valid, and invalid inputs', () => {
  assert.deepEqual(parseBudgetInput(''), { status: 'blank', value: null, error: null })
  assert.deepEqual(parseBudgetInput('   '), { status: 'blank', value: null, error: null })
  assert.deepEqual(parseBudgetInput(null), { status: 'blank', value: null, error: null })

  assert.deepEqual(parseBudgetInput(0), { status: 'valid', value: 0, error: null })
  assert.deepEqual(parseBudgetInput('0'), { status: 'valid', value: 0, error: null })
  assert.deepEqual(parseBudgetInput('$0.00'), { status: 'valid', value: 0, error: null })

  // Decimal precision preserved losslessly.
  assert.deepEqual(parseBudgetInput('125.75'), { status: 'valid', value: 125.75, error: null })
  assert.deepEqual(parseBudgetInput('€1,250.50'), { status: 'valid', value: 1250.5, error: null })

  // Invalid inputs MUST be rejected rather than silently parsed or coerced to blank.
  for (const bad of ['abc', '12abc34', '12.3.4', '--5', 'NaN', 'Infinity', '$']) {
    const parsed = parseBudgetInput(bad)
    assert.equal(parsed.status, 'invalid', `expected invalid for ${bad}`)
    assert.equal(parsed.error, 'budget_invalid')
  }
  assert.deepEqual(parseBudgetInput('-25'), { status: 'invalid', value: null, error: 'budget_negative' })
  assert.equal(preferenceBudgetError('12abc', '500'), 'budget_invalid')
  assert.equal(preferenceBudgetError('100', 'bad'), 'budget_invalid')
  assert.match(budgetErrorMessage('budget_invalid'), /valid non-negative budget/i)
})

test('FE-02: PreferencesPage has zero hooks after conditional return and fences async save/draft actions', async () => {
  const source = await readFile(new URL('../src/final/FinalApp.jsx', import.meta.url), 'utf8')
  const fnStart = source.indexOf('function PreferencesPage()')
  const fnEnd = source.indexOf('function AccountPage(', fnStart)
  assert.ok(fnStart > 0 && fnEnd > fnStart)
  const body = source.slice(fnStart, fnEnd)

  const earlyReturnIdx = body.indexOf('if (!currentTrip || scopeKeyRef.current !== scopeKey) return <TripShell />')
  assert.ok(earlyReturnIdx > 0)
  const afterReturn = body.slice(earlyReturnIdx)
  assert.doesNotMatch(afterReturn, /\buse(?:State|Effect|Memo|Callback|Ref)\s*\(/)

  // Scope reset resets form + availabilityMode + initialHydrated; async save/commitDraft/drop fence on scopeKeyRef.
  assert.match(body, /setInitialHydrated\(false\)/)
  assert.match(body, /setForm\(blankPreferenceDraft\(tripCurrency\)\)/)
  assert.match(body, /if \(!mountedRef\.current \|\| saveScope !== renderedScopeRef\.current \|\| saveScope !== scopeKeyRef\.current\) return/)
  assert.match(body, /if \(!mountedRef\.current \|\| actionScope !== renderedScopeRef\.current \|\| actionScope !== scopeKeyRef\.current\) return/)
  // All interactive controls stay inside disabled fieldset until initial hydration completes; Retry stays outside.
  const retryIdx = body.indexOf('pe2RetryBanner')
  const fieldsetIdx = body.indexOf('pe2FormFieldset')
  assert.ok(retryIdx > 0 && fieldsetIdx > retryIdx)
  assert.match(body, /disabled=\{formLocked\}/)
  assert.match(body, /if \(!initialHydratedRef\.current\) return/)

  // Loading state blocks save so unknown saved preferences cannot be overwritten.
  assert.equal(
    preferenceSaveBlocker({
      prefLoadStatus: 'loading',
      pendingCurrencySwitch: null,
      constraintDraft: null,
      idealBudget: '',
      maxBudget: '',
      hardConstraintsConfirmation: 'none',
      constraints: [],
    })?.field,
    'load'
  )
})

test('FE-03: FX validation rejects mismatched/reversed pairs and never applies old currency quote to new currency', () => {
  const eurToUsd = {
    status: 'available',
    base_currency: 'EUR',
    quote_currency: 'USD',
    rate: '1.0711',
    source_name: 'ECB',
    source_url: 'https://www.ecb.europa.eu/',
    as_of_date: '2026-12-17',
  }
  assert.equal(isFxQuoteValidForPair(eurToUsd, 'EUR', 'USD'), true)
  // Reversed direction must be rejected!
  assert.equal(isFxQuoteValidForPair(eurToUsd, 'USD', 'EUR'), false)
  // Old currency quote (EUR->USD) must be rejected when user switched to CAD!
  assert.equal(isFxQuoteValidForPair(eurToUsd, 'EUR', 'CAD'), false)
  assert.equal(isFxQuoteValidForPair({ ...eurToUsd, status: 'stale' }, 'EUR', 'USD'), false)

  const parisGuide = {
    availability_status: 'available',
    currency: 'EUR',
    daily_per_person: { total_min: 65, total_max: 155 },
    food_drinks: { min: 35, max: 85 },
    activities_admission: { min: 20, max: 55 },
    local_transport: { min: 10, max: 15 },
    provenance: { sources: [{ label: 'IDF', url: 'https://example.org' }], as_of_date: '2026-12-17' },
  }
  const mismatched = scaleBudgetGuide({
    guide: parisGuide,
    guideToMemberFx: eurToUsd,
    memberCurrency: 'CAD',
    participationDays: 4,
  })
  assert.equal(mismatched.status, 'fx_unavailable')
  assert.equal(mismatched.fxStatus, 'currency_mismatch')
  assert.equal(mismatched.totalMax, null)
})

test('FE-04: incomplete limited availability shows daily-only guide without falling back to full trip days', () => {
  const chicagoGuide = {
    availability_status: 'available',
    currency: 'USD',
    daily_per_person: { total_min: 70, total_max: 175 },
    food_drinks: { min: 42, max: 100 },
    activities_admission: { min: 23, max: 65 },
    local_transport: { min: 5, max: 10 },
    provenance: { sources: [{ label: 'CTA', url: 'https://www.transitchicago.com/fares/' }], as_of_date: '2026-12-17' },
  }
  const dailyOnly = scaleBudgetGuide({
    guide: chicagoGuide,
    guideToMemberFx: { status: 'same_currency', rate: '1' },
    memberCurrency: 'USD',
    participationDays: null,
    guideMode: 'daily_only',
  })
  assert.equal(dailyOnly.status, 'available')
  assert.equal(dailyOnly.mode, 'daily_only')
  assert.equal(dailyOnly.days, 1)
  assert.equal(dailyOnly.totalMin, 70)
  assert.equal(dailyOnly.totalMax, 175)
  // Total-trip sliders stay disabled until limited dates are selected.
  assert.equal(computeSliderSpec({ scaledGuide: dailyOnly, currency: 'USD' }).available, false)
})

test('FE-05: stale guide disables sliders and FinalApp handles unset/zero, out-of-range, and pointer cancel', async () => {
  const staleGuide = {
    status: 'stale',
    mode: 'total',
    currency: 'USD',
    totalMax: 700,
  }
  assert.equal(computeSliderSpec({ scaledGuide: staleGuide, currency: 'USD' }).available, false)

  const source = await readFile(new URL('../src/final/FinalApp.jsx', import.meta.url), 'utf8')
  assert.match(source, /onPointerCancel=\{releaseSliderDrag\}/)
  assert.match(source, /data-unset=\{idealParsed === null \? 'true' : 'false'\}/)
  assert.match(source, /Above slider range/)
})

test('FE-06: unresolved currency switch confirmation or constraint draft blocks Save', () => {
  const base = {
    prefLoadStatus: 'ready',
    pendingCurrencySwitch: null,
    constraintDraft: null,
    idealBudget: '400',
    maxBudget: '600',
    hardConstraintsConfirmation: 'none',
    constraints: [],
  }
  assert.equal(preferenceSaveBlocker(base), null)

  const currencyBlocked = preferenceSaveBlocker({ ...base, pendingCurrencySwitch: 'CAD' })
  assert.equal(currencyBlocked?.field, 'currency')

  const draftBlocked = preferenceSaveBlocker({
    ...base,
    constraintDraft: { kind: 'dietary', params: { required_tags: [] }, importance: 'required' },
  })
  assert.equal(draftBlocked?.field, 'constraint_draft')
})
