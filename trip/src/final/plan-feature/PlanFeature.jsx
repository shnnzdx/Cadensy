import { initialPlanningSurface } from './generationPresentation.js'
import GenerationExperience from './GenerationExperience.jsx'
import { WorkspaceAttention } from './PlannerEvidence.jsx'
import { workspaceAttentionIssues } from './plannerWorkspaceEvidence.js'
import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useTripApp } from '../TripAppState.jsx'
import { generationDisclosureText, generationRequestErrorText } from '../tripContextClientError.js'
import TripMap from '../TripMap.jsx'
import { resolveTripCover, tripCoverImageUrlForVariant } from '../trip-cover.js'
import { serializeWorkspaceRoute } from '../../../../shared/trip-navigation-route/index.js'
import { useAssistantChangeRequestFlow } from './useAssistantChangeRequestFlow.js'
import { usePlanInteractionRuntime } from './usePlanInteractionRuntime.js'
import FinalPlanApprovalPanel from './FinalPlanApprovalPanel.jsx'
import ItineraryCanvas from './ItineraryCanvas.jsx'
import OfflineChangeSummaryBanner from './OfflineChangeSummaryBanner.jsx'
import RequestChangeComposer from './RequestChangeComposer.jsx'
import { classifyConversationSuggestionPresentation } from './a2CollaborationContract.js'
import {
  DEFAULT_ADD_DURATION_MIN,
  manualAddRequestBody,
  pendingWriteForWorkspace,
  replacementPatch,
  replaceOperation,
  seedWorkspaceAttempt,
  suggestedAddStartHour,
  syncLocalAttemptWithPending,
  timeInputFromHour,
} from './directEditContract.js'
import './itinerary-canvas.css'
import { addStopWarningText } from '../tripContextClientError.js'
import { selectDisplayedTrip } from '../route-trip-selection.js'
import { createActivityCardOperation, createTimeCardOperation } from './cardOperationContract.js'

const visibleStatus = status => ['Booked', 'Updated'].includes(status) ? status : ''
const statusTone = status => status === 'Booked' ? 'purple' : status === 'Updated' ? 'green' : 'blue'
const cx = (...classes) => classes.filter(Boolean).join(' ')
const tripHref = (tripId, section) => serializeWorkspaceRoute({ kind: 'trip', tripId, section })

const placeDisplayName = value => ({
  'charlemagne et ses leudes': 'Charlemagne Monument',
}[value?.trim().toLowerCase()] || value)

const usesOnlyLatinLetters = value => {
  const letters = Array.from(value || '').filter(character => /\p{Letter}/u.test(character))
  return letters.length > 0 && letters.every(character => /\p{Script=Latin}/u.test(character))
}

const usefulLocalName = item => {
  const local = item.localTitle?.trim()
  const english = placeDisplayName(item.title)?.trim()
  if (!local || !english || local.toLocaleLowerCase() === english.toLocaleLowerCase()) return null
  return usesOnlyLatinLetters(local) ? null : local
}

const landmarkAnchor = value => {
  const displayed = placeDisplayName(value)
  if (/notre[- ]dame/i.test(displayed)) return 'Notre-Dame'
  return displayed
}

const compactAddress = (value, title, destination, localTitle) => {
  if (!value) return 'Location unavailable'
  const destinationParts = (destination || '').split(',').map(part => part.trim().toLowerCase()).filter(Boolean)
  const city = destinationParts[0] || ''
  const country = destinationParts[destinationParts.length - 1] || ''
  const parts = value.split(',').map(part => part.trim()).filter(Boolean)
  if ([title, localTitle].filter(Boolean).some(name => parts[0]?.toLowerCase() === name.toLowerCase())) parts.shift()
  const inferredCountry = destinationParts.length === 1 && parts.length >= 3
    ? parts[parts.length - 1].toLowerCase()
    : ''
  const conciseParts = parts.filter(part => {
    const normalized = part.toLowerCase()
    return normalized !== city
      && normalized !== country
      && normalized !== inferredCountry
      && !/\b(?:\d{4,6}|\d{3}-\d{4})\b/.test(normalized)
  })
  return conciseParts.slice(0, 2).join(', ') || value
}

const dayDisplayTitle = (day, destination) => {
  if (!day.items.length) return 'Open day'
  const tags = new Set(day.items.flatMap(item => item.tags || []))
  const city = (destination || '').split(',')[0].trim().replace(/\b\w/g, letter => letter.toUpperCase())
  const englishItems = day.items.filter(item => usesOnlyLatinLetters(placeDisplayName(item.title)))
  const titleText = englishItems.map(item => item.title).join(' ')
  const historicItem = englishItems.find(item => /notre[- ]dame|charlemagne|crypt|cathedral|monument|temple|shrine|church|castle|palace|heritage/i.test(item.title))
  const anchor = landmarkAnchor(historicItem?.title || englishItems.find(item => !item.tags?.includes('catering'))?.title)
  const hasWaterfront = tags.has('aquarium') || tags.has('water') || tags.has('marina')
  const hasArts = tags.has('museum') || tags.has('culture')
  if (hasWaterfront && hasArts) return city ? `${city} Waterfront & Arts` : 'Waterfront & Arts'
  if (hasWaterfront) return city ? `${city} Waterfront` : 'Waterfront'
  let theme = city ? `${city} Highlights` : 'City Highlights'
  if (tags.has('heritage') || tags.has('religion') || tags.has('sights') || /notre[- ]dame|charlemagne|crypt|cathedral|monument|temple|shrine|church|castle|palace|heritage/i.test(titleText)) theme = city ? `Historic ${city}` : 'Historic Quarter'
  else if (tags.has('museum') || tags.has('culture')) theme = 'Arts & Culture'
  else if (tags.has('park') || tags.has('garden') || tags.has('natural')) theme = 'Parks & Gardens'
  else if (day.items.filter(item => item.tags?.includes('catering')).length >= 2) theme = city ? `${city} Local Flavors` : 'Local Flavors'
  if (theme.endsWith('Local Flavors')) return theme
  return anchor ? `${anchor} & ${theme}` : theme
}

const formatChangeDay = value => value
  ? new Date(`${value}T00:00:00`).toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' })
  : null

const formatPlanHour = value => {
  if (value === null || value === undefined || value === '') return '—'
  const numeric = Number(value)
  const whole = Math.floor(numeric)
  const minutes = Math.round((numeric - whole) * 60)
  const suffix = whole >= 12 ? 'PM' : 'AM'
  return `${whole % 12 || 12}:${String(minutes).padStart(2, '0')} ${suffix}`
}

