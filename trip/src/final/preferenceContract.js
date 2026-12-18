/** Pure frontend contract helpers for Preference Experience V2 Slice 1. */

import { parseOptionalBudget } from './preferenceBudget.js'

export const PREFERENCE_VISIBILITY_OPTIONS = [
  { value: 'planning_only', label: 'Only Cadensy' },
  { value: 'everyone', label: 'Whole group' },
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
  'Only Cadensy by default — used for trip planning and validation, not shared with other members (including the organizer) unless you choose Whole group.'

export function normalizeVisibility(value) {
  return value === 'everyone' ? 'everyone' : 'planning_only'
}

export function visibilityLabel(value) {
  const normalized = normalizeVisibility(value)
  return PREFERENCE_VISIBILITY_OPTIONS.find(option => option.value === normalized)?.label || 'Only Cadensy'
}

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

export function hydratePreferenceForm({ current, preference, savedAvailability, tripRange }) {
  if (!preference) {
    return {
      ...current,
      preferredRange: tripRange,
      availableRange: savedAvailability,
      idealBudget: '',
      maxBudget: '',
      budgetVisibility: 'planning_only',
      pace: '',
      interests: [],
      hardConstraintsConfirmation: '',
    }
  }
  return {
    ...current,
    preferredRange: tripRange,
    availableRange: savedAvailability,
    idealBudget: formatBudgetFieldValue(preference.ideal_budget),
    maxBudget: formatBudgetFieldValue(preference.maximum_budget),
    budgetVisibility: normalizeVisibility(preference.budget_visibility),
    pace: preference.travel_style || '',
    interests: Array.isArray(preference.top_interests) ? [...preference.top_interests] : [],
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
  const normalizedCurrency = String(tripCurrency || 'USD').trim().toUpperCase() || 'USD'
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
    top_interests: Array.isArray(form.interests) ? form.interests.slice(0, 3) : [],
    hard_constraints_confirmation: form.hardConstraintsConfirmation || null,
  }
}

export function preferenceSavedNotice(budgetVisibility) {
  return normalizeVisibility(budgetVisibility) === 'everyone'
    ? 'Preferences saved · budget visible to the whole group'
    : 'Preferences saved · budget visible to Cadensy only'
}
