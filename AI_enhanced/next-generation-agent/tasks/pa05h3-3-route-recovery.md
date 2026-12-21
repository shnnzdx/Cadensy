# PA-05H.3.3 — Recover walking evidence after a saved edit

**Proposed offline implementation** · [D-H34](../decisions/05f-preference-intelligence-and-reliability.md) · [Paris observations](../EVALUATION_EVIDENCE.md#paris-before-and-after-collaboration) · [Product contract](pa05h2-planner-product-integration.md)

A traveler moves a visit, saves it and continues collaborating. If trusted endpoints and permission still exist, the affected walking estimates should return automatically. The saved edit must survive routing failure. A member should never have to regenerate the itinerary to recover a walk.

## First vertical slice

1. Use real PostgreSQL, the existing card command and a mocked routing transport. Start with four stops A–B–C–D on one day, another day untouched, trusted walking routes and an otherwise approvable plan. Capture stable IDs, revisions, route states, validation and outbound counts before editing. Save a time change to B and prove the present failure before fixing it.
2. Trace [card operations](../../../backend/app/domain/plans/card_operations.py), [model invalidation](../../../backend/app/db/models.py) and [published evidence](../../../backend/app/domain/plans/published_evidence.py). Compare the authoritative ordered pairs before and after the edit using effective times. A retained stale JSON value and a cleared value may both need attention. Determine eligibility from trusted current facts. Never restore deleted identity from old evidence.
3. After a successful commit, coalesce affected pairs for the latest saved state using the smallest existing execution mechanism. Keep network I/O outside transactions. No calls from rendering, GET validation, pointer moves, rollback or replay. Start with known walking intent and verified endpoints only. Skip ambiguous mode, unresolved identity, missing permission and unsafe timing. Bound attempts and record safe reason codes.
4. Recheck authorization before each dispatch. Send only permitted routing data. Reuse the provider adapter and validate direction, IDs, coordinates, mode, date, departure applicability, duration, distance and buffer. Never infer walking from missing mode or treat missing distance as zero. Reject a malformed or mismatched response.
5. Under the existing write fence, re-read the plan, itinerary revision, access, consent, ordered endpoints and applicable timing. Drop stale work. Reuse route_record and current_route semantics. Persist only applicable evidence atomically and notify readers through existing invalidation. Preserve user content, operation history and revision-bound approvals. Document the effect of evidence-only writes on revisions and stale clients. No recursive refresh or new approval.
6. Verify the updated Workspace projection, daily walking computation and final validation on reload. A valid route can reveal an impossible connection or a walking violation. Preserve that conflict without moving a card. Keep prices, hours and protected commitments independent.

## Acceptance matrix

| Controlled action | Observable outcome |
| --- | --- |
| Move B within its day and keep feasible transfers | A→B and B→C recover with at most two distinct successful mock lookups and no unrelated requests. C→D and the other day retain their evidence. Replaying the operation adds zero calls. |
| Move only a TimeCard, then independently move an ActivityCard | Derive neighbors from each committed projection. No cross-day leg, detached endpoint, reversed reuse or unsolicited time change. |
| Two members edit while the first response is delayed | The latest edit wins. Zero stale writes. Both readers converge on reload. Rejected edits and rolled-back operations start no requests. |
| Revoke permission before dispatch or during a request | Zero subsequent unauthorized calls and zero stale writes. No private text in requests, logs or member-facing reasons. |
| Missing identity, provider timeout, malformed response or one failing leg | Edit persists. Preserve unaffected legs and independent successful results. Leave the failed leg visibly unavailable. No retry loop. |
| Required walking evidence recovers | An otherwise valid control can proceed through fresh approval and export. Old approvals stay invalid. A known excess, required unknown hours or a hard budget violation still blocks. |
| Repeated passive reads and unrelated comments | Zero new lookups. Preserve PE-10 mitigation, permissions and the existing evidence contract. |

## Delivery and limits

Backend owns a working automatic path for the first slice, regression tests and a before/after request ledger. Frontend checks SSE, query invalidation, reload and independent card behavior with two members once the backend contract is demonstrated. Reuse existing visible states. Research is needed only for a measured unresolved question.

Keep the H.3.2 matrix, snapshot, revocation, walking and final approval checks green. Run applicable Harness checks. Report unavailable tests separately. If the existing execution path cannot safely trigger after commit, identify the specific missing guarantee and propose the smallest change. A helper called only by tests does not complete the task.

Stop at an offline Draft PR. No Planner regeneration, ranking or pacing changes, new service, new dependency, default activation, live calls, approval relaxation, merge or deployment.
