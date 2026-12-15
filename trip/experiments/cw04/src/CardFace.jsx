import React from 'react'

export function CardFace({ card, isSource, isPreview, onChooseMove }) {
  const title = card.cardType === 'time'
    ? new Date(0, 0, 0, Math.floor(card.timeValue), Math.round((card.timeValue % 1) * 60)).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' })
    : card.title
  const duration = card.durationMin == null ? 'Duration unknown' : `${card.durationMin} min`
  return <div className={`cw04-card-face ${card.cardType === 'time' ? 'cw04-time-card' : 'cw04-activity-card'} ${card.protected ? 'is-protected' : ''} ${isSource ? 'is-source' : ''} ${isPreview ? 'is-preview-target' : ''}`} data-testid="experiment-card-face">
    <div className="cw04-card-copy">
      <div className="cw04-card-topline">
        <span className="cw04-card-kind">{card.cardType === 'time' ? 'TIME' : 'ACTIVITY'}</span>
        {card.protected && <span className="cw04-protected">Protected · booked</span>}
      </div>
      <strong className="cw04-card-title">{title}</strong>
      {card.cardType === 'activity' && <>
        <span className="cw04-card-place">{card.place}</span>
        <span className="cw04-card-meta">{duration}{card.paired === false ? ' · no time card' : ''}</span>
        {card.image && <span className="cw04-image-placeholder" aria-label="Photo placeholder">Local place preview</span>}
        {card.note && <span className="cw04-card-note">{card.note}</span>}
      </>}
      {card.cardType === 'time' && <span className="cw04-card-meta">{card.paired === false ? 'No paired activity' : 'Independent time card'}</span>}
      {card.advisory && <span className="cw04-advisory">{card.advisory}</span>}
    </div>
    <button className="cw04-move-button" type="button" data-no-drag data-cw-move-card-id={card.id} onClick={() => onChooseMove(card)} aria-label={`Open keyboard move controls for ${title}`} title="Keyboard move options">Move…</button>
  </div>
}
