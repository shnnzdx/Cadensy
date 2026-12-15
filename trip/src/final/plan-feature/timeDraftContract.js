import { updateTimeCardOperation } from './cardOperationContract.js'

const parseTime = value => {
  const match = /^(\d{2}):(\d{2})$/.exec(String(value || ''))
  if (!match) return null
  const hour = Number(match[1])
  const minute = Number(match[2])
  if (hour < 0 || hour >= 24 || minute < 0 || minute >= 60) return null
  return hour + minute / 60
}

const formatTime = value => {
  if (value == null || value === '' || !Number.isFinite(Number(value))) return ''
  const totalMinutes = Math.round(Number(value) * 60)
  const hours = Math.floor(totalMinutes / 60)
  const minutes = totalMinutes % 60
  if (hours >= 24) return ''
  return `${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}`
}

export const beginTimeDraft = card => {
  if (!card?.id || !Number.isInteger(Number(card.card_version)) || Number(card.card_version) < 1) return null
  return {
    cardId: card.id,
    expectedVersion: Number(card.card_version),
    originalValue: card.time_value ?? null,
    originalText: formatTime(card.time_value),
    value: formatTime(card.time_value),
    focused: true,
    composing: false,
    submitted: false,
    status: 'editing',
    error: '',
  }
}

export const updateTimeDraft = (draft, value) => draft && !draft.submitted
  ? { ...draft, value: String(value), error: '' }
  : draft

export const setTimeDraftComposition = (draft, composing) => draft
  ? { ...draft, composing: Boolean(composing) }
  : draft

export const setTimeDraftFocus = (draft, focused) => draft
  ? { ...draft, focused: Boolean(focused) }
  : draft

export const commitTimeDraft = draft => {
  if (!draft) return { kind: 'missing' }
  if (draft.submitted) return { kind: 'already_submitted' }
  if (draft.composing) return { kind: 'composing' }
  const nextValue = parseTime(draft.value)
  if (nextValue == null) {
    return {
      kind: 'invalid',
      draft: { ...draft, focused: false, status: 'invalid', error: 'Enter a valid time from 00:00 to 23:59.' },
    }
  }
  if (draft.originalValue != null && Math.abs(nextValue - Number(draft.originalValue)) < 0.001) {
    return { kind: 'unchanged' }
  }
  const operation = updateTimeCardOperation({
    id: draft.cardId,
    card_version: draft.expectedVersion,
    time_value: draft.originalValue,
  }, nextValue)
  if (!operation) return { kind: 'unchanged' }
  return { kind: 'submit', operation, draft: { ...draft, focused: false, submitted: true, status: 'queued', error: '' } }
}

export const cancelTimeDraft = draft => draft && !draft.submitted
  ? { kind: 'cancel', cardId: draft.cardId }
  : { kind: 'not_cancellable' }

export const formatTimeDraftValue = formatTime
