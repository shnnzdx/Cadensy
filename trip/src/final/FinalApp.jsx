import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, Navigate, Outlet, Route, Routes, useLocation, useNavigate, useParams } from 'react-router-dom'
import { TripAppProvider, useTripApp } from './TripAppState.jsx'
import { useDurableConversation } from './useDurableConversation.js'
import { trip, tripStyles } from './tripContent.js'
import PlanFeature from './plan-feature/PlanFeature.jsx'
import OrganizerChangeRequests from './plan-feature/OrganizerChangeRequests.jsx'
import { serializeWorkspaceRoute } from '../../../shared/trip-navigation-route/index.js'
import { buildTripPreviewAbsoluteUrl } from '../../../shared/tripsync-preview-contract.js'
import { accountAuthenticationHref } from '../../../shared/trip-navigation-policy/invite-auth-return.js'
import {
  buildWorkspaceNavigationModel,
  resolveCurrentWorkspaceRoute,
  resolveInviteJoinRoute,
  resolveRestoredWorkspaceDestination,
} from './workspace-navigation-model.js'
import { resolveTripCover, tripCoverImageUrlForVariant } from './trip-cover.js'
import { describeInviteJoinError } from './invite-join-flow.js'
import { clearInviteLink, readInviteLink, rememberInviteLink } from './inviteLinkCache.js'
import { wechatShareTemplate, writeClipboard } from './inviteShare.js'
import { clearInviteJoinResume, inviteJoinResumeMatches, markInviteJoinResume } from './inviteJoinResume.js'
import { budgetErrorMessage, parseBudgetInput, preferenceBudgetError } from './preferenceBudget.js'
import { ExperienceIcon } from './ExperienceIcon.jsx'
import TripSetupSummary from './TripSetupSummary.jsx'
import { EMPTY_PLACE_DRAFT, parseWalkingDistance } from './travelIntentPresentation.js'
import { RequestedPlacesSection, PlannedWalkingField } from './TravelIntentFields.jsx'
import { emptyTripSetup, validateTripSetup, tripSetupPayload, tripCreationMayHaveSucceeded } from './tripSetupContract.js'
import {
  SUPPORTED_BUDGET_CURRENCIES,
  ADDITIONAL_CONSTRAINT_KINDS,
  ALL_CONSTRAINT_KINDS,
  GENERAL_INTEREST_OPTIONS,
  PACE_OPTIONS,
  PREFERENCE_VISIBILITY_OPTIONS,
  PRIVACY_NOTICE_BODY,
  addCustomInterestSelection,
  buildPreferenceSavePayload,
  calculateParticipationDays,
  computeSliderSpec,
  currencyOptionsForTrip,
  formatCurrencyAmount,
  hydratePreferenceForm,
  isFxQuoteValidForPair,
  isSelectionActive,
  preferenceSaveBlocker,
  preferenceSavedNotice,
  removeStructuredInterest,
  scaleBudgetGuide,
  selectionFromCatalogItem,
  selectionFromGeneral,
  shouldConfirmCurrencySwitch,
  toggleStructuredInterest,
  visibilityLabel,
} from './preferenceContract.js'
import { invitePageRenderModel, visibleInviteForRoute } from './invitePageDisplay.js'
import { membershipAdoptionForRouteTrip, selectDisplayedTrip } from './route-trip-selection.js'

