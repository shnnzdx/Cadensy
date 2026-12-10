import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { baseUpdates as fallbackBaseUpdates, demoDataEnabled, initialDays as fallbackDays, personalUpdates as fallbackPersonalUpdates, trip as fallbackTrip } from './tripContent.js'
import { restoreTripAppBootstrapState } from './technicalSessionBootstrap.js'
import { createSessionRuntime, SESSION_RUNTIME_CODES } from '../../../shared/session-runtime/index.js'
import { classifyTechnicalSessionInvalidation } from './technicalSessionInvalidation.js'
import { guestJoinPayload, validateInviteJoinResult } from './invite-join-flow.js'
import { createDurableConversationClient } from './durableConversationClient.js'
import { friendlyError, messageFromResponseBody } from './tripContextClientError.js'
import { createInviteAttemptGate, INVITE_UNAVAILABLE_MESSAGE } from './inviteCreation.js'
import { requestInviteWithTokenFallback } from './inviteTokenTransport.js'
import { clearAllInviteLinks } from './inviteLinkCache.js'
import {
  consumeTripEventStream,
  createInvalidationRefreshCoalescer,
  tripEventsPath,
} from './realtimeTripEvents.js'
import {
  appliedSnapshotEpoch,
  canSubmitAgainstSnapshot,
  createIdempotencyKey,
  interpretDirectEditError,
  itemMapCoords,
  markTerminalRefreshApplied,
  pendingWriteForWorkspace,
  recordAcknowledgement,
  resolvePendingAfterWrite,
  shouldApplyPlanSnapshot,
  snapshotPending,
  terminalWriteResult,
} from './plan-feature/directEditContract.js'
import {
  directEditOperationsFromChangePatch,
  interpretApprovalError,
  interpretChangeRequestError,
  itemCanEdit,
  normalizeItemCollaboration,
} from './plan-feature/a2CollaborationContract.js'

const emptyPlanEpoch = tripId => ({
  tripId: tripId || null,
  planId: null,
  revision: null,
  acknowledgedRevision: null,
})

const publishWriteTerminal = (ref, setResult, attempt, result) => {
  const terminal = terminalWriteResult({
    attempt,
    outcome: result?.outcome,
    refresh: result?.refresh,
    failure: result?.failure,
  })
  ref.current = terminal
  setResult(terminal)
  return terminal
}

const TripAppContext = createContext(null)

export const useTripApp = () => useContext(TripAppContext)

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000').replace(/\/$/, '')
const loginUrl = () => `${window.location.origin}/login?next=/trip`

const emptyPreferences = {
  preferredRange: { start: null, end: null },
  availableRange: { start: null, end: null },
  idealBudget: '',
  maxBudget: '',
  budgetVisibility: 'planning',
  pace: 'Balanced',
  interests: [],
  essentialNeeds: [],
  avoid: '',
}

const makeDefaultDate = (month, day) => new Date(2026, month, day)

const parseHour = text => {
  const match = /(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)/i.exec(text || '')
  if (!match) return null
  const hour = Number(match[1]) % 12
  const minutes = Number(match[2] || 0) / 60
  return (/p/i.test(match[3]) ? hour + 12 : hour) + minutes
}

const formatHour = value => {
  if (value === null || value === undefined) return '—'
  const whole = Math.floor(Number(value))
  const minutes = Math.round((Number(value) - whole) * 60)
  const suffix = whole >= 12 ? 'PM' : 'AM'
  const displayHour = whole % 12 || 12
  return `${displayHour}:${String(minutes).padStart(2, '0')} ${suffix}`
}

const formatDayDate = value => {
  if (!value) return ''
  const date = new Date(`${value}T00:00:00`)
  return date.toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' })
}

const parseISODate = value => value ? new Date(`${value}T00:00:00`) : null

const titleForDay = items => {
  const sightseeing = items.filter(item => !item.isMeal)
  if (!sightseeing.length) return 'Open day'
  if (sightseeing.length === 1) return sightseeing[0].title
  return `${sightseeing[0].title} and ${sightseeing[sightseeing.length - 1].title}`
}

const formatTripDateRange = raw => {
  const start = raw.preferred_start_date ? formatDayDate(raw.preferred_start_date) : ''
  const end = raw.preferred_end_date ? formatDayDate(raw.preferred_end_date) : ''
  if (start && end) return `${start} - ${end}`
  return start || end || ''
}

const normalizeTrip = raw => ({
  id: raw.id,
  name: raw.name || 'Untitled trip',
  destination: raw.destination || 'Destination not set',
  dates: raw.dates || formatTripDateRange(raw),
  preferredStartDate: raw.preferred_start_date || raw.preferredStartDate || null,
  preferredEndDate: raw.preferred_end_date || raw.preferredEndDate || null,
  status: raw.status?.replace(/^\w/, c => c.toUpperCase()) || 'Planning',
  people: raw.member_count || 1,
  coverImageUrl: raw.cover_image_url || raw.coverImageUrl || null,
  coverImageSource: raw.cover_image_source || raw.coverImageSource || null,
  coverAttributionName: raw.cover_attribution_name || raw.coverAttributionName || null,
  coverAttributionUrl: raw.cover_attribution_url || raw.coverAttributionUrl || null,
  coverSourceUrl: raw.cover_source_url || raw.coverSourceUrl || null,
  onboarding: raw.onboarding || {},
  organizerPreference: raw.organizerPreference || raw.organizer_preference || null,
})

const normalizeItem = item => {
  const collaboration = normalizeItemCollaboration(item)
  return {
    id: item.id,
    kind: item.source || 'plan',
    time: formatHour(item.start_hour),
    title: item.title,
    localTitle: item.local_title || null,
    place: item.place,
    description: item.description || item.note || null,
    status: collaboration.booked ? 'Booked' : '',
    locked: collaboration.protection.protected,
    // Do not display item prices on the itinerary. Backend still returns price_per_person and uses it for budget classification.
    // Money impact is clearer on the change itself than spread across every plan item.
    note: '',
    coords: itemMapCoords(item),
    dayDate: item.day_date || null,
    startHour: item.start_hour,
    durationMin: item.duration_min,
    pricePerPerson: item.price_per_person ?? null,
    settledness: item.settledness,
    photoUrl: item.photoUrl || null,
    source: item.source || null,
    tags: item.tags || [],
    isMeal: Boolean(item.is_meal),
    mealType: item.meal_type || null,
    itemContentVersion: collaboration.itemContentVersion,
    approval: collaboration.approval,
    protection: collaboration.protection,
    permissions: collaboration.permissions,
    booked: collaboration.booked,
  }
}

const normalizePlan = raw => {
  const days = raw.days || []
  return days.map(day => {
    const items = (day.items || []).map(normalizeItem)
    const dayDate = day.day_date || null
    return {
      id: `day${day.day_index}`,
      label: `Day ${day.day_index}`,
      dayDate,
      date: formatDayDate(dayDate),
      title: titleForDay(items),
      summary: items.length
        ? `${items.filter(item => !item.isMeal).length} activities · ${items.filter(item => item.isMeal).length} meals`
        : 'No stops yet',
      items,
    }
  })
}

const normalizeUpdate = update => ({
  id: update.id,
  kind: update.kind || 'plan',
  icon: update.kind === 'round' ? '◇' : update.kind === 'proposal' ? '!' : '↻',
  title: update.title,
  body: update.body,
  canObject: Boolean(update.can_object),
  itemId: update.plan_item_id,
  time: 'Just now',
  interactive: Boolean(update.can_object),
})

const normalizeCurrentUser = user => ({
  membershipId: user.membership_id,
  id: user.id || user.membership_id,
  name: user.name || 'Guest',
  initials: user.initials || '??',
  email: user.email || null,
  role: user.role,
  tripId: user.trip_id,
  isGuest: Boolean(user.is_guest),
})

const normalizeAccountUser = user => ({
  membershipId: null,
  id: user.id,
  name: user.name || 'Traveler',
  initials: user.initials || initialsFor(user.name),
  email: user.email || null,
  role: 'account',
  tripId: null,
  isGuest: false,
})

const initialsFor = name => {
  const parts = String(name || '').trim().split(/\s+/).filter(Boolean)
  if (parts.length >= 2) return `${parts[0][0]}${parts[1][0]}`.toUpperCase()
  return (parts[0]?.slice(0, 2) || '??').toUpperCase()
}

const normalizeRound = (round, myVotes = {}, fallback = {}) => {
  const deadline = round.deadline ? new Date(round.deadline).getTime() : Date.now()
  const windowMs = Math.max(1, deadline - Date.now())
  return {
    id: round.id,
    kind: round.kind || 'normal',
    itemId: round.plan_item_id || fallback.itemId,
    itemTitle: round.item_title || fallback.itemTitle,
    options: round.options || [],
    reason: round.reason,
    status: round.status,
    winningOptionId: round.winning_option_id,
    totalMembers: round.total_members || 0,
    responded: round.responded || 0,
    tally: round.tally || {},
    myVote: myVotes[round.id] || round.my_vote || fallback.myVote || null,
    closesAt: deadline,
    windowMs,
  }
}

const normalizeProposal = (proposal, fallback = {}) => {
  const before = proposal.before || {}
  const after = { ...before, ...(proposal.after || {}) }
  return {
    id: proposal.id,
    status: proposal.status,
    sourceItemId: proposal.plan_item_id || fallback.sourceItemId,
    myStatus: proposal.my_status || fallback.myStatus || null,
    canDecide: Boolean(proposal.can_decide),
    headline: fallback.headline || 'Needs confirmation',
    detail: fallback.detail || 'The Current Plan stays unchanged until every affected member confirms.',
    createdAt: 'Just now',
    before: {
      title: before.title || fallback.itemTitle || 'Current plan',
      time: formatHour(before.start_hour),
      place: before.place || '',
      dayLabel: before.day_date || '',
    },
    after: {
      title: after.title || before.title || fallback.itemTitle || 'Proposed change',
      time: formatHour(after.start_hour),
      place: after.place || before.place || '',
      dayLabel: after.day_date || before.day_date || '',
    },
    affectedMembers: (proposal.members || []).map((member, index) => ({
      id: `${proposal.id}-${index}`,
      label: member.label,
      status: member.status,
      isMe: Boolean(member.is_me),
    })),
    privacyNote: proposal.privacy_note,
  }
}

const requestPatch = (actionType, item, request) => {
  const hour = parseHour(request)
  switch (actionType) {
    case 'editTime':
      return hour === null ? {} : { start_hour: hour }
    case 'moveDay':
      return { request }
    case 'replacePlace':
      return { title: request?.slice(0, 60) || item.title, request }
    case 'removePlan':
      return {
        remove: true,
        request,
      }
    default:
      return {}
  }
}

const mergeRounds = (incoming, current) => {
  const incomingIds = new Set(incoming.map(round => round.id))
  return [
    ...incoming.map(round => {
      const existing = current.find(item => item.id === round.id)
      return { ...round, myVote: existing?.myVote || round.myVote }
    }),
    ...current.filter(round => !incomingIds.has(round.id) && round.status !== 'open'),
  ]
}

const mergeProposals = (incoming, current) => {
  const incomingIds = new Set(incoming.map(proposal => proposal.id))
  return [
    ...incoming.map(proposal => {
      const existing = current.find(item => item.id === proposal.id)
      return { ...existing, ...proposal }
    }),
    ...current.filter(proposal => !incomingIds.has(proposal.id) && ['waiting_affected_members', 'escalated'].includes(proposal.status)),
  ]
}

