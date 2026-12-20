import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { draggable, dropTargetForElements, monitorForElements } from '@atlaskit/pragmatic-drag-and-drop/element/adapter'
import { autoScrollForElements } from '@atlaskit/pragmatic-drag-and-drop-auto-scroll/element'
import {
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
import { formatDayCardCounts, independentWorkspaceLanes } from '../workspaceSnapshot.js'
import { logicalDropTarget } from './cardDragContract.js'
import { ActivityEvidenceDetails, PlannerRouteNote } from './PlannerEvidence.jsx'
import { workspaceActivityEvidence } from './plannerWorkspaceEvidence.js'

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
const concisePlace = (place, title) => {
  const parts = String(place || '').split(',').map(part => part.trim()).filter(Boolean)
  if (parts[0]?.toLowerCase() === String(title || '').trim().toLowerCase()) parts.shift()
  return parts.slice(0, 2).join(', ')
}
const usefulLocalName = item => {
  const local = item.localTitle?.trim()
  const english = item.title?.trim()
  if (!local || !english || local.toLowerCase() === english.toLowerCase()) return null
  return local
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
  const entries = Object.entries(change.patch || {}).filter(([key, value]) =>
    Object.hasOwn(labels, key) && (value == null || typeof value === 'string' || typeof value === 'number'))
  if (!entries.length && change.patch?.projected_schedule_changed) return 'Schedule updated.'
  if (!entries.length) return 'Recorded a change.'
  return entries.map(([key, value]) => `${labels[key]}: ${value ?? '—'}`).join(' · ')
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

const TimeCardLaneItem = ({ card, day, dayOptions, canvas, index }) => {
  const timeInputRef = useRef(null)
  const item = card.compatibilityItem
  const knownTime = card.time_value != null && Number.isFinite(Number(card.time_value))
  const canEdit = !card.pending && (item ? itemCanEdit(item) : Boolean(canvas.canEditIndependentTime))
  const isDragSource = canvas.cardDrag?.cardId === card.id || Boolean(item && canvas.drag?.sourceItemIds?.includes(item.id))
  const selected = item ? canvas.isSelected(item.id, 'time') : false
  const timeText = knownTime ? timeInputFromHour(card.time_value) : '—'
  const draft = canvas.timeDraft(card.id)
  const timeEditing = Boolean(draft && ['editing', 'invalid', 'rejected', 'queued', 'sending'].includes(draft.status))
  const saveState = canvas.timeCardSaveState(card.id)

  useEffect(() => {
    if (timeEditing && draft?.focused) timeInputRef.current?.focus()
  }, [draft?.focused, timeEditing])

  return <div style={{ "--rank": index }} className={cx('independentTimeCard', timeEditing && 'isEditing', isDragSource && 'isSource', isDragSource && canvas.cardDrag?.cardType && `is-${canvas.cardDrag.cardType}`, isDragSource && canvas.drag?.mode && `is-${canvas.drag.mode}`)} data-time-card-id={card.id} data-card-id={card.id} data-cw-card-id={card.id} data-cw-card-type="time" data-cw-day={card.day_date} data-cw-card-version={card.card_version} data-cw-time-value={card.time_value ?? ''} data-cw-pending={card.pending ? 'true' : 'false'}>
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
      {canEdit && <button type="button" className="timeDragHandle" title="Drag or use arrow keys to move" onKeyDown={event => moveFromHandle(event, canvas, "time", card.id, card.day_date, dayOptions)} data-drag-handle data-cw-draggable aria-label={`Drag time card ${knownTime ? timeText : 'with unavailable time'}`}><Icon name="grip" /></button>}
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
        /> : canEdit ? <button type="button" className="timeEditButton timeNodeStart" aria-label={`Edit start time for ${item?.title || 'time card'}`} onPointerDown={event => event.stopPropagation()} onClick={() => canvas.beginTimeEdit(card)}>{timeText}</button> : <span className="timeNodeStart" aria-label={knownTime ? undefined : 'Time unavailable'}>{timeText}</span>}
      </div>
    </div>
    {draft?.error && draft.status !== 'conflict' && <p id={`time-card-error-${card.id}`} className="timeCardSaveFeedback isError" role="alert">{draft.error}</p>}
    {saveState?.status === 'saving' && <p className="timeCardSaveFeedback" role="status">Saving time…</p>}
    {saveState?.status === 'saved' && <p className="timeCardSaveFeedback" role="status">Saved</p>}
    {saveState?.status === 'unknown' && <p className="timeCardSaveFeedback isError" role="alert">Connection lost. {saveState.message} <button type="button" onClick={() => canvas.retryTimeCard(card.id, saveState.operationId)}>Retry same save</button></p>}
    {saveState?.status === 'conflict' && draft?.status === 'conflict' && <div className="timeCardSaveFeedback isError" role="alert"><span>{saveState.message} Your time: {draft.value || '—'}.</span><button type="button" onClick={() => canvas.reapplyTimeConflict(card.id)}>Reapply my time</button><button type="button" onClick={() => canvas.discardTimeConflict(card.id)}>Use latest time</button></div>}
    {saveState?.status === 'rejected' && !timeEditing && !draft?.error && <p className="timeCardSaveFeedback isError" role="alert">{saveState.message}</p>}
    {card.issues?.map((issue, index) => <p className="cardAdvisoryIssue" role="note" key={`${issue.code}-${index}`}>{issue.label}</p>)}
  </div>
}

function moveFromHandle(event, canvas, type, id, date, dates) {
  if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
    event.preventDefault()
    void canvas.moveCardBy(type, id, event.key === 'ArrowUp' ? -1 : 1)
  } else if (event.altKey && (event.key === 'ArrowLeft' || event.key === 'ArrowRight')) {
    event.preventDefault()
    const next = dates[dates.indexOf(date) + (event.key === 'ArrowLeft' ? -1 : 1)]
    if (next) void canvas.moveCardToDate(type, id, next)
  }
}

