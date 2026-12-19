import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  freezeGestureContext,
  pointerEndAction,
  pointerGesturePolicy,
  resetWorkspaceEditingState,
  workspaceIdentityChanged,
} from './canvasGestureContract.js'
import { itemCanEdit } from './a2CollaborationContract.js'
import {
  buildDateOperation,
  buildDeleteOperation,
  buildTimeOperation,
  canReapplyIntent,
  canvasRecoveryAction,
  canonicalHour,
  conflictAfterSnapshotAdvance,
  conflictFromStaleAttempt,
  createWriteAttempt,
  hourFromTimeInput,
  localAttemptAfterWrite,
  reapplyExpectedRevision,
  rectsIntersect,
  reviewConflictState,
  seedWorkspaceAttempt,
  snapQuarterHour,
} from './directEditContract.js'
import {
  beginTimeDraft,
  cancelTimeDraft,
  commitTimeDraft,
  setTimeDraftComposition,
  setTimeDraftFocus,
  updateTimeDraft,
} from './timeDraftContract.js'
import {
  deleteActivityCardOperation,
  moveActivityCardOperation,
  moveTimeCardOperation,
  updateTimeCardOperation,
} from './cardOperationContract.js'
import { cardLaneKey, cardMoveIsNoop, createCardMoveOperation, dragLaneSignature, normalizeCardDropTarget, previewCardMove } from './cardDragContract.js'
import { hasUnsubmittedTimeEdits } from './finalPlanPanelContract.js'

const emptySelection = () => ({ times: [], activities: [] })

const editingScopeFor = app => ({
  sessionIdentity: app?.hasAccountSession ? `account:${app.membershipId || ''}` : `membership:${app?.membershipId || ''}`,
  membershipId: app?.membershipId || null,
  tripId: app?.activeTripId || null,
  planId: app?.planId || null,
})

const hasNativeTextSelection = itemId => {
  const selected = window.getSelection?.()
  if (!selected || selected.isCollapsed || !selected.toString().trim()) return false
  const blockFor = node => {
    const element = node?.nodeType === Node.ELEMENT_NODE ? node : node?.parentElement
    return element?.closest?.('[data-canvas-block]') || null
  }
  return [blockFor(selected.anchorNode), blockFor(selected.focusNode)]
    .some(block => block?.dataset.itemId === itemId)
}

