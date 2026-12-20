/** Pure frontend contract helpers for Preference Experience V2 (Slices 1 & 2). */

import { hydratePlaceRequests, serializePlaceRequests } from './travelIntentPresentation.js'
import { budgetErrorMessage, parseBudgetInput, parseOptionalBudget, preferenceBudgetError } from './preferenceBudget.js'

export const SUPPORTED_BUDGET_CURRENCIES = ['USD', 'CAD', 'CNY', 'EUR', 'GBP', 'JPY']

export const PREFERENCE_VISIBILITY_OPTIONS = [
  { value: 'planning_only', label: 'Only Cadensy' },
  { value: 'everyone', label: 'Whole group' },
]

export const GENERAL_INTEREST_OPTIONS = [
  { label: 'Food', semanticKey: 'general_food', category: 'food', hint: 'better meals & markets' },
  { label: 'Culture', semanticKey: 'general_culture', category: 'culture', hint: 'museums & neighborhoods' },
  { label: 'Nature', semanticKey: 'general_nature', category: 'nature', hint: 'parks & outdoor views' },
  { label: 'Relaxed', semanticKey: 'general_relaxed', category: 'relaxed', hint: 'slower, unhurried days' },
  { label: 'Active', semanticKey: 'general_active', category: 'active', hint: 'more active exploration' },
]

export const PACE_OPTIONS = [
  {
    value: 'Relaxed',
    label: 'Relaxed',
    description: 'More breathing room, flexible breaks and time to enjoy each place.',
  },
  {
    value: 'Balanced',
    label: 'Balanced',
    description: 'A mix of exploring, rest and spontaneous moments.',
  },
  {
    value: 'Full schedule',
    label: 'Full schedule',
    description: 'Make the most of each day with more time spent exploring.',
  },
  {
    value: '',
    label: 'No preference',
    description: "I'm flexible about how the group travels.",
  },
]

export const ALL_CONSTRAINT_KINDS = [
  { kind: 'time_window', label: "I can't do early mornings", hint: 'Or late nights' },
  { kind: 'budget_ceiling', label: 'I have a spending limit', hint: 'A ceiling, not a target' },
  { kind: 'walk_limit', label: "I can't walk far", hint: 'Per day' },
  { kind: 'dietary', label: 'I have a dietary requirement', hint: 'Meals must work for me' },
  { kind: 'date_range', label: "I'm only free on certain days", hint: 'Outside this I cannot come' },
  { kind: 'avoid_tag', label: 'There is something I want to avoid', hint: 'Not just a dislike' },
]

// Date availability and maximum budget already have single canonical inputs on the page.
export const ADDITIONAL_CONSTRAINT_KINDS = ALL_CONSTRAINT_KINDS.filter(
  entry => entry.kind !== 'budget_ceiling' && entry.kind !== 'date_range'
)

export const PRIVACY_NOTICE_BODY =
  'Only Cadensy by default — used for trip planning and validation, not shared with other members (including the organizer) unless you choose Whole group. In small groups, itinerary adjustments may still indirectly reflect member preferences — your private values are never shown, but absolute anonymity cannot be guaranteed.'

export function normalizeVisibility(value) {
  return value === 'everyone' ? 'everyone' : 'planning_only'
}

export function visibilityLabel(value) {
  const normalized = normalizeVisibility(value)
  return PREFERENCE_VISIBILITY_OPTIONS.find(option => option.value === normalized)?.label || 'Only Cadensy'
}

export function normalizeInterestLabel(value) {
  return String(value || '').trim().replace(/\s+/g, ' ')
}

export function selectionIdentityKey(selection) {
  if (!selection || typeof selection !== 'object') return ''
  if (selection.kind === 'destination_experience' && selection.experience_id) {
    return `exp:${String(selection.experience_id).toLowerCase()}`
  }
  return `lbl:${normalizeInterestLabel(selection.label).toLowerCase()}`
}

export function selectionFromGeneral(label) {
  const cleaned = normalizeInterestLabel(label)
  const found = GENERAL_INTEREST_OPTIONS.find(
    opt => opt.label.toLowerCase() === cleaned.toLowerCase()
  )
  if (!found) return null
  return {
    kind: 'general',
    experience_id: null,
    semantic_key: found.semanticKey,
    label: found.label,
    parent_categories: [found.category],
    destination_key: null,
  }
}

