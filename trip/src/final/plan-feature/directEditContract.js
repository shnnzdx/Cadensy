/**
 * Pure A1 direct-edit contract helpers.
 *
 * The backend owns whether an edit is legal. These functions only build the
 * typed payload, classify acknowledgements, and decide which plan snapshots
 * are safe to apply. They do not invent policy.
 */

import { itemBlocksDirectEdit, protectionFeedbackLabel } from './a2CollaborationContract.js'

const IDEMPOTENCY_KEY = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/

export const PIXELS_PER_QUARTER_HOUR = 28
export const MAX_DIRECT_EDIT_OPERATIONS = 20
// Compatibility only: the legacy Add Stop API requires a duration. The UI no
// longer exposes this estimate, and existing unknown durations stay unknown.
// The 30-minute value comes from the backend AddPlanItemRequest default.
export const DEFAULT_ADD_DURATION_MIN = 30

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

export function itemMapCoords(item) {
  const coords = item?.coords
  if (!Array.isArray(coords) || coords.length < 2) return null
  if (coords[0] == null || coords[1] == null || coords[0] === '' || coords[1] === '') return null
  const lat = Number(coords[0])
  const lng = Number(coords[1])
  if (!Number.isFinite(lat) || !Number.isFinite(lng)) return null
  return [lat, lng]
}

export function describeNumericFact(value) {
  if (value === null || value === undefined || value === '') return { kind: 'unknown', label: 'Unknown' }
  const amount = Number(value)
  if (!Number.isFinite(amount)) return { kind: 'unknown', label: 'Unknown' }
  if (amount === 0) return { kind: 'zero', label: '0' }
  return { kind: 'known', label: String(amount) }
}

export function planDayIdentity(day) {
  const items = day?.items || []
  const dayDate = day?.day_date || day?.dayDate || null
  return {
    dayDate: typeof dayDate === 'string' && dayDate ? dayDate : null,
    empty: items.length === 0,
    itemCount: items.length,
  }
}

export function addStopAnchors(day) {
  const items = day?.items || []
  if (!items.length) return [{ position: 'empty', afterItem: null, beforeItem: null }]
  const anchors = [{ position: 'before', afterItem: null, beforeItem: items[0] }]
  for (let index = 0; index < items.length - 1; index += 1) {
    anchors.push({ position: 'between', afterItem: items[index], beforeItem: items[index + 1] })
  }
  anchors.push({ position: 'after', afterItem: items[items.length - 1], beforeItem: null })
  return anchors
}

export function suggestedAddStartHour({
  position,
  afterItem,
  beforeItem,
  durationMin = DEFAULT_ADD_DURATION_MIN,
} = {}) {
  const durationHours = (Number(durationMin) || DEFAULT_ADD_DURATION_MIN) / 60
  const fitBeforeMidnight = hour => {
    const snapped = snapQuarterHour(hour)
    if (snapped == null) return 10
    if (snapped + durationHours > 24) {
      return snapQuarterHour(Math.max(0, 24 - durationHours)) ?? 10
    }
    return snapped
  }
  if (position === 'before' && Number.isFinite(Number(beforeItem?.startHour))) {
    return fitBeforeMidnight(Number(beforeItem.startHour) - durationHours)
  }
  if (position === 'after' && Number.isFinite(Number(afterItem?.startHour))) {
    const end = Number(afterItem.startHour) + (Number(afterItem.durationMin) || DEFAULT_ADD_DURATION_MIN) / 60
    return fitBeforeMidnight(end)
  }
  if (position === 'between') {
    const afterEnd = Number(afterItem?.startHour) + (Number(afterItem?.durationMin) || DEFAULT_ADD_DURATION_MIN) / 60
    const beforeStart = Number(beforeItem?.startHour)
    if (Number.isFinite(afterEnd) && Number.isFinite(beforeStart) && beforeStart > afterEnd) {
      return fitBeforeMidnight((afterEnd + beforeStart) / 2)
    }
  }
  return 10
}

