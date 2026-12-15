import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createFixture, buildDragIntent, executeMockMove, sizes, sortedLane } from './model.js'
import { DndKitCard, DndKitLane, DndKitProvider } from './dnd-kit/DndKitBoard.jsx'
import { PragmaticCard, PragmaticProvider } from './pragmatic/PragmaticBoard.jsx'
import { CardFace } from './CardFace.jsx'
import './styles.css'

const displayDate = value => new Date(`${value}T12:00:00`).toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' })
const percentile = (values, fraction) => {
  if (!values.length) return null
  const sorted = [...values].sort((left, right) => left - right)
  return sorted[Math.min(sorted.length - 1, Math.ceil(sorted.length * fraction) - 1)]
}
const median = values => percentile(values, 0.5)
const nextFrame = () => new Promise(resolve => requestAnimationFrame(() => resolve(performance.now())))

const readDropTarget = (target, cards) => {
  if (!target?.dayDate || !target.cardType) return null
  if (target.cardId && target.edge === 'bottom') {
    const lane = sortedLane(cards, target.dayDate, target.cardType)
    const index = lane.findIndex(card => card.id === target.cardId)
    return { ...target, cardId: lane[index + 1]?.id || null }
  }
  return target
}

const activityCardComponent = DndKitCard
const pragmaticCardComponent = PragmaticCard

function BrowserExperiment({ engine, fixture, cards, visualCards, days, dragId, previewTarget, handlers, lanes, onChooseMove }) {
  const dayList = days
  const BoardContent = <div className="cw04-day-stack" data-testid="experiment-board">
    {dayList.map(day => <article className="cw04-day" key={day.date} data-cw-day-section={day.date}>
      <header className="cw04-day-head">
        <div><span className="cw04-eyebrow">{day.label}</span><h2>{displayDate(day.date)}</h2></div>
        {day.index === dayList.length - 1 && <span className="cw04-empty-day-label">Open day · no cards</span>}
      </header>
      <div className="cw04-lanes">
        {['time', 'activity'].map(cardType => {
          const laneCards = sortedLane(visualCards, day.date, cardType)
          const laneProps = { id: `${day.date}:${cardType}`, cardType, dayDate: day.date, className: `cw04-lane cw04-${cardType}-lane`, 'aria-label': `${cardType === 'time' ? 'Time' : 'Activity'} cards for ${day.label}`, 'data-cw-lane': `${day.date}:${cardType}`, 'data-cw-day': day.date, 'data-cw-type': cardType }
          const laneContent = <>
            <header className="cw04-lane-head"><span>{cardType === 'time' ? 'Time' : 'Activity'} lane</span><span className="cw04-count">{laneCards.length}</span></header>
            <div className="cw04-lane-list" data-cw-list={`${day.date}:${cardType}`}>
              {laneCards.length === 0 && <div className="cw04-empty-lane" data-cw-empty={`${day.date}:${cardType}`}>Drop here to start this lane</div>}
              {laneCards.map((card, index) => {
                const CardComponent = engine === 'dnd-kit' ? activityCardComponent : pragmaticCardComponent
                return <CardComponent key={card.id} card={card} index={index} laneKey={`${day.date}:${cardType}`} isSource={dragId === card.id} isPreview={previewTarget?.cardId === card.id} onChooseMove={onChooseMove} handlers={handlers} />
              })}
              {laneCards.length > 0 && <div className="cw04-lane-tail" data-cw-tail={`${day.date}:${cardType}`} data-card-type={cardType} data-day-date={day.date}>Drop after the last card</div>}
            </div>
          </>
          return engine === 'dnd-kit'
            ? <DndKitLane {...laneProps} key={laneProps.id}>{laneContent}</DndKitLane>
            : <section id={laneProps.id} className={laneProps.className} aria-label={laneProps['aria-label']} key={laneProps.id} ref={node => lanes.current.set(laneProps.id, node)} data-cw-lane={laneProps.id} data-cw-day={day.date} data-cw-type={cardType}>{laneContent}</section>
        })}
      </div>
    </article>)}
  </div>
  return engine === 'dnd-kit'
    ? <DndKitProvider callbacks={handlers} cards={cards}>{BoardContent}</DndKitProvider>
    : <PragmaticProvider callbacks={handlers} lanes={lanes}>{BoardContent}</PragmaticProvider>
}

