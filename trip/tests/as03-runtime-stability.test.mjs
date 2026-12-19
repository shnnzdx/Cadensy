import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import React from 'react'
import { useItineraryCanvas } from '../src/final/plan-feature/useItineraryCanvas.js'
import {
  createCardMoveOperation,
  normalizeCardDropTarget,
  previewCardMove,
  resolvePreviewSourceDropTarget,
} from '../src/final/plan-feature/cardDragContract.js'

/**
 * Minimal synchronous React 18 hook harness for behavioral testing of
 * useItineraryCanvas without adding new test dependencies.
 */
function mountHook(renderFn) {
  const internals = React.__SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED
  const states = []
  const refs = []
  const memos = []
  const effects = []
  let stateIdx = 0
  let refIdx = 0
  let memoIdx = 0
  let effectIdx = 0
  let currentProps = null
  let currentResult = null
  let mounted = true

  const depsChanged = (prev, next) => {
    if (!prev || !next || prev.length !== next.length) return true
    return prev.some((value, index) => !Object.is(value, next[index]))
  }

  const dispatcher = {
    useState(initial) {
      const idx = stateIdx++
      if (!(idx in states)) {
        states[idx] = typeof initial === 'function' ? initial() : initial
      }
      const setState = next => {
        const value = typeof next === 'function' ? next(states[idx]) : next
        if (!Object.is(value, states[idx])) {
          states[idx] = value
          if (mounted) rerender(currentProps)
        }
      }
      return [states[idx], setState]
    },
    useRef(initial) {
      const idx = refIdx++
      if (!(idx in refs)) refs[idx] = { current: initial }
      return refs[idx]
    },
    useMemo(factory, deps) {
      const idx = memoIdx++
      if (!(idx in memos) || depsChanged(memos[idx].deps, deps)) {
        memos[idx] = { value: factory(), deps }
      }
      return memos[idx].value
    },
    useCallback(fn, deps) {
      return dispatcher.useMemo(() => fn, deps)
    },
    useEffect(create, deps) {
      const idx = effectIdx++
      const prev = effects[idx]
      if (!prev || depsChanged(prev.deps, deps)) {
        effects[idx] = { create, deps, cleanup: prev?.cleanup || null, dirty: true }
      }
    },
  }

  const flushEffects = () => {
    for (const entry of effects) {
      if (!entry?.dirty) continue
      entry.dirty = false
      if (typeof entry.cleanup === 'function') entry.cleanup()
      const cleanup = entry.create()
      entry.cleanup = typeof cleanup === 'function' ? cleanup : null
    }
  }

  const rerender = props => {
    currentProps = props
    stateIdx = 0
    refIdx = 0
    memoIdx = 0
    effectIdx = 0
    const prevDispatcher = internals.ReactCurrentDispatcher.current
    internals.ReactCurrentDispatcher.current = dispatcher
    try {
      currentResult = renderFn(props)
    } finally {
      internals.ReactCurrentDispatcher.current = prevDispatcher
    }
    flushEffects()
    return currentResult
  }

  const unmount = () => {
    mounted = false
    for (const entry of effects) {
      if (typeof entry?.cleanup === 'function') entry.cleanup()
      if (entry) entry.cleanup = null
    }
  }

  return {
    render: rerender,
    get current() {
      return currentResult
    },
    unmount,
  }
}

