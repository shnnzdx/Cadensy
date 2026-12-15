import { useEffect, useRef, useState } from 'react'
import { draggable, dropTargetForElements, monitorForElements } from '@atlaskit/pragmatic-drag-and-drop/element/adapter'
import { autoScrollForElements } from '@atlaskit/pragmatic-drag-and-drop-auto-scroll/element'
import { attachClosestEdge, extractClosestEdge } from '@atlaskit/pragmatic-drag-and-drop-hitbox/closest-edge'
import { CardFace } from '../CardFace.jsx'

const descriptorForDrop = location => {
  const target = location?.current?.dropTargets?.[0]?.data
  if (!target) return null
  return { ...target, edge: extractClosestEdge(target) }
}

const descriptorAtRelease = location => {
  const input = location?.current?.input
  if (!Number.isFinite(input?.clientX) || !Number.isFinite(input?.clientY)) return descriptorForDrop(location)
  const hit = document.elementFromPoint(input.clientX, input.clientY)
  const card = hit?.closest?.('[data-cw-card-id]')
  if (card) {
    const rect = card.getBoundingClientRect()
    return { role: 'card', cardId: card.dataset.cwCardId, cardType: card.dataset.cwCardType, dayDate: card.dataset.cwDay, edge: input.clientY > rect.top + rect.height / 2 ? 'bottom' : 'top' }
  }
  const lane = hit?.closest?.('[data-cw-lane]')
  return lane ? { role: 'lane', cardId: null, cardType: lane.dataset.cwType, dayDate: lane.dataset.cwDay } : null
}

export function PragmaticProvider({ callbacks, lanes, children }) {
  const rootRef = useRef(null)
  const activeDragRef = useRef(false)
  useEffect(() => {
    const cleanups = []
    const root = rootRef.current
    if (root) {
      cleanups.push(monitorForElements({
        element: root,
        onDragStart({ source }) { activeDragRef.current = true; callbacks.beginDrag(source.data) },
        onDrag({ location }) { callbacks.hoverTarget(descriptorForDrop(location)) },
        onDrop({ location }) { activeDragRef.current = false; callbacks.finishDrag(descriptorAtRelease(location), false) },
      }))
      const onNativeDragOver = event => {
        if (!activeDragRef.current) return
        const hit = document.elementFromPoint(event.clientX, event.clientY)
        const card = hit?.closest?.('[data-cw-card-id]')
        const lane = hit?.closest?.('[data-cw-lane]')
        if (card) {
          const rect = card.getBoundingClientRect()
          callbacks.hoverTarget({ role: 'card', cardId: card.dataset.cwCardId, cardType: card.dataset.cwCardType, dayDate: card.dataset.cwDay, edge: event.clientY > rect.top + rect.height / 2 ? 'bottom' : 'top' })
        } else if (lane) callbacks.hoverTarget({ role: 'lane', cardType: lane.dataset.cwType, dayDate: lane.dataset.cwDay, cardId: null })
        else callbacks.hoverTarget(null)
      }
      root.addEventListener('dragover', onNativeDragOver, true)
      cleanups.push(() => root.removeEventListener('dragover', onNativeDragOver, true))
      const scrollRegion = document.querySelector('[data-cw-scroll-region]')
      if (scrollRegion) cleanups.push(autoScrollForElements({ element: scrollRegion }))
      for (const [laneKey, element] of lanes.current) {
        if (!element) continue
        const [dayDate, cardType] = laneKey.split(':')
        cleanups.push(dropTargetForElements({
          element,
          canDrop: ({ source }) => source.data.cardType === cardType,
          getData: () => ({ role: 'lane', cardType, dayDate, cardId: null }),
          getIsSticky: () => true,
        }))
      }
    }
    return () => cleanups.reverse().forEach(cleanup => cleanup())
  }, [callbacks, lanes])

  useEffect(() => {
    const onKeyDown = event => {
      if (event.key !== 'Escape') return
      // The native adapter emits a canceled drop on Escape; this listener also clears visual state promptly.
    }
    rootRef.current?.addEventListener('keydown', onKeyDown)
    return () => rootRef.current?.removeEventListener('keydown', onKeyDown)
  }, [])

  return <div className="cw04-engine-root cw04-pragmatic-root" ref={rootRef} data-pragmatic-root>{children}</div>
}

