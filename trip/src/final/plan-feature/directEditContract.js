/**
 * Pure A1 direct-edit contract helpers.
 *
 * The backend owns whether an edit is legal. These functions only build the
 * typed payload, classify acknowledgements, and decide which plan snapshots
 * are safe to apply. They do not invent policy.
 */

const IDEMPOTENCY_KEY = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/

export const PIXELS_PER_QUARTER_HOUR = 28

export function createIdempotencyKey() {
  const uuid = globalThis.crypto?.randomUUID?.()
  if (uuid && IDEMPOTENCY_KEY.test(uuid)) return uuid
  const fallback = `edit${Date.now().toString(36)}${Math.random().toString(36).slice(2, 12)}`
  return fallback.slice(0, 128)
}

export function isIdempotencyKey(value) {
  return typeof value === 'string' && IDEMPOTENCY_KEY.test(value)
}

export function canonicalHour(value) {
  const hour = Number(value)
  if (!Number.isFinite(hour)) return null
  const rounded = Math.round(hour * 100) / 100
  if (rounded < 0 || rounded > 24) return null
  return rounded
}

export function snapQuarterHour(value) {
  const hour = Number(value)
  if (!Number.isFinite(hour)) return null
  const snapped = Math.round(hour * 4) / 4
  return canonicalHour(Math.min(23.75, Math.max(0, snapped)))
}

export function hourFromDragDelta(startHour, deltaY, pixelsPerQuarter = PIXELS_PER_QUARTER_HOUR) {
  const origin = canonicalHour(startHour)
  if (origin == null) return null
  const steps = Math.round(Number(deltaY) / pixelsPerQuarter)
  if (!steps) return origin
  return snapQuarterHour(origin + steps * 0.25)
}

export function formatClock(value) {
  const hour = canonicalHour(value)
  if (hour == null) return '—'
  const whole = Math.floor(hour)
  const minutes = Math.round((hour - whole) * 60)
  const suffix = whole >= 12 ? 'PM' : 'AM'
  return `${whole % 12 || 12}:${String(minutes).padStart(2, '0')} ${suffix}`
}

export function hourFromTimeInput(value) {
  const match = /^(\d{2}):(\d{2})$/.exec(value || '')
  if (!match) return null
  return canonicalHour(Number(match[1]) + Number(match[2]) / 60)
}

export function timeInputFromHour(value) {
  const hour = canonicalHour(value)
  if (hour == null) return ''
  const whole = Math.floor(hour)
  const minutes = Math.round((hour - whole) * 60)
  return `${String(whole).padStart(2, '0')}:${String(minutes).padStart(2, '0')}`
}

const isProtectedItem = item => item?.settledness === 'booked' || item?.settledness === 'settled'

export function buildTimeOperation(item, startHour) {
  const next = canonicalHour(startHour)
  if (!item?.id || next == null) return null
  if (Math.abs(next - Number(item.startHour)) < 0.001) return null
  return { action: 'update', item_id: item.id, patch: { start_hour: next } }
}

export function buildDurationOperation(item, minutes) {
  const next = Math.round(Number(minutes))
  if (!item?.id || !Number.isFinite(next) || next <= 0) return null
  if (next === Number(item.durationMin)) return null
  return { action: 'update', item_id: item.id, patch: { duration_min: next } }
}

export function buildDateOperation(item, dayDate) {
  if (!item?.id || !/^\d{4}-\d{2}-\d{2}$/.test(dayDate || '')) return null
  if (dayDate === item.dayDate) return null
  return { action: 'update', item_id: item.id, patch: { day_date: dayDate } }
}

export function buildDeleteOperation(item) {
  if (!item?.id) return null
  return { action: 'delete', item_id: item.id }
}

export function replaceOperation(itemId, patch) {
  if (!itemId || !patch) return null
  const allowed = ['title', 'local_title', 'place', 'start_hour', 'day_date', 'duration_min', 'price_per_person', 'lat', 'lng', 'photo_url', 'tags']
  const next = {}
  for (const key of allowed) {
    if (Object.prototype.hasOwnProperty.call(patch, key) && patch[key] !== undefined) next[key] = patch[key]
  }
  if (!next.title || !next.place) return null
  return { action: 'update', item_id: itemId, patch: next }
}

function shiftOperation(item, deltaHours, dayDate) {
  const patch = {}
  const nextHour = canonicalHour(Number(item.startHour) + Number(deltaHours || 0))
  if (nextHour != null && Math.abs(nextHour - Number(item.startHour)) > 0.001) patch.start_hour = nextHour
  if (dayDate && dayDate !== item.dayDate) patch.day_date = dayDate
  if (!Object.keys(patch).length) return null
  return { action: 'update', item_id: item.id, patch }
}

