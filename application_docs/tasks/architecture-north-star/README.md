# Cadensy architecture north star

[Application docs](../../README.md) · [Current architecture](../../architecture/README.md) · [Product contract](../../product/PRODUCT.md) · [Engineering Harness](../../../harness/README.md)

**Proposed direction · 2026-12-17 · pre-launch**

Baseline [ef455aae](https://github.com/shnnzdx/Cadensy/commit/ef455aaedce56bd24d90a04fb7fd48509690564d) and [PR #145](https://github.com/shnnzdx/Cadensy/pull/145). This is a decision guide. Current contracts govern behavior. Targets below are hypotheses, with no claim of measured performance, approval or delivery.

## What we want to learn

**Can a group agree on a usable trip together and return to it when plans change?** Start with a small pilot. Prefer changes that remove a measured obstacle to joining, planning or deciding together. Keep ordinary edits available when a provider fails.

Count distinct trips per Chicago calendar week where at least two distinct human members contribute and a usable plan exists by week end. Count a preference submission, committed edit or explicit approval as a contribution. Require at least one non-organizer edit or approval on the shared plan that week. Exclude system writes, retries, test trips and passive views. Count a trip once per qualifying week. Track return visits separately.

## Priorities

| Order | Work | First evidence to collect |
| --- | --- | --- |
| P0 | [Group activation](#1-group-activation-and-collaboration) | Observe one organizer and one guest complete the journey |
| P0 | [Planner reliability](#2-planner-reliability-and-cost) | Explain a failed run from its trace |
| P0 | [Place retrieval](#3-place-retrieval-and-reuse) | Count repeated lookups and timeouts |
| P0 | [Engineering workflow](#4-engineering-workflow-and-harness) | Find checks for an edit and expose coverage gaps |
| P1 | [Backend boundaries](#5-backend-boundaries) | Extract one route family under contract tests |
| P1 | [Frontend ownership](#6-frontend-ownership) | Isolate one stateful responsibility without changing behavior |
| P1 | [Persistence and realtime](#7-persistence-and-realtime) | Prove recovery after a disconnect or interrupted run |

P0 guides the first pilot. P1 work can follow the next relevant bug or feature. Move an item forward when it blocks the pilot, risks data integrity or exposes private information.

## 1. Group activation and collaboration

**Status (2026-12-18):** Read-only weekly North Star metric evaluator implemented in [`backend/app/domain/analytics/weekly_collaboration.py`](../../../backend/app/domain/analytics/weekly_collaboration.py) (`monday_sunday_america_chicago`), privacy blacklist hardened in [`backend/app/domain/analytics/activation.py`](../../../backend/app/domain/analytics/activation.py) (`FORBIDDEN_METADATA_KEYS` blocking `prompt`, `invite_link`, private preferences, and PII), and registered as Harness slice `collaboration.group-activation` ([PR #165](https://github.com/shnnzdx/Cadensy/pull/165); see [Section 01 delivery archive](./01-group-activation-collaboration/README.md)). Read-only audit confirmed both generation paths ([`generator.py`](../../../backend/app/domain/plans/generator.py) and [`initial_publication.py`](../../../backend/app/domain/plans/initial_publication.py)) emit `first_plan_created` via `record_first_plan_change` with the same idempotent `first_plan_created:{trip_id}` dedup key. **Guest-to-account identity linking remains unimplemented (`unknown_guest_to_account_unlinked`)** and requires manual pilot reconciliation; live production pilot observation remains `NOT RUN`.

Follow the [activation funnel](../../analytics/activation-funnel.md) from trip creation through invite, join, preferences and first plan. Check persisted events against a controlled two-person session, including guest re-entry and repeated submissions. Confirm that both generation paths record the same milestone exactly once.

The first plan event alone cannot establish group participation. Audit whether committed edits and approvals can be attributed to distinct memberships. Check guest-to-account identity continuity. Until that is reliable, report observed pilot counts by hand and label missing evidence unknown. Keep private preferences, prompts and invite links out of analytics.

**Acceptance (verified 2026-12-18 on local PostgreSQL 18 via [`backend/tests/test_north_star_section1_group_activation.py`](../../../backend/tests/test_north_star_section1_group_activation.py)).** An organizer generating alone scores zero. Two contributors with a guest edit on a usable plan score one even after a retry, with return visits tracked separately. Test/demo trips are excluded. A protected activity and a conflicting edit are enforced across two sessions. Preserve [workspace rules](../collaborative-workspace-v2/README.md), member permissions and explicit human control of changes.

## 2. Planner reliability and cost

Start with [Planner engineering](../../../AI_enhanced/next-generation-agent/README.md) and [product integration](../../../backend/app/domain/plans/planner_integration.py). Distinguish configured runtime from the path actually exercised. The Next integration's 120-second deadline is a reference for experiments. Search latency causing pre-draft exhaustion remains an open hypothesis.

1. Correlate one run ID with phase timings, first draft time, model requests, tool calls, provider attempts including retries, token counts, estimated model cost and terminal reason. Record the exhausted limit and remaining budgets. Separate wall time from summed concurrent calls.
2. Replay the same brief with deterministic provider fixtures for success, slow search, failed fetch, empty candidates and exhausted model calls. Change one limit at a time. Compare draft creation, validation, publication and cost separately.
3. Let application code bound retrieval, deduplicate candidates and check time, distance, permissions and hard constraints. Use the model for intent, choices and explanations. Reserve calls and time for drafting and validation before permitting more searches.
4. Try one bounded repair. Publish only through [initial publication](../../../backend/app/domain/plans/initial_publication.py) after validation. If evidence is insufficient, preserve the current plan and explain what needs clarification or retry.

**Experiment.** Within 120 seconds, try 10 for intent, 30 for retrieval, 5 for filtering, 35 for drafting, 30 for validation and repair, and 10 for completion. Reallocate from traces before raising limits. Keep evaluation and product settings distinguishable.

**Acceptance.** Each fixture reaches a known outcome. No invalid publication, duplicate write or silent budget overrun. Compare against the same baseline before expanding autonomy or retiring a fallback.

## 3. Place retrieval and reuse

Inspect existing place storage and supplier terms first. Measure duplicate normalized requests per run. Start with in-flight deduplication, then add a bounded process cache only if repeats justify it. Consider PostgreSQL reuse across runs when measured savings warrant persistence.

- Scope keys by provider, query or place ID, geographic bounds, locale and relevant filters. Never share personalized results across members.
- Where permitted, trial 30 days for coordinates, 7 days for basic details, 24 hours for search and 6–24 hours for hours of operation. Recheck date-sensitive closures, prices and availability before relying on them.
- Bound retries by remaining time. Reuse valid candidates after partial failures. Never cache a timeout as a confirmed empty result or turn stale information into verified facts.

**Acceptance.** Replay repeated, expired, different-locale and partial-timeout requests. Compare provider calls, latency and usable-plan rate. Stop expanding the cache if freshness or correctness regresses.

## 4. Engineering workflow and Harness

**Status (2026-12-18):** Implemented and merged via [PR #161](https://github.com/shnnzdx/Cadensy/pull/161) ([`4bc4124`](https://github.com/shnnzdx/Cadensy/commit/4bc4124a6079c426b6d22b518e94d8e414cd65fe)) in [`harness/feature-map.json`](../../../harness/feature-map.json) (12 mapped features, including `privacy.inference-protection`), [`harness/harness-lib.mjs`](../../../harness/harness-lib.mjs), [`harness/cli.mjs`](../../../harness/cli.mjs), and enforced in CI (`frontend-regression` and `documentation-ci` in [`.github/workflows/build-validation.yml`](../../../.github/workflows/build-validation.yml)). See the [Section 04 delivery archive](./04-engineering-workflow-harness/README.md) for full diagnosis, design decisions, and executed verification evidence. Historical change-preview origin remains recorded in [PR #145](https://github.com/shnnzdx/Cadensy/pull/145).

Use [the feature map](../../../harness/feature-map.json) and the Harness CLI from the repository root:

```bash
node harness/cli.mjs validate
node harness/cli.mjs impact trip/src/final/TripAppState.jsx
node harness/cli.mjs verify plan.direct-editing
node harness/cli.mjs verify privacy.inference-protection --run --check pe10-frontend-copy-contract
```

Every mapped feature declares an explicit `owner`, verified `task_home`, and `evidence_tier`. `impact` previews matched features, ownership, `task_home`, unmapped paths, and a deduplicated `required_evidence` checklist derived from the highest matched tier. `verify --run` prints a dated JSON summary distinguishing `PASSED`, `FAILED`, and `SKIPPED` checks with explicit reasons. Review prerequisites before execution. Inspect unmapped files and indirect consumers manually. Add anchors when repeated misses justify them. A preview supplies no test evidence.

| Change | Harness `evidence_tier` | Proportionate evidence |
| --- | --- | --- |
| Copy, visual fix or narrow bug | `copy_or_narrow_bug` | Focused check, with a regression test for recurring bugs |
| Feature or ownership change | `feature_or_ownership` | Short decision in its task home, affected contracts and targeted CI |
| Planner behavior | `planner_behavior` | Fixed cases, failure breakdown and cost comparison |
| Identity, privacy or schema | `identity_privacy_or_schema` | Negative cases, review and recovery evidence |

**Acceptance (verified 2026-12-18 via [`harness/harness-lib.test.mjs`](../../../harness/harness-lib.test.mjs)).** A contributor can find the `owner` and `task_home`, preview checks and proportionate evidence requirements, and distinguish `PASSED`, `FAILED`, and `SKIPPED` checks from one command. Update the canonical contract alongside behavior. Link to dated evidence and archive superseded notes without rewriting history.

## 5. Backend boundaries

Keep a modular FastAPI application and one PostgreSQL store. [API main](../../../backend/app/api/main.py) currently combines route registration with request handling. Start with generation status, cancel and retry. Move them together into an APIRouter, leaving composition and lifecycle in the entrypoint. Keep authorization, transaction ownership and error translation explicit. Preserve the [backend dependency direction](../../architecture/backend-architecture.md).

**Acceptance.** Compare methods, paths, response schemas and status codes before and after. Test a non-member, duplicate retry and cancellation during execution. Keep behavior changes separate from the move. Extract further families only when edits become easier to isolate.

## 6. Frontend ownership

Follow the [frontend architecture](../../architecture/frontend-architecture.md). Begin in [TripAppState](../../../trip/src/final/TripAppState.jsx) with one concern such as presence heartbeat and cleanup. Then isolate scoped refresh and reconnect logic. Keep server state in TanStack Query and interaction state in the existing Plan runtime. Reuse shared session and navigation policy.

**Acceptance.** Switch trips with a request pending, reconnect after a missed update, re-enter an invite after login and unmount the workspace. Check for stale data, duplicate subscriptions and incorrect destinations. Preserve the public Plan boundary.

Keep the host and embedded workspace build boundaries today. Revisit consolidation only after documenting recurrent handoff defects or costly duplicate builds. Prototype one route and compare login continuity, preview parity, build time and rollback before committing to a migration.

## 7. Persistence and realtime

Keep PostgreSQL authoritative, Alembic for migrations, SSE for refresh signals and [generation runs](../../../backend/app/domain/plans/generation_runs.py) for durable work. Recover state from a fresh snapshot after missed notifications. Retain card-level concurrency checks, leases, fencing and idempotency.

**Acceptance.** Disconnect one client during an edit, reconnect and compare snapshots. Race two edits to one card. Interrupt a runner, expire its lease and attempt late publication from the stale owner. Require one durable outcome and no lost accepted edits.

| Observed pressure | Smallest next experiment |
| --- | --- |
| Generation slows ordinary requests | Bound concurrency, then isolate the runner process and compare API latency |
| Repeated reads saturate the database | Inspect queries and indexes before evaluating shared caching |
| Sustained queue delay or lock contention | Profile claims and retries before considering a broker |
| Cross-process clients miss updates | Measure snapshot recovery before adding a broadcast service |
| Search misses relevant places | Build a labeled relevance set before trying semantic retrieval |
| Independent teams repeatedly block releases | Clarify module ownership before splitting services |

## First 30 days and review

| Window | Decision to make |
| --- | --- |
| Week 1 | Trace failure causes and verify the two-member measurement path |
| Week 2 | Compare bounded retrieval, draft reserves and partial-failure handling on fixed cases |
| Week 3 | Exercise invite, edit, reconnect and recovery together. Extract only a blocking boundary |
| Week 4 | Observe 3–5 real groups with consent. Aim for at least two completed collaborative plans |

Trial targets for representative evaluation cases are at least 90% usable plans, median first draft within 30 seconds, p95 completion within 90 seconds and mean model spend at most USD 0.05 per attempted run. Include failed attempts in cost and report provider fees separately. Report the sample size, missing drafts, timeouts and scenario mix alongside percentiles. Do not infer reliability from a handful of pilot groups.

At review, record the date, observed blocker, evidence link and decision to keep, change or defer in this task home. Prioritize the largest observed obstacle to a second member contributing. Revisit targets when the workload changes.
