import { createIdempotencyKey } from './directEditContract.js'

const DAY_DATE = /^\d{4}-\d{2}-\d{2}$/
const compareNativeStrings = (left, right) => left < right ? -1 : left > right ? 1 : 0

const cardReference = (card, cardType) => {
  if (card?.pending || String(card?.id || '').startsWith('pending:')) {
    throw new TypeError(`A pending ${cardType} must finish saving before it can be changed.`)
  }
  if (!card?.id || !Number.isInteger(Number(card.card_version)) || Number(card.card_version) < 1) {
    throw new TypeError(`A ${cardType} operation needs a card id and positive card version.`)
  }
  return {
    card_id: String(card.id),
    expected_version: Number(card.card_version),
  }
}

const dateValue = value => {
  if (typeof value !== 'string' || !DAY_DATE.test(value)) {
    throw new TypeError('A card operation needs a YYYY-MM-DD date.')
  }
  return value
}

const anchorValue = value => {
  if (value != null && (typeof value !== 'string' || !value)) {
    throw new TypeError('A card insertion anchor must be a card id or null.')
  }
  if (String(value || '').startsWith('pending:')) {
    throw new TypeError('A pending card cannot be used as an insertion anchor.')
  }
  return value ?? null
}

const freezeDeep = value => {
  if (value && typeof value === 'object' && !Object.isFrozen(value)) {
    Object.freeze(value)
    Object.values(value).forEach(freezeDeep)
  }
  return value
}

export const createTimeCardOperation = ({ dayDate, timeValue, beforeCardId = null }) => {
  const time = Number(timeValue)
  if (!Number.isFinite(time) || time < 0 || time >= 24) {
    throw new TypeError('A TimeCard value must be between 00:00 and 23:59.')
  }
  return {
    action: 'create_time_card',
    day_date: dateValue(dayDate),
    time_value: Math.round(time * 100) / 100,
    before_card_id: anchorValue(beforeCardId),
  }
}

export const updateTimeCardOperation = (card, timeValue) => {
  const time = Number(timeValue)
  if (!Number.isFinite(time) || time < 0 || time >= 24) {
    throw new TypeError('A TimeCard value must be between 00:00 and 23:59.')
  }
  if (card?.time_value != null && Math.abs(time - Number(card.time_value)) < 0.001) return null
  return {
    action: 'update_time_card',
    ...cardReference(card, 'TimeCard'),
    patch: { time_value: Math.round(time * 100) / 100 },
  }
}

export const moveTimeCardOperation = (card, { dayDate, beforeCardId = null }) => ({
  action: 'move_time_card',
  ...cardReference(card, 'TimeCard'),
  day_date: dateValue(dayDate),
  before_card_id: anchorValue(beforeCardId),
})

export const deleteTimeCardOperation = card => ({
  action: 'delete_time_card',
  ...cardReference(card, 'TimeCard'),
})

export const createActivityCardOperation = ({ dayDate, title, place, beforeCardId = null }) => {
  const normalizedTitle = String(title || '').trim()
  const normalizedPlace = String(place ?? normalizedTitle).trim()
  if (!normalizedTitle || normalizedTitle.length > 300 || !normalizedPlace || normalizedPlace.length > 500) {
    throw new TypeError('An ActivityCard needs a title and place within the supported limits.')
  }
  return {
    action: 'create_activity_card',
    day_date: dateValue(dayDate),
    title: normalizedTitle,
    place: normalizedPlace,
    before_card_id: anchorValue(beforeCardId),
  }
}

export const replaceActivityCardOperation = (card, patch) => {
  if (!patch || typeof patch !== 'object' || Array.isArray(patch) || !Object.keys(patch).length) return null
  return {
    action: 'replace_activity_card',
    ...cardReference(card, 'ActivityCard'),
    patch: structuredClone(patch),
  }
}

export const moveActivityCardOperation = (card, { dayDate, beforeCardId = null }) => ({
  action: 'move_activity_card',
  ...cardReference(card, 'ActivityCard'),
  day_date: dateValue(dayDate),
  before_card_id: anchorValue(beforeCardId),
})

export const deleteActivityCardOperation = card => ({
  action: 'delete_activity_card',
  ...cardReference(card, 'ActivityCard'),
})

