/**
 * A2 collaboration helpers for Current Plan fields, approval copy,
 * change requests, and offline summary last-seen coordination.
 *
 * Server authorization stays on the backend. These functions only normalize
 * and present the values the API already computed.
 */

const CHANGE_REQUEST_MAX = 1000

export function normalizeItemCollaboration(raw = {}) {
  const approvalRaw = raw.approval && typeof raw.approval === 'object' ? raw.approval : {}
  const protectionRaw = raw.protection && typeof raw.protection === 'object' ? raw.protection : {}
  const permissionsRaw = raw.permissions && typeof raw.permissions === 'object' ? raw.permissions : null
  const booked = raw.booked === true || raw.settledness === 'booked'
  const removed = raw.settledness === 'removed'
  return {
    itemContentVersion: Number.isFinite(Number(raw.item_content_version))
      ? Number(raw.item_content_version)
      : null,
    approval: {
      count: Number(approvalRaw.count) || 0,
      eligible_member_count: Number(approvalRaw.eligible_member_count) || 0,
      threshold: Number(approvalRaw.threshold) || 0,
      approved_by_me: Boolean(approvalRaw.approved_by_me),
    },
    protection: {
      protected: typeof protectionRaw.protected === 'boolean'
        ? protectionRaw.protected
        : booked,
      reason: protectionRaw.reason || (booked ? 'actual_booking' : null),
    },
    permissions: {
      can_edit: permissionsRaw ? Boolean(permissionsRaw.can_edit) : !booked && !removed,
      can_approve: permissionsRaw ? Boolean(permissionsRaw.can_approve) : false,
      can_request_change: permissionsRaw ? Boolean(permissionsRaw.can_request_change) : false,
      can_manage_booking: permissionsRaw ? Boolean(permissionsRaw.can_manage_booking) : false,
    },
    booked,
  }
}

export function itemCanEdit(item) {
  if (item?.permissions && typeof item.permissions.can_edit === 'boolean') {
    return item.permissions.can_edit
  }
  return item?.settledness !== 'booked' && item?.settledness !== 'removed'
}

export function itemCanApprove(item) {
  return Boolean(item?.permissions?.can_approve)
}

export function itemCanRequestChange(item) {
  return Boolean(item?.permissions?.can_request_change)
}

export function itemCanManageBooking(item) {
  return Boolean(item?.permissions?.can_manage_booking)
}

export function itemIsProtected(item) {
  if (item?.protection && typeof item.protection.protected === 'boolean') {
    return item.protection.protected
  }
  return item?.settledness === 'booked'
}

export function itemBlocksDirectEdit(item) {
  if (!item) return false
  if (item.pending) return true
  return !itemCanEdit(item)
}

export function protectionReasonLabel(item) {
  const reason = item?.protection?.reason
  if (reason === 'majority_consensus') return 'Group approved'
  if (reason === 'actual_booking' || item?.booked || item?.settledness === 'booked') return 'Booked'
  if (itemIsProtected(item)) return 'Protected'
  return null
}

export function protectionFeedbackLabel(item) {
  const reason = protectionReasonLabel(item)
  if (item?.pending) return 'Pending decision — the plan stays put if this is blocked'
  if (reason === 'Booked') {
    return 'Booked — this activity is protected. Request a change from your trip organizer.'
  }
  if (reason === 'Group approved') {
    return 'Group approved — this activity is protected. Request a change from your trip organizer.'
  }
  return 'This activity is protected. Request a change from your trip organizer.'
}

