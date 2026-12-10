import { useEffect, useRef, useState } from 'react'
import {
  approvalControlCopy,
  approvalDesiredState,
  beginApprovalAction,
  canBeginApprovalAction,
  completeApprovalAction,
  createApprovalAttempt,
  emptyApprovalControlState,
  itemCanApprove,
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
  const [state, setState] = useState(emptyApprovalControlState)
  const stateRef = useRef(state)
  stateRef.current = state

  useEffect(() => {
    const next = emptyApprovalControlState()
    stateRef.current = next
    setState(next)
  }, [item?.id, app.activeTripId, app.membershipId])

  if (!item?.id || item.itemContentVersion == null) return null

  const identity = {
    tripId: app.activeTripId,
    membershipId: app.membershipId,
    itemId: item.id,
  }

  const run = async attempt => {
    if (!attempt || !canBeginApprovalAction(stateRef.current, { canApprove })) return
    const next = beginApprovalAction(stateRef.current, attempt)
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
    if (state.pending || state.recovery?.kind !== 'refresh') return
    setState(current => ({ ...current, pending: true, message: '' }))
    try {
      await app.refreshPlanRecovery?.()
      const next = { ...emptyApprovalControlState(), seq: stateRef.current.seq }
      stateRef.current = next
      setState(next)
    } catch {
      setState(current => ({
        ...current,
        pending: false,
        message: 'Refresh the itinerary to see the saved approval.',
      }))
    }
  }

  if (copy.state === 'consensus' || !canApprove) {
    return (
      <span className={`canvasApproval is-${copy.state}`} title={copy.hint}>
        <CheckCircle />
        <span>{copy.label}</span>
      </span>
    )
  }

  return (
    <span className={`canvasApprovalWrap is-${copy.state}`}>
      <button
        type="button"
        className={`canvasAction canvasApproval is-${copy.state}`}
        aria-label={copy.name}
        aria-pressed={copy.state === 'approved'}
        title={copy.state === 'approved' ? 'Withdraw approval' : copy.hint}
        disabled={state.pending || app.loading.action}
        onClick={submit}
      >
        <CheckCircle />
        <span>{copy.label}</span>
      </button>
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
