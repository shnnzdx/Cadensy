import { onlineManager } from '@tanstack/react-query'

export const formatDayCardCounts = (activities, timeSlots) => {
  const label = (count, singular, plural) => `${count} ${count === 1 ? singular : plural}`
  return `${label(activities, 'activity', 'activities')} · ${label(timeSlots, 'time slot', 'time slots')}`
}

export const workspaceWriteMutationPolicy = Object.freeze({ retry: false, networkMode: 'always' })

export const workspaceSnapshotKey = ({ sessionIdentity, membershipId, tripId, planId }) => [
  'workspace-snapshot',
  sessionIdentity || null,
  membershipId || null,
  tripId || null,
  planId || null,
]

export const keepNewestWorkspaceRevision = (previous, incoming) => {
  if (!previous) return incoming
  const previousRevision = Number(previous.workspace_revision)
  const incomingRevision = Number(incoming?.workspace_revision)
  if (Number.isFinite(previousRevision) && Number.isFinite(incomingRevision) && incomingRevision < previousRevision) {
    return previous
  }
  if (JSON.stringify(previous) === JSON.stringify(incoming)) return previous
  // Same-revision reads can include approval or booking changes.
  return incoming
}

export const currentPlanDiscoveryMetadata = (currentPlan, tripId) => {
  if (!currentPlan?.plan_id) return null
  return {
    plan_id: currentPlan.plan_id,
    tripId,
    days: (currentPlan.days || []).map(day => ({
      day_index: Number(day.day_index),
      day_date: day.day_date || null,
    })),
    blocked_reason: currentPlan.blocked_reason ?? '',
    needs_refresh: Boolean(currentPlan.needs_refresh),
  }
}

export const retainCurrentPlanDiscoveryMetadata = (previous, incoming) => {
  if (!previous || !incoming) return previous === incoming ? previous : incoming
  if (
    previous.plan_id === incoming.plan_id
    && previous.tripId === incoming.tripId
    && previous.blocked_reason === incoming.blocked_reason
    && previous.needs_refresh === incoming.needs_refresh
    && JSON.stringify(previous.days) === JSON.stringify(incoming.days)
  ) return previous
  return incoming
}

export const currentPlanDiscoveryDue = (now, lastAttemptAt, intervalMs = 15000) => (
  Number(now) - Number(lastAttemptAt || 0) >= intervalMs
)

export const assertWorkspaceWriteOnline = (isOnline = onlineManager.isOnline()) => {
  if (isOnline) return
  const error = new Error('Reconnect to the internet before starting a new itinerary edit.')
  error.code = 'workspace-write-offline'
  error.directEdit = {
    kind: 'offline',
    message: error.message,
    retrySameKey: false,
  }
  throw error
}

export const normalizeWorkspacePlan = (currentPlan, snapshot) => {
  if (!snapshot) return currentPlan
  const byIndex = new Map()
  for (const day of currentPlan?.days || []) byIndex.set(Number(day.day_index), { ...day, items: [] })
  for (const projected of snapshot.projection || []) {
    const item = projected.legacy_item
    if (!item) continue
    const dayIndex = Number(item.day_index) || 1
    if (!byIndex.has(dayIndex)) byIndex.set(dayIndex, { day_index: dayIndex, day_date: projected.day_date, items: [] })
    byIndex.get(dayIndex).items.push({
      ...item,
      time_card_id: projected.time_card_id,
      activity_position: projected.position,
      time_position_key: projected.time_position_key,
    })
  }
  return {
    ...currentPlan,
    plan_id: snapshot.plan_id,
    plan_revision: snapshot.workspace_revision,
    blocked_reason: snapshot.blocked_reason ?? currentPlan?.blocked_reason,
    needs_refresh: snapshot.needs_refresh ?? currentPlan?.needs_refresh,
    workspace: snapshot,
    days: [...byIndex.values()].sort((left, right) => left.day_index - right.day_index),
  }
}

const compareNativeStrings = (left, right) => left < right ? -1 : left > right ? 1 : 0

const byPositionKey = (left, right) => (
  (Number.isFinite(Number(left.preview_position)) && Number.isFinite(Number(right.preview_position))
    ? Number(left.preview_position) - Number(right.preview_position)
    : compareNativeStrings(String(left.position_key ?? ''), String(right.position_key ?? '')))
  || compareNativeStrings(String(left.id), String(right.id))
)

export const resolveLegacyTimeEditCompatibility = (snapshot, timeCardId, activityById) => {
  const projected = (snapshot?.projection || []).find(entry => entry.time_card_id === timeCardId)
  if (!projected?.activity_card_id || !projected.legacy_item) return null
  const activity = activityById.get(projected.activity_card_id)
  if (!activity || activity.timeCardId !== timeCardId) return null
  return activity
}

