# PA-05H.2-Live — Stage A local preflight

**Decision: GO for Owner review. Stage B is not authorized.** This is an
offline preparation record. No live-started marker was created.

Reviewed main baseline: `f48f5e48c636470e30a846d5aa257d44bfd5874a`.
The fetched `origin/main` matched the reviewed baseline. The test-only
execution commit is `b4e20d54173024942607ab0ae02287db7a0b0fef`. Source hashes use Git blob bytes at that commit.

## Readiness

| Criterion | Result | Evidence |
| --- | --- | --- |
| Checkout and Harness | PASS | Main matches remote; `node harness/cli.mjs validate` validates 13 features. |
| Python and dependencies | PASS | Python 3.13.5, `pip check` clean, frontend and Trip dependencies present. |
| PostgreSQL and migrations | PASS | Local PostgreSQL 18 on loopback port 15432; owned disposable databases migrated to Alembic head. |
| Chromium and API/worker | PASS | Installed Playwright Chromium; real local API, GenerationRunner and PostgreSQL with scripted intelligence. |
| Product composition | PASS | Next composition enables discovery, exact lookup, evidence, repair, Geoapify and DeepSeek Search/Fetch when configured. |
| Local configuration | PASS for scoped binding | The canonical Geoapify variable is unset. Three numbered local keys are present. Each separately enabled Places and Routing in a network-disabled Next composition. The frozen configuration selects `GEOAPIFY_API_KEY0` as the source for `GEOAPIFY_API_KEY` in the execution process only. |
| Provider quota | PASS | Owner confirmed sufficient quota. Exact credit accounting and provider cost estimation are not launch prerequisites. |
| Paris diagnosis | PASS | Synthetic fixture relevance mismatch confirmed by a targeted counterfactual. |

## Product-path safeguards

[`pa05h2_stage_a.py`](../../../backend/evals/planner/pa05h2_stage_a.py) injects
controlled sync and async transports into the actual `compose_next` factory.
The test wraps `generate_next` with an explicit trip-to-city mapping and
one-generation ledger. Tests exercise the real Planner execution with
synthetic readers and a stubbed publication boundary. The separate browser
journey exercises real publication and persistence with the existing scripted
composition. These are different evidence layers.

The ledger reserves before dispatch, counts failures and timeouts, enforces
per-city limits and the aggregate non-model ceiling, and rejects unknown
endpoints and synthetic canaries. Model reservations use peak cache-miss
pricing, serialized bytes plus overhead and the full output allowance.
Reservations are retained on failure and missing usage. Search and Fetch are
reserved separately. The existing accounting is test-only and uses in-memory
transports. The exclusive-create marker primitive was tested in a temporary
directory. The three-generation, one-per-city and no-automatic-rerun limits
remain unchanged. No production code or Planner prompts changed.

| Check | Result |
| --- | --- |
| Successful and failed controlled requests, timeout, concurrent attempts | PASS |
| Endpoint and monetary limits, all three cities, unauthorized host | PASS |
| Sync and async transport, encoded synthetic canary, marker reuse | PASS |
| Actual `generate_next` with mocked wire and publication boundary | PASS |
| Durable one-time authorization across workers or process restarts | NOT VERIFIED |
| Live transport | NOT VERIFIED |

## Browser and privacy

The existing Chicago/Lisbon controlled journey ran with the real local API,
worker and PostgreSQL. It covered creation, independent membership,
preferences, cancellation/retry, publication, evidence, pointer moves across
lanes and days, cancellation and invalid targets, stale approval rejection,
blocked approval, successful approval/export and mobile layout. Browser
network routes were restricted to loopback. The guarded rerun additionally
disabled cover keys and blocked non-loopback Python socket connections.

[Desktop](../../../backend/evals/reports/pa05h2_stage_a/browser/05-workspace-1440.png) ·
[Mobile](../../../backend/evals/reports/pa05h2_stage_a/browser/10-mobile-workspace-390.png) ·
[Evidence](../../../backend/evals/reports/pa05h2_stage_a/browser/07-evidence-1280.png) ·
[Approval](../../../backend/evals/reports/pa05h2_stage_a/browser/15-lisbon-approved-desktop.png) ·
[Recording](../../../backend/evals/reports/pa05h2_stage_a/browser/product-journey.webm)

[Before](../../../backend/evals/reports/pa05h2_stage_a/browser/11-before-pointer.json) and
[after activity](../../../backend/evals/reports/pa05h2_stage_a/browser/11a-after-activity-moves.json),
[time](../../../backend/evals/reports/pa05h2_stage_a/browser/11b-after-time-move.json),
[cross-day activity](../../../backend/evals/reports/pa05h2_stage_a/browser/11c-after-cross-day-activity.json),
[cross-day time](../../../backend/evals/reports/pa05h2_stage_a/browser/11d-after-cross-day-time.json)
are authoritative Workspace projections from the controlled browser run.

