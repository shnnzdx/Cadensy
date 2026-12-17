import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { draggable, dropTargetForElements, monitorForElements } from '@atlaskit/pragmatic-drag-and-drop/element/adapter'
import { autoScrollForElements } from '@atlaskit/pragmatic-drag-and-drop-auto-scroll/element'
import { attachClosestEdge, extractClosestEdge } from '@atlaskit/pragmatic-drag-and-drop-hitbox/closest-edge'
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
import { replaceActivityCardOperation } from './cardOperationContract.js'
import { resolvePreviewSourceDropTarget } from './cardDragContract.js'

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

const cardTargetAtPoint = (x, y) => {
  if (!Number.isFinite(x) || !Number.isFinite(y)) return null
  const hit = document.elementFromPoint(x, y)
  const card = hit?.closest?.('[data-cw-card-id]')
  if (card) {
    const rect = card.getBoundingClientRect()
    return {
      cardType: card.dataset.cwCardType,
      cardId: card.dataset.cwCardId,
      dayDate: card.dataset.cwDay,
      edge: y > rect.top + rect.height / 2 ? 'bottom' : 'top',
    }
  }
  const lane = hit?.closest?.('[data-cw-lane]')
  return lane ? { cardType: lane.dataset.cwType, cardId: null, dayDate: lane.dataset.cwDay } : null
}

const cardTargetFromLocation = location => {
  const target = location?.current?.dropTargets?.[0]?.data
  if (!target) return null
  return { ...target, edge: extractClosestEdge(target) }
}

const readCardRectangles = root => new Map([...root.querySelectorAll('[data-cw-card-id]')].map(node => {
  const rect = node.getBoundingClientRect()
  return [node.dataset.cwCardId, { left: rect.left, top: rect.top }]
}))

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
    const pending = attempt?.id && app.pendingCardOperations?.find(entry => entry.id === attempt.id)
    if (pending?.status === 'unknown') {
      setAttempt(current => current?.id === pending.id ? { ...current, status: 'unknown' } : current)
      setError('The result is unknown. Retry sends the same operation key.')
    } else if (pending?.status === 'conflicted') {
      setAttempt(current => current?.id === pending.id ? { ...current, status: 'conflicted' } : current)
      setError(pending.failure?.message || 'This activity changed elsewhere. Refresh before replacing it.')
    }
  }, [app.pendingCardOperations, attempt?.id])

  const apply = async () => {
    if (!selected) return
    const patch = replacementPatch(selected)
    const card = (app.workspaceSnapshot?.activity_cards || []).find(candidate => candidate.id === (item.activityCardId || item.id))
    const operation = card && replaceActivityCardOperation(card, patch)
    if (!operation) {
      setError('Choose a place with a name and location.')
      return
    }
    setError('')
    if (attempt?.status === 'unknown' && attempt.id) {
      const result = await app.retryCardOperation?.(attempt.id)
      if (result?.outcome === 'acknowledged') {
        setAttempt(null)
        app.notify?.('Place replaced')
        onClose()
      } else setError(result?.failure?.message || 'The replacement result is still unknown.')
      return
    }
    const submitted = app.submitCardOperations?.([operation], { resources: [`card:activity:${card.id}`, `activity:${card.day_date || ''}`] })
    if (!submitted?.result) {
      setError('The replacement could not be queued.')
      return
    }
    setAttempt({ id: submitted.id, status: 'sending' })
    const result = await submitted.result
    if (result?.outcome === 'acknowledged') {
      setAttempt(null)
      app.notify?.('Place replaced')
      onClose()
      return
    }
    if (result?.outcome === 'unknown') {
      setError(result.failure?.message || 'The plan did not confirm this replacement.')
      return
    }
    if (result?.outcome === 'conflicted') {
      setAttempt({ status: 'conflicted' })
      await app.refreshPlan?.().catch(() => null)
      setError(result.failure?.message || 'This activity changed elsewhere. Review the latest version, then reapply if you still want this replacement.')
      return
    }
    setAttempt(null)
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
    <button type="button" className="canvasPrimary" disabled={!selected} onClick={apply}>{attempt?.status === 'unknown' ? 'Retry same replacement' : attempt?.status === 'conflicted' ? 'Reapply replacement' : 'Replace place'}</button>
  </div>
}