function makeCanvasFixture() {
  const presenceEvents = []
  const submittedBatches = []
  const dismissedIds = []
  const timeCard = {
    id: 'tc-1',
    day_date: '2027-06-01',
    time_value: 9.0,
    position_key: 'a0',
    card_version: 1,
  }
  const activityA = {
    id: 'act-a',
    day_date: '2027-06-01',
    title: 'Museum',
    place: 'Chicago',
    position_key: 'a0',
    card_version: 1,
    content_version: 1,
  }
  const activityB = {
    id: 'act-b',
    day_date: '2027-06-01',
    title: 'Park',
    place: 'Chicago',
    position_key: 'a1',
    card_version: 1,
    content_version: 1,
  }
  const snapshot = {
    plan_id: 'plan-1',
    workspace_revision: 1,
    time_cards: [timeCard],
    activity_cards: [activityA, activityB],
    projection: [],
    issues: [],
  }
  const days = [
    {
      id: 'day1',
      label: 'Day 1',
      dayDate: '2027-06-01',
      items: [
        { id: 'act-a', activityCardId: 'act-a', title: 'Museum', dayDate: '2027-06-01', permissions: { can_edit: true } },
        { id: 'act-b', activityCardId: 'act-b', title: 'Park', dayDate: '2027-06-01', permissions: { can_edit: true } },
      ],
    },
  ]
  const app = {
    hasAccountSession: true,
    membershipId: 'mem-1',
    activeTripId: 'trip-1',
    planId: 'plan-1',
    planRevision: 1,
    planSnapshotPending: false,
    pendingA1Write: null,
    pendingCardOperations: [],
    workspacePresence: [],
    workspaceSnapshot: snapshot,
    renderedWorkspaceSnapshot: snapshot,
    startWorkspacePresence: payload => {
      presenceEvents.push({ kind: 'start', payload })
      return Promise.resolve({ ok: true })
    },
    endWorkspacePresence: () => {
      presenceEvents.push({ kind: 'end' })
      return Promise.resolve({ ok: true })
    },
    submitCardOperations: (operations, meta) => {
      const id = `op-${submittedBatches.length + 1}`
      submittedBatches.push({ id, operations, meta })
      return {
        id,
        result: Promise.resolve({
          outcome: 'acknowledged',
          acknowledgement: { workspace_revision: 2, results: [{ card_id: operations[0].card_id, card_version: 2 }] },
        }),
      }
    },
    dismissCardOperation: id => {
      dismissedIds.push(id)
      return true
    },
    refreshPlan: () => Promise.resolve(null),
  }
  return { app, days, timeCard, activityA, activityB, snapshot, presenceEvents, submittedBatches, dismissedIds }
}

const withWindowStub = async fn => {
  const prevWindow = globalThis.window
  const prevDocument = globalThis.document
  const timers = new Set()
  globalThis.window = {
    setTimeout: (cb, ms) => {
      const id = setTimeout(cb, ms)
      timers.add(id)
      return id
    },
    clearTimeout: id => {
      timers.delete(id)
      clearTimeout(id)
    },
    cancelAnimationFrame: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
  }
  globalThis.document = {
    addEventListener: () => {},
    removeEventListener: () => {},
  }
  try {
    await fn()
  } finally {
    timers.forEach(id => clearTimeout(id))
    globalThis.window = prevWindow
    globalThis.document = prevDocument
  }
}

// ---------------------------------------------------------------------------
// BUG-07 — commitTimeEdit ReferenceError on acknowledged TimeCard save
// ---------------------------------------------------------------------------

test('BUG-07: commitTimeEdit settles acknowledged save without ReferenceError and clears draft', async () => {
  await withWindowStub(async () => {
    const fx = makeCanvasFixture()
    const hook = mountHook(props => useItineraryCanvas(props))
    hook.render({ app: fx.app, days: fx.days, openDays: ['day1'], setOpenDays: () => {}, selectPlanItem: () => {} })

    hook.current.beginTimeEdit(fx.timeCard)
    hook.current.updateTimeInput(fx.timeCard.id, '10:30')
    assert.equal(hook.current.hasUnsubmittedTimeEdits, true)

    const outcome = await hook.current.commitTimeEdit(fx.timeCard.id)
    assert.equal(outcome.outcome, 'acknowledged')
    assert.equal(hook.current.timeDraft(fx.timeCard.id), null)
    assert.equal(hook.current.hasUnsubmittedTimeEdits, false)
    assert.deepEqual(hook.current.timeCardSaveState(fx.timeCard.id), { status: 'saved' })

    hook.unmount()
  })
})

// ---------------------------------------------------------------------------
// BUG-08 — Touch drag drop onto previewed source card must preserve last valid target
// ---------------------------------------------------------------------------