export const createCardOperationAttempt = ({
  operations,
  idempotencyKey = createIdempotencyKey(),
  sessionIdentity,
  membershipId,
  tripId,
  planId,
  dependencies = [],
}) => {
  if (!Array.isArray(operations) || operations.length < 1 || operations.length > 50) {
    throw new TypeError('A card operation attempt must contain 1 to 50 commands.')
  }
  if (!sessionIdentity || !membershipId || !tripId || !planId) {
    throw new TypeError('A card operation attempt needs its complete workspace identity.')
  }
  if (!/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(idempotencyKey)) {
    throw new TypeError('The card operation idempotency key is invalid.')
  }
  const payload = freezeDeep(structuredClone(operations))
  return Object.freeze({
    id: idempotencyKey,
    sessionIdentity,
    membershipId,
    tripId,
    planId,
    payload,
    idempotencyKey,
    dependencies: Object.freeze([...dependencies]),
    status: 'queued',
    acknowledgedRevision: null,
    createdAt: Date.now(),
  })
}

export const classifyCardOperationError = error => {
  const status = Number(error?.status)
  const body = error?.body || {}
  const detail = body.detail && typeof body.detail === 'object' ? body.detail : {}
  const code = detail.code || body.code || error?.code || null
  if (!Number.isFinite(status) || status === 0 || status >= 500) {
    return { kind: 'unknown', code, retrySameKey: true, message: error?.message || 'The server response was not received.' }
  }
  if (status === 409 && code === 'stale_card_version') {
    return {
      kind: 'conflict',
      code,
      retrySameKey: false,
      currentVersion: detail.current_version ?? null,
      message: detail.message || 'This card changed elsewhere. Review the latest card before reapplying your edit.',
    }
  }
  if (status === 409 && code === 'idempotency_conflict') {
    return { kind: 'idempotency_conflict', code, retrySameKey: false, message: detail.message || 'This request key belongs to another operation.' }
  }
  if (status === 409 && code === 'stale_time_card_version') {
    return {
      kind: 'conflict',
      code,
      retrySameKey: false,
      currentVersion: detail.current_version ?? null,
      message: detail.message || 'This time card changed elsewhere. Review the latest card before reapplying your edit.',
    }
  }
  if (status === 403 || code === 'protected_item') {
    return { kind: 'protected', code, retrySameKey: false, message: detail.message || 'This activity is protected and cannot be changed with this operation.' }
  }
  if (status === 404) {
    return { kind: 'missing', code: code || 'card_not_found', retrySameKey: false, message: detail.message || 'This card or its insertion point no longer exists.' }
  }
  if (status === 422) {
    return { kind: 'invalid', code: code || 'invalid_card_operation', retrySameKey: false, message: detail.message || error?.message || 'The server rejected this card operation.' }
  }
  return { kind: 'rejected', code, retrySameKey: false, message: detail.message || error?.message || 'The server rejected this card operation.' }
}

export const sendCardOperationAttempt = ({ requestJson, attempt }) => {
  if (typeof requestJson !== 'function' || !attempt?.planId || !attempt?.payload?.length || !attempt?.idempotencyKey) {
    throw new TypeError('A complete card operation attempt and request transport are required.')
  }
  return requestJson(`/api/plans/${encodeURIComponent(attempt.planId)}/card-operations`, {
    method: 'POST',
    headers: { 'Idempotency-Key': attempt.idempotencyKey },
    body: JSON.stringify({ operations: attempt.payload }),
  })
}

