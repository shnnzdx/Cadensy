// Only the authorized Workspace projection supplies evidence for the saved cards.
const categories = {
  required_budget_unverified: 'initial_budget_unverified',
}
const validationLabels = {
  plan_not_active: 'The plan is not active.',
  no_active_activities: 'Add an activity before approval.',
  workspace_not_published: 'The shared itinerary is not available for approval yet.',
  planning_facts_outdated: 'Trip requirements changed. The plan needs refreshing.',
  invalid_trip_date_bounds: 'Check the trip dates.',
  invalid_date_bounds: 'A card is outside the trip dates.',
  invalid_time_bounds: 'A time is outside the supported day range.',
  invalid_duration: 'An activity has an invalid duration.',
  activity_end_outside_day: 'An activity ends outside the supported day range.',
  duplicate_time_value: 'Two time cards have the same start time.',
  schedule_order_mismatch: 'Time cards are out of order.',
  schedule_overlap: 'Activities overlap.',
  activity_without_time: 'An activity needs a time card.',
  time_without_activity: 'A time card needs an activity.',
  missing_duration_evidence: 'An activity duration cannot be verified.',
  walking_distance_unknown: 'Required walking distance cannot be verified.',
  required_budget_exceeded: 'The required group budget needs attention.',
  required_budget_currency_unverified: 'The required budget cannot be verified in this currency.',
  route_evidence_unavailable: 'Travel time between activities cannot be verified.',
  place_closed: 'An activity falls outside verified opening hours.',
  opening_hours_unverified: 'Required opening hours cannot be verified.',
  trip_total_unknown: 'The total cost cannot be verified.',
  avoid_tag_evidence_missing: 'A required group check lacks activity information.',
  dietary_evidence_missing: 'A required group check lacks meal information.',
  optional_duration_unknown: 'An activity has no duration estimate.',
  optional_price_unknown: 'An activity has no price estimate.',
  optional_place_missing: 'An activity has no location listed.',
  estimated_total_unknown: 'A complete estimated total is unavailable.',
}

export function workspaceActivityEvidence(snapshot, id) {
  const row = snapshot?.projection?.find(entry => entry.activity_card_id === id)
  const evidence = row?.evidence
  if (!evidence) return null
  const route = evidence.incoming_route
  const minutes = route?.duration_minutes
  return {
    duration: { ...evidence.duration, source: evidence.duration?.source === 'place_fact' ? 'factual' : evidence.duration?.source },
    price: evidence.price,
    openingHours: evidence.opening_hours?.state === 'verified_open' ? 'verified_available' : evidence.opening_hours?.state,
    route: route?.state === 'verified' && route.mode === 'walk'
      ? { state: 'verified_walking', walkingMinutes: minutes }
      : route?.state === 'verified'
        ? { state: 'verified', mode: route.mode, minutes }
        : { state: route?.state === 'invalidated' ? 'stale' : route?.state === 'none' ? 'none' : 'unverified' },
  }
}

export function workspaceAttentionIssues(snapshot) {
  const issues = []
  for (const category of snapshot?.planning?.review_categories || []) {
    if (Object.hasOwn(categories, category)) issues.push({ id: category, category: categories[category] })
  }
  const current = new Map()
  for (const row of snapshot?.projection || []) {
    if (!row.evidence) continue
    const checks = [
      [row.evidence.price?.state === 'unverified', 'price_unknown'],
      [row.evidence.opening_hours?.state === 'unverified', 'hours_unknown'],
      [row.evidence.incoming_route?.state === 'invalidated', 'route_stale'],
    ]
    for (const [applies, category] of checks) {
      if (!applies) continue
      const entry = current.get(category) || { id: category, category, count: 0,
        target: { dayId: row.day_date, activityId: row.activity_card_id } }
      entry.count++
      current.set(category, entry)
    }
  }
  return [...issues.filter(issue => !current.has(issue.category)), ...current.values()]
}

export function currentValidation(validation, snapshot) {
  if (!snapshot?.plan_id || snapshot.itinerary_revision == null ||
      validation?.plan_id !== snapshot.plan_id ||
      validation.itinerary_revision !== snapshot.itinerary_revision ||
      !['passed', 'blocked'].includes(validation.validation_status) ||
      !Array.isArray(validation.issues) ||
      (validation.validation_status === 'passed' &&
        (!Array.isArray(validation.blocking_issues) || validation.blocking_issues.length > 0))) return null
  return validation
}

export function validationIssueLabel(issue) {
  return Object.hasOwn(validationLabels, issue?.code)
    ? validationLabels[issue.code] : 'A group planning check needs attention.'
}