function parseManualAddStartHour(startHour) {
  if (typeof startHour === 'string') {
    const text = startHour.trim()
    if (!text) return null
    return hourFromTimeInput(text) ?? canonicalHour(text)
  }
  return canonicalHour(startHour)
}

export function manualAddRequestBody({ title, dayDate, startHour, durationMin } = {}) {
  const trimmed = String(title || '').trim()
  const hour = parseManualAddStartHour(startHour)
  const duration = durationMin == null ? DEFAULT_ADD_DURATION_MIN : Math.round(Number(durationMin))
  if (!trimmed || trimmed.length > 300) return null
  if (!/^\d{4}-\d{2}-\d{2}$/.test(dayDate || '')) return null
  if (hour == null || hour < 0 || hour >= 24) return null
  if (!Number.isFinite(duration) || duration < 1 || duration > 1440) return null
  if (hour + duration / 60 > 24) return null
  return {
    title: trimmed,
    day_date: dayDate,
    start_hour: hour,
    duration_min: duration,
  }
}

export function manualAddAttemptPayload(body) {
  if (!body) return null
  return {
    title: body.title,
    dayDate: body.day_date,
    startHour: body.start_hour,
    durationMin: body.duration_min,
  }
}

export { itemBlocksDirectEdit, itemCanEdit, itemIsProtected } from './a2CollaborationContract.js'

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

export function replacementPatch(candidate) {
  if (!candidate) return null
  const patch = {
    title: candidate.title,
    local_title: candidate.local_title || null,
    place: candidate.place,
  }
  if (candidate.lat !== null && candidate.lat !== undefined) patch.lat = candidate.lat
  if (candidate.lng !== null && candidate.lng !== undefined) patch.lng = candidate.lng
  if (candidate.photo_url) patch.photo_url = candidate.photo_url
  if (candidate.price_per_person !== null && candidate.price_per_person !== undefined) {
    patch.price_per_person = candidate.price_per_person
  }
  if (Array.isArray(candidate.tags) && candidate.tags.length) patch.tags = candidate.tags
  return patch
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

function shiftAttempt(item, { deltaHours = 0, dayDate = null, includeDate = false } = {}) {
  if (!item?.id) return { error: 'missing' }
  const patch = {}
  if (deltaHours) {
    const nextHour = canonicalHour(Number(item.startHour) + Number(deltaHours))
    if (nextHour == null) return { error: 'out_of_range' }
    if (Math.abs(nextHour - Number(item.startHour)) > 0.001) patch.start_hour = nextHour
  }
  if (includeDate) {
    if (!dayDate) return { error: 'missing_day' }
    if (dayDate !== item.dayDate) patch.day_date = dayDate
  }
  if (!Object.keys(patch).length) return { error: 'noop' }
  return { operation: { action: 'update', item_id: item.id, patch } }
}

function collectBatch(attempts, { noopLabel = 'No change' } = {}) {
  const hard = attempts.find(attempt => attempt.error && attempt.error !== 'noop')
  if (hard) {
    const label = hard.error === 'out_of_range'
      ? 'That time is outside the day'
      : hard.error === 'missing_day'
        ? 'This day has no date on the plan'
        : 'Every selected stop has to move together'
    return { type: 'invalid', label, operations: null }
  }
  const operations = attempts.map(attempt => attempt.operation).filter(Boolean)
  if (!operations.length) return { type: 'noop', label: noopLabel, operations: null }
  if (operations.length > MAX_DIRECT_EDIT_OPERATIONS) {
    return {
      type: 'invalid',
      label: `The plan accepts at most ${MAX_DIRECT_EDIT_OPERATIONS} changes at once`,
      operations: null,
    }
  }
  return { operations }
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
  const blocked = [...sources, target].filter(Boolean).find(itemBlocksDirectEdit)
  if (blocked?.pending) return 'Pending decision — the plan stays put if this is blocked'
  if (blocked) return protectionFeedbackLabel(blocked)
  return 'Protected'
}

function withProtection(type, label, operations, sources, target) {
  const blocked = sources.some(itemBlocksDirectEdit) || Boolean(target && itemBlocksDirectEdit(target))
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
  if (moving.length !== sources.length) {
    return { type: 'invalid', label: 'Every selected stop has to move together', operations: null }
  }
  const includeDate = mode === 'combined'
  const dayChanged = Boolean(includeDate && targetDay?.dayDate && targetDay.dayDate !== primary.dayDate)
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
    if (operations.length > MAX_DIRECT_EDIT_OPERATIONS) {
      return { type: 'invalid', label: `The plan accepts at most ${MAX_DIRECT_EDIT_OPERATIONS} changes at once`, operations: null }
    }
    return withProtection('swap', `Swap with ${targetItem.title}`, operations, moving, targetItem)
  }

  if (mode === 'time') {
    const batch = collectBatch(
      moving.map(item => shiftAttempt(item, { deltaHours, includeDate: false })),
      { noopLabel: 'No change' },
    )
    if (batch.type) return batch
    return withProtection('time', `Time → ${clock}`, batch.operations, moving, null)
  }

  if (mode === 'combined') {
    const otherDay = Boolean(targetDay?.id && primary.dayId && targetDay.id !== primary.dayId)
    if ((otherDay || dayChanged) && !targetDay?.dayDate) {
      return { type: 'invalid', label: 'This day has no date on the plan', operations: null }
    }
    const batch = collectBatch(
      moving.map(item => shiftAttempt(item, {
        deltaHours,
        dayDate: dayChanged ? targetDay.dayDate : item.dayDate,
        includeDate: dayChanged,
      })),
      { noopLabel: dayChanged ? 'No change' : 'Same-day move needs a new time' },
    )
    if (batch.type) return batch
    if (dayChanged) {
      const label = deltaHours
        ? `Move to ${targetDay.label} · ${clock}`
        : `Move to ${targetDay.label} · ${formatClock(primary.startHour)}`
      return withProtection('cross-day', label, batch.operations, moving, targetItem)
    }
    return withProtection('combined', `Move to ${clock}`, batch.operations, moving, null)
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
    return ids.map(id => itemsById[id] || null)
  }
  const ids = new Set([primaryId])
  for (const id of selection?.times || []) {
    if ((selection?.activities || []).includes(id)) ids.add(id)
  }
  return [...ids].map(id => itemsById[id] || null)
}

