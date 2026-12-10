import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  hasKnownPlanVisit,
  markPlanVisit,
  offlineSummaryCopy,
  shouldAcknowledgeOfflineSummary,
} from './a2CollaborationContract.js'
import { serializeWorkspaceRoute } from '../../../../shared/trip-navigation-route/index.js'

const tripHref = (tripId, section) => serializeWorkspaceRoute({ kind: 'trip', tripId, section })

export default function OfflineChangeSummaryBanner({ tripId, membershipId, app }) {
  const [summary, setSummary] = useState(null)
  const [dismissed, setDismissed] = useState(false)
  const [busy, setBusy] = useState(false)
  const requestRef = useRef(0)
  const presentedRef = useRef(null)
  const appRef = useRef(app)
  appRef.current = app

  useEffect(() => {
    setSummary(null)
    setDismissed(false)
    presentedRef.current = null
  }, [tripId, membershipId])

  useEffect(() => {
    if (!tripId || !membershipId || app.loading.initial || app.planSnapshotPending) return undefined
    if (typeof document !== 'undefined' && document.visibilityState !== 'visible') return undefined
    const seq = ++requestRef.current
    let cancelled = false
    appRef.current.getOfflineChangeSummary?.().then(raw => {
      if (cancelled || requestRef.current !== seq || appRef.current.activeTripId !== tripId) return
      const count = Number(raw?.count) || 0
      const through = raw?.through || null
      const knownReturn = hasKnownPlanVisit(tripId, membershipId)
      setSummary({ count, through, tripId, membershipId, knownReturn })
      if (count > 0 && through) presentedRef.current = { through, tripId, membershipId }
      if (document.visibilityState === 'visible' && !appRef.current.planSnapshotPending) {
        markPlanVisit(tripId, membershipId)
      }
    }).catch(() => {
      if (!cancelled && requestRef.current === seq) setSummary(null)
    })
    return () => {
      cancelled = true
    }
  }, [app.loading.initial, app.planSnapshotPending, membershipId, tripId])

  if (!summary || dismissed || summary.count <= 0) return null
  const copy = offlineSummaryCopy({ count: summary.count, knownReturn: summary.knownReturn })
  if (!copy) return null

  const acknowledge = async () => {
    const presented = presentedRef.current
    if (!shouldAcknowledgeOfflineSummary({ displayed: presented, requestedThrough: presented?.through })) return
    if (presented.tripId !== tripId || presented.membershipId !== membershipId) return
    setBusy(true)
    try {
      await app.acknowledgeOfflineChangeSummary({ through: presented.through })
      setDismissed(true)
    } catch {
      setBusy(false)
    }
  }

  return (
    <div className="planNotice offlineSummaryNotice" role="status">
      <span>↻</span>
      <div>
        <strong>{copy}</strong>
        <p>Review the current itinerary. Ordinary edits may not have a separate update notice.</p>
      </div>
      <Link className="offlineSummaryAction" to={tripHref(tripId, 'updates')}>Review</Link>
      <button type="button" className="offlineSummaryAction" disabled={busy || !summary.through} onClick={acknowledge}>
        {busy ? 'Saving…' : 'Dismiss'}
      </button>
    </div>
  )
}
