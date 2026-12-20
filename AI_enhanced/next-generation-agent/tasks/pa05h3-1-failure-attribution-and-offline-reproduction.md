# PA-05H.3.1 — Failure attribution and offline reproduction

## Decision and scope

Offline engineering only, for Architect review. Preserve the Hybrid Planner,
initial Workspace admission, independent final validation, PE-10, revision
fences and existing Legacy default. No production activation, new public
diagnostic endpoint, hard-constraint relaxation, route recovery or live run.

Base Main: `f48f5e48c636470e30a846d5aa257d44bfd5874a`. Historical product
execution: `87f5d6916b6360d192fe860e0db03c0336e9e072`; evidence-only
[#186](https://github.com/shnnzdx/Cadensy/pull/186) at
`b036adb5decaddec2d670afff28f25bb7fef9dd5` is not the implementation base.
The relevant Planner, publication, worker and constraint source has no diff
between the historical execution SHA and the selected Main. References:
[Stage B report](https://github.com/shnnzdx/Cadensy/blob/b036adb5decaddec2d670afff28f25bb7fef9dd5/AI_enhanced/next-generation-agent/tasks/pa05h2-live-stage-b-product-validation.md),
[retained journey/evidence tree](https://github.com/shnnzdx/Cadensy/tree/b036adb5decaddec2d670afff28f25bb7fef9dd5/backend/evals/reports/pa05h2_stage_b/aef0ca4ed4f9),
[frozen manifest](https://github.com/shnnzdx/Cadensy/blob/b036adb5decaddec2d670afff28f25bb7fef9dd5/backend/evals/reports/pa05h2_stage_b/manifest.frozen.json),
[G.3.6 review](../../../backend/evals/reports/pa05g3_6_duration_live_v1/review.md),
[H.1 admission](pa05h1-backend-workspace-admission.md),
[H.2 contract](pa05h2-planner-product-integration.md).
The accepted design remains [editable drafts](../decisions/05a-editable-drafts.md),
[stage-local evaluation](../decisions/05b-evaluation.md),
[discovery](../decisions/05c-discovery.md),
[compact selection](../decisions/05d-compact-semantic-contract.md) and
[duration provenance](../decisions/05e-duration-provenance.md).

## Retained facts versus reconstructed controls

| Historical city | Terminal | Seconds | Model / geocode / Places / route attempts |
| --- | --- | ---: | --- |
| Chicago | Blocked | 36.10 | 2 / 1 / 4 / 2 |
| Lisbon | Blocked | 22.45 | 4 / 1 / 4 / 0 |
| Paris | Provisional | 37.16 | 2 / 1 / 4 / 3 |

Neither blocked journey retained the candidate, exact duration readiness,
or independent internal validation. Their generic reason cannot establish
the historical cause. The two Chicago route attempts do not prove route
coverage, successful responses, route applicability or admission. Paris
retained five activities, three verified incoming legs, two verified opening
states and zero verified prices. Post-edit evidence invalidation and a blocked
final approval were observed; export and successful approval were not proven.

G.3.6 installed three provisional drafts in its own eval fixtures with
11 verified incoming legs. Do not equate its explicit required Chicago
anchors and model/tool request with product custom interest strings;
G.3.6 also had a three-main-call limit and disabled web search/fetch, whereas
the product had twelve main calls and the supported research path. There
is no controlled causal comparison of live model quality, evidence
availability or latency between these runners.

## Confirmed defects and corrections

1. **P1-A — persistence.** Previously `generate_next` assigned metrics after
   the runtime returned; `complete` stored them, but `execute_claim`'s
   terminal paths called `terminate` without them. A real PostgreSQL
   worker with a scripted no-draft model failed the new regression at
   `assert 'execution_ms' in row.metrics` (the row contained only
   `{'queue_wait_ms': 5}`). After correction it is blocked with
   measurements and attribution. Terminal metrics merge in the same row-locked
   transaction as the verdict. Existing heartbeat renewals also checkpoint
   available aggregates, so recovery retains the last valid checkpoint.
   A worker whose owner/fence no longer matches, or whose run has already
   terminated, cannot overwrite it. A crash before a first checkpoint cannot
   recover its unseen information; queued expiry is not a completed execution.
2. **P1-B — measurement.** Original `RunTimings.timed_provider` returned
   synchronous methods unchanged; discovery and controlled draft progression
   invoke them through `asyncio.to_thread`. Isolated original wrapper +
   actual Geoapify adapter over mock HTTP produced two sync operations,
   three dispatch attempts, zero provider calls and zero provider time.
   Historical Paris likewise had eight non-model HTTP attempts and zero
   provider/optimization/validation timing. The former tool-event timer
   missed direct deterministic calls. The collector now wraps actual sync
   and async adapter methods; independent HTTP diagnostics observe sends;
   canonical optimizer, independent validator and repair execution record
   computation even outside model tools. In the mocked Lisbon multi-stop
   control, the measurement test saw six logical provider operations,
   seven HTTP attempts (one geocode, four Places, two route), three adapter
   cache hits, nonzero direct timings. The deterministic overlap test measures
   6,000 ms summed versus 4,000 ms union. Model ledger snapshots retain
   actually reserved attempts and completed reported usage, including partial
   execution; token completeness now requires every attempt to succeed and
   report usage.
3. **P1-C — constraint contract.** Verified below/equal limit is still
   insufficient for whole-day walking in Planner, while Final Validation
   measures planned inter-activity route distance. No semantic correction
   made; see Chicago matrix and Owner decision below.
4. **P1-D — attribution.** Failure after discovery, missing intent, duration
   or placement gaps, rejected optimization, invalid tool recovery,
   ineligible handoff, stale candidate, independent revalidation or
   Workspace rejection all formerly converged on generic product reasons.
   Trusted snapshots now retain phase evidence and fixed failure categories,
   termination detail and eligibility verdict separately from the existing
   public reason. They are observations, not reconstructed historical causes.

## Execution and privacy boundary

`Preferences V2 → DB → TripPlanningBrief → discovery/shortlist →
semantic proposal → duration/placement readiness → deterministic draft and
routing/optimization → independent validator/repair → server-local handoff →
locked Workspace revalidation/admission → atomic persistence → current Final
Validation`.

Run-local counters follow async tasks, actual adapter calls and direct
computation. The worker writes them through its already-authoritative
`PlanningGenerationRun.metrics` JSON column. No schema or service added.
The same guarded heartbeat and completion transaction enforce ownership,
lease, deadline, cancellation and fence. A checkpoint is not a terminal
result; the last checkpoint survives forced recovery. A worker terminal
snapshot is not proof an unfinished operation completed.

Only fixed server-owned categories, aggregate counts, booleans and elapsed
times are persisted. Readiness uses a fixed key projection of existing events;
no raw event documents are stored. The report omits constraint kinds/values,
member associations, group-specific identity and finding details; eligibility
codes are allowlisted/coarsened. No exception text, prompts, model responses,
place IDs, tool arguments, fingerprints, protected commitments, route URLs,
or actor-specific inference data are added. Public run descriptors and
PE-10 disclosures are unchanged; metrics are neither API fields nor UI copy.
A support investigation must not expose these trusted internal records to
participants or use them to bypass current authorization.

## Metric definitions

| Metric | Meaning / limit |
| --- | --- |
| `queue_wait_ms`, `first_progress_ms` | Existing persisted lifecycle timing. No change in meaning. |
| `execution_ms` | From initial confirmed input read to runtime result; partial elapsed if runtime/preparation failed; null if initial read never completed. Excludes publication as before. |
| `run_elapsed_ms`, `publication_precommit_ms` | Worker-side elapsed from entry to checkpoint/terminal snapshot; successful publication duration up to atomic precommit, not commit or HTTP response latency. |
| `measurement_state` | `checkpoint` vs worker `finished` snapshot. In-flight counts qualify unfinished work; unobserved work is not recoverable. |
| `main_attempts`, `summary_attempts`, `failed_model_attempts`, `model_attempts_inflight`, `model_ms` | Existing model usage ledger, attempts distinct from successes; completed-attempt summed latency, not a provider invoice. Null before ledger initialization. |
| `input_tokens_reported`, `output_tokens_reported`, `token_usage_complete` | Reported usage only; partial totals are not total billing/estimated tokens. Null is unavailable. Completeness requires all attempts successful with usage. |
| `provider_calls`, `provider_calls_inflight`, `provider_failures` | Logical adapter invocations, including active calls; failures are raised/cancelled calls, not every degraded returned result. |
| `provider_http_attempts`, `provider_http_by_stage`, `provider_http_failures`, `provider_http_inflight` | Dispatches through instrumented adapter HTTP send; fixed geocode/Places/details/route/search/fetch/other totals. Failures include transport exceptions, cancellation and non-2xx; no claim of provider receipt, billing, malformed 2xx semantic failure or arbitrary other clients. |
| `cache_hits`, `provider_cache_hits` | Distinct canonical router cache and adapter city-boundary cache counts; do not infer HTTP attempts by subtraction. |
| `provider_call_ms`, `provider_wall_ms` | Sum of intervals (including elapsed portion of open calls) versus union of overlapping intervals, respectively. |
| `optimization_calls`, `validation_calls`, `repair_calls` and corresponding `*_call_ms`, `*_calls_inflight` | Actual deterministic computations / elapsed intervals. Repair counts instrument repair tool execution and controlled candidate rebuild, not full time from a repair request to completion. Optimization and validation may be nested. |
| `optimization_repair_call_ms` | Union of overlapping optimization and repair intervals, not addition of the two. |
| `stage_attribution` | Final grounding, shortlist and route/draft count, latest readiness counters, termination reason, safe progression reasons, candidate count, independent validation counts and admission/publication markers. Last observed stage does not prove earlier stages succeeded. |

Zero means an instrumented operation count observed zero at the snapshot.
For absent instrumentation or unavailable ledgers use absent/null, not an
invented number. Historical rows keep their original shape. No billing
measurements are fabricated.

## Chicago — product-shaped synthetic characterization

New tests submit Preferences and private synthetic required walking
through the real constraints API, persist in PostgreSQL, assert detached
`HardConstraintSpec(kind=walk_limit)`, compare isolated intact handoffs
and run the real Next worker with external boundaries scripted. Single-day
fixtures isolate walking semantics; all private values are invented.

| Control | Planner constraint | Workspace |
| --- | --- | --- |
| A: no walking limit, known admissible budget | Budget satisfied | Published |
| B: verified route below limit | Insufficient data | Blocked |
| C: verified route exactly at limit | Insufficient data | Blocked |
| D: route distance exceeds limit | Violated | Blocked |
| E: valid directional route duration, unknown walking distance | Insufficient data | Blocked |
| F: unknown prices, required maximum budget | Budget insufficient data | Provisional, final validation blocked |
| G: known maximum budget violation | Violated | Blocked |
| H: absent custom interest vs explicit structured required place | Soft custom preference does not create a goal check; structured required activity unresolved | Custom may admit; explicit required activity blocks |

The Planner validator treats inter-activity distance as a **lower bound**;
unverified in-venue movement prevents satisfaction of an actual whole-day
limit. The optimizer does not separately solve an in-venue walking model.
Controlled progression may early-exit on unresolved external evidence;
Workspace eligibility only defers missing cost/hours and rejects unresolved
walking. Following an actual publication without a walking constraint,
the current validation test adds a required limit through the API and
varies synthetic current route evidence: below/equal emits no walking-specific
blocker, above emits walk_limit, unknown emits walking_distance_unknown.
Other independent stale-facts blockers may still apply. Thus neither the
absence of a walking issue nor a provisional Workspace equals final approval.

**Owner decision pending:** (A) define maximum as verified planned walking
between scheduled activities, aligning both validators and optimizer with the
same route boundary and preserving fail-closed unknowns; or (B) mean actual
whole-day walking including interiors, which requires explicit evidence or
uncertainty/UX contract and cannot be proven by routes alone. Recommend A for
an itinerary planner, with separate advisory actual-distance language.
Do not weaken or change the existing constraint before approval.

Chicago Stage B's required private walk preference and ordinary custom
interest strings are known from the frozen driver/manifest. They are credible
contributors, but not proof of the original failure; budget, candidate and
route/duration issues remain possible.

## Lisbon — product-shaped offline failure matrix

Same public compound custom preference shape, relaxed pace, one participant,
two days, real API, PG, brief, Next runtime, worker, admission and current
validation. Synthetic venue facts, model/tool responses and mock provider HTTP
are not original live evidence. Successful variants actually persisted cards
and passed current validation, with approval still false.

| Synthetic control | Draft | Handoff / terminal diagnosis |
| --- | --- | --- |
| No proposal | No | no_semantic_proposal |
| Submit outcome before draft | No | no_semantic_proposal, submission attempted |
| Skeleton with unsupported duration | No | duration_unresolved |
| Category fallback durations | Yes | Published |
| One activity per day, estimates | Yes | Published, zero routes required |
| Multiple activities per day | Yes | Published, verified route attempts |
| Empty provider candidates | No | shortlist_empty, zero eligible |
| Eligible but filtered candidates | No | shortlist_empty, eligible candidates present |
| G.3.1 mock Lisbon fixture with Stage B custom input | No | shortlist_empty, eligible candidates present |
| Too few candidates for both days | Yes | Workspace EMPTY_DAY |
| Missing route evidence | Yes | Workspace ROUTE_EVIDENCE_REQUIRED |
| Closed-only candidates | No | optimization_rejected |
| Invalid model tool, recovery exhausted | No | tool_recovery_exhausted |
| Invalid tools after installing draft | Yes | tool_recovery_exhausted, no handoff |
| Clarification submitted after draft | Yes | handoff_not_eligible |
| Main call cap without draft | No | no_semantic_proposal + main_model_call_limit |
| Main call cap after valid draft | Yes | Provisional publication, model_call_limit review |
| General Culture input, generic museum candidates | Yes | Ordinary-user successful control |

The existing progress mapping reports Finalizing on requesting
`submit_planner_outcome`, not on accepting its result, obtaining a draft,
or starting publication. The premature submission test exercises real
worker, no draft, zero routes and a generic block while that phase is
requested; no UI contract changed.

Additional potential product defect: custom compound phrases in the retained
public profile can receive zero specific-match relevance. Independent
controlled provider fixtures with eligible nearby venues and the earlier
G.3.1 Lisbon mock inventory both yielded an empty shortlist because of
the below-relevance-threshold filter. A general Culture selection was a
successful counterfactual. We have no original provider candidate list
or semantic proposal, so do not label this the Stage B root cause.
Neither increased model budget nor provider quotas alone remedies zero
shortlist exposure or a deterministic constraint conflict.

## Paris — provisional publication control

The original snapshot was the reference for evidence categories; the test
uses five fictional visits over two days, not the original venues or facts.
The synthetic ideal budget does not become a hard maximum. Five visits
published provisional with original Planner outcome INCOMPLETE; three
verified incoming legs, two verified opening states, all prices unverified,
no fabricated total. Required hours block current validation. An actual
card edit invalidates bound incoming route evidence while preserving card
identities; export remains blocked. No automatic regeneration or replacement.
Route recovery is PA-05H.3.3, not implemented here.

## Verification and reproducibility

Local development: locked backend and evaluation dependencies, Python 3.12
environment; disposable PostgreSQL 16.2 only. CI uses canonical Python 3.13
and PostgreSQL 16. The fixture DB name must be test-only. Model keys and
Geoapify keys blank, MOCK_AI=1; scripted external boundaries and mocked
HTTP transports. No live authorization was used. For example:

```bash
cd backend
export TEST_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:5432/test_pa05h31
export MOCK_AI=1 DEEPSEEK_API_KEY='' GEOAPIFY_API_KEY=''
python -m pytest -q tests/test_pa05h31_execution_attribution.py \
  tests/test_pa05h31_execution_measurements.py \
  tests/test_pa05h31_walking_characterization.py \
  tests/test_pa05h31_lisbon_reproduction.py
python -m pytest -q tests/test_pa04c_generation_lifecycle.py \
  tests/test_pa05h1_workspace_admission.py tests/test_pa05h2_evidence_hardening.py \
  tests/test_pa05h2_passive_validation.py tests/test_pa05h2_product_contract.py \
  tests/test_planner_pa04b_integration.py tests/test_pe10_inference_protection.py
cd ..
node harness/cli.mjs validate
node --test harness/harness-lib.test.mjs
node harness/cli.mjs verify planner.research-boundary --run
node harness/cli.mjs verify planner.intelligence-integrity --run
node harness/cli.mjs verify planner.evaluation-integrity --run
node harness/cli.mjs verify privacy.inference-protection --run
```

Independent controlled suites: final focused run **49 passed in 29.32 s**
(12 worker attribution/fencing tests, 9 measurement tests, 10 Chicago/Paris
tests and 18 Lisbon matrix tests). The integrated broader regression run
**529 passed in 95.21 s** before the last additional worker cases and
minor attribution refinements; the final focused run covers those changes.
An earlier broad run had 317 passes and one environment-only constructor
failure due the runner's SOCKS proxy without socksio; rerunning with local
test transport/proxy configuration passed. Harness map validation (13
features), harness unit tests, research boundary (28 tests), intelligence
integrity (65), evaluation integrity (33) and PE-10 (5 PostgreSQL tests
plus frontend copy check) passed. Dependency check passed.
The measurement implementer executed 224 focused/regression tests (overlap
with integrated regression; do not sum). Independent QA reran measurement
tests and inspected privacy/fencing, addressing incomplete token usage,
stage reason allowlist and execution-time definition. Full PR CI remains
separate from local evidence; consult the PR checks at its actual head.

Zero real model requests, zero real travel provider requests, zero paid
requests. Historical evidence is unchanged. No merge or deployment.

## Remaining hypotheses and PA-05H.3.2 recommendation

- Resolve walking semantics with the Owner before changing hard-constraint
  behavior. Align Planner and Final Validation; add below/equal/above/missing
  regressions for the approved definition.
- Investigate a neutral, geographically relevant shortlist fallback when
  soft custom preferences have no verified specific matches. Keep relevance
  and coverage distinct; do not claim a custom request was fulfilled by
  fallback or override hard exclusions. Require a meaningful ordinary-user
  comparison, then review with Architect.
- Assess draft readiness/outcome submission and honest frontend progression
  based on actual stages, not additional unbounded retries. Review the Paris
  first-day idle gap and evidence coverage separately; neither has a proven
  cause here.
- Investigate price/hours and post-edit route recovery in the already planned
  scope. New live verification is a separate Owner decision; no automatic
  continuation into H.3.2 or H.3.3.

Handoff: Draft PR only; historical root causes remain UNKNOWN.