const dayKey = date => date ? `${date.getFullYear()}-${date.getMonth()}-${date.getDate()}` : ''
const sameDay = (a, b) => a && b && dayKey(a) === dayKey(b)
const isBefore = (a, b) => a.getTime() < b.getTime()
const isWithin = (day, range) => range.start && range.end && !isBefore(day, range.start) && !isBefore(range.end, day)
const formatShortDate = date => date ? date.toLocaleDateString('en-US', { month: 'short', day: 'numeric' }) : 'Select'
const formatDateRange = range => {
  if (!range.start || !range.end) return 'Select dates'
  const sameYear = range.start.getFullYear() === range.end.getFullYear()
  const start = range.start.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: sameYear ? undefined : 'numeric' })
  const end = range.end.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
  return `${start} – ${end}`
}
const formatInviteDate = value => value ? new Date(`${value}T00:00:00`).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) : null
// Date shown on change cards. Use "Sat, Aug 15" because time alone cannot distinguish date changes.
// Date picker returns a Date object; the backend expects YYYY-MM-DD.
const toISODate = value => {
  if (!value) return null
  const d = new Date(value)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

const fromISODate = value => value ? new Date(`${value}T00:00:00`) : null

const formatChangeDay = value => value
  ? new Date(`${value}T00:00:00`).toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' })
  : null

const tripNavigationLabels = {
  plan: 'Plan',
  chat: 'Chat',
  updates: 'Updates',
  preferences: 'Preferences',
  members: 'Members',
  invite: 'Invite',
}
const accountNavigationLabels = {
  'account-profile': 'Profile',
  'account-travel': 'Travel profile',
  'account-notifications': 'Notifications',
  'account-settings': 'Settings',
}
const workspaceHomeHref = () => serializeWorkspaceRoute({ kind: 'home' })
const workspaceCreateHref = () => serializeWorkspaceRoute({ kind: 'create-trip' })
const accountHref = section => serializeWorkspaceRoute({ kind: 'account', section })
const tripHref = (tripId, section) => serializeWorkspaceRoute({ kind: 'trip', tripId, section })
const joinHref = token => serializeWorkspaceRoute({ kind: 'join', token })
const tripPlanHref = (tripId, focusItemId) => {
  const href = tripHref(tripId, 'plan')
  return focusItemId ? `${href}?focus=${encodeURIComponent(focusItemId)}` : href
}

function ScrollToTop() {
  const { pathname } = useLocation()
  useEffect(() => {
    window.scrollTo({ top: 0, left: 0, behavior: 'instant' })
  }, [pathname])
  return null
}

// Shared overlay behavior: click outside to close.
function useClickOutside(active, onClose) {
  const ref = useRef(null)
  useEffect(() => {
    if (!active) return
    const handle = event => {
      if (ref.current && !ref.current.contains(event.target)) onClose()
    }
    document.addEventListener('pointerdown', handle)
    return () => document.removeEventListener('pointerdown', handle)
  }, [active, onClose])
  return ref
}

// The route trip is the workspace being viewed. A different cached trip is not a stand-in.
function useCurrentTrip() {
  const { tripId } = useParams()
  const app = useTripApp()
  return selectDisplayedTrip({
    routeTripId: tripId,
    trips: app.trips,
    activeTrip: app.trip || null,
    tripSummaries: app.tripSummaries,
  })
}

const eachDay = range => {
  if (!range.start || !range.end) return []
  const days = []
  for (let day = new Date(range.start); !isBefore(range.end, day); day = new Date(day.getFullYear(), day.getMonth(), day.getDate() + 1)) days.push(day)
  return days
}

function AvailabilityPicker({ tripRange, value, onChange, readOnly = false }) {
  const days = eachDay(tripRange)
  const chooseDay = day => {
    if (!value.start || value.end) return onChange({ start: day, end: null })
    if (isBefore(day, value.start)) return onChange({ start: day, end: null })
    onChange({ start: value.start, end: day })
  }
  return <div className={cx('availabilityPicker', readOnly && 'readOnly')} aria-readonly={readOnly || undefined}>
    <div><strong>My Availability</strong><small>Select one continuous window within the Trip Dates.</small></div>
    <div className="availabilityDays">{days.map(day => <button type="button" key={dayKey(day)} disabled={readOnly} className={cx(sameDay(day, value.start) && 'rangeStart', sameDay(day, value.end) && 'rangeEnd', isWithin(day, value) && 'inRange')} onClick={readOnly ? undefined : () => chooseDay(day)}><span>{day.toLocaleDateString('en-US', { weekday: 'short' })}</span><strong>{day.toLocaleDateString('en-US', { month: 'short', day: 'numeric' })}</strong></button>)}</div>
    <small className="availabilitySummary">{value.start && value.end ? `Available ${formatDateRange(value)}` : 'Choose the first and last date you are available.'}</small>
  </div>
}

const cx = (...classes) => classes.filter(Boolean).join(' ')

function Logo() {
  const location = useLocation()
  const isWorkspaceHome = location.pathname === workspaceHomeHref()

  if (isWorkspaceHome) {
    return <a href="/" target="_top" className="logo brandLogoLink" aria-label="CADENSY home">
      <img className="brandLogoMark" src="/images/cadensy-mark.png" alt="" />
      <img className="brandLogoWordmark" src="/images/cadensy-wordmark.png" alt="CADENSY" />
    </a>
  }

  return <Link to="/" className="logo brandLogoLink" aria-label="CADENSY home">
    <img className="brandLogoMark" src="/images/cadensy-mark.png" alt="" />
    <img className="brandLogoWordmark" src="/images/cadensy-wordmark.png" alt="CADENSY" />
  </Link>
}

function BrandAssets({ className = '' }) {
  return <span className={`brandAssets ${className}`.trim()} aria-hidden="true">
    <img className="brandLogoMark" src="/images/cadensy-mark.png" alt="" />
    <img className="brandLogoWordmark" src="/images/cadensy-wordmark.png" alt="" />
  </span>
}

function Badge({ children, tone = 'neutral' }) {
  return <span className={`badge badge-${tone}`}>{children}</span>
}

function Button({ children, secondary, ghost, className, ...props }) {
  return <button className={cx('btn', secondary && 'btnSecondary', ghost && 'btnGhost', className)} {...props}>{children}</button>
}

function CustomSelect({ label, value, options, onChange, className, readOnly = false }) {
  const [open, setOpen] = useState(false)
  const ref = useClickOutside(open, () => setOpen(false))
  const selected = options.find(option => option.value === value) || options[0]
  return <div className={cx('customSelectField', className, readOnly && 'readOnly')} ref={ref} aria-readonly={readOnly || undefined}>
    <label>{label}</label>
    <button type="button" className={cx('customSelectButton', open && 'open')} aria-readonly={readOnly || undefined} onClick={readOnly ? undefined : () => setOpen(current => !current)}>
      <span>{selected.label}</span>
      {!readOnly && <i aria-hidden="true">⌄</i>}
    </button>
    {!readOnly && open && <div className="customSelectMenu">
      {options.map(option => <button type="button" key={option.value} className={cx(option.value === value && 'selected')} onClick={() => { onChange(option.value); setOpen(false) }}>
        <span>{option.label}</span>
        {option.value === value && <b>✓</b>}
      </button>)}
    </div>}
  </div>
}

function Account() {
  return <div className="account"><ProfileMenu/></div>
}

function ProfileMenu() {
  const app = useTripApp()
  const currentUser = app.currentUser
  const [open, setOpen] = useState(false)
  const ref = useClickOutside(open, () => setOpen(false))
  const menuLinks = [
    { to: accountHref('profile'), icon: '◌', label: 'Profile', detail: 'Name, email, account' },
    { to: accountHref('travel'), icon: '✈', label: 'Travel profile', detail: 'Defaults for new trips' },
    { to: accountHref('notifications'), icon: '◍', label: 'Notifications', detail: 'Trip alerts and reminders' },
    { to: accountHref('settings'), icon: '⚙', label: 'Settings', detail: 'Privacy and appearance' },
  ]
  return <div className="profileMenuWrap" ref={ref}>
    <button className="profileButton" type="button" onClick={() => setOpen(current => !current)} aria-label="Profile menu">{currentUser.initials}</button>
    {open && <div className="profileMenu">
      <div className="profileMenuHead"><span className="profilePhoto">{currentUser.initials}</span><div><strong>{currentUser.name}</strong><small>{currentUser.email || (currentUser.isGuest ? 'Guest' : 'No email')}</small></div></div>
      <div className="profileMenuSection">
        {menuLinks.map(link => <Link key={link.to} to={link.to} className="profileMenuItem" onClick={() => setOpen(false)}>
          <span>{link.icon}</span><div><strong>{link.label}</strong><small>{link.detail}</small></div>
        </Link>)}
      </div>
      <button type="button" className="profileMenuSignOut" onClick={() => { setOpen(false); app.logout() }}><span>↪</span><div><strong>Sign out</strong><small>End this session</small></div></button>
    </div>}
  </div>
}

function CartographicPlaceholder({ destination }) {
  const label = destination ? String(destination).split(',')[0].trim() : 'Shared itinerary'
  return <span className="cartographicPlaceholder tripCoverPlaceholder" aria-hidden="true">
    <svg className="cartographicPlaceholderSvg" viewBox="0 0 420 220" preserveAspectRatio="xMidYMid slice">
      <g fill="none" stroke="#8FAFB9" strokeOpacity="0.45" strokeWidth="1.2">
        <path d="M-20 46 C 55 18, 125 76, 210 44 S 345 14, 440 52" />
        <path d="M-20 88 C 68 58, 140 120, 224 84 S 355 56, 440 94" />
        <path d="M-20 134 C 74 106, 152 162, 238 128 S 360 102, 440 138" />
        <path d="M-20 180 C 82 152, 165 204, 250 172 S 366 148, 440 182" />
      </g>
      <path d="M64 156 Q 152 72, 242 114 T 356 64" fill="none" stroke="#39788D" strokeWidth="2.2" strokeDasharray="6 6" strokeLinecap="round" />
      <circle cx="64" cy="156" r="5.5" fill="#39788D" stroke="#FFFFFF" strokeWidth="2" />
      <circle cx="242" cy="114" r="5.5" fill="#254963" stroke="#FFFFFF" strokeWidth="2" />
      <circle cx="356" cy="64" r="5.5" fill="#A36149" stroke="#FFFFFF" strokeWidth="2" />
      <g transform="translate(362 168)" stroke="#39788D" strokeOpacity="0.65" fill="none" strokeWidth="1.3">
        <circle cx="0" cy="0" r="18" />
        <path d="M0 -14 L3.5 -3.5 L14 0 L3.5 3.5 L0 14 L-3.5 3.5 L-14 0 L-3.5 -3.5 Z" fill="#39788D" fillOpacity="0.16" />
      </g>
    </svg>
    <span className="cartographicPlaceholderLabel">{label}</span>
  </span>
}

function DashboardCard({ title, location, dates, status, tone, tripCover, detail, to, onOpen, variant = 'compact', action = 'Open trip' }) {
  const app = useTripApp()
  const currentTrip = app.trip || trip || null
  const cover = resolveTripCover({ destination: location, ...(tripCover || {}) })
  const imageUrl = tripCoverImageUrlForVariant(cover.imageUrl, variant)
  const [imageFailed, setImageFailed] = useState(false)
  useEffect(() => { setImageFailed(false) }, [imageUrl])
  const showImage = Boolean(imageUrl && !imageFailed)
  const destinationHref = to || (currentTrip ? tripHref(currentTrip.id, 'plan') : workspaceHomeHref())
  return <article className={`dashboardTripCard dashboardTripCard--${variant}`}>
      <div className={cx('tripPhoto', `tripPhoto--${showImage ? cover.kind : 'neutral'}`)} aria-label={cover.label}>
        <Link className="dashboardTripCoverLink" to={destinationHref} onClick={onOpen} aria-label={`Open ${title}`}>
        {showImage && <img className="tripCoverImage" src={imageUrl} alt="" loading={variant === 'featured' ? 'eager' : 'lazy'} fetchPriority={variant === 'featured' ? 'high' : 'auto'} decoding="async" onError={() => setImageFailed(true)}/>}
        <Badge tone={tone}>{status}</Badge>
        {!showImage && <CartographicPlaceholder destination={location} />}
        </Link>
        {showImage && cover.attribution && <small className="tripCoverAttribution">Photo by <a href={cover.attribution.photographerUrl} target="_blank" rel="noreferrer">{cover.attribution.name}</a> on <a href={cover.attribution.sourceUrl} target="_blank" rel="noreferrer">Unsplash</a></small>}
      </div>
      <Link className="dashboardTripBody dashboardTripBodyLink" to={destinationHref} onClick={onOpen} aria-label={`Open ${title}`}>
        <div className="tripTitle"><h2>{title}</h2>{detail && <span className="attentionDot">{detail}</span>}</div>
        <p>{location} · {dates}</p>
        <div className="cardFooter">{variant !== 'compact' && <span>{detail || 'No action needed'}</span>}<strong>{action} →</strong></div>
      </Link>
  </article>
}

function TripCoverHero({ trip: coverTrip, className, children }) {
  const cover = resolveTripCover(coverTrip || {})
  const imageUrl = tripCoverImageUrlForVariant(cover.imageUrl, 'featured')
  const [imageFailed, setImageFailed] = useState(false)
  useEffect(() => { setImageFailed(false) }, [imageUrl])
  const showImage = Boolean(imageUrl && !imageFailed)
  return <section className={cx(className, `tripPhoto--${showImage ? cover.kind : 'neutral'}`)} aria-label={cover.label}>
    {showImage && <img className="tripCoverImage" src={imageUrl} alt="" loading="eager" fetchPriority="high" decoding="async" onError={() => setImageFailed(true)}/>}
    {!showImage && <CartographicPlaceholder destination={coverTrip?.destination} />}
    <div className="tripCoverHeroContent">{children}</div>
    {showImage && cover.attribution && <small className="inviteCoverAttribution">Photo by <a href={cover.attribution.photographerUrl} target="_blank" rel="noreferrer">{cover.attribution.name}</a> on <a href={cover.attribution.sourceUrl} target="_blank" rel="noreferrer">Unsplash</a></small>}
  </section>
}

function WorkspaceRouteGuard() {
  const location = useLocation()
  const app = useTripApp()
  const initialPathRef = useRef(location.pathname)
  const restorationResolvedRef = useRef(false)
  const restorationFactsPending = Boolean(
    !restorationResolvedRef.current &&
    location.pathname === initialPathRef.current &&
    app.currentUser &&
    app.hasAccountSession &&
    app.tripSummariesStatus === 'loading',
  )
  const restorationResolution = useMemo(() => {
    if (restorationResolvedRef.current) return null
    if (location.pathname !== initialPathRef.current) return null
    if (!app.currentUser || app.loading.initial) return null
    if (app.hasAccountSession && app.tripSummariesStatus !== 'ready') return null
    return resolveRestoredWorkspaceDestination({
      currentRoutePath: location.pathname,
      hasAccountSession: app.hasAccountSession,
      membershipId: app.membershipId,
      currentUser: app.currentUser,
      tripSummaries: app.tripSummaries,
      activeTrip: app.trip || trip || null,
      activeTripId: app.activeTripId,
      restoredTripId: app.restoredTripId,
    })
  }, [
    app.activeTripId,
    app.hasAccountSession,
    app.currentUser,
    app.loading.initial,
    app.membershipId,
    app.restoredTripId,
    app.trip,
    app.tripSummaries,
    app.tripSummariesStatus,
    location.pathname,
  ])
  const resolution = useMemo(() => resolveCurrentWorkspaceRoute({
    currentRoutePath: location.pathname,
    currentUser: app.currentUser,
    tripSummaries: app.tripSummaries,
    activeTrip: app.trip || trip || null,
    activeTripId: app.activeTripId,
  }), [app.activeTripId, app.currentUser, app.trip, app.tripSummaries, location.pathname])

  useEffect(() => {
    if (restorationResolvedRef.current) return
    if (location.pathname !== initialPathRef.current) {
      restorationResolvedRef.current = true
      return
    }
    if (!app.currentUser || app.loading.initial) return
    if (!app.hasAccountSession || ['ready', 'failed', 'not-needed'].includes(app.tripSummariesStatus)) {
      restorationResolvedRef.current = true
    }
  }, [app.hasAccountSession, app.currentUser, app.loading.initial, app.tripSummariesStatus, location.pathname])

  const allowedTripId = resolution?.disposition === 'allow' && resolution.destination?.kind === 'trip'
    ? resolution.destination.tripId
    : null
  const routeTripAdoption = useMemo(() => membershipAdoptionForRouteTrip({
    routeTripId: allowedTripId,
    activeTripId: app.activeTripId,
    membershipId: app.membershipId,
    currentUser: app.currentUser,
    tripSummaries: app.tripSummaries,
  }), [allowedTripId, app.activeTripId, app.currentUser, app.membershipId, app.tripSummaries])
  const adoptTechnicalTripContext = app.adoptTechnicalTripContext
  useEffect(() => {
    if (!routeTripAdoption) return
    adoptTechnicalTripContext({
      membershipId: routeTripAdoption.membershipId,
      tripId: routeTripAdoption.tripId,
      profile: {
        id: app.currentUser?.id,
        name: app.currentUser?.name,
        initials: app.currentUser?.initials,
        email: app.currentUser?.email,
        role: routeTripAdoption.role,
        tripId: routeTripAdoption.tripId,
        isGuest: false,
      },
    })
  }, [adoptTechnicalTripContext, app.currentUser, routeTripAdoption])

  if (app.loading.initial || (app.hasAccountSession && !app.currentUser)) {
    return null
  }

  if (restorationFactsPending) {
    return null
  }

  if (restorationResolution?.disposition === 'redirect') {
    return <Navigate to={restorationResolution.destinationHref} replace/>
  }

  if (resolution?.disposition === 'redirect') {
    return <Navigate to={resolution.destinationHref} replace/>
  }

  // Don't paint the cached workspace under a different trip URL.
  if (
    allowedTripId &&
    app.trip?.id !== allowedTripId &&
    !app.error &&
    (routeTripAdoption || app.activeTripId === allowedTripId)
  ) {
    return null
  }

  return <Outlet/>
}

function Home() {
  const app = useTripApp()
  const isEmptyAccount = app.hasAccountSession && !app.activeTripId && app.tripSummariesStatus === 'ready' && app.tripSummaries.length === 0
  if (isEmptyAccount) {
    return <main className="homePage">
      <header className="editorialNav"><Logo/><nav><Link className="active" to={workspaceHomeHref()}>MY TRIPS</Link><Link to={workspaceCreateHref()}>NEW TRIP</Link></nav><div className="editorialActions"><ProfileMenu/></div></header>
      <section className="homeContent">
        <div className="dashboardMasthead">
          <div><span className="eyebrow">My trips</span><h1>Start your first shared plan</h1><p>Your account is ready. Create a trip frame, then invite the people planning with you.</p></div>
          <Link className="btn dashboardNewTrip" to={workspaceCreateHref()}>Create first trip</Link>
        </div>
      </section>
    </main>
  }
  // Guests have no account or cross-trip dashboard; direct links send them back to their trip.
  const currentTrip = app.trip || trip || null
  const dashboardTrips = [...(app.tripSummaries || []), ...(app.trips || [])]
    .filter((item, index, all) => item?.id && all.findIndex(candidate => candidate?.id === item.id) === index)
    .filter(item => !currentTrip || item.id !== currentTrip.id)
  const openDashboardTrip = tripSummary => {
    if (!tripSummary?.id || !tripSummary?.membership_id) return
    app.adoptTechnicalTripContext({
      membershipId: tripSummary.membership_id,
      tripId: tripSummary.id,
      profile: {
        id: app.currentUser?.id,
        name: app.currentUser?.name,
        initials: app.currentUser?.initials,
        email: app.currentUser?.email,
        role: tripSummary.my_role || 'participant',
        tripId: tripSummary.id,
        isGuest: false,
      },
    })
  }
  return <main className="homePage">
    <header className="editorialNav"><Logo/><nav><Link className="active" to={workspaceHomeHref()}>MY TRIPS</Link><Link to={workspaceCreateHref()}>NEW TRIP</Link></nav><div className="editorialActions"><ProfileMenu/></div></header>
    <section className="homeContent">
      <div className="dashboardMasthead">
        <div><span className="eyebrow">My trips</span><h1>Your shared plans</h1><p>Continue the trip that needs you, or revisit another plan.</p></div>
        <Link className="btn dashboardNewTrip" to={workspaceCreateHref()}>New trip</Link>
      </div>
      {currentTrip && <section className="dashboardSection dashboardContinue">
        <div className="dashboardSectionHead"><span>Continue planning</span><small>Current workspace</small></div>
        <DashboardCard title={currentTrip.name} location={currentTrip.destination} dates={currentTrip.dates || 'Dates not set'} status={currentTrip.status} tone="purple" tripCover={currentTrip} detail="Current plan" action="Review current plan" variant="featured" to={tripHref(currentTrip.id, 'plan')} />
      </section>}
      <section className="dashboardSection dashboardOthers">
        <div className="dashboardSectionHead"><span>Other trips</span><small>{dashboardTrips.length} workspaces</small></div>
        {dashboardTrips.length > 0
          ? <div className="dashboardGrid">
            {dashboardTrips.map(created => <DashboardCard
              key={created.id}
              title={created.name}
              location={created.destination}
              dates={created.dates || 'Dates not set'}
              status={created.status || 'Planning'}
              tone="orange"
              tripCover={created}
              detail={created.next_item_title && created.next_item_title !== 'Open workspace' ? created.next_item_title : null}
              action="View trip"
              to={tripHref(created.id, 'plan')}
              onOpen={() => openDashboardTrip(created)}
            />)}
          </div>
          : <div className="dashboardEmptyTrips">
            <div className="dashboardEmptyTripsCopy">
              <span className="eyebrow">No saved workspaces</span>
              <h2>No other trips yet</h2>
              <p>Create a trip here, then it will stay on this page for you to reopen later.</p>
            </div>
          </div>}
      </section>
    </section>
  </main>
}

function TripShell({ children, onBeforeNavigate }) {
  const location = useLocation()
  const app = useTripApp()
  const currentUser = app.currentUser
  const currentTrip = useCurrentTrip()
  if (!currentTrip) {
    return <MissingTripShell/>
  }
  return <LoadedTripShell app={app} currentUser={currentUser} currentTrip={currentTrip} location={location} onBeforeNavigate={onBeforeNavigate}>{children}</LoadedTripShell>
}

function MissingTripShell() {
  return <div className="tripPage">
    <header className="tripUnifiedHeader">
      <div className="tripUnifiedBrand"><Link className="brandBack brandBack--return" to={workspaceHomeHref()}><BrandAssets /><span className="backArrow">←</span><span>My Trips</span></Link></div>
      <div className="tripUnifiedCenter"><div className="tripUnifiedTitleRow"><h1>Trip not found</h1></div></div>
      <div className="tripUnifiedRight"><Account/></div>
    </header>
    <main className="workspaceContent">
      <div className="emptyState quietEmptyState"><span></span><h2>No trip loaded</h2><p>This workspace needs a real trip from your account or an invite session.</p><Link className="btn btnSecondary" to={workspaceCreateHref()}>Create trip</Link></div>
    </main>
  </div>
}

function LoadedTripShell({ children, app, currentUser, currentTrip, location, onBeforeNavigate }) {
  const tabsRef = useRef(null)
  const [tabsAtEnd, setTabsAtEnd] = useState(true)
  const navigation = useMemo(() => buildWorkspaceNavigationModel({
    currentRoutePath: location.pathname,
    currentUser,
    activeTrip: currentTrip,
    activeTripId: app.activeTripId,
  }), [app.activeTripId, currentTrip, currentUser, location.pathname])

  const syncTabScrollCue = useCallback(() => {
    const nav = tabsRef.current
    if (!nav) return
    const lastTab = nav.lastElementChild
    const lastTabVisible = lastTab
      ? lastTab.getBoundingClientRect().right <= nav.getBoundingClientRect().right + 2
      : true
    setTabsAtEnd(
      lastTabVisible
      || nav.scrollWidth <= nav.clientWidth + 2
      || nav.scrollLeft + nav.clientWidth >= nav.scrollWidth - 4
    )
  }, [])

  useEffect(() => {
    const activeTab = tabsRef.current?.querySelector('a.active')
    activeTab?.scrollIntoView?.({ inline: 'nearest', block: 'nearest' })
    syncTabScrollCue()
  }, [location.pathname, syncTabScrollCue])

  useEffect(() => {
    syncTabScrollCue()
    window.addEventListener('resize', syncTabScrollCue)
    return () => window.removeEventListener('resize', syncTabScrollCue)
  }, [syncTabScrollCue])

  // The organizer is not a super-user; they only get extra controls for maintaining the shared frame.
  // Plan, Chat, Updates, and Preferences are identical across the three roles.
  const isGuest = currentUser.isGuest
  return <div className="tripPage">
    <header className="tripUnifiedHeader">
      {/* The trip logo and My Trips used to link to the same place; merge them into one return entry. */}
      <div className="tripUnifiedBrand">
        {!navigation.contextHref
          ? <span className="brandBack" aria-label="Cadensy"><BrandAssets /></span>
          : <Link className="brandBack brandBack--return" to={navigation.contextHref} onClick={onBeforeNavigate}><BrandAssets /><span className="backArrow">←</span><span>My Trips</span></Link>}
      </div>
      <div className="tripUnifiedCenter">
        <div className="tripUnifiedTitleRow"><h1>{currentTrip.name || 'Untitled trip'}</h1><div className="tripUnifiedTabsWrap" data-scroll-end={tabsAtEnd ? 'true' : 'false'}><nav ref={tabsRef} className="tripUnifiedTabs" aria-label={`${currentTrip.name || 'Trip'} sections`} onScroll={syncTabScrollCue}>
          {navigation.entries.map(entry => <Link key={entry.id} className={entry.active ? 'active' : ''} to={entry.href} onClick={entry.active ? undefined : onBeforeNavigate}>
            {tripNavigationLabels[entry.id] || entry.id}
          </Link>)}
        </nav></div></div>
      </div>
      <div className="tripUnifiedRight">
        {isGuest ? <SaveToAccount/> : <Account/>}
      </div>
    </header>
    <main className="workspaceContent">
      {children}
    </main>
  </div>
}

// Guest account binding: keep the existing membership, do not create a member, and keep submitted preferences.
function SaveToAccount() {
  const app = useTripApp()
  return <Button secondary onClick={() => app.notify('Account signup connects to the backend later — your membership and preferences carry over')}>Save to account</Button>
}

// Organizer-only. Show only joined/submitted status, never preference content.
function MembersPage() {
  const app = useTripApp()
  const [roster, setRoster] = useState(null)
  const [reminded, setReminded] = useState({})
  const [remindingId, setRemindingId] = useState('')

  useEffect(() => {
    let cancelled = false
    app.loadMembers()
      .then(data => {
        if (cancelled) return
        // Backend answers only whether someone submitted, not what they submitted; this page never sees preference content.
        setRoster((data.members || []).map(member => ({
          id: member.membership_id,
          name: member.name,
          initials: (member.name || '?').split(' ').filter(Boolean).slice(0, 2).map(part => part[0]).join('').toUpperCase(),
          role: member.role,
          isGuest: member.role === 'guest',
          joined: member.joined,
          preferencesSubmitted: member.preferences_submitted,
          isMe: member.is_me,
        })))
      })
      .catch(() => { if (!cancelled) setRoster([]) })
    return () => { cancelled = true }
  }, [app.collaborationSeq, app.loadMembers])

  const list = roster || []
  const submitted = list.filter(member => member.preferencesSubmitted).length
  const joined = list.filter(member => member.joined).length
  const remind = async member => {
    setRemindingId(member.id)
    try {
      await app.remindMember(member.id)
      setReminded(current => ({ ...current, [member.id]: true }))
      app.notify('Reminder sent')
    } catch (err) {
      app.notify(err.status === 429 ? 'You can remind each person once every 24 hours.' : 'Could not send the reminder.')
    } finally {
      setRemindingId('')
    }
  }
  return <TripShell>
    <div className="pageHeading editorialPageHeading"><div><span className="eyebrow">Members</span><h1>Who is on this trip</h1></div></div>
    <div className="memberStats">
      <div><strong>{joined}</strong><span>joined</span></div>
      <div><strong>{submitted}</strong><span>preferences in</span></div>
      <div><strong>{Math.max(0, list.length - submitted)}</strong><span>still waiting</span></div>
    </div>
    <section className="memberList">
      {roster === null && <p className="needsHint">Loading the roster...</p>}
      {list.map(member => <article className="memberRow" key={member.id}>
        <span className={cx('memberAvatar', !member.joined && 'pendingAvatar')}>{member.initials}</span>
        <div>
          <h3>{member.isMe ? `${member.name} (you)` : member.name}</h3>
          <p>{member.role === 'organizer' ? 'Organizer' : 'Participant'}{member.isGuest && ' · guest, no account'}{!member.joined && ' · invite not opened yet'}</p>
        </div>
        <span className={cx('memberState', member.preferencesSubmitted ? 'done' : 'waiting')}>{member.preferencesSubmitted ? 'Preferences in' : reminded[member.id] ? 'Reminded' : member.joined ? 'No preferences yet' : 'Not joined'}</span>
        {!member.preferencesSubmitted && !member.isMe && <button className="memberRemind" disabled={reminded[member.id] || remindingId === member.id} onClick={() => remind(member)}>{remindingId === member.id ? 'Sending...' : reminded[member.id] ? 'Reminded' : 'Remind'}</button>}
      </article>)}
    </section>
    <div className="organizerLimits">
      <h3>What you cannot do here</h3>
      <ul>
        <li>Fill in or edit anyone else's preferences</li>
        <li>Treat a non-reply as agreement</li>
        <li>Read hidden preference text — the same rule applies to the organizer</li>
        <li>Confirm a proposal on someone else's behalf</li>
      </ul>
    </div>
  </TripShell>
}

// Countdown ring: remaining time as a share of the full window.
function PlanRoute() {
  const navigate = useNavigate()
  const handlePlanFeatureCommand = useCallback(command => {
    if (!command || command.type !== 'navigate' || !command.to) return
    if (command.delayMs) {
      window.setTimeout(() => navigate(command.to), command.delayMs)
      return
    }
    navigate(command.to)
  }, [navigate])

  return <TripShell><PlanFeature onCommand={handlePlanFeatureCommand}/></TripShell>
}

function ChatBubble({ from, children }) {
  const app = useTripApp()
  const currentUser = app.currentUser
  const isUser = from === 'you'
  return <div className={cx('chatBubbleRow', isUser && 'mine')}>
    {!isUser && <span className="chatAvatar tripSync">C</span>}
    <div className={cx('drawerMessage', isUser ? 'mine' : 'assistant')}><strong>{isUser ? 'You' : 'Cadensy'}</strong><p>{children}</p></div>
    {isUser && <span className="chatAvatar user">{currentUser.initials}</span>}
  </div>
}

function ChatWorkspace() {
  const currentTrip = useCurrentTrip()
  return <TripShell>
    <div className="chatLayout">
      <aside className="conversationList">
        <div className="conversationHead"><span className="eyebrow">Conversations</span><h2>Chat</h2></div>
        <Link className="conversation active" to={tripHref(currentTrip.id, 'chat')}><span className="aiAvatar">C</span><div><strong>Cadensy</strong><small>Personal planning assistant</small></div></Link>
      </aside>
      <PersonalThread/>
    </div>
  </TripShell>
}

function PersonalThread() {
  const app = useTripApp()
  const [draft, setDraft] = useState('')
  const durable = useDurableConversation({ app, scope: 'personal' })
  const messages = durable.messages.map(message => ({
    id: message.id,
    from: message.role === 'user' ? 'you' : 'tripSync',
    text: message.text,
  }))
  const sending = Boolean(durable.pending)
  const send = async () => {
    const text = draft.trim()
    if (!text || sending) return
    setDraft('')
    const result = await durable.send({ text })
    if (result?.preserveDraft) setDraft(text)
  }
  const deleteThread = async () => {
    if (window.confirm('Delete this private conversation? It will no longer be available.')) await durable.deleteConversation()
  }
  return <section className="chatPanel">
    <header><div><span className="aiAvatar">C</span><div><h2>Cadensy</h2><p>Just for you · not shared with the group</p></div></div><div className="chatHeaderActions"><button type="button" className="changeCancelAction" aria-label="Delete personal Cadensy conversation" title="Delete chat" onClick={deleteThread} disabled={!durable.conversation || sending}>Delete chat</button><Badge>My AI</Badge></div></header>
    <div className="messages">
      <ChatBubble from="tripSync">This conversation is just between us. Ask about the plan, flag fatigue or weather, or request a change — nothing reaches the group until I have checked what it affects.</ChatBubble>
      {durable.nextBefore !== null && <button type="button" className="changeCancelAction" onClick={durable.loadOlder}>Load earlier messages</button>}
      {messages.map((message, index) => <ChatBubble from={message.from} key={message.id || `${message.from}-${index}`}>{message.text}</ChatBubble>)}
      {sending && <ChatBubble from="tripSync">{durable.pending?.submissionId ? 'Request saved. Waiting for Cadensy…' : 'Sending request…'}</ChatBubble>}
      {durable.error && <div className="assistantError"><p>{durable.error.text}</p>{durable.error.retryable && <button type="button" className="changeCancelAction" onClick={durable.retryPending}>Check saved request</button>}{durable.error.recoverable && durable.pending?.submissionId && <button type="button" className="changeCancelAction" onClick={durable.recoverPending}>Recover expired request</button>}</div>}
      {!durable.loading && !durable.runtimeAvailable && <p className="assistantOptionNote">Assistant delivery is unavailable here. You can review saved history, but new messages cannot be sent.</p>}
      {!durable.loading && !sending && messages.length === 0 && <p className="assistantOptionNote">No saved messages yet.</p>}
    </div>
    <div className="chatComposer"><input value={draft} disabled={!durable.runtimeAvailable} onChange={event => setDraft(event.target.value)} onKeyDown={event => event.key === 'Enter' && send()} placeholder="Message Cadensy..."/><button type="button" className="sendBtn" aria-label="Send message" title="Send message" disabled={sending || !durable.runtimeAvailable || !draft.trim()} onClick={send}>{sending ? '…' : '↑'}</button></div>
  </section>
}

function UpdatesPage() {
  const app = useTripApp()
  const currentTrip = useCurrentTrip()
  const [section, setSection] = useState('all')
  const updates = app.baseUpdates || []
  const showRequests = section === 'all' || section === 'requests'
  const showActivity = section === 'all' || section === 'activity'
  return <TripShell>
    <div className="updatesHeadingWrap">
      <div className="pageHeading editorialPageHeading"><div><span className="eyebrow">Updates</span><h1>Trip notes</h1></div></div>
      <div className="updatesFilterBar" role="tablist" aria-label="Updates view">
        {[
          ['all', 'All'],
          ['requests', 'Change requests'],
          ['activity', `Activity (${updates.length})`],
        ].map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={section === key} className={cx('updatesFilterTab', section === key && 'active')} onClick={() => setSection(key)}>{label}</button>
        ))}
      </div>
    </div>
    {app.loading.initial && <div className="planNotice"><span>…</span><div><strong>Loading updates</strong><p>Fetching notices and change requests from the backend.</p></div></div>}
    {app.error && <div className="planNotice"><span>!</span><div><strong>Backend request failed</strong><p>{app.error}</p></div><button type="button" onClick={app.refreshAll}>Retry</button></div>}
    <section className="updatesList">
      {showRequests && <OrganizerChangeRequests app={app} tripId={currentTrip.id} />}
      {showActivity && (updates.length ? <div className="updatesFeedCard">{updates.map(item => <article className="updateRow" key={item.id}><span className={`updateIcon ${item.kind}`}>{item.icon}</span><div><h3>{item.title}</h3><p>{item.body}</p>{item.itemId && <Link className="objectLink" to={tripPlanHref(currentTrip.id, item.itemId)}>View activity →</Link>}</div><time>{item.time}</time></article>)}</div>
        : <div className="emptyState quietEmptyState"><span></span><h2>No updates yet</h2><p>Activity for this trip will appear here once members join and preferences arrive.</p></div>)}
    </section>
  </TripShell>
}