export function approvalControlCopy(item) {
  const approval = item?.approval || {}
  const count = Number(approval.count) || 0
  const eligible = Number(approval.eligible_member_count) || 0
  const ratio = `${count}/${eligible}`
  const consensus = item?.protection?.reason === 'majority_consensus' && itemIsProtected(item)
  if (consensus) {
    return {
      state: 'consensus',
      label: `Group approved · ${ratio}`,
      name: `Group approved ${item?.title || 'activity'} ${ratio}`,
      hint: 'The group approved this activity as scheduled.',
    }
  }
  if (approval.approved_by_me) {
    return {
      state: 'approved',
      label: `Approved · ${ratio}`,
      name: `Approved ${item?.title || 'activity'} ${ratio}. Withdraw approval`,
      hint: 'Approve this activity as scheduled.',
    }
  }
  return {
    state: 'idle',
    label: `Approve · ${ratio}`,
    name: `Approve ${item?.title || 'activity'} as scheduled ${ratio}`,
    hint: 'Approve this activity as scheduled.',
  }
}

export function changeRequestBody(text) {
  const trimmed = String(text || '').trim()
  if (!trimmed || trimmed.length > CHANGE_REQUEST_MAX) return null
  return trimmed
}

export function workspaceIdentityMatches(left = {}, right = {}) {
  if (!left.tripId || !right.tripId) return false
  if (left.tripId !== right.tripId) return false
  if (left.membershipId && right.membershipId && left.membershipId !== right.membershipId) return false
  if (left.planId && right.planId && left.planId !== right.planId) return false
  return true
}

export function createApprovalAttempt({ itemId, approved, itemContentVersion, tripId, membershipId }) {
  if (itemContentVersion == null || !itemId || !tripId || !membershipId || typeof approved !== 'boolean') {
    return null
  }
  const version = Number(itemContentVersion)
  if (!Number.isFinite(version)) return null
  return { itemId, approved, itemContentVersion: version, tripId, membershipId }
}

export function approvalDesiredState(item) {
  return approvalControlCopy(item).state === 'idle'
}

export function sameApprovalAttempt(left, right) {
  return Boolean(
    left
    && right
    && left.itemId === right.itemId
    && left.approved === right.approved
    && Number(left.itemContentVersion) === Number(right.itemContentVersion)
    && left.tripId === right.tripId
    && left.membershipId === right.membershipId,
  )
}

export function emptyApprovalControlState() {
  return {
    pending: false,
    inflight: null,
    recovery: null,
    message: '',
    seq: 0,
    refreshPlan: false,
  }
}

export function canBeginApprovalAction(state, { canApprove, attempt } = {}) {
  if (!state || state.pending) return false
  if (state.recovery?.kind === 'refresh') return false
  if (state.recovery?.kind === 'retry') {
    return Boolean(attempt && sameApprovalAttempt(state.recovery.attempt, attempt))
  }
  return Boolean(canApprove)
}

export function beginApprovalAction(state, attempt) {
  if (!attempt || state?.pending) return state
  if (state?.recovery?.kind === 'refresh') return state
  if (state?.recovery?.kind === 'retry' && !sameApprovalAttempt(state.recovery.attempt, attempt)) {
    return state
  }
  return {
    ...state,
    pending: true,
    inflight: attempt,
    recovery: null,
    message: '',
    refreshPlan: false,
    seq: (state?.seq || 0) + 1,
  }
}

export function completeApprovalAction(state, { seq, identity, result, error } = {}) {
  if (!state || seq !== state.seq) return state
  if (result?.ignored || (state.inflight && identity && !workspaceIdentityMatches(state.inflight, identity))) {
    return { ...state, pending: false }
  }
  if (error) {
    const failure = error.approval || interpretApprovalError(error)
    if (failure.kind === 'refresh_failed') {
      return {
        ...state,
        pending: false,
        inflight: null,
        recovery: { kind: 'refresh', attempt: state.inflight },
        message: failure.message,
        refreshPlan: false,
      }
    }
    if (failure.retrySameState) {
      return {
        ...state,
        pending: false,
        inflight: state.inflight,
        recovery: { kind: 'retry', attempt: state.inflight },
        message: failure.message,
        refreshPlan: false,
      }
    }
    return {
      ...state,
      pending: false,
      inflight: null,
      recovery: null,
      message: failure.message,
      refreshPlan: failure.kind === 'stale' || failure.kind === 'locked',
    }
  }
  return {
    ...state,
    pending: false,
    inflight: null,
    recovery: null,
    message: '',
    refreshPlan: false,
  }
}

