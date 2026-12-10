import { useEffect, useMemo, useRef, useState } from 'react'
import { useTripApp } from '../TripAppState.jsx'
import { useDurableConversation } from '../useDurableConversation.js'
import { advisoryCandidatesFromPersisted } from '../durablePlanOption.js'
import { assistantChangeErrorText as assistantErrorText } from '../tripContextClientError.js'
import {
  applyAssistantFollowupPatch,
  assistantApplyFollowup,
  bindAssistantApplyContext,
  directEditOperationsFromChangePatch,
} from './a2CollaborationContract.js'
import {
  pendingWriteForWorkspace,
  seedWorkspaceAttempt,
} from './directEditContract.js'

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
      const binding = bindAssistantApplyContext({
        itemId: resolved.item_id,
        itemTitle: resolved.item_title,
        patch: resolved.patch,
        itemContentVersion: liveItem?.itemContentVersion,
        capturedPlanRevision: app.planRevision,
        tripId: app.activeTripId,
        planId: app.planId,
        membershipId: app.membershipId,
      })
      updateMessage(message.id, {
        classifyingCandidate: false,
        proposedChange: binding.ok ? {
          item_id: resolved.item_id,
          item_title: resolved.item_title,
          patch: resolved.patch,
          verdict: resolved.verdict,
          itemContentVersion: binding.itemContentVersion,
          capturedPlanRevision: binding.capturedPlanRevision,
          capturedTripId: binding.tripId,
          capturedPlanId: binding.planId,
          capturedMembershipId: binding.membershipId,
          resolvedOptions: [{
            ...option,
            item_id: resolved.item_id,
            patch: resolved.patch,
          }],
        } : null,
        applyError: binding.ok ? '' : 'Review this suggestion against the current itinerary before applying it.',
      })
    } catch (err) {
      updateMessage(message.id, {
        classifyingCandidate: false,
        proposedChange: null,
        applyError: assistantErrorText(err),
      })
    }
  }

  useEffect(() => {
    const workspace = { tripId: app.activeTripId, planId: app.planId, membershipId: app.membershipId }
    const pending = pendingWriteForWorkspace(app.pendingA1Write, workspace)
    const terminal = app.lastA1WriteResult
    setMessageDetails(current => {
      let changed = false
      const next = { ...current }
      for (const [id, details] of Object.entries(current)) {
        const attempt = details.applyAttempt
        if (!attempt) continue
        const followup = assistantApplyFollowup({ pending, attempt, workspace, terminal })
        const patched = applyAssistantFollowupPatch(details, followup)
        if (patched !== details) {
          next[id] = patched
          changed = true
        }
      }
      return changed ? next : current
    })
  }, [app.activeTripId, app.lastA1WriteResult, app.membershipId, app.pendingA1Write, app.planId])

  const applyProposal = async (message, proposedChange) => {
    const binding = bindAssistantApplyContext({
      itemId: proposedChange?.item_id,
      itemTitle: proposedChange?.item_title,
      patch: proposedChange?.patch,
      itemContentVersion: proposedChange?.itemContentVersion,
      capturedPlanRevision: proposedChange?.capturedPlanRevision,
      tripId: proposedChange?.capturedTripId,
      planId: proposedChange?.capturedPlanId,
      membershipId: proposedChange?.capturedMembershipId,
    })
    if (!binding.ok) {
      updateMessage(message.id, {
        applying: false,
        applyError: 'Review this suggestion against the current itinerary before applying it.',
      })
      return
    }
    if (
      binding.tripId !== app.activeTripId
      || binding.planId !== app.planId
      || binding.membershipId !== app.membershipId
    ) {
      updateMessage(message.id, {
        applying: false,
        applyError: 'This suggestion belongs to another itinerary. Review it again here if you still want it.',
      })
      return
    }
    const operations = directEditOperationsFromChangePatch(binding.itemId, binding.patch)
    if (!operations) {
      updateMessage(message.id, { applying: false, applyError: 'That suggestion is not a valid itinerary edit.' })
      return
    }
    const targetItem = itemById[binding.itemId] || (item.id === binding.itemId ? item : { id: binding.itemId, title: binding.itemTitle })
    const currentDetails = messageDetails[message.id] || {}
    const decision = seedWorkspaceAttempt(app.pendingA1Write, currentDetails.applyAttempt, {
      kind: 'assistant_apply',
      tripId: binding.tripId,
      planId: binding.planId,
      membershipId: binding.membershipId,
      expectedRevision: binding.capturedPlanRevision,
      payload: operations,
    })
    if (decision.blocked) {
      updateMessage(message.id, {
        applying: false,
        applyError: decision.reason === 'snapshot_pending'
          ? 'Refresh the itinerary before applying this suggestion.'
          : 'Finish or retry the current edit first.',
        applyAttempt: decision.attempt,
      })
      return
    }
    const nextAttempt = decision.attempt
    updateMessage(message.id, { applying: true, applyError: '', applyAttempt: nextAttempt })
    try {
      const outcome = await app.submitChange({
        item: targetItem,
        actionType: mode,
        request: message.request,
        patch: binding.patch,
        itemContentVersion: binding.itemContentVersion,
        expectedRevision: nextAttempt.expectedRevision,
        idempotencyKey: nextAttempt.idempotencyKey,
        tripId: nextAttempt.tripId,
        planId: nextAttempt.planId,
        membershipId: binding.membershipId,
      })
      if (!outcome || outcome.ignored) {
        updateMessage(message.id, {
          applying: false,
          applied: false,
          applyAttempt: { ...nextAttempt, status: outcome?.ignored ? 'discarded' : nextAttempt.status },
        })
        return
      }
      if (outcome.outcome === 'unknown') {
        updateMessage(message.id, {
          applying: false,
          applied: false,
          applyError: outcome.failure?.message || 'The plan did not confirm this edit. Retry sends the same request.',
          applyAttempt: { ...nextAttempt, status: 'unknown' },
        })
        return
      }
      if (outcome.refresh === 'failed' || outcome.refresh === 'pending') {
        updateMessage(message.id, {
          applying: false,
          applied: false,
          applyError: 'The suggestion was saved. Refresh the itinerary to see it.',
          applyAttempt: { ...nextAttempt, status: 'refresh_pending' },
        })
        return
      }
      if (outcome.outcome === 'committed' || outcome.outcome === 'replayed' || outcome.applied) {
        updateMessage(message.id, { applying: false, applied: true, applyError: '', applyAttempt: { ...nextAttempt, status: 'done', done: true } })
        app.notify('Updated')
        onResolvedOutcome?.({ kind: 'focus-item', itemId: targetItem.id, outcome, targetItem })
        return
      }
      updateMessage(message.id, {
        applying: false,
        applied: false,
        applyError: outcome.failure?.message || 'The suggestion was not applied.',
        applyAttempt: { ...nextAttempt, status: 'rejected', done: true },
      })
    } catch (err) {
      const applyError = assistantErrorText(err)
      updateMessage(message.id, { applying: false, applyError, applyAttempt: nextAttempt })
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