const DIET_TAGS = ['vegetarian', 'vegan', 'halal', 'gluten_free']
const AVOID_TAGS = ['museum', 'nightlife', 'outdoor', 'shopping', 'family', 'music', 'seafood']

const defaultParams = kind => ({
  time_window: { earliest_hour: 9 },
  budget_ceiling: { max_total_per_person: 650 },
  walk_limit: { max_km_per_day: 3, scope: 'planned_transfers' },
  dietary: { required_tags: [] },
  date_range: { start: null, end: null },
  avoid_tag: { tags: [] },
}[kind] || {})

const labelFor = kind => ALL_CONSTRAINT_KINDS.find(entry => entry.kind === kind)?.label || kind
const hourText = value => {
  if (value === null || value === undefined || value === '') return null
  const hour = Number(value)
  const suffix = hour >= 12 ? 'PM' : 'AM'
  return `${hour % 12 || 12}:00 ${suffix}`
}
const constraintSummary = entry => {
  const params = entry.params || {}
  if (entry.kind === 'time_window') {
    const parts = []
    const earliest = hourText(params.earliest_hour)
    const latest = hourText(params.latest_hour)
    if (earliest) parts.push(`No activities before ${earliest}`)
    if (latest) parts.push(`No activities after ${latest}`)
    return parts.join('. ') || 'Time limit set'
  }
  if (entry.kind === 'budget_ceiling') return `Trip total must stay at or below $${params.max_total_per_person ?? 0}`
  if (entry.kind === 'walk_limit') {
    const distance = parseWalkingDistance(params.max_km_per_day)
    if (params.scope !== 'planned_transfers') return `${distance == null ? 'Previous walking limit' : distance + ' km/day'} · Scope needs confirmation`
    return distance == null ? 'Planned walking limit not available' : `Up to ${distance} km/day of planned walking`
  }
  if (entry.kind === 'dietary') return (params.required_tags || []).length ? `Meals must support ${(params.required_tags || []).map(tag => tag.replace('_', ' ')).join(', ')}` : 'Dietary requirement set'
  if (entry.kind === 'date_range') return [params.start, params.end].filter(Boolean).length ? `Available from ${params.start || 'any start'} to ${params.end || 'any end'}` : 'Date limit set'
  if (entry.kind === 'avoid_tag') return (params.tags || []).length ? `Avoid ${(params.tags || []).join(', ')}` : 'Avoidance rule set'
  return 'Requirement set'
}

const constraintDraftProblem = draft => {
  const params = draft?.params || {}
  if (draft?.kind === 'time_window') {
    const earliest = params.earliest_hour
    const latest = params.latest_hour
    if (earliest === null && latest === null) return 'Choose a not-before or not-after time.'
    if (earliest !== null && earliest !== undefined && latest !== null && latest !== undefined && latest < earliest) {
      return 'The end of the time window cannot be earlier than the start.'
    }
    return ''
  }
  if (draft?.kind === 'budget_ceiling') return params.max_total_per_person === null || params.max_total_per_person === undefined ? 'Choose a maximum total budget.' : ''
  if (draft?.kind === 'walk_limit') return params.scope !== 'planned_transfers' ? 'Confirm the planned walking scope before saving.' : parseWalkingDistance(params.max_km_per_day) === null ? 'Choose a valid non-negative daily walking limit.' : ''
  if (draft?.kind === 'dietary') return (params.required_tags || []).length ? '' : 'Choose at least one dietary tag.'
  if (draft?.kind === 'date_range') return params.start || params.end ? '' : 'Choose an available date range.'
  if (draft?.kind === 'avoid_tag') return (params.tags || []).length ? '' : 'Choose at least one thing to avoid.'
  return ''
}

function ConstraintParams({ kind, params, onChange, allowedRange = null, legacyWalking = false }) {
  const set = (key, value) => onChange({ ...params, [key]: value })
  const minDate = toISODate(allowedRange?.start)
  const maxDate = toISODate(allowedRange?.end)
  const toggle = (key, tag) => {
    const list = params[key] || []
    set(key, list.includes(tag) ? list.filter(item => item !== tag) : [...list, tag])
  }
  if (kind === 'time_window') return <div className="constraintParams">
    <label>Not before<input type="number" min="0" max="23" value={params.earliest_hour ?? ''} onChange={e => set('earliest_hour', e.target.value === '' ? null : Number(e.target.value))}/></label>
    <label>Not after<input type="number" min="0" max="24" value={params.latest_hour ?? ''} onChange={e => set('latest_hour', e.target.value === '' ? null : Number(e.target.value))}/></label>
  </div>
  if (kind === 'budget_ceiling') return <div className="constraintParams">
    <label>No more than<input type="number" min="0" value={params.max_total_per_person ?? ''} onChange={e => set('max_total_per_person', Number(e.target.value))}/></label>
  </div>
  if (kind === 'walk_limit') return <PlannedWalkingField value={params.max_km_per_day} onChange={value => set('max_km_per_day', value)}
    requiresReconfirmation={legacyWalking} confirmed={params.scope === 'planned_transfers'}
    onConfirm={checked => set('scope', checked ? 'planned_transfers' : undefined)}/>
  if (kind === 'dietary') return <div className="constraintParams tagRow">
    {DIET_TAGS.map(tag => <button type="button" key={tag} className={cx('tagChip', (params.required_tags || []).includes(tag) && 'on')} onClick={() => toggle('required_tags', tag)}>{tag.replace('_', ' ')}</button>)}
  </div>
  if (kind === 'avoid_tag') return <div className="constraintParams tagRow">
    {AVOID_TAGS.map(tag => <button type="button" key={tag} className={cx('tagChip', (params.tags || []).includes(tag) && 'on')} onClick={() => toggle('tags', tag)}>{tag}</button>)}
  </div>
  return <div className="constraintParams">
    <label>From<input type="date" min={minDate || undefined} max={maxDate || undefined} value={params.start || ''} onChange={e => set('start', e.target.value || null)}/></label>
    <label>Until<input type="date" min={minDate || undefined} max={maxDate || undefined} value={params.end || ''} onChange={e => set('end', e.target.value || null)}/></label>
  </div>
}