export function beginApprovalRefresh(state) {
  if (!state || state.pending || state.recovery?.kind !== 'refresh') return state
  return {
    ...state,
    pending: true,
    message: '',
    seq: (state.seq || 0) + 1,
  }
}

export function completeApprovalRefresh(state, { seq, identity, result } = {}) {
  if (!state || seq !== state.seq) return state
  if (state.recovery?.attempt && identity && !workspaceIdentityMatches(state.recovery.attempt, identity)) {
    return { ...state, pending: false }
  }
  if (result?.ok) {
    return {
      ...state,
      pending: false,
      inflight: null,
      recovery: null,
      message: '',
      refreshPlan: false,
    }
  }
  return {
    ...state,
    pending: false,
    recovery: state.recovery?.kind === 'refresh' ? state.recovery : { kind: 'refresh', attempt: state.recovery?.attempt || null },
    message: 'Refresh the itinerary to see the saved approval.',
    refreshPlan: false,
  }
}

export function reconcileApprovalControlState(state, { item, identity } = {}) {
  if (!state) return state
  const attempt = state.inflight || state.recovery?.attempt
  if (attempt && identity && !workspaceIdentityMatches(attempt, identity)) {
    return emptyApprovalControlState()
  }
  if (state.pending || !state.recovery || !item || !attempt) return state
  const liveVersion = Number(item.itemContentVersion)
  const frozenVersion = Number(attempt.itemContentVersion)
  const approvalVisible = Boolean(item.approval?.approved_by_me) === Boolean(attempt.approved)
  if (state.recovery.kind === 'retry') {
    if (Number.isFinite(liveVersion) && liveVersion === frozenVersion && approvalVisible) {
      return { ...state, recovery: null, inflight: null, message: '' }
    }
    return state
  }
  if (state.recovery.kind === 'refresh') {
    const protectedNow = itemIsProtected(item)
    if (
      Number.isFinite(liveVersion)
      && Number.isFinite(frozenVersion)
      && liveVersion >= frozenVersion
      && (approvalVisible || (attempt.approved && protectedNow))
    ) {
      return { ...state, recovery: null, inflight: null, message: '' }
    }
    return state
  }
  return state
}

export function normalizeOfflineSummary(raw = {}) {
  if (!raw || raw.ignored) return null
  return {
    initialized: raw.initialized === true,
    count: Number(raw.count) || 0,
    through: Object.prototype.hasOwnProperty.call(raw, 'through') ? raw.through : null,
  }
}

export function offlineSummaryCopy({ count } = {}) {
  const n = Number(count) || 0
  if (n <= 0) return null
  const noun = n === 1 ? 'change' : 'changes'
  return `${n} ${noun} while you were away`
}

export function shouldAcknowledgeOfflineSummary({ displayedThrough, requestedThrough } = {}) {
  if (displayedThrough === undefined) return false
  return Object.is(displayedThrough, requestedThrough)
}

export function ackKeyForThrough(tripId, membershipId, through) {
  if (!tripId || !membershipId) return null
  return `${tripId}:${membershipId}:${through === null ? 'null' : String(through)}`
}

export function decideOfflineSummaryAction({
  summary,
  planPresented,
  planPending,
  workspaceVisible,
  identityMatches,
  displayedUnread,
  isFirstVisibleRead,
  ackInFlight,
} = {}) {
  if (!workspaceVisible || !identityMatches || ackInFlight) return { kind: 'idle' }
  if (!summary) return { kind: 'idle' }
  if (planPending || !planPresented) return { kind: 'wait_for_plan' }
  if (displayedUnread) return { kind: 'keep_banner', through: displayedUnread.through, count: displayedUnread.count }
  if (!summary.initialized) return { kind: 'silent_ack', through: summary.through }
  if (summary.count > 0) {
    if (isFirstVisibleRead) {
      return { kind: 'show_banner', through: summary.through, count: summary.count }
    }
    return { kind: 'silent_ack', through: summary.through }
  }
  return { kind: 'idle' }
}

