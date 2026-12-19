import { useEffect, useRef, useState } from 'react'
import {
  approvalControlCopy,
  approvalDesiredState,
  beginApprovalAction,
  beginApprovalRefresh,
  canBeginApprovalAction,
  completeApprovalAction,
  completeApprovalRefresh,
  createApprovalAttempt,
  emptyApprovalControlState,
  itemCanApprove,
  reconcileApprovalControlState,
} from './a2CollaborationContract.js'

const CheckCircle = () => (
  <svg className="canvasIcon" viewBox="0 0 24 24" aria-hidden="true">
    <path d="M12 20.5a8.5 8.5 0 1 1 0-17 8.5 8.5 0 0 1 0 17z" />
    <path d="M8 12.2 10.7 15l5.3-6.2" />
  </svg>
)

export default function ActivityApprovalControl({ item, app }) {
  const copy = approvalControlCopy(item)
  const canApprove = itemCanApprove(item)
  const approvalRatio = [Number(item.approval?.count) || 0, Number(item.approval?.eligible_member_count) || 0].join('/')
  const [state, setState] = useState(emptyApprovalControlState)
  const stateRef = useRef(state)
  stateRef.current = state

  const identity = {
    tripId: app.activeTripId,
    membershipId: app.membershipId,
    planId: app.planId,
    itemId: item?.id,
  }

  useEffect(() => {
    const next = emptyApprovalControlState()
    stateRef.current = next
    setState(next)
  }, [item?.id, app.activeTripId, app.membershipId, app.planId])

  useEffect(() => {
    const next = reconcileApprovalControlState(stateRef.current, {
      item,
      identity: {
        tripId: app.activeTripId,
        membershipId: app.membershipId,
        planId: app.planId,
      },
    })
    if (next === stateRef.current) return
    stateRef.current = next
    setState(next)
  }, [app.activeTripId, app.membershipId, app.planId, item])

  if (!item?.id || item.itemContentVersion == null) return null

  const run = async attempt => {
    if (!attempt || !canBeginApprovalAction(stateRef.current, { canApprove, attempt })) return
    const next = beginApprovalAction(stateRef.current, attempt)
    if (next === stateRef.current) return
    stateRef.current = next
    setState(next)
    const seq = next.seq
    try {
      const result = await app.setItemApproval(attempt)
      const completed = completeApprovalAction(stateRef.current, { seq, identity, result })
      stateRef.current = completed
      setState(completed)
    } catch (error) {
      const completed = completeApprovalAction(stateRef.current, { seq, identity, error })
      stateRef.current = completed
      setState(completed)
      if (completed.refreshPlan) await app.refreshPlan?.().catch(() => null)
    }
  }

  const submit = () => run(createApprovalAttempt({
    itemId: item.id,
    approved: approvalDesiredState(item),
    itemContentVersion: item.itemContentVersion,
    tripId: app.activeTripId,
    membershipId: app.membershipId,
  }))

  const retry = () => {
    const attempt = state.recovery?.kind === 'retry' ? state.recovery.attempt : null
    if (!attempt) return
    return run(attempt)
  }

  const refresh = async () => {
    const started = beginApprovalRefresh(stateRef.current)
    if (started === stateRef.current) return
    stateRef.current = started
    setState(started)
    const seq = started.seq
    const result = await app.refreshPlanRecovery?.().catch(() => ({ ok: false }))
    const completed = completeApprovalRefresh(stateRef.current, { seq, identity, result })
    stateRef.current = completed
    setState(completed)
  }

  const showLocked = (copy.state === 'consensus' || !canApprove) && !state.recovery && !state.pending
  if (showLocked) {
    return (
      <span className={`canvasApproval is-${copy.state}`} title={`${copy.label}. ${copy.hint}`} aria-label={copy.label}>
        <CheckCircle />
        <span aria-hidden="true">{approvalRatio}</span>
      </span>
    )
  }

  const showActionButton = canApprove && state.recovery?.kind !== 'refresh'
  const actionDisabled = state.pending || app.loading.action || Boolean(state.recovery)

  return (
    <span className={`canvasApprovalWrap is-${copy.state}`}>
      {showActionButton ? (
        <button
          type="button"
          className={`canvasAction canvasApproval is-${copy.state}`}
          aria-label={copy.name}
          aria-pressed={copy.state === 'approved'}
          title={`${copy.label}. ${copy.state === 'approved' ? 'Withdraw approval' : copy.hint}`}
          disabled={actionDisabled}
          onClick={submit}
        >
          <CheckCircle />
          <span aria-hidden="true">{approvalRatio}</span>
        </button>
      ) : (
        <span className={`canvasApproval is-${copy.state}`} title={`${copy.label}. ${copy.hint}`} aria-label={copy.label}>
          <CheckCircle />
          <span aria-hidden="true">{approvalRatio}</span>
        </span>
      )}
      {state.recovery?.kind === 'retry' && (
        <button type="button" className="canvasApprovalNoteAction" disabled={state.pending} onClick={retry}>
          Retry same approval
        </button>
      )}
      {state.recovery?.kind === 'refresh' && (
        <button type="button" className="canvasApprovalNoteAction" disabled={state.pending} onClick={refresh}>
          Refresh itinerary
        </button>
      )}
      {state.message && <span className="canvasApprovalNote" role="status">{state.message}</span>}
    </span>
  )
}