const formatPlanEndHour = item => {
  if (item?.startHour === null || item?.startHour === undefined || !item?.durationMin) return null
  return formatPlanHour(Number(item.startHour) + Number(item.durationMin) / 60)
}


const addStopHelper = context => {
  if (context?.position === 'empty') return 'Add the first activity on this day. The plan changes only if the server accepts it.'
  if (context?.position === 'before') return 'Add a stop before the first activity. You can change the time if it overlaps.'
  if (context?.position === 'after') return 'Add a stop after the last activity. You can change the time if it overlaps.'
  return 'Add a stop at this place in the day. You can change the time if it overlaps.'
}

const addStopPositionLabel = context => {
  if (context?.position === 'empty') return 'Empty day'
  if (context?.position === 'before') return 'Before first stop'
  if (context?.position === 'after') return 'After last stop'
  return 'Between stops'
}

const coordsFor = item => {
  if (!Array.isArray(item?.coords) || item.coords.length < 2) return null
  const [lat, lng] = item.coords.map(Number)
  return Number.isFinite(lat) && Number.isFinite(lng) ? { lat, lng } : null
}

const straightLineMiles = (from, to) => {
  const start = coordsFor(from)
  const end = coordsFor(to)
  if (!start || !end) return null
  const radiusMiles = 3958.8
  const toRad = degrees => degrees * Math.PI / 180
  const dLat = toRad(end.lat - start.lat)
  const dLng = toRad(end.lng - start.lng)
  const a = Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(start.lat)) * Math.cos(toRad(end.lat)) *
    Math.sin(dLng / 2) ** 2
  return radiusMiles * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a))
}

const formatStraightLineDistance = (from, to) => {
  const miles = straightLineMiles(from, to)
  if (miles === null) return 'Distance unavailable'
  if (miles < 0.1) return 'About 0.1 mi to next stop'
  return `About ${miles.toFixed(miles < 10 ? 1 : 0)} mi to next stop`
}

function AddStopDialog({ context, app, onClose }) {
  const [title, setTitle] = useState('')
  const [dayDate, setDayDate] = useState('')
  const [startHour, setStartHour] = useState('')
  const [saving, setSaving] = useState(false)
  const [warning, setWarning] = useState('')
  const [attempt, setAttempt] = useState(null)
  const scopeKey = `${app.hasAccountSession ? 'account' : 'membership'}:${app.membershipId || ''}:${app.activeTripId || ''}:${app.planId || ''}`
  const currentScopeRef = useRef(scopeKey)
  currentScopeRef.current = scopeKey
  const locked = Boolean(attempt)
  const requestBody = manualAddRequestBody({
    title,
    dayDate,
    startHour,
    durationMin: DEFAULT_ADD_DURATION_MIN,
  })

  useEffect(() => {
    const pending = attempt?.id && app.pendingCardOperations?.find(entry => entry.id === attempt.id)
    if (pending?.status === 'unknown') {
      setAttempt(current => current?.id === pending.id ? { ...current, status: 'unknown' } : current)
      setWarning('The result is unknown. Retry sends the same operation key.')
    } else if (pending?.status === 'conflicted') {
      setAttempt(current => current?.id === pending.id ? { ...current, status: 'conflicted' } : current)
      setWarning(pending.failure?.message || 'The plan changed. Refresh before adding again.')
    }
  }, [app.pendingCardOperations, attempt?.id])

  useEffect(() => {
    if (!context) return
    setDayDate(context.dayDate || context.day?.dayDate || '')
    setStartHour(timeInputFromHour(suggestedAddStartHour({
      position: context.position,
      afterItem: context.afterItem,
      beforeItem: context.beforeItem,
      durationMin: DEFAULT_ADD_DURATION_MIN,
    })))
    setWarning('')
  }, [context?.dayDate, context?.day?.dayDate, context?.position, context?.afterItem?.id, context?.beforeItem?.id])

  useEffect(() => {
    setSaving(false)
    setWarning('')
    setAttempt(null)
  }, [scopeKey])

  if (!context) return null

  const add = async event => {
    event.preventDefault()
    if (!requestBody || saving) return
    setSaving(true)
    setWarning('')
    const actionScope = currentScopeRef.current
    const stillCurrent = () => currentScopeRef.current === actionScope
    try {
      if (attempt?.status === 'unknown' && attempt.id) {
        const result = await app.retryCardOperation?.(attempt.id)
        if (!stillCurrent()) return
        if (result?.outcome === 'acknowledged') {
          app.notify(`${requestBody.title} added to the plan`)
          onClose()
        } else setWarning(result?.failure?.message || 'The add result is still unknown.')
        return
      }
      const beforeActivityId = context.beforeItem?.activityCardId || context.beforeItem?.id || null
      const beforeTimeCardId = beforeActivityId
        ? app.workspaceSnapshot?.projection?.find(row => row.activity_card_id === beforeActivityId)?.time_card_id || null
        : null
      const hour = Number(requestBody.start_hour)
      const operations = [
        createActivityCardOperation({ dayDate: requestBody.day_date, title: requestBody.title, place: requestBody.title, beforeCardId: beforeActivityId }),
        createTimeCardOperation({ dayDate: requestBody.day_date, timeValue: hour, beforeCardId: beforeTimeCardId }),
      ]
      const submitted = app.submitCardOperations?.(operations, { resources: [`activity-lane:${requestBody.day_date}`, `time-lane:${requestBody.day_date}`] })
      if (!submitted?.result) throw new Error('The new cards could not be queued.')
      setAttempt({ id: submitted.id, status: 'sending' })
      const result = await submitted.result
      if (!stillCurrent()) return
      if (result?.outcome === 'acknowledged') {
        app.notify(`${requestBody.title} added to the plan`)
        onClose()
      } else if (result?.outcome === 'unknown') {
        setWarning(result.failure?.message || 'The result is unknown. Retry sends the same operation key.')
      } else {
        setAttempt(null)
        setWarning(result?.failure?.message || 'Could not add these cards.')
      }
    } catch (error) {
      if (stillCurrent()) setWarning(error.message || addStopWarningText(error) || 'Could not add this stop.')
    } finally {
      if (stillCurrent()) setSaving(false)
    }
  }

  return <div className="addStopOverlay" role="presentation" onMouseDown={event => event.target === event.currentTarget && onClose()}>
    <form className="addStopDialog" onSubmit={add} role="dialog" aria-modal="true" aria-labelledby="add-stop-title" aria-describedby="add-stop-helper">
      <div className="addStopDialogHead"><div><span className="eyebrow">Add to itinerary</span><h2 id="add-stop-title">Add a stop</h2><p id="add-stop-helper">{addStopHelper(context)}</p></div><button type="button" className="addStopClose" aria-label="Close" onClick={onClose}>×</button></div>
      <label className="addStopField">What would you like to add?<input autoFocus value={title} disabled={locked} onChange={event => { setTitle(event.target.value); setWarning('') }} placeholder="Museum, cafe, walk..." /></label>
      <div className="addStopFacts">
        <label className="addStopField">Date
          <input type="date" value={dayDate} min={app.trip?.preferredStartDate || undefined} max={app.trip?.preferredEndDate || undefined} disabled={locked} onChange={event => { setDayDate(event.target.value); setWarning('') }} />
        </label>
        <label className="addStopField">Start time
          <input type="time" step="900" value={startHour} disabled={locked} onChange={event => { setStartHour(event.target.value); setWarning('') }} />
        </label>
      </div>
      <div className="addStopPosition"><span>{addStopPositionLabel(context)}</span><strong>{context.afterItem?.title || context.beforeItem?.title || context.day?.title || 'Open day'}</strong><small>{formatChangeDay(dayDate) || context.day?.label}</small></div>
      <p className="addStopTimeHint">These values are a starting point. If the time overlaps another stop, the plan stays as it is and you can adjust.</p>
      {warning && <p className="addStopWarning" role="alert">{warning}</p>}
      <div className="addStopActions"><button type="button" className="btn btnGhost" onClick={onClose}>Cancel</button><button type="submit" className="btn" disabled={!requestBody || saving}>{saving ? 'Adding...' : (locked ? 'Retry same add' : 'Add to plan')}</button></div>
    </form>
  </div>
}

