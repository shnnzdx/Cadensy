# PA-04B — Product Integration

## Status

Local implementation for Architect Review, based on PR #131 at `c5d079bd7f344213e82d61b6b07bb2ffac39185f`. Owner directed work to proceed on that branch while #131 remains unmerged. No merge, push, deployment or paid evaluation was performed. The remote registry authentication blocker on #131 remains unresolved. No remote CI has run for this local commit.

## Approved decisions

| Decision | Implementation |
|---|---|
| D01 Unified budget | Maximum and required ceilings are hard. Ideal budget remains soft. Meals and applicable ground transport count. Unknown costs and currencies cannot establish a hard ceiling. No solo exemption or independent meal ceiling. |
| D02 Preserve dates | Keep the confirmed date range. Partial required availability blocks shared planning. Unsubmitted preferences remain unknown. |
| D03 Loss-aware costs | Store kind, bounds, currency, scope, normalized and source units, reliability and evidence references. Populate the legacy scalar only for reliable exact prices. |
| D04 Derived routes | Bind incoming routes to activity identities, date, time, duration and place. Recheck the binding and travel time for current finalization. |
| D05 Place identity | Preserve provider namespace and place ID separately from activity ID. Clear evidence after manual place or price changes. |
| D06 Publication | Read authorized facts, execute outside product locks, then recheck and publish within one transaction. |
| D07 Runtime selection | Server setting `CADENSY_PLANNER_RUNTIME=next` enables the new runtime. Default is `legacy`. Configuration and execution failures never fall back. |

## Source audit and boundaries

The canonical generation endpoint remains `POST /api/trips/{trip_id}/plans/generate`. The existing membership policy, Planner capabilities, independent validator, current Plan selection, workspace initialization, change log, activation events and mutation ledger remain authoritative. The Planner receives read-only capabilities. It cannot write product tables.

The initial read locks the trip, memberships, preferences, constraints and existing plans briefly. Preference writes acquire the trip key-share lock. Publication uses the same parent-first order and rereads the facts and revisions. Existing item history, independent time cards, approvals and workspace state block initial publication. A blocked legacy plan without workspace history can be retried.

The runtime runs after the read transaction closes. Its server-only handoff deep-copies the candidate and evidence. The product verifies the binding, current authorization and input fingerprints, then reruns deterministic validation and caller requirement checks. Publication creates items, route and cost evidence, changes, cards, analytics and the idempotency result in one transaction. A failure rolls back the entire transaction. The same key replays the recorded response; distinct keys cannot publish a second workspace. Duplicate execution remains possible.

## Data and compatibility

Migration `e04b20261217` adds nullable JSON columns to Plan and PlanItem. It makes no historical backfill. The migration is forward-only. Existing plans retain their original projection behavior. Published plans recompute reliable costs from bound evidence during final validation. Edits clear stale totals and invalidate affected evidence. Cost bindings include date and time, and changes in participant count invalidate the published assumptions. The existing printable export checks final validation and approval and does not invent prices.

A cost range can support a ceiling through a reliable upper bound without becoming an exact scalar. Routes are applicable only while their activity bindings and time context match. Missing route evidence blocks publication for consecutive activities. Final approval remains a separate action.

## API and runtime

The next runtime requires an `Idempotency-Key`. The Trip client retains its key after an uncertain response for retry. Only server configuration selects the runtime, model, budget and providers. The existing DeepSeek and optional Geoapify adapters are reused. The real composition refuses mock mode or incomplete model configuration. Incomplete outcomes produce a safe blocked response without publication.

The run boundary accepts cancellation and propagates it to the Planner lifecycle. Timing records contain durations and fixed categories only. Provider and optimization durations are summed call times and may overlap. Publication timing includes transaction acquisition and commit. Acceptance timing is recorded separately.

## Evidence

The [frozen offline report](../../../backend/evals/reports/pa04b_architect_offline_v1/) binds to clean code SHA `c762b91e98732f041e3575d8ef6068e5a9155a6d`. It records 10/16 passes, 7 full planning successes, zero false completions, zero false infeasibilities and zero paid requests. The frozen validator false-positive metric remains 1. S02, S03, K01, K03, H01 and R02 remain failures. Historical reports, dataset and graders are unchanged.

The PostgreSQL integration tests exercise a real scripted Planner, authenticated API creation and preference submission, publication and workspace reads, replay, competing keys, stale inputs, cancellation, rollback, private constraints and evidence invalidation. Scripted execution times do not predict live model latency.

## Verification and observations

- The full backend regression passed 1,401 tests in 287.59 seconds with 10 warnings. The final focused PostgreSQL integration run passed 19 tests.

- The [release offline manifest](../../../backend/evals/reports/pa04b_architect_offline_v1/manifest.json) records a clean worktree at `c762b91e98732f041e3575d8ef6068e5a9155a6d`. Earlier local reports are retained.
- The PostgreSQL integration suite passed 19 tests. It covers same-key replay, competing keys, membership join and exit, role and budget changes, changed dates and revisions, removed history, independent time cards, cancellation, rollback and private output.
- An empty disposable PostgreSQL instance upgraded through Alembic to `e04b20261217`. Historical migration checks remain separate.
- The Trip Node tests passed 39 checks. The frontend direct-edit, workspace and final-approval checks passed 44. `pip check` and Harness map validation passed.
- A local scripted API request measured 296.1 ms end to end. Read took 43.7 ms, execution 197.8 ms, publication 47.1 ms and acceptance 0.5 ms. The model reported 5 ms and no external provider was called. The read and publication timings include transaction acquisition and commit, so they bound lock holding time rather than measuring it directly. The sample is not a production latency estimate.
- No remote CI ran for this local implementation. PR #131's earlier registry authentication failure remains a separate infrastructure issue.

## Remaining limits and handoff

No live provider quality or production latency was measured. A run can execute twice before one publication wins. Cancellation is cooperative and is checked again before commit. Browser reload recovery, durable generation jobs and progress UI remain for PA-04C. Full browser and collaborative approval journeys remain for PA-04D. Production activation, merge and deployment require separate authorization.