export function classifyAcknowledgement(retainedRevision, ackRevision) {
  if (!Number.isFinite(ackRevision)) return 'refresh'
  if (!Number.isFinite(retainedRevision)) return 'advance'
  if (ackRevision > retainedRevision) return 'advance'
  if (ackRevision < retainedRevision) return 'replay'
  return 'current'
}

export function recordAcknowledgement(epoch, acknowledgement, submittedPlanId, currentTripId) {
  if (acknowledgement?.plan_id && acknowledgement.plan_id !== submittedPlanId) {
    return { epoch, kind: 'ignored' }
  }
  if (!epoch || epoch.tripId !== currentTripId) return { epoch, kind: 'ignored' }
  if (epoch.planId && epoch.planId !== submittedPlanId) return { epoch, kind: 'ignored' }
  const ackRevision = Number(acknowledgement?.plan_revision)
  const kind = classifyAcknowledgement(epoch.revision, ackRevision)
  if (kind === 'advance') {
    return {
      epoch: {
        ...epoch,
        planId: submittedPlanId,
        acknowledgedRevision: ackRevision,
      },
      kind,
    }
  }
  return { epoch, kind }
}

export function appliedSnapshotEpoch(epoch, incoming, requestTripId) {
  const incomingRevision = Number(incoming?.revision)
  const samePlan = Boolean(
    epoch
    && epoch.tripId === requestTripId
    && epoch.planId
    && incoming?.planId
    && epoch.planId === incoming.planId,
  )
  const acknowledged = samePlan && Number.isFinite(epoch?.acknowledgedRevision)
    ? epoch.acknowledgedRevision
    : null
  const nextAcknowledged = Number.isFinite(incomingRevision) && acknowledged != null && incomingRevision >= acknowledged
    ? null
    : acknowledged
  return {
    tripId: requestTripId,
    planId: incoming.planId,
    revision: Number.isFinite(incomingRevision) ? incomingRevision : null,
    acknowledgedRevision: nextAcknowledged,
  }
}

