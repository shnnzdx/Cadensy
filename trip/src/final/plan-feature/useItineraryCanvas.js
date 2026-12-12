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
  buildDurationOperation,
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
  const [marquee, setMarquee] = useState(null)
  const [feedback, setFeedback] = useState(null)
  const [conflict, setConflict] = useState(null)
  const [replaceItemId, setReplaceItemId] = useState(null)
  const [requestChangeItemId, setRequestChangeItemId] = useState(null)
  const [confirmRemoveId, setConfirmRemoveId] = useState(null)
  const gestureRef = useRef(null)
  const selectionRef = useRef(selection)
  const openDaysRef = useRef(openDays)
  const itemsRef = useRef({})
  const daysRef = useRef(days)
  const attemptRef = useRef(null)
  const submittingRef = useRef(false)
  const scrollTopsRef = useRef({})
  const expandTimerRef = useRef(null)
  const returnTimerRef = useRef(0)
  const pointerRef = useRef({ x: 0, y: 0 })
  const scrollLoopRef = useRef(0)
  selectionRef.current = selection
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
    stopAutoScroll()
    clearExpandTimer()
    clearReturnTimer()
    setDrag(null)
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
  useEffect(() => () => {
    cancelActiveGesture()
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
      if (interactive || event.target.closest?.('[data-canvas-block]')) return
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

  const onTimeKeyDown = useCallback((event, item) => {
    if (event.key === 'Escape') {
      setSelection(emptySelection())
      return
    }
    if (!itemCanEdit(item)) return
    if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return
    event.preventDefault()
    const base = snapQuarterHour(item.startHour)
    const next = canonicalHour(base + (event.key === 'ArrowUp' ? -0.25 : 0.25))
    const operation = buildTimeOperation(item, next)
    if (!operation) return
    submitOperations([operation], { expectedRevision: appRef.current.planRevision })
  }, [submitOperations])

  const onTimeInput = useCallback((item, value) => {
    if (!itemCanEdit(item)) return
    const operation = buildTimeOperation(item, hourFromTimeInput(value))
    if (!operation) return
    submitOperations([operation], { expectedRevision: appRef.current.planRevision })
  }, [submitOperations])

  const onDurationChange = useCallback((item, minutes) => {
    if (!itemCanEdit(item)) return
    const operation = buildDurationOperation(item, minutes)
    if (!operation) return
    submitOperations([operation], { expectedRevision: appRef.current.planRevision })
  }, [submitOperations])

  const onDateChange = useCallback((item, dayDate) => {
    if (!itemCanEdit(item)) return
    const operation = buildDateOperation(item, dayDate)
    if (!operation) return
    submitOperations([operation], { expectedRevision: appRef.current.planRevision })
  }, [submitOperations])

  const requestRemove = useCallback(itemId => {
    setConfirmRemoveId(current => current === itemId ? null : itemId)
  }, [])

  const confirmRemove = useCallback(item => {
    if (!itemCanEdit(item)) return
    const operation = buildDeleteOperation(item)
    setConfirmRemoveId(null)
    if (!operation) return
    submitOperations([operation], { expectedRevision: appRef.current.planRevision })
  }, [submitOperations])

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
    marquee,
    feedback,
    conflict,
    replaceItemId,
    requestChangeItemId,
    confirmRemoveId,
    beginPointer,
    onTimeKeyDown,
    onTimeInput,
    onDurationChange,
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