function blankPreferenceDraft(tripCurrency = 'USD') {
  return {
    preferredRange: { start: null, end: null },
    availableRange: { start: null, end: null },
    idealBudget: '',
    maxBudget: '',
    currency: String(tripCurrency || 'USD').trim().toUpperCase() || 'USD',
    budgetVisibility: 'planning_only',
    pace: '',
    interests: [],
    interestSelections: [],
    places: [],
    budgetConversion: null,
    hardConstraintsConfirmation: '',
  }
}

function PreferencesPage() {
  const app = useTripApp()
  const currentTrip = useCurrentTrip()
  const navigate = useNavigate()
  const [joinNotice] = useState(() => {
    if (typeof window === 'undefined') return ''
    const notice = window.sessionStorage.getItem('cadensy.joinNotice') || ''
    if (notice) window.sessionStorage.removeItem('cadensy.joinNotice')
    return notice
  })

  const scopeKey = `${currentTrip?.id || ''}:${app.membershipId || ''}:${app.currentUser?.id || ''}`
  const initialTripCurrency = String(currentTrip?.currency || 'USD').trim().toUpperCase() || 'USD'

  // Separated state buckets (Task 2L / FE-02):
  // 1. Local Preference Draft (isolated per Trip + Membership; never leaks previous trip)
  const [form, setForm] = useState(() => blankPreferenceDraft(initialTripCurrency))
  const [availabilityMode, setAvailabilityMode] = useState('full')
  const [constraints, setConstraints] = useState([])
  const [conflicts, setConflicts] = useState([])
  const [picking, setPicking] = useState(false)
  const [draft, setDraft] = useState(null)
  const [customInterestInput, setCustomInterestInput] = useState('')
  const [placeDraft, setPlaceDraft] = useState({ ...EMPTY_PLACE_DRAFT })
  const [writePending, setWritePending] = useState(false)
  const writeRef = useRef(null)
  const [interestCapNotice, setInterestCapNotice] = useState('')
  const [budgetError, setBudgetError] = useState('')
  const [confirmationError, setConfirmationError] = useState('')
  const [saveBlockError, setSaveBlockError] = useState('')
  const [pendingCurrencySwitch, setPendingCurrencySwitch] = useState(null)
  const [draggingSlider, setDraggingSlider] = useState(false)
  const [lockedSliderSpec, setLockedSliderSpec] = useState(null)

  // 2. Member Preference Server State (FE-02: initialHydrated gates all mutations)
  const [initialHydrated, setInitialHydrated] = useState(false)
  const [prefLoadState, setPrefLoadState] = useState({ status: 'loading', error: '' })
  const [prefReloadNonce, setPrefReloadNonce] = useState(0)

  // 3. Public Destination Knowledge & FX State (tracks requestedCurrency for FE-03)
  const [knowledgeState, setKnowledgeState] = useState({
    status: 'loading',
    data: null,
    requestedCurrency: null,
  })
  const knownTripCurrency = knowledgeState.data?.trip_id === currentTrip?.id
    ? knowledgeState.data?.trip_currency
    : currentTrip?.setupCurrency
  const tripCurrency = String(knownTripCurrency || initialTripCurrency).trim().toUpperCase() || 'USD'

  const dirtyPrefFormRef = useRef(false)
  const initialHydratedRef = useRef(false)
  const scopeKeyRef = useRef(scopeKey)
  const renderedScopeRef = useRef(scopeKey)
  renderedScopeRef.current = scopeKey
  const mountedRef = useRef(false)
  useEffect(() => {
    mountedRef.current = true
    return () => { mountedRef.current = false; writeRef.current = null }
  }, [])
  const prefReqSeqRef = useRef(0)
  const dkReqSeqRef = useRef(0)

  // A plan record can exist before the first generation attempt. Preferences
  // remain editable after generation; saving marks the current plan for refresh.
  const planGenerated = Boolean(app.planId && (app.days || []).some(day => (day.items || []).length > 0))
  const tripRange = useMemo(() => ({
    start: fromISODate(currentTrip?.preferredStartDate),
    end: fromISODate(currentTrip?.preferredEndDate),
  }), [currentTrip?.preferredEndDate, currentTrip?.preferredStartDate])

  // Reset local draft, hydration readiness & fence refs cleanly when switching Trip or Membership (FE-02).
  useEffect(() => {
    if (scopeKeyRef.current !== scopeKey) {
      scopeKeyRef.current = scopeKey
      dirtyPrefFormRef.current = false
      initialHydratedRef.current = false
      prefReqSeqRef.current += 1
      dkReqSeqRef.current += 1
      setInitialHydrated(false)
      setForm(blankPreferenceDraft(tripCurrency))
      setAvailabilityMode('full')
      setPendingCurrencySwitch(null)
      setBudgetError('')
      setConfirmationError('')
      setSaveBlockError('')
      setInterestCapNotice('')
      setCustomInterestInput('')
      setPlaceDraft({ ...EMPTY_PLACE_DRAFT })
      writeRef.current = null
      setWritePending(false)
      setConstraints([])
      setConflicts([])
      setDraft(null)
      setPicking(false)
      setDraggingSlider(false)
      setLockedSliderSpec(null)
      setPrefLoadState({ status: 'loading', error: '' })
      setKnowledgeState({ status: 'loading', data: null, requestedCurrency: null })
    }
  }, [scopeKey, tripCurrency])

  // Load Member Preference Server State (scope-fenced; locks edits until initial hydration succeeds;
  // preserves dirty-draft protection on subsequent background refreshes).
  useEffect(() => {
    if (!currentTrip) {
      initialHydratedRef.current = false
      setInitialHydrated(false)
      setPrefLoadState({ status: 'loading', error: '' })
      return undefined
    }
    if (writeRef.current) return undefined
    const reqSeq = ++prefReqSeqRef.current
    const reqScope = scopeKey
    let cancelled = false
    if (!initialHydratedRef.current) {
      setPrefLoadState({ status: 'loading', error: '' })
    }
    app.loadMyPreferences()
      .then(data => {
        if (cancelled || writeRef.current || reqScope !== renderedScopeRef.current || reqScope !== scopeKeyRef.current || reqSeq !== prefReqSeqRef.current) return
        setConstraints(data.constraints || [])
        setPrefLoadState({ status: 'ready', error: '' })
        if (dirtyPrefFormRef.current) return
        const isFirstHydration = !initialHydratedRef.current
        const pref = data.preference
        const savedAvailability = {
          start: fromISODate(pref?.available_start_date) || tripRange.start,
          end: fromISODate(pref?.available_end_date) || tripRange.end,
        }
        setAvailabilityMode(
          savedAvailability.start && savedAvailability.end
          && sameDay(savedAvailability.start, tripRange.start)
          && sameDay(savedAvailability.end, tripRange.end)
            ? 'full'
            : 'limited'
        )
        setForm(current => hydratePreferenceForm({
          current,
          preference: pref,
          savedAvailability,
          tripRange,
          tripCurrency,
        }))
        if (isFirstHydration) {
          initialHydratedRef.current = true
          setInitialHydrated(true)
        }
      })
      .catch(err => {
        if (cancelled || writeRef.current || reqScope !== renderedScopeRef.current || reqScope !== scopeKeyRef.current || reqSeq !== prefReqSeqRef.current) return
        setPrefLoadState({
          status: 'error',
          error: err?.message || 'Could not load your saved preferences.',
        })
      })
    return () => { cancelled = true }
  }, [app.collaborationSeq, app.loadMyPreferences, currentTrip, prefReloadNonce, scopeKey, tripCurrency, tripRange])

  const activeCurrency = String(form.currency || tripCurrency || 'USD').trim().toUpperCase() || 'USD'

  // Load Public Destination Knowledge + Budget Guide + FX (scope-fenced; tracks requestedCurrency for FE-03).
  useEffect(() => {
    if (!currentTrip) return undefined
    const reqSeq = ++dkReqSeqRef.current
    const reqScope = scopeKey
    const reqCurrency = activeCurrency
    let cancelled = false
    setKnowledgeState(prev => ({
      status: 'loading',
      data: prev.data,
      requestedCurrency: reqCurrency,
    }))
    app.loadDestinationKnowledge(reqCurrency)
      .then(data => {
        if (cancelled || reqScope !== scopeKeyRef.current || reqSeq !== dkReqSeqRef.current) return
        setKnowledgeState({ status: 'ready', data, requestedCurrency: reqCurrency })
      })
      .catch(() => {
        if (cancelled || reqScope !== scopeKeyRef.current || reqSeq !== dkReqSeqRef.current) return
        setKnowledgeState({ status: 'error', data: null, requestedCurrency: reqCurrency })
      })
    return () => { cancelled = true }
  }, [activeCurrency, app.loadDestinationKnowledge, currentTrip, scopeKey])

  // All derived values & hooks stay ABOVE any conditional return (FE-02 Rules of Hooks).
  const selections = useMemo(
    () => (Array.isArray(form.interestSelections) ? form.interestSelections : []),
    [form.interestSelections]
  )
  const interestsAtCap = selections.length >= 3

  const dk = knowledgeState.data
  const fxLoadingForCurrency =
    knowledgeState.status === 'loading' && knowledgeState.requestedCurrency === activeCurrency

  // FE-04: Incomplete limited availability shows per-day guide only (never falls back to full trip days).
  const limitedDays = availabilityMode === 'limited'
    ? calculateParticipationDays(form.availableRange?.start, form.availableRange?.end)
    : null
  const isLimitedIncomplete = availabilityMode === 'limited' && limitedDays === null
  const participationDays = isLimitedIncomplete
    ? null
    : (limitedDays || calculateParticipationDays(tripRange.start, tripRange.end) || dk?.trip_duration_days || 1)
  const guideMode = isLimitedIncomplete ? 'daily_only' : 'total'

  const scaledGuide = useMemo(() => scaleBudgetGuide({
    guide: dk?.budget_guide,
    guideToMemberFx: fxLoadingForCurrency ? null : dk?.fx_quotes?.guide_to_member,
    memberCurrency: activeCurrency,
    participationDays,
    guideMode,
  }), [activeCurrency, dk?.budget_guide, dk?.fx_quotes?.guide_to_member, fxLoadingForCurrency, guideMode, participationDays])

  const liveSliderSpec = useMemo(() => computeSliderSpec({
    scaledGuide,
    currency: activeCurrency,
  }), [activeCurrency, scaledGuide])

  const releaseSliderDrag = () => {
    setDraggingSlider(false)
    setLockedSliderSpec(null)
  }

  const formLocked = !initialHydrated || writePending

  const handleInviteNavigation = event => {
    // Modified clicks open a separate tab and leave this editor mounted.
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
    const hasUnsavedChanges = dirtyPrefFormRef.current || Boolean(draft) || Boolean(customInterestInput.trim()) || Boolean(pendingCurrencySwitch) || Boolean(placeDraft.id != null || placeDraft.name.trim())
    if (writeRef.current) { event.preventDefault(); return }
    if (hasUnsavedChanges && !window.confirm('You have unsaved preferences or a requirement in progress. Discard these changes and leave Preferences?')) {
      event.preventDefault()
    }
  }

  const set = (key, value) => {
    if (!initialHydratedRef.current) return
    dirtyPrefFormRef.current = true
    setSaveBlockError('')
    setForm(current => ({ ...current, [key]: value }))
  }

  const applySelections = nextSelections => {
    if (!initialHydratedRef.current) return
    dirtyPrefFormRef.current = true
    setSaveBlockError('')
    setForm(current => ({
      ...current,
      interestSelections: nextSelections,
      interests: nextSelections.map(item => item.label),
    }))
  }

  const handleToggleCandidate = candidate => {
    if (!initialHydratedRef.current) return
    const result = toggleStructuredInterest(selections, candidate, 3)
    if (result.capped) {
      setInterestCapNotice('You can choose up to 3 interests. Remove one to pick another.')
      return
    }
    setInterestCapNotice('')
    applySelections(result.selections)
  }

  const handleAddCustomInterest = () => {
    if (!initialHydratedRef.current) return
    const result = addCustomInterestSelection(selections, customInterestInput, 3)
    if (result.error) {
      setInterestCapNotice(result.error)
      return
    }
    setInterestCapNotice('')
    setCustomInterestInput('')
    applySelections(result.selections)
  }

  const handleRemoveSelection = index => {
    if (!initialHydratedRef.current) return
    setInterestCapNotice('')
    applySelections(removeStructuredInterest(selections, index))
  }

  const handleCurrencySelect = nextCurrency => {
    if (!initialHydratedRef.current) return
    const cleaned = String(nextCurrency || tripCurrency).trim().toUpperCase()
    if (cleaned === activeCurrency) return
    setSaveBlockError('')
    if (shouldConfirmCurrencySwitch(form.idealBudget, form.maxBudget)) {
      setPendingCurrencySwitch(cleaned)
      return
    }
    setBudgetError('')
    set('currency', cleaned)
  }

  const confirmCurrencySwitch = () => {
    if (!initialHydratedRef.current || !pendingCurrencySwitch) return
    dirtyPrefFormRef.current = true
    setBudgetError('')
    setSaveBlockError('')
    setForm(current => ({
      ...current,
      currency: pendingCurrencySwitch,
      idealBudget: '',
      maxBudget: '',
    }))
    setPendingCurrencySwitch(null)
  }

  const cancelCurrencySwitch = () => {
    setSaveBlockError('')
    setPendingCurrencySwitch(null)
  }

  const beginWrite = () => {
    if (writeRef.current) return null
    const token = {}
    writeRef.current = token
    // A GET started before a mutation cannot overwrite the resulting snapshot.
    prefReqSeqRef.current += 1
    setWritePending(true)
    return token
  }
  const endWrite = token => {
    if (writeRef.current !== token || !mountedRef.current || scopeKey !== renderedScopeRef.current) return
    writeRef.current = null
    setWritePending(false)
    setPrefReloadNonce(n => n + 1)
  }
  const startDraft = kind => {
    if (!initialHydratedRef.current) return
    setPicking(false)
    setSaveBlockError('')
    setDraft({ kind, params: defaultParams(kind), importance: 'required', original_text: '', visibility: 'planning_only' })
  }

  const editWalking = entry => {
    setPicking(false)
    setDraft({ ...entry, params: { ...entry.params }, editingId: entry.id, legacyWalking: entry.params?.scope !== 'planned_transfers' })
  }
  const commitDraft = async () => {
    if (!initialHydratedRef.current || !draft || draft.uncertain) return
    const problem = constraintDraftProblem(draft)
    if (problem) {
      app.notify(problem)
      return
    }
    const token = beginWrite()
    if (!token) return
    const actionScope = scopeKey
    const { kind, importance, original_text, visibility, editingId } = draft
    const params = kind === 'walk_limit' ? { ...draft.params, max_km_per_day: parseWalkingDistance(draft.params.max_km_per_day) } : draft.params
    const payload = { kind, params, importance, original_text, visibility }
    try {
      const result = editingId
        ? await app.updateConstraint(editingId, { params, importance, visibility })
        : await app.addConstraint(payload)
      if (!mountedRef.current || actionScope !== renderedScopeRef.current || actionScope !== scopeKeyRef.current) return
      setConstraints(current => editingId
        ? current.map(entry => entry.id === editingId ? { ...entry, params, importance, visibility } : entry)
        : [...current, { id: result.id, ...payload }])
      setConflicts(result.conflicts || [])
      setDraft(null)
      setConfirmationError('')
      setSaveBlockError('')
      app.notify(result.conflicts?.length ? 'Saved — it clashes with parts of the plan' : 'Saved')
    } catch (error) {
      if (!mountedRef.current || actionScope !== renderedScopeRef.current) return
      if (!error?.status || error.status >= 500) {
        setDraft(current => current ? { ...current, uncertain: true } : current)
        setSaveBlockError('Could not confirm the requirement write. Check your saved requirements after they reload. Cancel this editor before retrying.')
      } else setSaveBlockError('Could not save the requirement. Review your entries and try again.')
    } finally { endWrite(token) }
  }

  const drop = async id => {
    if (!initialHydratedRef.current) return
    const token = beginWrite()
    if (!token) return
    const actionScope = scopeKey
    try {
      await app.deleteConstraint(id)
      if (!mountedRef.current || actionScope !== renderedScopeRef.current || actionScope !== scopeKeyRef.current) return
      setConstraints(current => current.filter(entry => entry.id !== id))
      setConflicts(current => current.filter(entry => entry.constraint_id !== id))
    } catch { /* handled upstream */ } finally { endWrite(token) }
  }

  const save = async () => {
    if (!currentTrip || !initialHydratedRef.current || writeRef.current) return
    setBudgetError('')
    setConfirmationError('')
    setSaveBlockError('')

    if (placeDraft.id != null || placeDraft.name.trim()) {
      setSaveBlockError('Add or finish editing your place, or clear the entry before saving.')
      return
    }
    if ((form.places || []).some(place => !['required', 'preferred'].includes(place.intent))) {
      setSaveBlockError('A saved place has an unknown priority. Edit or remove it before saving.')
      return
    }
    const blocker = preferenceSaveBlocker({
      prefLoadStatus: prefLoadState.status,
      pendingCurrencySwitch,
      constraintDraft: draft,
      idealBudget: form.idealBudget,
      maxBudget: form.maxBudget,
      hardConstraintsConfirmation: form.hardConstraintsConfirmation,
      constraints,
    })
    if (blocker) {
      if (blocker.field === 'budget') {
        setBudgetError(blocker.message)
      } else if (blocker.field === 'confirmation') {
        setConfirmationError(blocker.message)
      } else {
        setSaveBlockError(blocker.message)
        app.notify(blocker.message)
      }
      return
    }

    const availability = availabilityMode === 'full' ? tripRange : form.availableRange
    if (!tripRange.start || !tripRange.end || !availability.start || !availability.end) {
      app.notify('Choose your availability within the Trip Dates')
      return
    }

    const token = beginWrite()
    if (!token) return
    const saveScope = scopeKey
    const saveTripId = currentTrip.id
    const savedVisibility = form.budgetVisibility
    try {
      await app.saveMyPreferences(buildPreferenceSavePayload({
        form,
        availability,
        tripRange,
        tripCurrency,
        toISODate,
      }))
      // FE-02: Fence async post-save state & navigation to the originating Trip + Membership scope.
      if (!mountedRef.current || saveScope !== renderedScopeRef.current || saveScope !== scopeKeyRef.current) return
      dirtyPrefFormRef.current = false
      app.submitPreferencesFor(saveTripId)
      app.notify(preferenceSavedNotice(savedVisibility))
      navigate(tripHref(saveTripId, 'plan'), { replace: true })
    } catch (error) {
      if (!mountedRef.current || saveScope !== renderedScopeRef.current || saveScope !== scopeKeyRef.current) return
      const code = error?.body?.detail?.code
      const placeErrors = {
        invalid_place_request: 'Check your requested places.',
        invalid_place_request_name: 'Check the name of each requested place.',
        invalid_place_request_intent: 'Check the priority of each requested place.',
        invalid_place_request_authorization: 'Review external planning permissions for your places.',
        too_many_place_requests: 'Choose up to 6 places.',
      }
      setSaveBlockError(Object.hasOwn(placeErrors, code) ? placeErrors[code] + ' Your edits are still here.' : 'Could not confirm your preferences were saved. Your edits are still here. Review and retry.')
    } finally { endWrite(token) }
  }

  if (!currentTrip || scopeKeyRef.current !== scopeKey) return <TripShell />

  const catalog = dk?.experience_catalog
  const catalogItems = Array.isArray(catalog?.items) ? catalog.items : []
  const destinationLabel = dk?.destination?.canonical_name || currentTrip.destination || 'your destination'

  const activeSliderSpec = draggingSlider && lockedSliderSpec ? lockedSliderSpec : liveSliderSpec
  const currencyOptions = currencyOptionsForTrip(tripCurrency, activeCurrency)
  const rawMemberToTripFx = dk?.fx_quotes?.member_to_trip
  const memberToTripFxValid =
    !fxLoadingForCurrency && isFxQuoteValidForPair(rawMemberToTripFx, activeCurrency, tripCurrency)
  const isCrossCurrency = activeCurrency !== tripCurrency

  const idealCheck = parseBudgetInput(form.idealBudget)
  const maxCheck = parseBudgetInput(form.maxBudget)
  const idealParsed = idealCheck.status === 'valid' ? idealCheck.value : null
  const maxParsed = maxCheck.status === 'valid' ? maxCheck.value : null
  const idealAboveSlider =
    activeSliderSpec.available && idealParsed !== null && idealParsed > activeSliderSpec.max
  const maxAboveSlider =
    activeSliderSpec.available && maxParsed !== null && maxParsed > activeSliderSpec.max

  const showNeedsPanel =
    form.hardConstraintsConfirmation === 'specific' ||
    constraints.length > 0 ||
    Boolean(draft) ||
    picking

  return <TripShell onBeforeNavigate={handleInviteNavigation}>
    <div className={cx('preferenceWrap', 'editorialForm', 'pe2Wrap')}>
      <div className="pageHeading">
        <div>
          <span className="eyebrow">{currentTrip.name || 'My preferences'}</span>
          <h1>My preferences</h1>
          <p>Share your own choices for this trip.</p>
          {joinNotice && <p>{joinNotice}</p>}
        </div>
      </div>

      <TripSetupSummary
        trip={currentTrip}
        currency={knownTripCurrency}
        organizer={app.currentUser?.role === 'organizer'}
        inviteHref={tripHref(currentTrip.id, 'invite')}
        onInvite={handleInviteNavigation}
      />
      {prefLoadState.status === 'error' && (
        <div className="pe2RetryBanner" role="alert">
          <div>
            <strong>Could not load your saved preferences</strong>
            <p>{prefLoadState.error} Retry so we do not overwrite any previously saved choices.</p>
          </div>
          <Button type="button" onClick={() => setPrefReloadNonce(n => n + 1)}>Retry</Button>
        </div>
      )}

      <section className="preferenceCard preferenceFlow pe2Flow">
        <fieldset
          className="pe2FormFieldset"
          disabled={formLocked}
          aria-busy={prefLoadState.status === 'loading'}
          data-hydrated={initialHydrated ? 'true' : 'false'}
        >
        {/* 1. Discover [Destination] */}
        <div className="wide pe2Section" data-section="discover">
          <div className="pe2SectionHeader">
            <div>
              <span className="pe2StepLabel">1 · Destination experiences</span>
              <h2>Discover {destinationLabel}</h2>
              <p className="pe2Subcopy">Pick local experience types that excite you. Choose up to 3 interests total across local cards, general chips, and custom entries.</p>
            </div>
            <span className="pe2Counter" aria-live="polite">Selected {selections.length} of 3</span>
          </div>

          {selections.length > 0 && (
            <div className="pe2SelectedBar" aria-label="Selected interests">
              {selections.map((item, idx) => (
                <span className="pe2SelectedPill" key={`${item.kind}-${item.experience_id || item.label}-${idx}`}>
                  <span>{item.label}</span>
                  <button
                    type="button"
                    className="pe2PillRemove"
                    aria-label={`Remove ${item.label}`}
                    onClick={() => handleRemoveSelection(idx)}
                  >×</button>
                </span>
              ))}
            </div>
          )}

          {knowledgeState.status === 'loading' && catalogItems.length === 0 && (
            <p className="pe2MutedNote">Loading destination experiences for {destinationLabel}…</p>
          )}

          {catalogItems.length > 0 && (
            <div className="pe2CardGrid">
              {catalogItems.map(item => {
                const candidate = selectionFromCatalogItem(item, catalog?.destination_key)
                const selected = isSelectionActive(selections, candidate)
                return (
                  <button
                    type="button"
                    key={item.experience_id}
                    disabled={interestsAtCap && !selected}
                    aria-pressed={selected}
                    className={cx('pe2ExpCard', selected && 'selected')}
                    onClick={() => handleToggleCandidate(candidate)}
                  >
                    <span className="pe2ExpIcon"><ExperienceIcon iconKey={item.icon_key} /></span>
                    <span className="pe2ExpText">
                      <strong>{item.title}</strong>
                      <small>{item.description}</small>
                    </span>
                    <b className="pe2ExpCheck" aria-hidden="true">✓</b>
                  </button>
                )
              })}
            </div>
          )}

          {knowledgeState.status !== 'loading' && catalogItems.length === 0 && (
            <p className="pe2MutedNote" data-testid="catalog-missing-note">
              Destination-specific suggestions are not available for {destinationLabel} yet. You can still choose general interests or add your own below.
            </p>
          )}
        </div>

        {/* 2. What else do you enjoy? */}
        <div className="wide pe2Section" data-section="general-interests">
          <span className="pe2StepLabel">2 · General & custom interests</span>
          <h2>What else do you enjoy?</h2>
          <div className="pe2ChipRow">
            {GENERAL_INTEREST_OPTIONS.map(option => {
              const candidate = selectionFromGeneral(option.label)
              const selected = isSelectionActive(selections, candidate)
              return (
                <button
                  type="button"
                  key={option.label}
                  disabled={interestsAtCap && !selected}
                  aria-pressed={selected}
                  className={cx('pe2Chip', selected && 'selected')}
                  onClick={() => handleToggleCandidate(candidate)}
                >
                  <span>{option.label}</span>
                  {selected && <b aria-hidden="true">✓</b>}
                </button>
              )
            })}
          </div>

          <div className="pe2CustomRow">
            <label className="pe2CustomLabel">
              <span>Add a custom interest (optional)</span>
              <small className="pe2MutedNote">Add one experience at a time. Interests guide the itinerary; they do not guarantee a specific stop.</small>
              <div className="pe2CustomInputGroup">
                <input
                  type="text"
                  maxLength={60}
                  value={customInterestInput}
                  placeholder="e.g. Specialty coffee"
                  onChange={e => {
                    setInterestCapNotice('')
                    setCustomInterestInput(e.target.value)
                  }}
                  onKeyDown={e => {
                    if (e.key === 'Enter') {
                      e.preventDefault()
                      handleAddCustomInterest()
                    }
                  }}
                />
                <Button
                  type="button"
                  ghost
                  disabled={interestsAtCap || !customInterestInput.trim()}
                  onClick={handleAddCustomInterest}
                >Add</Button>
              </div>
            </label>
          </div>
          {interestCapNotice && <p className="needsHint" role="status">{interestCapNotice}</p>}
          {selections.length > 0 && <details className="travelIntentDisclosure">
            <summary>Allow external AI to use selected interests (optional)</summary>
            <p className="pe2MutedNote">Selected interests are used in Cadensy planning. You can also allow a de-identified summary of each interest to be processed by the external AI model. This does not grant group visibility or external place research permission.</p>
            {selections.map((item, index) => <label key={index}>
              <input type="checkbox" checked={item.model_disclosure === true} onChange={event => applySelections(selections.map((selection, i) => i === index ? { ...selection, model_disclosure: event.target.checked } : selection))}/>
              {item.label}
            </label>)}
          </details>}
        </div>

        <RequestedPlacesSection places={form.places || []} draft={placeDraft}
          onChange={places => set('places', places)} onDraftChange={value => { if (value.id != null || value.name.trim()) dirtyPrefFormRef.current = true; setPlaceDraft(value); setSaveBlockError('') }}
          disabled={formLocked}/>

        {/* 3. Your travel pace */}
        <div className="wide pe2Section" data-section="pace">
          <span className="pe2StepLabel">3 · Rhythm</span>
          <h2>Your travel pace</h2>
          <fieldset className="pe2PaceGrid">
            <legend className="sr-only">Preferred travel pace</legend>
            {PACE_OPTIONS.map(option => {
              const checked = (form.pace || '') === option.value
              return (
                <label key={option.label} className={cx('pe2PaceCard', checked && 'selected')}>
                  <input
                    type="radio"
                    name="travelPace"
                    value={option.value}
                    checked={checked}
                    onChange={() => set('pace', option.value)}
                  />
                  <span>
                    <strong>{option.label}</strong>
                    <small>{option.description}</small>
                  </span>
                </label>
              )
            })}
          </fieldset>
        </div>

        {/* 4. When can you join? */}
        <div className="wide pe2Section" data-section="availability">
          <span className="pe2StepLabel">4 · Attendance</span>
          <h2>When can you join?</h2>
          <div className="tripDatesCard">
            <span>Trip Dates</span>
            <strong>{formatDateRange(tripRange)}</strong>
            <small>
              Set by trip organizer ·{' '}
              {isLimitedIncomplete
                ? 'Choose your limited dates below'
                : `${participationDays} ${participationDays === 1 ? 'day' : 'days'} selected`}
            </small>
          </div>
          <fieldset className="availabilityChoice">
            <legend>Are you available for the full trip?</legend>
            <label>
              <input
                type="radio"
                name="availability"
                checked={availabilityMode === 'full'}
                onChange={() => {
                  dirtyPrefFormRef.current = true
                  setAvailabilityMode('full')
                  set('availableRange', tripRange)
                }}
              />
              <span><strong>Yes, all dates</strong><small>I am available for the full Trip Dates.</small></span>
            </label>
            <label>
              <input
                type="radio"
                name="availability"
                checked={availabilityMode === 'limited'}
                onChange={() => {
                  dirtyPrefFormRef.current = true
                  setAvailabilityMode('limited')
                  set('availableRange', { start: null, end: null })
                }}
              />
              <span><strong>No, I have limited availability</strong><small>I will choose a window inside the Trip Dates.</small></span>
            </label>
          </fieldset>
          {availabilityMode === 'limited' && (
            <div className="pe2AvailabilityPickerWrap">
              <AvailabilityPicker
                tripRange={tripRange}
                value={form.availableRange}
                onChange={range => set('availableRange', range)}
              />
            </div>
          )}
        </div>

        {/* 5. Your travel budget */}
        <div className="wide pe2Section" data-section="budget">
          <div className="pe2SectionHeader">
            <div>
              <span className="pe2StepLabel">5 · Local spending</span>
              <h2>Your travel budget</h2>
              <p className="pe2Subcopy">
                {isLimitedIncomplete
                  ? 'Approximate local spending per person (select your limited dates above to scale by your days; excludes flights, accommodation, and personal shopping).'
                  : `Approximate total local spending per person for your ${participationDays} ${participationDays === 1 ? 'day' : 'days'} (excludes flights, accommodation, and personal shopping).`}
              </p>
            </div>
            <label className="pe2CurrencySelect">
              <span>Currency</span>
              <select
                aria-label="Budget currency"
                value={activeCurrency}
                onChange={e => handleCurrencySelect(e.target.value)}
              >
                {currencyOptions.map(code => (
                  <option key={code} value={code}>{code}</option>
                ))}
              </select>
            </label>
          </div>

          {pendingCurrencySwitch && (
            <div className="pe2CurrencyConfirm" role="alertdialog" aria-label="Confirm budget currency switch">
              <p>
                Switch budget currency from <strong>{activeCurrency}</strong> to <strong>{pendingCurrencySwitch}</strong>? Your current amounts will be cleared so you can re-enter them in {pendingCurrencySwitch}.
              </p>
              <div className="pe2CurrencyConfirmActions">
                <Button type="button" onClick={confirmCurrencySwitch}>Switch &amp; clear amounts</Button>
                <Button type="button" ghost onClick={cancelCurrencySwitch}>Keep {activeCurrency}</Button>
              </div>
            </div>
          )}

          {/* Budget Guide Card (FE-03 FX loading & provenance, FE-04 daily-only fallback) */}
          <div className="pe2GuideCard" data-guide-status={fxLoadingForCurrency ? 'loading' : scaledGuide.status} data-guide-mode={guideMode}>
            <div className="pe2GuideHeader">
              <strong>
                {isLimitedIncomplete
                  ? 'Daily local spending guide · per day'
                  : `Local spending guide · ${participationDays} ${participationDays === 1 ? 'day' : 'days'}`}
              </strong>
              <span className="pe2GuideTag">Estimate, not a guarantee</span>
            </div>

            {fxLoadingForCurrency ? (
              <p className="pe2MutedNote" data-testid="fx-loading-note">
                Loading spending guide and reference exchange rates for {activeCurrency}…
              </p>
            ) : (scaledGuide.status === 'available' || scaledGuide.status === 'stale') ? (
              <>
                <div className="pe2GuideHeadline">
                  {formatCurrencyAmount(scaledGuide.totalMin, scaledGuide.currency)} – {formatCurrencyAmount(scaledGuide.totalMax, scaledGuide.currency)}
                  <small>{isLimitedIncomplete ? ` per person per day (${scaledGuide.currency})` : ` per person (${scaledGuide.currency})`}</small>
                </div>
                {isLimitedIncomplete && (
                  <p className="pe2MutedNote" data-testid="daily-only-guide-note">
                    Select your start and end dates under “When can you join?” to scale this estimate to your full stay.
                  </p>
                )}
                {scaledGuide.status === 'stale' && (
                  <p className="pe2WarnNote">Guide reference data is past its freshness window and shown for rough orientation only. Enter exact amounts manually below.</p>
                )}
                <div className="pe2GuideBreakdown">
                  <div>
                    <span>Food &amp; drinks</span>
                    <strong>{formatCurrencyAmount(scaledGuide.breakdown.food_drinks.min, scaledGuide.currency)} – {formatCurrencyAmount(scaledGuide.breakdown.food_drinks.max, scaledGuide.currency)}</strong>
                  </div>
                  <div>
                    <span>Activities &amp; admission</span>
                    <strong>{formatCurrencyAmount(scaledGuide.breakdown.activities_admission.min, scaledGuide.currency)} – {formatCurrencyAmount(scaledGuide.breakdown.activities_admission.max, scaledGuide.currency)}</strong>
                  </div>
                  <div>
                    <span>Local transport</span>
                    <strong>{formatCurrencyAmount(scaledGuide.breakdown.local_transport.min, scaledGuide.currency)} – {formatCurrencyAmount(scaledGuide.breakdown.local_transport.max, scaledGuide.currency)}</strong>
                  </div>
                </div>
                <p className="pe2GuideMeta">
                  Excludes flights, accommodation, and personal shopping.
                  {scaledGuide.provenance?.as_of_date ? ` As of ${scaledGuide.provenance.as_of_date}.` : ''}
                  {scaledGuide.fxRate ? (
                    <>
                      {' '}Converted from {scaledGuide.guideCurrency} at reference rate 1 {scaledGuide.guideCurrency} = {Number(scaledGuide.fxRate).toFixed(4)} {scaledGuide.currency}
                      {scaledGuide.fxQuote?.as_of_date ? ` (as of ${scaledGuide.fxQuote.as_of_date}` : ''}
                      {scaledGuide.fxQuote?.source_name ? (
                        <>
                          {scaledGuide.fxQuote?.as_of_date ? ', ' : ' ('}
                          {scaledGuide.fxQuote.source_url ? (
                            <a href={scaledGuide.fxQuote.source_url} target="_blank" rel="noreferrer">{scaledGuide.fxQuote.source_name}</a>
                          ) : scaledGuide.fxQuote.source_name}
                        </>
                      ) : null}
                      {(scaledGuide.fxQuote?.as_of_date || scaledGuide.fxQuote?.source_name) ? ').' : '.'}
                    </>
                  ) : null}
                </p>
                {scaledGuide.provenance?.sources?.length > 0 && (
                  <div className="pe2GuideSources">
                    <span>Sources: </span>
                    {scaledGuide.provenance.sources.map((src, idx) => (
                      <span key={src.url || idx}>
                        {idx > 0 ? ' · ' : ''}
                        <a href={src.url} target="_blank" rel="noreferrer">{src.label}</a>
                      </span>
                    ))}
                  </div>
                )}
              </>
            ) : (
              <p className="pe2MutedNote">
                {scaledGuide.status === 'fx_unavailable'
                  ? `A local spending guide is available in ${scaledGuide.guideCurrency}, but a current exchange rate to ${activeCurrency} is unavailable. Enter your own optional amounts below.`
                  : `No source-backed local spending guide is available for ${destinationLabel} yet. Enter your own optional amounts below.`}
              </p>
            )}
          </div>

          {/* Independent Ideal & Maximum Budget Sliders + Exact Input (FE-05) */}
          <div className="pe2BudgetControls">
            <div className="pe2BudgetField">
              <div className="pe2BudgetFieldHead">
                <label htmlFor="pe2-ideal-budget">Ideal total budget ({activeCurrency})</label>
                <div className="pe2BudgetFieldMeta">
                  <span className="pe2BudgetValueState" data-testid="ideal-budget-state">
                    {idealCheck.status === 'blank'
                      ? 'Not set'
                      : idealCheck.status === 'invalid'
                        ? 'Invalid'
                        : formatCurrencyAmount(idealParsed, activeCurrency)}
                  </span>
                  {form.idealBudget !== '' && (
                    <button
                      type="button"
                      className="pe2ClearBtn"
                      onClick={() => { setBudgetError(''); set('idealBudget', '') }}
                    >Clear</button>
                  )}
                </div>
              </div>
              {activeSliderSpec.available && (
                <input
                  type="range"
                  className={cx('pe2Slider', idealParsed === null && 'unset')}
                  data-unset={idealParsed === null ? 'true' : 'false'}
                  aria-label={`Ideal total budget slider (${activeCurrency})`}
                  aria-valuetext={idealParsed === null ? 'Not set' : formatCurrencyAmount(idealParsed, activeCurrency)}
                  min={activeSliderSpec.min}
                  max={activeSliderSpec.max}
                  step={activeSliderSpec.step}
                  value={idealParsed === null ? 0 : Math.min(activeSliderSpec.max, Math.max(0, idealParsed))}
                  onPointerDown={() => { setDraggingSlider(true); setLockedSliderSpec(liveSliderSpec) }}
                  onPointerUp={releaseSliderDrag}
                  onPointerCancel={releaseSliderDrag}
                  onKeyUp={releaseSliderDrag}
                  onBlur={releaseSliderDrag}
                  onChange={e => {
                    setBudgetError('')
                    set('idealBudget', e.target.value)
                  }}
                />
              )}
              <input
                id="pe2-ideal-budget"
                type="text"
                inputMode="decimal"
                value={form.idealBudget}
                placeholder="Optional (no preference)"
                onChange={e => {
                  setBudgetError('')
                  set('idealBudget', e.target.value)
                }}
              />
              {idealAboveSlider && (
                <small className="pe2MutedNote" data-testid="ideal-above-slider">
                  Above slider range ({formatCurrencyAmount(activeSliderSpec.max, activeCurrency)}) — exact amount preserved.
                </small>
              )}
            </div>

            <div className="pe2BudgetField">
              <div className="pe2BudgetFieldHead">
                <label htmlFor="pe2-max-budget">Maximum acceptable budget ({activeCurrency})</label>
                <div className="pe2BudgetFieldMeta">
                  <span className="pe2BudgetValueState" data-testid="max-budget-state">
                    {maxCheck.status === 'blank'
                      ? 'Not set'
                      : maxCheck.status === 'invalid'
                        ? 'Invalid'
                        : formatCurrencyAmount(maxParsed, activeCurrency)}
                  </span>
                  {form.maxBudget !== '' && (
                    <button
                      type="button"
                      className="pe2ClearBtn"
                      onClick={() => { setBudgetError(''); set('maxBudget', '') }}
                    >Clear</button>
                  )}
                </div>
              </div>
              {activeSliderSpec.available && (
                <input
                  type="range"
                  className={cx('pe2Slider', maxParsed === null && 'unset')}
                  data-unset={maxParsed === null ? 'true' : 'false'}
                  aria-label={`Maximum acceptable budget slider (${activeCurrency})`}
                  aria-valuetext={maxParsed === null ? 'Not set' : formatCurrencyAmount(maxParsed, activeCurrency)}
                  min={activeSliderSpec.min}
                  max={activeSliderSpec.max}
                  step={activeSliderSpec.step}
                  value={maxParsed === null ? 0 : Math.min(activeSliderSpec.max, Math.max(0, maxParsed))}
                  onPointerDown={() => { setDraggingSlider(true); setLockedSliderSpec(liveSliderSpec) }}
                  onPointerUp={releaseSliderDrag}
                  onPointerCancel={releaseSliderDrag}
                  onKeyUp={releaseSliderDrag}
                  onBlur={releaseSliderDrag}
                  onChange={e => {
                    setBudgetError('')
                    set('maxBudget', e.target.value)
                  }}
                />
              )}
              <input
                id="pe2-max-budget"
                type="text"
                inputMode="decimal"
                value={form.maxBudget}
                placeholder="Optional hard ceiling"
                onChange={e => {
                  setBudgetError('')
                  set('maxBudget', e.target.value)
                }}
              />
              {maxAboveSlider && (
                <small className="pe2MutedNote" data-testid="max-above-slider">
                  Above slider range ({formatCurrencyAmount(activeSliderSpec.max, activeCurrency)}) — exact amount preserved.
                </small>
              )}
            </div>
          </div>

          {budgetError && <p className="formError" role="alert">{budgetError}</p>}

          {isCrossCurrency && (
            <div className="pe2FxStatus" data-fx-status={fxLoadingForCurrency ? 'loading' : (memberToTripFxValid ? 'available' : (rawMemberToTripFx?.status || 'unavailable'))}>
              {fxLoadingForCurrency ? (
                <p>Loading reference exchange rate from {activeCurrency} to {tripCurrency}…</p>
              ) : memberToTripFxValid ? (
                <p>
                  Trip currency is <strong>{tripCurrency}</strong>. Your {activeCurrency} budget will be saved in {activeCurrency} and converted using the reference rate 1 {activeCurrency} = {Number(rawMemberToTripFx.rate).toFixed(4)} {tripCurrency}
                  {rawMemberToTripFx.as_of_date ? ` (as of ${rawMemberToTripFx.as_of_date}` : ''}
                  {rawMemberToTripFx.source_name ? (
                    <>
                      {rawMemberToTripFx.as_of_date ? ', ' : ' ('}
                      {rawMemberToTripFx.source_url ? (
                        <a href={rawMemberToTripFx.source_url} target="_blank" rel="noreferrer">{rawMemberToTripFx.source_name}</a>
                      ) : rawMemberToTripFx.source_name}
                    </>
                  ) : null}
                  {(rawMemberToTripFx.as_of_date || rawMemberToTripFx.source_name) ? ').' : '.'}
                </p>
              ) : (
                <p className="pe2WarnNote">
                  Trip currency is <strong>{tripCurrency}</strong>, and a current exchange rate from {activeCurrency} to {tripCurrency} is unavailable. You can still save your {activeCurrency} budget, but an unresolved maximum budget will stay unverified until exchange rates are available.
                </p>
              )}
            </div>
          )}

          <CustomSelect
            className="wide"
            label="Who can see my budget"
            value={form.budgetVisibility}
            onChange={value => set('budgetVisibility', value)}
            options={PREFERENCE_VISIBILITY_OPTIONS}
          />
        </div>

        {/* 6. Additional requirements & privacy */}
        <div className="wide pe2Section" data-section="requirements">
          <span className="pe2StepLabel">6 · Hard constraints &amp; privacy</span>
          <h2>Additional requirements &amp; privacy</h2>
          <fieldset className="availabilityChoice">
            <legend>Do you have any additional non-negotiable requirements?</legend>
            <label>
              <input
                type="radio"
                name="hardConstraintsConfirmation"
                value="none"
                checked={form.hardConstraintsConfirmation === 'none'}
                onChange={() => { setConfirmationError(''); set('hardConstraintsConfirmation', 'none') }}
              />
              <span><strong>No additional requirements</strong><small>I have no extra hard constraints beyond my requested places, dates and budget above.</small></span>
            </label>
            <label>
              <input
                type="radio"
                name="hardConstraintsConfirmation"
                value="specific"
                checked={form.hardConstraintsConfirmation === 'specific'}
                onChange={() => { setConfirmationError(''); set('hardConstraintsConfirmation', 'specific') }}
              />
              <span><strong>I have specific requirements</strong><small>Add at least one structured non-negotiable requirement below.</small></span>
            </label>
          </fieldset>
          {confirmationError && <p className="formError" role="alert">{confirmationError}</p>}

          <div className="privacyBox" data-testid="privacy-notice-box"><div><strong>Private by default</strong><p>{PRIVACY_NOTICE_BODY}</p></div><Badge tone="green">Protected</Badge></div>

          {showNeedsPanel && <div className="needsPanel">
            <label>Additional non-negotiable requirements</label>
            <p className="needsHint">Add other personal requirements here. Requested places, dates and budget are already captured above.</p>
            {constraints.map(entry => <div className={cx('needRow', 'savedNeed', entry.kind === 'walk_limit' && 'travelWalkingRow')} key={entry.id}>
              <div><strong>{labelFor(entry.kind)}</strong><small>{constraintSummary(entry)}</small><small className="needVisibility">Visible to: {visibilityLabel(entry.visibility)}</small></div>
              <Badge tone={entry.importance === 'required' ? 'orange' : 'blue'}>{entry.importance}</Badge>
              {entry.kind === 'walk_limit' && <button type="button" className="btn btnSecondary" disabled={Boolean(draft)} onClick={() => editWalking(entry)}>{entry.params?.scope === 'planned_transfers' ? 'Edit walking limit' : 'Review walking scope'}</button>}
              <button type="button" className="needRemove" aria-label="Remove" disabled={Boolean(draft)} onClick={() => drop(entry.id)}>×</button>
            </div>)}

            {draft && <div className="needDraft">
              <strong>{labelFor(draft.kind)}</strong>
              <ConstraintParams kind={draft.kind} params={draft.params} allowedRange={tripRange} legacyWalking={draft.legacyWalking} onChange={params => setDraft(current => ({ ...current, params }))}/>
              {!draft.editingId && <label>In your own words
                <input value={draft.original_text} placeholder="Optional" onChange={e => setDraft(current => ({ ...current, original_text: e.target.value }))}/>
              </label>}
              <CustomSelect label="How strict is this?" value={draft.importance} onChange={value => setDraft(current => ({ ...current, importance: value }))} options={[{ value: 'required', label: 'Not negotiable' }, { value: 'flexible', label: 'Prefer, but flexible' }]}/>
              <CustomSelect label="Who can see this?" value={draft.visibility} onChange={value => setDraft(current => ({ ...current, visibility: value }))} options={PREFERENCE_VISIBILITY_OPTIONS}/>
              <div className="needDraftActions"><Button disabled={Boolean(draft.uncertain || constraintDraftProblem(draft))} onClick={commitDraft}>{draft.editingId ? 'Update' : 'Add'}</Button><Button ghost onClick={() => setDraft(null)}>Cancel</Button></div>
            </div>}

            {picking && !draft && <div className="needPicker">
              {ADDITIONAL_CONSTRAINT_KINDS.map(entry => <button type="button" key={entry.kind} onClick={() => startDraft(entry.kind)}>
                <strong>{entry.label}</strong><small>{entry.hint}</small>
              </button>)}
            </div>}

            {!draft && <button type="button" className="needAdd" onClick={() => setPicking(current => !current)}>{picking ? 'Close' : '＋ Add something that is not negotiable'}</button>}
          </div>}
        </div>

        {conflicts.length > 0 && <div className="wide conflictPanel">
          <strong>This clashes with {conflicts.length} {conflicts.length === 1 ? 'part' : 'parts'} of the plan</strong>
          <p>Nothing was changed. You can adjust those blocks, or relax this requirement — that call is yours.</p>
          <ul>{conflicts.map((entry, index) => <li key={`${entry.constraint_id}-${index}`}>
            <span>{entry.item_title || 'The trip total'}</span>
            <small>{entry.day_date ? formatChangeDay(entry.day_date) : 'Whole trip'}{entry.settledness === 'booked' ? ' · already booked' : entry.settledness === 'removed' ? ' · removed' : ''}</small>
          </li>)}</ul>
        </div>}

        {saveBlockError && <p className="wide formError" role="alert">{saveBlockError}</p>}

        {/* 7. Save preferences */}
        <div className="formFooter">
          <span>
            {initialHydrated && prefLoadState.status === 'ready'
              ? (planGenerated ? 'You can still update these. The current plan stays in place and is marked to refresh. Group-approved activities stay protected.' : '')
              : prefLoadState.status === 'error'
                ? 'Retry loading your preferences above before editing or saving.'
                : 'Loading your saved preferences...'}
          </span>
          <Button
            disabled={formLocked || app.loading.action || prefLoadState.status !== 'ready'}
            onClick={save}
          >{app.loading.action ? 'Saving...' : 'Save preferences'}</Button>
        </div>
        </fieldset>
      </section>
    </div>
  </TripShell>
}