export function selectionFromCatalogItem(item, destinationKey = null) {
  if (!item || !item.experience_id) return null
  return {
    kind: 'destination_experience',
    experience_id: item.experience_id,
    semantic_key: item.semantic_key || null,
    label: item.title || item.label || '',
    parent_categories: Array.isArray(item.parent_categories) ? [...item.parent_categories] : [],
    destination_key: destinationKey || item.destination_key || null,
  }
}

export function projectLegacyInterestsToSelections(topInterests = []) {
  const result = []
  const seen = new Set()
  for (const raw of Array.isArray(topInterests) ? topInterests : []) {
    const label = normalizeInterestLabel(raw)
    if (!label) continue
    const key = label.toLowerCase()
    if (seen.has(key)) continue
    seen.add(key)
    const general = selectionFromGeneral(label)
    result.push(
      general || {
        kind: 'custom',
        experience_id: null,
        semantic_key: null,
        label: label.slice(0, 60),
        parent_categories: [],
        destination_key: null,
      }
    )
    if (result.length >= 3) break
  }
  return result
}

export function isSelectionActive(selections = [], candidate) {
  if (!candidate) return false
  const candKey = selectionIdentityKey(candidate)
  const candLbl = normalizeInterestLabel(candidate.label).toLowerCase()
  return (selections || []).some(item => {
    if (selectionIdentityKey(item) === candKey) return true
    return candLbl && normalizeInterestLabel(item.label).toLowerCase() === candLbl
  })
}

export function toggleStructuredInterest(selections = [], candidate, maxInterests = 3) {
  const current = Array.isArray(selections) ? selections : []
  if (!candidate) return { selections: current, capped: false, duplicate: false }
  const candKey = selectionIdentityKey(candidate)
  const candLbl = normalizeInterestLabel(candidate.label).toLowerCase()
  const existingIdx = current.findIndex(
    item =>
      selectionIdentityKey(item) === candKey ||
      (candLbl && normalizeInterestLabel(item.label).toLowerCase() === candLbl)
  )
  if (existingIdx >= 0) {
    return {
      selections: current.filter((_, i) => i !== existingIdx),
      capped: false,
      duplicate: false,
    }
  }
  if (current.length >= maxInterests) {
    return { selections: current, capped: true, duplicate: false }
  }
  return {
    selections: [...current, candidate],
    capped: false,
    duplicate: false,
  }
}

export function addCustomInterestSelection(selections = [], rawInput, maxInterests = 3) {
  const current = Array.isArray(selections) ? selections : []
  const label = normalizeInterestLabel(rawInput)
  if (!label) {
    return { selections: current, error: 'Enter an interest before adding.', capped: false, duplicate: false }
  }
  if (label.length > 60) {
    return { selections: current, error: 'Keep custom interests to 60 characters or fewer.', capped: false, duplicate: false }
  }
  const lowered = label.toLowerCase()
  const duplicate = current.some(item => normalizeInterestLabel(item.label).toLowerCase() === lowered)
  if (duplicate) {
    return { selections: current, error: `"${label}" is already selected.`, capped: false, duplicate: true }
  }
  if (current.length >= maxInterests) {
    return {
      selections: current,
      error: `You can choose up to ${maxInterests} interests. Remove one to add another.`,
      capped: true,
      duplicate: false,
    }
  }
  const general = selectionFromGeneral(label)
  const nextItem = general || {
    kind: 'custom',
    experience_id: null,
    semantic_key: null,
    label,
    parent_categories: [],
    destination_key: null,
  }
  return {
    selections: [...current, nextItem],
    error: '',
    capped: false,
    duplicate: false,
  }
}

export function removeStructuredInterest(selections = [], indexOrItem) {
  const current = Array.isArray(selections) ? selections : []
  if (typeof indexOrItem === 'number') {
    return current.filter((_, i) => i !== indexOrItem)
  }
  const key = selectionIdentityKey(indexOrItem)
  return current.filter(item => selectionIdentityKey(item) !== key)
}

