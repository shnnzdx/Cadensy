import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import {
  itemMapCoords,
  pendingWriteForWorkspace,
  replacementPatch,
  replaceOperation,
  seedWorkspaceAttempt,
  syncLocalAttemptWithPending,
  timeInputFromHour,
} from './directEditContract.js'
import {
  itemCanEdit,
  itemCanManageBooking,
  itemCanRequestChange,
  itemIsProtected,
  protectionReasonLabel,
} from './a2CollaborationContract.js'
import ActivityApprovalControl from './ActivityApprovalControl.jsx'
import RequestChangeComposer from './RequestChangeComposer.jsx'
import { independentWorkspaceLanes } from '../workspaceSnapshot.js'

const cx = (...classes) => classes.filter(Boolean).join(' ')

const Icon = ({ name }) => {
  const paths = {
    discuss: 'M5 6.5h14v8.5H8.5L5 18.5z',
    spark: 'M12 3.5 13.4 8.6 18.5 10 13.4 11.4 12 16.5 10.6 11.4 5.5 10 10.6 8.6z',
    replace: 'M4 8h12M13 4.5 16.5 8 13 11.5M20 16H8M11 12.5 7.5 16 11 19.5',
    book: 'M7 4.5h10v15l-5-2.5-5 2.5z',
    history: 'M12 5.5a6.5 6.5 0 1 1-5.3 2.7M5.5 5.5v3.8h3.8M12 8v4.3l3 1.8',
    remove: 'M5 7.5h14M9 7.5V5.5h6v2M8 7.5l.8 11h6.4l.8-11',
    lock: 'M8 11V8.5a4 4 0 0 1 8 0V11M6.5 11h11v8h-11z',
    grip: 'M9 7h.01M9 12h.01M9 17h.01M15 7h.01M15 12h.01M15 17h.01',
    add: 'M12 5.5v13M5.5 12h13',
    check: 'M12 20.5a8.5 8.5 0 1 1 0-17 8.5 8.5 0 0 1 0 17z M8 12.2 10.7 15l5.3-6.2',
  }
  return <svg className="canvasIcon" viewBox="0 0 24 24" aria-hidden="true"><path d={paths[name] || paths.add} /></svg>
}

const categoryPresentation = item => {
  if (item.isMeal) return { label: item.mealType === 'dinner' ? 'Dinner' : item.mealType === 'lunch' ? 'Lunch' : 'Meal', icon: 'utensils' }
  const text = `${item.title || ''} ${item.place || ''} ${(item.tags || []).join(' ')}`.toLowerCase()
  if (/museum/.test(text)) return { label: 'Museum', icon: 'pin' }
  if (/park|garden|nature/.test(text)) return { label: 'Park', icon: 'pin' }
  if (/historic|heritage|monument|cathedral|church|temple|palace|castle/.test(text)) return { label: 'Historic', icon: 'pin' }
  return { label: 'Place', icon: 'pin' }
}

const placeDisplayName = value => value
const usefulLocalName = item => {
  const local = item.localTitle?.trim()
  const english = item.title?.trim()
  if (!local || !english || local.toLowerCase() === english.toLowerCase()) return null
  return local
}

const straightLineLabel = (from, to) => {
  const start = itemMapCoords(from)
  const end = itemMapCoords(to)
  if (!start || !end) return null
  const toRad = degrees => degrees * Math.PI / 180
  const radius = 3958.8
  const dLat = toRad(end[0] - start[0])
  const dLng = toRad(end[1] - start[1])
  const a = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(start[0])) * Math.cos(toRad(end[0])) * Math.sin(dLng / 2) ** 2
  const miles = radius * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a))
  if (!Number.isFinite(miles)) return null
  const shown = miles < 10 ? miles.toFixed(1) : Math.round(miles)
  return `About ${shown} mi apart, straight line`
}

const originLabel = origin => ({
  notice: 'Direct change',
  direct_edit: 'Direct edit',
  round: 'Itinerary update',
  reopen_round: 'Itinerary update',
  confirm: 'Confirmed change',
  booking: 'Booking',
  organizer_resolution: 'Organizer resolution',
}[origin] || 'Change')