FE-R02 passive reads, active mitigation, private self-view and expiry passed
with PE-10 adversarial and product privacy regressions. The existing
mitigated-response consistency risk remains relevant when comparing
responses across reads and revisions. The tests cover the recorded cases;
they do not establish global or distributed mitigation consistency.

Earlier exploratory browser runs preceded the added server egress fence.
The local configuration had an Unsplash key and the dashboard can fetch
covers. Those runs did not record outbound cover requests or charges, so
zero cover requests or spend cannot be confirmed for them. The guarded
rerun disabled that path. No live Planner or travel-provider evaluation was
started.

## Three UI scenarios

The exact input selections and dates are in the
[draft manifest](../../../backend/evals/reports/pa05h2_stage_a/manifest.draft.json)
and [browser test](../../../frontend/tests/pa05h2-stage-a-scenarios.mjs).
Chicago, Lisbon and Paris inputs were saved through the UI. A Paris-only
reproduction found four unique synthetic places, all rejected with
`below_relevance_threshold`. The fixture used generic culture tags for the
Paris art and architecture interests. Its scripted model submitted P references
without a shortlist, causing `INVALID_COMPACT_SEMANTICS` and `MISSING_DRAFT`.
There were no provider errors, stale snapshots or cancellation.
[Baseline trace](../../../backend/evals/reports/pa05h2_stage_a/paris-runtime-trace.jsonl).

Changing only the synthetic fixture tags to cover the scenario produced four
shortlisted places, an installed draft and a published workspace in the
Paris-only control. [Control trace](../../../backend/evals/reports/pa05h2_stage_a/paris-fixture-control-trace.jsonl).
This identifies a fixture limitation. It does not establish real Paris
provider quality or a product defect.

The UI accepts three interests. Related interests were combined into custom
labels. Named places are interests and have no required-anchor guarantee.
The Chicago walking requirement was entered in the private structured UI;
its value is deliberately omitted. Lisbon has no hard budget ceiling and
Paris uses an ideal budget. Editing the duration of an existing activity
through the requested UI was not established and remains a capability gap.

## Pricing and draft manifest

Public [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/?hl=en-GB)
lists peak Flash cache-miss input at USD 0.30/M tokens and output at
USD 1.20/M tokens. Search and Fetch each list USD 0.75 per 1,000 successful
requests. Reserving all 30 attempts gives USD 0.0225 separately from the
USD 0.20 model ceiling.

The Owner confirmed sufficient provider quota and waived exact Geoapify
credit accounting and precise provider cost estimates as launch prerequisites.
The proposed USD 0.20 model cap remains unchanged. No provider or account
endpoint was queried for this check.

The [frozen manifest](../../../backend/evals/reports/pa05h2_stage_a/manifest.frozen.json)
is **FROZEN_PENDING_OWNER_AUTHORIZATION**. The earlier draft remains as
historical evidence. The frozen file digest is
`f38729829b1a9a969fc069646571f64939ed0fa7273d8333a53f813e80b0d64c`.
The [checksum](../../../backend/evals/reports/pa05h2_stage_a/manifest.frozen.sha256)
and source hashes identify the tested overlay.

The credential binding is a scoped configuration choice. Presence and
composition were verified without provider requests. Credential validity
against the remote service remains untested.

## Checks and scope

- Harness validation and Python dependency check passed.
- Four Stage A transport and product-path tests passed.
- Ten PostgreSQL privacy and product contract tests passed.
- Thirteen targeted Planner frontend tests and seven preference tests passed.
- Embedded Trip build passed with the existing large-chunk warning. Generated
  timestamp-only changes were restored after verification.
- Browser evidence uses scripted intelligence and cannot establish live quality,
  latency, costs or provider availability.

Changed files are limited to the evaluation guard and tests, browser test
drivers, sanitized evidence and this record. Production behavior is unchanged.
The pre-existing untracked smoke note was preserved.

## Remaining blockers

No remaining configuration blocker was observed with the scoped binding.
The local default selector remains `legacy`; Stage B must explicitly select
`next` and bind the named credential to the canonical variable. The verified
model settings match Flash, disabled thinking, temperature 0.2, 2048 output
tokens, 45-second timeout and zero SDK retries. The earlier Unsplash
uncertainty remains disclosed above.

Stop here. Stage B requires a new Owner authorization for the exact verified
manifest hash.