function CanvasRow({ item, day, dayOptions, index, nextItem, view, actions, canvas, issues = [] }) {
  const [discussOpen, setDiscussOpen] = useState(false)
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
  const hideEvidence = (app.pendingCardOperations || []).some(operation =>
    ['queued', 'sending', 'acknowledged', 'unknown'].includes(operation.status))
    || Boolean(canvas.previewSnapshot || canvas.cardDrag)
  const evidence = workspaceActivityEvidence(app.workspaceSnapshot, item.activityCardId || item.id)
  const comments = view.comments[item.id] || []
  const history = view.changeHistory[item.id] || []

  return <div style={{ "--rank": index }} className={cx('canvasStop', 'is-independent-activity', isDragSource && 'isSource', isDragSource && canvas.cardDrag?.cardType && `is-${canvas.cardDrag.cardType}`, isDragSource && canvas.drag?.mode && `is-${canvas.drag.mode}`)}>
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
        {canEdit && <button type="button" className="dragHandle" title="Drag or use arrow keys to move" onKeyDown={event => moveFromHandle(event, canvas, "activity", item.activityCardId || item.id, item.dayDate, dayOptions)} data-drag-handle data-cw-draggable aria-label={`Drag activity ${item.title}`}><Icon name="grip" /></button>}
        <div className="canvasActivityBody">
          <div className="canvasTitleLine">
            <h3>{placeDisplayName(item.title)}</h3>
            <span>{category.label}</span>
          </div>
          {concisePlace(item.place, item.title) && <p className="canvasPlace" title={item.place}>{concisePlace(item.place, item.title)}</p>}
          {usefulLocalName(item) && <p className="canvasLocal">{usefulLocalName(item)}</p>}
          {evidence && evidence.route.state !== 'none' && <div style={{ visibility: hideEvidence ? 'hidden' : undefined }} aria-hidden={hideEvidence || undefined}><PlannerRouteNote route={evidence.route}/></div>}
          {protectedItem && <p className="canvasLock"><Icon name="lock" />{protectionLabel || 'Protected'}</p>}
          {canEdit && protectedItem && item.protection?.reason === 'majority_consensus' && <p className="canvasHint">Editing this activity will reset its current approvals.</p>}
          {canEdit && item.protection?.reason === 'actual_booking' && <p className="canvasHint">This changes the itinerary, not the external reservation.</p>}
          <div className="canvasActions">
            <ActivityApprovalControl item={item} app={app} />
            <button type="button" className="canvasAction" aria-expanded={discussOpen} aria-label={`Discuss ${item.title}`} title="Discuss" onClick={() => { setDiscussOpen(value => !value); if (view.commenting === item.id) actions.cancelCommentComposer() }}><Icon name="discuss" /><span className="canvasActionLabel">Discuss</span><i>{comments.length}</i></button>
            <button type="button" className="canvasAction" aria-label={`Ask Cadensy about ${item.title}`} title="Ask Cadensy" onClick={() => actions.openDrawer(item, 'ask', day)}><Icon name="spark" /><span className="canvasActionLabel">Ask Cadensy</span></button>
            {canManageBooking && <button type="button" className="canvasAction" aria-label={item.booked ? `Remove booked status for ${item.title}` : `Mark ${item.title} as booked`} title={item.booked ? 'Booked' : 'Mark booked'} disabled={app.loading.action} onClick={() => actions.toggleBooked(item)}><Icon name="book" /><span className="canvasActionLabel">{item.booked ? 'Booked' : 'Book'}</span></button>}
          </div>
          <details className="canvasDetails">
            <summary>Schedule details</summary>
            <div className="canvasFacts">
              <label>Date
                <input type="date" aria-label={`Date for ${item.title}`} value={item.dayDate || ''} min={app.trip?.preferredStartDate || undefined} max={app.trip?.preferredEndDate || undefined} disabled={!canEdit} onChange={event => canvas.onDateChange(item, event.target.value)} />
              </label>
            </div>
          </details>
          <details className="canvasDetails">
            <summary>Activity details</summary>
            {evidence && <div style={{ visibility: hideEvidence ? 'hidden' : undefined }} aria-hidden={hideEvidence || undefined}><ActivityEvidenceDetails embedded duration={evidence.duration} price={evidence.price}
              openingHours={evidence.openingHours}/></div>}
            {history.length > 0 && <div className="itemHistoryPanel"><strong>Change history</strong><ol>{history.map(change => <li key={change.id}><span>{originLabel(change.origin)}</span><p>{formatChangeSummary(change)}</p></li>)}</ol></div>}
            <div className="canvasActions">
              {index === 0 && <button type="button" className="canvasAction" onClick={() => actions.openAddStop(day, { position: 'before', beforeItem: item })}>Add stop before</button>}
              {nextItem && <button type="button" className="canvasAction" onClick={() => actions.openAddStop(day, { position: 'between', afterItem: item, beforeItem: nextItem })}>Add stop after</button>}
              {canEdit && <button type="button" className="canvasAction canvasRemove" title="Remove activity" onClick={() => canvas.requestRemove(item.id)}><Icon name="remove" />Remove activity</button>}
              {canRequestChange && <button type="button" className="canvasAction" title="Request change" onClick={() => canvas.openRequestChange(canvas.requestChangeItemId === item.id ? null : item.id)}><Icon name="discuss" />Request change</button>}
            </div>
          </details>
          {canvas.confirmRemoveId === item.id && <div className="canvasConfirm" role="group" aria-label="Confirm remove">
            <p>{item.booked ? 'This changes the itinerary, not the external reservation. The server may reject removing a booked activity.' : 'Remove this stop? The plan changes only if the server accepts it.'}</p>
            <button type="button" onClick={() => canvas.requestRemove(null)}>Keep</button>
            <button type="button" className="canvasRemove" onClick={() => canvas.confirmRemove(item)}>Remove stop</button>
          </div>}
          {canvas.requestChangeItemId === item.id && <RequestChangeComposer item={item} app={app} onClose={() => canvas.openRequestChange(null)} />}
          {discussOpen && <div className="publicThread">{comments.map((comment, commentIndex) => <div key={comment.id || `${item.id}-${commentIndex}`}><span>{comment.initials || comment.name?.slice(0, 2)?.toUpperCase()}</span><p><strong>{comment.name}</strong>{comment.text}</p></div>)}</div>}
          {discussOpen && view.commenting !== item.id && <button type="button" className="canvasTextButton" onClick={() => actions.toggleCommentComposer(item.id)}>Add group note</button>}
          {discussOpen && view.commenting === item.id && <div className="publicComposer"><label>Group note<textarea rows="2" value={view.commentDraft} onChange={event => actions.updateCommentDraft(event.target.value)} placeholder="The whole group can see this note." /></label>{view.commentError && <p className="formError">{view.commentError}</p>}<div><button type="button" onClick={actions.cancelCommentComposer}>Cancel</button><button type="button" disabled={app.loading.action || !view.commentDraft.trim()} onClick={() => actions.submitComment(item.id)}>{app.loading.action ? 'Posting…' : 'Post note'}</button></div></div>}
        </div>
      </article>
    </div>
    {issues.length > 0 && <details className="cardIssueDetails">
      <summary>Schedule advisory</summary>
      {issues.map((issue, index) => <p className="cardAdvisoryIssue" key={index}>{issue.label}</p>)}
    </details>}
  </div>
}