const totalRouteMiles = items => items.reduce((total, item, index) => {
  if (index === items.length - 1) return total
  return total + (straightLineMiles(item, items[index + 1]) || 0)
}, 0)

const fieldLabels = {
  title: 'Title',
  place: 'Place',
  start_hour: 'Time',
  day_date: 'Date',
  duration_min: 'Duration',
  price_per_person: 'Price',
  settledness: 'Status',
}

const formatPatchValue = (key, value) => {
  if (key === 'start_hour') return formatPlanHour(value)
  if (key === 'day_date') return formatChangeDay(value) || value
  if (key === 'duration_min') return `${value} min`
  if (value === null || value === undefined || value === '') return '—'
  return String(value)
}

const formatChangeSummary = change => {
  const entries = Object.entries(change.patch || {})
    .filter(([key]) => !['lat', 'lng', 'photo_url'].includes(key))
  if (!entries.length) return 'Recorded the decision without changing visible fields.'
  return entries
    .map(([key, value]) => `${fieldLabels[key] || key}: ${formatPatchValue(key, value)}`)
    .join(' · ')
}

const formatChangeTime = value => {
  if (!value) return ''
  return new Date(value).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
}

const originLabel = origin => ({
  notice: 'Direct change',
  direct_edit: 'Direct edit',
  round: 'Itinerary update',
  reopen_round: 'Itinerary update',
  confirm: 'Confirmed change',
  booking: 'Booking status',
  organizer_resolution: 'Organizer resolution',
}[origin] || origin || 'Change')

function Badge({ children, tone = 'neutral' }) {
  return <span className={`badge badge-${tone}`}>{children}</span>
}

function Button({ children, secondary, ghost, className, ...props }) {
  return <button className={cx('btn', secondary && 'btnSecondary', ghost && 'btnGhost', className)} {...props}>{children}</button>
}

function usePlanCurrentTrip() {
  const { tripId } = useParams()
  const app = useTripApp()
  return selectDisplayedTrip({
    routeTripId: tripId,
    trips: app.trips,
    activeTrip: app.trip || null,
    tripSummaries: app.tripSummaries,
  })
}

const tripCityLabel = currentTrip => (currentTrip?.destination || 'Destination not set').split(',')[0].trim() || currentTrip?.destination || 'Destination not set'

function PlanCoverMasthead({ currentTrip }) {
  const cover = resolveTripCover(currentTrip || {})
  const imageUrl = tripCoverImageUrlForVariant(cover.imageUrl, 'featured')
  const label = cover.label || `${currentTrip.destination || 'Trip'} cover`
  return <section className={cx('planCoverMasthead', imageUrl && 'hasImage')} aria-label={label}>
    {imageUrl && <img className="planCoverImage" src={imageUrl} alt="" loading="eager" />}
    <div className="planCoverOverlay" aria-hidden="true"/>
    {cover.attribution && <small className="planCoverAttribution">Photo by <a href={cover.attribution.photographerUrl} target="_blank" rel="noreferrer">{cover.attribution.name}</a> on <a href={cover.attribution.sourceUrl} target="_blank" rel="noreferrer">Unsplash</a></small>}
  </section>
}

const categoryPresentation = item => {
  if (item.isMeal) return { label: (item.mealType || 'meal').toUpperCase(), icon: 'utensils' }
  const text = `${item.title || ''} ${item.place || ''} ${(item.tags || []).join(' ')}`.toLowerCase()
  if (/aquarium|seabed/.test(text)) return { label: 'Aquarium', icon: 'wave' }
  if (/water|river|waterfront|marina/.test(text)) return { label: 'Attraction', icon: 'wave' }
  if (/museum/.test(text)) return { label: 'Museum', icon: 'museum' }
  if (/park|garden|arboretum|botanic|nature|leaf/.test(text)) return { label: 'Park / Garden', icon: 'leaf' }
  if (/gallery|art/.test(text)) return { label: 'Art / Gallery', icon: 'gallery' }
  if (/historic|history|heritage|monument|memorial|landmark|cathedral|church|temple|palace|castle|shrine/.test(text)) return { label: 'Historic Site', icon: 'landmark' }
  if (/tourism|attraction|sights|viewpoint|zoo|planetarium/.test(text)) return { label: 'Attraction', icon: 'landmark' }
  return { label: 'Place', icon: 'pin' }
}