// Preserved Slice 1 compatibility helper.
export function toggleInterestSelection(selected = [], style, maxInterests = 3) {
  const current = Array.isArray(selected) ? selected : []
  if (current.includes(style)) {
    return {
      interests: current.filter(item => item !== style),
      capped: false,
    }
  }
  if (current.length >= maxInterests) {
    return {
      interests: current,
      capped: true,
    }
  }
  return {
    interests: [...current, style],
    capped: false,
  }
}

export function formatBudgetFieldValue(value) {
  if (value === null || value === undefined || value === '') return ''
  return String(value)
}

export function currencyOptionsForTrip(tripCurrency, memberCurrency) {
  const list = [...SUPPORTED_BUDGET_CURRENCIES]
  for (const code of [tripCurrency, memberCurrency]) {
    const cleaned = String(code || '').trim().toUpperCase()
    if (cleaned && /^[A-Z]{3}$/.test(cleaned) && !list.includes(cleaned)) {
      list.push(cleaned)
    }
  }
  return list
}

export function shouldConfirmCurrencySwitch(idealBudget, maxBudget) {
  return String(idealBudget ?? '').trim() !== '' || String(maxBudget ?? '').trim() !== ''
}

export function calculateParticipationDays(start, end) {
  if (!start || !end) return null
  const s = new Date(start.getFullYear(), start.getMonth(), start.getDate())
  const e = new Date(end.getFullYear(), end.getMonth(), end.getDate())
  const diff = Math.round((e.getTime() - s.getTime()) / 86400000)
  if (!Number.isFinite(diff) || diff < 0) return null
  return diff + 1
}

function roundGuideAmount(value, currency) {
  if (!Number.isFinite(value)) return null
  if (String(currency || '').toUpperCase() === 'JPY') {
    return Math.round(value / 100) * 100
  }
  return Math.round(value)
}

export function isFxQuoteValidForPair(quote, expectedBase, expectedQuote) {
  const base = String(expectedBase || '').trim().toUpperCase()
  const target = String(expectedQuote || '').trim().toUpperCase()
  if (!base || !target) return false
  if (base === target) {
    return !quote || (quote.status === 'same_currency' && (!quote.base_currency || String(quote.base_currency).toUpperCase() === base))
  }
  if (!quote || typeof quote !== 'object') return false
  const qBase = String(quote.base_currency || '').trim().toUpperCase()
  const qTarget = String(quote.quote_currency || '').trim().toUpperCase()
  if (qBase !== base || qTarget !== target) return false
  if (quote.status !== 'available') return false
  const rate = Number(quote.rate)
  return Number.isFinite(rate) && rate > 0
}

export function scaleBudgetGuide({
  guide,
  guideToMemberFx,
  memberCurrency,
  participationDays,
  guideMode = 'total',
}) {
  if (!guide || guide.availability_status === 'missing' || guide.availability_status === 'unavailable') {
    return {
      status: guide?.availability_status || 'missing',
      mode: guideMode,
      currency: memberCurrency,
      days: guideMode === 'daily_only' ? 1 : participationDays,
      totalMin: null,
      totalMax: null,
      breakdown: null,
      fxRate: null,
      fxStatus: guideToMemberFx?.status || 'missing',
      fxQuote: null,
      provenance: guide?.provenance || null,
    }
  }
  const isDailyOnly = guideMode === 'daily_only'
  const days = isDailyOnly ? 1 : (participationDays && participationDays >= 1 ? participationDays : 1)
  const guideCurrency = String(guide.currency || '').toUpperCase()
  const targetCurrency = String(memberCurrency || guideCurrency).toUpperCase()

  let rate = 1
  let fxStatus = 'same_currency'
  if (guideCurrency !== targetCurrency) {
    const pairMatches =
      guideToMemberFx &&
      String(guideToMemberFx.base_currency || '').trim().toUpperCase() === guideCurrency &&
      String(guideToMemberFx.quote_currency || '').trim().toUpperCase() === targetCurrency
    fxStatus = pairMatches ? (guideToMemberFx.status || 'missing') : 'currency_mismatch'
    if (!isFxQuoteValidForPair(guideToMemberFx, guideCurrency, targetCurrency)) {
      return {
        status: 'fx_unavailable',
        mode: guideMode,
        currency: targetCurrency,
        guideCurrency,
        days,
        totalMin: null,
        totalMax: null,
        breakdown: null,
        fxRate: null,
        fxStatus,
        fxQuote: pairMatches ? guideToMemberFx : null,
        provenance: guide.provenance || null,
      }
    }
    rate = Number(guideToMemberFx.rate)
  }

  const daily = guide.daily_per_person || {}
  const food = guide.food_drinks || {}
  const acts = guide.activities_admission || {}
  const transit = guide.local_transport || {}

  return {
    status: guide.availability_status === 'stale' ? 'stale' : 'available',
    mode: guideMode,
    currency: targetCurrency,
    guideCurrency,
    days,
    totalMin: roundGuideAmount(Number(daily.total_min) * days * rate, targetCurrency),
    totalMax: roundGuideAmount(Number(daily.total_max) * days * rate, targetCurrency),
    breakdown: {
      food_drinks: {
        min: roundGuideAmount(Number(food.min) * days * rate, targetCurrency),
        max: roundGuideAmount(Number(food.max) * days * rate, targetCurrency),
      },
      activities_admission: {
        min: roundGuideAmount(Number(acts.min) * days * rate, targetCurrency),
        max: roundGuideAmount(Number(acts.max) * days * rate, targetCurrency),
      },
      local_transport: {
        min: roundGuideAmount(Number(transit.min) * days * rate, targetCurrency),
        max: roundGuideAmount(Number(transit.max) * days * rate, targetCurrency),
      },
    },
    fxRate: guideCurrency === targetCurrency ? null : guideToMemberFx?.rate || null,
    fxStatus,
    fxQuote: guideCurrency === targetCurrency ? null : guideToMemberFx,
    provenance: guide.provenance || null,
  }
}