function AccountPage({ section = 'profile' }) {
  const app = useTripApp()
  const currentUser = app.currentUser
  const location = useLocation()
  const tabs = useMemo(() => buildWorkspaceNavigationModel({
    currentRoutePath: location.pathname,
    currentUser,
    activeTrip: app.trip || trip || null,
    activeTripId: app.activeTripId,
  }).entries, [app.activeTripId, app.trip, currentUser, location.pathname])
  const pages = {
    profile: {
      eyebrow: 'Account',
      title: 'Profile',
      body: 'Your account identity is used for trip membership and private planning context.',
      cards: [
        ['Display name', currentUser.name],
        ['Email', currentUser.email || 'No email on this account'],
        ['Account type', currentUser.isGuest ? 'Guest access' : 'Cadensy account'],
      ],
    },
    travel: {
      eyebrow: 'Defaults',
      title: 'Travel profile',
      body: 'These defaults will prefill future preference forms without showing private notes to the group.',
      cards: [
        ['Pace', 'Balanced days with room to rest'],
        ['Budget style', 'Mid-range by default'],
        ['Privacy', 'Only Cadensy unless you choose otherwise'],
      ],
    },
    notifications: {
      eyebrow: 'Alerts',
      title: 'Notifications',
      body: 'Choose which trip moments should ask for your attention.',
      cards: [
        ['Decision rounds', 'On'],
        ['Confirmations', 'On'],
        ['Daily summaries', 'Off'],
      ],
    },
    settings: {
      eyebrow: 'Preferences',
      title: 'Settings',
      body: 'Control privacy, display, and account-level defaults for Cadensy.',
      cards: [
        ['Privacy mode', 'Anonymous impact by default'],
        ['Appearance', 'System default'],
        ['Data controls', 'Connects when login is added'],
      ],
    },
  }
  const content = pages[section] || pages.profile
  return <div className="simplePage accountPage">
    <header className="editorialNav glassTop"><Logo/><nav><Link to={workspaceHomeHref()}>MY TRIPS</Link><Link to={workspaceCreateHref()}>NEW TRIP</Link></nav><div className="editorialActions"><ProfileMenu/></div></header>
    <main className="accountShell">
      <aside className="accountSide">
        <span className="profilePhoto accountPhoto">{currentUser.initials}</span>
        <h2>{currentUser.name}</h2>
        <p>{currentUser.email || 'Guest account'}</p>
        <nav>{tabs.map(tab => <Link key={tab.id} className={tab.active ? 'active' : ''} to={tab.href}>{accountNavigationLabels[tab.id] || tab.id}</Link>)}</nav>
      </aside>
      <section className="accountPanel">
        <span className="eyebrow">{content.eyebrow}</span>
        <h1>{content.title}</h1>
        <p>{content.body}</p>
        <div className="accountCards">
          {content.cards.map(([label, value]) => <div className="accountCard" key={label}><span>{label}</span><strong>{value}</strong></div>)}
        </div>
        <div className="accountNotice"><strong>Coming next</strong><p>These pages are ready for the frontend flow. Saved account settings can connect when login and account APIs are added.</p></div>
      </section>
    </main>
  </div>
}