function CategoryGlyph({ icon }) {
  if (icon === 'utensils') return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 3v7M4.8 3v7M9.2 3v7M4.8 10h4.4M7 10v11M16.5 3v18M14 3h5v8.5a2.5 2.5 0 0 1-2.5 2.5"/></svg>
  if (icon === 'museum') return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 9h16M5 20h14M6 9l6-4 6 4M7 10v8M12 10v8M17 10v8"/></svg>
  if (icon === 'leaf') return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 19c9 0 14-5 14-14-9 0-14 5-14 14Z"/><path d="M5 19c3-5 7-8 14-14"/></svg>
  if (icon === 'gallery') return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h16v14H4z"/><path d="m7 16 3.5-4 2.5 3 2-2.2 2.5 3.2"/><circle cx="9" cy="9" r="1.2"/></svg>
  if (icon === 'wave') return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 15c2.2 0 2.2-2 4.4-2s2.2 2 4.4 2 2.2-2 4.4-2 2.2 2 4.4 2"/><path d="M3 19c2.2 0 2.2-2 4.4-2s2.2 2 4.4 2 2.2-2 4.4-2 2.2 2 4.4 2"/></svg>
  if (icon === 'landmark') return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 21h14M7 18h10M8 10v8M12 10v8M16 10v8M4 9h16l-8-5Z"/></svg>
  return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 21s6-5.4 6-11a6 6 0 1 0-12 0c0 5.6 6 11 6 11Z"/><circle cx="12" cy="10" r="2"/></svg>
}

function StopCategoryIcon({ item }) {
  const presentation = categoryPresentation(item)
  return <div className={cx('stopCategoryIcon', item.isMeal && 'mealCategoryIcon')} aria-hidden="true"><CategoryGlyph icon={presentation.icon}/></div>
}

function NewTripPlan({ currentTrip }) {
  const app = useTripApp()
  const [progress, setProgress] = useState(null)
  const [generateError, setGenerateError] = useState('')
  const [generationActionPending, setGenerationActionPending] = useState(false)
  const [startingGeneration, setStartingGeneration] = useState(false)
  const [blockedReason, setBlockedReason] = useState('')
  const [blockedCode, setBlockedCode] = useState('')
  const isOrganizer = app.currentUser.role === 'organizer'
  const onboarding = currentTrip.onboarding || {}
  const organizerPreferenceStatus = currentTrip.organizerPreference?.status || onboarding.organizer_preference?.status

  useEffect(() => {
    let cancelled = false
    app.loadMembers()
      .then(data => {
        if (cancelled) return
        const members = data.members || []
        setProgress({
          total: data.total ?? members.length,
          submitted: data.submitted ?? members.filter(member => member.preferences_submitted).length,
          meSubmitted: Boolean(members.find(member => member.is_me)?.preferences_submitted),
        })
      })
      .catch(() => {
        if (!cancelled) setProgress({ total: currentTrip.people || 1, submitted: 0, meSubmitted: false })
      })
    return () => { cancelled = true }
  }, [app.loadMembers, currentTrip.people])

  const total = Math.max(1, progress?.total || currentTrip.people || 1)
  const submitted = Math.min(total, progress?.submitted || 0)
  const missing = Math.max(0, total - submitted)
  const meSubmitted = Boolean(progress?.meSubmitted) || (isOrganizer && organizerPreferenceStatus === 'complete')
  const generation = app.generationRun
  const canGenerate = isOrganizer && meSubmitted && !app.loading.action && !generation
  const generationAction = async action => {
    if (generationActionPending) return
    setGenerationActionPending(true)
    try {
      setGenerateError('')
      await action()
    } catch (err) {
      setGenerateError(generationRequestErrorText(err))
    } finally {
      setGenerationActionPending(false)
    }
  }
  const progressText = `${submitted} of ${total} people have shared what they need.`
  const visibleBlockedReason = blockedReason || app.planBlockedReason || ''
  const visibleBlockedCode = blockedCode || (
    visibleBlockedReason.toLowerCase().includes('no usable places')
      ? 'NO_PLACE_CANDIDATES'
      : visibleBlockedReason.toLowerCase().includes('destination')
        ? 'DESTINATION_NOT_FOUND'
        : visibleBlockedReason ? 'CONSTRAINTS_BLOCKED' : ''
  )
  const generationBlocked = Boolean(visibleBlockedReason)
  const destinationBlocked = visibleBlockedCode === 'DESTINATION_NOT_FOUND'
  const placesBlocked = visibleBlockedCode === 'NO_PLACE_CANDIDATES'
  const budgetBlocked = visibleBlockedReason.toLowerCase().includes('budget')
  const dateBlocked = visibleBlockedReason.toLowerCase().startsWith('trip dates are missing or invalid')
  const blockedHelp = destinationBlocked
    ? 'Check the destination name and try again.'
    : placesBlocked
      ? 'Try again when place data is available for this destination.'
      : budgetBlocked
        ? 'Raise the maximum budget, remove the budget ceiling, or choose cheaper places.'
        : dateBlocked
          ? 'Set a valid trip date range, then try generating again.'
          : 'Review the required constraints and available places, then try generating again.'
  const headline = generationBlocked
    ? destinationBlocked
      ? "We couldn't find this destination"
      : placesBlocked
        ? "We couldn't find usable places for this destination"
        : 'The requirements blocked this itinerary'
    : isOrganizer
      ? meSubmitted ? 'Ready to generate' : 'Share your preferences first'
      : meSubmitted ? 'You are ready' : 'Share your preferences first'
  const body = generationBlocked
    ? 'Cadensy could not build a valid plan from the current requirements.'
    : isOrganizer
      ? meSubmitted
        ? missing > 0
          ? `${progressText} You can generate now, but missing hard requirements will not be checked.`
          : 'Everyone has shared preferences. You can generate the first itinerary.'
        : 'Your own requirements need to be included before Cadensy creates the group plan.'
      : meSubmitted
        ? 'Your preferences are saved. The organizer will generate the itinerary when the group is ready.'
        : 'Add your preferences so the organizer can generate a plan that checks your requirements.'
  const statusLabel = generationBlocked ? 'Blocked' : missing === 0 ? 'Ready' : `${missing} waiting`
  const primaryAction = isOrganizer
    ? meSubmitted
      ? { kind: 'generate', label: app.loading.action ? 'Generating...' : 'Generate itinerary' }
      : { kind: 'preferences', label: 'Fill my preferences' }
    : { kind: 'preferences', label: meSubmitted ? 'Review preferences' : 'Fill my preferences' }

  const generate = async () => {
    setStartingGeneration(true)
    setGenerateError('')
    setBlockedReason('')
    setBlockedCode('')
    try {
      const result = await app.generatePlan()
      if (!result || result.run_id) return
      if (result.status === 'blocked') {
        setBlockedReason(result.blocked_reason || 'The required budget limit is too low for the available places.')
        setBlockedCode(result.blocked_code || '')
        return
      }
      app.notify('Itinerary generated')
    } catch (err) {
      setGenerateError(generationRequestErrorText(err))
    } finally {
      setStartingGeneration(false)
    }
  }

  if (generation || startingGeneration) return <GenerationExperience
    trip={currentTrip} run={generation} starting={startingGeneration} actionPending={generationActionPending}
    error={generateError}
    onCancel={isOrganizer ? () => generationAction(app.cancelGeneration) : undefined}
    onRetry={isOrganizer ? () => generationAction(app.retryGeneration) : undefined}
    onRefresh={() => generationAction(async () => {
      const result = await app.refreshPlanRecovery()
      if (!result.ok) setGenerateError('The saved itinerary is not available yet. Check again in a moment.')
    })}
  />

  return <>
    <div className="pageHeading setupPageHeading compactSetupHeading">
      <div>
        <span className="eyebrow">Current Plan</span>
        <h1>{currentTrip.name || 'Untitled trip'}</h1>
        <p>No itinerary yet</p>
      </div>
    </div>
    <section className="setupCompactPanel">
      <div className="setupCompactTop">
        <div>
          <Badge tone={generationBlocked ? 'orange' : missing === 0 ? 'green' : 'blue'}>{isOrganizer ? 'Organizer step' : 'Waiting for organizer'}</Badge>
          <h2>{headline}</h2>
          <p>{submitted} of {total} preferences in</p>
        </div>
        <span className={cx('setupCompactCount', missing === 0 && !generationBlocked && 'done', generationBlocked && 'blocked')}>{statusLabel}</span>
      </div>

      <p className="compactLead">{body}</p>

      <div className="compactActionRow">
        {primaryAction.kind === 'generate'
          ? <Button disabled={!canGenerate} onClick={generate}>{primaryAction.label}</Button>
          : <Link className="btn" to={tripHref(currentTrip.id, 'preferences')}>{primaryAction.label}</Link>}
        {primaryAction.kind === 'generate' && <Link className="btn btnSecondary" to={tripHref(currentTrip.id, 'preferences')}>Edit preferences</Link>}
        {isOrganizer && <Link className="btn btnSecondary" to={tripHref(currentTrip.id, 'invite')}>Invite people</Link>}
        {isOrganizer && meSubmitted && <Link className="btn btnSecondary" to={tripHref(currentTrip.id, 'members')}>Check members</Link>}
      </div>

      {isOrganizer && !meSubmitted && <p className="compactHint">Only the organizer can generate the first itinerary, but your preferences must be in first.</p>}
      {(visibleBlockedReason || generateError) && <div className="setupError compactError">
        {visibleBlockedReason && <><strong>{visibleBlockedReason}</strong><p>{blockedHelp}</p></>}
        {generateError && <p className="formError">{generateError}</p>}
      </div>}
    </section>
  </>
}

