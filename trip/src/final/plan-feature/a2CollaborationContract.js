/**
 * A2 collaboration helpers for Current Plan fields, approval copy,
 * change requests, and offline summary visit records.
 *
 * Server authorization stays on the backend. These functions only normalize
 * and present the values the API already computed.
 */

const CHANGE_REQUEST_MAX = 1000
const PLAN_VISIT_PREFIX = 'cadensy:plan-visit:'

export function normalizeItemCollaboration(raw = {}) {
  const approvalRaw = raw.approval && typeof raw.approval === 'object' ? raw.approval : {}
  const protectionRaw = raw.protection && typeof raw.protection === 'object' ? raw.protection : {}
  const permissionsRaw = raw.permissions && typeof raw.permissions === 'object' ? raw.permissions : null
  const booked = raw.booked === true || raw.settledness === 'booked'
  const settledProtected = raw.settledness === 'booked' || raw.settledness === 'settled'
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
        : settledProtected,
      reason: protectionRaw.reason || (booked ? 'actual_booking' : raw.settledness === 'settled' ? 'settled_item' : null),
    },
    permissions: {
      can_edit: permissionsRaw ? Boolean(permissionsRaw.can_edit) : !settledProtected,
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
  return item?.settledness !== 'booked' && item?.settledness !== 'settled'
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
  return item?.settledness === 'booked' || item?.settledness === 'settled'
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
  if (reason === 'settled_item' || item?.settledness === 'settled') return 'Confirmed'
  if (itemIsProtected(item)) return 'Protected'
  return null
}

export function protectionFeedbackLabel(item) {
  const reason = protectionReasonLabel(item)
  if (item?.pending) return 'Pending decision — the plan stays put if this is blocked'
  if (reason === 'Booked') {
    return 'Booked — this activity is protected. Request a change from your trip organizer.'
  }
  if (reason === 'Confirmed') {
    return 'Confirmed — this activity is protected. Request a change from your trip organizer.'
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

export function planVisitStorageKey(tripId, membershipId) {
  if (!tripId || !membershipId) return null
  return `${PLAN_VISIT_PREFIX}${tripId}:${membershipId}`
}

export function hasKnownPlanVisit(tripId, membershipId, storage = globalThis.localStorage) {
  const key = planVisitStorageKey(tripId, membershipId)
  if (!key || !storage?.getItem) return false
  try {
    return storage.getItem(key) === '1'
  } catch {
    return false
  }
}

export function markPlanVisit(tripId, membershipId, storage = globalThis.localStorage) {
  const key = planVisitStorageKey(tripId, membershipId)
  if (!key || !storage?.setItem) return false
  try {
    storage.setItem(key, '1')
    return true
  } catch {
    return false
  }
}

export function offlineSummaryCopy({ count, knownReturn }) {
  const n = Number(count) || 0
  if (n <= 0) return null
  const noun = n === 1 ? 'change' : 'changes'
  if (knownReturn) return `${n} ${noun} while you were away`
  return `${n} itinerary ${noun} to review`
}

export function shouldAcknowledgeOfflineSummary({ displayed, requestedThrough }) {
  if (!displayed?.through || !requestedThrough) return false
  return displayed.through === requestedThrough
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

export function isInteractiveLegacyNotice(notice) {
  return Boolean(notice?.canObject)
}

export function formatChangeRequestTime(value) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
}
