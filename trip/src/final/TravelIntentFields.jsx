import { useId, useRef, useState } from 'react'
import {
  applyPlaceDraft, cleanPlaceName, EMPTY_PLACE_DRAFT, PLACE_INTENTS, MAX_PLACE_REQUESTS, MAX_PLACE_NAME_LENGTH,
  placeResolutionPresentation, PLANNED_WALKING_EXPLANATION, PLANNED_WALKING_LABEL,
} from './travelIntentPresentation.js'
import './travel-intent-fields.css'

// Controlled form fields. The owner of the existing preference draft will
// supply authorized rows, stable IDs and draft lifecycle after contract review.
export function RequestedPlacesSection({ places, draft, onChange, onDraftChange, disabled = false }) {
  const baseId = useId()
  const inputRef = useRef(null)
  const [error, setError] = useState('')
  const changeDraft = next => { setError(''); onDraftChange(next) }
  const focusEditor = () => inputRef.current?.focus()
  const cancel = () => { changeDraft({ ...EMPTY_PLACE_DRAFT }); focusEditor() }
  const commit = () => {
    const result = applyPlaceDraft(places, draft, draft.id == null ? globalThis.crypto.randomUUID() : null)
    if (result.error) { setError(result.error); focusEditor(); return }
    onChange(result.places)
    cancel()
  }
  return <section className="pe2Section travelIntentSection" aria-labelledby={baseId + '-heading'}>
    <div>
      <h2 id={baseId + '-heading'}>Places you want to visit</h2>
      <p className="pe2Subcopy">Add places you already have in mind, or leave this blank and let Cadensy discover them for you.</p>
    </div>
    <div className="travelIntentEditor">
      <label htmlFor={baseId + '-name'}>Place name</label>
      <input ref={inputRef} id={baseId + '-name'} type="text" autoComplete="off"
        maxLength={MAX_PLACE_NAME_LENGTH} placeholder="e.g. The Art Institute of Chicago" value={draft.name} disabled={disabled}
        aria-invalid={Boolean(error)} aria-describedby={error ? baseId + '-error' : undefined}
        onChange={event => changeDraft({ ...draft, name: event.target.value })}
        onKeyDown={event => {
          if (event.nativeEvent.isComposing) return
          if (event.key === 'Enter') { event.preventDefault(); commit() }
          if (event.key === 'Escape') { event.preventDefault(); cancel() }
        }}/>
      <label htmlFor={baseId + '-intent'}>Visit priority</label>
      <div className="travelIntentActions">
        <select id={baseId + '-intent'} value={draft.intent} disabled={disabled}
          aria-describedby={baseId + '-meaning'}
          onChange={event => changeDraft({ ...draft, intent: event.target.value })}>
          {Object.entries(PLACE_INTENTS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
      </div>
      <p className="pe2MutedNote" id={baseId + '-meaning'}><strong>Prefer to visit:</strong> include when feasible. <strong>Must visit:</strong> make this a required stop. If it cannot be included, we’ll show what needs attention.</p>
      <details className="travelIntentDisclosure" open={draft.modelDisclosure || draft.providerLookup ? true : undefined}>
        <summary>External planning permissions (optional)</summary>
        <p className="pe2MutedNote">Both permissions are needed for external place lookup. Without them, only local matching may be attempted. This is separate from group visibility.</p>
        <label><input type="checkbox" disabled={disabled} checked={draft.modelDisclosure === true} onChange={event => changeDraft({ ...draft, modelDisclosure: event.target.checked })}/> Allow de-identified AI processing of this place</label>
        <label><input type="checkbox" disabled={disabled} checked={draft.providerLookup === true} onChange={event => changeDraft({ ...draft, providerLookup: event.target.checked })}/> Allow external place research for this place</label>
      </details>
      <div className="travelIntentActions">
        <button type="button" className="btn" disabled={disabled || !cleanPlaceName(draft.name) || (draft.id == null && places.length >= MAX_PLACE_REQUESTS)} onClick={commit}>{draft.id == null ? 'Add place' : 'Update place'}</button>
        {draft.id != null && <button type="button" className="btn btnSecondary" disabled={disabled} onClick={cancel}>Cancel edit</button>}
        <small className="pe2MutedNote">{places.length} of {MAX_PLACE_REQUESTS} places</small>
      </div>
      {error && <p id={baseId + '-error'} className="formError" role="alert">{error}</p>}
    </div>
    {places.length > 0 && <ul className="travelIntentList" aria-label="Your requested places">
      {places.map(place => {
        const resolution = placeResolutionPresentation(place)
        return <li key={place.id} className="travelIntentRow">
          <div className="travelIntentDetails">
            <strong>{place.name}</strong>
            <span className="travelIntentMeta"><span className={place.intent === 'required' ? 'travelIntentMust' : ''}>{PLACE_INTENTS[place.intent] || 'Priority not confirmed'}</span> · {resolution.label}</span>
            <small className="pe2MutedNote">AI processing: {place.modelDisclosure ? 'Allowed' : 'Not allowed'} · Place research: {place.providerLookup ? 'Allowed' : 'Not allowed'}</small>
            {resolution.guidance && <small className="travelIntentGuidance">{resolution.guidance}</small>}
          </div>
          <div className="travelIntentRowActions">
            <button type="button" className="btn btnSecondary" disabled={disabled || draft.id != null || Boolean(cleanPlaceName(draft.name))} aria-label={'Edit ' + place.name}
              onClick={() => { changeDraft({ id: place.id, name: place.name, intent: place.intent, modelDisclosure: place.modelDisclosure, providerLookup: place.providerLookup }); focusEditor() }}>Edit</button>
            <button type="button" className="btn btnSecondary" disabled={disabled || draft.id != null} aria-label={'Remove ' + place.name}
              onClick={() => { onChange(places.filter(item => item.id !== place.id)); focusEditor() }}>Remove</button>
          </div>
        </li>
      })}
    </ul>}
    <p className="pe2MutedNote"><strong>Already booked?</strong> A requested place isn’t a reservation. Manage confirmed bookings in the itinerary’s existing booking controls when your workspace is available.</p>
  </section>
}

// Controlled field for the approved planned-transfer scope. Do not mount for
// an old whole-day value unless the backend supplies its reconfirmation state.
export function PlannedWalkingField({ value, onChange, requiresReconfirmation = false, confirmed = false, onConfirm, disabled = false }) {
  const id = useId()
  return <div className="travelWalkingField">
    <label htmlFor={id}>{PLANNED_WALKING_LABEL}</label>
    <div className="travelWalkingInput">
      <input id={id} type="number" min="0" step="any" value={value ?? ''} disabled={disabled}
        aria-describedby={id + '-scope'} onChange={event => onChange(event.target.value)}/>
      <span>km/day</span>
    </div>
    <p id={id + '-scope'} className="pe2MutedNote">{PLANNED_WALKING_EXPLANATION}</p>
    {requiresReconfirmation && <label className="travelWalkingConfirm">
      <input type="checkbox" checked={confirmed} disabled={disabled} onChange={event => onConfirm(event.target.checked)}/>
      <span>Your previous requirement may have covered all walking. Review the distance above and confirm that the planned-transfer limit reflects your needs.</span>
    </label>}
  </div>
}