export function shouldCompleteFirstVisibleRead({ planPresented, decision } = {}) {
  if (!planPresented) return false
  return Boolean(decision) && decision.kind !== 'wait_for_plan'
}

export function shouldClearDisplayedOfflineSummary({
  displayed,
  acknowledgedThrough,
  requestIdentity,
  currentIdentity,
} = {}) {
  if (!displayed || !currentIdentity || !requestIdentity) return false
  if (requestIdentity.tripId !== currentIdentity.tripId) return false
  if (requestIdentity.membershipId !== currentIdentity.membershipId) return false
  return Object.is(displayed.through, acknowledgedThrough)
}

export function shouldApplyChangeRequestList({ request, current } = {}) {
  if (!request || !current) return false
  if (!workspaceIdentityMatches(request, current)) return false
  if (request.status !== current.status) return false
  if (request.seq !== current.latestSeq) return false
  return true
}

export function canMarkChangeRequestHandled(role) {
  return role === 'organizer'
}

export function changeRequestListCopy(role) {
  if (role === 'organizer') {
    return {
      title: 'Change requests',
      hint: 'Mark handled after you have reviewed the request. That does not approve or change the itinerary.',
    }
  }
  return {
    title: 'My change requests',
    hint: 'Handled means the organizer reviewed your note. It does not mean the itinerary changed.',
  }
}

export function bindAssistantApplyContext({
  itemId,
  itemTitle,
  patch,
  itemContentVersion,
  capturedPlanRevision,
  tripId,
  planId,
  membershipId,
} = {}) {
  if (!itemId || !tripId || !planId || !membershipId) {
    return { ok: false, reason: 'unbound' }
  }
  if (capturedPlanRevision == null || itemContentVersion == null) {
    return { ok: false, reason: 'unbound' }
  }
  const revision = Number(capturedPlanRevision)
  const version = Number(itemContentVersion)
  if (!Number.isFinite(revision) || !Number.isFinite(version)) {
    return { ok: false, reason: 'unbound' }
  }
  if (!patch || typeof patch !== 'object') {
    return { ok: false, reason: 'unbound' }
  }
  return {
    ok: true,
    itemId,
    itemTitle: itemTitle || null,
    patch,
    itemContentVersion: version,
    capturedPlanRevision: revision,
    tripId,
    planId,
    membershipId,
  }
}

export function classifyAssistantApplyResult({
  outcome,
  refresh,
  ignored,
  failure,
} = {}) {
  if (ignored === true || outcome === 'ignored' || outcome === 'discarded') {
    return {
      kind: 'discarded',
      message: 'This suggestion was not applied on the current itinerary.',
    }
  }
  if (outcome === 'unknown') {
    return {
      kind: 'unknown',
      message: failure?.message || 'The plan did not confirm this edit. Retry sends the same request.',
    }
  }
  if (outcome === 'rejected') {
    return {
      kind: 'rejected',
      message: failure?.message || 'The suggestion was not applied.',
    }
  }
  if (outcome === 'committed' || outcome === 'replayed') {
    if (refresh === 'failed' || refresh === 'pending') {
      return {
        kind: 'refresh',
        message: 'The suggestion was saved. Refresh the itinerary to see it.',
      }
    }
    if (refresh === 'applied') return { kind: 'applied' }
    return {
      kind: 'discarded',
      message: 'This suggestion was not applied on the current itinerary.',
    }
  }
  return { kind: 'idle' }
}

