import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { useTripApp } from '../TripAppState.jsx'
import { workspaceIdentityChanged } from './canvasGestureContract.js'
import { useItineraryCanvas } from './useItineraryCanvas.js'
import { useWorkspaceUiStore } from '../workspaceUiStore.js'

const groupCommentsByItem = rows => (rows || []).reduce((grouped, comment) => {
  const itemId = comment.plan_item_id || comment.planItemId
  if (!itemId) return grouped
  grouped[itemId] = [...(grouped[itemId] || []), comment]
  return grouped
}, {})

const groupChangesByItem = rows => (rows || []).reduce((grouped, change) => {
  if (['ai_generate', 'rule_generate', 'initial_plan'].includes(change.origin)) return grouped
  const itemId = change.plan_item_id || change.planItemId
  if (!itemId) return grouped
  grouped[itemId] = [...(grouped[itemId] || []), change]
  return grouped
}, {})

export function usePlanInteractionRuntime({ currentTrip }) {
  const app = useTripApp()
  const location = useLocation()
  const [openDays, setOpenDays] = useState([])
  const [comments, setComments] = useState({})
  const [changeHistory, setChangeHistory] = useState({})
  const [historyOpen, setHistoryOpen] = useState(null)
  const [commenting, setCommenting] = useState(null)
  const [commentDraft, setCommentDraft] = useState('')
  const [commentError, setCommentError] = useState('')
  const [drawerItem, setDrawerItem] = useState(null)
  const [drawerMode, setDrawerMode] = useState('ask')
  const selectedTripItemId = useWorkspaceUiStore(state => state.selectedActivityId)
  const setSelectedTripItemId = useWorkspaceUiStore(state => state.selectActivity)
  const [highlightedItemId, setHighlightedItemId] = useState(null)
  const railDay = useWorkspaceUiStore(state => state.activeDayId)
  const setRailDay = useWorkspaceUiStore(state => state.setActiveDay)
  const [addStopContext, setAddStopContext] = useState(null)
  const openDaysTouched = useRef(false)
  const openedForTrip = useRef(null)
  const workspaceRef = useRef({ tripId: app.activeTripId, planId: app.planId })

  const patched = item => app.appliedPatches[item.id] ? { ...item, ...app.appliedPatches[item.id], status: 'Updated' } : item
  const days = useMemo(() => (app.days || []).map(day => ({ ...day, items: day.items.map(patched) })), [app.appliedPatches, app.days])
  const itemDayById = useMemo(() => Object.fromEntries(days.flatMap(day => day.items.map(item => [item.id, day.id]))), [days])
  const railDays = useMemo(() => railDay === 'all' ? days : days.filter(day => day.id === railDay), [days, railDay])

  const focusPlanItem = useCallback((itemId) => {
    if (!itemId) return
    setSelectedTripItemId(itemId)
    setHighlightedItemId(itemId)
    const dayId = itemDayById[itemId]
    if (dayId) setOpenDays(current => current.includes(dayId) ? current : [...current, dayId])
    window.setTimeout(() => {
      document.getElementById(`trip-item-${itemId}`)?.scrollIntoView({ block: 'center', behavior: 'smooth' })
    }, 120)
    window.setTimeout(() => setHighlightedItemId(current => current === itemId ? null : current), 1800)
  }, [itemDayById])

  const focusValidationIssue = useCallback(issue => {
    const cardIds = issue?.affected_card_ids || []
    const activityId = cardIds.find(itemId => itemDayById[itemId])
    if (activityId) {
      focusPlanItem(activityId)
      return
    }
    const issueDate = issue?.day_date
    const day = days.find(candidate => [candidate.id, candidate.date, candidate.dayDate, candidate.isoDate]
      .some(value => value && String(value).slice(0, 10) === issueDate))
    if (day) {
      setRailDay(day.id)
      setOpenDays(current => current.includes(day.id) ? current : [...current, day.id])
    }
    const timeCardId = cardIds[0]
    if (timeCardId) {
      window.setTimeout(() => {
        const selector = `[data-cw-card-id="${CSS.escape(String(timeCardId))}"]`
        document.querySelector(selector)?.scrollIntoView({ block: 'center', behavior: 'smooth' })
      }, 120)
    }
  }, [days, focusPlanItem, itemDayById])

  const handleSelectTripItem = useCallback(itemId => focusPlanItem(itemId), [focusPlanItem])

  useEffect(() => {
    const focusItemId = new URLSearchParams(location.search).get('focus')
    if (focusItemId && days.length) focusPlanItem(focusItemId)
  }, [days.length, focusPlanItem, location.search])

  useEffect(() => {
    if (!app.loadComments || !days.length) return undefined
    let cancelled = false
    const load = async () => {
      try {
        const rows = await app.loadComments()
        if (!cancelled) {
          setComments(groupCommentsByItem(rows))
          setCommentError('')
        }
      } catch {
        if (!cancelled) setCommentError('Could not load group notes.')
      }
    }
    load()
    const timer = window.setInterval(load, 5000)
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [app.collaborationSeq, app.loadComments, days.length])

  useEffect(() => {
    if (!app.loadChangeLog || !app.planId || !days.length) {
      setChangeHistory({})
      return undefined
    }
    let cancelled = false
    const load = async () => {
      try {
        const rows = await app.loadChangeLog()
        if (!cancelled) setChangeHistory(groupChangesByItem(rows))
      } catch {
        if (!cancelled) setChangeHistory({})
      }
    }
    load()
    return () => {
      cancelled = true
    }
  }, [app.collaborationSeq, app.loadChangeLog, app.planId, days])

  const toggleDay = useCallback(id => {
    openDaysTouched.current = true
    setOpenDays(current => current.includes(id) ? current.filter(x => x !== id) : [...current, id])
  }, [])

  const submitComment = useCallback(async id => {
    if (!commentDraft.trim()) return
    setCommentError('')
    try {
      const saved = await app.addComment(id, commentDraft.trim())
      setComments(current => ({
        ...current,
        [id]: [...(current[id] || []).filter(comment => comment.id !== saved.id), saved],
      }))
      setCommentDraft('')
      setCommenting(null)
      app.notify('Group note posted')
    } catch (err) {
      setCommentError(err.status === 422 ? 'Write a note before posting.' : 'Could not post this note.')
    }
  }, [app, commentDraft])

  const openDrawer = useCallback((item, mode, day) => {
    setDrawerItem(day ? { ...item, dayLabel: `${day.label} · ${day.date}` } : item)
    setDrawerMode(mode)
  }, [])

  const openGlobalAssistant = useCallback(() => {
    setDrawerItem({
      id: null,
      title: currentTrip.name || 'Current plan',
      place: currentTrip.destination || 'Trip itinerary',
      time: currentTrip.dates || 'Current plan',
    })
    setDrawerMode('global')
  }, [currentTrip])

  const closeDrawer = useCallback(() => setDrawerItem(null), [])

  const toggleBooked = useCallback(async item => {
    if (!item?.permissions?.can_manage_booking) {
      app.notify('Only the organizer can change booking status.')
      return
    }
    const nextBooked = !item.booked
    try {
      await app.setItemBooked(item.id, nextBooked)
      app.notify(nextBooked ? 'Marked as booked' : 'Booked status removed')
    } catch (err) {
      app.notify(err.status === 404 ? 'This plan item no longer exists.' : 'Could not update booking status.')
    }
  }, [app])

  const toggleCommentComposer = useCallback(itemId => {
    setCommenting(current => current === itemId ? null : itemId)
  }, [])

  const toggleHistory = useCallback(itemId => {
    if (!(changeHistory[itemId] || []).length) return
    setHistoryOpen(current => current === itemId ? null : itemId)
  }, [changeHistory])

  const cancelCommentComposer = useCallback(() => {
    setCommenting(null)
    setCommentDraft('')
    setCommentError('')
  }, [])

  const showDayOnMap = useCallback(dayId => {
    openDaysTouched.current = true
    setRailDay(dayId)
    setOpenDays([dayId])
  }, [])
  const showAllOnMap = useCallback(() => setRailDay('all'), [])
  const openAddStop = useCallback((day, { position = 'empty', afterItem = null, beforeItem = null } = {}) => {
    setAddStopContext({
      day,
      position,
      afterItem,
      beforeItem,
      dayDate: day?.dayDate || null,
    })
  }, [])
  const closeAddStop = useCallback(() => setAddStopContext(null), [])
  const selectPlanItem = useCallback(itemId => {
    setSelectedTripItemId(itemId)
    const dayId = itemDayById[itemId]
    if (!dayId) return
    setRailDay(current => (current === 'all' || current === dayId) ? current : dayId)
    setOpenDays(current => current.includes(dayId) ? current : [...current, dayId])
  }, [itemDayById])
  const updateCommentDraft = useCallback(value => setCommentDraft(value), [])
  const canvas = useItineraryCanvas({ app, days, openDays, setOpenDays, selectPlanItem })

  useEffect(() => {
    const previous = workspaceRef.current
    const next = { tripId: app.activeTripId, planId: app.planId }
    if (workspaceIdentityChanged(previous, next)) {
      setAddStopContext(null)
      setDrawerItem(null)
      setDrawerMode('ask')
      setSelectedTripItemId(null)
      setHighlightedItemId(null)
      setCommenting(null)
      setCommentDraft('')
      setHistoryOpen(null)
      if (previous.tripId !== next.tripId) {
        openDaysTouched.current = false
        openedForTrip.current = null
      }
    }
    workspaceRef.current = next
    if (!days.length || openDaysTouched.current || openedForTrip.current === app.activeTripId) return
    openedForTrip.current = app.activeTripId
    setOpenDays([days[0].id])
  }, [app.activeTripId, app.planId, days])

  return {
    view: {
      app,
      currentTrip,
      days,
      railDays,
      openDays,
      comments,
      changeHistory,
      historyOpen,
      commenting,
      commentDraft,
      commentError,
      canvas,
      drawerItem,
      drawerMode,
      selectedTripItemId,
      highlightedItemId,
      railDay,
      addStopContext,
    },
    actions: {
      focusPlanItem,
      focusValidationIssue,
      handleSelectTripItem,
      toggleDay,
      selectPlanItem,
      showDayOnMap,
      showAllOnMap,
      openAddStop,
      closeAddStop,
      toggleCommentComposer,
      toggleHistory,
      cancelCommentComposer,
      updateCommentDraft,
      submitComment,
      openDrawer,
      openGlobalAssistant,
      closeDrawer,
      toggleBooked,
    },
  }
}
