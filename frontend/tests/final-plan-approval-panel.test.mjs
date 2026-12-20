import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import {
  hasUnsettledWorkspaceMutations,
  hasUnsubmittedTimeEdits,
  isCurrentFinalPlanRequest,
  shouldApplyFinalPlanStatus,
} from "../../trip/src/final/plan-feature/finalPlanPanelContract.js";
import { enqueuePresenceRequest } from "../../trip/src/final/presenceRequestQueue.js";

test("final plan panel states the approval and closed-invite copy", async () => {
  const source = await readFile(
    new URL("../../trip/src/final/plan-feature/FinalPlanApprovalPanel.jsx", import.meta.url),
    "utf8",
  );
  assert.match(source, /You approved this itinerary/);
  assert.match(source, /The invite remains closed/);
  assert.match(source, /The itinerary changed since you last looked — please review and approve again/);
  assert.match(source, /approved an earlier version — needs re-approval/);
  assert.match(source, /All current participants approved this itinerary version/);
  assert.match(source, /The invite remains closed/);
  assert.match(source, /Download itinerary/);
  assert.match(source, /reviewedRevision\.planId, reviewedRevision\.itineraryRevision/);
  assert.match(source, /saved shared workspace/);
  assert.match(source, /issue\.day_date/);
  assert.match(source, /issue\.affected_card_ids/);
});

test("final approval waits for local drafts and unsettled semantic writes", () => {
  assert.equal(hasUnsubmittedTimeEdits({ untouched: { originalText: "10:00", value: "10:00", submitted: false } }), false);
  assert.equal(hasUnsubmittedTimeEdits({ dirty: { originalText: "10:00", value: "11:00", submitted: false } }), true);
  assert.equal(hasUnsubmittedTimeEdits({ queued: { originalText: "10:00", value: "11:00", submitted: true } }), false);
  assert.equal(hasUnsettledWorkspaceMutations([{ status: "queued" }]), true);
  assert.equal(hasUnsettledWorkspaceMutations([{ status: "unknown" }]), true);
  assert.equal(hasUnsettledWorkspaceMutations([{ status: "conflicted" }]), false);
});

test("late final-plan status cannot cross trip, plan, request, or workspace epochs", () => {
  const base = {
    requestTripId: "trip-a",
    currentTripId: "trip-a",
    requestPlanId: "plan-a",
    currentPlanId: "plan-a",
    requestSequence: 2,
    currentSequence: 2,
    requestScopeKey: "trip-a:revision-4",
    currentScopeKey: "trip-a:revision-4",
    status: { plan_id: "plan-a", itinerary_revision: 4 },
  };
  assert.equal(shouldApplyFinalPlanStatus(base), true);
  assert.equal(shouldApplyFinalPlanStatus({ ...base, currentTripId: "trip-b" }), false);
  assert.equal(shouldApplyFinalPlanStatus({ ...base, currentPlanId: "plan-b" }), false);
  assert.equal(shouldApplyFinalPlanStatus({ ...base, currentSequence: 3 }), false);
  assert.equal(shouldApplyFinalPlanStatus({ ...base, currentScopeKey: "trip-a:revision-5" }), false);
});

test("TripAppState final-plan reads are fenced by trip, membership, session, and request order", () => {
  const current = {
    requestTripId: "trip-a",
    activeTripId: "trip-a",
    requestMembershipId: "member-a",
    currentMembershipId: "member-a",
    requestEpoch: 7,
    currentEpoch: 7,
    requestSequence: 3,
    currentSequence: 3,
  };
  assert.equal(isCurrentFinalPlanRequest(current), true);
  assert.equal(isCurrentFinalPlanRequest({ ...current, activeTripId: "trip-b" }), false);
  assert.equal(isCurrentFinalPlanRequest({ ...current, currentMembershipId: "member-b" }), false);
  assert.equal(isCurrentFinalPlanRequest({ ...current, currentEpoch: 8 }), false);
  assert.equal(isCurrentFinalPlanRequest({ ...current, currentSequence: 4 }), false);
});

test("rapid Presence Start / End / Start commits requests in interaction order", async () => {
  const queue = { current: Promise.resolve() };
  const events = [];
  let releaseFirst;
  const firstResponse = new Promise(resolve => { releaseFirst = resolve; });
  const first = enqueuePresenceRequest(queue, async () => {
    events.push("start-one:sent");
    await firstResponse;
    events.push("start-one:committed");
  });
  const end = enqueuePresenceRequest(queue, async () => { events.push("end:committed"); });
  const second = enqueuePresenceRequest(queue, async () => { events.push("start-two:committed"); });

  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(events, ["start-one:sent"]);
  releaseFirst();
  await Promise.all([first, end, second]);
  assert.deepEqual(events, ["start-one:sent", "start-one:committed", "end:committed", "start-two:committed"]);
});
