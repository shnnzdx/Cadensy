import { moveActivityCardOperation, moveTimeCardOperation } from './cardOperationContract.js'

export const cardLaneKey = (cardType, dayDate) => `${cardType}:${dayDate || ''}`

export const resolvePreviewSourceDropTarget = ({ rawTarget, source, lastValidTarget }) => {
  if (!rawTarget) return { target: null, lastValidTarget: null, isPreviewSource: false }
  const isPreviewSource = Boolean(
    rawTarget.cardId
    && source?.cardId
    && rawTarget.cardId === source.cardId
    && rawTarget.cardType === source.cardType,
  )
  if (isPreviewSource) {
    return { target: lastValidTarget || null, lastValidTarget: lastValidTarget || null, isPreviewSource: true }
  }
  return { target: rawTarget, lastValidTarget: rawTarget, isPreviewSource: false }
}

const laneCards = (snapshot, cardType, dayDate) => {
  const cards = cardType === 'time' ? snapshot?.time_cards : snapshot?.activity_cards
  return (cards || [])
    .filter(card => card.day_date === dayDate)
    .slice()
    .sort((left, right) => {
      const a = String(left.position_key ?? '')
      const b = String(right.position_key ?? '')
      return a < b ? -1 : a > b ? 1 : 0
    })
}

export const normalizeCardDropTarget = (target, snapshot, source) => {
  if (!target?.dayDate || target.cardType !== source?.cardType) return null
  const lane = laneCards(snapshot, target.cardType, target.dayDate).filter(card => card.id !== source.cardId)
  if (!target.cardId) return { ...target, beforeCardId: null, normalized: true }
  const targetIndex = lane.findIndex(card => card.id === target.cardId)
  if (targetIndex < 0) return null
  const insertionIndex = target.edge === 'bottom' ? targetIndex + 1 : targetIndex
  return { ...target, beforeCardId: lane[insertionIndex]?.id || null, normalized: true }
}

export const cardMoveIsNoop = (snapshot, source, target) => {
  if (!source || !target) return true
  if (source.dayDate !== target.dayDate) return false
  const lane = laneCards(snapshot, source.cardType, source.dayDate)
  const currentIndex = lane.findIndex(card => card.id === source.cardId)
  const withoutSource = lane.filter(card => card.id !== source.cardId)
  const nextIndex = target.beforeCardId ? withoutSource.findIndex(card => card.id === target.beforeCardId) : withoutSource.length
  return currentIndex < 0 || nextIndex < 0 || currentIndex === nextIndex
}

export const createCardMoveOperation = (snapshot, source, rawTarget) => {
  const target = normalizeCardDropTarget(rawTarget, snapshot, source)
  if (!target || cardMoveIsNoop(snapshot, source, target)) return null
  const card = (source.cardType === 'time' ? snapshot?.time_cards : snapshot?.activity_cards)
    ?.find(candidate => candidate.id === source.cardId)
  if (!card || Number(card.card_version) !== Number(source.cardVersion)) return null
  const input = { dayDate: target.dayDate, beforeCardId: target.beforeCardId }
  return source.cardType === 'time'
    ? moveTimeCardOperation(card, input)
    : moveActivityCardOperation(card, input)
}

const withTemporaryPositions = (cards, sourceId, target, sourceDayDate) => {
  const source = cards.find(card => card.id === sourceId)
  if (!source) return cards
  const byAuthoritativeRank = (left, right) => {
    const a = String(left.position_key ?? '')
    const b = String(right.position_key ?? '')
    return a < b ? -1 : a > b ? 1 : 0
  }
  const sourceLane = cards.filter(card => card.day_date === sourceDayDate && card.id !== sourceId).slice().sort(byAuthoritativeRank)
  const targetLane = cards.filter(card => card.day_date === target.dayDate && card.id !== sourceId).slice().sort(byAuthoritativeRank)
  const insertionIndex = target.beforeCardId ? targetLane.findIndex(card => card.id === target.beforeCardId) : targetLane.length
  if (insertionIndex < 0) return cards
  targetLane.splice(insertionIndex, 0, { ...source, day_date: target.dayDate })
  const positions = new Map()
  targetLane.forEach((card, index) => positions.set(card.id, { day_date: target.dayDate, preview_position: index }))
  if (sourceDayDate !== target.dayDate) {
    sourceLane.forEach((card, index) => positions.set(card.id, { day_date: sourceDayDate, preview_position: index }))
  }
  return cards.map(card => positions.has(card.id) ? { ...card, ...positions.get(card.id) } : card)
}