export const cardOperationOverlay = (snapshot, attempts, scope = {}) => {
  if (!snapshot || !attempts?.length) return snapshot
  let projected = { ...snapshot }
  let changed = false
  const setCards = (field, update) => {
    if (!changed) changed = true
    projected[field] = update(projected[field] || [])
  }
  const reindexLane = (cards, dayDate, movingId, beforeCardId) => {
    const lane = cards.filter(card => card.day_date === dayDate && card.id !== movingId)
      .slice().sort((left, right) => compareNativeStrings(String(left.position_key ?? ''), String(right.position_key ?? '')))
    const moving = cards.find(card => card.id === movingId)
    if (!moving) return cards
    const index = beforeCardId ? lane.findIndex(card => card.id === beforeCardId) : lane.length
    if (index < 0) return cards
    lane.splice(index, 0, { ...moving, day_date: dayDate })
    const positions = new Map(lane.map((card, position) => [card.id, position]))
    return cards.map(card => positions.has(card.id)
      ? { ...card, day_date: card.id === movingId ? dayDate : card.day_date, preview_position: positions.get(card.id) }
      : card)
  }
  for (const attempt of attempts) {
    if (attempt.planId !== snapshot.plan_id || ['rejected', 'conflicted', 'confirmed', 'discarded', 'recovery_expired'].includes(attempt.status)) continue
    if (attempt.status === 'acknowledged' && attempt.acknowledgedRevision != null
      && Number.isFinite(Number(attempt.acknowledgedRevision))
      && Number(snapshot.workspace_revision) >= Number(attempt.acknowledgedRevision)) continue
    if (scope.sessionIdentity && attempt.sessionIdentity !== scope.sessionIdentity) continue
    if (scope.membershipId && attempt.membershipId !== scope.membershipId) continue
    if (scope.tripId && attempt.tripId !== scope.tripId) continue
    for (const [operationIndex, operation] of (attempt.payload || []).entries()) {
      if (operation.action === 'update_time_card') {
        setCards('time_cards', cards => cards.map(card => card.id === operation.card_id
          ? { ...card, time_value: operation.patch.time_value }
          : card))
        projected.projection = (projected.projection || []).map(row => row.time_card_id === operation.card_id
          ? { ...row, legacy_item: row.legacy_item ? { ...row.legacy_item, start_hour: operation.patch.time_value } : row.legacy_item }
          : row)
      } else if (operation.action === 'move_time_card' || operation.action === 'move_activity_card') {
        const field = operation.action === 'move_time_card' ? 'time_cards' : 'activity_cards'
        const moving = (projected[field] || []).find(card => card.id === operation.card_id)
        const oldDate = moving?.day_date
        setCards(field, cards => reindexLane(cards, operation.day_date, operation.card_id, operation.before_card_id))
        if (field === 'activity_cards') projected.projection = (projected.projection || []).map(row => row.activity_card_id === operation.card_id
          ? { ...row, day_date: operation.day_date, legacy_item: row.legacy_item ? { ...row.legacy_item, day_date: operation.day_date } : row.legacy_item }
          : row)
        if (oldDate && oldDate !== operation.day_date) projected.issues = (projected.issues || []).filter(issue => issue.day_date !== oldDate || !(issue.affected_card_ids || []).includes(operation.card_id))
      } else if (operation.action === 'create_time_card' || operation.action === 'create_activity_card') {
        const isTime = operation.action === 'create_time_card'
        const field = isTime ? 'time_cards' : 'activity_cards'
        const result = attempt.acknowledgement?.results?.[operationIndex]
        const acknowledgedId = result?.action === operation.action && result?.card_id ? String(result.card_id) : null
        if (acknowledgedId && (projected[field] || []).some(card => String(card.id) === acknowledgedId)) continue
        if (attempt.baseRevision != null && Number.isFinite(Number(attempt.baseRevision))
          && Number(snapshot.workspace_revision) > Number(attempt.baseRevision)) {
          projected.pendingCardCreations = [...(projected.pendingCardCreations || []), { operationId: attempt.id, action: operation.action }]
          changed = true
          continue
        }
        const id = acknowledgedId || `pending:${attempt.id}:${isTime ? 'time' : 'activity'}`
        const card = isTime
          ? { id, day_date: operation.day_date, time_value: operation.time_value, position_key: '', card_version: 1, pending: true }
          : { id, day_date: operation.day_date, title: operation.title, place: operation.place, position_key: '', card_version: 1, content_version: 1, duration_min: null, pending: true }
        const current = projected[field] || []
        const dayEntries = current.filter(entry => entry.day_date === operation.day_date)
          .slice().sort((left, right) => compareNativeStrings(String(left.position_key ?? ''), String(right.position_key ?? '')))
        const before = operation.before_card_id ? dayEntries.findIndex(entry => entry.id === operation.before_card_id) : -1
        const dayPosition = before >= 0 ? before : dayEntries.length
        const ordered = dayEntries.slice()
        ordered.splice(dayPosition, 0, card)
        const ids = new Set(ordered.map(entry => entry.id))
        const positioned = ordered.map((entry, position) => ({ ...entry, preview_position: position }))
        setCards(field, cards => [...cards.filter(entry => !ids.has(entry.id)), ...positioned])
        if (!isTime) projected.projection = [...(projected.projection || []), { activity_card_id: id, time_card_id: null, day_date: operation.day_date, position: card.position_key, legacy_item: null }]
      } else if (operation.action === 'delete_time_card' || operation.action === 'delete_activity_card') {
        const isTime = operation.action === 'delete_time_card'
        const field = isTime ? 'time_cards' : 'activity_cards'
        setCards(field, cards => cards.filter(card => card.id !== operation.card_id))
        if (!isTime) projected.projection = (projected.projection || []).filter(row => row.activity_card_id !== operation.card_id)
      } else if (operation.action === 'replace_activity_card') {
        setCards('activity_cards', cards => cards.map(card => card.id === operation.card_id ? { ...card, ...operation.patch } : card))
        projected.projection = (projected.projection || []).map(row => row.activity_card_id === operation.card_id && row.legacy_item
          ? { ...row, legacy_item: { ...row.legacy_item, ...operation.patch } }
          : row)
      }
    }
  }
  return changed ? projected : snapshot
}
