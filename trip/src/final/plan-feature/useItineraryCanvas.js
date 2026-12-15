import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  freezeGestureContext,
  pointerEndAction,
  pointerGesturePolicy,
  resetWorkspaceEditingState,
  resolveGestureFinish,
  resolveTargetDay,
  resolveTargetItem,
  workspaceIdentityChanged,
} from './canvasGestureContract.js'
import { itemCanEdit, liveEditPermissionRecheck } from './a2CollaborationContract.js'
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
  describeDrop,
  dragModeFor,
  dragSources,
  hourFromDragDelta,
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
import { cardLaneKey, cardMoveIsNoop, createCardMoveOperation, normalizeCardDropTarget, previewCardMove } from './cardDragContract.js'

const emptySelection = () => ({ times: [], activities: [] })

function dragDelta(mode, primary, deltaY, targetDay) {
  if (mode === 'activity') return 0
  if (mode === 'combined' && targetDay?.dayDate && targetDay.dayDate !== primary.dayDate) return 0
  const nextHour = hourFromDragDelta(primary.startHour, deltaY)
  if (nextHour == null) return 0
  return Math.round((nextHour - Number(primary.startHour)) * 100) / 100
}

const reducedMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches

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
  const timeSaveTimersRef = useRef(new Map())
  const submittingRef = useRef(false)
  const scrollTopsRef = useRef({})
  const expandTimerRef = useRef(null)
  const returnTimerRef = useRef(0)
  const pointerRef = useRef({ x: 0, y: 0 })
  const scrollLoopRef = useRef(0)
  selectionRef.current = selection
  timeDraftsRef.current = timeDrafts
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

  const workspaceRef = useRef({ tripId: app.activeTripId, planId: app.planId })
  const identityRef = useRef({
    tripId: app.activeTripId,
    planId: app.planId,
    planRevision: app.planRevision,
  })
  const appRef = useRef(app)
  identityRef.current = {
    tripId: app.activeTripId,
    planId: app.planId,
    planRevision: app.planRevision,
  }
  appRef.current = app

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
    cardDragRef.current = { source, target: null }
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
    if (canceled || !rawTarget || rawTarget.cardType !== active.source.cardType) {
      if (!canceled) setFeedback({ tone: 'preview', text: 'No valid lane target. The card stayed in place.' })
      return null
    }
    const liveApp = appRef.current
    const snapshot = liveApp.renderedWorkspaceSnapshot || liveApp.workspaceSnapshot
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
    if (!result || result.outcome === 'rejected' || result.outcome === 'conflicted') {
      setFeedback({ tone: 'rejected', text: result?.failure?.message || 'The card position was not saved.' })
      if (result?.outcome === 'conflicted') {
        setCardConflict({
          kind: 'move', cardType: active.source.cardType, cardId: active.source.cardId,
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
    cardDragRef.current = null
    setCardDrag(null)
  }, [])

  const moveCardBy = useCallback(async (cardType, cardId, delta) => {
    const liveApp = appRef.current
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
    if (result?.outcome === 'rejected' || result?.outcome === 'conflicted') {
      setFeedback({ tone: 'rejected', text: result.failure?.message || 'The card position was not saved.' })
      if (result.outcome === 'conflicted') {
        setCardConflict({ kind: 'move', cardType, cardId, dayDate: operation.day_date, beforeCardId: operation.before_card_id, message: result.failure?.message || 'This card changed elsewhere.' })
        await liveApp.refreshPlan?.().catch(() => null)
      }
    }
    return result
  }, [])

  const moveCardToDate = useCallback(async (cardType, cardId, dayDate) => {
    const liveApp = appRef.current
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
    if (result?.outcome === 'rejected' || result?.outcome === 'conflicted') {
      setFeedback({ tone: 'rejected', text: result.failure?.message || 'The card date was not changed.' })
      if (result.outcome === 'conflicted') {
        setCardConflict({ kind: 'move', cardType, cardId, dayDate, beforeCardId: null, message: result.failure?.message || 'This card changed elsewhere.' })
        await liveApp.refreshPlan?.().catch(() => null)
      }
    }
    return result
  }, [])

  const reapplyCardConflict = useCallback(async () => {
    const unresolved = cardConflict
    if (!unresolved) return null
    const liveApp = appRef.current
    const snapshot = liveApp.workspaceSnapshot
    const cards = unresolved.cardType === 'time' ? snapshot?.time_cards : snapshot?.activity_cards
    const card = cards?.find(candidate => candidate.id === unresolved.cardId)
    if (!card) {
      setFeedback({ tone: 'rejected', text: 'This card no longer exists. The saved move was discarded.' })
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
    if (result?.outcome === 'conflicted') {
      setCardConflict({ ...unresolved, message: result.failure?.message || 'The card changed again.' })
      await liveApp.refreshPlan?.().catch(() => null)
    } else if (result?.outcome === 'rejected') setFeedback({ tone: 'rejected', text: result.failure?.message || 'The reapply was rejected.' })
    return result
  }, [cardConflict])

  const discardCardConflict = useCallback(() => setCardConflict(null), [])

  const previewSnapshot = useMemo(() => {
    if (!cardDrag?.target) return null
    const snapshot = app.renderedWorkspaceSnapshot || app.workspaceSnapshot
    return previewCardMove(snapshot, cardDrag, cardDrag.target)
  }, [app.renderedWorkspaceSnapshot, app.workspaceSnapshot, cardDrag])
  useEffect(() => () => {
    cancelActiveGesture()
    timeSaveTimersRef.current.forEach(timer => window.clearTimeout(timer))
    timeSaveTimersRef.current.clear()
  }, [cancelActiveGesture])

  useEffect(() => {
    const previous = workspaceRef.current
    if (workspaceIdentityChanged(previous, { tripId: app.activeTripId, planId: app.planId })) {
      resetEditingSurfaces()
    }
    workspaceRef.current = { tripId: app.activeTripId, planId: app.planId }
  }, [app.activeTripId, app.planId, resetEditingSurfaces])

  const outcomeBelongsHere = attempt => (
    attempt
    && attempt.tripId === appRef.current.activeTripId
    && attempt.planId === appRef.current.planId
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

  const readHover = (x, y, frozen) => {
    const hit = document.elementFromPoint(x, y)
    const block = hit?.closest?.('[data-canvas-block]')
    const viewport = hit?.closest?.('[data-day-viewport]')
    const head = hit?.closest?.('[data-day-head]')
    const dayId = block?.dataset.dayId || viewport?.dataset.dayId || head?.dataset.dayId || null
    const liveDays = Object.fromEntries((daysRef.current || []).map(day => [day.id, day]))
    const targetDay = resolveTargetDay(dayId, frozen, liveDays)
    const targetItem = resolveTargetItem(block?.dataset.itemId, frozen)
    return { targetItem, targetDay }
  }

  const describeFromGesture = (gesture, x, y) => {
    const frozen = gesture.frozen
    const primary = frozen?.itemsById?.[gesture.itemId]
    if (!primary) return null
    const mode = dragModeFor(frozen.selection, gesture.itemId, gesture.blockType)
      || (gesture.blockType === 'time' ? 'time' : 'activity')
    const sources = dragSources(mode, frozen.selection, frozen.itemsById, gesture.itemId)
    const hover = readHover(x, y, frozen)
    const deltaHours = dragDelta(mode, primary, y - gesture.startY, hover.targetDay)
    const drop = describeDrop({
      mode,
      sources,
      primary,
      targetItem: hover.targetItem,
      targetDay: hover.targetDay,
      deltaHours,
    })
    return {
      itemId: primary.id,
      title: primary.title,
      mode,
      sourceItemIds: sources.map(item => item.id),
      sourceItems: sources.map(item => ({
        id: item.id,
        title: item.title,
        place: item.place,
        startHour: item.startHour,
        durationMin: item.durationMin,
      })),
      // Keep the pointer in view instead of covering it with the lifted preview.
      x: x + 14,
      y: y + 14,
      originX: gesture.originX,
      originY: gesture.originY,
      type: drop.type,
      label: drop.label,
      operations: drop.operations,
      targetItemId: hover.targetItem?.id || null,
      targetDayId: hover.targetDay?.id || null,
      phase: 'dragging',
      drop,
    }
  }

  const updateDrag = useCallback((gesture, x, y) => {
    const latest = describeFromGesture(gesture, x, y)
    if (!latest) return
    const headId = document.elementFromPoint(x, y)?.closest?.('[data-day-head]')?.dataset.dayId
    if (headId && !openDaysRef.current.includes(headId)) {
      if (expandTimerRef.current?.id !== headId) {
        clearExpandTimer()
        const timer = window.setTimeout(() => {
          setOpenDays(current => current.includes(headId) ? current : [...current, headId])
        }, 280)
        expandTimerRef.current = { id: headId, timer }
      }
    }
    setDrag(latest)
  }, [setOpenDays])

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
      event.preventDefault()
      updateDrag(gesture, event.clientX, event.clientY)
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
    const returnOverlay = (latest, gesture) => {
      const delay = reducedMotion() ? 0 : 180
      setDrag({
        ...latest,
        phase: 'returning',
        x: gesture.originX,
        y: gesture.originY,
      })
      clearReturnTimer()
      returnTimerRef.current = window.setTimeout(() => {
        setDrag(current => (current?.phase === 'returning' ? null : current))
        returnTimerRef.current = 0
      }, delay)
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
      if (!gesture.canDrag) {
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
      const latest = describeFromGesture(gesture, event.clientX, event.clientY)
      const finish = resolveGestureFinish({
        action: 'commit',
        gesture,
        drop: latest?.drop,
        liveIdentity: identityRef.current,
      })
      if (finish.kind === 'select') {
        finishSelection(gesture.itemId, gesture.blockType, gesture.additive)
        setDrag(null)
        return
      }
      if (finish.kind === 'abandoned') {
        setDrag(null)
        setFeedback({ tone: 'preview', text: 'This trip changed, so the drag was discarded.' })
        window.setTimeout(() => setFeedback(currentFeedback => currentFeedback?.text === 'This trip changed, so the drag was discarded.' ? null : currentFeedback), 1600)
        return
      }
      if (finish.kind === 'stale') {
        setDrag(null)
        if (finish.operations?.length) {
          setConflict(conflictFromStaleAttempt({
            payload: finish.operations,
            tripId: gesture.frozen?.identity?.tripId || identityRef.current.tripId,
            planId: gesture.frozen?.identity?.planId || identityRef.current.planId,
          }, {
            message: 'The plan changed while you were dragging. Review the latest itinerary, then reapply this edit if you still want it.',
          }))
        }
        setFeedback({ tone: 'rejected', text: 'The plan changed. Review, then reapply if you still want this.' })
        return
      }
      if (finish.kind === 'protected') {
        returnOverlay(latest, gesture)
        setFeedback({ tone: 'rejected', text: finish.label || latest.label })
        window.setTimeout(() => setFeedback(currentFeedback => currentFeedback?.text === (finish.label || latest.label) ? null : currentFeedback), 1800)
        return
      }
      if (finish.kind !== 'submit') {
        returnOverlay(latest, gesture)
        if (latest?.type === 'noop' || latest?.type === 'invalid') {
          setFeedback({ tone: 'preview', text: latest.label })
          window.setTimeout(() => setFeedback(currentFeedback => currentFeedback?.text === latest.label ? null : currentFeedback), 1200)
        }
        return
      }
      const liveCheck = liveEditPermissionRecheck({
        operations: finish.operations,
        liveItemsById: itemsRef.current,
        frozenItemsById: gesture.frozen?.itemsById,
      })
      if (liveCheck.kind === 'blocked') {
        returnOverlay(latest, gesture)
        setFeedback({ tone: 'rejected', text: liveCheck.label })
        window.setTimeout(() => setFeedback(currentFeedback => currentFeedback?.text === liveCheck.label ? null : currentFeedback), 1800)
        return
      }
      if (liveCheck.kind === 'stale') {
        setDrag(null)
        if (finish.operations?.length) {
          setConflict(conflictFromStaleAttempt({
            payload: finish.operations,
            tripId: gesture.frozen?.identity?.tripId || identityRef.current.tripId,
            planId: gesture.frozen?.identity?.planId || identityRef.current.planId,
          }, { message: liveCheck.label }))
        }
        setFeedback({ tone: 'rejected', text: liveCheck.label })
        return
      }
      setDrag(null)
      setFeedback({ tone: 'preview', text: latest.label })
      submitOperations(finish.operations, finish.attempt)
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
  }, [autoScroll, cancelActiveGesture, selectPlanItem, submitOperations, updateDrag])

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
      canDrag: gesturePolicy === 'drag',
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
    if (draft) writeTimeDraft(card.id, { ...draft, scope: currentScope })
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
    if (cancelTimeDraft(current).kind === 'cancel') writeTimeDraft(cardId, null)
  }, [writeTimeDraft])

  const commitTimeEdit = useCallback(async cardId => {
    const current = timeDraftsRef.current[cardId]
    const committed = commitTimeDraft(current)
    if (committed.kind === 'composing' || committed.kind === 'already_submitted' || committed.kind === 'missing') return committed
    if (committed.kind === 'invalid') {
      writeTimeDraft(cardId, committed.draft)
      return committed
    }
    if (committed.kind === 'unchanged') {
      writeTimeDraft(cardId, null)
      return committed
    }
    writeTimeDraft(cardId, committed.draft)
    const app = appRef.current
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
    const latest = timeDraftsRef.current[cardId]
    if (!latest || latest.operationId !== queued.id) return outcome
    if (outcome.outcome === 'acknowledged') {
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
    const identity = `${app.activeTripId}:${app.planId}:${app.membershipId}`
    const refreshed = await app.refreshPlan?.().catch(() => null)
    if (`${appRef.current.activeTripId}:${appRef.current.planId}:${appRef.current.membershipId}` !== identity) return null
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

  const discardTimeConflict = useCallback(cardId => writeTimeDraft(cardId, null), [writeTimeDraft])

  const retryTimeCard = useCallback(async (cardId, operationId) => {
    const app = appRef.current
    const result = await app.retryCardOperation?.(operationId)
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
    const submitted = app.submitCardOperations?.([operation], { resources: [`card:activity:${card.id}`, cardLaneKey('activity', card.day_date), cardLaneKey('activity', dayDate)] })
    void submitted?.result.then(result => {
      if (result?.outcome === 'rejected' || result?.outcome === 'conflicted') setFeedback({ tone: 'rejected', text: result.failure?.message || 'The activity date was not changed.' })
      if (result?.outcome === 'conflicted') {
        setCardConflict({ kind: 'move', cardType: 'activity', cardId: card.id, dayDate, beforeCardId: null, message: result.failure?.message || 'This activity changed elsewhere.' })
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
    const submitted = appRef.current.submitCardOperations?.([operation], { resources: [`card:activity:${card.id}`, cardLaneKey('activity', card.day_date)] })
    void submitted?.result.then(result => {
      if (result?.outcome === 'rejected' || result?.outcome === 'conflicted') setFeedback({ tone: 'rejected', text: result.failure?.message || 'The activity was not removed.' })
      if (result?.outcome === 'conflicted') {
        setCardConflict({ kind: 'delete', cardType: 'activity', cardId: card.id, dayDate: card.day_date, beforeCardId: null, message: result.failure?.message || 'This activity changed elsewhere.' })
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
    beginTimeEdit,
    updateTimeInput,
    setTimeComposition,
    setTimeFocus,
    cancelTimeEdit,
    commitTimeEdit,
    reapplyTimeConflict,
    discardTimeConflict,
    timeCardSaveState,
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
    openReplace: setReplaceItemId,
    closeReplace: () => setReplaceItemId(null),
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