function PresenceHints({ entries, membershipId, cardType, cardId }) {
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    if (!entries?.length) return undefined
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [entries])
  const active = (entries || []).filter(entry =>
    entry.card_type === cardType
    && entry.card_id === cardId
    && entry.membership_id !== membershipId
    && Date.parse(entry.expires_at) > now
  )
  const byMember = [...new Map(active.map(entry => [entry.membership_id, entry])).values()]
  if (!byMember.length) return null
  return <div className="workspacePresenceHints" aria-label="Other members active on this card">
    {byMember.map(entry => <span className="workspacePresenceHint" key={entry.membership_id} role="status">
      {entry.member_name} is {entry.activity_kind === 'moving' ? 'moving' : 'editing'}
    </span>)}
  </div>
}

const TimeCardLaneItem = ({ card, day, dayOptions, canvas }) => {
  const timeInputRef = useRef(null)
  const item = card.compatibilityItem
  const knownTime = card.time_value != null && Number.isFinite(Number(card.time_value))
  const canEdit = !card.pending && (item ? itemCanEdit(item) : Boolean(canvas.canEditIndependentTime))
  const isDragSource = canvas.cardDrag?.cardId === card.id || Boolean(item && canvas.drag?.sourceItemIds?.includes(item.id))
  const selected = item ? canvas.isSelected(item.id, 'time') : false
  const timeText = knownTime ? timeInputFromHour(card.time_value) : 'Time unavailable'
  const draft = canvas.timeDraft(card.id)
  const timeEditing = Boolean(draft && ['editing', 'invalid', 'rejected', 'queued', 'sending'].includes(draft.status))
  const saveState = canvas.timeCardSaveState(card.id)

  useEffect(() => {
    if (timeEditing && draft?.focused) timeInputRef.current?.focus()
  }, [draft?.focused, timeEditing])

  return <div className={cx('independentTimeCard', timeEditing && 'isEditing', isDragSource && 'isSource', isDragSource && canvas.cardDrag?.cardType && `is-${canvas.cardDrag.cardType}`, isDragSource && canvas.drag?.mode && `is-${canvas.drag.mode}`)} data-time-card-id={card.id} data-card-id={card.id} data-cw-card-id={card.id} data-cw-card-type="time" data-cw-day={card.day_date} data-cw-card-version={card.card_version} data-cw-time-value={card.time_value ?? ''} data-cw-pending={card.pending ? 'true' : 'false'}>
    <PresenceHints entries={canvas.workspacePresence} membershipId={canvas.membershipId} cardType="time" cardId={card.id} />
    <div
      className={cx('timeBlock', selected && 'isSelected', itemIsProtected(item || {}) && 'isProtected')}
      data-canvas-block={item ? 'time' : undefined}
      data-item-id={item?.id}
      data-day-id={day.id}
      onPointerDown={item ? event => {
        if (event.target.closest?.('[data-cw-draggable]')) return
        canvas.beginPointer(event, { kind: 'block', blockType: 'time', itemId: item.id, dayId: day.id })
      } : undefined}
    >
      {canEdit && <button type="button" className="timeDragHandle" data-drag-handle data-cw-draggable aria-label={`Drag time card ${timeText}`}><Icon name="grip" /></button>}
      <div className="timeLabel">
        {timeEditing ? <input
          ref={timeInputRef}
          className="activityStartTime independentTimeInput"
          type="time"
          step="60"
          aria-label={`Start time for ${item?.title || 'time card'}`}
          aria-invalid={draft.status === 'invalid' || draft.status === 'rejected'}
          readOnly={draft.submitted}
          aria-describedby={draft.error ? `time-card-error-${card.id}` : undefined}
          value={draft.value}
          onFocus={() => canvas.setTimeFocus(card.id, true)}
          onBlur={() => { canvas.setTimeFocus(card.id, false); void canvas.commitTimeEdit(card.id) }}
          onChange={event => canvas.onTimeInput(card, event.target.value)}
          onCompositionStart={() => canvas.setTimeComposition(card.id, true)}
          onCompositionEnd={event => { canvas.setTimeComposition(card.id, false); canvas.onTimeInput(card, event.currentTarget.value) }}
          onKeyDown={event => {
            canvas.onTimeKeyDown(event, card)
          }}
        /> : canEdit ? <button type="button" className="timeEditButton timeNodeStart" aria-label={`Edit start time for ${item?.title || 'time card'}`} onPointerDown={event => event.stopPropagation()} onClick={() => canvas.beginTimeEdit(card)}>{timeText}</button> : <span className="timeNodeStart">{timeText}</span>}
        {item && <span className="timeNodeEnd">{endTimeFor(item) ? `Ends ${endTimeFor(item)}` : 'End time unavailable'}</span>}
      </div>
    </div>
    {draft?.error && draft.status !== 'conflict' && <p id={`time-card-error-${card.id}`} className="timeCardSaveFeedback isError" role="alert">{draft.error}</p>}
    {saveState?.status === 'saving' && <p className="timeCardSaveFeedback" role="status">Saving time…</p>}
    {saveState?.status === 'saved' && <p className="timeCardSaveFeedback" role="status">Saved</p>}
    {saveState?.status === 'unknown' && <p className="timeCardSaveFeedback isError" role="alert">Connection lost. {saveState.message} <button type="button" onClick={() => canvas.retryTimeCard(card.id, saveState.operationId)}>Retry same save</button></p>}
    {saveState?.status === 'conflict' && draft?.status === 'conflict' && <div className="timeCardSaveFeedback isError" role="alert"><span>{saveState.message} Your time: {draft.value || '—'}.</span><button type="button" onClick={() => canvas.reapplyTimeConflict(card.id)}>Reapply my time</button><button type="button" onClick={() => canvas.discardTimeConflict(card.id)}>Use latest time</button></div>}
    {saveState?.status === 'rejected' && !timeEditing && !draft?.error && <p className="timeCardSaveFeedback isError" role="alert">{saveState.message}</p>}
    {canEdit && <div className="cardMoveControls" aria-label={`Keyboard movement for ${item?.title || 'time card'}`}>
      <button type="button" onClick={() => canvas.moveCardBy('time', card.id, -1)}>Move earlier</button>
      <button type="button" onClick={() => canvas.moveCardBy('time', card.id, 1)}>Move later</button>
      <label className="visuallyHidden">Move time card to date<select value={card.day_date || ''} onChange={event => canvas.moveCardToDate('time', card.id, event.target.value)}><option value={card.day_date || ''}>Current date</option>{dayOptions.filter(date => date !== card.day_date).map(date => <option key={date} value={date}>{date}</option>)}</select></label>
    </div>}
    {card.issues?.map((issue, index) => <p className="cardAdvisoryIssue" role="note" key={`${issue.code}-${index}`}>{issue.label}</p>)}
  </div>
}

