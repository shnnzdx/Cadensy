import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  ackKeyForThrough,
  decideOfflineSummaryAction,
  normalizeOfflineSummary,
  offlineSummaryCopy,
  shouldAcknowledgeOfflineSummary,
  shouldClearDisplayedOfflineSummary,
  shouldCompleteFirstVisibleRead,
} from './a2CollaborationContract.js'
import { serializeWorkspaceRoute } from '../../../../shared/trip-navigation-route/index.js'

const tripHref = (tripId, section) => serializeWorkspaceRoute({ kind: 'trip', tripId, section })

export default function OfflineChangeSummaryBanner({ tripId, membershipId, app }) {
  const [displayed, setDisplayed] = useState(null)
  const [busy, setBusy] = useState(false)
  const requestRef = useRef(0)
  const displayedRef = useRef(null)
  const firstVisibleRef = useRef(true)
  const ackInFlightRef = useRef(null)
  const ackedRef = useRef(new Set())
  const appRef = useRef(app)
  appRef.current = app
  displayedRef.current = displayed

  useEffect(() => {
    setDisplayed(null)
    displayedRef.current = null
    firstVisibleRef.current = true
    ackInFlightRef.current = null
    ackedRef.current = new Set()
    setBusy(false)
    requestRef.current += 1
  }, [tripId, membershipId])

  useEffect(() => {
    if (!tripId || !membershipId || app.loading.initial) return undefined
    if (typeof document !== 'undefined' && document.visibilityState !== 'visible') return undefined
    const seq = ++requestRef.current
    let cancelled = false

    const identityMatches = () => (
      appRef.current.activeTripId === tripId
      && appRef.current.membershipId === membershipId
      && requestRef.current === seq
      && !cancelled
    )

    const acknowledge = async through => {
      const key = ackKeyForThrough(tripId, membershipId, through)
      if (!key || ackedRef.current.has(key) || ackInFlightRef.current === key) return false
      if (typeof document !== 'undefined' && document.visibilityState !== 'visible') return false
      ackInFlightRef.current = key
      try {
        const result = await appRef.current.acknowledgeOfflineChangeSummary({ through })
        if (!identityMatches() || result?.ignored) return false
        ackedRef.current.add(key)
        return true
      } catch {
        return false
      } finally {
        if (ackInFlightRef.current === key) ackInFlightRef.current = null
      }
    }

    ;(async () => {
      let raw
      try {
        raw = await appRef.current.getOfflineChangeSummary?.()
      } catch {
        return
      }
      if (!identityMatches() || raw?.ignored) return
      const summary = normalizeOfflineSummary(raw)
      if (!summary) return

      let snapshot
      try {
        snapshot = await appRef.current.refreshPlan?.()
      } catch {
        return
      }
      if (!identityMatches() || snapshot?.ignored) return
      const planPresented = Boolean(snapshot) && !appRef.current.planSnapshotPending
      const decision = decideOfflineSummaryAction({
        summary,
        planPresented,
        planPending: appRef.current.planSnapshotPending,
        workspaceVisible: typeof document === 'undefined' || document.visibilityState === 'visible',
        identityMatches: true,
        displayedUnread: displayedRef.current,
        isFirstVisibleRead: firstVisibleRef.current,
        ackInFlight: Boolean(ackInFlightRef.current),
      })
      if (shouldCompleteFirstVisibleRead({ planPresented, decision })) {
        firstVisibleRef.current = false
      }
      if (decision.kind === 'show_banner') {
        const next = { through: decision.through, count: decision.count, tripId, membershipId }
        displayedRef.current = next
        setDisplayed(next)
        return
      }
      if (decision.kind === 'silent_ack' && planPresented) {
        await acknowledge(decision.through)
      }
    })()

    return () => {
      cancelled = true
    }
  }, [app.collaborationSeq, app.loading.initial, membershipId, tripId])

  if (!displayed) return null
  const copy = offlineSummaryCopy({ count: displayed.count })
  if (!copy) return null

  const dismiss = async () => {
    const live = appRef.current
    const presented = displayedRef.current
    if (!shouldAcknowledgeOfflineSummary({
      displayedThrough: presented?.through,
      requestedThrough: presented?.through,
    })) return
    if (presented.tripId !== tripId || presented.membershipId !== membershipId) return
    if (live.activeTripId !== tripId || live.membershipId !== membershipId) return
    setBusy(true)
    try {
      const result = await live.acknowledgeOfflineChangeSummary({ through: presented.through })
      const identity = { tripId: appRef.current.activeTripId, membershipId: appRef.current.membershipId }
      if (result?.ignored) return
      if (!shouldClearDisplayedOfflineSummary({
        displayed: displayedRef.current,
        acknowledgedThrough: presented.through,
        requestIdentity: { tripId, membershipId },
        currentIdentity: identity,
      })) return
      ackedRef.current.add(ackKeyForThrough(tripId, membershipId, presented.through))
      displayedRef.current = null
      setDisplayed(null)
    } catch {
      // Keep the displayed unread summary until acknowledgement succeeds.
    } finally {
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
      <button type="button" className="offlineSummaryAction" disabled={busy} onClick={dismiss}>
        {busy ? 'Saving…' : 'Dismiss'}
      </button>
    </div>
  )
}
