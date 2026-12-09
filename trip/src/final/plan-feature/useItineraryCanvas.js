import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  buildDateOperation,
  buildDeleteOperation,
  buildDurationOperation,
  buildTimeOperation,
  canonicalHour,
  createIdempotencyKey,
  describeDrop,
  dragModeFor,
  dragSources,
  hourFromDragDelta,
  hourFromTimeInput,
  rectsIntersect,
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

export function useItineraryCanvas({ app, days, openDays, setOpenDays, selectPlanItem }) {
  const [selection, setSelection] = useState(emptySelection)
  const [drag, setDrag] = useState(null)
  const [marquee, setMarquee] = useState(null)
  const [feedback, setFeedback] = useState(null)
  const [conflict, setConflict] = useState(null)
  const [replaceItemId, setReplaceItemId] = useState(null)
  const [confirmRemoveId, setConfirmRemoveId] = useState(null)
  const gestureRef = useRef(null)
  const selectionRef = useRef(selection)
  const openDaysRef = useRef(openDays)
  const itemsRef = useRef({})
  const attemptRef = useRef(null)
  const submittingRef = useRef(false)
  const scrollTopsRef = useRef({})
  const expandTimerRef = useRef(null)
  const pointerRef = useRef({ x: 0, y: 0 })
  const scrollLoopRef = useRef(0)
  selectionRef.current = selection
  openDaysRef.current = openDays

  const pendingIds = useMemo(() => {
    const ids = new Set()
    for (const round of app.activeRounds || []) {
      if (round.status === 'open' && round.itemId) ids.add(round.itemId)
    }
    for (const proposal of app.activeProposals || []) {
      if (['waiting_affected_members', 'escalated'].includes(proposal.status) && proposal.sourceItemId) {
        ids.add(proposal.sourceItemId)
      }
    }
    return ids
  }, [app.activeProposals, app.activeRounds])

  const itemsById = useMemo(() => {
    const map = {}
    for (const day of days || []) {
      for (const item of day.items || []) {
        map[item.id] = {
          ...item,
          dayId: day.id,
          dayLabel: day.label,
          pending: pendingIds.has(item.id),
        }
      }
    }
    return map
  }, [days, pendingIds])
  itemsRef.current = itemsById

  const daysById = useMemo(() => Object.fromEntries((days || []).map(day => [day.id, day])), [days])

  useEffect(() => {
    const ids = new Set(Object.keys(itemsById))
    setSelection(current => ({
      times: current.times.filter(id => ids.has(id)),
      activities: current.activities.filter(id => ids.has(id)),
    }))
    if (replaceItemId && !ids.has(replaceItemId)) setReplaceItemId(null)
    if (confirmRemoveId && !ids.has(confirmRemoveId)) setConfirmRemoveId(null)
  }, [confirmRemoveId, itemsById, replaceItemId])

  useEffect(() => () => {
    if (expandTimerRef.current) window.clearTimeout(expandTimerRef.current)
    if (scrollLoopRef.current) window.cancelAnimationFrame(scrollLoopRef.current)
  }, [])

  const finishAttempt = (outcome, failure) => {
    if (!attemptRef.current) return
    if (outcome === 'unknown' || failure?.retrySameKey) return
    attemptRef.current = { ...attemptRef.current, done: true }
  }

  const submitOperations = useCallback(async (operations, fingerprint) => {
    if (!operations?.length || submittingRef.current) return null
    if (app.planRevision == null) {
      setFeedback({ tone: 'rejected', text: 'The plan is still loading.' })
      return null
    }
    const current = attemptRef.current
    if (!current || current.fingerprint !== fingerprint || current.done) {
      attemptRef.current = {
        fingerprint,
        key: createIdempotencyKey(),
        expectedRevision: app.planRevision,
        operations,
        done: false,
      }
    }
    const attempt = attemptRef.current
    submittingRef.current = true
    setFeedback({ tone: 'submitting', text: 'Saving… This change is not on the plan yet.' })
    try {
      const result = await app.submitDirectEdit({
        operations: attempt.operations,
        idempotencyKey: attempt.key,
        expectedRevision: attempt.expectedRevision,
      })
      if (!result || result.outcome === 'ignored') {
        setFeedback(null)
        return result
      }
      if (result.outcome === 'committed' || result.outcome === 'replayed') {
        finishAttempt(result.outcome)
        setConflict(null)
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
      finishAttempt(result.outcome, result.failure)
      if (result.failure?.kind === 'stale') {
        setConflict({
          message: result.failure.message,
          operations: attempt.operations,
        })
      } else {
        setConflict(null)
      }
      setFeedback({ tone: 'rejected', text: result.failure?.message || 'The plan was not changed.' })
      return result
    } finally {
      submittingRef.current = false
    }
  }, [app])

  const stopAutoScroll = () => {
    if (scrollLoopRef.current) window.cancelAnimationFrame(scrollLoopRef.current)
    scrollLoopRef.current = 0
  }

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

  const readHover = (x, y) => {
    const hit = document.elementFromPoint(x, y)
    const block = hit?.closest?.('[data-canvas-block]')
    const viewport = hit?.closest?.('[data-day-viewport]')
    const head = hit?.closest?.('[data-day-head]')
    const dayId = block?.dataset.dayId || viewport?.dataset.dayId || head?.dataset.dayId || null
    const day = dayId ? daysById[dayId] : null
    const targetItem = block?.dataset.itemId ? itemsRef.current[block.dataset.itemId] : null
    return {
      day,
      targetItem,
      targetDay: day ? {
        id: day.id,
        label: day.label,
        dayDate: targetItem?.dayId === day.id
          ? targetItem.dayDate
          : (day.items?.[0]?.dayDate || null),
      } : null,
    }
  }

  const updateDrag = useCallback((gesture, x, y) => {
    const primary = itemsRef.current[gesture.itemId]
    if (!primary) return
    const mode = dragModeFor(selectionRef.current, gesture.itemId, gesture.blockType)
      || (gesture.blockType === 'time' ? 'time' : 'activity')
    const sources = dragSources(mode, selectionRef.current, itemsRef.current, gesture.itemId)
    const hover = readHover(x, y)
    const deltaHours = dragDelta(mode, primary, y - gesture.startY, hover.targetDay)
    const drop = describeDrop({
      mode,
      sources,
      primary,
      targetItem: hover.targetItem,
      targetDay: hover.targetDay,
      deltaHours,
    })
    const headId = document.elementFromPoint(x, y)?.closest?.('[data-day-head]')?.dataset.dayId
    if (headId && !openDaysRef.current.includes(headId)) {
      if (expandTimerRef.current?.id !== headId) {
        if (expandTimerRef.current) window.clearTimeout(expandTimerRef.current.timer)
        const timer = window.setTimeout(() => {
          setOpenDays(current => current.includes(headId) ? current : [...current, headId])
        }, 280)
        expandTimerRef.current = { id: headId, timer }
      }
    }
    setDrag({
      itemId: primary.id,
      title: primary.title,
      mode,
      x,
      y,
      originX: gesture.originX,
      originY: gesture.originY,
      type: drop.type,
      label: drop.label,
      operations: drop.operations,
      targetItemId: hover.targetItem?.id || null,
      targetDayId: hover.targetDay?.id || null,
      phase: 'dragging',
    })
  }, [daysById, setOpenDays])

  useEffect(() => {
    const onMove = event => {
      const gesture = gestureRef.current
      if (!gesture || event.pointerId !== gesture.pointerId) return
      pointerRef.current = { x: event.clientX, y: event.clientY }
      const distance = Math.hypot(event.clientX - gesture.startX, event.clientY - gesture.startY)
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
    const onUp = event => {
      const gesture = gestureRef.current
      if (!gesture || event.pointerId !== gesture.pointerId) return
      gestureRef.current = null
      stopAutoScroll()
      if (expandTimerRef.current) {
        window.clearTimeout(expandTimerRef.current.timer)
        expandTimerRef.current = null
      }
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
      if (!gesture.moved) {
        finishSelection(gesture.itemId, gesture.blockType, gesture.additive)
        setDrag(null)
        return
      }
      const latest = dragFromEvent(gesture, event.clientX, event.clientY)
      if (!latest?.operations?.length) {
        const delay = reducedMotion() ? 0 : 180
        setDrag({
          ...latest,
          phase: 'returning',
          x: gesture.originX,
          y: gesture.originY,
        })
        window.setTimeout(() => setDrag(null), delay)
        if (latest?.type === 'noop' || latest?.type === 'invalid') {
          setFeedback({ tone: 'preview', text: latest.label })
          window.setTimeout(() => setFeedback(currentFeedback => currentFeedback?.text === latest.label ? null : currentFeedback), 1200)
        }
        return
      }
      setDrag(null)
      setFeedback({ tone: 'preview', text: latest.label })
      submitOperations(latest.operations, JSON.stringify(latest.operations))
    }
    const dragFromEvent = (gesture, x, y) => {
      const primary = itemsRef.current[gesture.itemId]
      if (!primary) return null
      const mode = dragModeFor(selectionRef.current, gesture.itemId, gesture.blockType)
        || (gesture.blockType === 'time' ? 'time' : 'activity')
      const sources = dragSources(mode, selectionRef.current, itemsRef.current, gesture.itemId)
      const hover = readHover(x, y)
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
        x,
        y,
        originX: gesture.originX,
        originY: gesture.originY,
        type: drop.type,
        label: drop.label,
        operations: drop.operations,
        targetItemId: hover.targetItem?.id || null,
        targetDayId: hover.targetDay?.id || null,
        phase: 'dragging',
      }
    }
    window.addEventListener('pointermove', onMove, { passive: false })
    window.addEventListener('pointerup', onUp)
    window.addEventListener('pointercancel', onUp)
    return () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
      window.removeEventListener('pointercancel', onUp)
    }
  }, [autoScroll, selectPlanItem, submitOperations, updateDrag])

  useEffect(() => {
    const onKey = event => {
      if (event.key !== 'Escape') return
      if (event.target?.closest?.('textarea, input, select, .assistantDrawer, .inlineAssistant')) return
      if (!drag && !marquee && !selectionRef.current.times.length && !selectionRef.current.activities.length && !conflict) return
      gestureRef.current = null
      stopAutoScroll()
      setDrag(null)
      setMarquee(null)
      setSelection(emptySelection())
      setConflict(null)
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [conflict, drag, marquee])

  const beginPointer = useCallback((event, info) => {
    if (event.button != null && event.button !== 0) return
    const handle = event.target.closest?.('[data-drag-handle]')
    const interactive = event.target.closest?.('input, textarea, select, a, button')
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
      }
      return
    }
    if (event.pointerType === 'touch' && !handle) return
    if (interactive && !handle) return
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
      additive: event.shiftKey || event.metaKey || event.ctrlKey,
    }
    event.currentTarget.setPointerCapture?.(event.pointerId)
  }, [])

  const onTimeKeyDown = useCallback((event, item) => {
    if (event.key === 'Escape') {
      setSelection(emptySelection())
      return
    }
    if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return
    event.preventDefault()
    const base = snapQuarterHour(item.startHour)
    const next = canonicalHour(base + (event.key === 'ArrowUp' ? -0.25 : 0.25))
    const operation = buildTimeOperation(item, next)
    if (!operation) return
    submitOperations([operation], JSON.stringify(operation))
  }, [submitOperations])

  const onTimeInput = useCallback((item, value) => {
    const operation = buildTimeOperation(item, hourFromTimeInput(value))
    if (!operation) return
    submitOperations([operation], JSON.stringify(operation))
  }, [submitOperations])

  const onDurationChange = useCallback((item, minutes) => {
    const operation = buildDurationOperation(item, minutes)
    if (!operation) return
    submitOperations([operation], JSON.stringify(operation))
  }, [submitOperations])

  const onDateChange = useCallback((item, dayDate) => {
    const operation = buildDateOperation(item, dayDate)
    if (!operation) return
    submitOperations([operation], JSON.stringify(operation))
  }, [submitOperations])

  const requestRemove = useCallback(itemId => {
    setConfirmRemoveId(current => current === itemId ? null : itemId)
  }, [])

  const confirmRemove = useCallback(item => {
    const operation = buildDeleteOperation(item)
    setConfirmRemoveId(null)
    if (!operation) return
    submitOperations([operation], JSON.stringify(operation))
  }, [submitOperations])

  const retry = useCallback(() => {
    const attempt = attemptRef.current
    if (!attempt?.operations) return
    submitOperations(attempt.operations, attempt.fingerprint)
  }, [submitOperations])

  const reapply = useCallback(() => {
    if (!conflict?.operations) return
    attemptRef.current = { done: true }
    const fingerprint = `reapply:${app.planRevision}:${JSON.stringify(conflict.operations)}`
    submitOperations(conflict.operations, fingerprint)
  }, [app.planRevision, conflict, submitOperations])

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
    dismissFeedback: () => setFeedback(null),
    dismissConflict: () => setConflict(null),
    retry,
    reapply,
    onDayScroll,
    restoreScroll,
    isSelected: (itemId, blockType) => (blockType === 'time' ? selection.times : selection.activities).includes(itemId),
  }
}