export function assistantApplyFollowup({ pending, attempt, workspace, terminal } = {}) {
  if (!attempt?.idempotencyKey) return { kind: 'idle' }
  const identity = workspace || attempt
  const pendingMatch = Boolean(
    pending
    && pending.idempotencyKey === attempt.idempotencyKey
    && workspaceIdentityMatches(pending, identity),
  )
  if (pendingMatch && pending.status === 'unknown') {
    return classifyAssistantApplyResult({ outcome: 'unknown' })
  }
  if (pendingMatch && pending.status === 'refresh_pending') {
    return classifyAssistantApplyResult({ outcome: 'committed', refresh: 'pending' })
  }

  const terminalMatch = Boolean(
    terminal
    && terminal.idempotencyKey === attempt.idempotencyKey
    && workspaceIdentityMatches(terminal, identity),
  )
  if (terminalMatch) {
    return classifyAssistantApplyResult(terminal)
  }
  if (!workspaceIdentityMatches(attempt, identity)) {
    return classifyAssistantApplyResult({ outcome: 'discarded' })
  }
  return { kind: 'idle' }
}

export function applyAssistantFollowupPatch(details, followup) {
  if (!details?.applyAttempt || !followup || followup.kind === 'idle') {
    return details
  }
  if (followup.kind === 'unknown') {
    if (!details.applied && !details.applying && details.applyAttempt?.status === 'unknown') {
      return details
    }
    return {
      ...details,
      applying: false,
      applied: false,
      applyError: details.applyError || followup.message || 'The plan did not confirm this edit. Retry sends the same request.',
      applyAttempt: { ...details.applyAttempt, status: 'unknown' },
    }
  }
  if (followup.kind === 'applied') {
    if (details.applied && !details.applying) return details
    return {
      ...details,
      applying: false,
      applied: true,
      applyError: '',
      applyAttempt: { ...details.applyAttempt, status: 'done', done: true },
    }
  }
  if (followup.kind === 'refresh') {
    const message = 'The suggestion was saved. Refresh the itinerary to see it.'
    if (!details.applied && details.applyError === message && !details.applying) return details
    return {
      ...details,
      applying: false,
      applied: false,
      applyError: message,
      applyAttempt: { ...details.applyAttempt, status: 'refresh_pending' },
    }
  }
  if (followup.kind === 'rejected') {
    if (details.applied) return details
    const message = followup.message || 'The suggestion was not applied.'
    if (details.applyError === message && !details.applying) return details
    return {
      ...details,
      applying: false,
      applied: false,
      applyError: message,
      applyAttempt: { ...details.applyAttempt, status: 'rejected', done: true },
    }
  }
  if (followup.kind === 'discarded') {
    if (details.applied) return details
    const message = followup.message || 'This suggestion was not applied on the current itinerary.'
    if (details.applyError === message && !details.applying) return details
    return {
      ...details,
      applying: false,
      applied: false,
      applyError: message,
      applyAttempt: { ...details.applyAttempt, status: 'discarded', done: true },
    }
  }
  return details
}

export function liveEditPermissionRecheck({ operations, liveItemsById, frozenItemsById }) {
  const ids = [...new Set((operations || []).map(operation => operation.item_id).filter(Boolean))]
  for (const id of ids) {
    const live = liveItemsById?.[id]
    const frozen = frozenItemsById?.[id]
    if (!live) {
      return {
        kind: 'stale',
        reason: 'item_missing',
        label: 'This activity is no longer on the plan. Review, then try again.',
      }
    }
    if (itemBlocksDirectEdit(live)) {
      return {
        kind: 'blocked',
        reason: live.pending ? 'pending_decision' : 'permission_changed',
        label: protectionFeedbackLabel(live),
      }
    }
    const frozenVersion = Number(frozen?.itemContentVersion)
    const liveVersion = Number(live.itemContentVersion)
    if (Number.isFinite(frozenVersion) && Number.isFinite(liveVersion) && frozenVersion !== liveVersion) {
      return {
        kind: 'stale',
        reason: 'content_changed',
        label: 'This activity changed while you were dragging. Review the latest itinerary, then reapply if you still want this.',
      }
    }
  }
  return { kind: 'ok' }
}

