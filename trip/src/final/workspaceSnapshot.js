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
  // Same-revision reads can include approval or booking changes.
  return incoming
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

export const workspaceQueryIdentity = ({ hasAccountSession, membershipId }) =>
  `${hasAccountSession ? 'account' : 'membership'}:${membershipId || ''}`

export const fetchWorkspaceSnapshot = ({ requestJson, planId }) => {
  if (!planId) throw new Error('A Plan is required to read its workspace snapshot')
  return requestJson(`/api/plans/${encodeURIComponent(planId)}/workspace`)
}