const formatChangeSummary = change => {
  const labels = { title: 'Title', place: 'Place', start_hour: 'Time', day_date: 'Date', duration_min: 'Duration', settledness: 'Status' }
  const entries = Object.entries(change.patch || {}).filter(([key]) => !['lat', 'lng', 'photo_url', 'tags', 'local_title', 'price_per_person'].includes(key))
  if (!entries.length) return 'Recorded a change.'
  return entries.map(([key, value]) => `${labels[key] || key}: ${value ?? '—'}`).join(' · ')
}

// A missing duration is meaningful: the API model allows it to be null, so the
// timeline must not invent an end time from a display-only default.
const endTimeFor = item => {
  const startHour = Number(item.startHour)
  const durationMin = Number(item.durationMin)
  if (!Number.isFinite(startHour) || !Number.isFinite(durationMin) || durationMin <= 0) return null
  const endHour = startHour + durationMin / 60
  return endHour <= 24 ? timeInputFromHour(endHour) : null
}

function ReplacePopover({ item, app, onClose }) {
  const [query, setQuery] = useState('')
  const [candidates, setCandidates] = useState([])
  const [selectedId, setSelectedId] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(null)
  const selected = candidates.find(candidate => candidate.candidate_id === selectedId) || null

  const search = async (nextQuery = query) => {
    setLoading(true)
    setError('')
    try {
      const result = await app.searchReplacementPlaces({ itemId: item.id, query: nextQuery })
      const next = result.candidates || []
      setCandidates(next)
      setSelectedId(current => next.some(candidate => candidate.candidate_id === current) ? current : next[0]?.candidate_id || '')
    } catch (err) {
      setError(err.directEdit?.message || err.message || 'Could not load places.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    search('')
    // The search is intentionally bound to the stop being replaced.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [item.id])

  useEffect(() => {
    const pending = pendingWriteForWorkspace(app.pendingA1Write, { tripId: app.activeTripId, planId: app.planId })
    if (pending?.kind === 'replace' && pending.status === 'unknown') {
      setAttempt(pending)
      const pendingItemId = pending.payload?.[0]?.item_id
      setError(pendingItemId && pendingItemId !== item.id
        ? 'Finish or retry the current edit first.'
        : 'The plan did not confirm this replacement. Retry sends the same request.')
      return
    }
    setAttempt(current => syncLocalAttemptWithPending(pending, current, { tripId: app.activeTripId, planId: app.planId }))
    setError(current => current.includes('Retry sends the same request') || current === 'Finish or retry the current edit first.' ? '' : current)
  }, [app.activeTripId, app.pendingA1Write, app.planId, item.id])

  const apply = async () => {
    if (!selected) return
    const patch = replacementPatch(selected)
    const operation = replaceOperation(item.id, patch)
    if (!operation) {
      setError('Choose a place with a name and location.')
      return
    }
    const decision = seedWorkspaceAttempt(app.pendingA1Write, attempt, {
      kind: 'replace',
      tripId: attempt && !attempt.done ? attempt.tripId : app.activeTripId,
      planId: attempt && !attempt.done ? attempt.planId : app.planId,
      expectedRevision: attempt && !attempt.done ? attempt.expectedRevision : app.planRevision,
      payload: [operation],
    })
    if (decision.blocked) {
      setError(decision.reason === 'snapshot_pending'
        ? 'Refresh the itinerary before replacing this place.'
        : 'Finish or retry the current edit first.')
      return
    }
    const nextAttempt = decision.attempt
    setAttempt(nextAttempt)
    setError('')
    const result = await app.submitDirectEdit({
      operations: nextAttempt.payload,
      idempotencyKey: nextAttempt.idempotencyKey,
      expectedRevision: nextAttempt.expectedRevision,
      tripId: nextAttempt.tripId,
      planId: nextAttempt.planId,
      kind: nextAttempt.kind,
    })
    if (result?.outcome === 'committed' || result?.outcome === 'replayed') {
      app.notify?.('Place replaced')
      onClose()
      return
    }
    if (result?.outcome === 'unknown') {
      setError(result.failure?.message || 'The plan did not confirm this replacement.')
      return
    }
    setAttempt({ ...nextAttempt, done: true })
    setError(result?.failure?.message || 'The place was not changed.')
  }

  return <div className="replacePopover" role="dialog" aria-label={`Replace ${item.title}`}>
    <div className="replacePopoverHead">
      <strong>Replace place</strong>
      <button type="button" onClick={onClose} aria-label="Close replace place">Close</button>
    </div>
    <div className="replaceSearchRow">
      <input value={query} aria-label="Search places" onChange={event => setQuery(event.target.value)} onKeyDown={event => event.key === 'Enter' && search()} placeholder="Search museum, park, cafe" />
      <button type="button" onClick={() => search()}>{loading ? 'Searching' : 'Search'}</button>
    </div>
    {error && <p className="canvasFeedbackText" role="alert">{error}</p>}
    <div className="replaceCandidateList">
      {candidates.map(candidate => <button type="button" key={candidate.candidate_id} className={cx('replaceCandidate', selectedId === candidate.candidate_id && 'selected')} onClick={() => setSelectedId(candidate.candidate_id)}>
        <span><strong>{candidate.title}</strong><small>{candidate.place || 'Location unavailable'}</small></span>
      </button>)}
      {!loading && candidates.length === 0 && <p>No places found. Try a broader word.</p>}
    </div>
    <button type="button" className="canvasPrimary" disabled={!selected} onClick={apply}>{attempt && !attempt.done ? 'Retry same replacement' : 'Replace place'}</button>
  </div>
}

const TimeCardLaneItem = ({ card, day, canvas }) => {
  const [timeEditing, setTimeEditing] = useState(false)
  const timeInputRef = useRef(null)
  const item = card.compatibilityItem
  const knownTime = card.time_value != null && Number.isFinite(Number(card.time_value))
  const canEdit = Boolean(item && knownTime && itemCanEdit(item))
  const isDragSource = Boolean(item && canvas.drag?.sourceItemIds?.includes(item.id))
  const selected = item ? canvas.isSelected(item.id, 'time') : false
  const timeText = knownTime ? timeInputFromHour(card.time_value) : 'Time unavailable'

  useEffect(() => {
    if (timeEditing) timeInputRef.current?.focus()
  }, [timeEditing])

  return <div className={cx('independentTimeCard', timeEditing && 'isEditing', isDragSource && 'isSource', isDragSource && canvas.drag?.mode && `is-${canvas.drag.mode}`)} data-time-card-id={card.id} data-card-id={card.id} onPointerDown={!item ? event => event.stopPropagation() : undefined}>
    <div
      className={cx('timeBlock', selected && 'isSelected', itemIsProtected(item || {}) && 'isProtected')}
      data-canvas-block={item ? 'time' : undefined}
      data-item-id={item?.id}
      data-day-id={day.id}
      onPointerDown={item ? event => canvas.beginPointer(event, { kind: 'block', blockType: 'time', itemId: item.id, dayId: day.id }) : undefined}
    >
      {canEdit && <button type="button" className="timeDragHandle" data-drag-handle aria-label={`Drag time card ${timeText}`} onPointerDown={event => { event.stopPropagation(); canvas.beginPointer(event, { kind: 'block', blockType: 'time', itemId: item.id, dayId: day.id }) }}><Icon name="grip" /></button>}
      <div className="timeLabel">
        {timeEditing ? <input
          ref={timeInputRef}
          className="activityStartTime independentTimeInput"
          type="time"
          step="60"
          aria-label={`Start time for ${item.title}`}
          value={timeInputFromHour(card.time_value)}
          onBlur={() => setTimeEditing(false)}
          onChange={event => canvas.onTimeInput(item, event.target.value)}
          onKeyDown={event => {
            if (event.key === 'Escape') setTimeEditing(false)
            canvas.onTimeKeyDown(event, item)
          }}
        /> : canEdit ? <button type="button" className="timeEditButton timeNodeStart" aria-label={`Edit start time for ${item.title}`} onPointerDown={event => event.stopPropagation()} onClick={() => setTimeEditing(true)}>{timeText}</button> : <span className="timeNodeStart">{timeText}</span>}
        {item && <span className="timeNodeEnd">{endTimeFor(item) ? `Ends ${endTimeFor(item)}` : 'End time unavailable'}</span>}
      </div>
    </div>
    {card.issues?.map((issue, index) => <p className="cardAdvisoryIssue" role="note" key={`${issue.code}-${index}`}>{issue.label}</p>)}
  </div>
}

function CanvasRow({ item, day, index, nextItem, view, actions, canvas, issues = [] }) {
  const { app } = view
  const protectedItem = itemIsProtected(item)
  const canEdit = itemCanEdit(item)
  const canManageBooking = itemCanManageBooking(item)
  const canRequestChange = itemCanRequestChange(item)
  const protectionLabel = protectionReasonLabel(item)
  const activitySelected = canvas.isSelected(item.id, 'activity')
  const isDragSource = canvas.drag?.sourceItemIds?.includes(item.id)
  const dropType = canvas.drag?.mode === 'activity' && canvas.drag?.targetItemId === item.id
    ? canvas.drag.type
    : null
  const category = categoryPresentation(item)
  const distance = nextItem ? straightLineLabel(item, nextItem) : null
  const comments = view.comments[item.id] || []
  const history = view.changeHistory[item.id] || []

  return <div className={cx('canvasStop', 'is-independent-activity', isDragSource && 'isSource', isDragSource && canvas.drag?.mode && `is-${canvas.drag.mode}`)}>
    <div className="canvasRow canvasRowActivityOnly">
      <article
        id={`trip-item-${item.id}`}
        className={cx('canvasActivity', item.isMeal && 'isMeal', protectedItem && 'isProtected', activitySelected && 'isSelected', view.selectedTripItemId === item.id && 'isMapSelected', view.highlightedItemId === item.id && 'isHighlighted', dropType && `drop-${dropType}`)}
        data-canvas-block="activity"
        data-card-id={item.activityCardId || item.id}
        data-projected-time-card-id={item.timeCardId || undefined}
        data-item-id={item.id}
        data-day-id={day.id}
        onPointerDown={event => canvas.beginPointer(event, { kind: 'block', blockType: 'activity', itemId: item.id, dayId: day.id })}
      >
        <button type="button" className="dragHandle" data-drag-handle aria-label={`Drag activity ${item.title}`} onPointerDown={event => { event.stopPropagation(); canvas.beginPointer(event, { kind: 'block', blockType: 'activity', itemId: item.id, dayId: day.id }) }}><Icon name="grip" /></button>
        <div className="canvasActivityBody">
          <div className="canvasTitleLine">
            <h3><span className="canvasActivityIndex" aria-hidden="true">{index + 1}</span>{placeDisplayName(item.title)}</h3>
            <span>{category.label}</span>
          </div>
          {usefulLocalName(item) && <p className="canvasLocal">{usefulLocalName(item)}</p>}
          {item.place && <p className="canvasPlace">{item.place}</p>}
          {protectedItem && <p className="canvasLock"><Icon name="lock" />{protectionLabel || 'Protected'}</p>}
          {canEdit && protectedItem && item.protection?.reason === 'majority_consensus' && <p className="canvasHint">Editing this activity will reset its current approvals.</p>}
          {canEdit && item.protection?.reason === 'actual_booking' && <p className="canvasHint">This changes the itinerary, not the external reservation.</p>}
          <details className="canvasDetails">
            <summary>Schedule details</summary>
            <div className="canvasFacts">
              <label>Date
                <input type="date" aria-label={`Date for ${item.title}`} value={item.dayDate || ''} min={app.trip?.preferredStartDate || undefined} max={app.trip?.preferredEndDate || undefined} disabled={!canEdit} onChange={event => canvas.onDateChange(item, event.target.value)} />
              </label>
            </div>
          </details>
          <div className="canvasActions">
            <ActivityApprovalControl item={item} app={app} />
            <button type="button" className="canvasAction" aria-label={`Discuss ${item.title}`} title="Discuss" onClick={() => actions.toggleCommentComposer(item.id)}><Icon name="discuss" /><span className="canvasActionLabel">Discuss</span>{comments.length > 0 && <i>{comments.length}</i>}</button>
            <button type="button" className="canvasAction" aria-label={`Ask Cadensy about ${item.title}`} title="Ask Cadensy" onClick={() => actions.openDrawer(item, 'ask', day)}><Icon name="spark" /><span className="canvasActionLabel">Ask Cadensy</span></button>
            {canEdit && <button type="button" className="canvasAction" aria-label={`Replace place for ${item.title}`} title="Replace place" onClick={() => canvas.openReplace(canvas.replaceItemId === item.id ? null : item.id)}><Icon name="replace" /><span className="canvasActionLabel">Replace</span></button>}
            {canManageBooking && <button type="button" className="canvasAction" aria-label={item.booked ? `Remove booked status for ${item.title}` : `Mark ${item.title} as booked`} title={item.booked ? 'Booked' : 'Mark booked'} disabled={app.loading.action} onClick={() => actions.toggleBooked(item)}><Icon name="book" /><span className="canvasActionLabel">{item.booked ? 'Booked' : 'Book'}</span></button>}
            <button type="button" className="canvasAction" aria-label={`View history for ${item.title}`} title="History" disabled={!history.length} onClick={() => actions.toggleHistory(item.id)}><Icon name="history" /><span className="canvasActionLabel">History</span></button>
            {canEdit && <button type="button" className="canvasAction canvasRemove" aria-label={`Remove ${item.title}`} title="Remove" onClick={() => canvas.requestRemove(item.id)}><Icon name="remove" /><span className="canvasActionLabel">Remove</span></button>}
            {canRequestChange && <button type="button" className="canvasAction" aria-label={`Request a change to ${item.title}`} title="Request change" onClick={() => canvas.openRequestChange(canvas.requestChangeItemId === item.id ? null : item.id)}><Icon name="discuss" /><span className="canvasActionLabel">Request change</span></button>}
          </div>
          {canvas.confirmRemoveId === item.id && <div className="canvasConfirm" role="group" aria-label="Confirm remove">
            <p>{item.booked ? 'This changes the itinerary, not the external reservation. The server may reject removing a booked activity.' : 'Remove this stop? The plan changes only if the server accepts it.'}</p>
            <button type="button" onClick={() => canvas.requestRemove(null)}>Keep</button>
            <button type="button" className="canvasRemove" onClick={() => canvas.confirmRemove(item)}>Remove stop</button>
          </div>}
          {canvas.replaceItemId === item.id && <ReplacePopover item={item} app={app} onClose={canvas.closeReplace} />}
          {canvas.requestChangeItemId === item.id && <RequestChangeComposer item={item} app={app} onClose={() => canvas.openRequestChange(null)} />}
          {comments.length > 0 && <div className="publicThread">{comments.map((comment, commentIndex) => <div key={comment.id || `${item.id}-${commentIndex}`}><span>{comment.initials || comment.name?.slice(0, 2)?.toUpperCase()}</span><p><strong>{comment.name}</strong>{comment.text}</p></div>)}</div>}
          {view.historyOpen === item.id && history.length > 0 && <div className="itemHistoryPanel">
            <div className="itemHistoryHead"><strong>Change history</strong><span>{history.length} records</span></div>
            <ol>{history.map(change => <li key={change.id}><span>{originLabel(change.origin)}</span><p>{formatChangeSummary(change)}</p></li>)}</ol>
          </div>}
          {view.commenting === item.id && <div className="publicComposer"><label>Group note<textarea rows="2" value={view.commentDraft} onChange={event => actions.updateCommentDraft(event.target.value)} placeholder="The whole group can see this note." /></label>{view.commentError && <p className="formError">{view.commentError}</p>}<div><button type="button" onClick={actions.cancelCommentComposer}>Cancel</button><button type="button" disabled={app.loading.action || !view.commentDraft.trim()} onClick={() => actions.submitComment(item.id)}>{app.loading.action ? 'Posting…' : 'Post note'}</button></div></div>}
        </div>
      </article>
    </div>
    {issues.map((issue, issueIndex) => <p className="cardAdvisoryIssue activityAdvisoryIssue" role="note" key={`${issue.code}-${issueIndex}`}>{issue.label}</p>)}
    {nextItem && <div className="canvasConnector">
      <span>{distance || 'Next stop'}</span>
      <button type="button" onClick={() => actions.openAddStop(day, { position: 'between', afterItem: item, beforeItem: nextItem })}><Icon name="add" />Add stop</button>
    </div>}
    {index === day.activityCards.length - 1 && !nextItem && <div className="canvasConnector">
      <span>End of day</span>
      <button type="button" onClick={() => actions.openAddStop(day, { position: 'after', afterItem: item })}><Icon name="add" />Add stop</button>
    </div>}
  </div>
}

export default function ItineraryCanvas({ view, actions, canvas }) {
  useEffect(() => {
    const nodes = [...document.querySelectorAll('.itineraryCanvas [data-day-viewport]')]
    const stops = nodes.map(node => {
      const onWheel = event => {
        const field = event.target.closest?.('textarea')
        if (field && field.scrollHeight > field.clientHeight + 1) return
        const delta = event.deltaY
        if (!delta) return
        const canScroll = node.scrollHeight > node.clientHeight + 1
        const atTop = node.scrollTop <= 0
        const atBottom = node.scrollTop + node.clientHeight >= node.scrollHeight - 1
        if (!canScroll || (delta < 0 && atTop) || (delta > 0 && atBottom)) event.preventDefault()
      }
      const onTouchMove = event => {
        if (event.target.closest('textarea, input, select, [data-drag-handle]')) return
        if (node.scrollHeight <= node.clientHeight + 1) event.preventDefault()
      }
      node.addEventListener('wheel', onWheel, { passive: false })
      node.addEventListener('touchmove', onTouchMove, { passive: false })
      canvas.restoreScroll(node)
      return () => {
        node.removeEventListener('wheel', onWheel)
        node.removeEventListener('touchmove', onTouchMove)
      }
    })
    return () => stops.forEach(stop => stop())
  }, [canvas.restoreScroll, view.days, view.openDays])

  const laneDays = independentWorkspaceLanes(view.days, view.app.workspaceSnapshot)
  const selectionCount = canvas.selection.times.length + canvas.selection.activities.length

  return <div className={cx('itineraryCanvas', 'accordionPlan', canvas.drag && 'isDragging')}>
    <div className="canvasStatus" role="status" aria-live="polite">
      {selectionCount > 0 && <span>{selectionCount} selected · Esc clears</span>}
      {canvas.feedback && <span className={`canvasFeedback is-${canvas.feedback.tone}`}>{canvas.feedback.text}</span>}
      {canvas.recovery?.type === 'refresh' && <button type="button" onClick={canvas.refreshItinerary}>{canvas.recovery.label}</button>}
      {canvas.recovery?.type === 'retry' && <button type="button" onClick={canvas.retry}>{canvas.recovery.label}</button>}
      {canvas.conflict && <span className="canvasConflict">
        <span>{canvas.conflict.message}</span>
        {canvas.conflict.reviewed && canvas.conflict.summary && <em className="canvasConflictSummary">{canvas.conflict.summary}</em>}
        {!canvas.conflict.reviewed && <button type="button" onClick={canvas.reviewConflict}>Review</button>}
        <button type="button" onClick={canvas.discardConflict}>Discard</button>
        {canvas.conflict.reviewed && canvas.recovery?.type !== 'refresh' && !canvas.reapplyDecision.ok && canvas.reapplyDecision.reason === 'refresh_required' && (
          <button type="button" onClick={canvas.refreshItinerary}>Refresh itinerary</button>
        )}
        {canvas.reapplyDecision.reason === 'revision_changed' && (
          <button type="button" onClick={canvas.reviewConflict}>Review again</button>
        )}
        {canvas.conflict.reviewed && !canvas.conflict.confirming && (
          <button type="button" onClick={canvas.requestReapply} disabled={!canvas.reapplyDecision.ok}>Reapply</button>
        )}
        {canvas.conflict.confirming && (
          <>
            <span>Apply this change to the latest itinerary?</span>
            <button type="button" onClick={canvas.confirmReapply}>Confirm reapply</button>
            <button type="button" onClick={canvas.cancelReapply}>Cancel</button>
          </>
        )}
      </span>}
    </div>
    {laneDays.map((day, dayIndex) => {
      const open = view.openDays.includes(day.id)
      const dropDay = canvas.drag?.targetDayId === day.id
      return <section className={cx('accordionDay', 'canvasDay', `dayTone--${dayIndex % 4}`, open && 'open', dropDay && `drop-${canvas.drag.type}`)} key={day.id}>
        <button type="button" className="accordionHead" data-day-head data-day-id={day.id} data-day-date={day.dayDate || ''} onClick={() => actions.toggleDay(day.id)} aria-expanded={open}>
          <span className="dayHeaderIndex"><small>Day</small><b>{day.label.replace(/[^0-9]/g, '') || (dayIndex + 1)}</b><em>{day.date}</em></span>
          <span className="dayHeaderMain"><h2>{day.title}</h2></span>
          <span className="dayHeaderStats"><b>{day.activityCards.length} activities 路 {day.timeCards.length} times</b></span>
          <i>{open ? '−' : '+'}</i>
        </button>
        {open && <div className="accordionBody"><div className="accordionInner">
          <div
            className={cx('dayCanvasViewport', day.empty && 'isEmptyDay')}
            data-day-viewport={day.id}
            data-day-id={day.id}
            data-day-date={day.dayDate || ''}
            onScroll={event => canvas.onDayScroll(day.id, event.currentTarget)}
            onPointerDown={event => canvas.beginPointer(event, { kind: 'marquee', dayId: day.id })}
          >
            {day.empty && <div className="canvasEmptyDay">
              <p>No stops on this day yet.</p>
              <button type="button" onClick={() => actions.openAddStop(day, { position: 'empty' })}><Icon name="add" />Add stop</button>
            </div>}
            {!day.empty && <div className="independentCardLanes" data-independent-card-lanes>
              <section className="timeCardLane" aria-label={`Time cards for ${day.label}`}>
                <span className="independentLaneLabel">Time cards</span>
                {day.timeCards.map(card => <TimeCardLaneItem key={card.id} card={card} day={day} canvas={canvas} />)}
              </section>
              <section className="activityCardLane" aria-label={`Activity cards for ${day.label}`}>
                <span className="independentLaneLabel">Activities</span>
                {day.activityCards.length > 0 && <div className="canvasConnector canvasDayStart">
                  <span>Start of day</span>
                  <button type="button" onClick={() => actions.openAddStop(day, { position: 'before', beforeItem: day.activityCards[0].item })}><Icon name="add" />Add stop</button>
                </div>}
                {day.activityCards.length === 0 && <div className="canvasEmptyDay"><p>No activity cards on this day.</p><button type="button" onClick={() => actions.openAddStop(day, { position: 'empty' })}><Icon name="add" />Add stop</button></div>}
                {day.activityCards.map(({ card, item, issues = [] }, index) => <CanvasRow key={card.id} item={item} day={day} index={index} nextItem={day.activityCards[index + 1]?.item} view={view} actions={actions} canvas={canvas} issues={issues} />)}
              </section>
            </div>}
          </div>
        </div></div>}
      </section>
    })}
    {canvas.marquee && createPortal(
      <div className="marqueeBox" style={{ left: canvas.marquee.left, top: canvas.marquee.top, width: canvas.marquee.width, height: canvas.marquee.height }} />,
      document.body,
    )}
    {canvas.drag && createPortal(
      <div className={cx('dragOverlay', `is-${canvas.drag.type}`, `is-${canvas.drag.mode}`, canvas.drag.phase === 'returning' && 'isReturning')} style={{ transform: `translate3d(${canvas.drag.x}px, ${canvas.drag.y}px, 0)` }} role="status">
        {canvas.drag.mode !== 'activity' && <div className="dragPreviewTimeNode"><span>Start</span><strong>{canvas.drag.sourceItems?.[0]?.startHour == null ? 'Time unavailable' : timeInputFromHour(canvas.drag.sourceItems[0].startHour)}</strong><em>{endTimeFor(canvas.drag.sourceItems?.[0] || {}) ? `Ends ${endTimeFor(canvas.drag.sourceItems?.[0] || {})}` : 'End time unavailable'}</em></div>}
        {canvas.drag.mode !== 'time' && <div className="dragPreviewActivityCard">
          <span className="dragPreviewActivityType">Activity</span>
          <strong>{canvas.drag.title}</strong>
          <span>{canvas.drag.sourceItems?.[0]?.place || 'Location unavailable'}</span>
          <span className="dragPreviewCardActions" aria-hidden="true"><i /><i /><i /></span>
        </div>}
        {canvas.drag.sourceItems?.length > 1 && <span className="dragPreviewCount">+{canvas.drag.sourceItems.length - 1} more item{canvas.drag.sourceItems.length > 2 ? 's' : ''}</span>}
        <span className="dragOverlayOutcome">{canvas.drag.mode === 'activity' ? 'Activity target' : 'Time target'} · {canvas.drag.label}</span>
      </div>,
      document.body,
    )}
  </div>
}
