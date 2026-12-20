import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { baseUpdates as fallbackBaseUpdates, demoDataEnabled, initialDays as fallbackDays, trip as fallbackTrip } from './tripContent.js'
import { restoreTripAppBootstrapState } from './technicalSessionBootstrap.js'
import { createSessionRuntime, SESSION_RUNTIME_CODES, sessionRequestIdentityIsCurrent } from '../../../shared/session-runtime/index.js'
import { classifyTechnicalSessionInvalidation } from './technicalSessionInvalidation.js'
import { guestJoinPayload, validateInviteJoinResult } from './invite-join-flow.js'
import { useGenerationRun } from './useGenerationRun.js'
import { createDurableConversationClient } from './durableConversationClient.js'
import { friendlyError, messageFromResponseBody } from './tripContextClientError.js'
import { generationDisclosureText } from './tripContextClientError.js'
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
import {
  assertWorkspaceWriteOnline,
  currentPlanDiscoveryDue,
  currentPlanDiscoveryMetadata,
  keepNewestWorkspaceRevision,
  retainCurrentPlanDiscoveryMetadata,
  fetchWorkspaceSnapshot,
  normalizeWorkspacePlan,
  workspaceQueryIdentity,
  workspaceSnapshotKey,
  workspaceWriteMutationPolicy,
} from './workspaceSnapshot.js'
import {
  cardOperationOverlay,
  sendCardOperationAttempt,
} from './plan-feature/cardOperationContract.js'
import { SemanticMutationQueue } from './plan-feature/semanticMutationQueue.js'
import { isCurrentFinalPlanRequest } from './plan-feature/finalPlanPanelContract.js'
import { enqueuePresenceRequest } from './presenceRequestQueue.js'
import { useWorkspaceUiStore } from './workspaceUiStore.js'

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
  currency: '',
  budgetVisibility: 'planning_only',
  pace: '',
  interests: [],
  interestSelections: [],
  budgetConversion: null,
  hardConstraintsConfirmation: '',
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
  currency: String(raw.currency || 'USD').trim().toUpperCase() || 'USD',
  setupCurrency: raw.currency ? String(raw.currency).trim().toUpperCase() : null,
  expectedGroupSize: raw.expected_group_size ?? null,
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

// Trip reads currently omit setup currency and expected size. Retain facts
// returned by creation for this trip while the workspace remains mounted.
const retainTripSetupFacts = (next, previous) => previous?.id === next.id ? {
  ...next,
  setupCurrency: next.setupCurrency ?? previous.setupCurrency ?? null,
  expectedGroupSize: next.expectedGroupSize ?? previous.expectedGroupSize ?? null,
  currency: next.setupCurrency || previous.setupCurrency || next.currency,
} : next

