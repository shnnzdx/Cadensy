# PA-04D Product Acceptance

## Frozen acceptance contract

Baseline `c46b9f31411aa509da4f984dd8ed6b1642399562` contains merged PR #134. [Main CI](https://github.com/shnnzdx/Cadensy/actions/runs/50086162489) passed six jobs. PA04D-D01–D07 and prior decisions remain in force.

Each positive journey creates its own Trip through the product. Browser interactions must exercise the actual UI; API and database reads independently check the resulting state. The same generated Plan must supply the Workspace, approvals, validation and export. No seeded Plan substitutes for generation.

| Scenario | Initial conditions and actors | Required outcomes and independent assertions |
| --- | --- | --- |
| A Solo | Organizer, Chicago, submitted preferences with required maximum budget, two or more places | HTTP 202 then succeeded; real Next runtime, persisted activity/time cards, reliable range and queried route with buffer; edit, approve current revision, fresh validation and export match persisted content. |
| B Group | New York, organizer and two separately joined participants with distinct preferences and private constraints | Real invite and joins, one membership per actor, each submits, all read same generated workspace; distinct card edits persist, stale same-card write rejected, current members approve one revision, fresh export succeeds. Private canaries absent from shared responses and exports. |
| C Incomplete | Tokyo, organizer submitted, one current member not submitted | Generation can succeed with a current organizer-only incomplete-preferences disclosure. Refresh retains it while authorized. Submission or removal withdraws it without a new generation or plan mutation. |
| D Honest failure | Separate controlled inputs for unverified/violated required budget, required goal incomplete, insufficient infeasibility proof, stale input, unknown optional evidence | Required failures never publish cards or mark success; safe product reasons distinguish unknown from violation. Retry is explicit and bounded. Optional unknown is disclosed without claiming verification. Runtime-only goals remain integration tests. |
| E Lifecycle | Two trips and a member, controllable execution barrier | Observe 202 and real semantic progress, reload and reenter same run, reconnect or poll, duplicate start shares run, cancel prevents publication, explicit retry works, A–B–A and revoked membership reject stale responses and disclosures. |
| F Conflict | Continue B's generated workspace in independent browser contexts | Edit independent cards and observe remote updates. Reject stale same-card writes; save an overlap, block fresh export even if approved, repair and reapprove the new revision, then export current ordered cards. No automatic loss of activities. |

L1 covers independent contracts. L2 uses real API, PostgreSQL, runner and Planner with scripted external dependencies. L3 additionally requires real Chromium and the product UI. L4 live model/provider evaluation is outside this phase.

## Safety and evidence

Use the existing owned disposable PostgreSQL runtime, loopback endpoints and synthetic accounts. Test-only composition must fail closed and never fall back to live or Legacy. Keep Chat fake runtime separate. Collect redacted step outcomes, run transitions, revision and persistence assertions. Never retain tokens, private canaries or raw model messages. Record PASS only at the evidence level actually exercised. Any blocked core journey leaves acceptance blocked.

## Status

Historical pre-execution checkpoint. The contract was frozen before repairs. Preserve all historical evaluation and performance reports.

## Local acceptance closeout

The [phase record](../../AI_enhanced/next-generation-agent/phases/PA-04D_PRODUCT_ACCEPTANCE.md) records the A–F results, repairs, evidence levels and remaining gates. The [browser manifest](pa04d-product-acceptance-evidence/acceptance.json) binds clean code `5e294f3b4c6c5e17e13336e5459d2bcf62af6704`. The backend regression ran at `cbdf57b7b3ce97950d0b130b505de79945f88e65` with 1,452 passes and zero skips. The intervening change removes preference inputs from test logging. Frontend and Trip passed 359 checks with one opt-in skip. Historical frozen evaluations remain unchanged.

## Architect approval and merge preparation

[PR #135](https://github.com/shnnzdx/Cadensy/pull/135) was approved at `d05ae7e94062a52785a3d998854191529973b987`. [Final CI](https://github.com/shnnzdx/Cadensy/actions/runs/50110417213) passed all six jobs. Owner merge is pending. Record the actual merge commit and Main CI after merge, then mark PA-04 COMPLETE — Controlled Product Engineering & Acceptance. PA-05 requires separate authorization.