function PlanChatBubble({ from, children }) {
  const app = useTripApp()
  const currentUser = app.currentUser
  const isUser = from === 'you'
  return <div className={cx('chatBubbleRow', isUser && 'mine')}>
    {!isUser && <span className="chatAvatar tripSync">C</span>}
    <div className={cx('drawerMessage', isUser ? 'mine' : 'assistant')}><strong>{isUser ? 'You' : 'Cadensy'}</strong><p>{children}</p></div>
    {isUser && <span className="chatAvatar user">{currentUser.initials}</span>}
  </div>
}

function ChangeConfirmCard({ message, proposedChange, currentItem, showRecognizedItem, onApply, onReviewAlternatives, onRevise, onDismiss }) {
  const app = useTripApp()
  const [requestingChange, setRequestingChange] = useState(false)
  const verdict = proposedChange.verdict
  const patch = proposedChange.patch || {}
  const before = {
    title: currentItem?.title || proposedChange.item_title,
    place: currentItem?.place || '',
    time: currentItem?.time || formatPlanHour(currentItem?.startHour),
    day: formatChangeDay(currentItem?.dayDate),
  }
  const after = {
    title: patch.title || before.title,
    place: patch.place || before.place,
    time: patch.start_hour !== undefined ? formatPlanHour(patch.start_hour) : before.time,
    day: formatChangeDay(patch.day_date || currentItem?.dayDate),
  }
  const isRemoval = patch.remove === true
  const presentation = classifyConversationSuggestionPresentation({
    verdict,
    item: currentItem,
    hasAlternatives: (message.candidateOptions || []).length > 0,
    isRemoval,
  })
  const changedField = isRemoval
    ? { label: 'Remove', before: before.title, after: 'Removed from itinerary' }
    : patch.start_hour !== undefined
    ? { label: 'Time', before: before.time, after: after.time }
    : patch.day_date
      ? { label: 'Day', before: before.day || 'Current day', after: after.day || 'Proposed day' }
      : patch.title
        ? { label: 'Activity', before: before.title, after: after.title }
        : patch.place
          ? { label: 'Place', before: before.place || before.title, after: after.place || after.title }
          : { label: 'Change', before: before.time, after: after.time }

  return <div className={cx('changeConfirmCard', message.applied && 'done')}>
    {showRecognizedItem && <div className="recognizedItem"><span>Cadensy matched this to</span><strong>{proposedChange.item_title}</strong></div>}
    <div className="changeConfirmHead">
      <div><span>{changedField.label} change</span><h3>{proposedChange.item_title}</h3>{before.place && <p>{before.place}</p>}</div>
      {message.applied && <Badge tone="green">Done</Badge>}
    </div>
    <div className="changeCompare assistantChangeCompare">
      <div><small>Current</small><strong>{changedField.before}</strong></div>
      <b>→</b>
      <div className="new"><small>Proposed</small><strong>{changedField.after}</strong></div>
    </div>
    <div className={cx('decisionStatus', `decisionStatus--${presentation.kind}`)}>{presentation.status}</div>
    {message.applyError && <p className="assistantError">{message.applyError}</p>}
    {requestingChange && currentItem ? (
      <RequestChangeComposer item={currentItem} app={app} onClose={() => setRequestingChange(false)} />
    ) : (
      <div className="changeDecisionActions">
        {presentation.actionKind === 'apply' && (
          <button className="changePrimaryAction" onClick={onApply} disabled={message.applied || message.applying}>
            {message.applied ? 'Applied' : message.applying ? 'Applying...' : presentation.actionLabel}
          </button>
        )}
        {presentation.actionKind === 'request_change' && !message.applied && currentItem && (
          <button type="button" className="changePrimaryAction" onClick={() => setRequestingChange(true)}>
            {presentation.actionLabel}
          </button>
        )}
        {presentation.actionKind === 'review_alternatives' && !message.applied && (
          <button type="button" className="changePrimaryAction" onClick={onReviewAlternatives}>
            {presentation.actionLabel}
          </button>
        )}
        {presentation.actionKind === 'revise' && !message.applied && (
          <button type="button" className="changePrimaryAction" onClick={onRevise}>
            {presentation.actionLabel}
          </button>
        )}
        {!message.applied && <button type="button" className="changeCancelAction" onClick={onDismiss}>Cancel</button>}
      </div>
    )}
  </div>
}