export default function ItineraryCanvas({ view, actions, canvas }) {
  const rootRef = useRef(null)
  const priorRectsRef = useRef(new Map())
  const geometryRef = useRef(null)
  const logicalTargetRef = useRef(null)
  const activeDragSourceRef = useRef(null)
  const touchGestureRef = useRef(null)
  const laneDays = independentWorkspaceLanes(view.days, view.app.renderedWorkspaceSnapshot || view.app.workspaceSnapshot)
  const previewDays = canvas.previewSnapshot ? independentWorkspaceLanes(view.days, canvas.previewSnapshot) : laneDays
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
      if (!(element instanceof Element) || registrations.has(element) || !element.matches('[data-cw-draggable]')) return
      const card = element.closest('[data-cw-card-id]')
      if (!card) return
      registrations.set(element, draggable({
        element,
        getInitialData: () => cardData(card),
        onGenerateDragPreview({ nativeSetDragImage }) { nativeSetDragImage(card.dataset.cwCardType === 'time' ? card.querySelector('.timeBlock') || card : card, 18, 18) },
      }))
    }
    const scan = node => {
      if (!(node instanceof Element)) return
      register(node)
      node.querySelectorAll('[data-cw-draggable]').forEach(register)
    }
    // Measure layout positions without the temporary transforms used by FLIP.
    const layoutBox = (node, origin) => {
      const box = node.getBoundingClientRect()
      const transform = getComputedStyle(node).transform
      const matrix = transform && transform !== 'none' ? new DOMMatrixReadOnly(transform) : null
      const dx = matrix?.m41 || 0
      const dy = matrix?.m42 || 0
      return { left: box.left - origin.left - dx, right: box.right - origin.left - dx,
        top: box.top - origin.top - dy, bottom: box.bottom - origin.top - dy }
    }
    const measureDay = (day, type, origin) => {
      const grid = day.querySelector('[data-independent-card-lanes]')
      if (!grid) return null // A collapsed day has no drop region.
      const box = layoutBox(grid, origin)
      const cards = [...grid.querySelectorAll(`[data-cw-card-type="${type}"]`)].map(card => ({
        id: card.dataset.cwCardId, ...layoutBox(card, origin),
      }))
      const empty = grid.querySelector(`[data-cw-drop-empty="${type}"]`)
      const placeholder = grid.querySelector(`[data-cw-drop-placeholder="${type}"]`)
      const placeholderBox = placeholder && layoutBox(placeholder, origin)
      // Only cards of the dragged type and explicit empty/preview slots accept
      // drops. A small desktop margin covers the gap between adjacent rows.
      const desktop = getComputedStyle(grid).gridTemplateColumns.split(' ').length === 2
      const regions = [
        ...cards.map(card => desktop ? { ...card, top: card.top - 5, bottom: card.bottom + 5 } : card),
        ...(empty ? [layoutBox(empty, origin)] : []),
        ...(placeholderBox ? [placeholderBox] : []),
      ]
      return { dayDate: day.dataset.cwDaySection, gridTop: box.top, regions, cards, placeholder: placeholderBox }
    }
    const capture = source => {
      const rect = root.getBoundingClientRect()
      animationsRef.current.forEach(animation => animation.cancel())
      animationsRef.current.clear()
      priorRectsRef.current = new Map([...root.querySelectorAll('[data-cw-card-id]')].map(node => {
        const box = node.getBoundingClientRect()
        return [node.dataset.cwCardId, { left: box.left - rect.left, top: box.top - rect.top }]
      }))
      const sourceNode = root.querySelector(`[data-cw-card-id="${CSS.escape(source.cardId)}"]`)
      root.style.setProperty('--source-height', `${sourceNode?.getBoundingClientRect().height || 0}px`)
      root.style.minHeight = `${rect.height}px`
      geometryRef.current = [...root.querySelectorAll('[data-cw-day-section]')]
        .map(day => measureDay(day, source.cardType, rect)).filter(Boolean)
      logicalTargetRef.current = null
    }
    const resolve = (source, x, y) => {
      const rect = root.getBoundingClientRect()
      const sourceNode = root.querySelector(`[data-cw-card-id="${CSS.escape(source.cardId)}"]`)
      const sourceBox = sourceNode?.getBoundingClientRect()
      // The preview can move the source under the pointer. Keep its placement
      // until the pointer leaves it, so the source cannot undo its own preview.
      if (logicalTargetRef.current && sourceBox && x >= sourceBox.left && x < sourceBox.right && y >= sourceBox.top && y < sourceBox.bottom) {
        return logicalTargetRef.current.target
      }
      const frozen = geometryRef.current || []
      const days = [...root.querySelectorAll('[data-cw-day-section]')].flatMap(day => {
        const original = frozen.find(entry => entry.dayDate === day.dataset.cwDaySection)
        const live = original && measureDay(day, source.cardType, rect)
        // Keep the captured hit areas available while the preview changes grid
        // rows. A short time card can otherwise move away from the pointer as
        // its taller activity row changes height.
        return live ? [{ ...original, regions: [...original.regions, ...live.regions], layoutGridTop: live.gridTop, layoutCards: live.cards, placeholder: live.placeholder }] : []
      })
      const next = logicalDropTarget({ days, source, x: x - rect.left, y: y - rect.top, previous: logicalTargetRef.current })
      const old = logicalTargetRef.current
      logicalTargetRef.current = next
      if (old?.dayDate !== next?.dayDate || old?.index !== next?.index) canvas.hoverCardTarget(next?.target || null)
      return next?.target || null
    }
    const cleanups = [
      dropTargetForElements({ element: root, canDrop: ({ source }) => Boolean(source.data.cardId) }),
      monitorForElements({
        onDragStart({ source }) {
          activeDragSourceRef.current = source.data
          capture(source.data)
          if (!canvas.beginCardDrag(source.data)) activeDragSourceRef.current = null
        },
        onDrag({ location, source }) {
          if (activeDragSourceRef.current) resolve(source.data, location.current.input.clientX, location.current.input.clientY)
        },
        onDrop({ location, source }) {
          const valid = location.current.dropTargets.some(target => target.element === root)
          const target = valid && activeDragSourceRef.current
            ? resolve(source.data, location.current.input.clientX, location.current.input.clientY) : null
          activeDragSourceRef.current = null
          root.style.minHeight = ''
          geometryRef.current = null
          logicalTargetRef.current = null
          void canvas.finishCardDrag(target, !valid)
        },
      }),
      autoScrollForElements({ element: document.documentElement }),
    ]
    scan(root)
    const observer = new MutationObserver(records => {
      for (const record of records) {
        record.removedNodes.forEach(node => {
          for (const [element, cleanup] of registrations) {
            if (!root.contains(element) && (node === element || node.contains?.(element))) {
              cleanup()
              registrations.delete(element)
            }
          }
        })
        record.addedNodes.forEach(scan)
      }
    })
    observer.observe(root, { childList: true, subtree: true })
    cleanups.push(() => observer.disconnect())

    // Pragmatic handles desktop/native drag. Cadensy's small touch adapter adds
    // long-press activation and edge scrolling, then uses the same semantic drop.
    const onTouchDown = event => {
      if (event.pointerType !== 'touch' || event.button !== 0) return
      const handle = event.target.closest?.('[data-cw-draggable]')
      const card = handle?.closest?.('[data-cw-card-id]')
      if (!card || card.dataset.cwPending === 'true') return
      const data = cardData(card)
      const touch = { pointerId: event.pointerId, x: event.clientX, y: event.clientY, data, started: false, timer: 0, frame: 0, lastTarget: null }
      touchGestureRef.current = touch
      try { root.setPointerCapture(event.pointerId) } catch {}
      touch.timer = window.setTimeout(() => {
        if (touchGestureRef.current !== touch) return
        capture(data)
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
      resolve(touch.data, event.clientX, event.clientY)
      if (touch.frame) return
      const autoScrollTouch = () => {
        touch.frame = 0
        if (touchGestureRef.current !== touch || !touch.started) return
        if (touch.y < 72) window.scrollBy(0, -10)
        else if (touch.y > window.innerHeight - 72) window.scrollBy(0, 10)
        resolve(touch.data, touch.x, touch.y)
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
        const target = resolve(touch.data, event.clientX, event.clientY)
        root.style.minHeight = ''
        void canvas.finishCardDrag(target, !target)
      }
      touchGestureRef.current = null
      try { root.releasePointerCapture(touch.pointerId) } catch {}
    }
    const onTouchCancel = event => {
      const touch = touchGestureRef.current
      if (!touch || (event.pointerId != null && touch.pointerId !== event.pointerId)) return
      window.clearTimeout(touch.timer)
      if (touch.frame) window.cancelAnimationFrame(touch.frame)
      root.style.minHeight = ''
      if (touch.started) canvas.cancelCardDrag()
      touchGestureRef.current = null
      try { root.releasePointerCapture(touch.pointerId) } catch {}
    }
    const onEscape = event => {
      if (event.key !== 'Escape' || !activeDragSourceRef.current) return
      activeDragSourceRef.current = null
      root.style.minHeight = ''
      geometryRef.current = null
      logicalTargetRef.current = null
      canvas.cancelCardDrag()
    }
    window.addEventListener('keydown', onEscape, true)
    root.addEventListener('pointerdown', onTouchDown, true)
    root.addEventListener('pointermove', onTouchMove, { capture: true, passive: false })
    root.addEventListener('pointerup', onTouchUp, true)
    root.addEventListener('pointercancel', onTouchCancel, true)
    cleanups.push(() => {
      window.removeEventListener('keydown', onEscape, true)
      root.style.minHeight = ''
      root.removeEventListener('pointerdown', onTouchDown, true)
      root.removeEventListener('pointermove', onTouchMove, true)
      root.removeEventListener('pointerup', onTouchUp, true)
      root.removeEventListener('pointercancel', onTouchCancel, true)
      const touch = touchGestureRef.current
      if (touch) {
        window.clearTimeout(touch.timer)
        if (touch.frame) window.cancelAnimationFrame(touch.frame)
        root.style.minHeight = ''
        if (touch.started) canvas.cancelCardDrag()
        try { root.releasePointerCapture(touch.pointerId) } catch {}
        touchGestureRef.current = null
      }
      if (activeDragSourceRef.current) canvas.cancelCardDrag()
      geometryRef.current = null
      logicalTargetRef.current = null
      registrations.forEach(cleanup => cleanup())
      registrations.clear()
    })
    return () => cleanups.reverse().forEach(cleanup => cleanup())
  }, [canvas.beginCardDrag, canvas.cancelCardDrag, canvas.finishCardDrag, canvas.hoverCardTarget])

  const animationsRef = useRef(new Map())
  useLayoutEffect(() => {
    const root = rootRef.current
    if (!root) return
    const animations = animationsRef.current
    const previous = priorRectsRef.current
    const visual = new Map()
    for (const [id, rect] of previous) {
      const node = root.querySelector(`[data-cw-card-id="${CSS.escape(id)}"]`)
      const transform = node && getComputedStyle(node).transform
      const matrix = transform && transform !== 'none' ? new DOMMatrixReadOnly(transform) : null
      visual.set(id, { left: rect.left + (matrix?.m41 || 0), top: rect.top + (matrix?.m42 || 0) })
    }
    animations.forEach(animation => animation.cancel())
    animations.clear()
    const rootRect = root.getBoundingClientRect()
    const current = new Map([...root.querySelectorAll('[data-cw-card-id]')].map(node => {
      const rect = node.getBoundingClientRect()
      return [node.dataset.cwCardId, { left: rect.left - rootRect.left, top: rect.top - rootRect.top, node }]
    }))
    if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      for (const [id, rect] of current) {
        const old = visual.get(id)
        if (!old) continue
        const dx = old.left - rect.left
        const dy = old.top - rect.top
        if (Math.abs(dx) < 1 && Math.abs(dy) < 1) continue
        const animation = rect.node.animate([
          { transform: `translate(${dx}px, ${dy}px)` },
          { transform: 'translate(0, 0)' },
        ], { duration: 150, easing: 'cubic-bezier(.2,.8,.2,1)' })
        animations.set(id, animation)
        animation.onfinish = () => { if (animations.get(id) === animation) animations.delete(id) }
      }
    }
    priorRectsRef.current = current
  }, [canvas.previewSnapshot, canvas.cardDrag?.target])

  useEffect(() => () => animationsRef.current.forEach(animation => animation.cancel()), [])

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
      const crossTarget = canvas.cardDrag?.target?.dayDate === day.dayDate && canvas.cardDrag?.dayDate !== day.dayDate
        ? canvas.cardDrag : null
      const targetCards = crossTarget?.cardType === 'time' ? day.timeCards : day.activityCards.map(entry => entry.card)
      const insertRank = crossTarget?.target.beforeCardId
        ? targetCards.findIndex(card => card.id === crossTarget.target.beforeCardId) : targetCards.length
      const previewDay = previewDays.find(entry => entry.dayDate === day.dayDate)
      const rankAt = (type, index) => {
        const card = type === 'time' ? day.timeCards[index] : day.activityCards[index]?.card
        const ordered = type === 'time' ? previewDay?.timeCards : previewDay?.activityCards.map(entry => entry.card)
        const rank = ordered?.findIndex(entry => entry.id === card?.id) ?? index
        const position = rank < 0 ? index : rank
        return position + (crossTarget?.cardType === type && position >= insertRank ? 1 : 0)
      }
      const dropDay = canvas.drag?.targetDayId === day.id
      return <section className={cx('accordionDay', 'canvasDay', `dayTone--${dayIndex % 4}`, open && 'open', dropDay && `drop-${canvas.drag.type}`)} key={day.id} data-cw-day-section={day.dayDate || ""}>
        <button type="button" className="accordionHead" data-day-head data-day-id={day.id} data-day-date={day.dayDate || ''} onClick={() => actions.toggleDay(day.id)} aria-expanded={open}>
          <span className="dayHeaderIndex"><small>Day</small><b>{day.label.replace(/[^0-9]/g, '') || (dayIndex + 1)}</b><em>{day.date}</em></span>
          <span className="dayHeaderMain"><h2>{day.title}</h2></span>
          <span className="dayHeaderStats"><b>{formatDayCardCounts(day.activityCards.length, day.timeCards.length)}</b></span>
          <i>{open ? '−' : '+'}</i>
        </button>
        {open && <div className="accordionBody"><div className="accordionInner">
          <div
            className={cx('dayCanvasViewport', day.empty && 'isEmptyDay')}
            data-day-viewport={day.id}
            data-day-id={day.id}
            data-day-date={day.dayDate || ''}
            onPointerDown={event => canvas.beginPointer(event, { kind: 'marquee', dayId: day.id })}
          >
            {day.issues.length > 0 && <div className="dayScheduleAdvisories">
              {[...new Set(day.issues.map(issue => issue.code))].map(code => {
                const matching = day.issues.filter(issue => issue.code === code)
                const count = new Set(matching.flatMap(issue => issue.affected_card_ids || [])).size
                const labels = {
                  schedule_overlap: 'Schedule conflict',
                  schedule_overlap_uncertain: 'Possible overlap · duration unknown',
                  activity_without_time: 'Activity without time',
                  time_without_activity: 'Time without activity',
                  duplicate_time_value: 'Duplicate time',
                }
                return <details key={code}><summary>{labels[code] || 'Schedule advisory'} · {count} affected</summary>
                  <ul>{matching.map((issue, index) => <li key={index}>{(issue.affected_card_ids || []).map(id => {
                    const activity = day.activityCards.find(entry => entry.card.id === id)
                    const time = day.timeCards.find(card => card.id === id)
                    return activity?.item?.title || (time?.time_value != null ? timeInputFromHour(time.time_value) : 'Time unavailable')
                  }).join(' · ')}</li>)}</ul>
                </details>
              })}
            </div>}
            <div className="independentCardLanes" data-independent-card-lanes>
              <section className="timeCardLane" aria-label={`Time cards for ${day.label}`} data-cw-lane data-cw-type="time" data-cw-day={day.dayDate || ''}>
                <span className="independentLaneLabel">Time cards</span>
                {day.timeCards.map(card => <TimeCardLaneItem key={card.id} card={card} day={day} dayOptions={dayOptions} canvas={canvas} index={rankAt("time", day.timeCards.indexOf(card))} />)}
                {crossTarget?.cardType === 'time' && <div className="crossDayPlaceholder" data-cw-drop-placeholder="time" style={{ "--rank": insertRank }} aria-hidden="true" />}
                {day.timeCards.length === 0 && crossTarget?.cardType !== 'time' && <div className="canvasEmptyDay" data-cw-drop-empty="time"><p>No time cards on this day.</p></div>}
              </section>
              <section className="activityCardLane" aria-label={`Activity cards for ${day.label}`} data-cw-lane data-cw-type="activity" data-cw-day={day.dayDate || ''}>
                <span className="independentLaneLabel">Activities</span>
                {crossTarget?.cardType === 'activity' && <div className="crossDayPlaceholder isActivity" data-cw-drop-placeholder="activity" style={{ "--rank": insertRank }} aria-hidden="true" />}
                {day.activityCards.length === 0 && crossTarget?.cardType !== 'activity' && <div className="canvasEmptyDay" data-cw-drop-empty="activity"><p>No activity cards on this day.</p><button type="button" onClick={() => actions.openAddStop(day, { position: 'empty' })}><Icon name="add" />Add stop</button></div>}
                {day.activityCards.map(({ card, item, issues = [] }, index) => <CanvasRow key={card.id} item={item} day={day} dayOptions={dayOptions} index={rankAt("activity", index)} nextItem={day.activityCards[index + 1]?.item} view={view} actions={actions} canvas={canvas} issues={issues} />)}
              </section>
            </div>
            {day.activityCards.length > 0 && <div className="canvasConnector">
              <button type="button" onClick={() => actions.openAddStop(day, { position: 'after', afterItem: day.activityCards.at(-1).item })}><Icon name="add" />Add stop</button>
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
