import { useEffect, useMemo, useRef, useState } from 'react'
import './itinerary-canvas.css'
import { Link } from 'react-router-dom'
import { formatChangeRequestTime } from './a2CollaborationContract.js'
import { serializeWorkspaceRoute } from '../../../../shared/trip-navigation-route/index.js'

const tripHref = (tripId, section) => serializeWorkspaceRoute({ kind: 'trip', tripId, section })
const tripPlanHref = (tripId, focusItemId) => {
  const href = tripHref(tripId, 'plan')
  return focusItemId ? `${href}?focus=${encodeURIComponent(focusItemId)}` : href
}

export default function OrganizerChangeRequests({ app, tripId }) {
  const [status, setStatus] = useState('open')
  const [rows, setRows] = useState([])
  const [error, setError] = useState('')
  const [busyId, setBusyId] = useState('')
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
    if (appRef.current.currentUser?.role !== 'organizer' || !tripId) return undefined
    let cancelled = false
    appRef.current.listChangeRequests?.({ status }).then(result => {
      if (!cancelled && appRef.current.activeTripId === tripId) setRows(result || [])
    }).catch(err => {
      if (!cancelled) setError(err.message || 'Could not load change requests.')
    })
    return () => {
      cancelled = true
    }
  }, [status, tripId, app.currentUser?.role])

  if (app.currentUser?.role !== 'organizer') return null

  const markHandled = async request => {
    if (busyId) return
    setBusyId(request.id)
    setError('')
    try {
      const updated = await app.markChangeRequestHandled(request.id)
      setRows(current => current.map(row => row.id === updated.id ? updated : row).filter(row => status === 'handled' || row.status === status))
    } catch (err) {
      setError(err.message || 'Could not mark this request handled.')
    } finally {
      setBusyId('')
    }
  }

  return (
    <section className="changeRequestList" aria-label="Change requests">
      <div className="changeRequestHead">
        <h2>Change requests</h2>
        <div>
          <button type="button" className={status === 'open' ? 'active' : ''} onClick={() => setStatus('open')}>Open</button>
          <button type="button" className={status === 'handled' ? 'active' : ''} onClick={() => setStatus('handled')}>Handled</button>
        </div>
      </div>
      <p className="canvasHint">Mark handled after you have reviewed the request. That does not approve or change the itinerary.</p>
      {error && <p className="formError">{error}</p>}
      {!rows.length && <p className="canvasHint">{status === 'open' ? 'No open change requests.' : 'No handled change requests.'}</p>}
      {rows.map(request => {
        const item = itemById[request.plan_item_id]
        return (
          <article className="changeRequestRow" key={request.id}>
            <div>
              <strong>{item?.title || 'Activity unavailable'}</strong>
              <p>{request.body}</p>
              <small>{request.requested_by} · {formatChangeRequestTime(request.created_at)} · {request.status === 'handled' ? 'Handled' : 'Open'}</small>
            </div>
            <div className="changeRequestActions">
              {item
                ? <Link to={tripPlanHref(tripId, item.id)}>View activity</Link>
                : <span>Activity unavailable</span>}
              {request.status !== 'handled' && (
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