test('BUG-08: touch drag adapter preserves last valid target when FLIP preview moves source under finger', async () => {
  const fx = makeCanvasFixture()
  const source = { cardType: 'activity', cardId: 'act-a', cardVersion: 1, dayDate: '2027-06-01' }
  const hoverTarget = { cardType: 'activity', cardId: 'act-b', dayDate: '2027-06-01', edge: 'bottom' }

  // After live preview moves act-a below act-b, pointer hit on act-a itself cannot normalize alone:
  const preview = previewCardMove(fx.snapshot, source, hoverTarget)
  assert.notEqual(preview, fx.snapshot)
  const selfHitTarget = { cardType: 'activity', cardId: 'act-a', dayDate: '2027-06-01', edge: 'bottom' }
  assert.equal(normalizeCardDropTarget(selfHitTarget, fx.snapshot, source), null)

  // resolvePreviewSourceDropTarget preserves lastValidTarget on preview-source self-hit,
  // and clears to null when leaving all lanes.
  const step1 = resolvePreviewSourceDropTarget({ rawTarget: hoverTarget, source, lastValidTarget: null })
  assert.equal(step1.isPreviewSource, false)
  assert.deepEqual(step1.lastValidTarget, hoverTarget)

  const step2 = resolvePreviewSourceDropTarget({
    rawTarget: selfHitTarget,
    source,
    lastValidTarget: step1.lastValidTarget,
  })
  assert.equal(step2.isPreviewSource, true)
  assert.deepEqual(step2.target, hoverTarget)

  const step3 = resolvePreviewSourceDropTarget({
    rawTarget: null,
    source,
    lastValidTarget: step2.lastValidTarget,
  })
  assert.equal(step3.target, null)
  assert.equal(step3.lastValidTarget, null)

  // The current touch adapter resolves through frozen logical geometry and cancels without a drop.
  const canvasSource = await readFile(new URL('../src/final/plan-feature/ItineraryCanvas.jsx', import.meta.url), 'utf8')
  const touchAdapter = canvasSource.slice(canvasSource.indexOf('const onTouchDown = event =>'), canvasSource.indexOf('const onEscape = event =>'))
  assert.match(touchAdapter, /capture\(data\)/)
  assert.match(touchAdapter, /resolve\(touch\.data, event\.clientX, event\.clientY\)/)
  assert.match(touchAdapter, /finishCardDrag\(target, !target\)/)
  assert.match(touchAdapter, /const onTouchCancel[\s\S]*?cancelCardDrag\(\)/)
  assert.match(canvasSource, /logicalDropTarget\(\{ days, source/)
  assert.match(canvasSource, /measureDay\(day, source\.cardType, rect\)/)

  // And the resolved target produces the valid semantic move operation.
  const op = createCardMoveOperation(fx.snapshot, source, step2.target)
  assert.equal(op?.action, 'move_activity_card')
  assert.equal(op?.card_id, 'act-a')
  assert.equal(op?.before_card_id, null)
})

// ---------------------------------------------------------------------------
// BUG-09 — Presence cleanup on closeReplace and on Plan unmount while editing/dragging
// ---------------------------------------------------------------------------

test('BUG-09: closeReplace ends active editing presence', async () => {
  await withWindowStub(async () => {
    const fx = makeCanvasFixture()
    const hook = mountHook(props => useItineraryCanvas(props))
    hook.render({ app: fx.app, days: fx.days, openDays: ['day1'], setOpenDays: () => {}, selectPlanItem: () => {} })

    hook.current.openReplace('act-a')
    assert.equal(fx.presenceEvents.filter(e => e.kind === 'start').length, 1)
    assert.equal(fx.presenceEvents.filter(e => e.kind === 'end').length, 0)

    hook.current.closeReplace()
    assert.equal(fx.presenceEvents.filter(e => e.kind === 'end').length, 1)
    hook.unmount()
  })
})

test('BUG-09: unmounting canvas while editing a TimeCard or dragging a card ends workspace presence', async () => {
  await withWindowStub(async () => {
    // Case 1: unmount while editing a TimeCard
    const fx1 = makeCanvasFixture()
    const hook1 = mountHook(props => useItineraryCanvas(props))
    hook1.render({ app: fx1.app, days: fx1.days, openDays: ['day1'], setOpenDays: () => {}, selectPlanItem: () => {} })
    hook1.current.beginTimeEdit(fx1.timeCard)
    assert.equal(fx1.presenceEvents.filter(e => e.kind === 'start').length, 1)
    hook1.unmount()
    assert.equal(fx1.presenceEvents.filter(e => e.kind === 'end').length, 1)

    // Case 2: unmount while dragging a card
    const fx2 = makeCanvasFixture()
    const hook2 = mountHook(props => useItineraryCanvas(props))
    hook2.render({ app: fx2.app, days: fx2.days, openDays: ['day1'], setOpenDays: () => {}, selectPlanItem: () => {} })
    assert.equal(hook2.current.beginCardDrag({ cardType: 'activity', cardId: 'act-a' }), true)
    assert.equal(fx2.presenceEvents.filter(e => e.kind === 'start').length, 1)
    hook2.unmount()
    assert.equal(fx2.presenceEvents.filter(e => e.kind === 'end').length, 1)
  })
})

// ---------------------------------------------------------------------------
// FIX-02 — Delayed TimeCard ACK & Presence Ownership (Scenarios A, B, C, D)
// ---------------------------------------------------------------------------

function deferred() {
  let resolve
  let reject
  const promise = new Promise((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

function makeStatefulPresenceFixture() {
  const fx = makeCanvasFixture()
  const timeCardB = {
    id: 'tc-2',
    day_date: '2027-06-01',
    time_value: 11.0,
    position_key: 'a1',
    card_version: 1,
  }
  fx.snapshot.time_cards.push(timeCardB)
  const pendingOps = []
  let activePresence = null
  const deleteCalls = []

  fx.app.startWorkspacePresence = payload => {
    activePresence = {
      tripId: fx.app.activeTripId,
      planId: fx.app.planId,
      cardType: payload.cardType,
      cardId: payload.cardId,
      activityKind: payload.activityKind,
      owner: payload.owner ?? null,
    }
    fx.presenceEvents.push({ kind: 'start', payload })
    return Promise.resolve({ ok: true })
  }
  fx.app.endWorkspacePresence = (owner = null) => {
    if (owner != null && activePresence?.owner !== owner) {
      return Promise.resolve(null)
    }
    deleteCalls.push({ tripId: fx.app.activeTripId, owner, clearedCardId: activePresence?.cardId ?? null })
    activePresence = null
    fx.presenceEvents.push({ kind: 'end', owner })
    return Promise.resolve({ ok: true })
  }
  fx.app.submitCardOperations = (operations, meta) => {
    const id = `op-${fx.submittedBatches.length + 1}`
    const gate = deferred()
    fx.submittedBatches.push({ id, operations, meta, gate })
    pendingOps.push({ id, gate })
    return { id, result: gate.promise }
  }

  return {
    ...fx,
    timeCardB,
    pendingOps,
    deleteCalls,
    getActivePresence: () => activePresence,
  }
}

test('FIX-02 Scenario A: delayed TimeCard A ACK does not end Card B presence in the same workspace', async () => {
  await withWindowStub(async () => {
    const fx = makeStatefulPresenceFixture()
    const hook = mountHook(props => useItineraryCanvas(props))
    hook.render({ app: fx.app, days: fx.days, openDays: ['day1'], setOpenDays: () => {}, selectPlanItem: () => {} })

    // 1. Begin editing TimeCard A and submit with a delayed ACK.
    hook.current.beginTimeEdit(fx.timeCard)
    hook.current.updateTimeInput(fx.timeCard.id, '10:15')
    const commitPromise = hook.current.commitTimeEdit(fx.timeCard.id)
    assert.equal(fx.submittedBatches.length, 1)

    // 2. While A's ACK is still in flight, start editing Card B (Replace popover on act-b).
    hook.current.openReplace('act-b')
    assert.equal(fx.getActivePresence()?.cardId, 'act-b')

    // 3. Release A's delayed ACK.
    fx.submittedBatches[0].gate.resolve({
      outcome: 'acknowledged',
      acknowledgement: { workspace_revision: 2, results: [{ card_id: fx.timeCard.id, card_version: 2 }] },
    })
    await commitPromise

    // 4. Card B's active presence MUST remain intact.
    assert.equal(fx.getActivePresence()?.cardId, 'act-b', 'delayed ACK for TimeCard A must not clear active presence for Card B')
    assert.equal(fx.deleteCalls.length, 0, 'delayed ACK for TimeCard A must not send DELETE while Card B owns presence')

    hook.unmount()
  })
})

test('FIX-02 Scenario B: delayed TimeCard A ACK does not end presence after switching workspaces', async () => {
  await withWindowStub(async () => {
    const fx = makeStatefulPresenceFixture()
    const hook = mountHook(props => useItineraryCanvas(props))
    hook.render({ app: fx.app, days: fx.days, openDays: ['day1'], setOpenDays: () => {}, selectPlanItem: () => {} })

    // 1. Begin editing TimeCard A on trip-1 and submit with a delayed ACK.
    hook.current.beginTimeEdit(fx.timeCard)
    hook.current.updateTimeInput(fx.timeCard.id, '10:30')
    const commitPromise = hook.current.commitTimeEdit(fx.timeCard.id)
    assert.equal(fx.submittedBatches.length, 1)

    // 2. Switch to trip-2 / plan-2 and establish new presence there.
    fx.app.activeTripId = 'trip-2'
    fx.app.planId = 'plan-2'
    hook.render({ app: { ...fx.app }, days: fx.days, openDays: ['day1'], setOpenDays: () => {}, selectPlanItem: () => {} })
    hook.current.openReplace('act-a')
    assert.equal(fx.getActivePresence()?.tripId, 'trip-2')
    assert.equal(fx.getActivePresence()?.cardId, 'act-a')

    // 3. Release trip-1's delayed ACK.
    fx.submittedBatches[0].gate.resolve({
      outcome: 'acknowledged',
      acknowledgement: { workspace_revision: 2, results: [{ card_id: fx.timeCard.id, card_version: 2 }] },
    })
    await commitPromise

    // 4. trip-2's active presence MUST remain intact.
    assert.equal(fx.getActivePresence()?.tripId, 'trip-2', 'delayed ACK from trip-1 must not clear trip-2 presence')
    assert.equal(fx.deleteCalls.filter(call => call.tripId === 'trip-2').length, 0)

    hook.unmount()
  })
})

test('FIX-02 Scenario C: delayed TimeCard A ACK after unmount and remount does not end new presence', async () => {
  await withWindowStub(async () => {
    const fx = makeStatefulPresenceFixture()
    const hook1 = mountHook(props => useItineraryCanvas(props))
    hook1.render({ app: fx.app, days: fx.days, openDays: ['day1'], setOpenDays: () => {}, selectPlanItem: () => {} })

    // 1. Begin editing TimeCard A and commit with delayed ACK.
    hook1.current.beginTimeEdit(fx.timeCard)
    hook1.current.updateTimeInput(fx.timeCard.id, '10:45')
    const commitPromise = hook1.current.commitTimeEdit(fx.timeCard.id)

    // 2. Unmount canvas while save is in flight -> old presence is cleaned up.
    hook1.unmount()
    assert.equal(fx.getActivePresence(), null, 'unmount must clean up in-flight presence')
    const deletesAfterUnmount = fx.deleteCalls.length

    // 3. Remount canvas in the SAME workspace and start a new edit on TimeCard B.
    const hook2 = mountHook(props => useItineraryCanvas(props))
    hook2.render({ app: fx.app, days: fx.days, openDays: ['day1'], setOpenDays: () => {}, selectPlanItem: () => {} })
    hook2.current.beginTimeEdit(fx.timeCardB)
    assert.equal(fx.getActivePresence()?.cardId, fx.timeCardB.id)

    // 4. Release old TimeCard A ACK.
    fx.submittedBatches[0].gate.resolve({
      outcome: 'acknowledged',
      acknowledgement: { workspace_revision: 2, results: [{ card_id: fx.timeCard.id, card_version: 2 }] },
    })
    await commitPromise

    // 5. Remounted canvas's TimeCard B presence MUST remain intact.
    assert.equal(fx.getActivePresence()?.cardId, fx.timeCardB.id, 'stale ACK from unmounted canvas must not clear remounted presence')
    assert.equal(fx.deleteCalls.length, deletesAfterUnmount, 'stale ACK must not emit an extra DELETE')

    hook2.unmount()
  })
})

test('FIX-02 Scenario D: unmount after drag cancel does not emit duplicate DELETE or disturb new presence', async () => {
  await withWindowStub(async () => {
    const fx = makeStatefulPresenceFixture()
    const hook = mountHook(props => useItineraryCanvas(props))
    hook.render({ app: fx.app, days: fx.days, openDays: ['day1'], setOpenDays: () => {}, selectPlanItem: () => {} })

    assert.equal(hook.current.beginCardDrag({ cardType: 'activity', cardId: 'act-a' }), true)
    assert.equal(fx.getActivePresence()?.cardId, 'act-a')

    // Simulate child ItineraryCanvas cleanup calling cancelCardDrag right before parent unmount.
    hook.current.cancelCardDrag()
    assert.equal(fx.deleteCalls.length, 1)
    hook.unmount()
    assert.equal(fx.deleteCalls.length, 1, 'parent unmount after cancelCardDrag must not emit a duplicate DELETE')
  })
})

// ---------------------------------------------------------------------------
// AS-04C — Remaining Presence Ownership Boundary (unowned unmount fallback)
// ---------------------------------------------------------------------------

test('AS-04C: unmounting canvas with a retained conflict TimeDraft does not clear another owner presence', async () => {
  await withWindowStub(async () => {
    const fx = makeStatefulPresenceFixture()
    const hook1 = mountHook(props => useItineraryCanvas(props))
    hook1.render({ app: fx.app, days: fx.days, openDays: ['day1'], setOpenDays: () => {}, selectPlanItem: () => {} })

    // 1. Begin editing TimeCard A, submit, and receive a 409 conflict:
    //    its presence ends (presenceOwnerRef becomes null), while the conflict TimeDraft stays mounted.
    hook1.current.beginTimeEdit(fx.timeCard)
    hook1.current.updateTimeInput(fx.timeCard.id, '10:15')
    const commitPromise = hook1.current.commitTimeEdit(fx.timeCard.id)
    fx.submittedBatches[0].gate.resolve({
      outcome: 'conflicted',
      failure: { message: 'This time card changed elsewhere.' },
    })
    await commitPromise
    assert.equal(hook1.current.timeDraft(fx.timeCard.id)?.status, 'conflict', 'conflict draft remains in timeDraftsRef')
    assert.equal(fx.getActivePresence(), null, 'TimeCard A presence ended on settlement')
    const deletesAfterConflict = fx.deleteCalls.length

    // 2. A newer interaction / mounted canvas now owns active presence in TripAppState.
    const newerOwner = Symbol('newer-interaction')
    await fx.app.startWorkspacePresence({
      cardType: 'activity',
      cardId: 'act-b',
      activityKind: 'editing',
      owner: newerOwner,
    })
    assert.equal(fx.getActivePresence()?.cardId, 'act-b')

    // 3. Old canvas unmounts while still holding the conflict TimeDraft.
    //    It no longer owns presence and MUST NOT call unowned endWorkspacePresence().
    hook1.unmount()

    assert.equal(
      fx.getActivePresence()?.cardId,
      'act-b',
      'unmounting a canvas with a retained conflict TimeDraft must not clear a newer interaction presence',
    )
    assert.equal(
      fx.deleteCalls.length,
      deletesAfterConflict,
      'unmounting a canvas that no longer owns presence must not emit an unowned DELETE',
    )
  })
})