export function snapshotPending(epoch) {
  if (!epoch) return false
  if (!Number.isFinite(epoch.acknowledgedRevision)) return false
  if (!Number.isFinite(epoch.revision)) return true
  return epoch.acknowledgedRevision > epoch.revision
}

export function canSubmitAgainstSnapshot({
  appliedRevision,
  acknowledgedRevision,
  tripId,
  planId,
  attemptTripId,
  attemptPlanId,
}) {
  if (attemptTripId && attemptTripId !== tripId) {
    return { ok: false, reason: 'trip_changed', message: 'This edit belongs to another trip.' }
  }
  if (attemptPlanId && attemptPlanId !== planId) {
    return { ok: false, reason: 'plan_changed', message: 'This edit belongs to another plan.' }
  }
  if (!tripId || !planId || appliedRevision == null) {
    return { ok: false, reason: 'loading', message: 'The plan is still loading.' }
  }
  if (Number.isFinite(acknowledgedRevision) && acknowledgedRevision > appliedRevision) {
    return {
      ok: false,
      reason: 'snapshot_pending',
      message: 'Wait for the latest itinerary to load before editing.',
    }
  }
  return { ok: true }
}

export function createWriteAttempt({
  kind,
  tripId,
  planId,
  membershipId,
  expectedRevision,
  payload,
  idempotencyKey,
}) {
  return {
    kind,
    tripId: tripId || null,
    planId: planId || null,
    membershipId: membershipId || null,
    expectedRevision: Number.isFinite(Number(expectedRevision)) ? Number(expectedRevision) : null,
    payload,
    idempotencyKey: idempotencyKey || createIdempotencyKey(),
    done: false,
  }
}

export function writeAttemptsMatch(left, right) {
  return Boolean(
    left
    && right
    && left.kind === right.kind
    && left.tripId === right.tripId
    && left.planId === right.planId
    && left.expectedRevision === right.expectedRevision
    && JSON.stringify(left.payload) === JSON.stringify(right.payload),
  )
}

export function reuseOrCreateAttempt(current, next) {
  if (current && !current.done && writeAttemptsMatch(current, next)) {
    return { attempt: current, reused: true, blocked: false }
  }
  if (current && !current.done) {
    return { attempt: current, reused: false, blocked: true }
  }
  return {
    attempt: createWriteAttempt(next),
    reused: false,
    blocked: false,
  }
}

export function pendingWriteForWorkspace(pending, { tripId, planId, membershipId } = {}) {
  if (!pending || pending.tripId !== tripId || pending.planId !== planId) return null
  if (membershipId && pending.membershipId && pending.membershipId !== membershipId) return null
  return pending
}

export function seedWorkspaceAttempt(pending, localAttempt, next) {
  const workspacePending = pendingWriteForWorkspace(pending, next)
  if (workspacePending?.status === 'refresh_pending') {
    return { attempt: workspacePending, reused: false, blocked: true, reason: 'snapshot_pending' }
  }
  if (workspacePending?.status === 'unknown') {
    return reuseOrCreateAttempt(workspacePending, next)
  }
  if (pending?.status === 'unknown' && pending.tripId && pending.planId && (pending.tripId !== next.tripId || pending.planId !== next.planId)) {
    return { attempt: pending, reused: false, blocked: true, reason: 'workspace_changed' }
  }
  return reuseOrCreateAttempt(localAttempt, next)
}