export function computeSliderSpec({ scaledGuide, currency }) {
  // FE-04 / FE-05: Only bind total-trip sliders when guide is fresh ('available') and scoped to total days.
  // Stale guides, missing/unavailable FX, and incomplete limited-availability ('daily_only') fall back to manual input.
  if (
    !scaledGuide ||
    scaledGuide.status !== 'available' ||
    scaledGuide.mode === 'daily_only' ||
    !Number.isFinite(scaledGuide.totalMax) ||
    scaledGuide.totalMax <= 0
  ) {
    return { available: false, min: 0, max: 0, step: 1 }
  }
  const ccy = String(currency || scaledGuide.currency || 'USD').toUpperCase()
  const rawMax = scaledGuide.totalMax * 1.5
  let step = 25
  if (ccy === 'JPY') {
    step = rawMax >= 150000 ? 5000 : 1000
  } else if (ccy === 'CNY') {
    step = rawMax >= 5000 ? 200 : 100
  } else {
    step = rawMax >= 2000 ? 50 : 25
  }
  const roundedMax = Math.max(step * 4, Math.ceil(rawMax / step) * step)
  return {
    available: true,
    min: 0,
    max: roundedMax,
    step,
  }
}

export function preferenceSaveBlocker({
  prefLoadStatus,
  pendingCurrencySwitch,
  constraintDraft,
  idealBudget,
  maxBudget,
  hardConstraintsConfirmation,
  constraints = [],
}) {
  if (prefLoadStatus === 'error') {
    return { field: 'load', message: 'Retry loading your saved preferences before saving.' }
  }
  if (prefLoadStatus === 'loading') {
    return { field: 'load', message: 'Wait for your saved preferences to finish loading before saving.' }
  }
  if (pendingCurrencySwitch) {
    return {
      field: 'currency',
      message: `Confirm or cancel switching your budget currency to ${pendingCurrencySwitch} before saving.`,
    }
  }
  if (constraintDraft) {
    return {
      field: 'constraint_draft',
      message: 'Finish adding or cancel your in-progress requirement draft before saving.',
    }
  }
  const budgetCode = preferenceBudgetError(idealBudget, maxBudget)
  if (budgetCode) {
    return { field: 'budget', message: budgetErrorMessage(budgetCode), code: budgetCode }
  }
  const confirmMessage = preferenceConfirmationError(hardConstraintsConfirmation, constraints)
  if (confirmMessage) {
    return { field: 'confirmation', message: confirmMessage }
  }
  return null
}