// Alternative options the assistant drafted alongside the requested change.
// Picking one re-checks it against the current itinerary before anything is submitted.
function CandidateOptionList({ message, onSelect }) {
  const options = message.candidateOptions || []
  if (!options.length || message.applied) return null
  const busy = message.applying || message.classifyingCandidate
  return <div id={`assistant-options-${message.id}`} className="assistantOptions">
    <span className="assistantOptionsLabel">Cadensy also drafted</span>
    <div className="assistantOptionList">
      {options.map(option => <button
        key={option.id}
        type="button"
        className={cx('roundOption', 'assistantOption', message.selectedCandidateId === option.id && 'chosen')}
        disabled={busy}
        onClick={() => onSelect(message, option)}
      >
        <strong>{option.title || option.label || 'Alternative'}</strong>
        {(option.tradeoff || option.body) && <span className="assistantOptionTradeoff">{option.tradeoff || option.body}</span>}
      </button>)}
    </div>
    {message.classifyingCandidate && <p className="assistantOptionNote" role="status">Checking that option...</p>}
    {message.selectionNote && <p className="assistantOptionNote" role="status">{message.selectionNote}</p>}
  </div>
}

function ReplacePlacePanel({ item, onCommand, onResolvedOutcome }) {
  const app = useTripApp()
  const [query, setQuery] = useState('')
  const [candidates, setCandidates] = useState([])
  const [selectedId, setSelectedId] = useState('')
  const [loading, setLoading] = useState(false)
  const [applying, setApplying] = useState(false)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(null)
  const selected = candidates.find(candidate => candidate.candidate_id === selectedId) || null

  const search = async (nextQuery = query) => {
    setLoading(true)
    setError('')
    try {
      const result = await app.searchReplacementPlaces({ itemId: item.id, query: nextQuery })
      const nextCandidates = result.candidates || []
      setCandidates(nextCandidates)
      setSelectedId(current => nextCandidates.some(candidate => candidate.candidate_id === current) ? current : nextCandidates[0]?.candidate_id || '')
    } catch (err) {
      setError(err.message || 'Could not load replacement places.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    search('')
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

  const applyReplacement = async () => {
    if (!selected || applying) return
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
    setApplying(true)
    setError('')
    try {
      const result = await app.submitDirectEdit({
        operations: nextAttempt.payload,
        idempotencyKey: nextAttempt.idempotencyKey,
        expectedRevision: nextAttempt.expectedRevision,
        tripId: nextAttempt.tripId,
        planId: nextAttempt.planId,
        kind: nextAttempt.kind,
      })
      if (result?.outcome === 'committed' || result?.outcome === 'replayed') {
        setAttempt({ ...nextAttempt, done: true })
        app.notify('Place replaced')
        onResolvedOutcome?.({ kind: 'focus-item', itemId: item.id, outcome: result.acknowledgement, targetItem: item })
        return
      }
      if (result?.outcome === 'unknown') {
        setError(result.failure?.message || 'The plan did not confirm this replacement.')
        return
      }
      setAttempt({ ...nextAttempt, done: true })
      setError(result?.failure?.message || 'Could not replace this place.')
    } catch (err) {
      if (!err.directEdit?.retrySameKey) setAttempt({ ...nextAttempt, done: true })
      setError(err.message || 'Could not replace this place.')
    } finally {
      setApplying(false)
    }
  }

  return <div className="replacePlacePanel">
    <div className="replaceSearchRow">
      <input value={query} onChange={event => setQuery(event.target.value)} onKeyDown={event => event.key === 'Enter' && search()} placeholder="Search coffee, museum, park..."/>
      <Button secondary disabled={loading} onClick={() => search()}>{loading ? 'Searching...' : 'Search'}</Button>
    </div>
    <p className="replacePlaceHint">Candidates come from the place provider/cache and are checked against this stop's current time when hours are known.</p>
    {error && <p className="formError">{error}</p>}
    <div className="replaceCandidateList">
      {candidates.map(candidate => <button type="button" key={candidate.candidate_id} className={cx('replaceCandidate', selectedId === candidate.candidate_id && 'selected')} onClick={() => setSelectedId(candidate.candidate_id)}>
        {candidate.photo_url ? <img src={candidate.photo_url} alt=""/> : <span className="replaceCandidateFallback">{candidate.title?.slice(0, 1) || 'P'}</span>}
        <div><strong>{candidate.title}</strong><small>{candidate.place || 'Location unavailable'}</small>{candidate.tags?.length > 0 && <em>{candidate.tags.slice(0, 3).join(' · ')}</em>}</div>
      </button>)}
      {!loading && candidates.length === 0 && <div className="emptyState quietEmptyState replaceEmpty"><span></span><h2>No candidates found</h2><p>Try a broader keyword, or ask Cadensy for ideas from the chat button.</p></div>}
    </div>
    <div className="replacePlaceFooter">
      <span>{selected ? `Selected: ${selected.title}` : 'Select a replacement place'}</span>
      <Button disabled={!selected || applying || app.loading.action} onClick={applyReplacement}>{applying ? 'Replacing...' : 'Replace place'}</Button>
    </div>
  </div>
}

function AssistantDrawer({ item, mode, onClose, onCommand, onResolvedOutcome, inline = false }) {
  const app = useTripApp()
  const actionLabels = {
    global: 'Ask Cadensy',
    ask: 'Ask Cadensy',
    editTime: 'Edit time',
    moveDay: 'Move to another day',
    replacePlace: 'Replace place',
    removePlan: 'Remove from plan',
    details: 'Explain',
  }
  const {
    view,
    actions,
  } = useAssistantChangeRequestFlow({
    item,
    mode,
    onCommand,
    onResolvedOutcome,
  })

  const detailRows = mode === 'details' ? [
    { section: 'Schedule', label: 'Date', value: item.dayDate ? formatChangeDay(item.dayDate) : null },
    { section: 'Schedule', label: 'Starts', value: item.time },
    { section: 'Schedule', label: 'Ends', value: formatPlanEndHour(item) },
    { section: 'Details', label: 'Type', value: categoryPresentation(item).label },
    { section: 'Details', label: 'Address', value: item.place },
    { section: 'Details', label: 'Description', value: item.description || item.note },
    { section: 'Status', label: 'Status', value: item.status || (item.locked ? 'Existing reservation' : 'Not booked') },
  ].filter(row => row.value) : []
  const detailSections = ['Schedule', 'Details', 'Status'].map(section => ({
    section,
    rows: detailRows.filter(row => row.section === section),
  })).filter(group => group.rows.length)

  const drawer = <aside className={cx('assistantDrawer', inline && 'inlineAssistant')} onClick={event => event.stopPropagation()}>
      <header>
        <div><span className="eyebrow">{actionLabels[mode]}</span><h2>{item.title}</h2><p>{item.place} · {item.time}</p></div>
        {mode !== 'details' && mode !== 'replacePlace' && <span className="drawerHeaderTools">
          <button
            type="button"
            className="drawerDeleteBtn"
            aria-label="Delete this Plan Assistant conversation"
            title="Delete chat"
            disabled={!view.durable.conversation || view.sending}
            onClick={() => { if (window.confirm('Delete this private Plan Assistant conversation? It will no longer be available.')) actions.deleteConversation() }}
          >
            <svg className="canvasIcon" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 7.5h14M9 7.5V5.5h6v2M8 7.5l.8 11h6.4l.8-11" /></svg>
          </button>
        </span>}
        <button type="button" className="drawerCloseBtn" aria-label="Close assistant" title="Close" onClick={onClose}>×</button>
      </header>
      <div className="drawerThread" ref={view.threadRef}>
        {mode !== 'details' && mode !== 'replacePlace' && <><div className="assistantBubbleRail"><i/><i/><i/></div><PlanChatBubble from="tripSync">{mode === 'global' ? 'Ask me about the itinerary, or tell me what you want to adjust. If I can identify the item, I will show the change before anything is submitted.' : 'Ask me about this item, or tell me a change in your own words. I will check it first and show exactly what would be submitted.'}</PlanChatBubble></>}
        {view.messages.map(message => {
          const targetItem = message.proposedChange
            ? (view.itemById[message.proposedChange.item_id] || (item.id === message.proposedChange.item_id ? item : null))
            : null
          const bubbleText = message.proposedChange
            ? classifyConversationSuggestionPresentation({
              verdict: message.proposedChange.verdict,
              item: targetItem,
              hasAlternatives: (message.candidateOptions || []).length > 0,
              isRemoval: message.proposedChange.patch?.remove === true,
            }).summary
            : message.text
          return <div key={message.id}>
          <PlanChatBubble from={message.from}>{bubbleText}</PlanChatBubble>
          {message.proposedChange && <ChangeConfirmCard
            message={message}
            proposedChange={message.proposedChange}
            currentItem={targetItem}
            showRecognizedItem={mode === 'global'}
            onApply={() => actions.applyProposal(message, message.proposedChange)}
            onReviewAlternatives={() => {
              const container = document.getElementById(`assistant-options-${message.id}`)
              container?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
              container?.querySelector('button')?.focus()
            }}
            onRevise={() => {
              actions.dismissProposal(message.id)
              view.inputRef.current?.focus()
            }}
            onDismiss={() => actions.dismissProposal(message.id)}
          />}
          <CandidateOptionList message={message} onSelect={actions.selectCandidateOption} />
        </div>
        })}
        {view.durable.nextBefore !== null && <button type="button" className="changeCancelAction" onClick={actions.loadOlderMessages}>Load earlier messages</button>}
        {view.sending && <PlanChatBubble from="tripSync">{view.durable.pending?.submissionId ? 'Request saved. Waiting for Cadensy…' : 'Sending request…'}</PlanChatBubble>}
        {view.durable.error && <div className="assistantError"><p>{view.durable.error.text}</p>{view.durable.error.retryable && <button type="button" className="changeCancelAction" onClick={actions.retrySavedRequest}>Check saved request</button>}{view.durable.error.recoverable && view.durable.pending?.submissionId && <button type="button" className="changeCancelAction" onClick={actions.recoverSavedRequest}>Recover expired request</button>}</div>}
        {!view.durable.loading && !view.durable.runtimeAvailable && <p className="assistantOptionNote">Assistant delivery is unavailable here. You can review saved history, but new messages cannot be sent.</p>}
        {mode === 'details' && <div className="detailSheet">{detailSections.map(group => <section key={group.section}><h3>{group.section}</h3><dl>{group.rows.map(row => <div key={row.label}><dt>{row.label}</dt><dd>{row.value}</dd></div>)}</dl></section>)}</div>}
        {mode === 'replacePlace' && <ReplacePlacePanel item={item} onCommand={onCommand} onResolvedOutcome={onResolvedOutcome}/>}
        {view.pendingRedirect && <p className="redirectHint">{view.pendingRedirect}</p>}
      </div>
      {mode !== 'details' && mode !== 'replacePlace' && <div className="drawerComposer"><input ref={view.inputRef} value={view.draft} disabled={!view.durable.runtimeAvailable} onChange={event => actions.updateDraft(event.target.value)} onKeyDown={event => event.key === 'Enter' && actions.sendMessage()} placeholder={view.placeholder}/><button type="button" className="drawerSendBtn" aria-label="Send message" title="Send message" disabled={view.sending || !view.durable.runtimeAvailable || !view.draft.trim()} onClick={actions.sendMessage}>{view.sending ? '...' : '↑'}</button></div>}
    </aside>
  if (inline) return drawer
  return <div className="drawerOverlay" onClick={onClose}>{drawer}</div>
}

export default function PlanFeature({ onCommand }) {
  const currentTrip = usePlanCurrentTrip()
  if (!currentTrip) {
    return <div className="emptyState quietEmptyState">
      <span></span>
      <h2>No trip loaded</h2>
      <p>This plan needs a real trip from your account or an invite session.</p>
    </div>
  }
  return <LoadedPlanFeature currentTrip={currentTrip} onCommand={onCommand}/>
}

function LoadedPlanFeature({ currentTrip, onCommand }) {
  const {
    view,
    actions,
  } = usePlanInteractionRuntime({ currentTrip })
  const app = view.app
  const isOrganizer = app.currentUser?.role === 'organizer'
  const generationDisclosure = isOrganizer && app.generationRun?.state === 'succeeded'
    ? generationDisclosureText(app.generationRun.disclosures) : ''

  // Date placeholders can exist before the first publication. Use the
  // confirmed workspace to distinguish those days from an initialized plan.
  if (initialPlanningSurface({ snapshot: app.workspaceSnapshot, days: view.days, run: app.generationRun, initialLoading: app.loading.initial })) return <NewTripPlan key={currentTrip.id} currentTrip={currentTrip}/>

  const totalStops = view.days.reduce((total, day) => total + day.items.length, 0)
  const memberCount = currentTrip.people || 1

  return <>
  <section className="planIdentityShell" aria-label="Trip overview">
    <PlanCoverMasthead currentTrip={currentTrip}/>
    <div className="pageHeading planHeading">
      <div className="planSummaryIntro">
        <span className="eyebrow">{tripCityLabel(currentTrip)}</span>
        <h1>{currentTrip.name || 'Untitled trip'}</h1>
        <p className="planSummaryMeta">{currentTrip.dates || 'Dates not set'} · {view.days.length} {view.days.length === 1 ? 'day' : 'days'} · {totalStops} {totalStops === 1 ? 'stop' : 'stops'}</p>
      </div>
      <div className="planIdentityRight">
        <div className="planCollaboratorStrip">
          <div className="collaboratorMeta">
            <div className="collaboratorAvatars" aria-hidden="true">
              <i>{app.currentUser?.initials || 'You'}</i>
              {memberCount > 1 && <i className="collaboratorCount">+{memberCount - 1}</i>}
            </div>
            <div className="collaboratorText">
              <span className="collaboratorLabel">Collaborators</span>
              <span className="collaboratorMemberCount">{memberCount} {memberCount === 1 ? 'member' : 'members'}</span>
            </div>
          </div>
          {isOrganizer && <Link to={tripHref(currentTrip.id, 'members')}>Manage members →</Link>}
        </div>
        <div className="planHeadingActions">
          <button type="button" className="btn askCadensyBtn" onClick={actions.openGlobalAssistant}>Ask Cadensy about this trip</button>
        </div>
      </div>
    </div>
  </section>
  <div className={cx('planSplit', 'itineraryWorkspace', !view.drawerItem && 'withMap', view.drawerItem && 'withAssistant')}>
    <section className="planMainPane">
      <OfflineChangeSummaryBanner tripId={currentTrip.id} membershipId={app.membershipId} app={app} />
      {generationDisclosure && <div className="planNotice" role="status"><div><strong>Generation disclosure</strong><p>{generationDisclosure}</p></div></div>}
      {app.loading.initial && <div className="planNotice"><span>…</span><div><strong>Loading trip data</strong><p>Fetching the current plan from the backend.</p></div></div>}
      {app.error && <div className="planNotice"><span>!</span><div><strong>Backend request failed</strong><p>{app.error}</p></div><button type="button" onClick={app.refreshAll}>Retry</button></div>}
      {app.planNeedsRefresh && <div className="planNotice planRefreshNotice"><span>↻</span><div><strong>Preferences updated</strong><p>Your current plan was generated using earlier preferences and has not been changed. Future replans and change proposals will use the latest planning inputs.</p></div><Link to={tripHref(currentTrip.id, 'preferences')}>Review →</Link></div>}
      {!app.pendingCardOperations?.length && <WorkspaceAttention planning={app.workspaceSnapshot?.planning}
        issues={workspaceAttentionIssues(app.workspaceSnapshot)}
        onFocus={target => actions.focusValidationIssue({ affected_card_ids: [target.activityId], day_date: target.dayId })}/>}
      <ItineraryCanvas view={view} actions={actions} canvas={view.canvas} />
    </section>
    {!view.drawerItem && <aside className="tripMapRail" aria-label="Trip route overview">
      <div className="tripMapCard">
        <div className="mapDayTabs" role="tablist" aria-label="Filter map by day">
          <button type="button" role="tab" aria-selected={view.railDay === 'all'} className={view.railDay === 'all' ? 'active' : ''} onClick={actions.showAllOnMap}>All</button>
          {view.days.map((day, dayIndex) => <button type="button" role="tab" aria-selected={view.railDay === day.id} key={day.id} className={cx(`dayTab--${dayIndex % 4}`, view.railDay === day.id && 'active')} onClick={() => actions.showDayOnMap(day.id)}>
            <span className="mapDayDot" aria-hidden="true" />
            <span>{day.label.split(' · ')[0]}</span>
          </button>)}
        </div>
        <TripMap days={view.railDays} destination={currentTrip.destination} selectedItemId={view.selectedTripItemId} onSelectItem={actions.handleSelectTripItem} variant="real" markerMode={view.railDay === 'all' ? 'day' : 'stop'}/>
        <div className="tripMapSummary">
          <div className="tripMapSummaryRow">
            <strong>{view.railDay === 'all' ? `${totalStops} stops across ${view.days.length} days` : `${view.railDays[0]?.label?.split(' · ')[0] || 'Day'} · ${view.railDays[0]?.items.length || 0} stops`}</strong>
            {view.railDay !== 'all' && view.railDays[0]?.items?.length > 1 && <span className="tripMapRouteMetric">{totalRouteMiles(view.railDays[0].items) > 0 ? `~${totalRouteMiles(view.railDays[0].items).toFixed(1)} mi total` : ''}</span>}
          </div>
          <p>{view.railDay === 'all' ? 'Select any pin or activity to sync focus. Lines show sequence order.' : `${view.railDays[0]?.date || ''} · Pins follow saved stop order.`}</p>
        </div>
      </div>
      <FinalPlanApprovalPanel tripId={currentTrip.id} app={app} canvas={view.canvas} onFocusIssue={actions.focusValidationIssue}/>
    </aside>}
    {view.drawerItem && <div className="planAssistantRail">
      <AssistantDrawer item={view.drawerItem} mode={view.drawerMode} onClose={actions.closeDrawer} onCommand={onCommand} onResolvedOutcome={resolution => {
        if (resolution.kind === 'focus-item') {
          actions.closeDrawer()
          actions.focusPlanItem(resolution.itemId)
        }
      }} inline/>
      <FinalPlanApprovalPanel tripId={currentTrip.id} app={app} canvas={view.canvas} onFocusIssue={actions.focusValidationIssue}/>
    </div>}
  </div>
  <AddStopDialog context={view.addStopContext} app={app} onClose={actions.closeAddStop}/>
  </>
}