export function resolvePendingAfterWrite({ attempt, outcome, refresh, currentTripId, currentPlanId }) {
  if (!attempt) return null
  if (attempt.tripId !== currentTripId || attempt.planId !== currentPlanId) return null
  if (outcome === 'unknown') return { ...attempt, status: 'unknown', done: false }
  if ((outcome === 'committed' || outcome === 'replayed') && (refresh === 'failed' || refresh === 'pending')) {
    return { ...attempt, status: 'refresh_pending', done: true }
  }
  return null
}

export function terminalWriteResult({ attempt, outcome, refresh, failure } = {}) {
  if (!attempt?.idempotencyKey || !outcome) return null
  return {
    idempotencyKey: attempt.idempotencyKey,
    kind: attempt.kind || null,
    tripId: attempt.tripId || null,
    planId: attempt.planId || null,
    membershipId: attempt.membershipId || null,
    expectedRevision: attempt.expectedRevision ?? null,
    payload: attempt.payload,
    outcome,
    refresh: refresh || null,
    failure: failure || null,
  }
}

export function markTerminalRefreshApplied(terminal, { tripId, planId, membershipId } = {}) {
  if (!terminal) return null
  if (terminal.tripId !== tripId || terminal.planId !== planId) return terminal
  if (membershipId && terminal.membershipId && terminal.membershipId !== membershipId) return terminal
  if (terminal.outcome !== 'committed' && terminal.outcome !== 'replayed') return terminal
  if (terminal.refresh !== 'failed' && terminal.refresh !== 'pending') return terminal
  return { ...terminal, refresh: 'applied' }
}

export function summarizeOperations(operations) {
  if (!operations?.length) return 'No change'
  return operations.map(operation => {
    if (operation.action === 'delete') return 'Remove a stop'
    if (operation.action === 'add') return `Add ${operation.title || 'a stop'}`
    const patch = operation.patch || {}
    const bits = []
    if (patch.start_hour != null) bits.push(`time ${formatClock(patch.start_hour)}`)
    if (patch.day_date) bits.push(`date ${patch.day_date}`)
    if (patch.title) bits.push(patch.title)
    if (patch.duration_min) bits.push(`${patch.duration_min} min`)
    if (patch.place && !patch.title) bits.push(patch.place)
    return bits.length ? bits.join(' · ') : 'Update a stop'
  }).join('; ')
}

export function reviewConflictState(conflict, appliedRevision) {
  if (!conflict?.operations?.length) return conflict
  const revision = Number(appliedRevision)
  return {
    ...conflict,
    reviewed: true,
    confirming: false,
    reviewedRevision: Number.isFinite(revision) ? revision : conflict.reviewedRevision ?? null,
    summary: conflict.summary || summarizeOperations(conflict.operations),
  }
}

export function conflictFromStaleAttempt(attempt, failure) {
  const operations = Array.isArray(attempt?.payload) ? attempt.payload : null
  if (!operations?.length) return null
  return {
    message: failure?.refreshFailed
      ? `${failure.message} Refresh the latest itinerary before reapplying.`
      : (failure?.message || 'The plan changed. Review the latest itinerary, then reapply this edit if you still want it.'),
    operations,
    summary: summarizeOperations(operations),
    tripId: attempt.tripId,
    planId: attempt.planId,
    reviewed: false,
    reviewedRevision: null,
    confirming: false,
    refreshFailed: Boolean(failure?.refreshFailed),
  }
}

export function conflictAfterSnapshotAdvance(conflict, appliedRevision) {
  if (!conflict?.reviewedRevision) return conflict
  if (Number(conflict.reviewedRevision) === Number(appliedRevision)) return conflict
  return {
    ...conflict,
    reviewed: false,
    confirming: false,
    message: 'The itinerary changed again. Review the latest itinerary, then reapply if you still want this.',
  }
}

export function reapplyExpectedRevision(conflict) {
  const revision = Number(conflict?.reviewedRevision)
  return Number.isFinite(revision) ? revision : null
}

