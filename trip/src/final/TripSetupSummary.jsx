import { Link } from 'react-router-dom'

function displayDate(value) {
  if (!value) return null
  const date = new Date(value + 'T12:00:00')
  return Number.isNaN(date.getTime()) ? null : date.toLocaleDateString('en-US', {
    month: 'short', day: 'numeric', year: 'numeric',
  })
}

export default function TripSetupSummary({ trip, currency, organizer, inviteHref, onInvite }) {
  const start = displayDate(trip.preferredStartDate)
  const end = displayDate(trip.preferredEndDate)
  const dates = [start, end].filter(Boolean).join(' – ') || 'Dates not available'
  return (
    <section className="tripSetupSummary" aria-labelledby="trip-details-title">
      <div className="tripSetupSummaryHeading">
        <div><span className="pe2StepLabel">Shared trip</span><h2 id="trip-details-title">{organizer ? 'Trip setup' : 'Trip details'}</h2></div>
        {organizer && inviteHref && <Link className="btn btnSecondary" to={inviteHref} onClick={onInvite}>Invite people</Link>}
      </div>
      <dl className="tripSetupFacts">
        <div><dt>Trip name</dt><dd>{trip.name}</dd></div>
        <div><dt>Destination</dt><dd>{trip.destination}</dd></div>
        <div><dt>Dates</dt><dd>{dates}</dd></div>
        <div><dt>Expected group size</dt><dd>{trip.expectedGroupSize ?? 'Not available'}</dd></div>
        <div><dt>Trip currency</dt><dd>{currency || 'Not available'}</dd></div>
      </dl>
    </section>
  )
}