export function directEditOperationsFromChangePatch(itemId, patch) {
  if (!itemId || !patch || typeof patch !== 'object') return null
  if (patch.remove) return [{ action: 'delete', item_id: itemId }]
  const next = {}
  for (const key of ['title', 'local_title', 'place', 'start_hour', 'day_date', 'duration_min', 'lat', 'lng', 'photo_url', 'tags', 'price_per_person']) {
    if (patch[key] !== undefined) next[key] = patch[key]
  }
  if (!Object.keys(next).length) return null
  return [{ action: 'update', item_id: itemId, patch: next }]
}

export function interpretApprovalError(error) {
  const detail = error?.body?.detail
  const code = detail && typeof detail === 'object' ? detail.code || null : null
  const serverMessage = detail && typeof detail === 'object'
    ? (typeof detail.message === 'string' ? detail.message : '')
    : (typeof detail === 'string' ? detail : '')
  if (!error || !error.status) {
    return {
      kind: 'unknown',
      code: 'network',
      message: 'Approval may not have reached the plan. Retry sends the same request.',
      retrySameState: true,
    }
  }
  if (error.status === 409 && code === 'stale_item_content_version') {
    return {
      kind: 'stale',
      code,
      message: 'This activity changed. Review it before approving again.',
      retrySameState: false,
      currentItemContentVersion: detail.current_item_content_version ?? null,
    }
  }
  if (error.status === 409 && code === 'approval_locked') {
    return {
      kind: 'locked',
      code,
      message: serverMessage || 'This activity is group approved, so approval cannot change until it is edited.',
      retrySameState: false,
    }
  }
  if (error.status === 404) {
    return {
      kind: 'missing',
      code: 'not_found',
      message: 'This activity is no longer on the plan.',
      retrySameState: false,
    }
  }
  if (error.status === 403) {
    return {
      kind: 'forbidden',
      code: 'forbidden',
      message: serverMessage || 'You cannot change approval on this activity.',
      retrySameState: false,
    }
  }
  return {
    kind: 'rejected',
    code: code || 'error',
    message: serverMessage || 'Approval was not saved.',
    retrySameState: false,
  }
}

export function interpretChangeRequestError(error) {
  const detail = error?.body?.detail
  const code = detail && typeof detail === 'object' ? detail.code || null : null
  const serverMessage = detail && typeof detail === 'object'
    ? (typeof detail.message === 'string' ? detail.message : '')
    : (typeof detail === 'string' ? detail : '')
  if (!error || !error.status) {
    return {
      kind: 'unknown',
      message: 'The request may not have been sent. Check with the organizer before sending it again.',
    }
  }
  if (error.status === 409 && code === 'item_not_protected') {
    return { kind: 'not_protected', message: 'This activity is editable, so a change request is not needed.' }
  }
  return { kind: 'rejected', message: serverMessage || 'The change request was not sent.' }
}

export function formatChangeRequestTime(value) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
}

const SCHEDULE_CONFLICT_PATTERN = /already\s+(has another plan|scheduled at this time)|overlap/i

/**
 * Map a resolved Conversation suggestion verdict plus authoritative server item
 * permissions/protection into truthful V2 card semantics.
 *
 * Historical verdict.path values are never used as authorization decisions.
 * Server-computed item.protection and item.permissions own edit/request rules.
 */
