// Presentation vocabulary for authorized, typed evidence.
const positive = n => typeof n === 'number' && Number.isFinite(n) && n > 0
const nonnegative = n => typeof n === 'number' && Number.isFinite(n) && n >= 0
const reading = (text, tone = 'neutral') => ({ text, tone })
const lookup = (states, state, fallback) => Object.hasOwn(states, state) ? states[state] : fallback
const money = (amount, currency) => {
  if (!nonnegative(amount) || !/^[A-Z]{3}$/.test(currency || '')) return null
  try { return new Intl.NumberFormat('en-US', { style: 'currency', currency }).format(amount) }
  catch { return null }
}

export function durationEvidence({ source, minutes } = {}) {
  if (!positive(minutes)) return reading('Duration unknown')
  const labels = { user_provided: 'set by traveler', factual: 'verified', model_estimate: 'estimated', category_estimate: 'estimated' }
  return Object.hasOwn(labels, source)
    ? reading(`${minutes} min ${labels[source]}`, source === 'factual' ? 'verified' : 'neutral')
    : reading('Duration unknown')
}

export function priceEvidence({ state, amount, minimum, maximum, currency } = {}) {
  if (state === 'not_checked') return reading('Price not checked')
  if (state === 'checked_not_found') return reading('Price not found')
  const exact = money(amount, currency)
  const low = money(minimum, currency), high = money(maximum, currency)
  if (state === 'verified_exact' && exact !== null) return reading(exact, 'verified')
  if (state === 'verified_range' && low !== null && high !== null && maximum >= minimum) return reading(low + '–' + high, 'verified')
  if (state === 'estimated' && exact !== null) return reading(exact + ' estimated')
  if (state === 'estimated' && low !== null && high !== null && maximum >= minimum) return reading(low + '–' + high + ' estimated')
  return reading('Price unverified')
}

export function hoursEvidence(state) {
  return lookup({
    verified_available: reading('Open during this visit', 'verified'),
    verified_closed: reading('Closed during this visit', 'attention'),
    not_checked: reading('Opening hours not checked'),
    checked_not_found: reading('Opening hours not found'),
  }, state, reading('Opening hours unverified'))
}

export function routeEvidence({ state, walkingMinutes, mode, minutes } = {}) {
  if (state === 'verified_walking' && positive(walkingMinutes)) return reading(`${Math.ceil(walkingMinutes)} min walk · verified`, 'verified')
  if (state === 'stale') return reading('Route outdated after editing', 'attention')
  const modes = { bicycle: 'bicycle', drive: 'drive', approximated_transit: 'approximate transit' }
  if (state === 'verified' && Object.hasOwn(modes, mode) && positive(minutes)) return reading(`${Math.ceil(minutes)} min ${modes[mode]} · verified route`, 'verified')
  if (state === 'none') return reading('No incoming route')
  return reading('Route unverified')
}

export function budgetEvidence(state) {
  return lookup({
    verified_within: reading('Within the required budget', 'verified'),
    verified_exceeded: reading('Required budget exceeded', 'attention'),
    insufficient_prices: reading('Not enough price information to check budget'),
  }, state, reading('Budget unverified'))
}

export function gapEvidence({ kind, minutes, route } = {}) {
  if (kind === 'verified_travel') return routeEvidence(route)
  const duration = positive(minutes) ? `${minutes} min · ` : ''
  if (kind === 'planned_free_time') return reading(duration + 'Free time')
  if (kind === 'intentional_break') return reading(duration + 'Planned break')
  return reading(duration + 'Unscheduled time')
}

const ISSUE_LABELS = {
  price_unknown: 'Activity prices need checking',
  hours_unknown: 'Opening hours need checking',
  budget_unverified: 'The required budget could not be verified',
  initial_budget_unverified: 'The initial plan could not verify the required budget',
  overlap: 'Activities overlap',
  route_stale: 'A route is outdated after editing',
  gap_unexplained: 'Time is not yet scheduled',
  sparse_day: 'A day has few planned activities',
  required_place: 'A required place needs review',
  protected_commitment: 'A protected commitment needs review',
}
export function visibleEvidenceIssues(issues) {
  return (Array.isArray(issues) ? issues : []).filter(issue =>
    issue && Object.hasOwn(ISSUE_LABELS, issue.category)
  ).map(issue => ({
    id: issue.id, text: ISSUE_LABELS[issue.category], count: positive(issue.count) ? issue.count : null,
    target: issue.target?.dayId ? { dayId: issue.target.dayId, activityId: issue.target.activityId } : null,
  }))
}
export function preapprovalPresentation(validation, workspaceRevision) {
  if (workspaceRevision == null || validation?.revision !== workspaceRevision ||
      !['passed', 'blocked'].includes(validation?.status) || !Array.isArray(validation.issues) ||
      (validation.status === 'passed' && validation.issues.length > 0)) return {
    status: 'unavailable', title: 'Final checks not available yet', issues: [],
    description: 'Approval checks have not been confirmed for this version of the itinerary.',
  }
  if (validation.status === 'passed' && Array.isArray(validation.issues) && !validation.issues.length) return {
    status: 'passed', title: 'Final checks passed', issues: [],
    description: 'Your group’s existing approval process still applies.',
  }
  return { status: 'blocked', title: 'Review before final approval', issues: visibleEvidenceIssues(validation.issues),
    description: 'Continue editing the itinerary. Final approval requires the current checks to pass.' }
}
