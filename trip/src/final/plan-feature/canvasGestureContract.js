/**
 * Pure itinerary-canvas gesture helpers.
 *
 * Pointer cancellation, frozen mutation context, and drop finish decisions
 * stay here so tests can cover concurrent events without mounting React.
 */

export function pointerEndAction(eventType) {
  if (eventType === 'pointerup') return 'commit'
  if (
    eventType === 'pointercancel'
    || eventType === 'lostpointercapture'
    || eventType === 'escape'
    || eventType === 'unmount'
  ) return 'cancel'
  return 'ignore'
}

// Card text remains available for normal selection/copy. Only a dedicated
// handle turns a pointer sequence into a drag; regular card clicks still use
// the existing independent-selection path.
export function pointerGesturePolicy({ isHandle, isInteractive, pointerType }) {
  if (pointerType === 'touch' && !isHandle) return 'ignore'
  if (isInteractive && !isHandle) return 'ignore'
  return isHandle ? 'drag' : 'select'
}

export function identitiesMatch(left, right) {
  return Boolean(
    left
    && right
    && left.tripId
    && right.tripId
    && left.tripId === right.tripId
    && left.planId
    && right.planId
    && left.planId === right.planId,
  )
}

export function workspaceIdentityChanged(previous, next) {
  return Boolean(
    previous
    && next
    && (
      previous.tripId !== next.tripId
      || previous.planId !== next.planId
      || previous.membershipId !== next.membershipId
      || previous.sessionIdentity !== next.sessionIdentity
    ),
  )
}

export function resetWorkspaceEditingState() {
  return {
    selection: { times: [], activities: [] },
    feedback: null,
    conflict: null,
    replaceItemId: null,
    confirmRemoveId: null,
    addStopContext: null,
    attempt: null,
  }
}

export function freezeGestureContext({ tripId, planId, planRevision, selection, itemsById, days }) {
  const frozenDays = {}
  for (const day of days || []) {
    frozenDays[day.id] = {
      id: day.id,
      label: day.label,
      dayDate: day.dayDate || null,
    }
  }
  const frozenItems = {}
  for (const [id, item] of Object.entries(itemsById || {})) {
    frozenItems[id] = { ...item }
  }
  return {
    identity: {
      tripId: tripId || null,
      planId: planId || null,
      planRevision: Number.isFinite(Number(planRevision)) ? Number(planRevision) : null,
    },
    selection: {
      times: [...(selection?.times || [])],
      activities: [...(selection?.activities || [])],
    },
    itemsById: frozenItems,
    daysById: frozenDays,
  }
}

export function dayDateFromDay(day) {
  return day?.dayDate || null
}

export function resolveTargetDay(dayId, frozen, liveDaysById) {
  if (!dayId) return null
  const frozenDay = frozen?.daysById?.[dayId]
  if (frozenDay) {
    return {
      id: frozenDay.id,
      label: frozenDay.label,
      dayDate: dayDateFromDay(frozenDay),
    }
  }
  const live = liveDaysById?.[dayId]
  if (!live) return null
  return {
    id: live.id,
    label: live.label,
    dayDate: dayDateFromDay(live),
  }
}

export function resolveTargetItem(itemId, frozen) {
  if (!itemId || !frozen?.itemsById) return null
  return frozen.itemsById[itemId] || null
}

export function resolveGestureFinish({ action, gesture, drop, liveIdentity }) {
  if (action !== 'commit') {
    return { kind: 'cancel', submit: false }
  }
  if (!gesture?.moved) {
    return { kind: 'select', submit: false }
  }
  const frozenIdentity = gesture.frozen?.identity
  if (!identitiesMatch(frozenIdentity, liveIdentity)) {
    return { kind: 'abandoned', submit: false, reason: 'workspace_changed' }
  }
  if (frozenIdentity.planRevision !== liveIdentity.planRevision) {
    return {
      kind: 'stale',
      submit: false,
      operations: drop?.operations || null,
      frozenRevision: frozenIdentity.planRevision,
      liveRevision: liveIdentity.planRevision,
    }
  }
  if (!drop?.operations?.length) {
    return { kind: 'return', submit: false, drop }
  }
  if (drop.type === 'protected') {
    return {
      kind: 'protected',
      submit: false,
      drop,
      operations: drop.operations,
      label: drop.label,
    }
  }
  return {
    kind: 'submit',
    submit: true,
    operations: drop.operations,
    attempt: {
      kind: 'direct_edit',
      tripId: frozenIdentity.tripId,
      planId: frozenIdentity.planId,
      expectedRevision: frozenIdentity.planRevision,
      payload: drop.operations,
    },
  }
}