function CreateTrip() {
  const navigate = useNavigate()
  const app = useTripApp()
  const [form, setForm] = useState(emptyTripSetup)
  const [errors, setErrors] = useState({})
  const [requestError, setRequestError] = useState('')
  const [uncertain, setUncertain] = useState(false)
  const [creating, setCreating] = useState(false)
  const inFlight = useRef(false)
  const formRef = useRef(null)

  const set = (key, value) => {
    setForm(current => ({ ...current, [key]: value }))
    setErrors(current => ({ ...current, [key]: undefined }))
    setRequestError('')
  }
  const submit = async event => {
    event.preventDefault()
    if (inFlight.current || uncertain) return
    const nextErrors = validateTripSetup(form)
    setErrors(nextErrors)
    const first = Object.keys(nextErrors)[0]
    if (first) {
      formRef.current?.elements.namedItem(first)?.focus()
      return
    }
    inFlight.current = true
    setCreating(true)
    setRequestError('')
    try {
      const created = await app.createTrip(tripSetupPayload(form))
      app.setInviteCopied(false)
      app.notify('Trip created. Add your preferences next.')
      navigate(tripHref(created.id, 'preferences'), { replace: true })
    } catch (error) {
      const unknown = tripCreationMayHaveSucceeded(error)
      setUncertain(unknown)
      setRequestError(unknown
        ? 'We could not confirm whether your trip was created. Check My Trips before creating it again.'
        : error?.message || 'Could not create the trip. Please try again.')
    } finally {
      inFlight.current = false
      setCreating(false)
    }
  }
  const fieldProps = key => ({
    name: key,
    value: form[key],
    onChange: event => set(key, event.target.value),
    'aria-invalid': Boolean(errors[key]),
    'aria-describedby': errors[key] ? 'setup-error-' + key : undefined,
  })
  const errorFor = key => errors[key] && <span id={'setup-error-' + key} className="formError">{errors[key]}</span>

  return <div className="simplePage createPage">
    <header className="editorialNav glassTop"><Logo/><nav><Link to={workspaceHomeHref()}>MY TRIPS</Link><Link className="active" to={workspaceCreateHref()}>NEW TRIP</Link></nav><div className="editorialActions"><ProfileMenu/></div></header>
    <main className="createEditorial tripSetupPage">
      <div className="pageHeading"><div><span className="eyebrow">New trip</span><h1>Create a trip</h1><p>Set the shared details first. You can add your personal preferences next.</p></div></div>
      <form ref={formRef} className="tripSetupForm" onSubmit={submit} noValidate>
        <div className="tripSetupSectionHead"><span className="pe2StepLabel">Shared trip</span><h2>Trip setup</h2></div>
        <fieldset disabled={creating || uncertain}>
          <div className="tripSetupFields">
            <label>Trip name<input {...fieldProps('name')} placeholder="e.g. Paris weekend" required/>{errorFor('name')}</label>
            <label>Destination<input {...fieldProps('destination')} placeholder="City or destination" required/>{errorFor('destination')}</label>
            <label>Start date<input type="date" {...fieldProps('start')} required/>{errorFor('start')}</label>
            <label>End date<input type="date" {...fieldProps('end')} min={form.start || undefined} required/>{errorFor('end')}</label>
            <label>Expected group size<input type="number" min="1" step="1" {...fieldProps('groupSize')} placeholder="e.g. 4" required/>{errorFor('groupSize')}</label>
            <label>Trip currency<select {...fieldProps('currency')}>{SUPPORTED_BUDGET_CURRENCIES.map(code => <option key={code} value={code}>{code}</option>)}</select>{errorFor('currency')}</label>
          </div>
        </fieldset>
        {requestError && <div className="pe2RetryBanner" role="alert"><p>{requestError}</p>{uncertain && <Link className="btn btnSecondary" to={workspaceHomeHref()}>Check My Trips</Link>}</div>}
        <div className="tripSetupFooter"><span>Personal preferences stay separate from shared details.</span><Button type="submit" disabled={creating || uncertain}>{creating ? 'Creating…' : 'Create trip and continue'}</Button></div>
      </form>
    </main>
  </div>
}

