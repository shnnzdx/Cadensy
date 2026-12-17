# PA-04C — Generation Lifecycle & Performance Engineering

## Status

Local implementation awaiting Architect Review. Main base 967a3a4f5d6ee6a8048806405162521bbe14311a includes PA-04B merge 927e5e8c41e1525303e2e7e66283b4288ef28985 and the #133 documentation closeout. No push, PR, deployment, paid experiment or production activation is authorized.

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

Migration c04c20261218 adds planning_generation_run and planning_generation_key, an active-Trip partial unique index, a claim index and a request-key unique constraint. No prompts, private constraints or provider payloads are stored. Terminal records and aliases are retained for 30 days, then removed in batches of at most 100 on the Next runner. Disabling Next also stops this maintenance.

Admission locks Trip then Membership, checks eligibility and records a snapshot fingerprint and revisions. The claim transaction serializes global capacity with a PostgreSQL advisory lock and uses SKIP LOCKED. Heartbeats use short transactions. Publication locks the existing product facts before the run fence, independently validates the candidate and commits the plan, workspace, idempotency result and succeeded state together. Cancellation takes the Trip and run locks. A committed cancellation prevents publication, and a committed publication remains succeeded.

## Progress and recovery

Only fixed phase and reason codes are shared. Organizer disclosures follow PA-04B visibility rules. SSE carries Trip identity and invalidation scope only. Refresh and reconnect read current status, versions prevent older responses from regressing a terminal state, and the client refreshes the workspace on success. The current contract is version 1. Future entity-aware progress requires verified identity and authorization before any place content is shown.

## Verification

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
- CADENSY_RUN_LIFECYCLE_BENCHMARK=1 python -m pytest tests/test_pa04c_generation_benchmark.py -q
- python -m evals.planner --mode offline --output <new-report-directory>
- python -m pip check
- From frontend, npm test. From trip, npm run build and CADENSY_RUN_GENERATION_BROWSER=1 node --test tests/generation-lifecycle.browser.test.mjs.
- From the repository root, node harness/cli.mjs validate.

The browser-only test was added after the clean code evaluation. It changes test fixtures only. The first full run exposed historical migration expectations and one solver timeout assertion. Migration expectations were updated for the additive schema. The solver assertion passed on rerun without changing its limits.

## Measurement limits

The baseline reconstructs the PA-04B HTTP boundary around the retained synchronous integration. Status fetch is a local proxy for browser recovery latency. The benchmark measures connection checkout and transaction durations, not exact PostgreSQL lock hold times. Summed provider time and provider wall union are separate. A full dependency critical path is not established. Frozen in-memory place queries do not represent external network latency. CPU and peak working set are process-level observations. The async path adds database work and did not improve end-to-end execution in this sample. No production latency or capacity claim is supported.

## Remaining limits and handoff

Cancellation is cooperative. An already issued provider request or CPU operation may continue until its own timeout or safe boundary. Lease expiry fences publication and limits valid ownership, with no guarantee that remote work has stopped. A crashed run requires explicit retry and cannot resume an Agent checkpoint. The isolated Chromium test uses a simulated API and SSE stream. Full product browser and collaborative approval acceptance remain PA-04D. No live model or provider quality was measured. Legacy-only generator, runtime selection, API adapters and legacy evaluation entry points require a future retirement review. Shared plan contracts, Chat runtime and workspace evidence must remain.