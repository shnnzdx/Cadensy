const sizeSpec = Object.freeze({
  small: { days: 3, activities: 20, times: 16 },
  typical: { days: 5, activities: 50, times: 40 },
  stress: { days: 10, activities: 150, times: 120 },
})

const titles = [
  ['Harbor Museum', 'North Pier Gallery', 'Old Town Market', 'Cedar Park Walk', 'Riverside Lunch', 'Lantern House'],
  ['Canal History Museum', 'Garden Courtyard & Conservatory', 'Stone Arch Lookout', 'Market Hall', 'Long lunch at the riverside terrace', 'Harbor ferry'],
]

const datesFrom = (count, start = '2026-09-10') => {
  const base = new Date(`${start}T12:00:00Z`)
  return Array.from({ length: count }, (_, index) => {
    const date = new Date(base)
    date.setUTCDate(base.getUTCDate() + index)
    return date.toISOString().slice(0, 10)
  })
}

const pad = value => String(value).padStart(3, '0')

export function createFixture(size = 'small') {
  const spec = sizeSpec[size] || sizeSpec.small
  const dates = datesFrom(spec.days)
  const days = dates.map((date, index) => ({ date, index, label: `Day ${String(index + 1).padStart(2, '0')}` }))
  const activeDays = Math.max(1, days.length - 1)
  const activitiesPerDay = Math.ceil(spec.activities / activeDays)
  const activities = []
  for (let index = 0; index < spec.activities; index += 1) {
    const dayIndex = Math.min(activeDays - 1, Math.floor(index / activitiesPerDay))
    const long = index % 7 === 2
    const protectedActivity = index === Math.min(4, spec.activities - 1)
    activities.push({
      id: `activity-${pad(index + 1)}`,
      cardType: 'activity',
      version: 1,
      order: index % activitiesPerDay,
      dayDate: dates[dayIndex],
      title: long ? 'A longer stop with a quiet courtyard, local exhibits, and time to explore at your own pace' : titles[index % 2][index % titles[index % 2].length],
      place: index % 2 ? '18 River Walk, Old Town' : 'North District, near the harbor',
      durationMin: index % 4 === 0 ? null : 45 + (index % 4) * 15,
      protected: protectedActivity,
      booked: protectedActivity,
      paired: index % 5 !== 3,
      image: index % 11 === 3,
      note: index % 9 === 5 ? 'Arrive a little early; tickets are held at the side entrance.' : '',
      advisory: index % 13 === 6 ? 'Schedule overlap advisory' : '',
    })
  }

  const times = []
  for (let index = 0; index < spec.times; index += 1) {
    const dayIndex = Math.min(activeDays - 1, Math.floor(index / Math.ceil(spec.times / activeDays)))
    times.push({
      id: `time-${pad(index + 1)}`,
      cardType: 'time',
      version: 1,
      order: index % Math.ceil(spec.times / activeDays),
      dayDate: dates[dayIndex],
      timeValue: index % 5 === 3 ? 11 : 8 + (index % 10) * 0.75,
      paired: index % 5 !== 4,
      advisory: index % 8 === 2 ? 'Duplicate time advisory' : '',
    })
  }

  return { days, cards: [...times, ...activities], size }
}

export const sortedLane = (cards, dayDate, cardType) => cards
  .filter(card => card.dayDate === dayDate && card.cardType === cardType)
  .sort((left, right) => left.order - right.order || left.id.localeCompare(right.id))

export function movePreview(cards, { cardId, cardType, targetDayDate, beforeCardId }) {
  const source = cards.find(card => card.id === cardId && card.cardType === cardType)
  if (!source) return cards
  const sourceDayDate = source.dayDate
  const sourceLane = sortedLane(cards, sourceDayDate, cardType).filter(card => card.id !== cardId)
  const lane = sortedLane(cards, targetDayDate, cardType).filter(card => card.id !== cardId)
  const insertionIndex = beforeCardId ? lane.findIndex(card => card.id === beforeCardId) : -1
  if (beforeCardId && insertionIndex < 0) return cards
  lane.splice(insertionIndex < 0 ? lane.length : insertionIndex, 0, { ...source, dayDate: targetDayDate })

  const updates = new Map()
  lane.forEach((card, index) => updates.set(card.id, { dayDate: targetDayDate, order: index }))
  if (sourceDayDate !== targetDayDate) sourceLane.forEach((card, index) => updates.set(card.id, { dayDate: sourceDayDate, order: index }))
  return cards.map(card => {
    const next = updates.get(card.id)
    if (!next) return card
    const { dayDate, order } = next
    const changed = card.dayDate !== dayDate || card.order !== order
    return changed ? { ...card, dayDate, order, version: card.version + 1 } : card
  })
}

export function buildDragIntent(captured, target) {
  if (!captured || !target || captured.cardType !== target.cardType) return null
  return Object.freeze({
    cardType: captured.cardType,
    cardId: captured.cardId,
    expectedVersion: captured.expectedVersion,
    sourceDayDate: captured.sourceDayDate,
    targetDayDate: target.dayDate,
    beforeCardId: target.cardId === captured.cardId ? null : target.cardId || null,
  })
}

export async function executeMockMove(cards, intent, { delayMs = 180, rejectNext = false } = {}) {
  await new Promise(resolve => window.setTimeout(resolve, delayMs))
  const source = cards.find(card => card.id === intent?.cardId && card.cardType === intent?.cardType)
  if (!intent || !source) return { cards, outcome: 'rejected', reason: 'The dragged card no longer exists.' }
  if (source.version !== intent.expectedVersion || source.dayDate !== intent.sourceDayDate) {
    return { cards, outcome: 'rejected', reason: 'The card changed during the drag. Reset or try again with the latest version.' }
  }
  if (source.cardType === 'activity' && source.protected) {
    return { cards, outcome: 'rejected', reason: 'This booked activity is protected; the server would reject this move.' }
  }
  if (intent.beforeCardId) {
    const target = cards.find(card => card.id === intent.beforeCardId)
    if (!target || target.cardType !== intent.cardType || target.dayDate !== intent.targetDayDate) {
      return { cards, outcome: 'rejected', reason: 'The target changed during the drag. No move was applied.' }
    }
  }
  if (rejectNext) return { cards, outcome: 'rejected', reason: 'Mock server rejected this move. The card returned to its original position.' }
  const next = movePreview(cards, {
    cardId: intent.cardId,
    cardType: intent.cardType,
    targetDayDate: intent.targetDayDate,
    beforeCardId: intent.beforeCardId,
  })
  if (next === cards) return { cards, outcome: 'rejected', reason: 'No valid insertion target was found.' }
  if (next.every((card, index) => card.id === cards[index]?.id && card.dayDate === cards[index]?.dayDate && card.order === cards[index]?.order)) {
    return { cards, outcome: 'noop', reason: 'The card is already at that position. No change was applied.' }
  }
  return { cards: next, outcome: 'committed', reason: 'Mock server accepted one semantic move.' }
}

export const sizes = Object.keys(sizeSpec)