function InviteRouteChrome({ model, children }) {
  return <div className="tripPage">
    <header className="tripUnifiedHeader">
      <div className="tripUnifiedBrand">
        <Link className="brandBack brandBack--return" to={workspaceHomeHref()}><BrandAssets /><span className="backArrow">←</span><span>My Trips</span></Link>
      </div>
      <div className="tripUnifiedCenter">
        <div className="tripUnifiedTitleRow tripUnifiedTitleRow--tabsOnly">
          <div className="tripUnifiedTabsWrap">
            <nav className="tripUnifiedTabs" aria-label={`${model.name || 'Trip'} sections`}>
              {model.navigation.map(entry => <Link key={entry.id} to={entry.href}>{entry.label}</Link>)}
            </nav>
          </div>
        </div>
      </div>
    </header>
    <main className="workspaceContent">{children}</main>
  </div>
}

function InvitePage() {
  const { tripId: routeTripId } = useParams()
  const app = useTripApp()
  const navigate = useNavigate()
  const [inviteState, setInviteState] = useState({ routeTripId: '', invite: null, error: '' })
  const [loadingInvite, setLoadingInvite] = useState(false)
  const [copyState, setCopyState] = useState('')
  const [shareDraft, setShareDraft] = useState('')
  const inviteFieldRef = useRef(null)
  const model = invitePageRenderModel({
    routeTripId,
    trips: app.trips,
    activeTrip: app.trip,
    tripSummaries: app.tripSummaries,
    tripSummariesStatus: app.tripSummariesStatus,
    demoTrip: trip,
  }, inviteState)
  const shownInvite = visibleInviteForRoute(routeTripId, inviteState)
  const shownError = inviteState.routeTripId === routeTripId ? inviteState.error : ''
  const shownLoading = inviteState.routeTripId === routeTripId && loadingInvite
  const inviteUrl = shownInvite?.token ? buildTripPreviewAbsoluteUrl(window.location.origin, joinHref(shownInvite.token)) : ''
  const shareFieldValue = shareDraft || inviteUrl
  useEffect(() => {
    let cancelled = false
    if (!model.shouldLoadInvite) {
      return () => {
        cancelled = true
        app.invalidateInviteCreation()
      }
    }
    setLoadingInvite(true)
    setCopyState('')
    setShareDraft('')
    setInviteState({ routeTripId, invite: null, error: '' })
    app.loadActiveInvite(routeTripId)
      .then(metadata => {
        if (cancelled) return
        const recovered = metadata.status === 'active_hmac'
          ? (metadata.token || readInviteLink(routeTripId, metadata.invite_id) || '')
          : ''
        if (metadata.status === 'active_hmac' && metadata.token) {
          rememberInviteLink(routeTripId, metadata.invite_id, metadata.token)
        }
        setInviteState({
          routeTripId,
          invite: { ...metadata, token: recovered },
          error: '',
        })
      })
      .catch(err => {
        if (cancelled) return
        if (err.status === 404) setInviteState({ routeTripId, invite: null, error: '' })
        else setInviteState({ routeTripId, invite: null, error: err.message || 'Could not load the invite link' })
      })
      .finally(() => {
        if (!cancelled) setLoadingInvite(false)
      })
    return () => {
      cancelled = true
      app.invalidateInviteCreation()
    }
  }, [app.invalidateInviteCreation, app.loadActiveInvite, model.shouldLoadInvite, routeTripId])
  const showStoredInvite = nextInvite => {
    rememberInviteLink(routeTripId, nextInvite.invite_id, nextInvite.token)
    setInviteState({ routeTripId, invite: nextInvite, error: '' })
    setCopyState('')
    setShareDraft('')
  }
  const generateLink = async () => {
    setLoadingInvite(true)
    setCopyState('')
    setShareDraft('')
    try {
      const nextInvite = await app.createInvite(routeTripId)
      showStoredInvite(nextInvite)
    } catch (err) {
      setInviteState({ routeTripId, invite: null, error: err.message || 'Could not create an invite link' })
    } finally {
      setLoadingInvite(false)
    }
  }
  const replaceLink = async () => {
    const confirmed = window.confirm('This revokes the shared link and does not extend the 180-day deadline. Continue?')
    if (!confirmed) return
    setLoadingInvite(true)
    setCopyState('')
    setShareDraft('')
    try {
      const nextInvite = await app.replaceInvite(routeTripId)
      showStoredInvite(nextInvite)
    } catch (err) {
      setInviteState(current => ({
        ...current,
        routeTripId,
        error: err.message || 'Could not replace the invite link',
      }))
    } finally {
      setLoadingInvite(false)
    }
  }
  const reportShare = (eventName) => {
    if (!shownInvite?.invite_id) return
    app.reportInviteShare(routeTripId, shownInvite.invite_id, eventName).catch(() => {})
  }
  const copyText = async (value, eventName) => {
    setShareDraft(value)
    const result = await writeClipboard(value)
    if (result.ok) {
      setCopyState('copied')
      reportShare(eventName)
      return
    }
    setCopyState('failed')
    requestAnimationFrame(() => {
      inviteFieldRef.current?.focus()
      inviteFieldRef.current?.select()
    })
  }
  const copyLink = () => {
    if (!inviteUrl) return
    copyText(inviteUrl, 'invite_link_copied')
  }
  const copyWeChat = () => {
    if (!inviteUrl) return
    copyText(wechatShareTemplate({ tripName: model.name, url: inviteUrl }), 'invite_shared_wechat_template')
  }
  const revokeLink = async () => {
    if (!shownInvite?.invite_id) return
    await app.revokeInvite(shownInvite.invite_id)
    clearInviteLink(routeTripId, shownInvite.invite_id)
    setInviteState({ routeTripId, invite: null, error: '' })
    setCopyState('')
    setShareDraft('')
    app.notify('Invite link revoked')
  }
  if (model.status !== 'ready' || !model.trip || model.trip.id !== routeTripId) {
    return <div className="tripPage">
      <header className="tripUnifiedHeader">
        <div className="tripUnifiedBrand"><Link className="brandBack brandBack--return" to={workspaceHomeHref()}><BrandAssets /><span className="backArrow">←</span><span>My Trips</span></Link></div>
        <div className="tripUnifiedCenter"><div className="tripUnifiedTitleRow"><h1>{model.heading}</h1></div></div>
      </header>
      <main className="workspaceContent">
        <div className="emptyState quietEmptyState"><h2>{model.heading}</h2></div>
      </main>
    </div>
  }
  const currentTrip = model.trip
  const inviteStatus = shownInvite?.status || ''
  const closedInvite = inviteStatus === 'early_expired' || inviteStatus === 'window_expired'
  const canCreateInvite = shownInvite?.can_create === true && !closedInvite
  const canReplaceInvite = shownInvite?.can_replace === true && !closedInvite
  const inviteHint = closedInvite
    ? (inviteStatus === 'early_expired'
      ? 'Final plan approved by the group. This invite stays closed.'
      : 'This 180-day invite window has ended.')
    : (canReplaceInvite
      ? 'Generating a new link revokes the link already shared and does not extend the 180-day deadline. The current link can be retrieved on another device.'
      : 'Create a link when you are ready to invite people. After that, the same link can be retrieved on another device.')
  const manager = <div className="inviteManager">
    <TripCoverHero className="shareHero" trip={currentTrip}>
      <span className="eyebrow">Invite link</span>
      <h1>Share this trip with the group.</h1>
    </TripCoverHero>
    <section className="linkPanel">
      <div><span className="roleChip">{app.inviteCopied ? 'Link copied' : 'Ready to share'}</span><h2>{model.name}</h2><p>{model.destination} · {model.dates}</p></div>
      <label>Invite link<textarea ref={inviteFieldRef} className="inviteLinkField" readOnly rows={3} value={shownLoading ? 'Loading link...' : shownError || shareFieldValue || (canCreateInvite ? 'Your invite link will appear here.' : inviteHint)}/></label>
      {!inviteUrl && !shownLoading && !closedInvite && <p>{canCreateInvite ? 'No invite link yet.' : 'No link available to copy.'}</p>}
      <p>{inviteHint}</p>
      <div className="copyActions">
        <Button disabled={!inviteUrl || closedInvite} onClick={copyLink}>{copyState === 'copied' ? 'Copied' : 'Copy link'}</Button>
        <Button secondary disabled={!inviteUrl || closedInvite} onClick={copyWeChat}>Copy for WeChat</Button>
        {canCreateInvite && <Button ghost disabled={shownLoading} onClick={generateLink}>Generate new link</Button>}
        {canReplaceInvite && <Button ghost disabled={shownLoading} onClick={replaceLink}>Generate new link</Button>}
        <Button secondary onClick={() => navigate(model.startPlanningHref)}>Start planning</Button>
        {shownInvite?.token && !closedInvite && <Button ghost onClick={revokeLink}>Revoke link</Button>}
      </div>
      {copyState === 'copied' && <div className="copiedState"><strong>Copied</strong></div>}
      {copyState === 'failed' && <div className="copiedState copyFailure"><strong>Copy failed. Select the link to copy it manually.</strong></div>}
      {shownError && <div className="copiedState"><strong>{shownError}</strong></div>}
    </section>
  </div>
  if (model.shellMode === 'shared') {
    return <TripShell>{manager}</TripShell>
  }
  return <InviteRouteChrome model={model}>{manager}</InviteRouteChrome>
}