export function swapOperations(source, target) {
  if (!source?.id || !target?.id || source.id === target.id) return null
  const sourcePatch = {}
  const targetPatch = {}
  const sourceHour = canonicalHour(source.startHour)
  const targetHour = canonicalHour(target.startHour)
  if (sourceHour == null || targetHour == null) return null
  if (Math.abs(sourceHour - targetHour) > 0.001) {
    sourcePatch.start_hour = targetHour
    targetPatch.start_hour = sourceHour
  }
  if (source.dayDate && target.dayDate && source.dayDate !== target.dayDate) {
    sourcePatch.day_date = target.dayDate
    targetPatch.day_date = source.dayDate
  }
  if (!Object.keys(sourcePatch).length || !Object.keys(targetPatch).length) return null
  return [
    { action: 'update', item_id: source.id, patch: sourcePatch },
    { action: 'update', item_id: target.id, patch: targetPatch },
  ]
}

function protectionLabel(sources, target) {
  const booked = [...sources, target].filter(Boolean).find(item => item.settledness === 'booked')
  const settled = [...sources, target].filter(Boolean).find(item => item.settledness === 'settled')
  if (booked) return 'Booked — this edit will be rejected and the plan stays put'
  if (settled) return 'Confirmed — this edit will be rejected and the plan stays put'
  if (sources.some(item => item.pending) || target?.pending) return 'Pending decision — the plan stays put if this is blocked'
  return 'Protected'
}

function withProtection(type, label, operations, sources, target) {
  const blocked = sources.some(item => isProtectedItem(item) || item.pending) || (target && (isProtectedItem(target) || target.pending))
  if (blocked && operations?.length) {
    return { type: 'protected', label: protectionLabel(sources, target), operations }
  }
  return { type, label, operations }
}

export function describeDrop({ mode, sources = [], primary, targetItem = null, targetDay = null, deltaHours = 0 }) {
  const moving = sources.filter(Boolean)
  if (!primary || !moving.length) {
    return { type: 'invalid', label: 'Nothing to move', operations: null }
  }
  const dayChanged = Boolean(targetDay?.dayDate && targetDay.dayDate !== primary.dayDate)
  const dayDate = dayChanged ? targetDay.dayDate : null
  const clock = formatClock(canonicalHour(Number(primary.startHour) + Number(deltaHours || 0)))

  if (mode === 'activity') {
    if (moving.length !== 1) {
      return { type: 'invalid', label: 'Select one activity to swap, or select its time to move several', operations: null }
    }
    if (!targetItem || targetItem.id === primary.id) {
      return { type: 'invalid', label: 'Drop on another activity to swap. Select the time too if you want to move it.', operations: null }
    }
    const operations = swapOperations(primary, targetItem)
    if (!operations) return { type: 'noop', label: 'No change', operations: null }
    const label = dayChanged || targetItem.dayDate !== primary.dayDate
      ? `Swap with ${targetItem.title}`
      : `Swap with ${targetItem.title}`
    return withProtection('swap', label, operations, moving, targetItem)
  }

  if (mode === 'time' || mode === 'combined') {
    const operations = moving.map(item => shiftOperation(item, deltaHours, dayDate)).filter(Boolean)
    if (!operations.length) {
      const label = mode === 'combined' && !dayChanged
        ? 'Same-day move needs a new time'
        : 'No change'
      return { type: 'noop', label, operations: null }
    }
    if (dayChanged) {
      const label = deltaHours
        ? `Move to ${targetDay.label} · ${clock}`
        : `Move to ${targetDay.label} · ${formatClock(primary.startHour)}`
      return withProtection('cross-day', label, operations, moving, targetItem)
    }
    const type = mode === 'combined' ? 'combined' : 'time'
    const label = mode === 'combined' ? `Move to ${clock}` : `Time → ${clock}`
    return withProtection(type, label, operations, moving, null)
  }

  return { type: 'invalid', label: 'That gesture is not a direct edit', operations: null }
}

export function dragModeFor(selection, itemId, blockType) {
  const times = selection?.times || []
  const activities = selection?.activities || []
  const timeSelected = times.includes(itemId)
  const activitySelected = activities.includes(itemId)
  if (blockType === 'time' && timeSelected && activitySelected) return 'combined'
  if (blockType === 'activity' && timeSelected && activitySelected) return 'combined'
  if (blockType === 'time') return 'time'
  if (blockType === 'activity') return 'activity'
  return null
}