export function useItineraryCanvas({ app, days, openDays, setOpenDays, selectPlanItem }) {
  const [selection, setSelection] = useState(emptySelection)
  const [drag, setDrag] = useState(null)
  const [cardDrag, setCardDrag] = useState(null)
  const [marquee, setMarquee] = useState(null)
  const [feedback, setFeedback] = useState(null)
  const [conflict, setConflict] = useState(null)
  const [cardConflict, setCardConflict] = useState(null)
  const [timeDrafts, setTimeDrafts] = useState({})
  const [savedTimeCards, setSavedTimeCards] = useState({})
  const [replaceItemId, setReplaceItemId] = useState(null)
  const [requestChangeItemId, setRequestChangeItemId] = useState(null)
  const [confirmRemoveId, setConfirmRemoveId] = useState(null)
  const gestureRef = useRef(null)
  const selectionRef = useRef(selection)
  const openDaysRef = useRef(openDays)
  const itemsRef = useRef({})
  const daysRef = useRef(days)
  const attemptRef = useRef(null)
  const timeDraftsRef = useRef(timeDrafts)
  const cardDragRef = useRef(null)
  const replaceItemIdRef = useRef(replaceItemId)
  const timeSaveTimersRef = useRef(new Map())
  const submittingRef = useRef(false)
  const scrollTopsRef = useRef({})
  const expandTimerRef = useRef(null)
  const returnTimerRef = useRef(0)
  const pointerRef = useRef({ x: 0, y: 0 })
  const scrollLoopRef = useRef(0)
  selectionRef.current = selection
  timeDraftsRef.current = timeDrafts
  replaceItemIdRef.current = replaceItemId
  openDaysRef.current = openDays
  daysRef.current = days

  const itemsById = useMemo(() => {
    const map = {}
    for (const day of days || []) {
      for (const item of day.items || []) {
        map[item.id] = {
          ...item,
          dayId: day.id,
          dayLabel: day.label,
          dayDate: item.dayDate || day.dayDate || null,
        }
      }
    }
    return map
  }, [days])
  itemsRef.current = itemsById

  const daysById = useMemo(() => Object.fromEntries((days || []).map(day => [day.id, day])), [days])

  const clearExpandTimer = () => {
    if (expandTimerRef.current?.timer) window.clearTimeout(expandTimerRef.current.timer)
    expandTimerRef.current = null
  }

  const clearReturnTimer = () => {
    if (returnTimerRef.current) window.clearTimeout(returnTimerRef.current)
    returnTimerRef.current = 0
  }

  const stopAutoScroll = () => {
    if (scrollLoopRef.current) window.cancelAnimationFrame(scrollLoopRef.current)
    scrollLoopRef.current = 0
  }

  const cancelActiveGesture = useCallback(() => {
    gestureRef.current = null
    cardDragRef.current = null
    stopAutoScroll()
    clearExpandTimer()
    clearReturnTimer()
    setDrag(null)
    setCardDrag(null)
    setMarquee(null)
  }, [])

  const resetEditingSurfaces = useCallback(() => {
    const cleared = resetWorkspaceEditingState()
    cancelActiveGesture()
    attemptRef.current = cleared.attempt
    submittingRef.current = false
    setSelection(cleared.selection)
    setFeedback(cleared.feedback)
    setConflict(cleared.conflict)
    setCardConflict(null)
    setReplaceItemId(cleared.replaceItemId)
    setRequestChangeItemId(null)
    setConfirmRemoveId(cleared.confirmRemoveId)
  }, [cancelActiveGesture])

  useEffect(() => {
    const ids = new Set(Object.keys(itemsById))
    setSelection(current => ({
      times: current.times.filter(id => ids.has(id)),
      activities: current.activities.filter(id => ids.has(id)),
    }))
    if (replaceItemId && !ids.has(replaceItemId)) setReplaceItemId(null)
    if (requestChangeItemId && !ids.has(requestChangeItemId)) setRequestChangeItemId(null)
    if (confirmRemoveId && !ids.has(confirmRemoveId)) setConfirmRemoveId(null)
  }, [confirmRemoveId, itemsById, replaceItemId, requestChangeItemId])

  const workspaceRef = useRef(editingScopeFor(app))
  const appRef = useRef(app)
  appRef.current = app
  const presenceOwnerRef = useRef(null)
  const scopeIsCurrent = scope => !workspaceIdentityChanged(scope, editingScopeFor(appRef.current))
  const beginOwnedPresence = (liveApp, payload) => {
    const owner = Symbol('workspace-presence')
    presenceOwnerRef.current = owner
    void liveApp.startWorkspacePresence?.({ ...payload, owner })
    return owner
  }
  const endOwnedPresence = (owner = presenceOwnerRef.current) => {
    if (!owner || presenceOwnerRef.current !== owner) return
    presenceOwnerRef.current = null
    void appRef.current.endWorkspacePresence?.(owner)
  }

  const beginCardDrag = useCallback(data => {
    const liveApp = appRef.current
    const snapshot = liveApp.renderedWorkspaceSnapshot || liveApp.workspaceSnapshot
    const cards = data?.cardType === 'time' ? snapshot?.time_cards : snapshot?.activity_cards
    const card = cards?.find(candidate => candidate.id === data?.cardId)
    if (!card || !Number.isInteger(Number(card.card_version))) return false
    if (data.cardType === 'activity') {
      const item = itemsRef.current[card.id]
      if (item && !itemCanEdit(item)) return false
    }
    const source = {
      cardType: data.cardType,
      cardId: card.id,
      cardVersion: Number(card.card_version),
      dayDate: card.day_date || null,
    }
    const presenceOwner = beginOwnedPresence(liveApp, {
      cardType: source.cardType,
      cardId: source.cardId,
      activityKind: 'moving',
    })
    cardDragRef.current = { source, target: null, presenceOwner, signature: dragLaneSignature(snapshot, source.cardType), scope: editingScopeFor(liveApp) }
    setCardDrag({ ...source, target: null })
    setFeedback(null)
    return true
  }, [])

  const hoverCardTarget = useCallback(rawTarget => {
    const active = cardDragRef.current
    const liveApp = appRef.current
    const snapshot = liveApp.renderedWorkspaceSnapshot || liveApp.workspaceSnapshot
    if (!active || !rawTarget || rawTarget.cardType !== active.source.cardType) {
      if (active?.target) {
        cardDragRef.current = { ...active, target: null }
        setCardDrag({ ...active.source, target: null })
      }
      return
    }
    const target = normalizeCardDropTarget(rawTarget, snapshot, active.source)
    if (!target || cardMoveIsNoop(snapshot, active.source, target)) {
      if (active.target) {
        cardDragRef.current = { ...active, target: null }
        setCardDrag({ ...active.source, target: null })
      }
      return
    }
    const old = active.target
    if (old?.dayDate === target.dayDate && old?.beforeCardId === target.beforeCardId) return
    cardDragRef.current = { ...active, target }
    setCardDrag({ ...active.source, target })
  }, [])

  const finishCardDrag = useCallback(async (rawTarget, canceled = false) => {
    const active = cardDragRef.current
    cardDragRef.current = null
    setCardDrag(null)
    if (!active) return null
    endOwnedPresence(active.presenceOwner)
    if (canceled || !rawTarget || rawTarget.cardType !== active.source.cardType) {
      if (!canceled) setFeedback({ tone: 'preview', text: 'No valid lane target. The card stayed in place.' })
      return null
    }
    const liveApp = appRef.current
    const operationScope = editingScopeFor(liveApp)
    const snapshot = liveApp.renderedWorkspaceSnapshot || liveApp.workspaceSnapshot
    if (workspaceIdentityChanged(active.scope, editingScopeFor(liveApp))
      || active.signature !== dragLaneSignature(snapshot, active.source.cardType)) {
      setFeedback({ tone: 'rejected', text: 'The lane changed during the drag. Review the latest cards and try again.' })
      return null
    }
    const operation = createCardMoveOperation(snapshot, active.source, rawTarget)
    if (!operation) {
      setFeedback({ tone: 'preview', text: 'The card already has that position, or its version changed. No change was sent.' })
      return null
    }
    setFeedback({ tone: 'submitting', text: 'Saving card position…' })
    const sourceDate = active.source.dayDate || ''
    const targetDate = operation.day_date || ''
    const submitted = liveApp.submitCardOperations?.([operation], {
      resources: [
        `card:${active.source.cardType}:${active.source.cardId}`,
        cardLaneKey(active.source.cardType, sourceDate),
        cardLaneKey(active.source.cardType, targetDate),
      ],
    })
    const result = await submitted?.result
    if (!scopeIsCurrent(operationScope)) return result
    if (!result || result.outcome === 'rejected' || result.outcome === 'conflicted') {
      setFeedback({ tone: 'rejected', text: result?.failure?.message || 'The card position was not saved.' })
      if (result?.outcome === 'conflicted') {
        setCardConflict({
          kind: 'move', cardType: active.source.cardType, cardId: active.source.cardId,
          operationId: submitted?.id,
          dayDate: operation.day_date, beforeCardId: operation.before_card_id,
          message: result.failure?.message || 'This card changed elsewhere. Refresh before reapplying the move.',
        })
        await liveApp.refreshPlan?.().catch(() => null)
      }
      return result
    }
    if (result.outcome === 'unknown') {
      setFeedback({ tone: 'retry', text: result.failure?.message || 'The result is unknown. Retry the same card operation.' })
      return result
    }
    setFeedback({ tone: 'submitting', text: 'Card position saved.' })
    window.setTimeout(() => setFeedback(current => current?.text === 'Card position saved.' ? null : current), 1400)
    return result
  }, [])

  const cancelCardDrag = useCallback(() => {
    const active = cardDragRef.current
    cardDragRef.current = null
    setCardDrag(null)
    if (active?.presenceOwner) endOwnedPresence(active.presenceOwner)
  }, [])

  const moveCardBy = useCallback(async (cardType, cardId, delta) => {
    const liveApp = appRef.current
    const operationScope = editingScopeFor(liveApp)
    const snapshot = liveApp.renderedWorkspaceSnapshot || liveApp.workspaceSnapshot
    const allCards = cardType === 'time' ? snapshot?.time_cards : snapshot?.activity_cards
    const currentCard = allCards?.find(card => card.id === cardId)
    const cards = allCards?.filter(card => card.day_date === currentCard?.day_date)
    const ordered = [...(cards || [])].sort((left, right) => {
      const a = String(left.position_key ?? '')
      const b = String(right.position_key ?? '')
      return a < b ? -1 : a > b ? 1 : 0
    })
    const index = ordered.findIndex(card => card.id === cardId)
    const nextIndex = index + Math.sign(delta)
    if (index < 0 || nextIndex < 0 || nextIndex >= ordered.length) return null
    const card = ordered[index]
    const neighbor = ordered[nextIndex]
    const source = { cardType, cardId, cardVersion: Number(card.card_version), dayDate: card.day_date }
    const target = delta < 0
      ? { cardType, cardId: neighbor.id, dayDate: card.day_date, edge: 'top' }
      : { cardType, cardId: neighbor.id, dayDate: card.day_date, edge: 'bottom' }
    const operation = createCardMoveOperation(snapshot, source, target)
    if (!operation) return null
    const submitted = liveApp.submitCardOperations?.([operation], { resources: [`card:${cardType}:${cardId}`, cardLaneKey(cardType, card.day_date)] })
    const result = await submitted?.result
    if (!scopeIsCurrent(operationScope)) return result
    if (result?.outcome === 'rejected' || result?.outcome === 'conflicted') {
      setFeedback({ tone: 'rejected', text: result.failure?.message || 'The card position was not saved.' })
      if (result.outcome === 'conflicted') {
        setCardConflict({ kind: 'move', cardType, cardId, operationId: submitted?.id, dayDate: operation.day_date, beforeCardId: operation.before_card_id, message: result.failure?.message || 'This card changed elsewhere.' })
        await liveApp.refreshPlan?.().catch(() => null)
      }
    }
    return result
  }, [])

  const moveCardToDate = useCallback(async (cardType, cardId, dayDate) => {
    const liveApp = appRef.current
    const operationScope = editingScopeFor(liveApp)
    const snapshot = liveApp.renderedWorkspaceSnapshot || liveApp.workspaceSnapshot
    const cards = cardType === 'time' ? snapshot?.time_cards : snapshot?.activity_cards
    const card = cards?.find(candidate => candidate.id === cardId)
    if (!card || !dayDate || dayDate === card.day_date) return null
    const operation = cardType === 'time'
      ? moveTimeCardOperation(card, { dayDate, beforeCardId: null })
      : moveActivityCardOperation(card, { dayDate, beforeCardId: null })
    const submitted = liveApp.submitCardOperations?.([operation], {
      resources: [`card:${cardType}:${cardId}`, cardLaneKey(cardType, card.day_date), cardLaneKey(cardType, dayDate)],
    })
    const result = await submitted?.result
    if (!scopeIsCurrent(operationScope)) return result
    if (result?.outcome === 'rejected' || result?.outcome === 'conflicted') {
      setFeedback({ tone: 'rejected', text: result.failure?.message || 'The card date was not changed.' })
      if (result.outcome === 'conflicted') {
        setCardConflict({ kind: 'move', cardType, cardId, operationId: submitted?.id, dayDate, beforeCardId: null, message: result.failure?.message || 'This card changed elsewhere.' })
        await liveApp.refreshPlan?.().catch(() => null)
      }
    }
    return result
  }, [])

  const reapplyCardConflict = useCallback(async () => {
    const unresolved = cardConflict
    if (!unresolved) return null
    const liveApp = appRef.current
    const operationScope = editingScopeFor(liveApp)
    const snapshot = liveApp.workspaceSnapshot
    const cards = unresolved.cardType === 'time' ? snapshot?.time_cards : snapshot?.activity_cards
    const card = cards?.find(candidate => candidate.id === unresolved.cardId)
    if (!card) {
      setFeedback({ tone: 'rejected', text: 'This card no longer exists. The saved move was discarded.' })
      if (unresolved.operationId) liveApp.dismissCardOperation?.(unresolved.operationId)
      setCardConflict(null)
      return null
    }
    let operation
    if (unresolved.kind === 'delete') operation = deleteActivityCardOperation(card)
    else operation = unresolved.cardType === 'time'
      ? moveTimeCardOperation(card, { dayDate: unresolved.dayDate, beforeCardId: unresolved.beforeCardId })
      : moveActivityCardOperation(card, { dayDate: unresolved.dayDate, beforeCardId: unresolved.beforeCardId })
    const submitted = liveApp.submitCardOperations?.([operation], {
      resources: [`card:${unresolved.cardType}:${unresolved.cardId}`, cardLaneKey(unresolved.cardType, card.day_date), cardLaneKey(unresolved.cardType, unresolved.dayDate)],
    })
    if (!submitted?.result) return null
    setCardConflict(null)
    const result = await submitted.result
    if (!scopeIsCurrent(operationScope)) return result
    if (unresolved.operationId && unresolved.operationId !== submitted.id) liveApp.dismissCardOperation?.(unresolved.operationId)
    if (result?.outcome === 'conflicted') {
      setCardConflict({ ...unresolved, operationId: submitted.id, message: result.failure?.message || 'The card changed again.' })
      await liveApp.refreshPlan?.().catch(() => null)
    } else if (result?.outcome === 'rejected') setFeedback({ tone: 'rejected', text: result.failure?.message || 'The reapply was rejected.' })
    else if (result?.outcome === 'acknowledged') {
      if (unresolved.operationId) liveApp.dismissCardOperation?.(unresolved.operationId)
      setFeedback({ tone: 'committed', text: 'Card position saved.' })
      window.setTimeout(() => setFeedback(current => current?.tone === 'committed' ? null : current), 1400)
    }
    return result
  }, [cardConflict])

  const discardCardConflict = useCallback(() => {
    if (cardConflict?.operationId) appRef.current.dismissCardOperation?.(cardConflict.operationId)
    setCardConflict(null)
    setFeedback(current => current?.tone === 'rejected' ? null : current)
  }, [cardConflict])

  useEffect(() => {
    const active = cardDragRef.current
    const snapshot = app.renderedWorkspaceSnapshot || app.workspaceSnapshot
    if (active && (workspaceIdentityChanged(active.scope, editingScopeFor(app))
      || active.signature !== dragLaneSignature(snapshot, active.source.cardType))) {
      cancelCardDrag()
      setFeedback({ tone: 'rejected', text: 'The lane changed during the drag. Review the latest cards and try again.' })
    }
  }, [app.renderedWorkspaceSnapshot, app.workspaceSnapshot, app.activeTripId, app.planId, app.membershipId, cancelCardDrag])

  const previewSnapshot = useMemo(() => {
    if (!cardDrag?.target) return null
    const snapshot = app.renderedWorkspaceSnapshot || app.workspaceSnapshot
    // Keep the native drag source mounted in its original lane until drop.
    // Cross-day space is rendered by the Canvas using the frozen target.
    if (cardDrag.target.dayDate !== cardDrag.dayDate) return snapshot
    return previewCardMove(snapshot, cardDrag, cardDrag.target)
  }, [app.renderedWorkspaceSnapshot, app.workspaceSnapshot, cardDrag])
  useEffect(() => () => {
    const activeOwner = presenceOwnerRef.current
    cancelActiveGesture()
    if (activeOwner) endOwnedPresence(activeOwner)
    timeSaveTimersRef.current.forEach(timer => window.clearTimeout(timer))
    timeSaveTimersRef.current.clear()
  }, [cancelActiveGesture])

  useEffect(() => {
    const previous = workspaceRef.current
    const next = editingScopeFor(app)
    if (workspaceIdentityChanged(previous, next)) {
      presenceOwnerRef.current = null
      resetEditingSurfaces()
    }
    workspaceRef.current = next
  }, [app.activeTripId, app.hasAccountSession, app.membershipId, app.planId, resetEditingSurfaces])

  const outcomeBelongsHere = attempt => (
    attempt
    && !workspaceIdentityChanged(editingScopeFor(attempt), editingScopeFor(appRef.current))
  )

  const applyWriteResult = useCallback((attempt, result) => {
    if (!outcomeBelongsHere(attempt)) return result
    attemptRef.current = localAttemptAfterWrite(attempt, result)
    if (!result || result.outcome === 'ignored') {
      setFeedback(null)
      return result
    }
    if (result.outcome === 'committed' || result.outcome === 'replayed') {
      setConflict(null)
      if (result.refresh === 'failed' || result.refresh === 'pending') {
        setFeedback({
          tone: 'refresh',
          text: 'Saved. Refresh the itinerary to see it.',
        })
        return result
      }
      setFeedback({
        tone: 'committed',
        text: result.outcome === 'replayed' ? 'Already saved. Showing the latest plan.' : 'Saved.',
      })
      window.setTimeout(() => setFeedback(currentFeedback => currentFeedback?.tone === 'committed' ? null : currentFeedback), 1600)
      return result
    }
    if (result.outcome === 'unknown') {
      setFeedback({ tone: 'retry', text: result.failure?.message || 'The plan did not confirm this edit.' })
      return result
    }
    const staleConflict = result.failure?.kind === 'stale' ? conflictFromStaleAttempt(attempt, result.failure) : null
    setConflict(staleConflict)
    setFeedback({ tone: 'rejected', text: result.failure?.message || 'The plan was not changed.' })
    return result
  }, [])

  const submitOperations = useCallback(async (operations, attemptSeed = {}) => {
    if (!operations?.length || submittingRef.current) return null
    const app = appRef.current
    if (app.planSnapshotPending) {
      setFeedback({ tone: 'rejected', text: 'Wait for the latest itinerary to load before editing.' })
      return null
    }
    if (app.planRevision == null) {
      setFeedback({ tone: 'rejected', text: 'The plan is still loading.' })
      return null
    }
    const next = createWriteAttempt({
      kind: attemptSeed.kind || 'direct_edit',
      tripId: attemptSeed.tripId || app.activeTripId,
      planId: attemptSeed.planId || app.planId,
      expectedRevision: attemptSeed.expectedRevision ?? app.planRevision,
      payload: operations,
      idempotencyKey: attemptSeed.idempotencyKey,
    })
    const decision = seedWorkspaceAttempt(app.pendingA1Write, attemptRef.current, next)
    if (decision.blocked) {
      setFeedback({
        tone: 'rejected',
        text: decision.reason === 'snapshot_pending'
          ? 'Refresh the itinerary before making another edit.'
          : 'Finish or retry the current edit first.',
      })
      return null
    }
    attemptRef.current = decision.attempt
    const attempt = attemptRef.current
    submittingRef.current = true
    setFeedback({ tone: 'submitting', text: 'Saving… This change is not on the plan yet.' })
    try {
      const result = await app.submitDirectEdit({
        operations: attempt.payload,
        idempotencyKey: attempt.idempotencyKey,
        expectedRevision: attempt.expectedRevision,
        tripId: attempt.tripId,
        planId: attempt.planId,
        kind: attempt.kind,
      })
      return applyWriteResult(attempt, result)
    } finally {
      submittingRef.current = false
    }
  }, [applyWriteResult])

  const autoScroll = useCallback(() => {
    const y = pointerRef.current.y
    document.querySelectorAll('[data-day-viewport]').forEach(node => {
      const rect = node.getBoundingClientRect()
      if (y < rect.top - 24 || y > rect.bottom + 24) return
      const edge = 42
      if (y < rect.top + edge) node.scrollTop -= 12
      else if (y > rect.bottom - edge) node.scrollTop += 12
    })
    if (y < 72) window.scrollBy(0, -14)
    else if (y > window.innerHeight - 72) window.scrollBy(0, 14)
    scrollLoopRef.current = window.requestAnimationFrame(autoScroll)
  }, [])

  useEffect(() => {
    const onMove = event => {
      const gesture = gestureRef.current
      if (!gesture || event.pointerId !== gesture.pointerId) return
      pointerRef.current = { x: event.clientX, y: event.clientY }
      const distance = Math.hypot(event.clientX - gesture.startX, event.clientY - gesture.startY)
      if (gesture.kind !== 'marquee' && !gesture.canDrag) return
      if (!gesture.moved && distance < 6) return
      if (!gesture.moved) {
        gesture.moved = true
        if (gesture.kind === 'block' && !scrollLoopRef.current) {
          scrollLoopRef.current = window.requestAnimationFrame(autoScroll)
        }
      }
      if (gesture.kind === 'marquee') {
        setMarquee({
          dayId: gesture.dayId,
          left: Math.min(gesture.startX, event.clientX),
          top: Math.min(gesture.startY, event.clientY),
          width: Math.abs(event.clientX - gesture.startX),
          height: Math.abs(event.clientY - gesture.startY),
        })
        return
      }
      return
    }
    const finishSelection = (itemId, blockType, additive) => {
      setSelection(current => {
        const key = blockType === 'time' ? 'times' : 'activities'
        const other = blockType === 'time' ? 'activities' : 'times'
        if (!additive) {
          return blockType === 'time'
            ? { times: [itemId], activities: [] }
            : { times: [], activities: [itemId] }
        }
        const has = current[key].includes(itemId)
        return {
          ...current,
          [key]: has ? current[key].filter(id => id !== itemId) : [...current[key], itemId],
          [other]: current[other],
        }
      })
      selectPlanItem?.(itemId)
    }
    const onCommit = event => {
      const gesture = gestureRef.current
      if (!gesture || event.pointerId !== gesture.pointerId) return
      gestureRef.current = null
      stopAutoScroll()
      clearExpandTimer()
      if (gesture.kind === 'marquee') {
        const box = {
          left: Math.min(gesture.startX, event.clientX),
          right: Math.max(gesture.startX, event.clientX),
          top: Math.min(gesture.startY, event.clientY),
          bottom: Math.max(gesture.startY, event.clientY),
        }
        const tiny = box.right - box.left < 4 && box.bottom - box.top < 4
        if (tiny) {
          if (!gesture.additive) setSelection(emptySelection())
        } else {
          const times = []
          const activities = []
          document.querySelectorAll(`[data-day-viewport="${gesture.dayId}"] [data-canvas-block]`).forEach(node => {
            if (!rectsIntersect(box, node.getBoundingClientRect())) return
            if (node.dataset.canvasBlock === 'time') times.push(node.dataset.itemId)
            if (node.dataset.canvasBlock === 'activity') activities.push(node.dataset.itemId)
          })
          setSelection(current => gesture.additive
            ? {
              times: [...new Set([...current.times, ...times])],
              activities: [...new Set([...current.activities, ...activities])],
            }
            : { times, activities })
        }
        setMarquee(null)
        return
      }
      if (gesture.kind === 'block' || !gesture.canDrag) {
        // Selecting text in a card is a native browser interaction. It must
        // not also change the Canvas selection or move map focus on release.
        if (hasNativeTextSelection(gesture.itemId)) {
          setDrag(null)
          return
        }
        finishSelection(gesture.itemId, gesture.blockType, gesture.additive)
        setDrag(null)
        return
      }
      // The legacy combined Pointer Runtime is selection-only. Card writes are
      // owned by the independent-card drag runtime and Card Operations.
      setDrag(null)
    }
    const onCancel = event => {
      const gesture = gestureRef.current
      if (!gesture) return
      if (event?.pointerId != null && event.pointerId !== gesture.pointerId) return
      if (pointerEndAction(event?.type || 'pointercancel') !== 'cancel' && event?.type !== 'lostpointercapture') return
      cancelActiveGesture()
    }
    window.addEventListener('pointermove', onMove, { passive: false })
    window.addEventListener('pointerup', onCommit)
    window.addEventListener('pointercancel', onCancel)
    window.addEventListener('lostpointercapture', onCancel)
    return () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onCommit)
      window.removeEventListener('pointercancel', onCancel)
      window.removeEventListener('lostpointercapture', onCancel)
    }
  }, [autoScroll, cancelActiveGesture, selectPlanItem])

  useEffect(() => {
    const onKey = event => {
      if (event.key !== 'Escape') return
      if (event.target?.closest?.('textarea, input, select, .assistantDrawer, .inlineAssistant')) return
      if (!drag && !marquee && !gestureRef.current && !selectionRef.current.times.length && !selectionRef.current.activities.length) return
      cancelActiveGesture()
      setSelection(emptySelection())
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [cancelActiveGesture, drag, marquee])

  const beginPointer = useCallback((event, info) => {
    if (event.button != null && event.button !== 0) return
    const handle = event.target.closest?.('[data-drag-handle]')
    const interactive = event.target.closest?.('input, textarea, select, summary, a, button')
    const gesturePolicy = pointerGesturePolicy({
      isHandle: Boolean(handle),
      isInteractive: Boolean(interactive),
      pointerType: event.pointerType,
    })
    clearReturnTimer()
    clearExpandTimer()
    if (info.kind === 'marquee') {
      if (interactive || event.target.closest?.('[data-canvas-block], [data-cw-card-id]')) return
      gestureRef.current = {
        kind: 'marquee',
        pointerId: event.pointerId,
        dayId: info.dayId,
        startX: event.clientX,
        startY: event.clientY,
        moved: false,
        additive: event.shiftKey,
        frozen: freezeGestureContext({
          tripId: app.activeTripId,
          planId: app.planId,
          planRevision: app.planRevision,
          selection: selectionRef.current,
          itemsById: itemsRef.current,
          days: daysRef.current,
        }),
      }
      return
    }
    if (gesturePolicy === 'ignore') return
    const block = event.currentTarget.getBoundingClientRect()
    gestureRef.current = {
      kind: 'block',
      pointerId: event.pointerId,
      itemId: info.itemId,
      blockType: info.blockType,
      dayId: info.dayId,
      startX: event.clientX,
      startY: event.clientY,
      originX: block.left + 12,
      originY: block.top + 8,
      moved: false,
      // A drag must begin from the dedicated handle. Card text remains selectable
      // and form controls retain their native interaction.
      canDrag: false,
      additive: event.shiftKey || event.metaKey || event.ctrlKey,
      frozen: freezeGestureContext({
        tripId: app.activeTripId,
        planId: app.planId,
        planRevision: app.planRevision,
        selection: selectionRef.current,
        itemsById: itemsRef.current,
        days: daysRef.current,
      }),
    }
    if (handle) {
      event.preventDefault()
      event.currentTarget.setPointerCapture?.(event.pointerId)
    }
  }, [app.activeTripId, app.planId, app.planRevision])

  const writeTimeDraft = useCallback((cardId, nextDraft) => {
    const next = { ...timeDraftsRef.current }
    if (nextDraft) next[cardId] = nextDraft
    else delete next[cardId]
    timeDraftsRef.current = next
    setTimeDrafts(next)
  }, [])

  const beginTimeEdit = useCallback(card => {
    if (!card?.id) return null
    const current = timeDraftsRef.current[card.id]
    const liveApp = appRef.current
    const currentScope = {
      sessionIdentity: liveApp.hasAccountSession ? `account:${liveApp.membershipId || ''}` : `membership:${liveApp.membershipId || ''}`,
      membershipId: liveApp.membershipId,
      tripId: liveApp.activeTripId,
      planId: liveApp.planId,
    }
    if (current?.scope && Object.entries(currentScope).every(([key, value]) => current.scope[key] === value)
      && (current.status === 'conflict' || current.status === 'unknown')) return current
    const draft = beginTimeDraft(card)
    if (draft) {
      const presenceOwner = beginOwnedPresence(liveApp, { cardType: 'time', cardId: card.id, activityKind: 'editing' })
      writeTimeDraft(card.id, { ...draft, scope: currentScope, presenceOwner })
    }
    return draft
  }, [writeTimeDraft])

  const timeDraftFor = useCallback(cardId => {
    const draft = timeDrafts[cardId]
    if (!draft) return null
    const liveApp = appRef.current
    const identity = liveApp.hasAccountSession ? `account:${liveApp.membershipId || ''}` : `membership:${liveApp.membershipId || ''}`
    if (draft.scope?.sessionIdentity !== identity
      || draft.scope?.membershipId !== liveApp.membershipId
      || draft.scope?.tripId !== liveApp.activeTripId
      || draft.scope?.planId !== liveApp.planId) return null
    return draft
  }, [timeDrafts])

  const updateTimeInput = useCallback((cardId, value) => {
    const current = timeDraftsRef.current[cardId]
    if (current) writeTimeDraft(cardId, updateTimeDraft(current, value))
  }, [writeTimeDraft])

  const setTimeComposition = useCallback((cardId, composing) => {
    const current = timeDraftsRef.current[cardId]
    if (current) writeTimeDraft(cardId, setTimeDraftComposition(current, composing))
  }, [writeTimeDraft])

  const setTimeFocus = useCallback((cardId, focused) => {
    const current = timeDraftsRef.current[cardId]
    if (current) writeTimeDraft(cardId, setTimeDraftFocus(current, focused))
  }, [writeTimeDraft])

  const cancelTimeEdit = useCallback(cardId => {
    const current = timeDraftsRef.current[cardId]
    if (cancelTimeDraft(current).kind === 'cancel') {
      writeTimeDraft(cardId, null)
      endOwnedPresence(current?.presenceOwner)
    }
  }, [writeTimeDraft])

  const commitTimeEdit = useCallback(async cardId => {
    const current = timeDraftsRef.current[cardId]
    const presenceOwner = current?.presenceOwner || null
    const committed = commitTimeDraft(current)
    if (committed.kind === 'composing' || committed.kind === 'already_submitted' || committed.kind === 'missing') return committed
    if (committed.kind === 'invalid') {
      writeTimeDraft(cardId, committed.draft)
      return committed
    }
    if (committed.kind === 'unchanged') {
      writeTimeDraft(cardId, null)
      endOwnedPresence(presenceOwner)
      return committed
    }
    writeTimeDraft(cardId, committed.draft)
    const app = appRef.current
    const operationScope = editingScopeFor(app)
    const card = (app.renderedWorkspaceSnapshot?.time_cards || []).find(candidate => candidate.id === cardId)
    const dayDate = card?.day_date || null
    const queued = app.submitCardOperations?.([committed.operation], {
      resources: [`time-lane:${dayDate || 'unknown'}`],
    })
    if (!queued?.result) {
      writeTimeDraft(cardId, {
        ...committed.draft,
        submitted: false,
        status: 'rejected',
        error: 'The itinerary could not be saved. Reopen the time and try again.',
      })
      return { kind: 'rejected' }
    }
    const submitted = {
      ...committed.draft,
      status: 'sending',
      operationId: queued.id,
    }
    writeTimeDraft(cardId, submitted)
    const outcome = await queued.result
    if (!scopeIsCurrent(operationScope)) return outcome
    endOwnedPresence(presenceOwner)
    const latest = timeDraftsRef.current[cardId]
    if (!latest || latest.operationId !== queued.id) return outcome
    if (outcome.outcome === 'acknowledged') {
      if (latest.operationId) app.dismissCardOperation?.(latest.operationId)
      writeTimeDraft(cardId, null)
      setSavedTimeCards(current => ({ ...current, [cardId]: true }))
      const timer = timeSaveTimersRef.current.get(cardId)
      if (timer) window.clearTimeout(timer)
      timeSaveTimersRef.current.set(cardId, window.setTimeout(() => {
        timeSaveTimersRef.current.delete(cardId)
        setSavedTimeCards(current => {
          const next = { ...current }
          delete next[cardId]
          return next
        })
      }, 1600))
      return outcome
    }
    if (outcome.outcome === 'conflicted') {
      writeTimeDraft(cardId, {
        ...latest,
        submitted: false,
        focused: false,
        status: 'conflict',
        error: outcome.failure?.message || 'This time card changed elsewhere.',
      })
      await app.refreshPlan?.().catch(() => null)
      return outcome
    }
    if (outcome.outcome === 'unknown') {
      writeTimeDraft(cardId, { ...latest, status: 'unknown', error: outcome.failure?.message || 'The server response was not received.' })
      return outcome
    }
    writeTimeDraft(cardId, {
      ...latest,
      submitted: false,
      focused: false,
      status: 'rejected',
      error: outcome.failure?.message || 'The server rejected this time change.',
    })
    return outcome
  }, [writeTimeDraft])

  const reapplyTimeConflict = useCallback(async cardId => {
    const draft = timeDraftFor(cardId)
    const app = appRef.current
    if (!draft || draft.status !== 'conflict') return null
    const identity = editingScopeFor(app)
    const refreshed = await app.refreshPlan?.().catch(() => null)
    if (workspaceIdentityChanged(identity, editingScopeFor(appRef.current))) return null
    const card = (refreshed?.workspace?.time_cards || appRef.current.workspaceSnapshot?.time_cards || [])
      .find(candidate => candidate.id === cardId)
    if (!card || !card.card_version) {
      writeTimeDraft(cardId, { ...draft, error: 'Refresh the workspace before reapplying this time.' })
      return null
    }
    const value = hourFromTimeInput(draft.value)
    const operation = updateTimeCardOperation(card, value)
    if (!operation) {
      writeTimeDraft(cardId, null)
      return { outcome: 'unchanged' }
    }
    const queued = app.submitCardOperations?.([operation], { resources: [`time-lane:${card.day_date || 'unknown'}`] })
    if (!queued?.result) return null
    writeTimeDraft(cardId, { ...draft, submitted: true, status: 'sending', operationId: queued.id, error: '' })
    const outcome = await queued.result
    if (!scopeIsCurrent(identity)) return outcome
    const latest = timeDraftsRef.current[cardId]
    if (!latest || latest.operationId !== queued.id) return outcome
    if (outcome.outcome === 'acknowledged') {
      writeTimeDraft(cardId, null)
      setSavedTimeCards(current => ({ ...current, [cardId]: true }))
    } else if (outcome.outcome === 'conflicted') {
      writeTimeDraft(cardId, { ...latest, submitted: false, status: 'conflict', error: outcome.failure?.message || 'This time card changed again.' })
      await app.refreshPlan?.().catch(() => null)
    } else if (outcome.outcome === 'unknown') {
      writeTimeDraft(cardId, { ...latest, status: 'unknown', error: outcome.failure?.message || 'The server response was not received.' })
    } else {
      writeTimeDraft(cardId, { ...latest, submitted: false, status: 'rejected', error: outcome.failure?.message || 'The server rejected this time change.' })
    }
    return outcome
  }, [timeDraftFor, writeTimeDraft])

  const discardTimeConflict = useCallback(cardId => {
    const draft = timeDraftsRef.current[cardId]
    if (draft?.operationId) appRef.current.dismissCardOperation?.(draft.operationId)
    writeTimeDraft(cardId, null)
  }, [writeTimeDraft])

  const retryTimeCard = useCallback(async (cardId, operationId) => {
    const app = appRef.current
    const operationScope = editingScopeFor(app)
    const result = await app.retryCardOperation?.(operationId)
    if (!scopeIsCurrent(operationScope)) return result
    const draft = timeDraftFor(cardId)
    if (!draft || draft.operationId !== operationId) return result
    if (result?.outcome === 'acknowledged') {
      writeTimeDraft(cardId, null)
      setSavedTimeCards(current => ({ ...current, [cardId]: true }))
    } else if (result?.outcome === 'conflicted') {
      writeTimeDraft(cardId, { ...draft, submitted: false, status: 'conflict', error: result.failure?.message || 'This time card changed elsewhere.' })
      await appRef.current.refreshPlan?.().catch(() => null)
    } else if (result?.outcome === 'rejected') {
      writeTimeDraft(cardId, { ...draft, submitted: false, status: 'rejected', error: result.failure?.message || 'The server rejected this time change.' })
    }
    return result
  }, [timeDraftFor, writeTimeDraft])

  const replacePresenceOwnerRef = useRef(null)
  const openReplace = useCallback(itemId => {
    setReplaceItemId(itemId)
    if (!itemId) {
      const owner = replacePresenceOwnerRef.current
      replacePresenceOwnerRef.current = null
      endOwnedPresence(owner)
      return
    }
    const item = itemsRef.current[itemId]
    replacePresenceOwnerRef.current = beginOwnedPresence(appRef.current, {
      cardType: 'activity',
      cardId: item?.activityCardId || itemId,
      activityKind: 'editing',
    })
  }, [])

  const onTimeKeyDown = useCallback((event, card) => {
    if (event.key === 'Escape') {
      event.preventDefault()
      cancelTimeEdit(card.id)
      return
    }
    if (event.key !== 'Enter' || event.nativeEvent?.isComposing || event.isComposing) return
    event.preventDefault()
    void commitTimeEdit(card.id)
  }, [cancelTimeEdit, commitTimeEdit])

  const onTimeInput = useCallback((card, value) => {
    updateTimeInput(card.id, value)
  }, [updateTimeInput])

  const timeCardSaveState = useCallback(cardId => {
    const draft = timeDraftFor(cardId)
    if (draft?.status === 'conflict') return { status: 'conflict', message: draft.error }
    if (draft?.status === 'rejected' || draft?.status === 'invalid') return { status: 'rejected', message: draft.error }
    const operation = (appRef.current.pendingCardOperations || []).find(attempt => attempt.payload?.some(command => command.card_id === cardId))
    if (operation?.status === 'unknown') return { status: 'unknown', message: operation.failure?.message || 'The server response was not received.', operationId: operation.id }
    if (operation?.status === 'conflicted') return { status: 'conflict', message: operation.failure?.message || 'This time card changed elsewhere.' }
    if (operation?.status === 'rejected') return { status: 'rejected', message: operation.failure?.message || 'The server rejected this time change.' }
    if (operation && ['queued', 'sending', 'acknowledged'].includes(operation.status)) return { status: 'saving' }
    if (savedTimeCards[cardId]) return { status: 'saved' }
    return null
  }, [savedTimeCards, timeDraftFor])

  const onDateChange = useCallback((item, dayDate) => {
    if (!itemCanEdit(item)) return
    const card = (appRef.current.workspaceSnapshot?.activity_cards || []).find(candidate => candidate.id === (item.activityCardId || item.id))
    if (!card || !dayDate || dayDate === card.day_date) return
    const operation = moveActivityCardOperation(card, { dayDate, beforeCardId: null })
    if (!operation) return
    const app = appRef.current
    const operationScope = editingScopeFor(app)
    const submitted = app.submitCardOperations?.([operation], { resources: [`card:activity:${card.id}`, cardLaneKey('activity', card.day_date), cardLaneKey('activity', dayDate)] })
    void submitted?.result.then(result => {
      if (!scopeIsCurrent(operationScope)) return
      if (result?.outcome === 'rejected' || result?.outcome === 'conflicted') setFeedback({ tone: 'rejected', text: result.failure?.message || 'The activity date was not changed.' })
      if (result?.outcome === 'conflicted') {
        setCardConflict({ kind: 'move', cardType: 'activity', cardId: card.id, operationId: submitted?.id, dayDate, beforeCardId: null, message: result.failure?.message || 'This activity changed elsewhere.' })
        void appRef.current.refreshPlan?.().catch(() => null)
      }
    })
  }, [])

  const requestRemove = useCallback(itemId => {
    setConfirmRemoveId(current => current === itemId ? null : itemId)
  }, [])

  const confirmRemove = useCallback(item => {
    if (!itemCanEdit(item)) return
    const card = (appRef.current.workspaceSnapshot?.activity_cards || []).find(candidate => candidate.id === (item.activityCardId || item.id))
    const operation = card ? deleteActivityCardOperation(card) : null
    setConfirmRemoveId(null)
    if (!operation) return
    const app = appRef.current
    const operationScope = editingScopeFor(app)
    const submitted = app.submitCardOperations?.([operation], { resources: [`card:activity:${card.id}`, cardLaneKey('activity', card.day_date)] })
    void submitted?.result.then(result => {
      if (!scopeIsCurrent(operationScope)) return
      if (result?.outcome === 'rejected' || result?.outcome === 'conflicted') setFeedback({ tone: 'rejected', text: result.failure?.message || 'The activity was not removed.' })
      if (result?.outcome === 'conflicted') {
        setCardConflict({ kind: 'delete', cardType: 'activity', cardId: card.id, operationId: submitted?.id, dayDate: card.day_date, beforeCardId: null, message: result.failure?.message || 'This activity changed elsewhere.' })
        void appRef.current.refreshPlan?.().catch(() => null)
      }
    })
  }, [])

  const refreshItinerary = useCallback(async () => {
    const live = appRef.current
    const requestTripId = live.activeTripId
    const requestPlanId = live.planId
    setFeedback({ tone: 'submitting', text: 'Refreshing itinerary…' })
    const result = live.refreshPlanRecovery
      ? await live.refreshPlanRecovery()
      : { ok: Boolean(await live.refreshPlan?.()), snapshotPending: false }
    if (appRef.current.activeTripId !== requestTripId || appRef.current.planId !== requestPlanId) return result
    if (!result?.ok) {
      setFeedback({ tone: 'refresh', text: 'Could not refresh the itinerary. Try again.' })
      setConflict(current => current ? { ...current, refreshFailed: true } : current)
      return result
    }
    attemptRef.current = null
    setFeedback({ tone: 'committed', text: 'Itinerary updated.' })
    setConflict(current => current ? { ...current, refreshFailed: false } : current)
    window.setTimeout(() => setFeedback(currentFeedback => currentFeedback?.tone === 'committed' ? null : currentFeedback), 1600)
    return result
  }, [])

  const retry = useCallback(async () => {
    const live = appRef.current
    const recovery = canvasRecoveryAction({
      pending: live.pendingA1Write,
      feedback,
      conflict,
    })
    if (recovery?.type === 'refresh') {
      await refreshItinerary()
      return
    }
    const pending = live.pendingA1Write
    if (pending?.status === 'unknown') {
      if (Array.isArray(pending.payload)) return submitOperations(pending.payload, pending)
      submittingRef.current = true
      setFeedback({ tone: 'submitting', text: 'Saving… This change is not on the plan yet.' })
      try {
        const result = await live.retryPendingA1Write()
        return applyWriteResult(pending, result)
      } finally {
        submittingRef.current = false
      }
    }
    const attempt = attemptRef.current
    if (!Array.isArray(attempt?.payload)) return
    return submitOperations(attempt.payload, attempt)
  }, [applyWriteResult, conflict, feedback, refreshItinerary, submitOperations])

  const reviewConflict = useCallback(() => {
    setConflict(current => reviewConflictState(current, appRef.current.planRevision))
  }, [])

  const discardConflict = useCallback(() => {
    setConflict(null)
  }, [])

  useEffect(() => {
    setConflict(current => conflictAfterSnapshotAdvance(current, app.planRevision))
  }, [app.planRevision])

  const requestReapply = useCallback(() => {
    const live = appRef.current
    const advanced = conflictAfterSnapshotAdvance(conflict, live.planRevision)
    if (advanced !== conflict) {
      setConflict(advanced)
      return
    }
    const decision = canReapplyIntent({
      conflict,
      pending: live.pendingA1Write,
      planSnapshotPending: live.planSnapshotPending,
      appliedRevision: live.planRevision,
      tripId: live.activeTripId,
      planId: live.planId,
    })
    if (!decision.ok) {
      if (decision.reason === 'refresh_required') refreshItinerary()
      else if (decision.reason === 'unresolved') {
        setFeedback({ tone: 'rejected', text: 'Finish or retry the current edit first.' })
      } else if (decision.reason === 'revision_changed') {
        setConflict(current => conflictAfterSnapshotAdvance(current, live.planRevision))
      }
      return
    }
    setConflict(current => current ? { ...current, confirming: true } : current)
  }, [conflict, refreshItinerary])

  const confirmReapply = useCallback(() => {
    if (!conflict?.operations || !conflict.confirming) return
    const live = appRef.current
    const advanced = conflictAfterSnapshotAdvance(conflict, live.planRevision)
    if (advanced !== conflict) {
      setConflict(advanced)
      return
    }
    const expectedRevision = reapplyExpectedRevision(conflict)
    const decision = canReapplyIntent({
      conflict,
      pending: live.pendingA1Write,
      planSnapshotPending: live.planSnapshotPending,
      appliedRevision: live.planRevision,
      tripId: live.activeTripId,
      planId: live.planId,
    })
    if (!decision.ok || expectedRevision == null) {
      setConflict(current => current ? {
        ...conflictAfterSnapshotAdvance(current, live.planRevision),
        refreshFailed: decision.reason === 'refresh_required',
      } : current)
      if (decision.reason === 'refresh_required') refreshItinerary()
      return
    }
    submitOperations(conflict.operations, {
      kind: 'direct_edit',
      tripId: conflict.tripId || live.activeTripId,
      planId: conflict.planId || live.planId,
      expectedRevision,
    })
  }, [conflict, refreshItinerary, submitOperations])

  const onDayScroll = useCallback((dayId, node) => {
    scrollTopsRef.current[dayId] = node.scrollTop
  }, [])

  const restoreScroll = useCallback(node => {
    if (!node) return
    const dayId = node.dataset.dayViewport
    const top = scrollTopsRef.current[dayId]
    if (Number.isFinite(top)) node.scrollTop = top
  }, [])

  return {
    selection,
    drag,
    cardDrag,
    cardConflict,
    previewSnapshot,
    beginCardDrag,
    hoverCardTarget,
    finishCardDrag,
    cancelCardDrag,
    moveCardBy,
    moveCardToDate,
    reapplyCardConflict,
    discardCardConflict,
    marquee,
    feedback,
    conflict,
    timeDraft: timeDraftFor,
    hasUnsubmittedTimeEdits: hasUnsubmittedTimeEdits(Object.fromEntries(
      Object.keys(timeDrafts)
        .map(cardId => [cardId, timeDraftFor(cardId)])
        .filter(([, draft]) => draft),
    )),
    beginTimeEdit,
    updateTimeInput,
    setTimeComposition,
    setTimeFocus,
    cancelTimeEdit,
    commitTimeEdit,
    reapplyTimeConflict,
    discardTimeConflict,
    timeCardSaveState,
    workspacePresence: app.workspacePresence || [],
    membershipId: app.membershipId,
    canEditIndependentTime: Boolean(app.activeTripId && app.membershipId && app.planId),
    retryTimeCard,
    replaceItemId,
    requestChangeItemId,
    confirmRemoveId,
    beginPointer,
    onTimeKeyDown,
    onTimeInput,
    onDateChange,
    requestRemove,
    confirmRemove,
    openReplace,
    closeReplace: () => openReplace(null),
    openRequestChange: setRequestChangeItemId,
    dismissFeedback: () => setFeedback(null),
    reviewConflict,
    discardConflict,
    retry,
    refreshItinerary,
    requestReapply,
    confirmReapply,
    cancelReapply: () => setConflict(current => current ? { ...current, confirming: false } : current),
    recovery: canvasRecoveryAction({
      pending: app.pendingA1Write,
      feedback,
      conflict,
    }),
    reapplyDecision: canReapplyIntent({
      conflict,
      pending: app.pendingA1Write,
      planSnapshotPending: app.planSnapshotPending,
      appliedRevision: app.planRevision,
      tripId: app.activeTripId,
      planId: app.planId,
    }),
    onDayScroll,
    restoreScroll,
    isSelected: (itemId, blockType) => (blockType === 'time' ? selection.times : selection.activities).includes(itemId),
  }
}
