import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'

const source = async path => readFile(new URL(path, import.meta.url), 'utf8')

test('production Canvas uses Pragmatic native drag, real-height card targets, empty lanes, and touch fallback', async () => {
  const canvas = await source('../src/final/plan-feature/ItineraryCanvas.jsx')
  assert.match(canvas, /from '@atlaskit\/pragmatic-drag-and-drop\/element\/adapter'/)
  assert.match(canvas, /attachClosestEdge\(cardData\(target\)/)
  assert.match(canvas, /data-cw-lane data-cw-type="time"/)
  assert.match(canvas, /data-cw-lane data-cw-type="activity"/)
  assert.match(canvas, /setTimeout\(\(\) => \{[\s\S]{0,100}canvas\.beginCardDrag\(data\)[\s\S]{0,50}\}, 220\)/)
  assert.match(canvas, /new MutationObserver/)
  assert.match(canvas, /requestAnimationFrame\(autoScrollTouch\)/)
  assert.match(canvas, /releasePointerCapture\(touch\.pointerId\)/)
  assert.doesNotMatch(canvas, /view\.app\.renderedWorkspaceSnapshot, view\.app\.workspaceSnapshot, view\.openDays/)
  assert.match(canvas, /nativeSetDragImage\(card, 18, 18\)/)
  assert.match(canvas, /node\?\.animate\?\.\(/)
  assert.match(canvas, /onDropTargetChange: \(\{ location \}\) => updateCardDragTarget\(location\)/)
})

test('Canvas drop outside a lane clears the target, and semantic operations submit only after release', async () => {
  const canvas = await source('../src/final/plan-feature/ItineraryCanvas.jsx')
  const interaction = await source('../src/final/plan-feature/useItineraryCanvas.js')
  assert.match(canvas, /if \(!target\) hoveredDropTargetRef\.current = null/)
  assert.match(canvas, /if \(!isPreviewSource\) canvas\.hoverCardTarget\(target\)/)
  assert.match(canvas, /isPreviewSource && hasDropTarget \? hoveredDropTargetRef\.current : rawTarget/)
  assert.match(canvas, /void canvas\.finishCardDrag\(target, false\)/)
  assert.doesNotMatch(canvas, /getIsSticky:/, 'leaving every Lane must clear the active drop target before release')
  assert.match(interaction, /if \(!active \|\| !rawTarget \|\| rawTarget\.cardType !== active\.source\.cardType\)/)
  assert.match(interaction, /createCardMoveOperation\(snapshot, active\.source, rawTarget\)/)
  assert.match(interaction, /liveApp\.submitCardOperations\?\.\(\[operation\]/)
  assert.match(interaction, /onDateChange = useCallback\([\s\S]*?const operationScope = editingScopeFor\(app\)[\s\S]*?\.then\(result => \{\s*if \(!scopeIsCurrent\(operationScope\)\) return/)
  assert.match(interaction, /confirmRemove = useCallback\([\s\S]*?const operationScope = editingScopeFor\(app\)[\s\S]*?\.then\(result => \{\s*if \(!scopeIsCurrent\(operationScope\)\) return/)
  assert.match(interaction, /gesture\.kind === 'block' \|\| !gesture\.canDrag/)
  assert.doesNotMatch(interaction, /submitOperations\(finish\.operations/)
})

test('Canvas TimeCard editing remains local until commit and Manual Add creates independent semantic cards', async () => {
  const interaction = await source('../src/final/plan-feature/useItineraryCanvas.js')
  const plan = await source('../src/final/plan-feature/PlanFeature.jsx')
  assert.match(interaction, /const committed = commitTimeDraft\(current\)/)
  assert.match(interaction, /app\.submitCardOperations\?\.\(\[committed\.operation\]/)
  assert.match(plan, /createActivityCardOperation\(/)
  assert.match(plan, /createTimeCardOperation\(/)
  assert.match(plan, /const operations = \[[\s\S]*createActivityCardOperation[\s\S]*createTimeCardOperation[\s\S]*\]/)
  const canvas = await source('../src/final/plan-feature/ItineraryCanvas.jsx')
  assert.match(canvas, /saveState\?\.status === 'conflict' && draft\?\.status === 'conflict'/)
  assert.match(interaction, /reapplyTimeConflict = useCallback\([\s\S]*?\}, \[timeDraftFor, writeTimeDraft\]\)/)
})

test('acknowledged card writes refresh only the still-current session and workspace identity', async () => {
  const state = await source('../src/final/TripAppState.jsx')
  assert.match(state, /onAcknowledged: async attempt => \{\s*const currentFacts = technicalSessionFactsRef\.current/)
  assert.match(state, /hasAccountSession: technicalSessionFactsRef\.current\?\.accountAuth === true/)
  assert.match(state, /hasAccountSession: currentFacts\.accountAuth === true/)
  assert.match(state, /hasAccountSession: currentFacts\?\.accountAuth === true/)
  assert.doesNotMatch(state, /technicalSessionFactsRef\.current\?\.hasAccountSession|currentFacts\??\.hasAccountSession/)
  assert.match(state, /attempt\.membershipId === currentFacts\.membershipId[\s\S]*attempt\.tripId === activeTripIdRef\.current && attempt\.planId === planIdRef\.current/)
})
