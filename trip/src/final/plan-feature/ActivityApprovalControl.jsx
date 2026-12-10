import { useRef, useState } from 'react'
import {
  approvalControlCopy,
  itemCanApprove,
  interpretApprovalError,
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
  const [pending, setPending] = useState(false)
  const [message, setMessage] = useState('')
  const inflightRef = useRef(null)

  if (!item?.id || item.itemContentVersion == null) return null

  const desiredApproved = copy.state === 'idle'

  const submit = async () => {
    if (!canApprove || pending || inflightRef.current) return
    const request = {
      itemId: item.id,
      approved: desiredApproved,
      itemContentVersion: item.itemContentVersion,
      tripId: app.activeTripId,
      membershipId: app.membershipId,
    }
    inflightRef.current = request
    setPending(true)
    setMessage('')
    try {
      await app.setItemApproval(request)
      setMessage('')
    } catch (err) {
      const failure = interpretApprovalError(err)
      setMessage(failure.message)
      if (failure.retrySameState) inflightRef.current = request
      else inflightRef.current = null
    } finally {
      setPending(false)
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
        disabled={pending || app.loading.action}
        onClick={submit}
      >
        <CheckCircle />
        <span>{copy.label}</span>
      </button>
      {message && <span className="canvasApprovalNote" role="status">{message}</span>}
    </span>
  )
}
