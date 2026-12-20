import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

// Candidate 3 characterization:
// These tests freeze the current PlanFeature behavior while extraction deepens.

const finalAppUrl = new URL("../../trip/src/final/FinalApp.jsx", import.meta.url);
const planFeatureUrl = new URL("../../trip/src/final/plan-feature/PlanFeature.jsx", import.meta.url);
const interactionRuntimeUrl = new URL("../../trip/src/final/plan-feature/usePlanInteractionRuntime.js", import.meta.url);
const assistantFlowUrl = new URL("../../trip/src/final/plan-feature/useAssistantChangeRequestFlow.js", import.meta.url);

async function loadFinalAppSource() {
  return readFile(finalAppUrl, "utf8");
}

async function loadPlanFeatureSource() {
  return readFile(planFeatureUrl, "utf8");
}

async function loadInteractionRuntimeSource() {
  return readFile(interactionRuntimeUrl, "utf8");
}

async function loadAssistantFlowSource() {
  return readFile(assistantFlowUrl, "utf8");
}

test("phase 2 FinalApp mounts PlanFeature behind a thin plan route wrapper and keeps imperative navigation execution local", async () => {
  const source = await loadFinalAppSource();

  assert.match(source, /import PlanFeature from '\.\/plan-feature\/PlanFeature\.jsx'/);
  assert.match(source, /function PlanRoute\(\) \{/);
  assert.match(source, /const handlePlanFeatureCommand = useCallback\(command => \{/);
  assert.match(source, /if \(!command \|\| command\.type !== 'navigate' \|\| !command\.to\) return/);
  assert.match(source, /window\.setTimeout\(\(\) => navigate\(command\.to\), command\.delayMs\)/);
  assert.match(source, /return <TripShell><PlanFeature onCommand=\{handlePlanFeatureCommand\}\/><\/TripShell>/);
  assert.match(source, /<Route path="\/trip\/:tripId\/plan" element={<PlanRoute\/>}\/>/);
});

test("phase 5 FinalApp no longer retains legacy plan-page orchestration after the PlanFeature cutover", async () => {
  const source = await loadFinalAppSource();

  assert.doesNotMatch(source, /import TripMap from '\.\/TripMap\.jsx'/);
  assert.doesNotMatch(source, /function NewTripPlan\(/);
  assert.doesNotMatch(source, /const groupCommentsByItem =/);
  assert.doesNotMatch(source, /function PlanPage\(/);
  assert.doesNotMatch(source, /function AssistantDrawer\(/);
  assert.doesNotMatch(source, /function ChangeConfirmCard\(/);
});

test("phase 4 PlanFeature consumes coherent view and actions surfaces from both deep hooks", async () => {
  const source = await loadPlanFeatureSource();

  assert.match(source, /import \{ usePlanInteractionRuntime \} from '\.\/usePlanInteractionRuntime\.js'/);
  assert.match(source, /import \{ useAssistantChangeRequestFlow \} from '\.\/useAssistantChangeRequestFlow\.js'/);
  assert.match(source, /const \{\s*view,\s*actions,\s*\} = usePlanInteractionRuntime\(\{ currentTrip \}\)/s);
  assert.match(source, /const \{\s*view,\s*actions,\s*\} = useAssistantChangeRequestFlow\(\{/s);
  assert.match(source, /onResolvedOutcome=\{resolution => \{/);
  assert.match(source, /if \(resolution\.kind === 'focus-item'\) \{/);
  assert.match(source, /actions\.closeDrawer\(\)\s*actions\.focusPlanItem\(resolution\.itemId\)/s);
  assert.doesNotMatch(source, /focus-round/);
  assert.doesNotMatch(source, /tripHref\(currentTrip\.id, 'conflict'\)/);
});

test("phase 3 interaction runtime shares selected activity and active day through the workspace store", async () => {
  const source = await loadInteractionRuntimeSource();

  assert.match(source, /const selectedTripItemId = useWorkspaceUiStore\(state => state\.selectedActivityId\)/);
  assert.match(source, /const setSelectedTripItemId = useWorkspaceUiStore\(state => state\.selectActivity\)/);
  assert.match(source, /const \[highlightedItemId, setHighlightedItemId\] = useState\(null\)/);
  assert.match(source, /const railDay = useWorkspaceUiStore\(state => state\.activeDayId\)/);
  assert.match(source, /const setRailDay = useWorkspaceUiStore\(state => state\.setActiveDay\)/);
  assert.match(source, /const focusPlanItem = useCallback\(\(itemId\) => \{/);
  assert.match(source, /document\.getElementById\(`trip-item-\$\{itemId\}`\)\?\.scrollIntoView/);
  assert.doesNotMatch(source, /data-round-item-id/);
  assert.match(source, /const dayId = itemDayById\[itemId\]/);
  assert.match(source, /if \(dayId\) setOpenDays\(current => current\.includes\(dayId\) \? current : \[\.\.\.current, dayId\]\)/);
  assert.match(source, /const focusItemId = new URLSearchParams\(location\.search\)\.get\('focus'\)/);
  assert.match(source, /if \(focusItemId && days\.length\) focusPlanItem\(focusItemId\)/);
  assert.match(source, /scrollIntoView\(\{ block: 'center', behavior: 'smooth' \}\)/);
  assert.match(source, /window\.setTimeout\(\(\) => setHighlightedItemId\(current => current === itemId \? null : current\), 1800\)/);
  assert.match(source, /const handleSelectTripItem = useCallback\(itemId => focusPlanItem\(itemId\), \[focusPlanItem\]\)/);
  assert.match(source, /const railDays = useMemo\(\(\) => railDay === 'all' \? days : days\.filter\(day => day\.id === railDay\), \[days, railDay\]\)/);
});

test("phase 3 interaction runtime currently owns comments polling lifecycle and local grouped comment state", async () => {
  const source = await loadInteractionRuntimeSource();

  assert.match(source, /const \[comments, setComments\] = useState\(\{\}\)/);
  assert.match(source, /const \[commenting, setCommenting\] = useState\(null\)/);
  assert.match(source, /const \[commentDraft, setCommentDraft\] = useState\(''\)/);
  assert.match(source, /const \[commentError, setCommentError\] = useState\(''\)/);
  assert.match(source, /if \(!app\.loadComments \|\| !days\.length\) return undefined/);
  assert.match(source, /const rows = await app\.loadComments\(\)/);
  assert.match(source, /setComments\(groupCommentsByItem\(rows\)\)/);
  assert.match(source, /setCommentError\(''\)/);
  assert.match(source, /setCommentError\('Could not load group notes\.'\)/);
  assert.match(source, /const timer = window\.setInterval\(load, 5000\)/);
  assert.match(source, /window\.clearInterval\(timer\)/);
});

test("phase 3 interaction runtime comment composer currently toggles inline per-item, posts through TripAppState, and resets locally", async () => {
  const source = await loadInteractionRuntimeSource();

  assert.match(source, /const toggleCommentComposer = useCallback\(itemId => \{/);
  assert.match(source, /setCommenting\(current => current === itemId \? null : itemId\)/);
  assert.match(source, /if \(!commentDraft\.trim\(\)\) return/);
  assert.match(source, /const saved = await app\.addComment\(id, commentDraft\.trim\(\)\)/);
  assert.match(source, /setComments\(current => \(\{\s*\.\.\.current,\s*\[id\]: \[\.\.\.\(current\[id\] \|\| \[\]\)\.filter\(comment => comment\.id !== saved\.id\), saved\],\s*\}\)\)/s);
  assert.match(source, /setCommentDraft\(''\)/);
  assert.match(source, /setCommenting\(null\)/);
  assert.match(source, /app\.notify\('Group note posted'\)/);
  assert.match(source, /setCommentError\(err\.status === 422 \? 'Write a note before posting\.' : 'Could not post this note\.'\)/);
  assert.match(source, /const cancelCommentComposer = useCallback\(\(\) => \{/);
});

test("phase 3 interaction runtime coordinates the itinerary canvas and booking without an overflow menu", async () => {
  const source = await loadInteractionRuntimeSource();

  assert.match(source, /useItineraryCanvas/);
  assert.doesNotMatch(source, /moreWrap/);
  assert.doesNotMatch(source, /toggleMenu/);
  assert.match(source, /const openDrawer = useCallback\(\(item, mode, day\) => \{/);
  assert.match(source, /setDrawerMode\(mode\)/);
  assert.match(source, /const toggleBooked = useCallback\(async item => \{/);
  assert.match(source, /item\?\.permissions\?\.can_manage_booking/);
  assert.match(source, /const nextBooked = !item\.booked/);
  assert.match(source, /await app\.setItemBooked\(item\.id, nextBooked\)/);
  assert.match(source, /app\.notify\(nextBooked \? 'Marked as booked' : 'Booked status removed'\)/);
  assert.match(source, /app\.notify\(err\.status === 404 \? 'This plan item no longer exists\.' : 'Could not update booking status\.'\)/);
});

test("phase 3 interaction runtime currently owns drawer lifecycle state without absorbing drawer conversation behavior", async () => {
  const hookSource = await loadInteractionRuntimeSource();
  const featureSource = await loadPlanFeatureSource();

  assert.match(hookSource, /const \[drawerItem, setDrawerItem\] = useState\(null\)/);
  assert.match(hookSource, /const \[drawerMode, setDrawerMode\] = useState\('ask'\)/);
  assert.match(hookSource, /setDrawerItem\(day \? \{ \.\.\.item, dayLabel: `\$\{day\.label\}[\s\S]*?\$\{day\.date\}` \} : item\)/);
  assert.match(hookSource, /const closeDrawer = useCallback\(\(\) => setDrawerItem\(null\), \[\]\)/);
  assert.match(featureSource, /function AssistantDrawer\(\{ item, mode, onClose, onCommand, onResolvedOutcome, inline = false \}\)/);
});

test("PR-06B.4 assistant flow delegates history and submission identity to the durable server conversation seam", async () => {
  const source = await loadAssistantFlowSource();

  assert.match(source, /const \[pendingRedirect, setPendingRedirect\] = useState\(''\)/);
  assert.match(source, /const \[draft, setDraft\] = useState\(''\)/);
  assert.match(source, /import \{ useDurableConversation \} from '\.\.\/useDurableConversation\.js'/);
  assert.match(source, /const durable = useDurableConversation\(\{ app, scope: 'plan_assistant', itemId \}\)/);
  assert.match(source, /const messages = useMemo\(\(\) => \{\s*let mostRecentUserText = ''\s*return durable\.messages\.map/s);
  assert.match(source, /const sending = Boolean\(durable\.pending\)/);
  assert.match(source, /setDraft\(promptExamples\[mode\] \|\| ''\)/);
  assert.match(source, /setMessageDetails\(\{\}\)/);
  assert.match(source, /setPendingRedirect\(''\)/);
  assert.match(source, /const placeholder = mode === 'global'\s*\? 'Ask Cadensy or request a change\.\.\.'\s*: 'Ask about this item or request a change\.\.\.'/s);
  assert.match(source, /thread\.scrollTo\(\{ top: thread\.scrollHeight, behavior: 'smooth' \}\)/);
  assert.match(source, /window\.setTimeout\(\(\) => inputRef\.current\?\.focus\(\{ preventScroll: true \}\), 80\)/);
  assert.match(source, /await durable\.send\(\{ text, selectedPlanItemId: itemId \}\)/);
  assert.match(source, /advisoryCandidatesFromPersisted/);
  assert.doesNotMatch(source, /chatWithTrip\(/);
  assert.doesNotMatch(source, /historyTurnFromMessage/);
});

test("phase 4 assistant flow currently owns proposal apply state, submitChange branching, and confirm redirect command generation", async () => {
  const source = await loadAssistantFlowSource();

  assert.match(source, /const applyProposal = async \(message, proposedChange\) => \{/);
  assert.match(source, /bindAssistantApplyContext/);
  assert.match(source, /itemContentVersion: binding\.itemContentVersion/);
  assert.match(source, /expectedRevision: nextAttempt\.expectedRevision/);
  assert.match(source, /idempotencyKey: nextAttempt\.idempotencyKey/);
  assert.doesNotMatch(source, /capturedPlanRevision \?\? app\.planRevision/);
  assert.doesNotMatch(source, /options: roundAlternativesFrom/);
  assert.doesNotMatch(source, /Vote opened/);
  assert.doesNotMatch(source, /outcome\.path === 'round'/);
  assert.match(source, /classifyAssistantApplyResult/);
  assert.match(source, /app\.notify\('Updated'\)/);
  assert.doesNotMatch(source, /followup\.kind === 'cleared'/);
  assert.doesNotMatch(source, /if \(outcome\.refresh === 'failed' \|\| outcome\.refresh === 'pending'\)/);
  assert.match(source, /onResolvedOutcome\?\.\(\{ kind: 'focus-item', itemId: targetItem\.id, outcome, targetItem \}\)/);
  assert.match(source, /const applyError = assistantErrorText\(err\)/);
});

test("phase 4 AssistantDrawer consumes a coherent assistant-flow view and actions interface", async () => {
  const source = await loadPlanFeatureSource();

  assert.match(source, /const \{\s*view,\s*actions,\s*\} = useAssistantChangeRequestFlow\(\{/s);
  assert.match(source, /onResolvedOutcome,\s*\}\)/s);
  assert.match(source, /ref=\{view\.threadRef\}/);
  assert.match(source, /view\.durable\.nextBefore !== null/);
  assert.match(source, /actions\.loadOlderMessages/);
  assert.match(source, /view\.durable\.error/);
  assert.match(source, /onApply=\{\(\) => actions\.applyProposal\(message, message\.proposedChange\)\}/);
  assert.match(source, /onDismiss=\{\(\) => actions\.dismissProposal\(message\.id\)\}/);
  assert.match(source, /view\.pendingRedirect && <p className="redirectHint">\{view\.pendingRedirect\}<\/p>/);
  assert.match(source, /ref=\{view\.inputRef\} value=\{view\.draft\} disabled=\{!view\.durable\.runtimeAvailable\} onChange=\{event => actions\.updateDraft\(event\.target\.value\)\}/);
  assert.match(source, /disabled=\{view\.sending \|\| !view\.durable\.runtimeAvailable \|\| !view\.draft\.trim\(\)\} onClick=\{actions\.sendMessage\}/);
});

test("phase 4 plan page currently owns loading, error, decision, and empty-created-plan notices", async () => {
  const source = await loadPlanFeatureSource();

  // The extracted decision is behavior-tested in planner-product-presentation.test.mjs.
  assert.match(source, /import \{ initialPlanningSurface \} from '\.\/generationPresentation\.js'/);
  assert.match(source, /if \(initialPlanningSurface\(\{ snapshot: app\.workspaceSnapshot, days: view\.days, run: app\.generationRun, initialLoading: app\.loading\.initial \}\)\) return <NewTripPlan key=\{currentTrip\.id\} currentTrip=\{currentTrip\}\/>/);
  assert.match(source, /app\.loading\.initial && <div className="planNotice">[\s\S]*?<strong>Loading trip data<\/strong><p>Fetching the current plan from the backend\.<\/p>[\s\S]*?<\/div>/);
  assert.match(source, /app\.error && <div className="planNotice">[\s\S]*?<strong>Backend request failed<\/strong><p>\{app\.error\}<\/p>[\s\S]*?onClick=\{app\.refreshAll\}>Retry<\/button><\/div>/);
  assert.match(source, /FinalPlanApprovalPanel/);
  assert.match(source, /OfflineChangeSummaryBanner/);
  assert.doesNotMatch(source, /conflictCreated/);
  assert.doesNotMatch(source, /decisionResolved/);
  assert.doesNotMatch(source, /renderRounds/);
});