function JoinInvitePage() {
  const app = useTripApp()
  const navigate = useNavigate()
  const { token } = useParams()
  const [preview, setPreview] = useState(null)
  const [name, setName] = useState('')
  const [accountProfile, setAccountProfile] = useState(null)
  const [accountProfileLoading, setAccountProfileLoading] = useState(false)
  const [loadingInvite, setLoadingInvite] = useState(true)
  const [joining, setJoining] = useState(false)
  const [invalid, setInvalid] = useState(false)
  const [inviteProblem, setInviteProblem] = useState(null)
  const [error, setError] = useState('')
  const savedInviteSession = useMemo(() => app.readInviteAdoption(token), [app, token])
  const dateText = preview ? [formatInviteDate(preview.preferred_start_date), formatInviteDate(preview.preferred_end_date)].filter(Boolean).join(' – ') : ''
  const loginHref = useMemo(() => token ? accountAuthenticationHref('login', token) : '/login', [token])
  const signupHref = useMemo(() => token ? accountAuthenticationHref('signup', token) : '/signup', [token])
  useEffect(() => {
    let cancelled = false
    setLoadingInvite(true)
    setInvalid(false)
    app.getInvite(token)
      .then(data => {
        if (cancelled) return
        setPreview(data)
        // Invite cache is only a routing hint. It never contains a credential
        // and therefore must not restore or mint Guest authentication.
      })
      .catch(err => {
        if (!cancelled) {
          const mapped = describeInviteJoinError(err)
          if (mapped.kind === 'invite' || mapped.kind === 'revoked' || mapped.kind === 'expired') {
            setInviteProblem(mapped)
            setInvalid(true)
          } else {
            setInvalid(false)
            setError(mapped.message || 'Could not load this invite')
          }
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingInvite(false)
      })
    return () => {
      cancelled = true
    }
  }, [app.activeTripId, app.adoptTechnicalTripContext, app.getInvite, app.membershipId, savedInviteSession, token])
  useEffect(() => {
    if (!app.hasAccountSession) {
      setAccountProfile(null)
      setAccountProfileLoading(false)
      return undefined
    }
    let cancelled = false
    setAccountProfileLoading(true)
    app.getAccountProfile()
      .then(profile => {
        if (!cancelled) setAccountProfile(profile)
      })
      .catch(err => {
        if (!cancelled) setError(describeInviteJoinError(err).message)
      })
      .finally(() => {
        if (!cancelled) setAccountProfileLoading(false)
      })
    return () => { cancelled = true }
  }, [app, app.getAccountProfile, app.hasAccountSession])
  const inviteOpenResolution = useMemo(() => {
    if (!token || (!preview && !invalid)) return null
    return resolveInviteJoinRoute({
      currentRoutePath: joinHref(token),
      currentUser: app.currentUser,
      activeTrip: app.trip || trip || null,
      activeTripId: app.activeTripId,
      membershipId: app.membershipId,
      token,
      step: 'open',
      invitePreview: preview,
      inviteErrorStatus: invalid ? 404 : null,
      inviteTripId: savedInviteSession?.tripId || null,
    })
  }, [app.activeTripId, app.currentUser, app.membershipId, app.trip, invalid, preview, savedInviteSession, token])
  useEffect(() => {
    if (inviteOpenResolution?.disposition === 'redirect') {
      navigate(inviteOpenResolution.destinationHref, { replace: true })
    }
  }, [inviteOpenResolution, navigate])
  const completeJoin = (joined, { isGuest, profile }) => {
    if (joined.already_member && typeof window !== 'undefined') {
      window.sessionStorage.setItem('cadensy.joinNotice', "You're already a member of this trip.")
    }
    if (!(isGuest && joined.already_member)) {
      app.adoptTechnicalTripContext({
        membershipId: joined.membership_id,
        tripId: joined.trip_id,
        ...(isGuest ? { guestToken: joined.guest_token } : {}),
        inviteToken: token,
        profile: {
          id: profile?.id,
          name: profile?.name || (isGuest ? name.trim() : 'Account member'),
          email: isGuest ? null : profile?.email || null,
          role: joined.role || 'participant',
          isGuest,
        },
      })
    }
    const completionResolution = resolveInviteJoinRoute({
      currentRoutePath: joinHref(token),
      currentUser: { tripId: joined.trip_id, role: joined.role || 'participant', isGuest },
      activeTrip: { id: joined.trip_id },
      activeTripId: joined.trip_id,
      membershipId: joined.membership_id,
      token,
      step: 'complete',
      joinResult: joined,
    })
    navigate(completionResolution.destinationHref, { replace: true })
  }
  const handleJoinError = err => {
    const mapped = describeInviteJoinError(err)
    if (mapped.kind === 'invite' || mapped.kind === 'revoked' || mapped.kind === 'expired') {
      setInviteProblem(mapped)
      setInvalid(true)
    } else setError(mapped.message)
  }
  const joinGuest = async () => {
    if (app.hasAccountSession) {
      setError('Your Account session is active. Join as that Account or use a separate browser for a Guest session.')
      return
    }
    if (!name.trim()) {
      setError('Enter your name to join this trip.')
      return
    }
    setJoining(true)
    setError('')
    try {
      const joined = await app.joinInvite(token, name)
      completeJoin(joined, { isGuest: true, profile: { name } })
    } catch (err) {
      handleJoinError(err)
    } finally {
      setJoining(false)
    }
  }
  const joinAccount = async () => {
    if (!app.hasAccountSession) return
    setJoining(true)
    setError('')
    try {
      const joined = await app.joinAccountInvite(token)
      completeJoin(joined, { isGuest: false, profile: accountProfile })
    } catch (err) {
      handleJoinError(err)
    } finally {
      setJoining(false)
    }
  }
  useEffect(() => {
    if (!preview || !token || !app.hasAccountSession || !accountProfile) return undefined
    if (!inviteJoinResumeMatches(token)) return undefined
    clearInviteJoinResume()
    joinAccount()
    return undefined
  }, [accountProfile, app.hasAccountSession, joinAccount, preview, token])
  if (invalid) {
    return <div className="invitePage">
      <header className="inviteGlass"><Logo/></header>
      <main className="inviteLayout">
        <section className="invitePanel">
          <span className="eyebrow">Invite unavailable</span><h2>{inviteProblem?.message || 'This invite link is not valid.'}</h2>
          <p>Ask the organizer for a new invite link.</p>
        </section>
      </main>
    </div>
  }
  return <div className="invitePage">
    <header className="inviteGlass"><Logo/><div><strong>{preview?.name || 'Cadensy invite'}</strong></div></header>
    <main className="inviteLayout">
      <TripCoverHero className="invitePhoto" trip={preview || {}}><Badge tone="blue">{dateText || 'Trip invite'}</Badge><h1>{preview?.destination || 'Join the group trip'} with the group.</h1></TripCoverHero>
      <section className="invitePanel">
        <span className="eyebrow">Join Cadensy</span><h2>{loadingInvite ? 'Loading invite' : preview?.name || 'You have been invited'}</h2>
        {preview && <p>{preview.organizer_name ? `${preview.organizer_name} invited you.` : 'You have been invited.'} {preview.destination} · {dateText || 'Dates to be confirmed'} · {preview.member_count} members</p>}
        {app.hasAccountSession ? <>
          <p>Your authenticated Account will be used to join. We never use an email field as Account identity.</p>
          <Button secondary disabled={joining || loadingInvite || !preview || accountProfileLoading || !accountProfile} onClick={joinAccount}>
            {joining ? 'Joining...' : accountProfileLoading ? 'Checking your Account...' : `Join as ${accountProfile?.name || 'Account'}`}
          </Button>
          <p className="inviteAccountHint">To join as a Guest instead, use a separate browser session so your Account session is not replaced.</p>
        </> : <>
          <label>Your name<input value={name} onChange={event => setName(event.target.value)} placeholder="Name shown in this trip"/></label>
          <Button disabled={joining || loadingInvite || !preview} onClick={joinGuest}>{joining ? 'Joining...' : 'Continue as guest'}</Button>
          <div className="dividerText">or</div>
          <p>Join with an Account to keep this Membership tied to your authenticated session.</p>
          <a className="btn btnSecondary" href={loginHref} target="_top" onClick={() => markInviteJoinResume(token)}>Sign in to join with an Account</a>
          <a className="btn btnGhost" href={signupHref} target="_top" onClick={() => markInviteJoinResume(token)}>Create an Account</a>
        </>}
        {error && <p className="formError">{error}</p>}
      </section>
    </main>
  </div>
}

export default function FinalApp() {
  return <TripAppProvider><Routes>
    <Route path="*" element={<Navigate to="/" replace/>}/>
    <Route element={<WorkspaceRouteGuard/>}>
      <Route path="/" element={<Home/>}/>
      <Route path="/create" element={<CreateTrip/>}/>
      <Route path="/account/profile" element={<AccountPage section="profile"/>}/>
      <Route path="/account/travel" element={<AccountPage section="travel"/>}/>
      <Route path="/account/notifications" element={<AccountPage section="notifications"/>}/>
      <Route path="/account/settings" element={<AccountPage section="settings"/>}/>
      <Route path="/trip/:tripId/plan" element={<PlanRoute/>}/>
      <Route path="/trip/:tripId/chat" element={<ChatWorkspace/>}/>
      <Route path="/trip/:tripId/conflict" element={<UpdatesPage/>}/>
      <Route path="/trip/:tripId/updates" element={<UpdatesPage/>}/>
      <Route path="/trip/:tripId/preferences" element={<PreferencesPage/>}/>
      <Route path="/trip/:tripId/members" element={<MembersPage/>}/>
      <Route path="/trip/:tripId/invite" element={<InvitePage/>}/>
    </Route>
    <Route path="/join/:token" element={<JoinInvitePage/>}/>
  </Routes><ScrollToTop/></TripAppProvider>
}