export function PragmaticCard({ card, index, laneKey, isSource, isLanding, isPreview, isPinnedSource, sourceHeight, onChooseMove, handlers }) {
  const rootRef = useRef(null)
  const handleRef = useRef(null)
  const touchRef = useRef(null)
  const [touchDragging, setTouchDragging] = useState(false)
  const data = { role: 'card', cardId: card.id, cardType: card.cardType, dayDate: card.dayDate }

  useEffect(() => {
    const element = handleRef.current
    const cardElement = rootRef.current
    if (!element || !cardElement) return undefined
    return draggable({
      element,
      getInitialData: () => data,
      onGenerateDragPreview({ nativeSetDragImage }) {
        nativeSetDragImage(cardElement, 22, 22)
      },
    })
  }, [card.id, card.cardType, card.dayDate])

  useEffect(() => {
    const element = rootRef.current
    if (!element) return undefined
    return dropTargetForElements({
      element,
      canDrop: ({ source }) => source.data.cardType === card.cardType,
      getData: ({ input, element: target }) => attachClosestEdge(data, { element: target, input, allowedEdges: ['top', 'bottom'] }),
      getIsSticky: () => true,
    })
  }, [card.id, card.cardType, card.dayDate])

  useEffect(() => () => {
    if (touchRef.current?.timer) window.clearTimeout(touchRef.current.timer)
    if (touchRef.current?.pointerId != null) {
      try { handleRef.current?.releasePointerCapture(touchRef.current.pointerId) } catch {}
    }
  }, [])

  const onTouchPointerDown = event => {
    if (event.pointerType !== 'touch' || event.button !== 0) return
    const start = { x: event.clientX, y: event.clientY, pointerId: event.pointerId, started: false, timer: 0 }
    touchRef.current = start
    try { event.currentTarget.setPointerCapture(event.pointerId) } catch {}
    start.timer = window.setTimeout(() => {
      if (touchRef.current !== start) return
      start.started = true
      setTouchDragging(true)
      handlers.beginDrag(data)
    }, 220)
  }

  const onTouchPointerMove = event => {
    const active = touchRef.current
    if (!active || active.pointerId !== event.pointerId) return
    if (!active.started && Math.hypot(event.clientX - active.x, event.clientY - active.y) > 8) {
      window.clearTimeout(active.timer)
      touchRef.current = null
      return
    }
    if (!active.started) return
    const hit = document.elementFromPoint(event.clientX, event.clientY)
    const cardTarget = hit?.closest?.('[data-cw-card-id]')
    const laneTarget = hit?.closest?.('[data-cw-lane]')
    if (cardTarget) {
      const rect = cardTarget.getBoundingClientRect()
      handlers.hoverTarget({
        role: 'card',
        cardId: cardTarget.dataset.cwCardId,
        cardType: cardTarget.dataset.cwCardType,
        dayDate: cardTarget.dataset.cwDay,
        edge: event.clientY > rect.top + rect.height / 2 ? 'bottom' : 'top',
      })
    } else if (laneTarget) handlers.hoverTarget({ role: 'lane', cardType: laneTarget.dataset.cwType, dayDate: laneTarget.dataset.cwDay, cardId: null })
    else handlers.hoverTarget(null)
  }

  const onTouchPointerUp = event => {
    const active = touchRef.current
    if (!active || active.pointerId !== event.pointerId) return
    window.clearTimeout(active.timer)
    if (active.started) {
      const hit = document.elementFromPoint(event.clientX, event.clientY)
      const cardTarget = hit?.closest?.('[data-cw-card-id]')
      const laneTarget = hit?.closest?.('[data-cw-lane]')
      const target = cardTarget ? {
        role: 'card', cardId: cardTarget.dataset.cwCardId, cardType: cardTarget.dataset.cwCardType, dayDate: cardTarget.dataset.cwDay,
        edge: event.clientY > cardTarget.getBoundingClientRect().top + cardTarget.getBoundingClientRect().height / 2 ? 'bottom' : 'top',
      } : laneTarget ? { role: 'lane', cardType: laneTarget.dataset.cwType, dayDate: laneTarget.dataset.cwDay, cardId: null } : null
      handlers.finishDrag(target, false)
    }
    touchRef.current = null
    setTouchDragging(false)
    try { event.currentTarget.releasePointerCapture(event.pointerId) } catch {}
  }

  const onTouchPointerCancel = event => {
    const active = touchRef.current
    if (!active || active.pointerId !== event.pointerId) return
    window.clearTimeout(active.timer)
    if (active.started) handlers.cancelDrag('Touch gesture canceled. No domain operation was created.')
    touchRef.current = null
    setTouchDragging(false)
  }

  return <div className={`cw04-card-shell ${isSource ? 'is-source' : ''} ${touchDragging ? 'is-dragging' : ''} ${isPinnedSource ? 'is-pinned-source' : ''} ${isLanding ? 'is-landing' : ''}`} style={isPinnedSource ? { height: sourceHeight } : undefined} aria-hidden={isPinnedSource || undefined} ref={rootRef} data-cw-card-id={card.id} data-cw-card-type={card.cardType} data-cw-day={card.dayDate} data-sortable="pragmatic">
    <button className="cw04-drag-handle" type="button" aria-label={`Drag ${card.cardType} card ${card.id}`} ref={handleRef} data-cw-handle={card.id} onPointerDown={onTouchPointerDown} onPointerMove={onTouchPointerMove} onPointerUp={onTouchPointerUp} onPointerCancel={onTouchPointerCancel}>
      <span aria-hidden="true">⠿</span>
    </button>
    <CardFace card={card} isSource={isSource || touchDragging} isPreview={isPreview} onChooseMove={onChooseMove} />
  </div>
}
