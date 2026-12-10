import { useState } from 'react'
import { changeRequestBody, interpretChangeRequestError } from './a2CollaborationContract.js'

export default function RequestChangeComposer({ item, app, onClose }) {
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  const [sent, setSent] = useState(null)
  const [error, setError] = useState('')
  const body = changeRequestBody(text)

  const send = async () => {
    if (!body || sending || sent) return
    setSending(true)
    setError('')
    try {
      const result = await app.createChangeRequest({ itemId: item.id, body })
      setSent(result)
    } catch (err) {
      const failure = interpretChangeRequestError(err)
      setError(failure.message)
      if (failure.kind !== 'unknown') setText(text)
    } finally {
      setSending(false)
    }
  }

  if (sent) {
    return (
      <div className="requestChangeComposer" role="status">
        <strong>Request sent to organizer.</strong>
        <p>The itinerary has not changed. The organizer can review your suggestion from Updates.</p>
        <button type="button" onClick={onClose}>Done</button>
      </div>
    )
  }

  return (
    <div className="requestChangeComposer" role="dialog" aria-label={`Request a change to ${item.title}`}>
      <strong>Request change</strong>
      <p>{item.title}</p>
      <p className="canvasHint">{item.time}{item.dayDate ? ` · ${item.dayDate}` : ''}. Send your suggestion to the trip organizer.</p>
      <label>
        Suggestion
        <textarea
          rows="3"
          maxLength={1000}
          value={text}
          onChange={event => setText(event.target.value)}
          placeholder="Could we move this activity to the afternoon?"
        />
      </label>
      {error && <p className="formError">{error}</p>}
      <div>
        <button type="button" onClick={onClose}>Cancel</button>
        <button type="button" disabled={!body || sending} onClick={send}>
          {sending ? 'Sending…' : 'Send request'}
        </button>
      </div>
    </div>
  )
}