function CanvasRow({ item, day, dayOptions, index, nextItem, view, actions, canvas, issues = [] }) {
  const { app } = view
  const protectedItem = itemIsProtected(item)
  const canEdit = !item.pending && itemCanEdit(item)
  const canManageBooking = itemCanManageBooking(item)
  const canRequestChange = itemCanRequestChange(item)
  const protectionLabel = protectionReasonLabel(item)
  const activitySelected = canvas.isSelected(item.id, 'activity')
  const isDragSource = canvas.cardDrag?.cardId === (item.activityCardId || item.id) || canvas.drag?.sourceItemIds?.includes(item.id)
  const dropType = canvas.drag?.mode === 'activity' && canvas.drag?.targetItemId === item.id
    ? canvas.drag.type
    : null
  const category = categoryPresentation(item)
  const distance = nextItem ? straightLineLabel(item, nextItem) : null
  const comments = view.comments[item.id] || []
  const history = view.changeHistory[item.id] || []

  return <div className={cx('canvasStop', 'is-independent-activity', isDragSource && 'isSource', isDragSource && canvas.cardDrag?.cardType && `is-${canvas.cardDrag.cardType}`, isDragSource && canvas.drag?.mode && `is-${canvas.drag.mode}`)}>
    <div className="canvasRow canvasRowActivityOnly">
      <article
        id={`trip-item-${item.id}`}
        className={cx('canvasActivity', item.isMeal && 'isMeal', protectedItem && 'isProtected', activitySelected && 'isSelected', view.selectedTripItemId === item.id && 'isMapSelected', view.highlightedItemId === item.id && 'isHighlighted', dropType && `drop-${dropType}`)}
        data-canvas-block="activity"
        data-card-id={item.activityCardId || item.id}
        data-cw-card-id={item.activityCardId || item.id}
        data-cw-card-type="activity"
        data-cw-card-version={item.card_version}
        data-cw-pending={item.pending ? 'true' : 'false'}
        data-cw-day={item.dayDate || day.dayDate || ''}
        data-projected-time-card-id={item.timeCardId || undefined}
        data-item-id={item.id}
        data-day-id={day.id}
        onPointerDown={event => {
          if (event.target.closest?.('[data-cw-draggable]')) return
          canvas.beginPointer(event, { kind: 'block', blockType: 'activity', itemId: item.id, dayId: day.id })
        }}
      >
        <PresenceHints entries={app.workspacePresence} membershipId={app.membershipId} cardType="activity" cardId={item.activityCardId || item.id} />
        {canEdit && <button type="button" className="dragHandle" data-drag-handle data-cw-draggable aria-label={`Drag activity ${item.title}`}><Icon name="grip" /></button>}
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
            <button type="button" className="canvasAction cardMoveKeyboard" aria-label={`Move ${item.title} earlier`} title="Move earlier" onClick={() => canvas.moveCardBy('activity', item.activityCardId || item.id, -1)}>↑<span className="canvasActionLabel">Move earlier</span></button>
            <button type="button" className="canvasAction cardMoveKeyboard" aria-label={`Move ${item.title} later`} title="Move later" onClick={() => canvas.moveCardBy('activity', item.activityCardId || item.id, 1)}>↓<span className="canvasActionLabel">Move later</span></button>
            <label className="visuallyHidden">Move activity to date<select value={item.dayDate || ''} onChange={event => canvas.moveCardToDate('activity', item.activityCardId || item.id, event.target.value)}><option value={item.dayDate || ''}>Current date</option>{dayOptions.filter(date => date !== item.dayDate).map(date => <option key={date} value={date}>{date}</option>)}</select></label>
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
  const rootRef = useRef(null)
  const priorRectsRef = useRef(new Map())
  const hoveredDropTargetRef = useRef(null)
  const activeDragSourceRef = useRef(null)
  const touchGestureRef = useRef(null)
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

  const laneDays = independentWorkspaceLanes(view.days, canvas.previewSnapshot || view.app.renderedWorkspaceSnapshot || view.app.workspaceSnapshot)
  const selectionCount = canvas.selection.times.length + canvas.selection.activities.length
  const dayOptions = laneDays.map(day => day.dayDate).filter(Boolean)
  const unknownCardOperation = (view.app.pendingCardOperations || []).find(operation => operation.status === 'unknown')
  const expiredCardOperation = (view.app.pendingCardOperations || []).find(operation => operation.status === 'recovery_expired')

  useEffect(() => {
    const root = rootRef.current
    if (!root) return undefined
    const registrations = new Map()
    const cardData = card => ({
      cardId: card?.dataset.cwCardId,
      cardType: card?.dataset.cwCardType,
      dayDate: card?.dataset.cwDay,
    })
    const register = element => {
      if (!(element instanceof Element) || registrations.has(element)) return
      const cleanups = []
      if (element.matches('[data-cw-draggable]')) {
        if (element.closest('[data-cw-card-id]')) cleanups.push(draggable({
          element,
          getInitialData: () => cardData(element.closest('[data-cw-card-id]')),
          onGenerateDragPreview({ nativeSetDragImage }) {
            const card = element.closest('[data-cw-card-id]')
            if (card) nativeSetDragImage(card, 18, 18)
          },
        }))
      }
      if (element.matches('[data-cw-lane]')) cleanups.push(dropTargetForElements({
        element,
        canDrop: ({ source }) => source.data.cardType === element.dataset.cwType,
        getData: () => ({ cardType: element.dataset.cwType, cardId: null, dayDate: element.dataset.cwDay }),
      }))
      if (element.matches('[data-cw-card-id]')) cleanups.push(dropTargetForElements({
        element,
        canDrop: ({ source }) => source.data.cardType === element.dataset.cwCardType,
        getData: ({ input, element: target }) => attachClosestEdge(cardData(target), {
          element: target,
          input,
          allowedEdges: ['top', 'bottom'],
        }),
      }))
      if (cleanups.length) registrations.set(element, () => cleanups.reverse().forEach(cleanup => cleanup()))
    }
    const scan = node => {
      if (!(node instanceof Element)) return
      register(node)
      node.querySelectorAll('[data-cw-draggable], [data-cw-lane], [data-cw-card-id]').forEach(register)
    }
    const unregister = node => {
      if (!(node instanceof Element)) return
      for (const [element, cleanup] of registrations) {
        if ((element === node || node.contains(element)) && !root.contains(element)) {
          cleanup()
          registrations.delete(element)
        }
      }
    }
    const updateCardDragTarget = location => {
      const input = location?.current?.input
      const hasPoint = Number.isFinite(input?.clientX) && Number.isFinite(input?.clientY)
      const locationTarget = cardTargetFromLocation(location)
      const pointTarget = hasPoint ? cardTargetAtPoint(input.clientX, input.clientY) : null
      const target = locationTarget || pointTarget
      const activeSource = activeDragSourceRef.current
      const isPreviewSource = target?.cardId && target.cardId === activeSource?.cardId && target.cardType === activeSource?.cardType
      if (!target) hoveredDropTargetRef.current = null
      else if (!isPreviewSource) hoveredDropTargetRef.current = target
      if (!isPreviewSource) canvas.hoverCardTarget(target)
    }
    const cleanups = [monitorForElements({
      element: root,
      onDragStart({ source }) {
        hoveredDropTargetRef.current = null
        activeDragSourceRef.current = source.data
        canvas.beginCardDrag(source.data)
      },
      onDrag: ({ location }) => updateCardDragTarget(location),
      onDropTargetChange: ({ location }) => updateCardDragTarget(location),
      onDrop({ location }) {
        const input = location?.current?.input
        const pointTarget = cardTargetAtPoint(input?.clientX, input?.clientY)
        const locationTarget = cardTargetFromLocation(location)
        const rawTarget = locationTarget || pointTarget
        const activeSource = activeDragSourceRef.current
        const isPreviewSource = rawTarget?.cardId && rawTarget.cardId === activeSource?.cardId && rawTarget.cardType === activeSource?.cardType
        const hasDropTarget = (location?.current?.dropTargets || []).length > 0
        const target = isPreviewSource && hasDropTarget ? hoveredDropTargetRef.current : rawTarget
        hoveredDropTargetRef.current = null
        activeDragSourceRef.current = null
        void canvas.finishCardDrag(target, false)
      },
    })]
    scan(root)
    const observer = new MutationObserver(records => {
      for (const record of records) {
        record.removedNodes.forEach(unregister)
        record.addedNodes.forEach(scan)
      }
    })
    observer.observe(root, { childList: true, subtree: true })
    cleanups.push(() => observer.disconnect())
    const scrollRegion = root.querySelector('[data-day-viewport]') || root
    cleanups.push(autoScrollForElements({ element: scrollRegion }))

    // Pragmatic handles desktop/native drag. Cadensy's small touch adapter adds
    // long-press activation and edge scrolling, then uses the same semantic drop.
    const onTouchDown = event => {
      if (event.pointerType !== 'touch' || event.button !== 0) return
      const handle = event.target.closest?.('[data-cw-draggable]')
      const card = handle?.closest?.('[data-cw-card-id]')
      if (!card || card.dataset.cwPending === 'true') return
      const data = cardData(card)
      const touch = { pointerId: event.pointerId, x: event.clientX, y: event.clientY, data, started: false, timer: 0, frame: 0, handle, lastTarget: null }
      touchGestureRef.current = touch
      try { handle.setPointerCapture(event.pointerId) } catch {}
      touch.timer = window.setTimeout(() => {
        if (touchGestureRef.current !== touch) return
        touch.started = canvas.beginCardDrag(data)
      }, 220)
    }
    const onTouchMove = event => {
      const touch = touchGestureRef.current
      if (!touch || touch.pointerId !== event.pointerId) return
      if (!touch.started && Math.hypot(event.clientX - touch.x, event.clientY - touch.y) > 8) {
        window.clearTimeout(touch.timer)
        touchGestureRef.current = null
        return
      }
      if (!touch.started) return
      event.preventDefault()
      touch.x = event.clientX
      touch.y = event.clientY
      const resolved = resolvePreviewSourceDropTarget({
        rawTarget: cardTargetAtPoint(event.clientX, event.clientY),
        source: touch.data,
        lastValidTarget: touch.lastTarget,
      })
      touch.lastTarget = resolved.lastValidTarget
      if (!resolved.isPreviewSource) canvas.hoverCardTarget(resolved.target)
      if (touch.frame) return
      const autoScrollTouch = () => {
        touch.frame = 0
        if (touchGestureRef.current !== touch || !touch.started) return
        const hit = document.elementFromPoint(touch.x, touch.y)
        const viewport = hit?.closest?.('[data-day-viewport]')
        if (viewport) {
          const rect = viewport.getBoundingClientRect()
          if (touch.y < rect.top + 44) viewport.scrollTop -= 10
          else if (touch.y > rect.bottom - 44) viewport.scrollTop += 10
        }
        if (touch.y < 72) window.scrollBy(0, -10)
        else if (touch.y > window.innerHeight - 72) window.scrollBy(0, 10)
        touch.frame = window.requestAnimationFrame(autoScrollTouch)
      }
      touch.frame = window.requestAnimationFrame(autoScrollTouch)
    }
    const onTouchUp = event => {
      const touch = touchGestureRef.current
      if (!touch || touch.pointerId !== event.pointerId) return
      window.clearTimeout(touch.timer)
      if (touch.frame) window.cancelAnimationFrame(touch.frame)
      if (touch.started) {
        const resolved = resolvePreviewSourceDropTarget({
          rawTarget: cardTargetAtPoint(event.clientX, event.clientY),
          source: touch.data,
          lastValidTarget: touch.lastTarget,
        })
        void canvas.finishCardDrag(resolved.target, false)
      }
      touchGestureRef.current = null
      try { touch.handle.releasePointerCapture(touch.pointerId) } catch {}
    }
    const onTouchCancel = event => {
      const touch = touchGestureRef.current
      if (!touch || (event.pointerId != null && touch.pointerId !== event.pointerId)) return
      window.clearTimeout(touch.timer)
      if (touch.frame) window.cancelAnimationFrame(touch.frame)
      if (touch.started) canvas.cancelCardDrag()
      touchGestureRef.current = null
      try { touch.handle.releasePointerCapture(touch.pointerId) } catch {}
    }
    root.addEventListener('pointerdown', onTouchDown, true)
    root.addEventListener('pointermove', onTouchMove, { capture: true, passive: false })
    root.addEventListener('pointerup', onTouchUp, true)
    root.addEventListener('pointercancel', onTouchCancel, true)
    cleanups.push(() => {
      root.removeEventListener('pointerdown', onTouchDown, true)
      root.removeEventListener('pointermove', onTouchMove, true)
      root.removeEventListener('pointerup', onTouchUp, true)
      root.removeEventListener('pointercancel', onTouchCancel, true)
      const touch = touchGestureRef.current
      if (touch) {
        window.clearTimeout(touch.timer)
        if (touch.frame) window.cancelAnimationFrame(touch.frame)
        if (touch.started) canvas.cancelCardDrag()
        try { touch.handle.releasePointerCapture(touch.pointerId) } catch {}
        touchGestureRef.current = null
      }
      if (activeDragSourceRef.current) canvas.cancelCardDrag()
      registrations.forEach(cleanup => cleanup())
      registrations.clear()
    })
    return () => cleanups.reverse().forEach(cleanup => cleanup())
  }, [canvas.beginCardDrag, canvas.cancelCardDrag, canvas.finishCardDrag, canvas.hoverCardTarget])

  useLayoutEffect(() => {
    const root = rootRef.current
    if (!root) return
    const previous = priorRectsRef.current
    const current = readCardRectangles(root)
    if (!window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches) {
      for (const [id, rect] of current) {
        const old = previous.get(id)
        if (!old) continue
        const dx = old.left - rect.left
        const dy = old.top - rect.top
        if (Math.abs(dx) < 1 && Math.abs(dy) < 1) continue
        const node = root.querySelector(`[data-cw-card-id="${CSS.escape(id)}"]`)
        node?.animate?.([
          { transform: `translate(${dx}px, ${dy}px)` },
          { transform: 'translate(0, 0)' },
        ], { duration: 180, easing: 'cubic-bezier(.2,.8,.2,1)' })
      }
    }
    priorRectsRef.current = current
  }, [canvas.previewSnapshot])

  return <div ref={rootRef} className={cx('itineraryCanvas', 'accordionPlan', (canvas.drag || canvas.cardDrag) && 'isDragging')}>
    <div className="canvasStatus" role="status" aria-live="polite">
      {selectionCount > 0 && <span>{selectionCount} selected · Esc clears</span>}
      {canvas.feedback && <span className={`canvasFeedback is-${canvas.feedback.tone}`}>{canvas.feedback.text}</span>}
      {unknownCardOperation && <span className="canvasRecoveryAction" role="alert">A card save has an unknown result. <button type="button" onClick={() => view.app.retryCardOperation?.(unknownCardOperation.id)}>Retry same operation</button></span>}
      {expiredCardOperation && <span className="canvasRecoveryAction" role="alert">A card save is older than the safe retry window. The workspace was refreshed; review its current state before making a new edit. <button type="button" onClick={() => view.app.dismissCardOperation?.(expiredCardOperation.id)}>Dismiss</button></span>}
      {view.app.renderedWorkspaceSnapshot?.pendingCardCreations?.length > 0 && <span className="canvasFeedback is-submitting" role="status">A new card is waiting for server confirmation. Editing becomes available when its saved card and rank load.</span>}
      {canvas.cardConflict && <span className="canvasConflict" role="alert"><span>{canvas.cardConflict.message}</span><button type="button" onClick={canvas.reapplyCardConflict}>Reapply to latest card</button><button type="button" onClick={canvas.discardCardConflict}>Discard</button></span>}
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
            <div className="independentCardLanes" data-independent-card-lanes>
              <section className="timeCardLane" aria-label={`Time cards for ${day.label}`} data-cw-lane data-cw-type="time" data-cw-day={day.dayDate || ''}>
                <span className="independentLaneLabel">Time cards</span>
                {day.timeCards.map(card => <TimeCardLaneItem key={card.id} card={card} day={day} dayOptions={dayOptions} canvas={canvas} />)}
                {day.timeCards.length === 0 && <div className="canvasEmptyDay"><p>No time cards on this day.</p></div>}
              </section>
              <section className="activityCardLane" aria-label={`Activity cards for ${day.label}`} data-cw-lane data-cw-type="activity" data-cw-day={day.dayDate || ''}>
                <span className="independentLaneLabel">Activities</span>
                {day.activityCards.length > 0 && <div className="canvasConnector canvasDayStart">
                  <span>Start of day</span>
                  <button type="button" onClick={() => actions.openAddStop(day, { position: 'before', beforeItem: day.activityCards[0].item })}><Icon name="add" />Add stop</button>
                </div>}
                {day.activityCards.length === 0 && <div className="canvasEmptyDay"><p>No activity cards on this day.</p><button type="button" onClick={() => actions.openAddStop(day, { position: 'empty' })}><Icon name="add" />Add stop</button></div>}
                {day.activityCards.map(({ card, item, issues = [] }, index) => <CanvasRow key={card.id} item={item} day={day} dayOptions={dayOptions} index={index} nextItem={day.activityCards[index + 1]?.item} view={view} actions={actions} canvas={canvas} issues={issues} />)}
              </section>
            </div>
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