export function syncLocalAttemptWithPending(pending, localAttempt, workspace) {
  const workspacePending = pendingWriteForWorkspace(pending, workspace)
  if (workspacePending?.status === 'unknown') return workspacePending
  if (!localAttempt || localAttempt.done) return localAttempt
  return { ...localAttempt, done: true }
}

export function localAttemptAfterWrite(attempt, result) {
  if (!attempt) return null
  if (result?.outcome === 'unknown' || result?.failure?.retrySameKey) {
    return { ...attempt, done: false, status: 'unknown' }
  }
  if ((result?.outcome === 'committed' || result?.outcome === 'replayed') && (result.refresh === 'failed' || result.refresh === 'pending')) {
    return { ...attempt, done: true, status: 'refresh_pending' }
  }
  return { ...attempt, done: true }
}

export function canReapplyIntent({
  conflict,
  pending,
  planSnapshotPending,
  appliedRevision,
  tripId,
  planId,
}) {
  if (!conflict?.operations?.length) return { ok: false, reason: 'none' }
  if (!conflict.reviewed) return { ok: false, reason: 'review_required' }
  if (pending?.status === 'unknown') return { ok: false, reason: 'unresolved' }
  if (conflict.tripId && conflict.tripId !== tripId) return { ok: false, reason: 'trip_changed' }
  if (conflict.planId && conflict.planId !== planId) return { ok: false, reason: 'plan_changed' }
  if (pending?.status === 'refresh_pending' || planSnapshotPending || conflict.refreshFailed) {
    return { ok: false, reason: 'refresh_required' }
  }
  if (appliedRevision == null) return { ok: false, reason: 'loading' }
  if (conflict.reviewedRevision == null) return { ok: false, reason: 'review_required' }
  if (Number(appliedRevision) !== Number(conflict.reviewedRevision)) {
    return { ok: false, reason: 'revision_changed' }
  }
  return { ok: true }
}

export function canvasRecoveryAction({ pending, feedback, conflict }) {
  if (pending?.status === 'refresh_pending' || feedback?.tone === 'refresh' || conflict?.refreshFailed) {
    return { type: 'refresh', label: 'Refresh itinerary' }
  }
  if (pending?.status === 'unknown' || feedback?.tone === 'retry') {
    return { type: 'retry', label: 'Retry same edit' }
  }
  return null
}

export function shouldApplyPlanSnapshot({ requestTripId, currentTripId, requestSeq, latestSeq, retained, incoming }) {
  if (!requestTripId || requestTripId !== currentTripId) return false
  if (requestSeq !== latestSeq) return false
  if (!incoming?.planId) return false
  const samePlan = retained
    && retained.tripId === requestTripId
    && retained.planId
    && retained.planId === incoming.planId
  if (!samePlan) return true
  const floorCandidates = [retained.revision, retained.acknowledgedRevision].filter(Number.isFinite)
  if (!floorCandidates.length) return true
  if (!Number.isFinite(incoming.revision)) return false
  return incoming.revision >= Math.max(...floorCandidates)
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
  if (error.status === 409 && code === 'booked_item_delete') {
    return {
      kind: 'protected',
      code,
      message: serverMessage || 'A booked activity cannot be removed. The itinerary and the external reservation stay as they are.',
      retrySameKey: false,
      currentPlanRevision: null,
    }
  }
  if (error.status === 409 && code === 'hard_constraint') {
    const alternative = detail && typeof detail === 'object' && typeof detail.suggested_alternative === 'string'
      ? detail.suggested_alternative.trim()
      : ''
    const baseMessage = serverMessage || 'This edit conflicts with a saved requirement. The plan was not changed.'
    const combinedMessage = alternative && !baseMessage.includes(alternative)
      ? `${baseMessage} ${alternative}`
      : baseMessage
    return {
      kind: 'hard_constraint',
      code,
      category: detail && typeof detail === 'object' ? (detail.category || null) : null,
      suggestedAlternative: alternative || null,
      probingMitigated: Boolean(detail && typeof detail === 'object' && detail.probing_mitigated),
      message: combinedMessage,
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