const normalizeItem = item => {
  const collaboration = normalizeItemCollaboration(item)
  return {
    id: item.id,
    activityCardId: item.id,
    timeCardId: item.time_card_id || null,
    activityPosition: item.activity_position ?? null,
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
  itemId: update.plan_item_id,
  time: 'Just now',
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
  const queryClient = useQueryClient()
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
  const [planId, setPlanId] = useState(null)
  const [planRevision, setPlanRevision] = useState(null)
  const [currentPlanMetadata, setCurrentPlanMetadata] = useState(null)
  const [planSnapshotPending, setPlanSnapshotPending] = useState(false)
  const [pendingA1Write, setPendingA1Write] = useState(null)
  const [lastA1WriteResult, setLastA1WriteResult] = useState(null)
  const [pendingCardOperations, setPendingCardOperations] = useState([])
  const [collaborationSeq, setCollaborationSeq] = useState(0)
  const [approvalStatusSeq, setApprovalStatusSeq] = useState(0)
  const [changeRequestEpoch, setChangeRequestEpoch] = useState(0)
  const [notices, setNotices] = useState([])
  const [baseUpdates, setBaseUpdates] = useState(fallbackBaseUpdates)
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
    idealBudget: '500',
    maxBudget: '650',
    budgetVisibility: 'planning_only',
    pace: 'Relaxed',
    interests: ['Food', 'Culture', 'Relaxed'],
    hardConstraintsConfirmation: 'specific',
    essentialNeeds: [
      { id: 'need-1', text: 'No activities before 9:00 AM', importance: 'required', visibility: 'planning_only' },
    ],
    avoid: 'Very crowded nightlife venues',
  } : emptyPreferences)
  const activeTripIdRef = useRef(activeTripId)
  const planIdRef = useRef(planId)
  const currentPlanMetaRef = useRef(null)
  const membershipIdRef = useRef(membershipId)
  const approvalInflightRef = useRef(new Map())
  const changeRequestInflightRef = useRef(new Map())
  const planEpochRef = useRef(emptyPlanEpoch(activeTripId))
  const planFetchSeqRef = useRef(0)
  const finalPlanFetchSeqRef = useRef(new Map())
  const updatesFetchSeqRef = useRef(0)
  const tripFetchSeqRef = useRef(0)
  const meFetchSeqRef = useRef(0)
  const a2ActionGenRef = useRef(0)
  const directEditInflightRef = useRef(new Map())
  const activeWriteRef = useRef(null)
  const pendingA1WriteRef = useRef(null)
  const lastA1WriteResultRef = useRef(null)
  const semanticMutationQueueRef = useRef(null)
  const cardOperationTransportRef = useRef(null)
  const refreshPlanRef = useRef(null)
  const seenTripIdRef = useRef(activeTripId)
  activeTripIdRef.current = activeTripId
  planIdRef.current = planId
  membershipIdRef.current = membershipId
  if (seenTripIdRef.current !== activeTripId) {
    seenTripIdRef.current = activeTripId
    planEpochRef.current = emptyPlanEpoch(activeTripId)
    planFetchSeqRef.current += 1
    updatesFetchSeqRef.current += 1
    tripFetchSeqRef.current += 1
    meFetchSeqRef.current += 1
    if (pendingA1WriteRef.current) {
      publishWriteTerminal(lastA1WriteResultRef, setLastA1WriteResult, pendingA1WriteRef.current, { outcome: 'discarded' })
    } else {
      lastA1WriteResultRef.current = null
      setLastA1WriteResult(null)
    }
    pendingA1WriteRef.current = null
    activeWriteRef.current = null
    currentPlanMetaRef.current = null
    setCurrentPlanMetadata(null)
    setPlanId(null)
    setPlanRevision(null)
    setPlanSnapshotPending(false)
    setPendingA1Write(null)
  }
  const pollTimerRef = useRef(null)
  const planDiscoveryAtRef = useRef(0)
  const pollFailuresRef = useRef(0)
  const pollDelayRef = useRef(5000)
  const realtimeRefreshRef = useRef(null)
  const generationRefreshRef = useRef(null)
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
  const queryIdentityRef = useRef({
    hasAccountSession,
    membershipId,
    activeTripId,
  })

  useEffect(() => {
    const previous = queryIdentityRef.current
    const changed = previous.hasAccountSession !== hasAccountSession
      || previous.membershipId !== membershipId
      || previous.activeTripId !== activeTripId
    queryIdentityRef.current = { hasAccountSession, membershipId, activeTripId }
    if (changed) {
      queryClient.removeQueries({ queryKey: ['workspace-snapshot'] })
      useWorkspaceUiStore.getState().resetWorkspace()
    }
  }, [activeTripId, hasAccountSession, membershipId, queryClient])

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
    const requestFacts = { ...technicalSessionFacts }
    const requestEpoch = sessionRuntime.getRequestEpoch()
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
      const requestIsCurrent = sessionRequestIdentityIsCurrent({
        scope,
        requestFacts,
        currentFacts: technicalSessionFactsRef.current,
        requestEpoch,
        currentEpoch: sessionRuntime.getRequestEpoch(),
      })
      const invalidationCause = requestIsCurrent ? classifyTechnicalSessionInvalidation({
        scope,
        facts: requestFacts,
        status: response.status,
      }) : null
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

  const workspaceSessionIdentity = workspaceQueryIdentity({ hasAccountSession, membershipId })
  const workspaceKey = workspaceSnapshotKey({
    sessionIdentity: workspaceSessionIdentity,
    membershipId,
    tripId: activeTripId,
    planId,
  })
  const keepCurrentWorkspaceSnapshot = (previous, incoming, requestTripId = activeTripId, requestPlanId = planId) => {
    const accepted = requestPlanId === incoming?.plan_id && shouldApplyPlanSnapshot({
      requestTripId,
      currentTripId: activeTripIdRef.current,
      requestSeq: planFetchSeqRef.current,
      latestSeq: planFetchSeqRef.current,
      retained: planEpochRef.current,
      incoming: { planId: incoming?.plan_id, revision: Number(incoming?.workspace_revision) },
    })
    if (!accepted) return previous || incoming
    return keepNewestWorkspaceRevision(previous, incoming)
  }
  const workspaceQuery = useQuery({
    queryKey: workspaceKey,
    enabled: Boolean(activeTripId && planId && (hasAccountSession || membershipId)),
    queryFn: async () => {
      const requestTripId = activeTripId
      const requestMembershipId = membershipId
      const requestPlanId = planId
      const snapshot = await fetchWorkspaceSnapshot({ requestJson, planId: requestPlanId })
      if (activeTripIdRef.current !== requestTripId || membershipIdRef.current !== requestMembershipId || planIdRef.current !== requestPlanId) {
        throw new Error('Workspace identity changed during snapshot fetch')
      }
      return snapshot
    },
    structuralSharing: keepCurrentWorkspaceSnapshot,
    networkMode: 'online',
    staleTime: 4500,
    refetchInterval: 5000,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
  })
  const presenceSessionIdRef = useRef('')
  if (!presenceSessionIdRef.current && globalThis.crypto?.randomUUID) {
    presenceSessionIdRef.current = globalThis.crypto.randomUUID()
  }
  const presenceQueryKey = [
    'workspace-presence', workspaceSessionIdentity, membershipId, activeTripId, planId,
  ]
  const presenceQuery = useQuery({
    queryKey: presenceQueryKey,
    enabled: Boolean(activeTripId && planId && presenceSessionIdRef.current && (hasAccountSession || membershipId)),
    queryFn: () => requestJson(
      `/api/trips/${encodeURIComponent(activeTripId)}/workspace-presence?plan_id=${encodeURIComponent(planId)}`,
    ),
    refetchInterval: 10000,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
    staleTime: 5000,
  })
  const presencePayloadRef = useRef(null)
  const presenceHeartbeatTimerRef = useRef(null)
  const presenceRequestQueueRef = useRef(Promise.resolve())
  const requestJsonForPresenceRef = useRef(requestJson)
  requestJsonForPresenceRef.current = requestJson
  const sendPresenceHeartbeat = useCallback(payload => enqueuePresenceRequest(
    presenceRequestQueueRef,
    async () => {
      if (
        !payload
        || presencePayloadRef.current !== payload
        || activeTripIdRef.current !== payload.tripId
        || membershipIdRef.current !== payload.membershipId
        || planIdRef.current !== payload.planId
        || sessionRuntime.getRequestEpoch() !== payload.requestEpoch
      ) return null
      try {
        return await requestJsonForPresenceRef.current(`/api/trips/${encodeURIComponent(payload.tripId)}/workspace-presence`, {
          method: 'PUT',
          body: JSON.stringify(payload.body),
        })
      } catch {
        return null
      }
    },
  ), [sessionRuntime])
  useEffect(() => () => {
    if (presenceHeartbeatTimerRef.current) window.clearInterval(presenceHeartbeatTimerRef.current)
  }, [])
  useEffect(() => {
    const current = presencePayloadRef.current
    if (!current) return
    if (
      current.tripId === activeTripId
      && current.planId === planId
      && current.membershipId === membershipId
      && current.requestEpoch === sessionRuntime.getRequestEpoch()
    ) return
    presencePayloadRef.current = null
    if (presenceHeartbeatTimerRef.current) {
      window.clearInterval(presenceHeartbeatTimerRef.current)
      presenceHeartbeatTimerRef.current = null
    }
  }, [activeTripId, membershipId, planId, sessionRuntime])
  const startWorkspacePresence = useCallback(async ({ cardType, cardId, activityKind, owner = null }) => {
    if (!presenceSessionIdRef.current || !activeTripId || !planId || !cardId) return null
    const payload = {
      tripId: activeTripId,
      planId,
      membershipId,
      requestEpoch: sessionRuntime.getRequestEpoch(),
      owner,
      body: {
          session_id: presenceSessionIdRef.current,
          plan_id: planId,
          card_type: cardType,
          card_id: cardId,
          activity_kind: activityKind,
      },
    }
    presencePayloadRef.current = payload
    const response = await sendPresenceHeartbeat(payload)
    if (response && presencePayloadRef.current === payload && !presenceHeartbeatTimerRef.current) {
      presenceHeartbeatTimerRef.current = window.setInterval(() => {
        void sendPresenceHeartbeat(presencePayloadRef.current)
      }, 10000)
    }
    return response
  }, [activeTripId, membershipId, planId, sendPresenceHeartbeat, sessionRuntime])
  const endWorkspacePresence = useCallback(async (owner = null) => {
    if (!presenceSessionIdRef.current || !activeTripId) return null
    if (owner != null && presencePayloadRef.current?.owner !== owner) return null
    const requestTripId = activeTripId
    const requestMembershipId = membershipId
    const requestEpoch = sessionRuntime.getRequestEpoch()
    const sessionId = presenceSessionIdRef.current
    presencePayloadRef.current = null
    if (presenceHeartbeatTimerRef.current) {
      window.clearInterval(presenceHeartbeatTimerRef.current)
      presenceHeartbeatTimerRef.current = null
    }
    return enqueuePresenceRequest(presenceRequestQueueRef, async () => {
      if (
        activeTripIdRef.current !== requestTripId
        || membershipIdRef.current !== requestMembershipId
        || sessionRuntime.getRequestEpoch() !== requestEpoch
      ) return null
      try {
        return await requestJsonForPresenceRef.current(`/api/trips/${encodeURIComponent(requestTripId)}/workspace-presence`, {
          method: 'DELETE',
          body: JSON.stringify({ session_id: sessionId }),
        })
      } catch {
        return null
      }
    })
  }, [activeTripId, membershipId, sessionRuntime])
  const workspaceWriteMutation = useMutation({
    mutationKey: ['workspace-write'],
    mutationFn: ({ path, options }) => requestJson(path, options),
    ...workspaceWriteMutationPolicy,
  })
  cardOperationTransportRef.current = async attempt => {
    const currentSessionIdentity = workspaceQueryIdentity({ hasAccountSession, membershipId })
    if (
      attempt.sessionIdentity !== currentSessionIdentity
      || attempt.membershipId !== membershipIdRef.current
      || attempt.tripId !== activeTripIdRef.current
      || attempt.planId !== planIdRef.current
    ) {
      throw Object.assign(new Error('The active workspace changed before this edit could be sent.'), {
        status: 409,
        body: { detail: { code: 'workspace_identity_changed' } },
      })
    }
    return sendCardOperationAttempt({
      requestJson: (path, options) => workspaceWriteMutation.mutateAsync({ path, options }),
      attempt,
    })
  }

  const workspaceSnapshot = workspaceQuery.data?.plan_id === planId ? workspaceQuery.data : null
  const renderedWorkspaceSnapshot = useMemo(
    () => cardOperationOverlay(workspaceSnapshot, pendingCardOperations, {
      sessionIdentity: workspaceSessionIdentity,
      membershipId,
      tripId: activeTripId,
    }),
    [activeTripId, membershipId, pendingCardOperations, workspaceSessionIdentity, workspaceSnapshot],
  )
  const days = useMemo(() => {
    if (!renderedWorkspaceSnapshot) return demoDataEnabled && !activeTripId ? fallbackDays : []
    return normalizePlan(normalizeWorkspacePlan(currentPlanMetadata, renderedWorkspaceSnapshot))
  }, [activeTripId, currentPlanMetadata, renderedWorkspaceSnapshot])
  const planBlockedReason = workspaceSnapshot?.blocked_reason ?? currentPlanMetadata?.blocked_reason ?? ''
  const planNeedsRefresh = Boolean(workspaceSnapshot?.needs_refresh ?? currentPlanMetadata?.needs_refresh)

  useEffect(() => {
    const snapshot = workspaceQuery.data
    const currentPlan = currentPlanMetaRef.current
    if (!snapshot || !currentPlan || snapshot.plan_id !== currentPlan.plan_id) return
    if (activeTripIdRef.current !== currentPlan.tripId || planIdRef.current !== currentPlan.plan_id) return
    const incomingRevision = Number(snapshot.workspace_revision)
    const previous = planEpochRef.current
    if (!shouldApplyPlanSnapshot({
      requestTripId: currentPlan.tripId,
      currentTripId: activeTripIdRef.current,
      requestSeq: planFetchSeqRef.current,
      latestSeq: planFetchSeqRef.current,
      retained: previous,
      incoming: { planId: snapshot.plan_id, revision: incomingRevision },
    })) return
    planEpochRef.current = appliedSnapshotEpoch(previous, { planId: snapshot.plan_id, revision: incomingRevision }, currentPlan.tripId)
    setPlanRevision(planEpochRef.current.revision)
    setPlanSnapshotPending(snapshotPending(planEpochRef.current))
  }, [workspaceQuery.data])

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
    setTrip(current => retainTripSetupFacts(normalizedTrip, current))
    setTrips(current => current.map(item => item.id === normalizedTrip.id ? retainTripSetupFacts(normalizedTrip, item) : item))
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

  const refreshCurrentPlanDiscovery = useCallback(async () => {
    const requestTripId = activeTripIdRef.current
    const requestMembershipId = membershipIdRef.current
    if (!requestTripId) throw new Error('Missing trip session')
    const seq = ++planFetchSeqRef.current
    try {
      const raw = await requestJson(`/api/trips/${requestTripId}/plans/current`)
      if (activeTripIdRef.current !== requestTripId || membershipIdRef.current !== requestMembershipId || seq !== planFetchSeqRef.current) return null
      const nextMetadata = currentPlanDiscoveryMetadata(raw, requestTripId)
      const previousMetadata = currentPlanMetaRef.current
      const metadata = retainCurrentPlanDiscoveryMetadata(previousMetadata, nextMetadata)
      const discoveredPlanId = metadata?.plan_id || null
      const previousPlanId = planIdRef.current
      currentPlanMetaRef.current = metadata
      if (metadata !== previousMetadata) setCurrentPlanMetadata(metadata)
      if (previousPlanId !== discoveredPlanId) {
        planIdRef.current = discoveredPlanId
        if (pendingA1WriteRef.current) {
          publishWriteTerminal(lastA1WriteResultRef, setLastA1WriteResult, pendingA1WriteRef.current, { outcome: 'discarded' })
        }
        pendingA1WriteRef.current = null
        activeWriteRef.current = null
        setPendingA1Write(null)
        planEpochRef.current = discoveredPlanId
          ? { tripId: requestTripId, planId: discoveredPlanId, revision: null, acknowledgedRevision: null }
          : emptyPlanEpoch(requestTripId)
        setPlanRevision(null)
        setPlanSnapshotPending(false)
        setPlanId(discoveredPlanId)
      }
      return raw
    } catch (err) {
      if (requestTripId !== activeTripIdRef.current || requestMembershipId !== membershipIdRef.current || seq !== planFetchSeqRef.current) return null
      if (err.status === 404) {
        currentPlanMetaRef.current = null
        setCurrentPlanMetadata(null)
        if (planIdRef.current) {
          planIdRef.current = null
          if (pendingA1WriteRef.current) {
            publishWriteTerminal(lastA1WriteResultRef, setLastA1WriteResult, pendingA1WriteRef.current, { outcome: 'discarded' })
          }
          pendingA1WriteRef.current = null
          activeWriteRef.current = null
          setPendingA1Write(null)
          planEpochRef.current = emptyPlanEpoch(requestTripId)
          setPlanId(null)
          setPlanRevision(null)
          setPlanSnapshotPending(false)
        }
        return null
      }
      throw err
    }
  }, [requestJson])

  const refreshPlan = useCallback(async () => {
    const requestTripId = activeTripIdRef.current
    const requestMembershipId = membershipIdRef.current
    if (!requestTripId) throw new Error('Missing trip session')
    const seq = ++planFetchSeqRef.current
    try {
      const currentPlan = await requestJson(`/api/trips/${requestTripId}/plans/current`)
      if (activeTripIdRef.current !== requestTripId || membershipIdRef.current !== requestMembershipId || seq !== planFetchSeqRef.current) return null
      const nextPlanMetadata = currentPlanDiscoveryMetadata(currentPlan, requestTripId)
      const previousPlanMetadata = currentPlanMetaRef.current
      const currentPlanMetadata = retainCurrentPlanDiscoveryMetadata(previousPlanMetadata, nextPlanMetadata)
      currentPlanMetaRef.current = currentPlanMetadata
      if (currentPlanMetadata !== previousPlanMetadata) setCurrentPlanMetadata(currentPlanMetadata)
      let raw = currentPlan
      if (currentPlan?.plan_id) {
        const queryKey = workspaceSnapshotKey({
          sessionIdentity: workspaceQueryIdentity({ hasAccountSession, membershipId: requestMembershipId }),
          membershipId: requestMembershipId,
          tripId: requestTripId,
          planId: currentPlan.plan_id,
        })
        const snapshot = await queryClient.fetchQuery({
          queryKey,
          staleTime: 0,
          retry: 1,
          queryFn: async () => {
            if (activeTripIdRef.current !== requestTripId || membershipIdRef.current !== requestMembershipId) {
              throw new Error('Workspace identity changed before snapshot fetch')
            }
            const incoming = await fetchWorkspaceSnapshot({ requestJson, planId: currentPlan.plan_id })
            if (activeTripIdRef.current !== requestTripId || membershipIdRef.current !== requestMembershipId) {
              throw new Error('Workspace identity changed during snapshot fetch')
            }
            return incoming
          },
          structuralSharing: (previous, incoming) => keepCurrentWorkspaceSnapshot(
            previous,
            incoming,
            requestTripId,
            currentPlan.plan_id,
          ),
        })
        raw = normalizeWorkspacePlan(currentPlan, snapshot)
      }
      if (activeTripIdRef.current !== requestTripId || membershipIdRef.current !== requestMembershipId || seq !== planFetchSeqRef.current) return null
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
      return raw
    } catch (err) {
      if (requestTripId !== activeTripIdRef.current || requestMembershipId !== membershipIdRef.current || seq !== planFetchSeqRef.current) return null
      if (err.status === 404) {
        currentPlanMetaRef.current = null
        setCurrentPlanMetadata(null)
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
        return null
      }
      throw err
    }
  }, [hasAccountSession, queryClient, requestJson])
  refreshPlanRef.current = refreshPlan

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
      return summary ? retainTripSetupFacts({ ...current, ...normalizeTrip(summary) }, current) : current
    })
    setTripSummariesStatus('ready')
    return raw
  }, [accountRequestJson, activeTripId, hasAccountSession])

  const refreshAll = useCallback(async ({ background = false, skipPlan = false } = {}) => {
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
        skipPlan ? Promise.resolve(null) : refreshPlan(),
        refreshUpdates(),
        hasAccountSession
          ? refreshTripSummaries().catch(() => {
            setTripSummariesStatus('failed')
            return null
          })
          : Promise.resolve([]),
      ])
      setCollaborationSeq(current => current + 1)
      setApprovalStatusSeq(current => current + 1)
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
  }, [activeTripId, hasAccountSession, membershipId, refreshAccountUser, refreshCurrentUser, refreshPlan, refreshTrip, refreshTripSummaries, refreshUpdates])

  const refreshRealtimeAuthoritativeState = useCallback(async (scopes = ['trip']) => {
    const requestTripId = activeTripIdRef.current
    const requestMembershipId = membershipIdRef.current
    if (!requestTripId || (!hasAccountSession && !requestMembershipId)) return
    const broad = scopes.includes('trip')
    if (!broad) {
      const work = []
      if (scopes.includes('generation')) work.push(generationRefreshRef.current?.())
      if (scopes.includes('workspace') || scopes.includes('approvals')) work.push(refreshPlan())
      if (scopes.includes('presence')) {
        work.push(queryClient.invalidateQueries({
          queryKey: ['workspace-presence', workspaceSessionIdentity, requestMembershipId, requestTripId, planIdRef.current],
          exact: true,
        }))
      }
      if (scopes.includes('updates')) work.push(refreshUpdates())
      if (scopes.includes('members')) work.push(refreshTrip())
      await Promise.all(work)
      if (
        activeTripIdRef.current !== requestTripId
        || membershipIdRef.current !== requestMembershipId
      ) return
      if (scopes.some(scope => ['members', 'approvals', 'comments', 'changes', 'change_requests'].includes(scope))) {
        setCollaborationSeq(current => current + 1)
      }
      if (scopes.some(scope => ['members', 'approvals'].includes(scope))) {
        setApprovalStatusSeq(current => current + 1)
      }
      if (scopes.includes('change_requests')) setChangeRequestEpoch(current => current + 1)
      return
    }
    generationRefreshRef.current?.()
    const currentPlanId = planIdRef.current
    if (currentPlanId) {
      await queryClient.invalidateQueries({
        queryKey: workspaceSnapshotKey({
          sessionIdentity: workspaceQueryIdentity({ hasAccountSession, membershipId: requestMembershipId }),
          membershipId: requestMembershipId,
          tripId: requestTripId,
          planId: currentPlanId,
        }),
        exact: true,
        refetchType: 'none',
      })
    }
    await Promise.all([
      refreshCurrentUser(),
      refreshTrip(),
      refreshPlan(),
      refreshUpdates(),
      hasAccountSession ? refreshTripSummaries().catch(() => null) : Promise.resolve(null),
    ])
    if (
      activeTripIdRef.current !== requestTripId
      || membershipIdRef.current !== requestMembershipId
    ) return
    setChangeRequestEpoch(current => current + 1)
    setCollaborationSeq(current => current + 1)
    setApprovalStatusSeq(current => current + 1)
  }, [hasAccountSession, queryClient, refreshCurrentUser, refreshPlan, refreshTrip, refreshTripSummaries, refreshUpdates, workspaceSessionIdentity])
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
      const now = Date.now()
      const shouldDiscoverPlan = currentPlanDiscoveryDue(now, planDiscoveryAtRef.current)
      if (shouldDiscoverPlan) planDiscoveryAtRef.current = now
      const [ok] = await Promise.all([
        refreshAll({ background: true, skipPlan: true }),
        shouldDiscoverPlan ? refreshCurrentPlanDiscovery().catch(() => null) : Promise.resolve(null),
      ])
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
  }, [activeTripId, hasAccountSession, membershipId, refreshAll, refreshCurrentPlanDiscovery])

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
      refresh: scopes => realtimeRefreshRef.current?.(scopes) || Promise.resolve(),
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
            coalescer.invalidate(data.scopes).catch(() => null)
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
    currentPlanMetaRef.current = null
    setCurrentPlanMetadata(null)
    queryClient.removeQueries({ queryKey: ['workspace-snapshot'] })
    useWorkspaceUiStore.getState().resetWorkspace()
    setTrip(null)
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
    setPlanSnapshotPending(false)
    setPendingA1Write(null)
    setNotices([])
    setBaseUpdates([])
    setPreferencesSubmittedFor([])
    setPreferences(emptyPreferences)
    setCurrentUser(null)
  }, [queryClient])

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
        ...normalizeTrip({ ...payload, ...created }),
        isCreated: true,
        membership_id: created.membership_id,
        my_role: 'organizer',
      }
      setTrip(normalizedTrip)
      currentPlanMetaRef.current = null
      setCurrentPlanMetadata(null)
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
      setNotices([])
      setBaseUpdates([])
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
    const requestMembershipId = membershipIdRef.current
    const requestEpoch = sessionRuntime.getRequestEpoch()
    const scope = JSON.stringify([requestEpoch, requestMembershipId, tripId])
    const seq = (finalPlanFetchSeqRef.current.get(scope) || 0) + 1
    finalPlanFetchSeqRef.current.set(scope, seq)
    const base = `/api/trips/${encodeURIComponent(tripId)}/final-plan`
    const [status, validation] = await Promise.all([
      requestJson(base),
      requestJson(`${base}/validate`),
    ])
    // The approval panel uses shared checks only. Keep personal explanations out
    // of its state even when the validation response includes self_view.
    const sharedValidation = validation && {
      plan_id: validation.plan_id,
      itinerary_revision: validation.itinerary_revision,
      validation_status: validation.validation_status,
      probing_mitigated: validation.probing_mitigated === true,
      blocking_issues: Array.isArray(validation.blocking_issues) ? validation.blocking_issues.map(issue => issue.code) : null,
      issues: Array.isArray(validation.issues) ? validation.issues.map(issue => ({
        code: issue.code, severity: issue.severity, day_date: issue.day_date,
        affected_card_ids: issue.affected_card_ids,
      })) : null,
    }
    const next = { ...status, validation: sharedValidation }
    if (!isCurrentFinalPlanRequest({
      requestTripId: tripId,
      activeTripId: activeTripIdRef.current,
      requestMembershipId,
      currentMembershipId: membershipIdRef.current,
      requestEpoch,
      currentEpoch: sessionRuntime.getRequestEpoch(),
      requestSequence: seq,
      currentSequence: finalPlanFetchSeqRef.current.get(scope),
    })) return null
    return next
  }, [requestJson, sessionRuntime])

  const approveFinalPlan = useCallback(async (tripId, planId, itineraryRevision) => {
    return requestJson(`/api/trips/${tripId}/final-plan/approve`, {
      method: 'POST',
      body: JSON.stringify({ plan_id: planId, itinerary_revision: itineraryRevision }),
    })
  }, [requestJson])

  const exportFinalPlan = useCallback(async (tripId, reviewedRevision) => {
    const requestTripId = tripId
    const requestMembershipId = membershipIdRef.current
    const requestPlanId = planIdRef.current
    const requestEpoch = sessionRuntime.getRequestEpoch()
    const result = await requestJson(`/api/trips/${tripId}/final-plan/export`)
    if (
      activeTripIdRef.current !== requestTripId
      || membershipIdRef.current !== requestMembershipId
      || planIdRef.current !== requestPlanId
      || sessionRuntime.getRequestEpoch() !== requestEpoch
      || !reviewedRevision || result.filename !== `itinerary-${reviewedRevision.planId}-r${reviewedRevision.itineraryRevision}.html`
    ) throw new Error('The workspace changed before the itinerary download was prepared. Please review it again.')
    const blob = new Blob([result.html], { type: result.content_type || 'text/html' })
    const url = URL.createObjectURL(blob)
    try {
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = result.filename || 'itinerary.html'
      anchor.click()
    } finally {
      URL.revokeObjectURL(url)
    }
    return result
  }, [requestJson, sessionRuntime])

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


  // -------------------- Preferences and six constraint kinds --------------------
  // There is no "someone else" slot in the route; backend has the same shape.

  const loadMyPreferences = useCallback(async () => {
    const tripId = resolveActiveTripId()
    return requestJson(`/api/trips/${tripId}/preferences/me`)
  }, [requestJson, resolveActiveTripId])

  const loadDestinationKnowledge = useCallback(async (memberCurrency = null) => {
    const tripId = resolveActiveTripId()
    const query = memberCurrency
      ? `?member_currency=${encodeURIComponent(String(memberCurrency).trim().toUpperCase())}`
      : ''
    return requestJson(`/api/trips/${tripId}/destination-knowledge${query}`)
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
        idealBudget: pref.ideal_budget !== null && pref.ideal_budget !== undefined ? String(pref.ideal_budget) : '',
        maxBudget: pref.maximum_budget !== null && pref.maximum_budget !== undefined ? String(pref.maximum_budget) : '',
        currency: pref.currency || current.currency,
        budgetVisibility: pref.budget_visibility === 'everyone' ? 'everyone' : 'planning_only',
        pace: pref.travel_style || '',
        interests: Array.isArray(pref.top_interests) ? [...pref.top_interests] : [],
        interestSelections: Array.isArray(pref.interest_selections) ? [...pref.interest_selections] : [],
        budgetConversion: pref.budget_conversion || null,
        hardConstraintsConfirmation: pref.hard_constraints_confirmation || '',
      }))
      await Promise.all([
        refreshCurrentUser(),
        refreshTrip(),
        refreshPlan(),
        refreshUpdates(),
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
  }, [hasAccountSession, refreshCurrentUser, refreshPlan, refreshTrip, refreshTripSummaries, refreshUpdates, requestJson, resolveActiveTripId])

  // Adding a constraint returns conflicts showing which plan items it hits.
  // Backend reports only and does not auto-edit; the user may prefer relaxing the requirement.
  const addConstraint = useCallback(async payload => {
    const tripId = resolveActiveTripId()
    const result = await requestJson(`/api/trips/${tripId}/constraints`, {
      method: 'POST',
      body: JSON.stringify(payload),
    })
    // The mutation is acknowledged. A failing Workspace read must not turn it
    // into a failed create/edit/delete and invite replay of the same write.
    await refreshPlan().catch(() => null)
    return result
  }, [refreshPlan, requestJson, resolveActiveTripId])

  const updateConstraint = useCallback(async (constraintId, payload) => {
    const result = await requestJson(`/api/constraints/${constraintId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
    // The mutation is acknowledged. A failing Workspace read must not turn it
    // into a failed create/edit/delete and invite replay of the same write.
    await refreshPlan().catch(() => null)
    return result
  }, [refreshPlan, requestJson])

  const deleteConstraint = useCallback(async constraintId => {
    const result = await requestJson(`/api/constraints/${constraintId}`, { method: 'DELETE' })
    // The mutation is acknowledged. A failing Workspace read must not turn it
    // into a failed create/edit/delete and invite replay of the same write.
    await refreshPlan().catch(() => null)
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
    for (const day of days || []) {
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

  const submitCardOperations = useCallback((operations, { idempotencyKey, resources = [] } = {}) => {
    const tripId = activeTripIdRef.current
    const currentPlanId = planIdRef.current
    const currentMembershipId = membershipIdRef.current
    if (!tripId || !currentPlanId || !currentMembershipId) {
      return {
        id: null,
        result: Promise.resolve({
          outcome: 'rejected',
          failure: { kind: 'missing_scope', retrySameKey: false, message: 'Open a current workspace before editing.' },
        }),
      }
    }
    try {
      assertWorkspaceWriteOnline()
    } catch (error) {
      return {
        id: null,
        result: Promise.resolve({
          outcome: 'rejected',
          failure: { ...error.directEdit, retrySameKey: false },
        }),
      }
    }
    const input = {
      operations,
      idempotencyKey,
      baseRevision: workspaceSnapshot?.workspace_revision,
      sessionIdentity: workspaceQueryIdentity({ hasAccountSession, membershipId: currentMembershipId }),
      membershipId: currentMembershipId,
      tripId,
      planId: currentPlanId,
    }
    if (!semanticMutationQueueRef.current) {
      semanticMutationQueueRef.current = new SemanticMutationQueue({
        transport: attempt => cardOperationTransportRef.current(attempt),
        beforeSend: async attempt => {
          const currentScope = {
            sessionIdentity: workspaceQueryIdentity({
              hasAccountSession: technicalSessionFactsRef.current?.accountAuth === true,
              membershipId: membershipIdRef.current,
            }),
            membershipId: membershipIdRef.current,
            tripId: activeTripIdRef.current,
            planId: planIdRef.current,
          }
          if (attempt.sessionIdentity !== currentScope.sessionIdentity
            || attempt.membershipId !== currentScope.membershipId
            || attempt.tripId !== currentScope.tripId
            || attempt.planId !== currentScope.planId) {
            throw Object.assign(new Error('The workspace changed before this edit was sent.'), {
              status: 409,
              body: { detail: { code: 'workspace_identity_changed' } },
            })
          }
          assertWorkspaceWriteOnline()
        },
        getCurrentScope: () => ({
          sessionIdentity: workspaceQueryIdentity({
            hasAccountSession: technicalSessionFactsRef.current?.accountAuth === true,
            membershipId: membershipIdRef.current,
          }),
          membershipId: membershipIdRef.current,
          tripId: activeTripIdRef.current,
          planId: planIdRef.current,
        }),
        onChange: setPendingCardOperations,
        onAcknowledged: async attempt => {
          const currentFacts = technicalSessionFactsRef.current
          const stillCurrent = attempt.sessionIdentity === workspaceQueryIdentity({
            hasAccountSession: currentFacts.accountAuth === true,
            membershipId: currentFacts.membershipId,
          }) && attempt.membershipId === currentFacts.membershipId
            && attempt.tripId === activeTripIdRef.current && attempt.planId === planIdRef.current
          if (stillCurrent) await refreshPlanRef.current?.().catch(() => null)
        },
        onRecoveryExpired: async attempt => {
          const currentFacts = technicalSessionFactsRef.current
          const stillCurrent = attempt.sessionIdentity === workspaceQueryIdentity({
            hasAccountSession: currentFacts?.accountAuth === true,
            membershipId: currentFacts?.membershipId,
          }) && attempt.membershipId === currentFacts?.membershipId
            && attempt.tripId === activeTripIdRef.current && attempt.planId === planIdRef.current
          if (stillCurrent) await refreshPlanRef.current?.().catch(() => null)
        },
      })
    }
    return semanticMutationQueueRef.current.submit(input, { resources })
  }, [hasAccountSession, membershipId, workspaceSnapshot])

  useEffect(() => {
    if (!semanticMutationQueueRef.current) return
    const currentScope = {
      sessionIdentity: workspaceQueryIdentity({ hasAccountSession, membershipId }),
      membershipId,
      tripId: activeTripId,
      planId,
    }
    semanticMutationQueueRef.current.discardScope(currentScope)
    semanticMutationQueueRef.current.publish()
  }, [activeTripId, hasAccountSession, membershipId, planId])

  const retryCardOperation = useCallback(id => {
    if (!semanticMutationQueueRef.current) return Promise.resolve(null)
    return semanticMutationQueueRef.current.retrySameKey(id)
  }, [])

  const dismissCardOperation = useCallback(id => semanticMutationQueueRef.current?.dismiss(id) || false, [])

  useEffect(() => {
    if (!workspaceSnapshot || !semanticMutationQueueRef.current) return
    const currentSessionIdentity = workspaceQueryIdentity({ hasAccountSession, membershipId })
    const revision = Number(workspaceSnapshot.workspace_revision)
    for (const attempt of pendingCardOperations) {
      if (
        attempt.status === 'acknowledged'
        && attempt.sessionIdentity === currentSessionIdentity
        && attempt.membershipId === membershipId
        && attempt.tripId === activeTripId
        && attempt.planId === planId
        && Number.isFinite(attempt.acknowledgedRevision)
        && revision >= attempt.acknowledgedRevision
      ) semanticMutationQueueRef.current.confirm(attempt.id)
    }
  }, [activeTripId, hasAccountSession, membershipId, pendingCardOperations, planId, workspaceSnapshot])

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
    try {
      assertWorkspaceWriteOnline()
    } catch (error) {
      const sameUnknownAttempt = pendingA1WriteRef.current?.status === 'unknown'
        && pendingA1WriteRef.current.idempotencyKey === idempotencyKey
      return {
        outcome: sameUnknownAttempt ? 'unknown' : 'rejected',
        failure: {
          ...error.directEdit,
          retrySameKey: sameUnknownAttempt,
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
        const acknowledgement = await workspaceWriteMutation.mutateAsync({
          path: `/api/plans/${currentPlanId}/direct-edits`,
          options: {
            method: 'POST',
            headers: {
              'Idempotency-Key': idempotencyKey,
              'X-Expected-Plan-Revision': String(revision),
            },
            body: JSON.stringify({ operations }),
          },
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
  }, [noteAcknowledgement, refreshAfterWrite, refreshUpdates, requestJson, workspaceWriteMutation.mutateAsync])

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
    assertWorkspaceWriteOnline()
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
        const acknowledgement = await workspaceWriteMutation.mutateAsync({
          path: `/api/plans/${currentPlanId}/items`,
          options: {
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
          },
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
  }, [noteAcknowledgement, notify, refreshAfterWrite, requestJson, workspaceWriteMutation.mutateAsync])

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

  const generationRun = useGenerationRun(activeTripId, membershipId, requestJson, () => {
    refreshPlan()
    refreshTrip()
    refreshUpdates()
  })
  generationRefreshRef.current = generationRun.refresh
  const generationKeysRef = useRef(new Map())
  const generatePlan = useCallback(async () => {
    const tripId = resolveActiveTripId()
    setLoading(current => ({ ...current, action: true }))
    setError('')
    const scope = generationRun.begin('action')
    if (!scope) {
      setLoading(current => ({ ...current, action: false }))
      return
    }
    try {
      const key = generationKeysRef.current.get(tripId) || createIdempotencyKey()
      generationKeysRef.current.set(tripId, key)
      const result = await requestJson(`/api/trips/${tripId}/plans/generate`, {
        method: 'POST', headers: { 'Idempotency-Key': key },
      })
      generationKeysRef.current.delete(tripId)
      if (result.run_id) {
        return generationRun.receive(scope, result) ? result : null
      }
      if (!generationRun.receive(scope, undefined)) return null
      await Promise.all([refreshPlan(), refreshTrip(), refreshUpdates()])
      if (!generationRun.isCurrent(scope)) return null
      const disclosure = generationDisclosureText(result.disclosure_codes)
      if (disclosure) notify(disclosure)
      return result
    } catch (error) {
      if (generationRun.receive(scope, undefined, error)) throw error
      return null
    } finally {
      setLoading(current => ({ ...current, action: false }))
    }
  }, [notify, refreshPlan, refreshTrip, refreshUpdates, requestJson, resolveActiveTripId, generationRun.begin, generationRun.isCurrent, generationRun.receive])

  const remindMember = useCallback(async targetMembershipId => {
    const tripId = resolveActiveTripId()
    return requestJson(`/api/trips/${tripId}/members/${targetMembershipId}/remind`, { method: 'POST' })
  }, [requestJson, resolveActiveTripId])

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


  const value = useMemo(() => ({
    trip, currentUser, days, workspaceSnapshot, renderedWorkspaceSnapshot, workspacePresence: presenceQuery.data?.entries || [], startWorkspacePresence, endWorkspacePresence, planId, planRevision, planBlockedReason, planNeedsRefresh, planSnapshotPending, pendingA1Write, lastA1WriteResult,
    pendingCardOperations,
    collaborationSeq, approvalStatusSeq, changeRequestEpoch,
    hasAccountSession,
    membershipId,
    activeTripId,
    restoredTripId,
    appliedPatches: {},
    contestedSlots: [],
    notices,
    baseUpdates,
    durableConversationClient,
    logout,
    submitChange,
    submitDirectEdit,
    submitCardOperations,
    retryCardOperation,
    dismissCardOperation,
    retryPendingA1Write,
    refreshPlan,
    refreshPlanRecovery,
    searchReplacementPlaces,
    generatePlan,
    generationRun: generationRun.run,
    cancelGeneration: generationRun.cancel,
    retryGeneration: generationRun.retry,
    remindMember,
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
    exportFinalPlan,
    getInvite,
    joinInvite,
    joinAccountInvite,
    getAccountProfile,
    loading,
    error,
    clearError: () => setError(''),
    trips,
    tripSummaries,
    tripSummariesStatus,
    createTrip,
    inviteCopied,
    setInviteCopied,
    preferences,
    setPreferences,
    loadMyPreferences,
    loadDestinationKnowledge,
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
  }), [createTrip, activeTripId, addPlanItem, adoptTechnicalTripContext, baseUpdates, changeRequestEpoch, collaborationSeq, approvalStatusSeq, createInvite, replaceInvite, loadActiveInvite, reportInviteShare, invalidateInviteCreation, currentUser, days, workspaceSnapshot, renderedWorkspaceSnapshot, presenceQuery.data, startWorkspacePresence, endWorkspacePresence, pendingCardOperations, durableConversationClient, error, getAccountProfile, getInvite, hasAccountSession, inviteCopied, joinAccountInvite, joinInvite, lastA1WriteResult, loading, logout, membershipId, notices, pendingA1Write, planBlockedReason, planNeedsRefresh, planSnapshotPending, planId, planRevision, loadMembers, loadComments, loadChangeLog, addComment, readInviteAdoption, refreshPlan, refreshPlanRecovery, retryPendingA1Write, retryCardOperation, dismissCardOperation, submitCardOperations, setItemBooked, setItemApproval, createChangeRequest, listChangeRequests, markChangeRequestHandled, getOfflineChangeSummary, acknowledgeOfflineChangeSummary, generatePlan, generationRun.run, generationRun.cancel, generationRun.retry, remindMember, loadMyPreferences, loadDestinationKnowledge, preferences, preferencesSubmittedFor, refreshAll, restoredTripId, saveMyPreferences, addConstraint, updateConstraint, deleteConstraint, revokeInvite, loadFinalPlan, approveFinalPlan, exportFinalPlan, searchReplacementPlaces, submitChange, submitDirectEdit, trip, trips, tripSummaries, tripSummariesStatus])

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
