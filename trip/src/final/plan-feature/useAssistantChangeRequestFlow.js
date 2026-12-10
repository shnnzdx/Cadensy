import { useEffect, useMemo, useRef, useState } from 'react'
import { useTripApp } from '../TripAppState.jsx'
import { useDurableConversation } from '../useDurableConversation.js'
import { advisoryCandidatesFromPersisted } from '../durablePlanOption.js'
import { assistantChangeErrorText as assistantErrorText } from '../tripContextClientError.js'

const ASSISTANT_LOADING_MESSAGES = [
  'Reviewing the itinerary...',
  'Checking the proposed change...',
  'Looking for member impact...',
  'Organizing the options...',
]

const removeRequestPatch = () => ({ remove: true })

const isRemoveRequest = text => /\b(remove|delete|clear)\b/i.test(text || '')

export function useAssistantChangeRequestFlow({ item, mode, onCommand, onResolvedOutcome }) {
  const app = useTripApp()
  const [pendingRedirect, setPendingRedirect] = useState('')
  const [draft, setDraft] = useState('')
  const [messageDetails, setMessageDetails] = useState({})
  const threadRef = useRef(null)
  const inputRef = useRef(null)

  const promptExamples = {
    global: '',
    ask: '',
    editTime: '',
    moveDay: '',
    replacePlace: '',
    removePlan: '',
    details: '',
  }

  const placeholder = mode === 'global'
    ? 'Ask Cadensy or request a change...'
    : 'Ask about this item or request a change...'

  const itemId = mode === 'global' ? null : item.id
  const durable = useDurableConversation({ app, scope: 'plan_assistant', itemId })
  const itemById = useMemo(() => Object.fromEntries((app.days || []).flatMap(day => day.items.map(planItem => [planItem.id, planItem]))), [app.days])
  const messages = useMemo(() => {
    let mostRecentUserText = ''
    return durable.messages.map(message => {
      if (message.role === 'user') mostRecentUserText = message.text
      return {
        id: message.id,
        from: message.role === 'user' ? 'you' : 'tripSync',
        text: message.text,
        candidateOptions: advisoryCandidatesFromPersisted(message.options),
        request: message.role === 'assistant' ? mostRecentUserText : '',
        ...messageDetails[message.id],
      }
    })
  }, [durable.messages, messageDetails])
  const sending = Boolean(durable.pending)

  useEffect(() => {
    setDraft(promptExamples[mode] || '')
    setMessageDetails({})
    setPendingRedirect('')
  }, [item.id, mode])

  useEffect(() => {
    const thread = threadRef.current
    if (thread) thread.scrollTo({ top: thread.scrollHeight, behavior: 'smooth' })
  }, [messages, pendingRedirect])

  useEffect(() => {
    window.setTimeout(() => inputRef.current?.focus({ preventScroll: true }), 80)
  }, [item.id, mode])

  const updateMessage = (id, patch) => {
    setMessageDetails(current => ({ ...current, [id]: { ...current[id], ...patch } }))
  }

  const sendMessage = async () => {
    const text = draft.trim()
    if (!text || sending) return
    setDraft('')
    try {
      const result = await durable.send({ text, selectedPlanItemId: itemId })
      if (result?.preserveDraft) setDraft(text)
    } catch (err) {
      // The hook preserves the original idempotency key and presents a
      // retryable status; it never fabricates an Assistant completion.
    }
  }

  const dismissProposal = id => updateMessage(id, { proposedChange: null, applyError: '', selectionNote: '' })

  const selectCandidateOption = async (message, option) => {
    updateMessage(message.id, {
      selectedCandidateId: option.id,
      proposedChange: null,
      applied: false,
      applyError: '',
      selectionNote: '',
      classifyingCandidate: true,
    })

    try {
      const resolved = await durable.resolveOption({
        assistantMessageId: message.id,
        optionId: option.id,
      })
      if (!resolved.ready) {
        updateMessage(message.id, {
          classifyingCandidate: false,
          selectionNote: resolved.note,
        })
        return
      }
      const liveItem = itemById[resolved.item_id] || (item.id === resolved.item_id ? item : null)
      updateMessage(message.id, {
        classifyingCandidate: false,
        proposedChange: {
          item_id: resolved.item_id,
          item_title: resolved.item_title,
          patch: resolved.patch,
          verdict: resolved.verdict,
          itemContentVersion: liveItem?.itemContentVersion ?? null,
          capturedPlanRevision: app.planRevision,
          resolvedOptions: [{
            ...option,
            item_id: resolved.item_id,
            patch: resolved.patch,
          }],
        },
      })
    } catch (err) {
      updateMessage(message.id, {
        classifyingCandidate: false,
        proposedChange: null,
        applyError: assistantErrorText(err),
      })
    }
  }

  const applyProposal = async (message, proposedChange) => {
    const targetItem = itemById[proposedChange.item_id] || (item.id === proposedChange.item_id ? item : { id: proposedChange.item_id, title: proposedChange.item_title })
    updateMessage(message.id, { applying: true, applyError: '' })
    try {
      const outcome = await app.submitChange({
        item: targetItem,
        actionType: mode,
        request: message.request,
        patch: proposedChange.patch,
        itemContentVersion: proposedChange.itemContentVersion,
        expectedRevision: proposedChange.capturedPlanRevision ?? app.planRevision,
      })
      if (!outcome) {
        updateMessage(message.id, { applying: false })
        return
      }
      if (outcome.applied) {
        updateMessage(message.id, { applying: false, applied: true })
        app.notify('Updated')
        onResolvedOutcome?.({ kind: 'focus-item', itemId: targetItem.id, outcome, targetItem })
        return
      }
      if (outcome.outcome === 'unknown') {
        updateMessage(message.id, { applying: false, applyError: outcome.failure?.message || 'The plan did not confirm this edit.' })
        return
      }
      updateMessage(message.id, { applying: false, applyError: 'The suggestion was not applied.' })
    } catch (err) {
      const applyError = assistantErrorText(err)
      updateMessage(message.id, { applying: false, applyError })
    }
  }

  return {
    view: {
      pendingRedirect,
      draft,
      messages,
      sending,
      durable,
      placeholder,
      itemById,
      threadRef,
      inputRef,
    },
    actions: {
      updateDraft: setDraft,
      sendMessage,
      dismissProposal,
      selectCandidateOption,
      applyProposal,
      retrySavedRequest: durable.retryPending,
      recoverSavedRequest: durable.recoverPending,
      loadOlderMessages: durable.loadOlder,
      deleteConversation: durable.deleteConversation,
    },
  }
}
