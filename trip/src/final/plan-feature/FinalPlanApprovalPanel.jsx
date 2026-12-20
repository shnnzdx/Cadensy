import { useCallback, useEffect, useRef, useState } from 'react'
import { currentValidation, validationIssueLabel } from './plannerWorkspaceEvidence.js'
import {
  hasUnsettledWorkspaceMutations,
  shouldApplyFinalPlanStatus,
} from './finalPlanPanelContract.js'

const REASON_TEXT = {
  plan_not_active: 'The plan is not active.',
  no_plan_items: 'The itinerary has no items yet.',
  open_decision_round: 'A decision round is still open.',
  pending_change_proposal: 'A change proposal is still pending.',
}

const STATE_TEXT = {
  approved_current: 'approved this itinerary',
  approved_earlier: 'approved an earlier version — needs re-approval',
  not_approved: 'has not approved',
}

function reasonText(reasons) {
  return (reasons || []).map(reason => REASON_TEXT[reason] || reason).join(' ')
}

function formatApprovedOn(value) {
  if (!value) return ''
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleDateString(undefined, { year: 'numeric', month: 'long', day: 'numeric' })
}

export default function FinalPlanApprovalPanel({ tripId, app, canvas, onFocusIssue }) {
  const [statusEntry, setStatusEntry] = useState(null)
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const statusRequestSeqRef = useRef(0)
  const tripIdRef = useRef(tripId)
  const appRef = useRef(app)
  const statusScopeKey = JSON.stringify([
    tripId,
    app?.membershipId || null,
    app?.planId || null,
    app?.collaborationSeq || 0,
    app?.workspaceSnapshot?.workspace_revision ?? null,
    app?.workspaceSnapshot?.itinerary_revision ?? null,
  ])
  const statusScopeKeyRef = useRef(statusScopeKey)
  tripIdRef.current = tripId
  appRef.current = app
  statusScopeKeyRef.current = statusScopeKey

  const reload = useCallback(async () => {
    if (!tripId || !app?.loadFinalPlan) return null
    const requestTripId = tripId
    const requestPlanId = app.planId || null
    const requestScopeKey = statusScopeKey
    const requestSequence = ++statusRequestSeqRef.current
    const next = await app.loadFinalPlan(tripId)
    const currentApp = appRef.current
    if (!shouldApplyFinalPlanStatus({
      requestTripId,
      currentTripId: tripIdRef.current,
      requestPlanId,
      currentPlanId: currentApp?.planId || null,
      requestSequence,
      currentSequence: statusRequestSeqRef.current,
      requestScopeKey,
      currentScopeKey: statusScopeKeyRef.current,
      status: next,
    })) return null
    setStatusEntry({ tripId: requestTripId, scopeKey: requestScopeKey, status: next })
    return next
  }, [app?.loadFinalPlan, app?.planId, statusScopeKey, tripId])

  const statusCandidate = statusEntry?.tripId === tripId && statusEntry?.scopeKey === statusScopeKey
    ? statusEntry.status
    : null
  const statusMatchesPlan = !app?.planId || statusCandidate?.plan_id === app.planId
  const status = statusMatchesPlan ? statusCandidate : null
  const hasPendingWorkspaceChanges = Boolean(canvas?.hasUnsubmittedTimeEdits)
    || hasUnsettledWorkspaceMutations(app?.pendingCardOperations)

  useEffect(() => {
    let cancelled = false
    reload()
      .catch(error => {
        if (!cancelled) setNotice(error.message || 'Could not load final plan approval.')
      })
    return () => {
      cancelled = true
    }
  }, [reload, statusScopeKey])

  useEffect(() => {
    setBusy(false)
    setNotice('')
    setExpanded(false)
  }, [tripId])

  const approve = async () => {
    if (!status) return
    const requestTripId = tripId
    const requestScopeKey = statusScopeKey
    setBusy(true)
    setNotice('')
    try {
      const result = await app.approveFinalPlan(requestTripId, status.plan_id, status.itinerary_revision)
      if (tripIdRef.current !== requestTripId || statusScopeKeyRef.current !== requestScopeKey) return
      const next = await reload()
      if (tripIdRef.current !== requestTripId || statusScopeKeyRef.current !== requestScopeKey) return
      const inviteClosed = result.invite_closed || next?.invite_closed
      setNotice(inviteClosed
        ? 'You approved this itinerary. The invite remains closed.'
        : 'You approved this itinerary.')
    } catch (error) {
      if (tripIdRef.current !== requestTripId || statusScopeKeyRef.current !== requestScopeKey) return
      if (error.message === 'final_plan_stale') {
        await reload().catch(() => {})
        if (tripIdRef.current !== requestTripId || statusScopeKeyRef.current !== requestScopeKey) return
        setNotice('The itinerary changed since you last looked — please review and approve again.')
      } else if (error.message === 'final_plan_not_ready') {
        const reasons = error.body?.reasons || []
        setNotice(error.body?.message || reasonText(reasons) || 'This itinerary is not ready for final approval.')
        await reload().catch(() => {})
      } else if (error.message === 'invite_closed') {
        await reload().catch(() => {})
        setNotice('The invite link is already closed.')
      } else {
        setNotice(error.message || 'Could not approve this itinerary.')
      }
    } finally {
      if (tripIdRef.current === requestTripId) setBusy(false)
    }
  }

  const exportItinerary = async () => {
    const requestTripId = tripId
    const requestScopeKey = statusScopeKey
    setBusy(true)
    setNotice('')
    try {
      await app.exportFinalPlan(requestTripId)
      if (tripIdRef.current !== requestTripId || statusScopeKeyRef.current !== requestScopeKey) return
      setNotice('The validated itinerary download has started.')
    } catch (error) {
      if (tripIdRef.current !== requestTripId || statusScopeKeyRef.current !== requestScopeKey) return
      setNotice(error.message === 'final_approval_pending'
        ? 'All current participants must approve this itinerary version before export.'
        : error.message === 'final_validation_blocked'
          ? 'Resolve the blocking validation issues before export.'
          : error.message || 'Could not export this itinerary.')
      await reload().catch(() => {})
    } finally {
      if (tripIdRef.current === requestTripId) setBusy(false)
    }
  }

  if (!status) {
    return <section className="finalPlanPanel isCompact" aria-label="Final plan approval">
      <div className="finalPlanPanelTop">
        <div className="finalPlanPanelTitle">
          <h2>Final Plan Approval</h2>
          <p>{statusEntry ? 'Workspace or membership changed. Refreshing approval status…' : 'Loading final plan approval…'}</p>
        </div>
      </div>
    </section>
  }

  const participants = status.participants || []
  const totalCount = participants.length
  const approvedCount = participants.filter(row => row.approval_state === 'approved_current').length
  const reapprovalCount = participants.filter(row => row.approval_state === 'approved_earlier').length
  const inviteClosed = status.invite_closed
  const complete = status.approval_complete
  const ready = status.ready
  const validation = currentValidation(status.validation, app?.workspaceSnapshot)
  const disabledReason = reasonText(status.reasons)
  const actionsBlocked = hasPendingWorkspaceChanges
  const progressLabel = complete
    ? `Approved (${totalCount}/${totalCount})`
    : `${approvedCount} of ${totalCount} approved`

  return <section className={`finalPlanPanel ${expanded ? 'isExpanded' : 'isCompact'}`} aria-label="Final plan approval">
    <div className="finalPlanPanelTop">
      <div className="finalPlanPanelTitle">
        <div className="finalPlanPanelTitleRow">
          <h2>Final Plan Approval</h2>
          <span className={`finalPlanProgressBadge ${complete ? 'isClosed' : reapprovalCount > 0 ? 'needsReview' : ''}`}>
            {progressLabel}
          </span>
        </div>
        {complete ? (
          <p>All current participants approved this itinerary version.{inviteClosed ? ` The invite remains closed (since ${formatApprovedOn(status.final_plan_approved_at)}).` : ''}</p>
        ) : (
          <p>
            {validation?.validation_status === 'blocked'
              ? 'Resolve the validation blockers before approving.'
              : ready && validation?.validation_status === 'passed'
              ? (reapprovalCount > 0
                ? `${reapprovalCount} ${reapprovalCount === 1 ? 'member needs' : 'members need'} re-approval after itinerary updates.`
                : 'Every current participant can approve this itinerary.')
              : disabledReason || 'Current validation is unavailable.'}
          </p>
        )}
      </div>
      <div className="finalPlanPanelActions">
        <button
          type="button"
          className="finalPlanDetailsToggle"
          aria-expanded={expanded}
          onClick={() => setExpanded(current => !current)}
        >
          {expanded ? 'Hide approval details' : 'View approval details'}
        </button>
        {!status.self_approved && (
          <button
            type="button"
            className="finalPlanApproveBtn"
            disabled={!ready || validation?.validation_status !== 'passed' || busy || !status.plan_id || actionsBlocked}
            onClick={approve}
          >
            {busy ? 'Approving…' : 'Approve'}
          </button>
        )}
        <button
          type="button"
          className="finalPlanExportBtn"
          disabled={!status.approval_complete || validation?.validation_status !== 'passed' || busy || actionsBlocked}
          onClick={exportItinerary}
        >
          {busy ? 'Preparing…' : 'Download itinerary'}
        </button>
      </div>
    </div>

    {hasPendingWorkspaceChanges && (
      <p className="finalPlanNotice" role="status">
        Approval and export use the saved shared workspace. Save or resolve local time edits and pending card operations before approving or exporting.
      </p>
    )}

    {validation ? (
      <div className="finalPlanValidation" aria-label="Final itinerary validation">
        <strong>{validation.validation_status === 'passed' ? 'Validation passed' : 'Validation blocked'}</strong>
        <ul>{validation.issues.map((issue, index) => (
          <li key={`${issue.code}-${index}`} data-severity={issue.severity}>
            {validationIssueLabel(issue)}
            {issue.day_date && <span> · {issue.day_date}</span>}
            {issue.affected_card_ids?.length > 0 && onFocusIssue && (
              <button type="button" onClick={() => onFocusIssue(issue)}>
                Show affected cards
              </button>
            )}
          </li>
        ))}</ul>
      </div>
    ) : <p className="finalPlanNotice">Current validation is unavailable. Refresh the workspace before approving.</p>}

    {expanded && (
      <ul className="finalPlanRoster" aria-label="Member approval status">
        {participants.map((row, index) => (
          <li key={`${row.role}-${index}`} className={`approvalState--${row.approval_state || 'not_approved'}`}>
            <span className="finalPlanMemberRole">{row.role === 'organizer' ? 'Organizer' : 'Participant'}</span>
            <span className="finalPlanMemberState">{STATE_TEXT[row.approval_state] || row.approval_state}</span>
          </li>
        ))}
      </ul>
    )}

    {notice && <p className="finalPlanNotice" role="status">{notice}</p>}
  </section>
}