export const independentWorkspaceLanes = (days, snapshot) => {
  const daysByDate = new Map((days || []).map(day => [day.dayDate, { ...day, timeCards: [], activityCards: [], issues: [] }]))
  const ensureDay = dayDate => {
    if (!daysByDate.has(dayDate)) {
      daysByDate.set(dayDate, {
        id: `day-${dayDate || 'unknown'}`,
        label: 'Day',
        dayDate: dayDate || null,
        date: dayDate || 'Date unavailable',
        title: 'Open day',
        summary: 'No stops yet',
        items: [],
        timeCards: [],
        activityCards: [],
        issues: [],
      })
    }
    return daysByDate.get(dayDate)
  }
  if (!snapshot) return [...daysByDate.values()].map(day => ({ ...day, empty: !day.items?.length }))

  const itemById = new Map((days || []).flatMap(day => day.items || []).map(item => [item.id, item]))
  for (const card of [...(snapshot.time_cards || [])].sort((a, b) => (
    compareNativeStrings(String(a.day_date), String(b.day_date)) || byPositionKey(a, b)
  ))) ensureDay(card.day_date).timeCards.push({
    ...card,
    compatibilityItem: resolveLegacyTimeEditCompatibility(snapshot, card.id, itemById),
  })

  const projectedActivityIds = new Set()
  for (const card of [...(snapshot.activity_cards || [])].sort((a, b) => (
    compareNativeStrings(String(a.day_date), String(b.day_date)) || byPositionKey(a, b)
  ))) {
    projectedActivityIds.add(card.id)
    const day = ensureDay(card.day_date)
    const item = itemById.get(card.id) || {
      id: card.id,
      activityCardId: card.id,
      pending: Boolean(card.pending),
      timeCardId: null,
      kind: 'plan',
      title: card.title || 'Untitled activity',
      localTitle: card.local_title || null,
      place: card.place || '',
      description: null,
      status: card.settledness === 'booked' ? 'Booked' : '',
      locked: false,
      note: '',
      coords: card.lat == null || card.lng == null ? null : [card.lat, card.lng],
      dayDate: card.day_date || null,
      startHour: null,
      durationMin: card.duration_min ?? null,
      pricePerPerson: card.price_per_person ?? null,
      settledness: card.settledness,
      photoUrl: card.photo_url || null,
      tags: card.tags || [],
      isMeal: Boolean(card.is_meal),
      mealType: null,
      itemContentVersion: card.content_version,
      approval: null,
      protection: { protected: false, reason: null },
      permissions: { can_edit: false, can_approve: false, can_request_change: false, can_manage_booking: false },
      booked: card.settledness === 'booked',
    }
    day.activityCards.push({ card, item })
  }

  for (const projected of snapshot.projection || []) {
    if (projected.activity_card_id && projected.legacy_item && !projectedActivityIds.has(projected.activity_card_id)) {
      ensureDay(projected.day_date).activityCards.push({
        card: { id: projected.activity_card_id, day_date: projected.day_date, position_key: String(projected.position ?? '') },
        item: projected.legacy_item,
      })
    }
  }

  const issueLabels = {
    activity_without_time: 'Activity has no paired time card.',
    time_without_activity: 'Time card has no paired activity.',
    duplicate_time_value: 'Another time card has this same time.',
    schedule_overlap: 'This activity overlaps another scheduled activity.',
    schedule_overlap_uncertain: 'Schedule overlap is uncertain because duration is unknown.',
  }
  for (const issue of snapshot.issues || []) {
    const cards = issue.affected_card_ids || []
    const day = ensureDay(issue.day_date)
    day.issues.push(issue)
    for (const card of [...day.timeCards, ...day.activityCards]) {
      const id = card.id || card.card?.id
      if (cards.includes(id)) card.issues = [...(card.issues || []), { ...issue, label: issueLabels[issue.code] || 'Schedule advisory.' }]
    }
  }
  return [...daysByDate.values()].map(day => ({
    ...day,
    timeCards: day.timeCards.sort(byPositionKey),
    activityCards: day.activityCards.sort((a, b) => byPositionKey(a.card, b.card)),
    empty: day.timeCards.length === 0 && day.activityCards.length === 0,
  }))
}

export const workspaceQueryIdentity = ({ hasAccountSession, membershipId }) =>
  `${hasAccountSession ? 'account' : 'membership'}:${membershipId || ''}`

export const fetchWorkspaceSnapshot = ({ requestJson, planId }) => {
  if (!planId) throw new Error('A Plan is required to read its workspace snapshot')
  return requestJson(`/api/plans/${encodeURIComponent(planId)}/workspace`)
}