export const previewCardMove = (snapshot, source, rawTarget) => {
  const target = normalizeCardDropTarget(rawTarget, snapshot, source)
  if (!target || cardMoveIsNoop(snapshot, source, target)) return snapshot
  const field = source.cardType === 'time' ? 'time_cards' : 'activity_cards'
  const cards = withTemporaryPositions(snapshot[field] || [], source.cardId, target, source.dayDate)
  if (cards.every((card, index) => card === snapshot[field]?.[index])) return snapshot
  const movedActivity = source.cardType === 'activity'
  const projection = (snapshot.projection || []).map(row => movedActivity && row.activity_card_id === source.cardId
    ? { ...row, day_date: target.dayDate, legacy_item: row.legacy_item ? { ...row.legacy_item, day_date: target.dayDate } : row.legacy_item }
    : row)
  return { ...snapshot, [field]: cards, projection }
}


const containsPoint = (box, x, y) => box && x >= box.left && x < box.right && y >= box.top && y < box.bottom
const center = card => (card.top + card.bottom) / 2

// Layout slots can move as a preview opens space. Map them back to the
// captured slots so FLIP and preview insertion cannot change the intent.
const frozenPointerY = (day, source, y) => {
  // Same-day previews reorder cards in place. Their original boundaries stay
  // fixed even when cards of different heights exchange grid rows.
  if (day.dayDate === source.dayDate || !day.placeholder) {
    return y + (day.gridTop || 0) - (day.layoutGridTop ?? day.gridTop ?? 0)
  }
  const live = [...(day.layoutCards || [])].sort((a, b) => center(a) - center(b))
  const frozen = [...day.cards].sort((a, b) => center(a) - center(b))
  const points = live.flatMap((card, index) => {
    const original = day.dayDate === source.dayDate ? frozen[index] : frozen.find(item => item.id === card.id)
    return original ? [{ live: center(card), frozen: center(original) }] : []
  }).sort((a, b) => a.live - b.live)
  if (!points.length) return y
  if (y <= points[0].live) return y + points[0].frozen - points[0].live
  for (let index = 1; index < points.length; index++) {
    const a = points[index - 1], b = points[index]
    if (y <= b.live && b.live > a.live) return a.frozen + (y - a.live) * (b.frozen - a.frozen) / (b.live - a.live)
  }
  const last = points.at(-1)
  return y + last.frozen - last.live
}

export const logicalDropTarget = ({ days, source, x, y, previous, hysteresis = 8 }) => {
  const day = days.find(entry => entry.regions?.some(region => containsPoint(region, x, y)))
  if (!day) return null
  if (containsPoint(day.placeholder, x, y) && previous?.dayDate === day.dayDate) return previous
  const pointerY = frozenPointerY(day, source, y)
  const cards = day.cards.filter(card => card.id !== source.cardId)
  const centers = cards.map(center)
  let index = centers.findIndex(value => pointerY < value)
  if (index < 0) index = cards.length
  if (previous?.dayDate === day.dayDate) {
    const old = previous.index
    if (index > old && pointerY < centers[old] + hysteresis) index = old
    if (index < old && pointerY > centers[old - 1] - hysteresis) index = old
  }
  const next = cards[index]
  const last = cards.at(-1)
  return {
    dayDate: day.dayDate,
    index,
    target: next ? { cardType: source.cardType, dayDate: day.dayDate, cardId: next.id, edge: 'top' }
      : last ? { cardType: source.cardType, dayDate: day.dayDate, cardId: last.id, edge: 'bottom' }
      : { cardType: source.cardType, dayDate: day.dayDate, cardId: null },
  }
}

export const dragLaneSignature = (snapshot, cardType) => JSON.stringify(
  (cardType === 'time' ? snapshot?.time_cards || [] : snapshot?.activity_cards || [])
    .map(card => [card.id, card.day_date, card.position_key, card.card_version])
    .sort((a, b) => String(a[0]).localeCompare(String(b[0]))),
)
