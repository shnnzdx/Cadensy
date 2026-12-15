import { useEffect, useRef, useState } from 'react'
import { DragDropProvider, DragOverlay, useDraggable, useDroppable } from '@dnd-kit/react'
import { PointerActivationConstraints, PointerSensor } from '@dnd-kit/dom'
import { CardFace } from '../CardFace.jsx'

const targetAtPointer = (operation, nativeEvent) => {
  const point = nativeEvent && Number.isFinite(nativeEvent.clientX) && Number.isFinite(nativeEvent.clientY)
    ? { x: nativeEvent.clientX, y: nativeEvent.clientY }
    : operation?.position?.current
  if (!point || !Number.isFinite(point.x) || !Number.isFinite(point.y)) return operation?.target?.data || null
  const hit = document.elementFromPoint(point.x, point.y)
  const card = hit?.closest?.('[data-cw-card-id]')
  if (card) {
    const rect = card.getBoundingClientRect()
    return {
      role: 'card', cardId: card.dataset.cwCardId, cardType: card.dataset.cwCardType,
      dayDate: card.dataset.cwDay, edge: point.y > rect.top + rect.height / 2 ? 'bottom' : 'top',
    }
  }
  const lane = hit?.closest?.('[data-cw-lane]')
  return lane ? { role: 'lane', cardId: null, cardType: lane.dataset.cwType, dayDate: lane.dataset.cwDay } : null
}

export function DndKitProvider({ callbacks, cards, children }) {
  const [activeCard, setActiveCard] = useState(null)
  const [overlayWidth, setOverlayWidth] = useState(null)
  const activeRef = useRef(false)
  useEffect(() => {
    const onPointerMove = event => {
      if (!activeRef.current) return
      callbacks.hoverTarget(targetAtPointer({ position: { current: { x: event.clientX, y: event.clientY } } }, event))
    }
    window.addEventListener('pointermove', onPointerMove, true)
    return () => window.removeEventListener('pointermove', onPointerMove, true)
  }, [callbacks])
  return <DragDropProvider
    sensors={defaults => [
      ...defaults.filter(sensor => sensor !== PointerSensor),
      PointerSensor.configure({
        activationConstraints: event => event.pointerType === 'touch'
          ? [new PointerActivationConstraints.Delay({ value: 220, tolerance: 7 })]
          : [new PointerActivationConstraints.Distance({ value: 5 })],
      }),
    ]}
    onDragStart={event => {
      activeRef.current = true
      const data = event.operation.source?.data
      setActiveCard(cards.find(card => card.id === data?.cardId) || null)
      setOverlayWidth(document.querySelector(`[data-cw-card-id="${data?.cardId}"]`)?.getBoundingClientRect().width || null)
      callbacks.beginDrag(data)
    }}
    onDragOver={event => {
      const target = targetAtPointer(event.operation, event.nativeEvent)
      if (!target) { callbacks.hoverTarget(null); return }
      const y = event.operation.position?.current?.y ?? event.operation.position?.y
      const element = target.cardId ? document.querySelector(`[data-cw-card-id="${target.cardId}"]`) : null
      const edge = element && Number.isFinite(y) && y > element.getBoundingClientRect().top + element.getBoundingClientRect().height / 2 ? 'bottom' : 'top'
      callbacks.hoverTarget({ ...target, edge })
    }}
    onDragEnd={event => {
      const resolved = targetAtPointer(event.operation, event.nativeEvent)
      activeRef.current = false
      callbacks.finishDrag(resolved, event.canceled)
      setActiveCard(null)
      setOverlayWidth(null)
    }}
  >{children}<DragOverlay dropAnimation={null}>
    {activeCard && <div className="cw04-card-shell cw04-dnd-overlay" style={{ width: overlayWidth || 'min(80vw, 700px)' }} aria-hidden="true"><div className="cw04-dnd-overlay-handle"><span>⠿</span></div><CardFace card={activeCard} isSource={false} isPreview={false} onChooseMove={() => {}} /></div>}
  </DragOverlay></DragDropProvider>
}

export function DndKitCard({ card, index, laneKey, isSource, isLanding, isPreview, isPinnedSource, sourceHeight, onChooseMove }) {
  const data = { role: 'card', cardId: card.id, cardType: card.cardType, dayDate: card.dayDate }
  const draggable = useDraggable({
    id: card.id,
    type: card.cardType,
    data,
  })
  const droppable = useDroppable({ id: `drop:${card.id}`, type: `card:${card.cardType}`, accept: card.cardType, data })
  const setElement = element => { draggable.ref(element); droppable.ref(element) }
  return <div className={`cw04-card-shell ${isSource || draggable.isDragSource ? 'is-source' : ''} ${draggable.isDragging ? 'is-dragging' : ''} ${isPinnedSource ? 'is-pinned-source' : ''} ${isLanding ? 'is-landing' : ''}`} style={isPinnedSource ? { height: sourceHeight } : undefined} aria-hidden={isPinnedSource || undefined} ref={setElement} data-cw-card-id={card.id} data-cw-card-type={card.cardType} data-cw-day={card.dayDate} data-sortable="dnd-kit">
    <button className="cw04-drag-handle" type="button" aria-label={`Drag ${card.cardType} card ${card.id}`} ref={draggable.handleRef} data-cw-handle={card.id}>
      <span aria-hidden="true">⠿</span>
    </button>
    <CardFace card={card} isSource={isSource || draggable.isDragSource} isPreview={isPreview} onChooseMove={onChooseMove} />
  </div>
}

export function DndKitLane({ id, cardType, dayDate, children, className, ...props }) {
  const droppable = useDroppable({
    id,
    type: `lane:${cardType}`,
    accept: cardType,
    data: { role: 'lane', cardId: null, cardType, dayDate },
  })
  return <section {...props} className={className} ref={droppable.ref} data-cw-lane={id} data-cw-day={dayDate} data-cw-type={cardType}>{children}</section>
}