export default function SharedExperiment() {
  const [engine, setEngine] = useState('dnd-kit')
  const [size, setSize] = useState('small')
  const fixture = useMemo(() => createFixture(size), [size])
  const [cards, setCards] = useState(fixture.cards)
  const cardsRef = useRef(cards)
  const [dragId, setDragId] = useState(null)
  const [previewTarget, setPreviewTarget] = useState(null)
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState('Ready. Drag a handle to move one card within its own lane type.')
  const [intent, setIntent] = useState(null)
  const [outcome, setOutcome] = useState(null)
  const [rejectNext, setRejectNext] = useState(false)
  const [delayMs, setDelayMs] = useState(180)
  const [remoteMode, setRemoteMode] = useState('none')
  const [moveSelection, setMoveSelection] = useState(null)
  const [moveDay, setMoveDay] = useState('')
  const [moveBefore, setMoveBefore] = useState('')
  const [samples, setSamples] = useState([])
  const dragRef = useRef(null)
  const targetRef = useRef(null)
  const appliedRemoteRef = useRef(false)
  const restoreMoveFocusRef = useRef(null)
  const remoteTimerRef = useRef(0)
  const startRafRef = useRef(0)
  const frameTimesRef = useRef([])
  const previousFrameRef = useRef(null)
  const longTasksRef = useRef([])
  const longTaskObserverRef = useRef(null)
  const boardRenderCount = useRef(0)
  const lanes = useRef(new Map())
  boardRenderCount.current += 1
  cardsRef.current = cards
  // Keep DOM geometry stable during pointer movement; the insertion marker is
  // the common local projection for both engines, with the executor applying it on drop.
  const visualCards = cards

  const selectedCard = cards.find(card => card.id === moveSelection) || null
  const moveTargets = useMemo(() => selectedCard
    ? sortedLane(cards, moveDay || selectedCard.dayDate, selectedCard.cardType).filter(card => card.id !== selectedCard.id)
    : [], [cards, moveDay, selectedCard])

  useLayoutEffect(() => {
    if (dragId && dragRef.current?.pickupAt != null && dragRef.current.pickupPaintMs == null) {
      dragRef.current.pickupPaintMs = performance.now() - dragRef.current.pickupAt
    }
  }, [dragId, previewTarget])

  useEffect(() => () => { delete window.__cw04 }, [])

  useEffect(() => () => {
    window.clearTimeout(remoteTimerRef.current)
    window.cancelAnimationFrame(startRafRef.current)
    window.cancelAnimationFrame(measureLoop())
    longTaskObserverRef.current?.disconnect()
  }, [])

  useEffect(() => {
    if (typeof PerformanceObserver === 'undefined') return undefined
    try {
      const observer = new PerformanceObserver(entries => {
        if (dragRef.current) longTasksRef.current.push(...entries.getEntries().map(entry => entry.duration))
      })
      observer.observe({ type: 'longtask', buffered: false })
      longTaskObserverRef.current = observer
      return () => observer.disconnect()
    } catch { return undefined }
  }, [])

  useEffect(() => {
    if (moveSelection || !restoreMoveFocusRef.current) return undefined
    const cardId = restoreMoveFocusRef.current
    restoreMoveFocusRef.current = null
    const frame = requestAnimationFrame(() => document.querySelector(`[data-cw-move-card-id="${cardId}"]`)?.focus())
    return () => cancelAnimationFrame(frame)
  }, [moveSelection])

  function measureLoop() {
    return startRafRef.current
  }

  const startFrameSampling = useCallback(() => {
    frameTimesRef.current = []
    previousFrameRef.current = null
    const tick = time => {
      if (!dragRef.current) return
      if (previousFrameRef.current != null) frameTimesRef.current.push(time - previousFrameRef.current)
      previousFrameRef.current = time
      startRafRef.current = requestAnimationFrame(tick)
    }
    startRafRef.current = requestAnimationFrame(tick)
  }, [])

  const injectRemote = useCallback(kind => {
    const active = dragRef.current
    if (!active) { setStatus('Arm a remote event, then start a drag to inject it during the interaction.'); return }
    const current = cardsRef.current
    let next = current
    let detail = ''
    if (kind === 'unrelated') {
      const other = current.find(card => card.cardType === active.cardType && card.id !== active.cardId)
      if (other) next = current.map(card => card.id === other.id ? { ...card, version: card.version + 1 } : card)
      detail = 'Unrelated card version advanced.'
    } else if (kind === 'remove-target') {
      const target = targetRef.current?.cardId
      if (target && target !== active.cardId) next = current.filter(card => card.id !== target)
      detail = target ? `Target ${target} removed.` : 'No hovered card target was available to remove.'
    } else if (kind === 'change-source') {
      next = current.map(card => card.id === active.cardId ? { ...card, version: card.version + 1 } : card)
      detail = 'Dragged card version advanced.'
    } else if (kind === 'remove-source') {
      next = current.filter(card => card.id !== active.cardId)
      detail = 'Dragged card deleted.'
    } else if (kind === 'move-target') {
      const target = targetRef.current?.cardId
      const otherDay = fixture.days.find(day => day.date !== active.sourceDayDate)?.date
      if (target && otherDay) next = current.map(card => card.id === target ? { ...card, dayDate: otherDay } : card)
      detail = 'Hovered target moved to another day.'
    }
    cardsRef.current = next
    setCards(next)
    setStatus(`Remote event injected during drag: ${detail}`)
  }, [fixture.days])

  const armRemoteIfNeeded = useCallback(() => {
    if (remoteMode === 'none' || appliedRemoteRef.current) return
    appliedRemoteRef.current = true
    remoteTimerRef.current = window.setTimeout(() => injectRemote(remoteMode), 320)
  }, [injectRemote, remoteMode])

  const beginDrag = useCallback(cardData => {
    const card = cardsRef.current.find(entry => entry.id === cardData?.cardId)
    if (!card || dragRef.current) return
    const capture = {
      cardId: card.id,
      cardType: card.cardType,
      expectedVersion: card.version,
      sourceDayDate: card.dayDate,
      pickupAt: performance.now(),
      pickupPaintMs: null,
      renderStart: boardRenderCount.current,
      sourceRect: document.querySelector(`[data-cw-card-id="${card.id}"]`)?.getBoundingClientRect().toJSON() || null,
    }
    dragRef.current = capture
    longTasksRef.current = []
    targetRef.current = null
    appliedRemoteRef.current = false
    longTasksRef.current = []
    setDragId(card.id)
    setPreviewTarget(null)
    setStatus(`Picked up ${card.cardType} card ${card.id} · v${capture.expectedVersion}.`)
    startFrameSampling()
    armRemoteIfNeeded()
  }, [armRemoteIfNeeded, startFrameSampling])

  const hoverTarget = useCallback(target => {
    const capture = dragRef.current
    if (!target) {
      targetRef.current = null
      setPreviewTarget(null)
      return
    }
    const normalized = readDropTarget(target, cardsRef.current)
    // Sortable engines may report the dragged item itself after their preview
    // animation repositions it beneath the pointer. Keep the last real target.
    if (normalized?.cardId === capture?.cardId) return
    if (!capture || !normalized || normalized.cardType !== capture.cardType || normalized.cardId === capture.cardId) return
    const key = `${normalized.dayDate}|${normalized.cardId || 'end'}|${normalized.edge || 'top'}`
    if (targetRef.current?.key === key) return
    targetRef.current = { ...normalized, key }
    setPreviewTarget(targetRef.current)
    armRemoteIfNeeded()
  }, [armRemoteIfNeeded])

  const finishDrag = useCallback(async (target, canceled = false) => {
    const capture = dragRef.current
    if (!capture) return
    window.clearTimeout(remoteTimerRef.current)
    window.cancelAnimationFrame(startRafRef.current)
    startRafRef.current = 0
    const candidate = readDropTarget(target, cardsRef.current)
    const normalized = !candidate || candidate.cardId === capture.cardId
      ? readDropTarget(targetRef.current, cardsRef.current)
      : candidate
    if (canceled || !normalized || normalized.cardType !== capture.cardType || normalized.cardId === capture.cardId) {
      dragRef.current = null; targetRef.current = null
      setDragId(null); setPreviewTarget(null)
      setStatus(canceled ? 'Drag canceled. No domain operation was created.' : 'No valid drop target. Card returned to its source.')
      return
    }
    const nextIntent = buildDragIntent(capture, normalized)
    if (!nextIntent || (nextIntent.sourceDayDate === nextIntent.targetDayDate && nextIntent.beforeCardId === nextIntent.cardId)) {
      dragRef.current = null; targetRef.current = null; setDragId(null); setPreviewTarget(null); return
    }
    dragRef.current = null; targetRef.current = null
    setDragId(null); setPreviewTarget(null); setBusy(true); setIntent(nextIntent); setOutcome(null)
    await nextFrame()
    try {
      const result = await executeMockMove(cardsRef.current, nextIntent, { delayMs, rejectNext })
      cardsRef.current = result.cards
      setCards(result.cards)
      setOutcome({ ...result, at: new Date().toISOString() })
      setStatus(result.reason)
      setRejectNext(false)
      if (result.outcome === 'committed') {
        const commitPaintAt = await nextFrame()
        let previousLayout = null
        for (let attempt = 0; attempt < 30; attempt += 1) {
          const frameAt = await nextFrame()
          const currentLayout = [...document.querySelectorAll('[data-cw-card-id]')].map(node => {
            const rect = node.getBoundingClientRect()
            return [node.dataset.cwCardId, rect.top, rect.left]
          })
          const stable = previousLayout && currentLayout.length === previousLayout.length && currentLayout.every((rect, index) =>
            rect[0] === previousLayout[index][0] && Math.abs(rect[1] - previousLayout[index][1]) <= 1 && Math.abs(rect[2] - previousLayout[index][2]) <= 1)
          if (stable) { capture.dropSettlingMs = frameAt - commitPaintAt; break }
          previousLayout = currentLayout
          capture.dropSettlingMs = frameAt - commitPaintAt
        }
      }
    } finally {
      const frames = frameTimesRef.current
      const totalFrames = frames.length
      const sample = {
        engine,
        pickupResponseMs: Number((capture.pickupPaintMs ?? performance.now() - capture.pickupAt).toFixed(2)),
        frameP50Ms: percentile(frames, 0.5) == null ? null : Number(percentile(frames, 0.5).toFixed(2)),
        frameP95Ms: percentile(frames, 0.95) == null ? null : Number(percentile(frames, 0.95).toFixed(2)),
        longFramePct: totalFrames ? Number((100 * frames.filter(value => value > 16.7).length / totalFrames).toFixed(1)) : null,
        longTaskCount: longTasksRef.current.filter(Number.isFinite).length,
        dropSettlingMs: capture.dropSettlingMs ?? null,
        reactRenders: Math.max(0, boardRenderCount.current - capture.renderStart),
        sampleSize: totalFrames,
      }
      setSamples(current => [...current, sample])
      setBusy(false)
    }
  }, [delayMs, engine, rejectNext])

  const cancelDrag = useCallback(reason => {
    if (!dragRef.current) return
    if (reason) setStatus(reason)
    void finishDrag(null, true)
  }, [finishDrag])

  const handlers = useMemo(() => ({ beginDrag, hoverTarget, finishDrag, cancelDrag }), [beginDrag, cancelDrag, finishDrag, hoverTarget])

  const executeKeyboardIntent = useCallback(async value => {
    const source = cardsRef.current.find(card => card.id === value?.cardId)
    if (!source) return { outcome: 'rejected', reason: 'Card no longer exists.' }
    const nextIntent = buildDragIntent({ cardId: source.id, cardType: source.cardType, expectedVersion: source.version, sourceDayDate: source.dayDate }, value)
    if (!nextIntent) return { outcome: 'rejected', reason: 'Invalid lane target.' }
    setIntent(nextIntent); setBusy(true)
    const result = await executeMockMove(cardsRef.current, nextIntent, { delayMs, rejectNext })
    cardsRef.current = result.cards; setCards(result.cards); setOutcome(result); setStatus(result.reason); setRejectNext(false); setBusy(false)
    return result
  }, [delayMs, rejectNext])

  const applyKeyboardMove = async event => {
    event.preventDefault()
    if (!selectedCard) return
    const target = { cardType: selectedCard.cardType, dayDate: moveDay || selectedCard.dayDate, cardId: moveBefore || null }
    const result = await executeKeyboardIntent({ cardId: selectedCard.id, ...target })
    if (result.outcome === 'committed') { restoreMoveFocusRef.current = selectedCard.id; setMoveSelection(null) }
  }

  const closeKeyboardMove = () => {
    if (selectedCard) restoreMoveFocusRef.current = selectedCard.id
    setMoveSelection(null)
  }

  const reset = () => {
    const next = createFixture(size)
    cardsRef.current = next.cards; setCards(next.cards); dragRef.current = null; targetRef.current = null
    setDragId(null); setPreviewTarget(null); setBusy(false); setIntent(null); setOutcome(null); setSamples([]); setMoveSelection(null)
    setStatus('Reset to the shared fixture. No backend or production state is used.')
  }

  const exportSamples = () => {
    const blob = new Blob([JSON.stringify({ engine, size, browser: navigator.userAgent, viewport: `${innerWidth}x${innerHeight}`, samples }, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a'); anchor.href = url; anchor.download = `cw04-${engine}-${size}-metrics.json`; anchor.click(); URL.revokeObjectURL(url)
  }

  useEffect(() => {
    const onKeyDown = event => {
      if (!dragRef.current) return
      if (event.key === '1') injectRemote('unrelated')
      if (event.key === '2') injectRemote('remove-target')
      if (event.key === '3') injectRemote('change-source')
      if (event.key === '4') injectRemote('remove-source')
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [injectRemote])

  window.__cw04 = {
    getSnapshot: () => ({ engine, size, cards: cardsRef.current, lastIntent: intent, lastOutcome: outcome, samples }),
    reset: nextSize => {
      const next = createFixture(nextSize || size)
      setSize(next.size); setCards(next.cards); cardsRef.current = next.cards
      setIntent(null); setOutcome(null); setSamples([]); setPreviewTarget(null); targetRef.current = null; dragRef.current = null; setDragId(null)
    },
    setEngine,
    injectRemote,
    executeIntent: executeKeyboardIntent,
  }
  const dropCount = samples.length
  return <main className="cw04-app">
    <header className="cw04-page-head">
      <div><span className="cw04-eyebrow">COLLABORATIVE WORKSPACE · CW-04</span><h1>Drag & Drop Lab</h1><p>One fixture. Two interaction engines. No backend writes.</p></div>
      <div className="cw04-head-badge"><span className="cw04-live-dot" /> LOCAL EXPERIMENT</div>
    </header>
    <section className="cw04-toolbar" aria-label="Experiment controls">
      <div className="cw04-control-group cw04-framework-toggle" role="group" aria-label="Choose drag framework">
        <button type="button" className={engine === 'dnd-kit' ? 'is-active' : ''} onClick={() => { if (!busy && !dragId) { setEngine('dnd-kit'); reset() } }}>A · dnd-kit <small>0.5.4</small></button>
        <button type="button" className={engine === 'pragmatic' ? 'is-active' : ''} onClick={() => { if (!busy && !dragId) { setEngine('pragmatic'); reset() } }}>B · Pragmatic <small>4.0.1</small></button>
      </div>
      <label className="cw04-select-control">Fixture
        <select value={size} onChange={event => { setSize(event.target.value); const next = createFixture(event.target.value); setCards(next.cards); cardsRef.current = next.cards; setSamples([]); setIntent(null); setOutcome(null); setPreviewTarget(null); targetRef.current = null; dragRef.current = null; setDragId(null) }}>
          {sizes.map(value => <option key={value} value={value}>{value === 'small' ? 'Small · 3 days / 20 activities' : value === 'typical' ? 'Typical · 5 days / 50 activities' : 'Stress · 10 days / 150 activities'}</option>)}
        </select>
      </label>
      <label className="cw04-select-control">Mock response
        <select value={delayMs} onChange={event => setDelayMs(Number(event.target.value))}><option value={180}>180 ms</option><option value={500}>500 ms</option></select>
      </label>
      <button className="cw04-secondary-button" type="button" onClick={() => setRejectNext(value => !value)} aria-pressed={rejectNext}>{rejectNext ? 'Reject next drop: on' : 'Mock rejection: off'}</button>
      <button className="cw04-secondary-button" type="button" onClick={reset} disabled={busy}>Reset fixture</button>
    </section>

    <section className="cw04-support-row">
      <p className="cw04-status" role="status" aria-live="polite">{busy && <span className="cw04-spinner" />} {status}</p>
      <label className="cw04-select-control cw04-remote-control">Remote event during drag
        <select value={remoteMode} onChange={event => setRemoteMode(event.target.value)}>
          <option value="none">None</option><option value="unrelated">Edit unrelated card</option><option value="remove-target">Delete hovered target</option><option value="change-source">Advance dragged card version</option><option value="remove-source">Delete dragged card</option><option value="move-target">Move hovered target to another day</option>
        </select>
      </label>
      <span className="cw04-remote-hint">During drag: 1 unrelated · 2 delete target · 3 change source · 4 delete source</span>
    </section>

    {moveSelection && selectedCard && <form className="cw04-keyboard-panel" onSubmit={applyKeyboardMove}>
      <strong>Move {selectedCard.cardType} card with controls</strong>
      <label>Day<select value={moveDay || selectedCard.dayDate} onChange={event => { setMoveDay(event.target.value); setMoveBefore('') }}>{fixture.days.map(day => <option key={day.date} value={day.date}>{day.label} · {displayDate(day.date)}</option>)}</select></label>
      <label>Insert before<select value={moveBefore} onChange={event => setMoveBefore(event.target.value)}><option value="">End of lane</option>{moveTargets.map(card => <option key={card.id} value={card.id}>{card.cardType === 'time' ? card.id : card.title}</option>)}</select></label>
      <button type="submit" disabled={busy}>Apply move</button><button type="button" className="cw04-text-button" onClick={closeKeyboardMove}>Cancel</button>
    </form>}

    <section className="cw04-legend">
      <span><i className="legend-time" />TimeCards</span><span><i className="legend-activity" />ActivityCards</span><span><i className="legend-protected" />Protected/booked activity</span><span>Unequal heights · advisories · unmatched cards · empty day</span>
      <span className="cw04-fixture-count">{cards.filter(card => card.cardType === 'activity').length} activities · {cards.filter(card => card.cardType === 'time').length} times · {dropCount} recorded drops</span>
    </section>

    <section className="cw04-board-shell" data-engine={engine} data-drag-active={Boolean(dragId)}>
      <div className="cw04-board-title"><div><span className="cw04-eyebrow">PROTOTYPE {engine === 'dnd-kit' ? 'A' : 'B'}</span><h2>{engine === 'dnd-kit' ? 'dnd-kit' : 'Pragmatic Drag and Drop'}</h2></div><span>{engine === 'dnd-kit' ? 'React sortable hooks · pointer + keyboard sensors' : 'DOM adapter · native drag preview + auto-scroll'}</span></div>
      <div className="cw04-scroll-region" data-cw-scroll-region><BrowserExperiment engine={engine} fixture={fixture} cards={cards} visualCards={visualCards} days={fixture.days} dragId={dragId} previewTarget={previewTarget} handlers={handlers} lanes={lanes} onChooseMove={card => { setMoveSelection(card.id); setMoveDay(card.dayDate); setMoveBefore('') }} /></div>
    </section>

    <section className="cw04-evidence-grid">
      <article className="cw04-evidence-card"><span className="cw04-eyebrow">SEMANTIC DROP INTENT</span>
        {intent ? <pre data-testid="last-intent">{JSON.stringify(intent, null, 2)}</pre> : <p>Drop or use the keyboard move controls to produce one intent.</p>}
        {outcome && <p className={`cw04-outcome ${outcome.outcome}`}><strong>{outcome.outcome}</strong> · {outcome.reason}</p>}
      </article>
      <article className="cw04-evidence-card"><div className="cw04-metric-head"><div><span className="cw04-eyebrow">LOCAL INTERACTION SAMPLE</span><h3>{samples.length} drop{samples.length === 1 ? '' : 's'} · current {size} fixture</h3></div><button type="button" className="cw04-text-button" onClick={exportSamples} disabled={!samples.length}>Export JSON</button></div>
        <table className="cw04-metrics"><thead><tr><th>Sample metric</th><th>Last</th><th>Median</th><th>P95</th></tr></thead><tbody>
          {['pickupResponseMs', 'frameP50Ms', 'frameP95Ms', 'longFramePct', 'longTaskCount', 'dropSettlingMs', 'reactRenders'].map(key => {
            const values = samples.map(sample => sample[key]).filter(value => value != null)
            const label = { pickupResponseMs: 'Pickup response · ms', frameP50Ms: 'rAF interval P50 · ms', frameP95Ms: 'rAF interval P95 · ms', longFramePct: '>16.7 ms intervals · %', longTaskCount: 'Long tasks · count', dropSettlingMs: 'Drop settle estimate · ms', reactRenders: 'Shared board renders · count' }[key]
            const fmt = value => value == null ? '—' : typeof value === 'number' ? Number(value).toFixed(key.includes('Pct') ? 1 : 2) : String(value)
            return <tr key={key}><th>{label}</th><td>{fmt(samples.at(-1)?.[key])}</td><td>{fmt(median(values))}</td><td>{fmt(percentile(values, 0.95))}</td></tr>
          })}
        </tbody></table>
        <p className="cw04-method-note">rAF interval samples are browser main-thread timing proxies, not GPU dropped-frame counts. Collect at least 10 alternating drags per engine/scenario before comparing.</p>
      </article>
    </section>
    <footer className="cw04-footer">Shared fixture and CSS · deterministic local executor · no API calls · no product route · no backend mutation</footer>
  </main>
}

export { CardFace }