export function dragSources(mode, selection, itemsById, primaryId) {
  const primary = itemsById[primaryId]
  if (!primary) return []
  if (mode === 'activity') return [primary]
  if (mode === 'time') {
    const ids = selection?.times?.includes(primaryId) ? selection.times : [primaryId]
    return ids.map(id => itemsById[id]).filter(Boolean)
  }
  const ids = new Set([primaryId])
  for (const id of selection?.times || []) {
    if ((selection?.activities || []).includes(id)) ids.add(id)
  }
  return [...ids].map(id => itemsById[id]).filter(Boolean)
}

export function classifyAcknowledgement(retainedRevision, ackRevision) {
  if (!Number.isFinite(ackRevision)) return 'refresh'
  if (!Number.isFinite(retainedRevision)) return 'advance'
  if (ackRevision > retainedRevision) return 'advance'
  if (ackRevision < retainedRevision) return 'replay'
  return 'current'
}

export function shouldApplyPlanSnapshot({ requestTripId, currentTripId, requestSeq, latestSeq, retained, incoming }) {
  if (!requestTripId || requestTripId !== currentTripId) return false
  if (requestSeq !== latestSeq) return false
  if (!incoming?.planId) return false
  const samePlan = retained
    && retained.tripId === requestTripId
    && retained.planId
    && retained.planId === incoming.planId
  if (!samePlan || !Number.isFinite(retained.revision)) return true
  if (!Number.isFinite(incoming.revision)) return false
  return incoming.revision >= retained.revision
}

export function interpretDirectEditError(error) {
  const detail = error?.body?.detail
  const code = detail && typeof detail === 'object' ? detail.code || null : null
  const serverMessage = detail && typeof detail === 'object'
    ? (typeof detail.message === 'string' ? detail.message : '')
    : (typeof detail === 'string' ? detail : '')
  if (!error || !error.status) {
    return {
      kind: 'unknown',
      code: 'network',
      message: 'The edit may not have reached the plan. Retry sends the same request.',
      retrySameKey: true,
      currentPlanRevision: null,
    }
  }
  if (error.status === 409 && code === 'stale_plan_revision') {
    return {
      kind: 'stale',
      code,
      message: 'The plan changed. Review the latest itinerary, then reapply this edit if you still want it.',
      retrySameKey: false,
      currentPlanRevision: detail.current_plan_revision ?? null,
    }
  }
  if (error.status === 409 && code === 'schedule_conflict') {
    return {
      kind: 'schedule_conflict',
      code,
      message: serverMessage || 'That time overlaps another stop. Adjust it and try again.',
      retrySameKey: false,
      currentPlanRevision: null,
    }
  }
  if (error.status === 409 && code === 'protected_item') {
    return {
      kind: 'protected',
      code,
      message: serverMessage || 'This stop is protected, so the plan was not changed.',
      retrySameKey: false,
      currentPlanRevision: null,
    }
  }
  if (error.status === 409 && code === 'hard_constraint') {
    return {
      kind: 'hard_constraint',
      code,
      message: serverMessage || 'This edit conflicts with a saved requirement. The plan was not changed.',
      retrySameKey: false,
      currentPlanRevision: null,
    }
  }
  if (error.status === 409 && code === 'pending_decision') {
    return {
      kind: 'pending_decision',
      code,
      message: serverMessage || 'This stop has a pending decision. The plan was not changed.',
      retrySameKey: false,
      currentPlanRevision: null,
    }
  }
  if (error.status === 409 && code === 'idempotency_key_conflict') {
    return {
      kind: 'idempotency_conflict',
      code,
      message: 'This retry did not match the original edit. Start the edit again.',
      retrySameKey: false,
      currentPlanRevision: null,
    }
  }
  if (error.status === 422) {
    return {
      kind: 'invalid',
      code: code || 'invalid_direct_edit',
      message: serverMessage || 'That edit is not valid for this trip.',
      retrySameKey: false,
      currentPlanRevision: null,
    }
  }
  if (error.status === 428) {
    return {
      kind: 'protocol',
      code: 'missing_header',
      message: serverMessage || 'The edit is missing its revision header.',
      retrySameKey: false,
      currentPlanRevision: null,
    }
  }
  if (error.status === 404) {
    return {
      kind: 'rejected',
      code: 'not_found',
      message: 'That stop is no longer on the plan.',
      retrySameKey: false,
      currentPlanRevision: null,
    }
  }
  if (error.status === 408 || error.status === 429 || error.status >= 500) {
    return {
      kind: 'unknown',
      code: 'unconfirmed',
      message: 'The plan did not confirm this edit. Retry sends the same request.',
      retrySameKey: true,
      currentPlanRevision: null,
    }
  }
  return {
    kind: 'rejected',
    code: code || 'error',
    message: serverMessage || 'The edit was not saved.',
    retrySameKey: false,
    currentPlanRevision: null,
  }
}

export function rectsIntersect(a, b) {
  if (!a || !b) return false
  return a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top
}