const technicalSessionFactsFromState = ({ hasAccountSession, membershipId, activeTripId }) => {
  if (hasAccountSession) {
    return {
      kind: 'account',
      accountAuth: true,
      activeTripId: activeTripId || null,
      membershipId: membershipId || null,
    }
  }

  if (membershipId && activeTripId) {
    return {
      kind: 'guest',
      activeTripId,
      membershipId,
    }
  }

  return { kind: 'none' }
}

const missingContextError = (message, code) => {
  const error = new Error(message)
  error.code = code
  return error
}

export function TripAppProvider({ children }) {
  const [sessionRuntime] = useState(() => createSessionRuntime())
  const [bootstrapSession] = useState(() => restoreTripAppBootstrapState({
    sessionRuntime,
  }))
  const [hasAccountSession, setHasAccountSession] = useState(() => bootstrapSession.hasAccountSession)
  const [membershipId, setMembershipId] = useState(() => bootstrapSession.membershipId)
  const [restoredTripId] = useState(() => bootstrapSession.restoredTripId)
  const [activeTripId, setActiveTripId] = useState(() => bootstrapSession.activeTripId)
  const [trip, setTrip] = useState(fallbackTrip)
  const [currentUser, setCurrentUser] = useState(null)
  const [days, setDays] = useState(fallbackDays)
  const [planId, setPlanId] = useState(null)
  const [planRevision, setPlanRevision] = useState(null)
  const [planBlockedReason, setPlanBlockedReason] = useState('')
  const [planNeedsRefresh, setPlanNeedsRefresh] = useState(false)
  const [planSnapshotPending, setPlanSnapshotPending] = useState(false)
  const [pendingA1Write, setPendingA1Write] = useState(null)
  const [lastA1WriteResult, setLastA1WriteResult] = useState(null)
  const [collaborationSeq, setCollaborationSeq] = useState(0)
  const [changeRequestEpoch, setChangeRequestEpoch] = useState(0)
  const [notices, setNotices] = useState([])
  const [baseUpdates, setBaseUpdates] = useState(fallbackBaseUpdates)
  const [personalUpdates] = useState(fallbackPersonalUpdates)
  const [activeRounds, setActiveRounds] = useState([])
  const [activeProposals, setActiveProposals] = useState([])
  const [myVotes, setMyVotes] = useState({})
  const [decisionResolved, setDecisionResolved] = useState(false)
  const [updateFilter, setUpdateFilter] = useState('actions')
  const [toast, setToast] = useState('')
  const [loading, setLoading] = useState({ initial: true, action: false })
  const [error, setError] = useState('')
  const [trips, setTrips] = useState([])
  const [tripSummaries, setTripSummaries] = useState([])
  const [tripSummariesStatus, setTripSummariesStatus] = useState(() => (bootstrapSession.hasAccountSession ? 'idle' : 'not-needed'))
  const [inviteCopied, setInviteCopied] = useState(false)
  const [preferencesSubmittedFor, setPreferencesSubmittedFor] = useState([])
  const [preferences, setPreferences] = useState(() => demoDataEnabled ? {
    preferredRange: { start: makeDefaultDate(7, 14), end: makeDefaultDate(7, 17) },
    availableRange: { start: makeDefaultDate(7, 13), end: makeDefaultDate(7, 18) },
    idealBudget: '$500',
    maxBudget: '$650',
    budgetVisibility: 'organizer',
    pace: 'Relaxed',
    interests: ['Food', 'Culture', 'Relaxed'],
    essentialNeeds: [
      { id: 'need-1', text: 'No activities before 9:00 AM', importance: 'required', visibility: 'planning' },
    ],
    avoid: 'Very crowded nightlife venues',
  } : emptyPreferences)
  const activeTripIdRef = useRef(activeTripId)
  const planIdRef = useRef(planId)
  const daysRef = useRef(days)
  const membershipIdRef = useRef(membershipId)
  const approvalInflightRef = useRef(new Map())
  const changeRequestInflightRef = useRef(new Map())
  const planEpochRef = useRef(emptyPlanEpoch(activeTripId))
  const planFetchSeqRef = useRef(0)
  const updatesFetchSeqRef = useRef(0)
  const tripFetchSeqRef = useRef(0)
  const actionsFetchSeqRef = useRef(0)
  const meFetchSeqRef = useRef(0)
  const a2ActionGenRef = useRef(0)
  const directEditInflightRef = useRef(new Map())
  const activeWriteRef = useRef(null)
  const pendingA1WriteRef = useRef(null)
  const lastA1WriteResultRef = useRef(null)
  const seenTripIdRef = useRef(activeTripId)
  activeTripIdRef.current = activeTripId
  planIdRef.current = planId
  daysRef.current = days
  membershipIdRef.current = membershipId
  if (seenTripIdRef.current !== activeTripId) {
    seenTripIdRef.current = activeTripId
    planEpochRef.current = emptyPlanEpoch(activeTripId)
    planFetchSeqRef.current += 1
    updatesFetchSeqRef.current += 1
    tripFetchSeqRef.current += 1
    actionsFetchSeqRef.current += 1
    meFetchSeqRef.current += 1
    if (pendingA1WriteRef.current) {
      publishWriteTerminal(lastA1WriteResultRef, setLastA1WriteResult, pendingA1WriteRef.current, { outcome: 'discarded' })
    } else {
      lastA1WriteResultRef.current = null
      setLastA1WriteResult(null)
    }
    pendingA1WriteRef.current = null
    activeWriteRef.current = null
    setDays([])
    setPlanId(null)
    setPlanRevision(null)
    setPlanSnapshotPending(false)
    setPendingA1Write(null)
  }
  const pollTimerRef = useRef(null)
  const pollFailuresRef = useRef(0)
  const pollDelayRef = useRef(5000)
  const realtimeRefreshRef = useRef(null)
  const inviteCreationRef = useRef(null)
  if (inviteCreationRef.current === null) inviteCreationRef.current = createInviteAttemptGate()
  const technicalSessionFactsRef = useRef(null)
  const inviteAdoptDepthRef = useRef(0)
  const currentUserRef = useRef(currentUser)
  currentUserRef.current = currentUser
  const technicalSessionFacts = useMemo(() => technicalSessionFactsFromState({
    hasAccountSession,
    membershipId,
    activeTripId,
  }), [activeTripId, hasAccountSession, membershipId])
  technicalSessionFactsRef.current = technicalSessionFacts

  const resolveActiveTripId = useCallback(() => {
    const tripId = activeTripId || trip?.id
    if (!tripId) {
      throw missingContextError(
        'Missing trip session',
        SESSION_RUNTIME_CODES.missingContext.MISSING_ACTIVE_TRIP_CONTEXT,
      )
    }
    return tripId
  }, [activeTripId, trip?.id])

  const notify = useCallback(message => {
    setToast(message)
    window.setTimeout(() => setToast(''), 2400)
  }, [])

  const publicRequestJson = useCallback(async (path, options = {}) => {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
        ...(options.headers || {}),
      },
    })
    if (!response.ok) {
      const body = await response.json().catch(() => ({}))
      const message = messageFromResponseBody(body, response.status)
      const error = new Error(message)
      error.status = response.status
      throw error
    }
    return response.status === 204 ? null : response.json()
  }, [])

  const identityHeadersFor = useCallback(scope => {
    const identity = sessionRuntime.requestIdentityFor(scope, technicalSessionFacts)
    if (identity.ok) return identity.headers

    switch (identity.code) {
      case SESSION_RUNTIME_CODES.missingContext.MISSING_ACCOUNT_AUTH:
        throw missingContextError('Missing account session', identity.code)
      case SESSION_RUNTIME_CODES.missingContext.MISSING_ACTIVE_TRIP_CONTEXT:
        throw missingContextError('Missing trip session', identity.code)
      case SESSION_RUNTIME_CODES.missingContext.MISSING_MEMBERSHIP_IDENTITY:
        throw missingContextError('Missing membership session', identity.code)
      default:
        throw missingContextError('Missing session context', identity.code)
    }
  }, [sessionRuntime, technicalSessionFacts])

  const applyTechnicalSessionInvalidation = useCallback((cause, message) => {
    inviteCreationRef.current?.invalidate()
    const invalidated = sessionRuntime.invalidateTechnicalSession(technicalSessionFacts, cause)
    const nextFacts = invalidated.facts

    if (nextFacts.kind !== 'account') {
      setHasAccountSession(false)
      setTripSummaries([])
      setTripSummariesStatus('not-needed')
    } else {
      setHasAccountSession(true)
      setTripSummariesStatus('idle')
    }

    setMembershipId(nextFacts.kind === 'none' ? '' : (nextFacts.membershipId || ''))
    setActiveTripId(nextFacts.kind === 'none' ? '' : (nextFacts.activeTripId || ''))
    setCurrentUser(null)
    setError(message)
    return invalidated
  }, [sessionRuntime, technicalSessionFacts])

  const sessionRequestJson = useCallback(async (scope, path, options = {}) => {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
        ...identityHeadersFor(scope),
        ...(options.headers || {}),
      },
    })
    if (!response.ok) {
      const body = await response.json().catch(() => ({}))
      const message = messageFromResponseBody(body, response.status)
      const invalidationCause = classifyTechnicalSessionInvalidation({
        scope,
        facts: technicalSessionFacts,
        status: response.status,
      })
      if (invalidationCause) {
        applyTechnicalSessionInvalidation(invalidationCause, message)
      }
      const error = new Error(message)
      error.status = response.status
      error.body = body
      if (invalidationCause) {
        error.invalidationCause = invalidationCause
      }
      throw error
    }
    return response.status === 204 ? null : response.json()
  }, [applyTechnicalSessionInvalidation, identityHeadersFor, technicalSessionFacts])

  const accountRequestJson = useCallback(async (path, options = {}) => {
    return sessionRequestJson('account', path, options)
  }, [sessionRequestJson])

  const refreshAccountUser = useCallback(async () => {
    const raw = await accountRequestJson('/api/account')
    setCurrentUser(normalizeAccountUser(raw))
    return raw
  }, [accountRequestJson])

  // Account-scoped transport deliberately has no target-Trip Membership
  // requirement. It is the only transport allowed to start Account Invite Join.
  const getAccountProfile = useCallback(async () => {
    return accountRequestJson('/api/account')
  }, [accountRequestJson])

  const requestJson = useCallback(async (path, options = {}) => {
    return sessionRequestJson('trip', path, options)
  }, [sessionRequestJson])

  const durableConversationClient = useCallback(() => {
    const tripId = resolveActiveTripId()
    return createDurableConversationClient({ requestJson, tripId })
  }, [requestJson, resolveActiveTripId])

  const refreshTrip = useCallback(async () => {
    const requestTripId = activeTripIdRef.current
    if (!requestTripId) throw new Error('Missing trip session')
    const seq = ++tripFetchSeqRef.current
    const raw = await requestJson(`/api/trips/${requestTripId}`)
    if (activeTripIdRef.current !== requestTripId || seq !== tripFetchSeqRef.current) return null
    const normalizedTrip = normalizeTrip(raw)
    setTrip(normalizedTrip)
    setTrips(current => current.map(item => item.id === normalizedTrip.id ? normalizedTrip : item))
    return raw
  }, [requestJson])

  const refreshCurrentUser = useCallback(async () => {
    const requestTripId = activeTripIdRef.current
    const requestMembershipId = membershipIdRef.current
    const seq = ++meFetchSeqRef.current
    const raw = await requestJson('/api/me')
    if (
      activeTripIdRef.current !== requestTripId
      || membershipIdRef.current !== requestMembershipId
      || seq !== meFetchSeqRef.current
    ) return null
    const normalized = normalizeCurrentUser(raw)
    if (normalized.tripId && requestTripId && normalized.tripId !== requestTripId) return null
    setCurrentUser(normalized)
    return raw
  }, [requestJson])

  const refreshPlan = useCallback(async () => {
    const requestTripId = activeTripIdRef.current
    if (!requestTripId) throw new Error('Missing trip session')
    const seq = ++planFetchSeqRef.current
    try {
      const raw = await requestJson(`/api/trips/${requestTripId}/plans/current`)
      const incomingRevision = Number(raw?.plan_revision)
      if (!shouldApplyPlanSnapshot({
        requestTripId,
        currentTripId: activeTripIdRef.current,
        requestSeq: seq,
        latestSeq: planFetchSeqRef.current,
        retained: planEpochRef.current,
        incoming: { planId: raw?.plan_id, revision: incomingRevision },
      })) return null
      const previous = planEpochRef.current
      planEpochRef.current = appliedSnapshotEpoch(
        previous,
        { planId: raw.plan_id, revision: incomingRevision },
        requestTripId,
      )
      if (previous.planId && previous.planId !== raw.plan_id) {
        if (pendingA1WriteRef.current) {
          publishWriteTerminal(lastA1WriteResultRef, setLastA1WriteResult, pendingA1WriteRef.current, { outcome: 'discarded' })
        }
        pendingA1WriteRef.current = null
        activeWriteRef.current = null
        setPendingA1Write(null)
      } else if (
        pendingA1WriteRef.current?.status === 'refresh_pending'
        && !snapshotPending(planEpochRef.current)
      ) {
        const pending = pendingA1WriteRef.current
        const previousTerminal = lastA1WriteResultRef.current
        const applied = markTerminalRefreshApplied(
          previousTerminal?.idempotencyKey === pending.idempotencyKey
            ? previousTerminal
            : terminalWriteResult({ attempt: pending, outcome: 'committed', refresh: 'failed' }),
          {
            tripId: requestTripId,
            planId: raw.plan_id,
            membershipId: membershipIdRef.current,
          },
        )
        lastA1WriteResultRef.current = applied
        setLastA1WriteResult(applied)
        pendingA1WriteRef.current = null
        setPendingA1Write(null)
      }
      setPlanId(raw.plan_id)
      setPlanRevision(planEpochRef.current.revision)
      setPlanSnapshotPending(snapshotPending(planEpochRef.current))
      setPlanBlockedReason(raw.blocked_reason || '')
      setPlanNeedsRefresh(Boolean(raw.needs_refresh))
      setDays(normalizePlan(raw))
      return raw
    } catch (err) {
      if (requestTripId !== activeTripIdRef.current || seq !== planFetchSeqRef.current) return null
      if (err.status === 404) {
        planEpochRef.current = emptyPlanEpoch(requestTripId)
        if (pendingA1WriteRef.current) {
          publishWriteTerminal(lastA1WriteResultRef, setLastA1WriteResult, pendingA1WriteRef.current, { outcome: 'discarded' })
        }
        pendingA1WriteRef.current = null
        activeWriteRef.current = null
        setPlanId(null)
        setPlanRevision(null)
        setPlanSnapshotPending(false)
        setPendingA1Write(null)
        setPlanBlockedReason('')
        setPlanNeedsRefresh(false)
        setDays([])
        return null
      }
      throw err
    }
  }, [requestJson])

  const refreshUpdates = useCallback(async () => {
    const requestTripId = activeTripIdRef.current
    const requestMembershipId = membershipIdRef.current
    if (!requestTripId) throw new Error('Missing trip session')
    const seq = ++updatesFetchSeqRef.current
    const raw = await requestJson(`/api/trips/${requestTripId}/updates`)
    if (
      activeTripIdRef.current !== requestTripId
      || membershipIdRef.current !== requestMembershipId
      || seq !== updatesFetchSeqRef.current
    ) return null
    const normalized = raw.map(normalizeUpdate)
    setNotices(normalized)
    setBaseUpdates(normalized)
    return raw
  }, [requestJson])

  const refreshActions = useCallback(async () => {
    const requestTripId = activeTripIdRef.current
    if (!requestTripId) throw new Error('Missing trip session')
    const seq = ++actionsFetchSeqRef.current
    const raw = await requestJson(`/api/trips/${requestTripId}/actions`)
    if (activeTripIdRef.current !== requestTripId || seq !== actionsFetchSeqRef.current) return null
    const rounds = (raw.rounds || []).map(round => normalizeRound(round, myVotes))
    const proposals = (raw.proposals || []).map(proposal => normalizeProposal(proposal))
    setActiveRounds(current => mergeRounds(rounds, current))
    setActiveProposals(current => mergeProposals(proposals, current))
    return raw
  }, [myVotes, requestJson])

  const refreshTripSummaries = useCallback(async () => {
    if (!hasAccountSession) {
      setTripSummaries([])
      setTripSummariesStatus('not-needed')
      return []
    }
    setTripSummariesStatus('loading')
    const priorityQuery = activeTripId ? `?priority_trip_id=${encodeURIComponent(activeTripId)}` : ''
    const raw = await accountRequestJson(`/api/trips${priorityQuery}`)
    setTripSummaries(raw)
    setTrip(current => {
      if (!current) return current
      const summary = raw.find(candidate => candidate.id === current.id)
      return summary ? { ...current, ...normalizeTrip(summary) } : current
    })
    setTripSummariesStatus('ready')
    return raw
  }, [accountRequestJson, activeTripId, hasAccountSession])

  const refreshAll = useCallback(async ({ background = false } = {}) => {
    if (!hasAccountSession && (!membershipId || !activeTripId)) {
      if (!background) setLoading(current => ({ ...current, initial: false }))
      return false
    }
    if (!background) setLoading(current => ({ ...current, initial: true }))
    try {
      if (hasAccountSession && !activeTripId) {
        await Promise.all([refreshAccountUser(), refreshTripSummaries()])
        setError('')
        return true
      }
      await Promise.all([
        refreshCurrentUser(),
        refreshTrip(),
        refreshPlan(),
        refreshUpdates(),
        refreshActions(),
        hasAccountSession
          ? refreshTripSummaries().catch(() => {
            setTripSummariesStatus('failed')
            return null
          })
          : Promise.resolve([]),
      ])
      setCollaborationSeq(current => current + 1)
      setError('')
      return true
    } catch (err) {
      // User-initiated failures are shown immediately.
      // Background polling failures are tolerated twice so brief network blips do not flash banners repeatedly.
      if (!background || pollFailuresRef.current >= 2) {
        setError(err.message || 'Failed to load trip data')
      }
      return false
    } finally {
      if (!hasAccountSession) setTripSummariesStatus('not-needed')
      if (!background) setLoading(current => ({ ...current, initial: false }))
    }
  }, [activeTripId, hasAccountSession, membershipId, refreshAccountUser, refreshActions, refreshCurrentUser, refreshPlan, refreshTrip, refreshTripSummaries, refreshUpdates])

  const refreshRealtimeAuthoritativeState = useCallback(async () => {
    const requestTripId = activeTripIdRef.current
    const requestMembershipId = membershipIdRef.current
    if (!requestTripId || (!hasAccountSession && !requestMembershipId)) return
    await Promise.all([
      refreshCurrentUser(),
      refreshTrip(),
      refreshPlan(),
      refreshUpdates(),
      refreshActions(),
      hasAccountSession ? refreshTripSummaries().catch(() => null) : Promise.resolve(null),
    ])
    if (
      activeTripIdRef.current !== requestTripId
      || membershipIdRef.current !== requestMembershipId
    ) return
    setChangeRequestEpoch(current => current + 1)
    setCollaborationSeq(current => current + 1)
  }, [hasAccountSession, refreshActions, refreshCurrentUser, refreshPlan, refreshTrip, refreshTripSummaries, refreshUpdates])
  realtimeRefreshRef.current = refreshRealtimeAuthoritativeState

  useEffect(() => {
    if (!hasAccountSession) {
      setTripSummaries([])
      setTripSummariesStatus('not-needed')
    }
  }, [hasAccountSession])

  useEffect(() => {
    refreshAll()
  }, [refreshAll])

  useEffect(() => {
    if ((!hasAccountSession && !membershipId) || !activeTripId) return undefined
    let cancelled = false

    const clearTimer = () => {
      if (pollTimerRef.current) window.clearTimeout(pollTimerRef.current)
      pollTimerRef.current = null
    }
    const schedule = delay => {
      clearTimer()
      if (!cancelled && document.visibilityState === 'visible') {
        pollTimerRef.current = window.setTimeout(poll, delay)
      }
    }
    const poll = async () => {
      if (cancelled || document.visibilityState !== 'visible') return
      const ok = await refreshAll({ background: true })
      if (ok) {
        pollFailuresRef.current = 0
        pollDelayRef.current = 5000
      } else {
        pollFailuresRef.current += 1
        pollDelayRef.current = pollFailuresRef.current === 1 ? 10000 : 30000
      }
      schedule(pollDelayRef.current)
    }
    const handleVisibility = () => {
      if (document.visibilityState === 'visible') {
        poll()
      } else {
        clearTimer()
      }
    }

    schedule(pollDelayRef.current)
    document.addEventListener('visibilitychange', handleVisibility)
    return () => {
      cancelled = true
      clearTimer()
      document.removeEventListener('visibilitychange', handleVisibility)
    }
  }, [activeTripId, hasAccountSession, membershipId, refreshAll])

  useEffect(() => {
    if ((!hasAccountSession && !membershipId) || !activeTripId) return undefined
    const identity = sessionRuntime.requestIdentityFor('trip', technicalSessionFacts)
    if (!identity.ok || identity.headers['X-Trip-Id'] !== activeTripId) return undefined

    let stopped = false
    let retryTimer = null
    let controller = null
    let retryAttempt = 0
    let retryMs = 3000
    const tripId = activeTripId
    const coalescer = createInvalidationRefreshCoalescer({
      refresh: () => realtimeRefreshRef.current?.() || Promise.resolve(),
    })
    const stopForRevokedAccess = () => {
      stopped = true
      controller?.abort()
      applyTechnicalSessionInvalidation(
        SESSION_RUNTIME_CODES.invalidation.MEMBERSHIP_CREDENTIALS_INVALID,
        'Trip access is no longer available.',
      )
    }
    const scheduleReconnect = delay => {
      if (stopped) return
      const boundedDelay = Math.min(30000, Math.max(1000, Number(delay) || 3000))
      retryTimer = window.setTimeout(connect, boundedDelay)
    }
    const connect = () => {
      if (stopped) return
      controller = new AbortController()
      consumeTripEventStream({
        url: `${API_BASE_URL}${tripEventsPath(tripId)}`,
        headers: identity.headers,
        signal: controller.signal,
        onEvent: ({ event, data }) => {
          if (stopped || data?.trip_id !== tripId) return
          if (event === 'access_revoked') {
            stopForRevokedAccess()
            return
          }
          if (event === 'ready') {
            retryAttempt = 0
            coalescer.invalidate().catch(() => null)
            return
          }
          if (event === 'invalidate') {
            coalescer.invalidate().catch(() => null)
          }
        },
      }).then(outcome => {
        if (stopped) return
        retryMs = outcome.retryMs || retryMs
        retryAttempt = Math.min(retryAttempt + 1, 4)
        scheduleReconnect(retryMs * (2 ** retryAttempt))
      }).catch(error => {
        if (stopped || error?.name === 'AbortError') return
        if (error?.status === 401 || error?.status === 403) {
          stopForRevokedAccess()
          return
        }
        retryAttempt = Math.min(retryAttempt + 1, 4)
        scheduleReconnect(retryMs * (2 ** retryAttempt))
      })
    }

    connect()
    return () => {
      stopped = true
      if (retryTimer) window.clearTimeout(retryTimer)
      controller?.abort()
    }
  }, [activeTripId, applyTechnicalSessionInvalidation, hasAccountSession, membershipId, sessionRuntime, technicalSessionFacts])

  const readInviteAdoption = useCallback(token => {
    if (!token) return null
    const { record } = sessionRuntime.readInviteAdoption(token)
    if (!record) return null
    return {
      membershipId: record.membershipId,
      tripId: record.activeTripId,
    }
  }, [sessionRuntime])

  const clearMembershipScopedState = useCallback(() => {
    setTrip(null)
    setDays([])
    setPlanId(null)
    setPlanRevision(null)
    planEpochRef.current = emptyPlanEpoch(activeTripIdRef.current)
    if (pendingA1WriteRef.current) {
      publishWriteTerminal(lastA1WriteResultRef, setLastA1WriteResult, pendingA1WriteRef.current, { outcome: 'discarded' })
    } else {
      lastA1WriteResultRef.current = null
      setLastA1WriteResult(null)
    }
    pendingA1WriteRef.current = null
    activeWriteRef.current = null
    setPlanBlockedReason('')
    setPlanNeedsRefresh(false)
    setPlanSnapshotPending(false)
    setPendingA1Write(null)
    setNotices([])
    setBaseUpdates([])
    setActiveRounds([])
    setActiveProposals([])
    setMyVotes({})
    setDecisionResolved(false)
    setPreferencesSubmittedFor([])
    setPreferences(emptyPreferences)
    setCurrentUser(null)
  }, [])

  const adoptTechnicalTripContext = useCallback(({ membershipId: nextMembershipId, tripId: nextTripId, guestToken, inviteToken, profile }) => {
    // An external switch supersedes an invite that was verifying another trip.
    // The invite flow itself raises inviteAdoptDepthRef so its own adopt does not cancel the POST.
    if (inviteAdoptDepthRef.current === 0) inviteCreationRef.current?.invalidate()
    // Membership IDs are incarnation-specific. Clear all Membership-scoped
    // React data before moving from a removed A to a freshly joined B.
    clearMembershipScopedState()
    const forceGuest = Boolean(profile?.isGuest)
    let adopted
    if (forceGuest) {
      adopted = sessionRuntime.adoptGuestAuth({
        token: guestToken,
        membershipId: nextMembershipId,
        activeTripId: nextTripId,
        ...(inviteToken ? { inviteToken } : {}),
      })
    } else {
      adopted = sessionRuntime.adoptTechnicalTripContext({
        membershipId: nextMembershipId,
        activeTripId: nextTripId,
        ...(inviteToken ? { inviteToken } : {}),
      })
    }
    if (forceGuest) {
      setHasAccountSession(false)
      setTripSummaries([])
      setTripSummariesStatus('not-needed')
    }
    setMembershipId(nextMembershipId)
    setActiveTripId(nextTripId)
    if (profile) {
      setCurrentUser({
        membershipId: nextMembershipId,
        id: profile.id || nextMembershipId,
        name: profile.name || 'Guest',
        initials: profile.initials || initialsFor(profile.name),
        email: profile.email || null,
        role: profile.role || 'participant',
        tripId: nextTripId,
        isGuest: forceGuest,
      })
    }
    return adopted
  }, [clearMembershipScopedState, sessionRuntime])

  const logout = useCallback(async () => {
    clearAllInviteLinks()
    inviteCreationRef.current?.invalidate()
    const result = await sessionRuntime.logoutTechnicalSession(technicalSessionFacts, {
      revoke: async () => publicRequestJson('/api/auth/logout', {
        method: 'POST',
        headers: identityHeadersFor(technicalSessionFacts.kind === 'guest' ? 'trip' : 'account'),
      }),
    })
    setHasAccountSession(false)
    setMembershipId(result.facts.kind === 'none' ? '' : (result.facts.membershipId || ''))
    setActiveTripId(result.facts.kind === 'none' ? '' : (result.facts.activeTripId || ''))
    setCurrentUser(null)
    setTripSummaries([])
    setTripSummariesStatus('not-needed')
    window.top.location.href = loginUrl()
  }, [identityHeadersFor, publicRequestJson, sessionRuntime, technicalSessionFacts])

  // Create a real backend trip. This used to create an in-memory draft id.
  // The backend did not know that trip existed, so generation, invites, and preferences could not work.
  const createTrip = useCallback(async payload => {
    setLoading(current => ({ ...current, action: true }))
    try {
      const created = await accountRequestJson('/api/trips', {
        method: 'POST',
        body: JSON.stringify(payload),
      })
      const normalizedTrip = {
        ...normalizeTrip(created),
        isCreated: true,
        membership_id: created.membership_id,
        my_role: 'organizer',
      }
      setTrip(normalizedTrip)
      setPlanId(null)
      setPlanRevision(null)
      planEpochRef.current = emptyPlanEpoch(created.id)
      if (pendingA1WriteRef.current) {
        publishWriteTerminal(lastA1WriteResultRef, setLastA1WriteResult, pendingA1WriteRef.current, { outcome: 'discarded' })
      } else {
        lastA1WriteResultRef.current = null
        setLastA1WriteResult(null)
      }
      pendingA1WriteRef.current = null
      activeWriteRef.current = null
      setPlanSnapshotPending(false)
      setPendingA1Write(null)
      setPlanBlockedReason('')
      setDays([])
      setNotices([])
      setBaseUpdates([])
      setActiveRounds([])
      setActiveProposals([])
      setTrips(current => [normalizedTrip, ...current.filter(item => item.id !== normalizedTrip.id)])
      // You have a different membership in the new trip. If the frontend does not switch to it,
      // invites, generation, and preferences are rejected because the identity belongs to another trip.
      if (created.membership_id) {
        adoptTechnicalTripContext({
          membershipId: created.membership_id,
          tripId: created.id,
          profile: created.member || {
            id: currentUser?.id,
            name: currentUser?.name,
            initials: currentUser?.initials,
            email: currentUser?.email,
            role: 'organizer',
            tripId: created.id,
            isGuest: false,
          },
        })
      }
      if (hasAccountSession) {
        refreshTripSummaries().catch(() => setTripSummariesStatus('failed'))
      }
      return created
    } catch (err) {
      setError(friendlyError(err))
      throw err
    } finally {
      setLoading(current => ({ ...current, action: false }))
    }
  }, [accountRequestJson, adoptTechnicalTripContext, currentUser, hasAccountSession, refreshTripSummaries])

  const accountRequestJsonRef = useRef(accountRequestJson)
  accountRequestJsonRef.current = accountRequestJson
  const sessionRequestJsonRef = useRef(sessionRequestJson)
  sessionRequestJsonRef.current = sessionRequestJson
  const adoptTechnicalTripContextRef = useRef(adoptTechnicalTripContext)
  adoptTechnicalTripContextRef.current = adoptTechnicalTripContext
  const sessionRuntimeRef = useRef(sessionRuntime)
  sessionRuntimeRef.current = sessionRuntime

  const createInvite = useCallback(async routeTripId => {
    return inviteCreationRef.current.createVerifiedInvite({
      routeTripId,
      readSession: () => technicalSessionFactsRef.current,
      listAccountTrips: () => accountRequestJsonRef.current('/api/trips'),
      adoptAccountTrip: ({ membershipId: nextMembershipId, tripId, role }) => {
        const user = currentUserRef.current
        inviteAdoptDepthRef.current += 1
        try {
          return adoptTechnicalTripContextRef.current({
            membershipId: nextMembershipId,
            tripId,
            profile: {
              id: user?.id,
              name: user?.name,
              initials: user?.initials,
              email: user?.email,
              role: role || 'organizer',
              tripId,
              isGuest: false,
            },
          })
        } finally {
          inviteAdoptDepthRef.current -= 1
        }
      },
      postInvite: ({ tripId, facts }) => {
        const identity = sessionRuntimeRef.current.requestIdentityFor('trip', facts)
        if (!identity.ok || identity.headers['X-Trip-Id'] !== tripId) {
          throw new Error(INVITE_UNAVAILABLE_MESSAGE)
        }
        return sessionRequestJsonRef.current('trip', `/api/trips/${tripId}/invite`, {
          method: 'POST',
          headers: identity.headers,
        })
      },
    })
  }, [])

  const replaceInvite = useCallback(async routeTripId => {
    return inviteCreationRef.current.replaceVerifiedInvite({
      routeTripId,
      readSession: () => technicalSessionFactsRef.current,
      listAccountTrips: () => accountRequestJsonRef.current('/api/trips'),
      adoptAccountTrip: ({ membershipId: nextMembershipId, tripId, role }) => {
        const user = currentUserRef.current
        inviteAdoptDepthRef.current += 1
        try {
          return adoptTechnicalTripContextRef.current({
            membershipId: nextMembershipId,
            tripId,
            profile: {
              id: user?.id,
              name: user?.name,
              initials: user?.initials,
              email: user?.email,
              role: role || 'organizer',
              tripId,
              isGuest: false,
            },
          })
        } finally {
          inviteAdoptDepthRef.current -= 1
        }
      },
      replaceInvite: ({ tripId, facts }) => {
        const identity = sessionRuntimeRef.current.requestIdentityFor('trip', facts)
        if (!identity.ok || identity.headers['X-Trip-Id'] !== tripId) {
          throw new Error(INVITE_UNAVAILABLE_MESSAGE)
        }
        const idempotencyKey = globalThis.crypto?.randomUUID?.() || `replace-${Date.now()}`
        return sessionRequestJsonRef.current('trip', `/api/trips/${tripId}/invite/replace`, {
          method: 'POST',
          headers: { ...identity.headers, 'Idempotency-Key': idempotencyKey },
        })
      },
    })
  }, [])

  const invalidateInviteCreation = useCallback(() => {
    inviteCreationRef.current?.invalidate()
  }, [])

  const loadActiveInvite = useCallback(async routeTripId => {
    return inviteCreationRef.current.loadVerifiedInvite({
      routeTripId,
      readSession: () => technicalSessionFactsRef.current,
      listAccountTrips: () => accountRequestJsonRef.current('/api/trips'),
      adoptAccountTrip: ({ membershipId: nextMembershipId, tripId, role }) => {
        const user = currentUserRef.current
        inviteAdoptDepthRef.current += 1
        try {
          return adoptTechnicalTripContextRef.current({
            membershipId: nextMembershipId,
            tripId,
            profile: {
              id: user?.id,
              name: user?.name,
              initials: user?.initials,
              email: user?.email,
              role: role || 'organizer',
              tripId,
              isGuest: false,
            },
          })
        } finally {
          inviteAdoptDepthRef.current -= 1
        }
      },
      readInvite: ({ tripId, facts }) => {
        const identity = sessionRuntimeRef.current.requestIdentityFor('trip', facts)
        if (!identity.ok || identity.headers['X-Trip-Id'] !== tripId) {
          throw new Error(INVITE_UNAVAILABLE_MESSAGE)
        }
        return sessionRequestJsonRef.current('trip', `/api/trips/${tripId}/invite`, {
          method: 'GET',
          headers: identity.headers,
        })
      },
    })
  }, [])

  const reportInviteShare = useCallback(async (routeTripId, inviteId, eventName) => {
    return requestJson(`/api/trips/${routeTripId}/activation-events`, {
      method: 'POST',
      body: JSON.stringify({ event_name: eventName, invite_id: inviteId }),
    })
  }, [requestJson])

  const revokeInvite = useCallback(async inviteId => {
    return requestJson(`/api/invites/${inviteId}/revoke`, { method: 'POST' })
  }, [requestJson])

  const loadFinalPlan = useCallback(async tripId => {
    return requestJson(`/api/trips/${tripId}/final-plan`)
  }, [requestJson])

  const approveFinalPlan = useCallback(async (tripId, itineraryRevision) => {
    return requestJson(`/api/trips/${tripId}/final-plan/approve`, {
      method: 'POST',
      body: JSON.stringify({ itinerary_revision: itineraryRevision }),
    })
  }, [requestJson])

  const getInvite = useCallback(async token => {
    return requestInviteWithTokenFallback({
      token,
      pathRequest: value => publicRequestJson(`/api/invites/${value}`),
      bodyRequest: value => publicRequestJson('/api/invites/preview', {
        method: 'POST',
        headers: { 'X-Invite-Token': value },
        body: JSON.stringify({ token: value }),
      }),
    })
  }, [publicRequestJson])

  const joinInvite = useCallback(async (token, displayName) => {
    const facts = technicalSessionFactsRef.current
    const send = facts?.kind === 'guest'
      ? (path, options) => sessionRequestJsonRef.current('trip', path, options)
      : publicRequestJson
    const joined = await requestInviteWithTokenFallback({
      token,
      pathRequest: value => send(`/api/invites/${value}/join`, {
        method: 'POST',
        body: JSON.stringify(guestJoinPayload(displayName)),
      }),
      bodyRequest: value => send('/api/invites/join', {
        method: 'POST',
        headers: { 'X-Invite-Token': value },
        body: JSON.stringify({ ...guestJoinPayload(displayName), token: value }),
      }),
    })
    return validateInviteJoinResult(joined, 'guest')
  }, [publicRequestJson])

  const joinAccountInvite = useCallback(async token => {
    const joined = await requestInviteWithTokenFallback({
      token,
      pathRequest: value => accountRequestJson(`/api/invites/${value}/account-join`, {
        method: 'POST',
        body: JSON.stringify({}),
      }),
      bodyRequest: value => accountRequestJson('/api/invites/account-join', {
        method: 'POST',
        headers: { 'X-Invite-Token': value },
        body: JSON.stringify({ token: value }),
      }),
    })
    return validateInviteJoinResult(joined, 'account')
  }, [accountRequestJson])

  const fetchRound = useCallback(async (roundId, fallback = {}) => {
    const raw = await requestJson(`/api/rounds/${roundId}`)
    const normalized = normalizeRound(raw, myVotes, fallback)
    setActiveRounds(current => [normalized, ...current.filter(round => round.id !== normalized.id)])
    return normalized
  }, [myVotes, requestJson])

  const fetchProposal = useCallback(async (proposalId, fallback) => {
    const raw = await requestJson(`/api/proposals/${proposalId}`)
    const normalized = normalizeProposal(raw, fallback)
    setActiveProposals(current => [normalized, ...current.filter(proposal => proposal.id !== normalized.id)])
    return normalized
  }, [requestJson])

  const classify = useCallback(async ({ item, actionType, request, patch = null }) => {
    setLoading(current => ({ ...current, action: true }))
    setError('')
    try {
      const body = patch ? { ...patch, request } : { ...requestPatch(actionType, item, request), request }
      return await requestJson(`/api/plans/items/${item.id}/classify`, {
        method: 'POST',
        body: JSON.stringify(body),
      })
    } catch (err) {
      const message = friendlyError(err)
      if (err.status === 409 || err.status === 422) notify(message)
      else setError(message)
      throw err
    } finally {
      setLoading(current => ({ ...current, action: false }))
    }
  }, [notify, requestJson])

  // -------------------- Preferences and six constraint kinds --------------------
  // There is no "someone else" slot in the route; backend has the same shape.

  const loadMyPreferences = useCallback(async () => {
    const tripId = resolveActiveTripId()
    return requestJson(`/api/trips/${tripId}/preferences/me`)
  }, [requestJson, resolveActiveTripId])

  const saveMyPreferences = useCallback(async payload => {
    const tripId = resolveActiveTripId()
    setLoading(current => ({ ...current, action: true }))
    try {
      const saved = await requestJson(`/api/trips/${tripId}/preferences/me`, {
        method: 'PUT',
        body: JSON.stringify(payload),
      })
      const pref = saved.preference || {}
      setPreferences(current => ({
        ...current,
        preferredRange: {
          start: parseISODate(pref.preferred_start_date) || current.preferredRange.start,
          end: parseISODate(pref.preferred_end_date) || current.preferredRange.end,
        },
        availableRange: {
          start: parseISODate(pref.available_start_date) || current.availableRange.start,
          end: parseISODate(pref.available_end_date) || current.availableRange.end,
        },
        idealBudget: pref.ideal_budget ?? current.idealBudget,
        maxBudget: pref.maximum_budget ?? current.maxBudget,
        budgetVisibility: pref.budget_visibility || current.budgetVisibility,
        pace: pref.travel_style || current.pace,
        interests: pref.top_interests?.length ? pref.top_interests : current.interests,
      }))
      await Promise.all([
        refreshCurrentUser(),
        refreshTrip(),
        refreshPlan(),
        refreshUpdates(),
        refreshActions(),
        hasAccountSession
          ? refreshTripSummaries().catch(() => {
            setTripSummariesStatus('failed')
            return null
          })
          : Promise.resolve([]),
      ])
      return saved
    } catch (err) {
      setError(friendlyError(err))
      throw err
    } finally {
      setLoading(current => ({ ...current, action: false }))
    }
  }, [hasAccountSession, refreshActions, refreshCurrentUser, refreshPlan, refreshTrip, refreshTripSummaries, refreshUpdates, requestJson, resolveActiveTripId])

  // Adding a constraint returns conflicts showing which plan items it hits.
  // Backend reports only and does not auto-edit; the user may prefer relaxing the requirement.
  const addConstraint = useCallback(async payload => {
    const tripId = resolveActiveTripId()
    const result = await requestJson(`/api/trips/${tripId}/constraints`, {
      method: 'POST',
      body: JSON.stringify(payload),
    })
    await refreshPlan()
    return result
  }, [refreshPlan, requestJson, resolveActiveTripId])

  const updateConstraint = useCallback(async (constraintId, payload) => {
    const result = await requestJson(`/api/constraints/${constraintId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
    await refreshPlan()
    return result
  }, [refreshPlan, requestJson])

  const deleteConstraint = useCallback(async constraintId => {
    const result = await requestJson(`/api/constraints/${constraintId}`, { method: 'DELETE' })
    await refreshPlan()
    return result
  }, [refreshPlan, requestJson])

  const loadMembers = useCallback(async () => {
    const tripId = resolveActiveTripId()
    return requestJson(`/api/trips/${tripId}/members`)
  }, [requestJson, resolveActiveTripId])

  const loadComments = useCallback(async () => {
    const tripId = resolveActiveTripId()
    return requestJson(`/api/trips/${tripId}/comments`)
  }, [requestJson, resolveActiveTripId])

  const loadChangeLog = useCallback(async () => {
    if (!planId) return []
    return requestJson(`/api/plans/${planId}/changes`)
  }, [planId, requestJson])

  const addComment = useCallback(async (itemId, text) => {
    setLoading(current => ({ ...current, action: true }))
    setError('')
    try {
      return await requestJson(`/api/plans/items/${itemId}/comments`, {
        method: 'POST',
        body: JSON.stringify({ text }),
      })
    } catch (err) {
      const message = friendlyError(err)
      if (err.status === 422) notify(message)
      else setError(message)
      throw err
    } finally {
      setLoading(current => ({ ...current, action: false }))
    }
  }, [notify, requestJson])

  const setItemBooked = useCallback(async (itemId, booked) => {
    const requestTripId = activeTripIdRef.current
    const requestMembershipId = membershipIdRef.current
    const gen = ++a2ActionGenRef.current
    setLoading(current => ({ ...current, action: true }))
    setError('')
    try {
      const item = await requestJson(`/api/plans/items/${itemId}/booking`, {
        method: 'PATCH',
        body: JSON.stringify({ booked }),
      })
      if (activeTripIdRef.current !== requestTripId || membershipIdRef.current !== requestMembershipId) {
        return { ignored: true, item }
      }
      await Promise.all([refreshPlan(), refreshUpdates()])
      return item
    } catch (err) {
      const message = friendlyError(err)
      if (activeTripIdRef.current === requestTripId && membershipIdRef.current === requestMembershipId) {
        await refreshPlan().catch(() => null)
        if (err.status === 409 || err.status === 422) notify(message)
        else setError(message)
      }
      throw err
    } finally {
      if (a2ActionGenRef.current === gen) setLoading(current => ({ ...current, action: false }))
    }
  }, [notify, refreshPlan, refreshUpdates, requestJson])

  const findPlanItem = itemId => {
    for (const day of daysRef.current || []) {
      const found = (day.items || []).find(item => item.id === itemId)
      if (found) return found
    }
    return null
  }

  const setItemApproval = useCallback(async ({ itemId, approved, itemContentVersion, tripId, membershipId }) => {
    const requestTripId = tripId || activeTripIdRef.current
    const requestMembershipId = membershipId || membershipIdRef.current
    const version = Number(itemContentVersion)
    if (!itemId || !Number.isFinite(version) || typeof approved !== 'boolean') {
      throw new Error('Approval request is incomplete.')
    }
    const key = `${requestTripId}:${requestMembershipId}:${itemId}:${version}:${approved}`
    const existing = approvalInflightRef.current.get(key)
    if (existing) return existing
    const task = (async () => {
      try {
        const result = await requestJson(`/api/plan-items/${itemId}/approval`, {
          method: 'PUT',
          body: JSON.stringify({ approved, item_content_version: version }),
        })
        if (activeTripIdRef.current !== requestTripId || membershipIdRef.current !== requestMembershipId) {
          return { ignored: true, result }
        }
        try {
          const seqAtRefresh = planFetchSeqRef.current
          const snapshot = await refreshPlan()
          if (activeTripIdRef.current !== requestTripId || membershipIdRef.current !== requestMembershipId) {
            return { ignored: true, result }
          }
          if (snapshot) return result
          if (planFetchSeqRef.current !== seqAtRefresh + 1) return result
          const error = new Error('Approval saved. Refresh the itinerary to see it.')
          error.approval = {
            kind: 'refresh_failed',
            retrySameState: false,
            refreshOnly: true,
            message: 'Approval saved. Refresh the itinerary to see it.',
          }
          throw error
        } catch (refreshErr) {
          if (refreshErr.approval?.kind === 'refresh_failed') throw refreshErr
          if (activeTripIdRef.current !== requestTripId || membershipIdRef.current !== requestMembershipId) {
            return { ignored: true, result }
          }
          const error = new Error('Approval saved. Refresh the itinerary to see it.')
          error.approval = {
            kind: 'refresh_failed',
            retrySameState: false,
            refreshOnly: true,
            message: 'Approval saved. Refresh the itinerary to see it.',
          }
          throw error
        }
      } catch (err) {
        if (err.approval?.kind === 'refresh_failed') throw err
        err.approval = interpretApprovalError(err)
        if (
          (err.approval.kind === 'stale' || err.approval.kind === 'locked')
          && activeTripIdRef.current === requestTripId
          && membershipIdRef.current === requestMembershipId
        ) {
          await refreshPlan().catch(() => null)
        }
        throw err
      } finally {
        if (approvalInflightRef.current.get(key) === task) approvalInflightRef.current.delete(key)
      }
    })()
    approvalInflightRef.current.set(key, task)
    return task
  }, [refreshPlan, requestJson])

  const createChangeRequest = useCallback(async ({ itemId, body }) => {
    const requestTripId = activeTripIdRef.current
    const requestMembershipId = membershipIdRef.current
    const inflightKey = `${requestTripId}:${requestMembershipId}:${itemId}`
    if (changeRequestInflightRef.current.has(inflightKey)) {
      throw Object.assign(new Error('This request is already being sent.'), { status: 409 })
    }
    changeRequestInflightRef.current.set(inflightKey, true)
    try {
      const result = await requestJson(`/api/plan-items/${itemId}/change-requests`, {
        method: 'POST',
        body: JSON.stringify({ body }),
      })
      if (activeTripIdRef.current !== requestTripId || membershipIdRef.current !== requestMembershipId) {
        return { ignored: true, result }
      }
      setChangeRequestEpoch(current => current + 1)
      return result
    } catch (err) {
      if (activeTripIdRef.current === requestTripId && membershipIdRef.current === requestMembershipId) {
        const message = interpretChangeRequestError(err).message
        if (err.status === 409 || err.status === 422 || err.status === 403) notify(message)
        else setError(message)
      }
      throw err
    } finally {
      if (changeRequestInflightRef.current.get(inflightKey)) changeRequestInflightRef.current.delete(inflightKey)
    }
  }, [notify, requestJson])

  const listChangeRequests = useCallback(async ({ status = 'open' } = {}) => {
    const tripId = activeTripIdRef.current
    const requestMembershipId = membershipIdRef.current
    if (!tripId) return []
    const result = await requestJson(`/api/trips/${tripId}/change-requests?status=${encodeURIComponent(status)}`)
    if (activeTripIdRef.current !== tripId || membershipIdRef.current !== requestMembershipId) {
      return []
    }
    return result
  }, [requestJson])

  const markChangeRequestHandled = useCallback(async requestId => {
    const tripId = activeTripIdRef.current
    const requestMembershipId = membershipIdRef.current
    if (currentUserRef.current?.role !== 'organizer') {
      throw Object.assign(new Error('Only the organizer can mark a request handled.'), { status: 403 })
    }
    const result = await requestJson(`/api/change-requests/${requestId}`, {
      method: 'PATCH',
      body: JSON.stringify({ handled: true }),
    })
    if (activeTripIdRef.current !== tripId || membershipIdRef.current !== requestMembershipId) {
      return { ignored: true, result }
    }
    setChangeRequestEpoch(current => current + 1)
    return result
  }, [requestJson])

  const getOfflineChangeSummary = useCallback(async () => {
    const tripId = activeTripIdRef.current
    const requestMembershipId = membershipIdRef.current
    if (!tripId) return { initialized: false, count: 0, through: null }
    const result = await requestJson(`/api/trips/${tripId}/offline-change-summary`)
    if (activeTripIdRef.current !== tripId || membershipIdRef.current !== requestMembershipId) {
      return { ignored: true }
    }
    return result
  }, [requestJson])

  const acknowledgeOfflineChangeSummary = useCallback(async ({ through }) => {
    const tripId = activeTripIdRef.current
    const requestMembershipId = membershipIdRef.current
    if (!tripId) throw new Error('Missing trip session')
    const result = await requestJson(`/api/trips/${tripId}/offline-change-summary/acknowledge`, {
      method: 'POST',
      body: JSON.stringify({ through: through === undefined ? null : through }),
    })
    if (activeTripIdRef.current !== tripId || membershipIdRef.current !== requestMembershipId) {
      return { ignored: true, result }
    }
    return result
  }, [requestJson])

  const noteAcknowledgement = useCallback((submittedPlanId, acknowledgement) => {
    const recorded = recordAcknowledgement(
      planEpochRef.current,
      acknowledgement,
      submittedPlanId,
      activeTripIdRef.current,
    )
    planEpochRef.current = recorded.epoch
    setPlanSnapshotPending(snapshotPending(planEpochRef.current))
    return recorded.kind
  }, [])

  const refreshAfterWrite = useCallback(async (tripId, currentPlanId) => {
    if (activeTripIdRef.current !== tripId || planIdRef.current !== currentPlanId) {
      return { refresh: 'ignored' }
    }
    try {
      const snapshot = await refreshPlan()
      if (activeTripIdRef.current !== tripId || planIdRef.current !== currentPlanId) {
        return { refresh: 'ignored' }
      }
      if (snapshotPending(planEpochRef.current)) {
        return { refresh: snapshot ? 'pending' : 'failed' }
      }
      return { refresh: 'applied' }
    } catch (err) {
      if (activeTripIdRef.current !== tripId || planIdRef.current !== currentPlanId) {
        return { refresh: 'ignored' }
      }
      return { refresh: 'failed', refreshError: err }
    }
  }, [refreshPlan])

  const submitDirectEdit = useCallback(async ({
    operations,
    idempotencyKey,
    expectedRevision,
    tripId: attemptTripId,
    planId: attemptPlanId,
    kind: attemptKind = 'direct_edit',
  }) => {
    const tripId = activeTripIdRef.current
    const currentPlanId = planIdRef.current
    const eligibility = canSubmitAgainstSnapshot({
      appliedRevision: planEpochRef.current.revision,
      acknowledgedRevision: planEpochRef.current.acknowledgedRevision,
      tripId,
      planId: currentPlanId,
      attemptTripId,
      attemptPlanId,
    })
    const revision = expectedRevision ?? planEpochRef.current.revision
    if (!eligibility.ok || revision == null || !idempotencyKey || !operations?.length) {
      return {
        outcome: 'rejected',
        failure: {
          kind: eligibility.reason || 'invalid',
          message: eligibility.message || 'The plan is still loading.',
          retrySameKey: false,
        },
      }
    }
    if (activeWriteRef.current && activeWriteRef.current !== idempotencyKey) {
      return {
        outcome: 'rejected',
        failure: {
          kind: 'busy',
          message: 'Wait for the current edit to finish.',
          retrySameKey: false,
        },
      }
    }
    const inflightKey = `${tripId}:${currentPlanId}:${idempotencyKey}`
    const existing = directEditInflightRef.current.get(inflightKey)
    if (existing) return existing
    const pendingWrite = pendingA1WriteRef.current
    if (pendingWrite?.status === 'unknown' && pendingWrite.idempotencyKey !== idempotencyKey) {
      return {
        outcome: 'rejected',
        failure: {
          kind: 'busy',
          message: 'Finish or retry the current edit first.',
          retrySameKey: false,
        },
      }
    }
    const attemptRecord = {
      kind: attemptKind || 'direct_edit',
      tripId,
      planId: currentPlanId,
      membershipId: membershipIdRef.current,
      expectedRevision: revision,
      payload: operations,
      idempotencyKey,
      status: 'unknown',
      done: false,
    }
    activeWriteRef.current = idempotencyKey
    pendingA1WriteRef.current = attemptRecord
    setPendingA1Write(attemptRecord)
    const task = (async () => {
      let result = { outcome: 'unknown' }
      try {
        const acknowledgement = await requestJson(`/api/plans/${currentPlanId}/direct-edits`, {
          method: 'POST',
          headers: {
            'Idempotency-Key': idempotencyKey,
            'X-Expected-Plan-Revision': String(revision),
          },
          body: JSON.stringify({ operations }),
        })
        if (
          activeTripIdRef.current !== tripId
          || planIdRef.current !== currentPlanId
          || membershipIdRef.current !== attemptRecord.membershipId
        ) {
          result = { outcome: 'ignored', acknowledgement }
          return result
        }
        const kind = noteAcknowledgement(currentPlanId, acknowledgement)
        const refreshed = await refreshAfterWrite(tripId, currentPlanId)
        if (activeTripIdRef.current === tripId && membershipIdRef.current) {
          await refreshUpdates().catch(() => null)
        }
        result = {
          outcome: kind === 'replay' ? 'replayed' : 'committed',
          acknowledgement,
          refresh: refreshed.refresh,
        }
        return result
      } catch (err) {
        const failure = interpretDirectEditError(err)
        err.directEdit = failure
        if (failure.kind === 'stale' && activeTripIdRef.current === tripId) {
          const refreshed = await refreshAfterWrite(tripId, currentPlanId)
          result = {
            outcome: 'rejected',
            failure: { ...failure, refreshFailed: refreshed.refresh === 'failed' },
            acknowledgement: null,
            refresh: refreshed.refresh,
          }
          return result
        }
        result = { outcome: failure.retrySameKey ? 'unknown' : 'rejected', failure, acknowledgement: null }
        return result
      } finally {
        directEditInflightRef.current.delete(inflightKey)
        const nextPending = resolvePendingAfterWrite({
          attempt: attemptRecord,
          outcome: result.outcome,
          refresh: result.refresh,
          currentTripId: activeTripIdRef.current,
          currentPlanId: planIdRef.current,
        })
        if (result.outcome && result.outcome !== 'unknown') {
          publishWriteTerminal(lastA1WriteResultRef, setLastA1WriteResult, attemptRecord, result)
        }
        if (attemptRecord.tripId !== activeTripIdRef.current || attemptRecord.planId !== planIdRef.current) {
          if (result.outcome === 'unknown' || result.outcome === 'ignored') {
            publishWriteTerminal(lastA1WriteResultRef, setLastA1WriteResult, attemptRecord, { outcome: 'discarded' })
          }
          if (pendingA1WriteRef.current?.idempotencyKey === idempotencyKey) {
            pendingA1WriteRef.current = null
            setPendingA1Write(null)
          }
        } else {
          pendingA1WriteRef.current = nextPending
          setPendingA1Write(nextPending)
        }
        if (nextPending?.status !== 'unknown' && activeWriteRef.current === idempotencyKey) {
          activeWriteRef.current = null
        }
      }
    })()
    directEditInflightRef.current.set(inflightKey, task)
    return task
  }, [noteAcknowledgement, refreshAfterWrite, refreshUpdates, requestJson])

  const addPlanItem = useCallback(async ({
    title,
    dayDate,
    startHour,
    durationMin,
    idempotencyKey,
    expectedRevision,
    tripId: attemptTripId,
    planId: attemptPlanId,
  }) => {
    const tripId = activeTripIdRef.current
    const currentPlanId = planIdRef.current
    const eligibility = canSubmitAgainstSnapshot({
      appliedRevision: planEpochRef.current.revision,
      acknowledgedRevision: planEpochRef.current.acknowledgedRevision,
      tripId,
      planId: currentPlanId,
      attemptTripId,
      attemptPlanId,
    })
    const revision = expectedRevision ?? planEpochRef.current.revision
    if (!currentPlanId) throw new Error('No current plan')
    if (!eligibility.ok || revision == null) {
      const error = new Error(eligibility.message || 'The plan is still loading.')
      error.directEdit = {
        kind: eligibility.reason || 'invalid',
        message: eligibility.message || 'The plan is still loading.',
        retrySameKey: false,
      }
      throw error
    }
    const key = idempotencyKey || createIdempotencyKey()
    if (activeWriteRef.current && activeWriteRef.current !== key) {
      const error = new Error('Wait for the current edit to finish.')
      error.directEdit = { kind: 'busy', message: 'Wait for the current edit to finish.', retrySameKey: false }
      throw error
    }
    const pendingWrite = pendingA1WriteRef.current
    if (pendingWrite?.status === 'unknown' && pendingWrite.idempotencyKey !== key) {
      const error = new Error('Finish or retry the current edit first.')
      error.directEdit = { kind: 'busy', message: 'Finish or retry the current edit first.', retrySameKey: false }
      throw error
    }
    const inflightKey = `${tripId}:${currentPlanId}:add:${key}`
    const existing = directEditInflightRef.current.get(inflightKey)
    if (existing) return existing
    const attemptRecord = {
      kind: 'manual_add',
      tripId,
      planId: currentPlanId,
      expectedRevision: revision,
      payload: { title, dayDate, startHour, durationMin },
      idempotencyKey: key,
      status: 'unknown',
      done: false,
    }
    activeWriteRef.current = key
    pendingA1WriteRef.current = attemptRecord
    setPendingA1Write(attemptRecord)
    setLoading(current => ({ ...current, action: true }))
    setError('')
    const task = (async () => {
      let result = { outcome: 'unknown' }
      try {
        const acknowledgement = await requestJson(`/api/plans/${currentPlanId}/items`, {
          method: 'POST',
          headers: {
            'Idempotency-Key': key,
            'X-Expected-Plan-Revision': String(revision),
          },
          body: JSON.stringify({
            title: title.trim(),
            day_date: dayDate,
            start_hour: startHour,
            duration_min: durationMin,
          }),
        })
        if (activeTripIdRef.current === tripId && planIdRef.current === currentPlanId) {
          noteAcknowledgement(currentPlanId, acknowledgement)
          const refreshed = await refreshAfterWrite(tripId, currentPlanId)
          if (refreshed.refresh === 'failed') {
            notify('Added. Refresh the itinerary to see it.')
          }
          result = {
            outcome: 'committed',
            acknowledgement,
            refresh: refreshed.refresh,
          }
        } else {
          result = { outcome: 'ignored', acknowledgement }
        }
        return acknowledgement
      } catch (err) {
        const failure = interpretDirectEditError(err)
        err.directEdit = failure
        if (failure.kind === 'stale' && activeTripIdRef.current === tripId) {
          const refreshed = await refreshAfterWrite(tripId, currentPlanId)
          err.directEdit = { ...failure, refreshFailed: refreshed.refresh === 'failed' }
          result = { outcome: 'rejected', refresh: refreshed.refresh }
        } else {
          result = { outcome: failure.retrySameKey ? 'unknown' : 'rejected' }
        }
        if (!failure.retrySameKey && failure.kind !== 'unknown') notify(failure.message)
        throw err
      } finally {
        directEditInflightRef.current.delete(inflightKey)
        const nextPending = resolvePendingAfterWrite({
          attempt: attemptRecord,
          outcome: result.outcome,
          refresh: result.refresh,
          currentTripId: activeTripIdRef.current,
          currentPlanId: planIdRef.current,
        })
        if (result.outcome && result.outcome !== 'unknown') {
          publishWriteTerminal(lastA1WriteResultRef, setLastA1WriteResult, attemptRecord, result)
        }
        if (attemptRecord.tripId !== activeTripIdRef.current || attemptRecord.planId !== planIdRef.current) {
          if (result.outcome === 'unknown' || result.outcome === 'ignored') {
            publishWriteTerminal(lastA1WriteResultRef, setLastA1WriteResult, attemptRecord, { outcome: 'discarded' })
          }
          if (pendingA1WriteRef.current?.idempotencyKey === key) {
            pendingA1WriteRef.current = null
            setPendingA1Write(null)
          }
        } else {
          pendingA1WriteRef.current = nextPending
          setPendingA1Write(nextPending)
        }
        if (nextPending?.status !== 'unknown' && activeWriteRef.current === key) {
          activeWriteRef.current = null
        }
        setLoading(current => ({ ...current, action: false }))
      }
    })()
    directEditInflightRef.current.set(inflightKey, task)
    return task
  }, [noteAcknowledgement, notify, refreshAfterWrite, requestJson])

  const retryPendingA1Write = useCallback(async () => {
    const pending = pendingA1WriteRef.current
    const tripId = activeTripIdRef.current
    const currentPlanId = planIdRef.current
    if (!pendingWriteForWorkspace(pending, { tripId, planId: currentPlanId })) {
      return {
        outcome: 'rejected',
        failure: { kind: 'invalid', message: 'No pending edit in this itinerary.', retrySameKey: false },
      }
    }
    if (pending.status === 'refresh_pending') {
      return {
        outcome: 'rejected',
        failure: { kind: 'invalid', message: 'Refresh the itinerary instead.', retrySameKey: false },
      }
    }
    if (pending.kind === 'manual_add') {
      try {
        const acknowledgement = await addPlanItem({
          ...pending.payload,
          idempotencyKey: pending.idempotencyKey,
          expectedRevision: pending.expectedRevision,
          tripId: pending.tripId,
          planId: pending.planId,
        })
        return {
          outcome: 'committed',
          acknowledgement,
          refresh: pendingA1WriteRef.current?.status === 'refresh_pending' ? 'failed' : 'applied',
        }
      } catch (err) {
        return {
          outcome: err.directEdit?.retrySameKey ? 'unknown' : 'rejected',
          failure: err.directEdit,
        }
      }
    }
    return submitDirectEdit({
      operations: pending.payload,
      idempotencyKey: pending.idempotencyKey,
      expectedRevision: pending.expectedRevision,
      tripId: pending.tripId,
      planId: pending.planId,
      kind: pending.kind,
    })
  }, [addPlanItem, submitDirectEdit])

  const refreshPlanRecovery = useCallback(async () => {
    try {
      const snapshot = await refreshPlan()
      const pending = snapshotPending(planEpochRef.current)
      return {
        ok: Boolean(snapshot) && !pending,
        snapshot,
        snapshotPending: pending,
        pendingWrite: pendingA1WriteRef.current,
      }
    } catch (error) {
      return {
        ok: false,
        snapshot: null,
        snapshotPending: snapshotPending(planEpochRef.current),
        pendingWrite: pendingA1WriteRef.current,
        error,
      }
    }
  }, [refreshPlan])

  const generatePlan = useCallback(async () => {
    const tripId = resolveActiveTripId()
    setLoading(current => ({ ...current, action: true }))
    setError('')
    try {
      const result = await requestJson(`/api/trips/${tripId}/plans/generate`, { method: 'POST' })
      await Promise.all([refreshPlan(), refreshTrip(), refreshUpdates(), refreshActions()])
      return result
    } finally {
      setLoading(current => ({ ...current, action: false }))
    }
  }, [refreshActions, refreshPlan, refreshTrip, refreshUpdates, requestJson, resolveActiveTripId])

  const remindMember = useCallback(async targetMembershipId => {
    const tripId = resolveActiveTripId()
    return requestJson(`/api/trips/${tripId}/members/${targetMembershipId}/remind`, { method: 'POST' })
  }, [requestJson, resolveActiveTripId])

  const extendRound = useCallback(async roundId => {
    setLoading(current => ({ ...current, action: true }))
    setError('')
    try {
      const result = await requestJson(`/api/rounds/${roundId}/extend`, { method: 'POST' })
      const deadline = result.deadline ? new Date(result.deadline).getTime() : Date.now()
      setActiveRounds(current => current.map(round => round.id === roundId
        ? { ...round, closesAt: deadline, windowMs: Math.max(1, deadline - Date.now()) }
        : round))
      await refreshUpdates()
      return result
    } finally {
      setLoading(current => ({ ...current, action: false }))
    }
  }, [refreshUpdates, requestJson])

  const escalateProposal = useCallback(async proposalId => {
    setLoading(current => ({ ...current, action: true }))
    setError('')
    try {
      const result = await requestJson(`/api/proposals/${proposalId}/escalate`, { method: 'POST' })
      setActiveProposals(current => current.map(proposal => proposal.id === proposalId ? { ...proposal, status: result.status } : proposal))
      setUpdateFilter('actions')
      await Promise.all([refreshUpdates(), refreshActions()])
      return result
    } finally {
      setLoading(current => ({ ...current, action: false }))
    }
  }, [refreshActions, refreshUpdates, requestJson])

  const resolveDeadlock = useCallback(async (proposalId, action) => {
    setLoading(current => ({ ...current, action: true }))
    setError('')
    try {
      const result = await requestJson(`/api/proposals/${proposalId}/deadlock`, {
        method: 'POST',
        body: JSON.stringify({ action }),
      })
      setActiveProposals(current => current.filter(proposal => proposal.id !== proposalId))
      setDecisionResolved(true)
      await Promise.all([refreshPlan(), refreshUpdates(), refreshActions()])
      return result
    } finally {
      setLoading(current => ({ ...current, action: false }))
    }
  }, [refreshActions, refreshPlan, refreshUpdates, requestJson])

  const chatWithTrip = useCallback(async ({ message, itemId, history = [] }) => {
    const tripId = resolveActiveTripId()
    setLoading(current => ({ ...current, action: true }))
    setError('')
    try {
      return await requestJson(`/api/trips/${tripId}/chat`, {
        method: 'POST',
        body: JSON.stringify({
          message,
          ...(itemId ? { item_id: itemId } : {}),
          history: history.slice(-10),
        }),
      })
    } catch (err) {
      const message = friendlyError(err)
      if (err.status === 409 || err.status === 422) notify(message)
      else setError(message)
      throw err
    } finally {
      setLoading(current => ({ ...current, action: false }))
    }
  }, [notify, requestJson, resolveActiveTripId])

  const handleOutcome = useCallback(async (outcome, item) => {
    if (outcome.round_id) {
      await fetchRound(outcome.round_id, { itemId: item?.id, itemTitle: item?.title })
      setUpdateFilter('actions')
    }
    if (outcome.proposal_id) {
      await fetchProposal(outcome.proposal_id, {
        headline: outcome.headline,
        detail: outcome.detail,
        sourceItemId: item?.id,
        itemTitle: item?.title,
      })
      setDecisionResolved(false)
      setUpdateFilter('actions')
    }
    await Promise.all([refreshPlan(), refreshUpdates()])
    return outcome
  }, [fetchProposal, fetchRound, refreshPlan, refreshUpdates])

  const submitChange = useCallback(async ({
    item,
    actionType,
    request,
    patch,
    expectedRevision,
    idempotencyKey,
    itemContentVersion,
    tripId,
    planId,
    membershipId,
  }) => {
    const requestTripId = tripId || activeTripIdRef.current
    const requestPlanId = planId || planIdRef.current
    const requestMembershipId = membershipId || membershipIdRef.current
    if (expectedRevision == null || itemContentVersion == null || !idempotencyKey) {
      notify('Review this suggestion against the current itinerary before applying it.')
      return null
    }
    if (
      activeTripIdRef.current !== requestTripId
      || planIdRef.current !== requestPlanId
      || membershipIdRef.current !== requestMembershipId
    ) {
      return { ignored: true }
    }
    const live = findPlanItem(item?.id)
    const target = live || item
    if (target && !itemCanEdit(target)) {
      notify('This activity is protected. Request a change from your trip organizer.')
      return null
    }
    if (!live || Number(live.itemContentVersion) !== Number(itemContentVersion)) {
      notify('This activity changed. Review the current stop before applying the suggestion.')
      await refreshPlan().catch(() => null)
      return null
    }
    const bodyPatch = patch || requestPatch(actionType, item, request)
    const operations = directEditOperationsFromChangePatch(item.id, bodyPatch)
    if (!operations) {
      notify('That suggestion is not a valid itinerary edit.')
      return null
    }
    const result = await submitDirectEdit({
      operations,
      idempotencyKey,
      expectedRevision,
      tripId: requestTripId,
      planId: requestPlanId,
      kind: 'assistant_apply',
    })
    if (
      activeTripIdRef.current !== requestTripId
      || planIdRef.current !== requestPlanId
      || membershipIdRef.current !== requestMembershipId
    ) {
      return { ignored: true, ...result }
    }
    if (result.outcome === 'committed' || result.outcome === 'replayed') {
      return {
        ...(result.acknowledgement || {}),
        applied: result.refresh === 'applied',
        outcome: result.outcome,
        refresh: result.refresh,
      }
    }
    if (result.outcome === 'unknown') {
      notify(result.failure?.message || 'The plan did not confirm this edit. Retry sends the same request.')
      return result
    }
    notify(result.failure?.message || 'The suggestion was not applied.')
    return result
  }, [notify, refreshPlan, submitDirectEdit])

  const searchReplacementPlaces = useCallback(async ({ itemId, query = '' }) => {
    const params = query.trim() ? `?q=${encodeURIComponent(query.trim())}` : ''
    return requestJson(`/api/plans/items/${itemId}/replacement-places${params}`)
  }, [requestJson])

  const objectToNotice = useCallback(async notice => {
    const requestTripId = activeTripIdRef.current
    setLoading(current => ({ ...current, action: true }))
    setError('')
    try {
      const outcome = await requestJson(`/api/updates/${notice.id}/object`, { method: 'POST' })
      if (activeTripIdRef.current !== requestTripId) return { ignored: true, outcome }
      await handleOutcome(outcome, { id: notice.itemId, title: notice.title })
      return outcome
    } catch (err) {
      const message = friendlyError(err)
      if (activeTripIdRef.current !== requestTripId) throw err
      if (err.status === 410) {
        notify('This update can no longer start a vote.')
        await refreshUpdates().catch(() => null)
        return null
      }
      if (err.status === 409 || err.status === 422) notify(message)
      else setError(message)
      throw err
    } finally {
      setLoading(current => ({ ...current, action: false }))
    }
  }, [handleOutcome, notify, refreshUpdates, requestJson])

  const castVote = useCallback(async (roundId, optionId) => {
    setLoading(current => ({ ...current, action: true }))
    setError('')
    try {
      const raw = await requestJson(`/api/rounds/${roundId}/votes`, {
        method: 'POST',
        body: JSON.stringify({ option_id: optionId }),
      })
      setMyVotes(current => ({ ...current, [roundId]: optionId }))
      const existing = activeRounds.find(round => round.id === roundId)
      const normalized = normalizeRound(raw, { ...myVotes, [roundId]: optionId }, existing)
      setActiveRounds(current => [normalized, ...current.filter(round => round.id !== normalized.id)])
      if (normalized.status === 'closed') {
        await refreshAll({ background: true })
      }
      return normalized
    } catch (err) {
      setError(err.message || 'Could not vote')
      throw err
    } finally {
      setLoading(current => ({ ...current, action: false }))
    }
  }, [activeRounds, myVotes, refreshAll, requestJson])

  const resolveProposal = useCallback(async (proposalId, status = 'accepted') => {
    setLoading(current => ({ ...current, action: true }))
    setError('')
    try {
      const result = await requestJson(`/api/proposals/${proposalId}/decisions`, {
        method: 'POST',
        body: JSON.stringify({ status }),
      })
      const normalized = normalizeProposal(result)
      setActiveProposals(current => [normalized, ...current.filter(proposal => proposal.id !== normalized.id)])
      await refreshPlan()
      await refreshUpdates()
      if (result.applied) setDecisionResolved(true)
      return result
    } catch (err) {
      setError(err.message || 'Could not update confirmation')
      throw err
    } finally {
      setLoading(current => ({ ...current, action: false }))
    }
  }, [fetchProposal, refreshPlan, refreshUpdates, requestJson])

  const withdrawProposal = useCallback(proposalId => {
    setActiveProposals(current => proposalId ? current.filter(proposal => proposal.id !== proposalId) : current.slice(1))
    setDecisionResolved(false)
  }, [])

  const resetDemo = useCallback(() => {
    setActiveRounds([])
    setActiveProposals([])
    setDecisionResolved(false)
    refreshAll()
  }, [refreshAll])

  const activeRound = activeRounds.find(round => round.status === 'open') || activeRounds[0] || null
  const activeProposal = activeProposals.find(proposal => ['waiting_affected_members', 'escalated'].includes(proposal.status)) || activeProposals[0] || null

  const value = useMemo(() => ({
    trip, currentUser, days, planId, planRevision, planBlockedReason, planNeedsRefresh, planSnapshotPending, pendingA1Write, lastA1WriteResult,
    collaborationSeq, changeRequestEpoch,
    hasAccountSession,
    membershipId,
    activeTripId,
    restoredTripId,
    appliedPatches: {},
    contestedSlots: [],
    notices,
    baseUpdates,
    personalUpdates,
    activeRounds,
    activeProposals,
    activeRound,
    activeProposal,
    decisionResolved,
    conflictCreated: activeProposals.some(proposal => ['waiting_affected_members', 'escalated'].includes(proposal.status)),
    classify,
    chatWithTrip,
    durableConversationClient,
    logout,
    submitChange,
    submitDirectEdit,
    retryPendingA1Write,
    refreshPlan,
    refreshPlanRecovery,
    searchReplacementPlaces,
    castVote,
    resolveProposal,
    generatePlan,
    remindMember,
    extendRound,
    escalateProposal,
    resolveDeadlock,
    withdrawProposal,
    objectToNotice,
    resetDemo,
    refreshAll,
    adoptTechnicalTripContext,
    readInviteAdoption,
    createInvite,
    replaceInvite,
    loadActiveInvite,
    reportInviteShare,
    invalidateInviteCreation,
    revokeInvite,
    loadFinalPlan,
    approveFinalPlan,
    getInvite,
    joinInvite,
    joinAccountInvite,
    getAccountProfile,
    loading,
    error,
    clearError: () => setError(''),
    updateFilter,
    setUpdateFilter,
    trips,
    tripSummaries,
    tripSummariesStatus,
    createTrip,
    inviteCopied,
    setInviteCopied,
    preferences,
    setPreferences,
    loadMyPreferences,
    saveMyPreferences,
    addConstraint,
    updateConstraint,
    deleteConstraint,
    loadMembers,
    loadComments,
    loadChangeLog,
    addComment,
    addPlanItem,
    setItemBooked,
    setItemApproval,
    createChangeRequest,
    listChangeRequests,
    markChangeRequestHandled,
    getOfflineChangeSummary,
    acknowledgeOfflineChangeSummary,
    preferencesSubmittedFor,
    submitPreferencesFor: tripId => setPreferencesSubmittedFor(current => current.includes(tripId) ? current : [...current, tripId]),
    notify,
  }), [createTrip, activeProposal, activeProposals, activeRound, activeRounds, activeTripId, addPlanItem, adoptTechnicalTripContext, baseUpdates, changeRequestEpoch, collaborationSeq, castVote, chatWithTrip, classify, createInvite, replaceInvite, loadActiveInvite, reportInviteShare, invalidateInviteCreation, currentUser, days, decisionResolved, durableConversationClient, error, getAccountProfile, getInvite, hasAccountSession, inviteCopied, joinAccountInvite, joinInvite, lastA1WriteResult, loading, logout, membershipId, notices, objectToNotice, personalUpdates, pendingA1Write, planBlockedReason, planNeedsRefresh, planSnapshotPending, planId, planRevision, loadMembers, loadComments, loadChangeLog, addComment, readInviteAdoption, refreshPlan, refreshPlanRecovery, retryPendingA1Write, setItemBooked, setItemApproval, createChangeRequest, listChangeRequests, markChangeRequestHandled, getOfflineChangeSummary, acknowledgeOfflineChangeSummary, generatePlan, remindMember, extendRound, escalateProposal, resolveDeadlock, loadMyPreferences, preferences, preferencesSubmittedFor, refreshAll, restoredTripId, saveMyPreferences, addConstraint, updateConstraint, deleteConstraint, resetDemo, resolveProposal, revokeInvite, loadFinalPlan, approveFinalPlan, searchReplacementPlaces, submitChange, submitDirectEdit, trip, trips, tripSummaries, tripSummariesStatus, updateFilter, withdrawProposal])

  if (!currentUser) {
    const isJoinRoute = window.location.hash.startsWith('#/join/')
    if (isJoinRoute) {
      return <TripAppContext.Provider value={value}>{children}{toast && <div className="toast">{toast}</div>}</TripAppContext.Provider>
    }
    const missingSession = (!hasAccountSession && !membershipId) || !activeTripId
    const loadError = error || (missingSession ? 'Join from an invite link or configure a membership session.' : '')
    return <TripAppContext.Provider value={value}>
      <main className="homePage">
        <section className="homeContent">
          <div className="emptyState quietEmptyState">
            <span></span>
            <h2>{loadError ? 'Could not load your profile' : 'Loading Cadensy'}</h2>
            <p>{loadError || 'Fetching your membership and trip data from the backend.'}</p>
            {loadError && <a className="btn btnSecondary" href={loginUrl()} target="_top">Sign in</a>}
            {loadError && !missingSession && <button className="btn btnSecondary" type="button" onClick={refreshAll}>Retry</button>}
          </div>
        </section>
      </main>
      {toast && <div className="toast">{toast}</div>}
    </TripAppContext.Provider>
  }

  return <TripAppContext.Provider value={value}>{children}{toast && <div className="toast">{toast}</div>}</TripAppContext.Provider>
}