export function classifyConversationSuggestionPresentation({
  verdict,
  item,
  hasAlternatives = false,
  isRemoval = false,
} = {}) {
  const reviseActionKind = hasAlternatives ? 'review_alternatives' : 'revise'
  const reviseLabel = hasAlternatives ? 'Review alternatives' : 'Revise suggestion'

  // 0. Missing or stale target item must NEVER produce Ready to apply.
  if (!item) {
    return {
      kind: 'missing_target',
      status: 'Activity no longer in plan',
      summary: 'This activity is no longer in the current itinerary. Refresh or ask Cadensy for a new suggestion.',
      actionKind: reviseActionKind,
      actionLabel: reviseLabel,
    }
  }

  const protectedItem = itemIsProtected(item)
  const canEdit = itemCanEdit(item)
  const canRequestChange = itemCanRequestChange(item)
  const reasonCode = typeof verdict?.reason_code === 'string' ? verdict.reason_code : null
  const checks = Array.isArray(verdict?.checks) ? verdict.checks : []
  const findings = Array.isArray(verdict?.findings) ? verdict.findings : []
  const hasHardConstraint = reasonCode === 'required_constraint'
    || checks.some(check => check?.id === 'required' && check?.hit)
    || findings.length > 0
  const verdictText = `${verdict?.headline || ''} ${verdict?.detail || ''}`.trim()
  const isScheduleConflict = reasonCode === 'schedule_conflict'
    || (!reasonCode && verdict?.path === 'round' && SCHEDULE_CONFLICT_PATTERN.test(verdictText))

  // 1. Protected item — ordinary member (authoritative server permissions)
  if (protectedItem && !canEdit) {
    return {
      kind: 'protected_member',
      status: 'Protected activity',
      summary: protectionFeedbackLabel(item),
      actionKind: canRequestChange ? 'request_change' : 'none',
      actionLabel: canRequestChange ? 'Request change' : null,
    }
  }

  // 2. Hard constraint violation (truthful blocked/review state; never masked by schedule conflict)
  if (hasHardConstraint) {
    return {
      kind: 'constraint_blocked',
      status: 'Blocked by trip constraint',
      summary: findings[0]?.text || verdict?.detail || 'This suggestion conflicts with a required trip constraint.',
      actionKind: reviseActionKind,
      actionLabel: reviseLabel,
    }
  }

  // 3. Schedule conflict (never immediately applicable)
  if (isScheduleConflict) {
    return {
      kind: 'schedule_conflict',
      status: 'Schedule conflict',
      summary: verdict?.detail || 'The proposed time conflicts with another activity on this day.',
      actionKind: reviseActionKind,
      actionLabel: reviseLabel,
    }
  }

  // Verify verdict is recognized as directly applicable before allowing apply (even for organizers).
  const isRecognizedApplicable = reasonCode === 'direct_edit'
    || reasonCode === 'booked_item'
    || (!reasonCode && (verdict?.path === 'notice' || (verdict?.path === 'confirm' && item?.protection?.reason === 'actual_booking')))

  if (!verdict || !isRecognizedApplicable) {
    return {
      kind: 'needs_review',
      status: 'Needs review',
      summary: verdict?.detail || 'Review this suggestion against the current itinerary before changing the plan.',
      actionKind: reviseActionKind,
      actionLabel: reviseLabel,
    }
  }

  // 4. Protected item — organizer (preserve Organizer Protected Edit workflow)
  if (protectedItem && canEdit) {
    if (item?.protection?.reason === 'actual_booking' && isRemoval) {
      return {
        kind: 'protected_booked_remove',
        status: 'Protected activity',
        summary: 'Booked activities cannot be removed directly. Unbook it first to remove it.',
        actionKind: 'none',
        actionLabel: null,
      }
    }
    return {
      kind: 'protected_organizer',
      status: 'Protected activity · Organizer edit',
      summary: item?.protection?.reason === 'actual_booking'
        ? 'This changes the itinerary, not the external reservation.'
        : 'Editing this activity will reset its current approvals.',
      actionKind: 'apply',
      actionLabel: 'Apply change',
    }
  }

  // 5. Editable, valid item
  if (canEdit) {
    return {
      kind: 'ready',
      status: 'Ready to apply',
      summary: 'No conflicts found. This change is ready to apply.',
      actionKind: 'apply',
      actionLabel: 'Apply change',
    }
  }

  // 6. Fallback for any non-editable unprotected state
  return {
    kind: 'needs_review',
    status: 'Needs review',
    summary: verdict?.detail || 'Review this suggestion against the current itinerary before changing the plan.',
    actionKind: reviseActionKind,
    actionLabel: reviseLabel,
  }
}
