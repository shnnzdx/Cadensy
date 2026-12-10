import { useEffect, useMemo, useRef, useState } from 'react'
import './itinerary-canvas.css'
import { Link } from 'react-router-dom'
import {
  canMarkChangeRequestHandled,
  changeRequestListCopy,
  formatChangeRequestTime,
  shouldApplyChangeRequestList,
} from './a2CollaborationContract.js'
import { serializeWorkspaceRoute } from '../../../../shared/trip-navigation-route/index.js'

const tripHref = (tripId, section) => serializeWorkspaceRoute({ kind: 'trip', tripId, section })
const tripPlanHref = (tripId, focusItemId) => {
  const href = tripHref(tripId, 'plan')
  return focusItemId ? `${href}?focus=${encodeURIComponent(focusItemId)}` : href
}

export default function OrganizerChangeRequests({ app, tripId }) {
  const [status, setStatus] = useState('open')
  const [rows, setRows] = useState([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [busyId, setBusyId] = useState('')
  const requestSeqRef = useRef(0)
  const handleSeqRef = useRef(0)
  const membershipId = app.membershipId
  const role = app.currentUser?.role
  const copy = changeRequestListCopy(role)
  const canHandle = canMarkChangeRequestHandled(role)
  const itemById = useMemo(() => {
    const map = {}
    for (const day of app.days || []) {
      for (const item of day.items || []) map[item.id] = item
    }
    return map
  }, [app.days])

  const appRef = useRef(app)
  appRef.current = app

  useEffect(() => {
    setRows([])
    setError('')
    setBusyId('')
    requestSeqRef.current += 1
  }, [tripId, membershipId])

  useEffect(() => {
    if (!tripId || !membershipId) return undefined
    const seq = ++requestSeqRef.current
    const requestedStatus = status
    let cancelled = false
    setLoading(true)
    setError('')
    appRef.current.listChangeRequests?.({ status: requestedStatus }).then(result => {
      if (cancelled) return
      if (!shouldApplyChangeRequestList({
        request: { tripId, membershipId, status: requestedStatus, seq },
        current: {
          tripId: appRef.current.activeTripId,
          membershipId: appRef.current.membershipId,
          status,
          latestSeq: requestSeqRef.current,
        },
      })) return
      setRows(Array.isArray(result) ? result : [])
      setLoading(false)
    }).catch(err => {
      if (cancelled || requestSeqRef.current !== seq) return
      setRows([])
      setError(err.message || 'Could not load change requests.')
      setLoading(false)
    })
    return () => {
      cancelled = true
    }
  }, [status, tripId, membershipId, app.changeRequestEpoch, app.collaborationSeq])

  if (!tripId || !membershipId) return null

  const markHandled = async request => {
    if (!canHandle || busyId || request.status === 'handled') return
    const handleSeq = ++handleSeqRef.current
    const requestTripId = tripId
    const requestMembershipId = membershipId
    setBusyId(request.id)
    setError('')
    try {
      const updated = await app.markChangeRequestHandled(request.id)
      if (
        handleSeq !== handleSeqRef.current
        || app.activeTripId !== requestTripId
        || app.membershipId !== requestMembershipId
        || updated?.ignored
      ) return
      setRows(current => current
        .map(row => row.id === updated.id ? updated : row)
        .filter(row => status === 'handled' || row.status === status))
    } catch (err) {
      if (handleSeq !== handleSeqRef.current) return
      if (app.activeTripId === requestTripId && app.membershipId === requestMembershipId) {
        setError(err.message || 'Could not mark this request handled.')
      }
    } finally {
      if (handleSeq === handleSeqRef.current) setBusyId('')
    }
  }

  return (
    <section className="changeRequestList" aria-label={copy.title}>
      <div className="changeRequestHead">
        <h2>{copy.title}</h2>
        <div>
          <button type="button" className={status === 'open' ? 'active' : ''} onClick={() => setStatus('open')}>Open</button>
          <button type="button" className={status === 'handled' ? 'active' : ''} onClick={() => setStatus('handled')}>Handled</button>
        </div>
      </div>
      <p className="canvasHint">{copy.hint}</p>
      {error && <p className="formError">{error}</p>}
      {loading && !rows.length && <p className="canvasHint">Loading change requests…</p>}
      {!loading && !error && !rows.length && (
        <p className="canvasHint">{status === 'open' ? 'No open change requests.' : 'No handled change requests.'}</p>
      )}
      {rows.map(request => {
        const item = itemById[request.plan_item_id]
        return (
          <article className="changeRequestRow" key={request.id}>
            <div>
              <strong>{item?.title || 'Activity unavailable'}</strong>
              <p>{request.body}</p>
              <small>
                {request.requested_by || 'Member'}
                {formatChangeRequestTime(request.created_at) ? ` · ${formatChangeRequestTime(request.created_at)}` : ''}
                {` · ${request.status === 'handled' ? 'Handled' : 'Open'}`}
              </small>
            </div>
            <div className="changeRequestActions">
              {item
                ? <Link to={tripPlanHref(tripId, item.id)}>View activity</Link>
                : <span>Activity unavailable</span>}
              {canHandle && request.status !== 'handled' && (
                <button type="button" disabled={busyId === request.id} onClick={() => markHandled(request)}>
                  {busyId === request.id ? 'Saving…' : 'Mark handled'}
                </button>
              )}
            </div>
          </article>
        )
      })}
    </section>
  )
}
