import { useState } from 'react'
import { resolveTripCover, tripCoverImageUrlForVariant } from '../trip-cover.js'
import { generationPresentation } from './generationPresentation.js'
import './generation-experience.css'

export default function GenerationExperience({ trip, run, starting, actionPending, error, onCancel, onRetry, onRefresh }) {
  const cover = resolveTripCover(trip)
  const imageUrl = tripCoverImageUrlForVariant(cover.imageUrl, 'featured')
  const [failedImage, setFailedImage] = useState(null)
  const view = generationPresentation(run, starting)
  if (!view) return null
  const showImage = imageUrl && imageUrl !== failedImage
  return <section className="generationExperience" aria-label="Itinerary generation">
    <div className="generationDestination">
      {showImage && <img src={imageUrl} alt="" className="generationDestinationImage" onError={() => setFailedImage(imageUrl)}/>}
      <div className="generationDestinationScrim" aria-hidden="true"/>
      <div className="generationDestinationIdentity">
        <span className="generationDestinationEyebrow">Your next trip</span>
        <h1>{trip.destination || 'Your destination'}</h1>
        <p>{trip.name || 'Untitled trip'}{trip.dates ? ' · ' + trip.dates : ''}</p>
      </div>
      {showImage && cover.attribution && <small className="generationAttribution">Photo by <a href={cover.attribution.photographerUrl} target="_blank" rel="noreferrer">{cover.attribution.name}</a> on <a href={cover.attribution.sourceUrl} target="_blank" rel="noreferrer">Unsplash</a></small>}
    </div>
    <div className="generationBody">
      <div className="generationStatus" role="status" aria-live="polite" aria-atomic="true">
        {view.busy && <div className="generationPulse" aria-hidden="true"><i/><i/><i/></div>}
        <h2>{view.title}</h2>
        <p>{view.description}</p>
        {run?.attempt_limit_reached && !run.retry_available && !view.busy && <p>All three planning attempts have been used.</p>}
      </div>
      {error && <p className="formError" role="alert">{error}</p>}
      <div className="generationActions">
        {run?.cancellation_available && !run.cancellation_requested && onCancel && <button className="btn btnSecondary" disabled={actionPending} onClick={onCancel}>Cancel generation</button>}
        {run?.retry_available && onRetry && <button className="btn" disabled={actionPending} onClick={onRetry}>Retry generation</button>}
        {view.handoff && <button className="btn btnSecondary" disabled={actionPending} onClick={onRefresh}>Check workspace</button>}
      </div>
    </div>
  </section>
}