export function formatCurrencyAmount(value, currency) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—'
  const ccy = String(currency || 'USD').toUpperCase()
  try {
    return new Intl.NumberFormat('en-US', {
      style: 'currency',
      currency: ccy,
      maximumFractionDigits: ccy === 'JPY' ? 0 : 2,
      minimumFractionDigits: 0,
    }).format(Number(value))
  } catch {
    return `${ccy} ${Number(value).toLocaleString('en-US')}`
  }
}

export function hydratePreferenceForm({
  current,
  preference,
  savedAvailability,
  tripRange,
  tripCurrency = 'USD',
}) {
  const defaultCcy = String(tripCurrency || 'USD').trim().toUpperCase() || 'USD'
  if (!preference) {
    return {
      ...current,
      preferredRange: tripRange,
      availableRange: savedAvailability,
      idealBudget: '',
      maxBudget: '',
      currency: defaultCcy,
      budgetVisibility: 'planning_only',
      pace: '',
      interests: [],
      interestSelections: [],
      places: [],
      budgetConversion: null,
      hardConstraintsConfirmation: '',
    }
  }
  const selections = Array.isArray(preference.interest_selections)
    ? preference.interest_selections.map(item => ({ ...item }))
    : projectLegacyInterestsToSelections(preference.top_interests)
  const savedCcy = String(preference.currency || defaultCcy).trim().toUpperCase() || defaultCcy
  return {
    ...current,
    preferredRange: tripRange,
    availableRange: savedAvailability,
    idealBudget: formatBudgetFieldValue(preference.ideal_budget),
    maxBudget: formatBudgetFieldValue(preference.maximum_budget),
    currency: savedCcy,
    budgetVisibility: normalizeVisibility(preference.budget_visibility),
    pace: preference.travel_style || '',
    interests: selections.map(item => item.label),
    interestSelections: selections.map(item => ({ ...item, model_disclosure: item.model_disclosure === true })),
    places: hydratePlaceRequests(preference),
    budgetConversion: preference.budget_conversion || null,
    hardConstraintsConfirmation:
      preference.hard_constraints_confirmation === 'none' ||
      preference.hard_constraints_confirmation === 'specific'
        ? preference.hard_constraints_confirmation
        : '',
  }
}

export function preferenceConfirmationError(confirmation, constraints = []) {
  if (confirmation !== 'none' && confirmation !== 'specific') {
    return 'Please confirm whether you have any additional non-negotiable requirements before saving.'
  }
  if (confirmation === 'specific') {
    const hasRequired = (constraints || []).some(entry => entry.importance === 'required')
    if (!hasRequired) {
      return 'Add at least one non-negotiable requirement below, or choose "No additional requirements".'
    }
  }
  return ''
}

export function buildPreferenceSavePayload({
  form,
  availability,
  tripRange,
  tripCurrency,
  toISODate,
}) {
  const normalizedCurrency =
    String(form.currency || tripCurrency || 'USD').trim().toUpperCase() || 'USD'
  const selections = Array.isArray(form.interestSelections)
    ? form.interestSelections.slice(0, 3)
    : projectLegacyInterestsToSelections(form.interests)
  return {
    preferred_start_date: toISODate(tripRange.start),
    preferred_end_date: toISODate(tripRange.end),
    available_start_date: toISODate(availability.start),
    available_end_date: toISODate(availability.end),
    ideal_budget: parseOptionalBudget(form.idealBudget),
    maximum_budget: parseOptionalBudget(form.maxBudget),
    currency: normalizedCurrency,
    budget_visibility: normalizeVisibility(form.budgetVisibility),
    travel_style: form.pace ? String(form.pace).trim() || null : null,
    top_interests: selections.map(item => item.label),
    interest_selections: selections.map(item => ({ ...item, model_disclosure: item.model_disclosure === true })),
    ...(Array.isArray(form.places) ? { place_requests: serializePlaceRequests(form.places) } : {}),
    hard_constraints_confirmation: form.hardConstraintsConfirmation || null,
  }
}

export function preferenceSavedNotice(budgetVisibility) {
  return normalizeVisibility(budgetVisibility) === 'everyone'
    ? 'Preferences saved · budget visible to the whole group'
    : 'Preferences saved · budget visible to Cadensy only'
}
