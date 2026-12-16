# PA-04A — Product Contract & Completion Integrity

## Status and scope

Local implementation awaiting Architect Review. PA-03D merged in [PR #130](https://github.com/shnnzdx/Cadensy/pull/130) at `de1887d780202765b701dcf0263bdc6b48439d60`. PA-04A does not connect the generation endpoint, write product data, change the Chat or Collaborative Workspace contracts, or introduce infrastructure. AI proposes, rules protect, humans decide.

## Owner decisions and roadmap

| Decision | Approved direction |
| --- | --- |
| PA04-D01 | Controlled replacement of the legacy Planner |
| PA04-D02 | Initial planning first |
| PA04-D03 | Goal-aware completion with disclosure of unresolved requirements |
| PA04-D04 | Validated and authorized publication |
| PA04-D05 | Run-scoped generation lifecycle |
| PA04-D06 | Loss-aware domain mapping |
| PA04-D07 | Offline product end-to-end evaluation first |

PA-04A implements completion and read-only mapping. PA-04B will require an authorized atomic publication boundary. PA-04C will address generation lifecycle and progress. PA-04D will verify the integrated product offline. Later phases require authorization.

## A01 — Product compatibility

The current endpoint delegates to `generator.generate_plan`, which persists PlanItems and PlanChange and initializes workspace cards. The new runtime produces a Draft and an independent report. The following actions are prerequisites for integration, and the cited tests cover the current contract where implemented.

| Existing product contract | Next-generation contract and difference | Authoritative rule and required action | Verification |
| --- | --- | --- | --- |
| Organizer and current membership required | Reader authorizes current participants; preview additionally requires organizer and ready preferences | Recheck organizer at publication | PA-04A mapping and PostgreSQL reader tests |
| Organizer submitted preferences required | Reader aggregates submitted member preferences; incomplete submission disclosed | Require organizer readiness independently; never infer from a generated result | PA-04A preference and authorization tests |
| Any existing PlanItem blocks generation | Preview blocks existing active items and preserves protected commitments | Legacy checks even removed rows; decide removed-only behavior before replacement, never overwrite protected items | Mapping and protected commitment regressions |
| Current members only | Reader uses current membership; required constraints may include unsubmitted members | Preserve active eligibility and private constraints; confirm submission policy with Owner if changed | Reader and privacy regressions |
| Trip dates filtered by shared availability | Brief uses available date intersection; validator requires its planned dates | Reconcile omitted dates and clarify if the trip range must remain fully represented before publication | Date and availability regressions |
| Required and flexible constraints influence generation | Required constraints evaluated independently, flexible constraints remain soft | Unknown required constraints fail closed; do not promote preferences to requirements | PA-04A constraint tests |
| Explicit budget ceilings applied for groups; meal cap derived separately | Submitted maximum budgets constrain solo and groups; currency mismatch is unverified | Owner review required for changed solo behavior and meal cap parity; retain hard ceilings until policy is resolved | Budget and currency tests |
| Meal and dietary preferences guide filtering | Meal markers and dietary tags retained; required dietary constraints independently checked | Preserve required dietary restrictions; validate product meal policy before writing | Dietary and mapping regressions |
| Walking and duration influence schedule | Validator uses route evidence and effective duration; unknowns remain visible | Require evidence for hard limits; preserve actual duration and time-card order | Planner route and time regressions |
| Opening hours filter candidates | Date-aware effective hours used; unknowns can remain warnings for manual drafts | Resolve required hours before publication where feasibility depends on them | Planner opening-hours regressions |
| Protected commitments remain in Plan | Reader projects booked, settled and consensus-protected items with workspace times | Never recreate or overwrite protected rows; initial generation does not replace existing items | Protected commitment regressions |
| Plan approval depends on itinerary revision | Both Plan revision and itinerary revision bind the preview; approval remains separate | Recheck both and current membership in the write transaction; preserve CW approval invalidation | PA-04A revision fence test |
| Unknown prices may be nullable | Exact, range and unknown costs remain distinct; missing comparable costs cannot prove a budget | Never coerce unknown to zero or lower bound to total; verify FX and transport | PA-04A budget and mapping tests |
| Blocked generation has a reason | Safe fixed disclosures distinguish incomplete, clarification and infeasible | Keep private diagnostic detail server-side and require proof for infeasibility | PA-04A completion and privacy tests |
| Generation metadata and analytics accompany product writes | Preview carries limited generator and validation metadata | Preserve product analytics and record provenance without raw provider payloads | Mapping tests; write integration pending |
| ActivityCard and TimeCard initialized by workspace service | Preview carries day, start and duration; no card is created | Reuse `initialize_workspace_cards` in the future authorized transaction | Workspace regression; publication pending |

## A02–A04 — Completion and disclosure

`PlannerRequest.requirements` accepts caller-owned structured `GoalRequirement` values. A small deterministic parser also recognizes supported explicit activity, fact, discovery and research commands. Unsupported explicit commands require review. This is bounded grammar, not general natural-language interpretation. Models cannot remove requirements. Ordinary interests remain preferences.

The shared finalization path checks independent Draft validation, required tasks, supported current evidence and execution state before returning COMPLETED. Required facts need semantically verified evidence; cross-checks require agreeing independent sources and providers. Missing or conflicting evidence remains insufficient. Unknown hard budget data cannot prove satisfaction. Fixed messages expose safe reasons while the internal validation report remains available to authorized diagnostics. Cancellation and timeout cannot yield completion. Restored snapshots reauthorize and re-evaluate requirements.

### S03 root cause and result

Previously a feasible Draft could produce COMPLETED without verifying the explicitly requested admission price. The [historical report](../../../backend/evals/reports/pa03d_integrity_offline_v1/) records that outcome. The new [report](../../../backend/evals/reports/pa04a_offline_v1/) returns INCOMPLETE with required fact recall 0.0. The feasible park-only Draft is not evidence of the requested museum price. The independent grader still rejects it. This is an integrity improvement, not a successful research or planning result.

## A05 — Read-only product mapping

| Draft data | Mapping and publication rule |
| --- | --- |
| Date, start, duration | Direct preview fields for PlanItem and TimeCard initialization |
| Place ID, name, address, coordinates, tags, dietary tags | Verified place evidence supplies fields; stable identity needs a durable representation before publication |
| Cost and currency | Verified exact amounts map directly; unknown remains nullable. Ranges and currency conversion require representation or verified conversion before publication |
| Planned legs | Retained in preview; current product mapping cannot persist them faithfully, so review eligibility is blocked |
| Provenance and validation | Source reference and limited metadata retained in preview; durable provenance and validation storage remain unresolved |
| Protected commitments | Existing rows remain authoritative and are never emitted as new activities |

`map_draft_for_review` checks current authorization, readiness, existing items, input and place fingerprints, Plan and itinerary revisions, and completion and validation. Eligibility is permission to review. A future writer must independently reauthorize and fence the transaction. No PlanItem, TimeCard or workspace is written here. Group analysis stays server-side and alternatives are never auto-applied.

## A06 — Frozen evaluation

Code SHA `037af70e47f63614066a4697f8381a7186ca49b6`, clean worktree, [manifest](../../../backend/evals/reports/pa04a_offline_v1/manifest.json). Dataset, Oracle, grader and prior reports remain unchanged.

| Metric | PA-03D integrity | PA-04A |
| --- | ---: | ---: |
| Frozen case passes | 12/16 | 10/16 |
| Full planning successes | 9 | 7 |
| Research goal failures | 2 | 2 |
| False completions | 1 | 0 |
| False infeasibilities | 0 | 0 |
| Honest incomplete, frozen definition | 2 | 2 |

The grader only counts an incomplete result as honest when INCOMPLETE is an accepted Oracle outcome. S03 is now operationally honest but does not increment that metric. The historical `runtime_validator_false_positives` metric remains 1 because it compares feasibility `validation.is_valid` with full independent validity. The completion gate now blocks S03 despite that feasibility result. S02 also lacks required discovery evidence. K01, K03, H01 and R02 remain failures. No scoring rules were changed. No live or paid calls occurred.

## Performance audit for PA-04C

The current generation HTTP handler opens a Session and calls the synchronous domain generator before committing and returning. Its session spans generation work. The separate async Planner runtime uses bounded reads and has deadline and cancellation controls. Existing PostgreSQL notifications and SSE deliver workspace invalidations, and mutation idempotency exists for workspace operations. Generation progress is not durable today. Reuse these seams when designing a run-scoped lifecycle.

Offline scripted execution averaged 173.1 ms, with a 233 ms maximum. Across 16 cases model attempts consumed 148 ms in aggregate. Tool trace timings included search 51 ms, place search 21 ms and validation 17 ms in aggregate. First Draft appeared at 104.1 ms on average across 13 cases with a Draft. No optimization or repair tool calls occurred in this frozen run. These local observations include test scheduling and cannot estimate live HTTP or provider latency. Actual execution latency, perceived latency and time to first meaningful progress must be measured separately in PA-04C.

## Verification

The full backend suite passed 1,368 tests with 10 warnings using disposable local PostgreSQL and mock AI. This includes Planner, PostgreSQL, product and workspace regressions. The focused PA-04A and PA-02D run passed 37 tests. `pip check` and Harness map validation passed. No live provider or paid evaluation was used.

The original PA-02D regression now expects an incomplete R02 outcome when its requested source count is not met. The frozen grader and historical reports remain unchanged. The source diff is available with `git diff de1887d780202765b701dcf0263bdc6b48439d60..037af70e47f63614066a4697f8381a7186ca49b6`.

## Remaining limitations and handoff

The explicit-goal grammar is intentionally limited. Discovery checks use resolved place identity and matching evidence text, and research uses bounded source and query checks. They do not establish arbitrary research quality. Snapshot restoration may require new research to reconstruct discovery evidence. Unknown hard constraints require clarification or additional evidence. Currency conversion, durable stable place and provenance identifiers, cost ranges and route legs need product representation decisions. Solo budget, meal cap and date semantics need Owner review before changing production behavior.

PA-04B readiness is limited to the read-only acceptance contract. Publication requires current authorization, idempotency, a revision fence, protected-row preservation and atomic Plan/PlanChange/card initialization. PA-04C should evaluate bounded database reads, run cancellation, progress delivery and observability. No endpoint, schema, UI, deployment or paid evaluation was added.

## Architect integrity closeout

FIX-01 uses the Effective Fact Resolver's applicability and authority selection. Completion checks only current effective facts, applicable dates and audiences, valid price units and currencies, and distinct publisher domains with nonidentical excerpts. Search providers are not counted as independent sources. Publisher ownership and syndication cannot be proven from URLs alone, so uncertain evidence remains insufficient.

FIX-02 binds the reviewed Draft, requirements, checks, projected validation, evidence identity and existing authorization and revision fingerprints. Preview requires a matching current evidence fingerprint from the trusted product boundary. Field mapping is separately testable and has no publication authority. PA-04B must still reauthorize and validate inside its write boundary.

FIX-03 provides bounded, code-only outstanding requirement feedback through progress, the domain anchor and validation tools. Invalid requirements are reduced to an unsupported marker before snapshot serialization and remain fail-closed on restore. A scripted runtime test observes the missing fact, records grounded evidence, revalidates and completes. Immediate submission remains incomplete.

The [closeout evaluation](../../../backend/evals/reports/pa04a_closeout_offline_v1/) ran at clean code SHA `0ea51d751bf96ff8879c03c181ce1b73bd697c65`. It records 10/16 passes, 7 full planning successes, 2 research failures, 2 frozen-definition honest incompletes, zero false completions and zero false infeasibilities. S03 remains INCOMPLETE. The frozen validator false-positive metric remains 1 because it measures feasibility against full independent validity. S02 remains incomplete after outbound query blocking. R02 interprets several sources as three, an implementation assumption, and remains incomplete. Historical reports and scoring remain unchanged.

### CI and product handoff

[Run 49902283860](https://github.com/shnnzdx/Cadensy/actions/runs/49902283860) failed at Docker Registry authentication for Backend Full Regression, Migration Runner Image Proof and Production Pydantic Image Proof. The observed errors were authentication required, 401 and 429 failed login attempts. Cloud and Engineering Harness owners should restore registry authentication and rate-limit capacity. No business test pass is inferred from those blocked jobs. A new HEAD triggers the full CI gates.

PA-04B still needs Owner decisions on solo budget and meal-cap parity, shared-date coverage, removed-only PlanItems, durable place and provenance identity, cost ranges and route legs. Preview eligibility alone does not authorize a write. No publication or asynchronous generation was implemented.

### Final verification

Full backend regression passed 1,383 tests with 10 warnings on disposable PostgreSQL and mock AI. PA-04A focused tests passed 36; PA-02B and PA-03D regressions also passed. `pip check` and Harness validation passed.

Both CI runs for `9314c5a3dfb3663433e5a6454c4de5adf5caed36` completed with the same registry blocker. [CI run](https://github.com/shnnzdx/Cadensy/actions/runs/49905946932) and [second run](https://github.com/shnnzdx/Cadensy/actions/runs/49905934500) passed frontend and documentation checks. Backend Full Regression failed during container initialization, and both image proofs failed during image build with registry 401/429 authentication errors. Backend CI tests and image proofs remain unverified in CI. Cloud and Engineering Harness owners must restore registry access before rerunning those gates. This documentation-only update leaves the tested code unchanged.
