# PA-04C — Generation Lifecycle & Performance Engineering

## Status

Draft [PR #134](https://github.com/shnnzdx/Cadensy/pull/134) awaits Architect Final Review. Main base 967a3a4f5d6ee6a8048806405162521bbe14311a includes PA-04B merge 927e5e8c41e1525303e2e7e66283b4288ef28985 and the #133 documentation closeout. Deployment, paid evaluation and production activation remain unauthorized.

## Decisions and implementation

| Decision | Implementation |
| --- | --- |
| D01 | PostgreSQL runs and request aliases, bounded in-process dispatcher attached to FastAPI lifespan when Next is selected. Legacy remains the default. |
| D02 | Durable states queued, running, publishing, succeeded, blocked, cancelled, failed, interrupted and timed_out. Database clock, owner, fence and lease authorize execution. Expired work is interrupted without automatic replay. |
| D03 | Generate returns 202 for an active run and 200 for terminal replay. Authorized current/specific status, cancel and explicit retry endpoints use the existing Trip identity. |
| D04 | Safe semantic phases come from actual Planner tool requests. PostgreSQL commit-scoped notifications use the existing SSE generation scope. Clients fetch authoritative status and poll with bounded intervals. |
| D05 | One active run per Trip, request aliases bound to operation, global two valid leases, two local workers, queue capacity 32, 60s queue deadline, 125s execution deadline, 15s lease, up to three attempts. Existing Planner budgets remain in force. |
| D06 | Fixed numeric timings cover queue, first observed progress, execution, provider call sum and wall union, validation, optimization/repair and precommit publication. |
| D07 | Controlled measurements compare the reconstructed blocking HTTP boundary and async lifecycle. No additional Planner optimization was justified by the sample. |
| D08 | Legacy stays synchronous and shares the publication fence. Its removal requires separate authorization after PA-04D, PA-05 and a controlled Next rollout. |

## Database and publication

Migration c04c20261218 adds planning_generation_run and planning_generation_key, an active-Trip partial unique index, a claim index and a request-key unique constraint. No prompts, private constraints or provider payloads are stored. Terminal records and aliases are retained for 30 days, then removed in batches of at most 100 on the Next runner. Disabling Next stops the runner maintenance. Authorized status reads still expire overdue runs.

Admission locks Trip then Membership, checks eligibility and records a snapshot fingerprint and revisions. The claim transaction serializes global capacity with a PostgreSQL advisory lock and uses SKIP LOCKED. Heartbeats use short transactions. Publication locks the existing product facts before the run fence, independently validates the candidate and commits the plan, workspace, idempotency result and succeeded state together. Cancellation takes the Trip and run locks. A committed cancellation prevents publication, and a committed publication remains succeeded.

## Progress and recovery

Only fixed phase and reason codes are shared. Organizer disclosures follow PA-04B visibility rules. SSE carries Trip identity and invalidation scope only. Refresh and reconnect read current status, versions prevent older responses from regressing a terminal state, and the client refreshes the workspace on success. The current contract is version 1. Future entity-aware progress requires verified identity and authorization before any place content is shown.

## Initial verification (historical)

- Clean code SHA and benchmark SHA 3f0b99d718fa82623223547516a4b196abd523ed. Subsequent commits contain documentation and reports.
- Full backend regression 1,436 passed, 1 skipped (opt-in benchmark), 10 warnings in 346.77s. Focused PostgreSQL tests cover process claim competition, replay, expiry, cancellation, publication races, rollback, retry limits and real scripted Runtime-to-Product publication.
- Frontend and Trip 352 checks passed, with one opt-in browser test skipped in the default suite. The isolated Chromium test passed separately using the real status hook and SSE decoder with a local simulated API. It covered reload, invalidation, disconnected polling, trip switching and revoked access. Trip build, pip check and Harness validation passed. Migration tests verified the new head and commit-scoped notification.
- [Frozen offline report](../../../backend/evals/reports/pa04c_offline_v1/) records 10/16, 7 full successes, zero false completions and infeasibilities, one validator false positive and zero paid calls. S02, S03, K01, K03, H01 and R02 remain failures. S03 remains incomplete under the product gate and the historical validator disagreement remains recorded.
- [Controlled benchmark](../../../backend/evals/reports/pa04c_generation_benchmark_v1.json) uses five measured samples per mode after one warm-up, identical scripted model and frozen facts, and a 150ms synthetic execution delay. Blocking acknowledgement and end-to-end P50 were 377.69 ms. Async acknowledgement P50 was 39.40 ms and end-to-end P50 was 442.00 ms. First persisted meaningful progress P50 was 260 ms. The recorded P95 values are descriptive only. Blocking acknowledgement P95 was 415.49 ms, async acknowledgement P95 was 55.16 ms, and async end-to-end P95 was 553.83 ms.
- Two-Trip completion took 653.07 ms. A Workspace read during held execution took 26.41 ms. Duplicate requests shared one run. Process peak working set was 203145216 bytes.

## Verification commands

Run from backend with a disposable local PostgreSQL TEST_DATABASE_URL and the existing locked environment.

- python -m pytest tests -q --disable-warnings
- python -m pytest tests/test_pa04c_generation_lifecycle.py tests/test_activation_migration_postgres.py tests/test_v040_schema_migration.py -q
- CADENSY_RUN_LIFECYCLE_BENCHMARK=1 python -m pytest tests/manual/pa04c_generation_benchmark.py -q
- python -m evals.planner --mode offline --output <new-report-directory>
- python -m pip check
- From frontend, npm test. From trip, npm run build and CADENSY_RUN_GENERATION_BROWSER=1 node --test tests/generation-lifecycle.browser.test.mjs.
- From the repository root, node harness/cli.mjs validate.

The browser-only test was added after the clean code evaluation. It changes test fixtures only. The first full run exposed historical migration expectations and one solver timeout assertion. Migration expectations were updated for the additive schema. The solver assertion passed on rerun without changing its limits.

## Measurement limits

The baseline reconstructs the PA-04B HTTP boundary around the retained synchronous integration. Status fetch is a local proxy for browser recovery latency. The benchmark measures connection checkout and transaction durations, not exact PostgreSQL lock hold times. Summed provider time and provider wall union are separate. A full dependency critical path is not established. Frozen in-memory place queries do not represent external network latency. CPU and peak working set are process-level observations. The async path adds database work and did not improve end-to-end execution in this sample. No production latency or capacity claim is supported.

## Remaining limits and handoff

Cancellation is cooperative. An already issued provider request or CPU operation may continue until its own timeout or safe boundary. Lease expiry fences publication and limits valid ownership, with no guarantee that remote work has stopped. A crashed run requires explicit retry and cannot resume an Agent checkpoint. The isolated Chromium test uses a simulated API and SSE stream. Full product browser and collaborative approval acceptance remain PA-04D. No live model or provider quality was measured. Legacy-only generator, runtime selection, API adapters and legacy evaluation entry points require a future retirement review. Shared plan contracts, Chat runtime and workspace evidence must remain.

## Architect targeted closeout

The accepted D01–D08 architecture remains in place. The [closeout diff](https://github.com/shnnzdx/Cadensy/compare/c3eea65f4e8467495944877ff1688597398c09ea...1d4d82fb814bb07e3d62fca845b5d90127d4edf9) contains FIX-01–04.

- FIX-01 checks the owner, fence, lease, deadline, cancellation, current authorization and snapshot immediately before execution. Database transactions end before external calls. The runner recovers expired work even when local slots are occupied. Status reads recover expired work when Next is unavailable. Shutdown racing a claim interrupts the claim. A valid remote call may continue after cancellation.
- FIX-02 captures Trip and Membership identity, context epoch, request sequence and run identity. Delayed successes, errors and null responses cannot clear a newer context. Retry owns its request until completion, and terminal versions cannot regress. Current authorization errors still clear the run.
- FIX-03 preserves fixed product disclosure codes for blocked outcomes. Historical disclosures require the same current organizer and matching planning facts and visibility. Other viewers receive generic status. The UI uses fixed product explanations for disclosures, expiration, cancellation, failure, queue capacity and retry limits.
- FIX-04 exercises the canonical HTTP 202 endpoint through the running dispatcher, scripted Planner, persisted progress, atomic publication, status and workspace reads. The opt-in benchmark moved outside pytest's default test filename pattern to `backend/tests/manual/pa04c_generation_benchmark.py`. The earlier CI failed because the benchmark's skip marker entered the strict JUnit gate. The gate remains unchanged.

## Closeout evidence

- Clean code SHA `e2a2fc390c5e259247d11bf1edeb15f721e97642` contains runtime changes. Test-only commit `1d4d82fb814bb07e3d62fca845b5d90127d4edf9` adds membership and visibility cases. The frozen evaluation and dispatcher report bind to that clean SHA. The following documentation commit does not change runtime code.
- Full backend regression 1,448 passed, 10 warnings, zero JUnit skips in 370.09s using the locked environment. The first attempt used an incomplete local environment without OR-Tools and failed 26 tests. The locked environment passed pip check. The focused closeout suite passed 12 tests and the relocated manual benchmark passed separately.
- Frontend regression 355 passed and one opt-in browser test skipped. The isolated Chromium test passed separately with simulated API and SSE. Trip build and Harness validation passed.
- [Frozen closeout evaluation](../../../backend/evals/reports/pa04c_architect_closeout_offline_v1/) records 10/16, 7 full plans, zero false completions, zero false infeasibilities, zero safety violations and the historical one validator false positive. S03 remains incomplete. Historical datasets, graders and reports remain unchanged.
- [Actual Dispatcher measurement](../../../backend/evals/reports/pa04c_actual_dispatcher_v1.json) records one controlled run. Acknowledgements were 35.29 and 47.96 ms, queue waits 5 and 6 ms, first persisted progress 263 and 219 ms, and precommit publication 70.57 and 68.95 ms. A workspace read took 18.25 ms during held execution. Two Trips completed in 2,331.7 ms including the deliberate hold for queue recovery. Each run used five scripted main attempts and zero external provider calls. This differs from the earlier reconstructed blocking comparison and does not establish production latency or capacity.

## Recovery and handoff

The runner retains two global valid leases, two local workers, 32 queued runs and at most three attempts in a retry chain. After the third attempt the UI explains the limit. Request-key replay and retry identity are retained for 30 days and can be removed by the bounded pruning job afterward. They are not permanent guarantees. Lost workers become interrupted and require explicit retry. Queued work and execution deadlines expire independently of new claims.

PA-04D can use the existing run contract and scoped recovery hooks after Owner authorization. Full product browser acceptance and production resource observations remain open. No PA-04D implementation, paid evaluation, deployment, Legacy deletion or production activation was performed. Remote checks are tracked on [PR #134](https://github.com/shnnzdx/Cadensy/pull/134/checks).

The [code-head CI run](https://github.com/shnnzdx/Cadensy/actions/runs/49975978046) passed the classifier, backend full regression and strict skip gate, both backend image proofs, and frontend regression/build. The documentation-only check was skipped by the workflow classifier. The final documentation commit triggers a fresh PR check, tracked on the PR.


## FIX-05 disclosure consistency

The latest authorized status may update disclosure and action availability at the same lifecycle version. Context epochs, request sequences, run identity, monotonic versions and terminal state protection remain in force. The workspace notice derives from the current projection and disappears when the disclosure is withdrawn. A rejected generation response produces no success notice.

Publication changes the authoritative plan fingerprint. For a successful run, the original organizer can receive the currently re-derived preference-submission notice after publication. Historical budget and goal diagnostics still require the original full facts and visibility fingerprint. The publication candidate freshness checks remain unchanged.

The [targeted test](../../../backend/tests/test_pa04c_closeout.py) publishes a real scripted Runtime-to-Product plan with an unsubmitted participant, then changes visibility and membership. The [frontend contract tests](../../../trip/tests/generation-lifecycle.test.mjs) cover same-version withdrawal, action availability, stale responses and terminal protection. No Planner intelligence, validator, dataset, grader or performance experiment was changed.

FIX-05 verification on code SHA `d6f9a823095cd2687693c6f9af1870f59ce738b8` passed 48 targeted PostgreSQL and publication tests, including the PA-04C lifecycle suite. Full backend regression passed 1,449 tests with zero JUnit skips and 10 existing warnings. Frontend regression passed 358 tests with one opt-in browser test skipped. The generation contract tests passed separately. Final remote CI is recorded on the PR checks page.

## Merged checkpoint

PR #134 merged at `c46b9f31411aa509da4f984dd8ed6b1642399562`. [Main CI](https://github.com/shnnzdx/Cadensy/actions/runs/50086162489) passed six jobs. PA-04D records subsequent controlled product acceptance. Earlier review checkpoints above are historical.
