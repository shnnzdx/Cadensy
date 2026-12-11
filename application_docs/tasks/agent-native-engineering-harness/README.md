# Agent-Native Engineering Harness V1

Status: historical V1 implementation and evidence. The current operation guide
is [`harness/README.md`](../../../harness/README.md).
Last reviewed: 2026-12-10

This is Cadensy's living record for the repository-owned engineering harness.
It is deliberately a small executable layer over existing source, tests, and
runtime tooling—not a replacement engineering process or a new skills system.

## V1 entry points

| Goal | Command | Evidence scope |
| --- | --- | --- |
| List supported slices | `node harness/cli.mjs list` | Machine-readable feature discovery |
| Detect broken references | `node harness/cli.mjs validate` | Source/test anchors and command paths |
| Check local prerequisites without secrets | `node harness/cli.mjs doctor` | Node/dependency presence only |
| Inspect targeted verification | `node harness/cli.mjs verify <feature-id>` | Prints prerequisites and exact command; does not run it |
| Run declared targeted checks | `node harness/cli.mjs verify <feature-id> --run` | Only the selected slice's static/API tests |
| Inspect browser runtime | `node harness/cli.mjs runtime assistant.durable-conversation` | Prints guarded local-runtime command; does not run it |
| Run browser runtime | `node harness/cli.mjs runtime assistant.durable-conversation --run` | Actual local browser/API evidence using a disposable database |
| Context ROI inventory | `node harness/context-audit.mjs inventory .` | Tracked agent-facing/review-candidate text; external or injected context must be added manually |

The Feature Map is [`harness/feature-map.json`](../../../harness/feature-map.json).
The validator and its negative tests are
[`harness/harness-lib.mjs`](../../../harness/harness-lib.mjs) and
[`harness/harness-lib.test.mjs`](../../../harness/harness-lib.test.mjs).

## Current-state audit

### VERIFIED existing capabilities

| Area | Evidence |
| --- | --- |
| Direct itinerary editing | `backend/app/domain/plans/direct_edits.py:execute_direct_edits`, the `POST /api/plans/{plan_id}/direct-edits` boundary, and `backend/tests/test_direct_plan_edits.py` |
| Final-state batch validation | Direct-edit tests explicitly cover a time swap, transient intermediate overlap, final conflict rollback, and hard constraints |
| Plan client contract | `trip/src/final/plan-feature/directEditContract.js`, `TripAppState.jsx`, and `frontend/tests/direct-edit-contract.test.mjs` |
| Durable assistant browser acceptance | `backend/scripts/run_pr06b4_local_e2e.ps1`, deterministic `pr06b4_e2e_fixture.py`, and `frontend/tests/pr06b4-local-browser-e2e.mjs` |
| Runtime cleanup safety | `backend/tests/test_pr06b4_local_e2e_harness.py` proves local-host/database-name guards, no overwrite of an existing DB, and owned-resource cleanup |
| Realtime behavior | `backend/app/realtime/`, the trip SSE route in `backend/app/api/main.py`, and `backend/tests/test_realtime_collaboration.py` |
| Existing CI baseline | `.github/workflows/build-validation.yml` plus `backend/tests/test_ci_workflow_contract.py` |
| V040 delivery contract | `release-daily-v040.yml`, `release_v040_schema.py`, and `backend/tests/test_v040_release_schema.py` |

### Findings and disposition

| Priority | Finding | Disposition |
| --- | --- | --- |
| P0 | No newly discovered material correctness or security gap in the inspected V1 seams. | No broad refactor. |
| P1 | Existing tests and local runtime tooling were difficult to discover as a coherent feature-level workflow. | Fixed by the checked-in map, CLI, validator, and CI step. |
| P1 | Root agent guidance had accumulated history and unenforceable detail. | Replaced with a discovery/routing entry point; frozen seams remain and link to existing executable characterization coverage. |
| P1 | Direct editing has strong client/API behavioral tests but no dedicated local browser gesture acceptance driver. | Explicitly deferred; do not represent static/API tests as browser proof. |
| P2 | Full-product feature catalog and automated direct-edit browser workflow. | Add only when a recurring edit requires them. |
| P2 | Context A/B/C instruction ablation. | Plan prepared; not run without isolated runner, independent judge, and budget authorization. |

No obsolete product implementation was deleted in V1: the audit found canonical
paths worth surfacing, not a safely provable dead implementation. This avoids a
speculative cleanup that could damage legacy compatibility.

## Executable controls and negative proof

`harness/feature-map.json` binds each selected feature to actual source,
tests, targeted commands, invariants, and recovery behavior. The validator
rejects nonexistent paths, missing source anchors, malformed commands, unsafe
runtime declarations, and duplicate feature IDs.

`harness/harness-lib.test.mjs` proves both of these prohibited cases fail:

1. A source anchor removed from `TripAppState.jsx` is reported with its exact
   path and anchor.
2. A duplicate feature ID is rejected before feature discovery is ambiguous.
3. A browser runtime missing its `local_only` declaration is rejected before it
   can be offered as a harness command.

The existing direct-edit suite is the behavioral invariant control: an accepted
batch is atomic, intermediate conflicts do not reject a valid final itinerary,
and an invalid final itinerary rolls back. The existing runtime script is the
browser control for durable conversations; it owns only a unique local database
matching `cadensy_pr06b4_e2e_*_test`, refuses an existing DB, and cleans only
resources it created.

CI adds these deterministic, dependency-free checks to the existing frontend
regression job:

```text
node harness/cli.mjs validate
node --test harness/harness-lib.test.mjs
node harness/context-audit.mjs self-test
```

They are intentionally separate from the opt-in browser driver and do not
introduce a parallel CI workflow.

## Selected Feature Map slices

### `delivery.v040-release-contract`

The map now includes the V040 delivery seam: one canonical Pydantic lock,
explicit artifact CI provenance, and the controlled production-schema decision.
It is a contract-level slice only; it does not authorize the guarded AWS
workflow. Equal V040 schemas verify without mutation, the recognized v0.3.5
schema requires the explicit disposal opt-in for the forward migration, and
unknown/ahead schemas fail closed.

### `plan.direct-editing`

The map points to the client mutation path, client operation contract, FastAPI
route, authoritative writer, and targeted client/backend suites. Important
invariants are atomic commands, final-state schedule validation, revision
fencing, and protected-item enforcement. Its runtime status is **NOT YET
AUTOMATED**: this V1 does not claim a browser drag/drop proof for it.

### `assistant.durable-conversation`

The map points to the conversation routes and the existing disposable runtime
driver. Its opt-in command performs deterministic fixture seeding, starts the
actual backend and frontend, drives browser interactions, tests a runtime-off
case in a separate process, and removes owned resources. It requires a local
PostgreSQL service and installed local dependencies; it never needs production
credentials or data.

## Context ROI: prepared, NOT RUN

`harness/context-audit.mjs` is the dependency-free implementation reused from
[Skills PR #4](https://github.com/shnnzdx/Skills/pull/4), commit
`6836a0d8921e3d8379b6160f8bda6c120c948454`. Its inventory classifies tracked
agent-facing and review-candidate text with byte counts and hashes; its scorer
rejects contaminated, incomplete, unblinded, or reused-evidence A/B/C result
matrices. Its `self-test` is in CI.

No instruction-ablation outcome, token saving, or quality claim has been
recorded. A future authorized evaluation must preregister up to two realistic
tasks, use three isolated replicates for each A/B/C condition, preserve the
same nontext baseline, run negative probes, use an independent blinded judge,
and retain unique transcript/grade/exposure evidence. Only the tool's
`CANDIDATE_ONLY` result may inform a human decision; it never deletes or
reduces instructions automatically.

### Measured context baseline

The Context ROI inventory on this dirty local worktree found 285 tracked
candidate files, including 20 agent-facing files totaling 341,555 bytes. It is
an inventory, not a token-count or quality result. The new root `AGENTS.md` is
3,121 bytes, down from 6,304 bytes at the V1 baseline (`a18b47a`), while the
removed mechanical detail is backed by the existing characterization suites and
the harness validator. Context A/B/C remains **NOT RUN**.

## Default engineering loop

Discover with the map → inspect the canonical source/tests → make the smallest
change → run the declared targeted checks → use the local browser runtime only
when it covers the behavior → diagnose and repair concrete failures → rerun the
same checks → report VERIFIED, REPORTED, NOT RUN, or UNKNOWN honestly.

Autonomy does not authorize merge, deployment, production access, destructive
cleanup, or spending.

## V1 evidence

| Item | Status | Result |
| --- | --- | --- |
| Feature map validation | VERIFIED | Two real feature slices validated against source and tests. |
| Harness negative tests | VERIFIED | 4 passed, including source-anchor, duplicate-ID, and runtime-safety negative cases. |
| Reused Context ROI self-test | VERIFIED | 16 assertions passed. |
| Direct-edit frontend contract | VERIFIED | 29 passed. |
| CI workflow + local E2E safety contracts | VERIFIED | 14 passed. |
| Direct-edit PostgreSQL contract | VERIFIED | 47 passed against the configured local disposable test database after a local-host/test-name preflight; no production connection was used. |
| Disposable browser runtime | NOT RUN in this implementation record | Requires local PostgreSQL and browser dependencies; command is opt-in. |
| Context A/B/C experiment | NOT RUN | Required isolated execution and independent grading are not yet authorized/available. |

## Reusable Skills follow-up

Cadensy-specific Feature Map schema, paths, tests, API contracts, fixtures, and
runtime driver remain in this repository. Possible generic Skills follow-ups,
not implemented here: document the feature-map validation pattern beside the
existing GitHub Evidence Harness, and add a generic checklist for a CLI that
prints (rather than silently runs) expensive/disposable runtime commands.

## 2026-12-10 — First real browser-runtime repair and consolidation

This record preserves the first independent real use of the V1 Harness. An
initial report was invalidated because it inspected the wrong release-readiness
worktree (`673b5cb8ac3071388aedeab4220a78110eb38b81`), not Cadensy Main. The
work was restarted in an isolated `origin/main` worktree at
`101332877ab5a0e5c06c32b834bcf7f2234fa0c8`; the later
`181c181561dae674640cf5c2f966c9a78054681c` update contained V0.4 archive
documentation only.

The first owned runtime run exposed a PowerShell-native-command defect before
database creation: passing multiline Python through `python -c` stripped SQL
quotes. Both creation and cleanup now pipe their programs to `python -`; a
Windows PowerShell-to-Python regression test proves a quoted SQL statement
survives that boundary. The same driver also supplies a synthetic, non-secret
Invite HMAC keyring and restores the prior environment, so the current Invite
contract can be exercised without local or production credentials.

Real Chromium then found a product defect that static and API checks had not:
TripMap's programmatic `fitBounds()` could start a Leaflet zoom transition, and
Leaflet's delayed zoom completion could run after React unmounted the map and
`map.remove()` deleted `_mapPane`. The resulting `_leaflet_pos` page error was
reproduced with the Leaflet stack. TripMap now makes its data-driven
`fitBounds()` and empty-state `setView()` synchronous (`animate: false`), which
removes that obsolete-map transition rather than suppressing the error.

The existing Chromium runner was extended to assert initial map rendering and a
real topmost-marker selection, then exercise day switching, drawer
unmount/remount, Plan/Chat switching, and reload without page errors. V0.4's
authenticated polling made `networkidle` an invalid readiness condition, so
the runner uses `domcontentloaded`, waits for the embedded workspace body, and
keeps each journey's feature-specific UI/API assertion.

Verified on the disposable runtime: J11 map lifecycle; J01–J03 durable history
across refresh, re-login, and an isolated context; J04 membership-incarnation
isolation; J05 quarantine fencing; J06 idempotent replay; J07 scope isolation;
J08 current/stale candidate resolution; J09 deletion persistence; J10 retired
chat rejection; and the separate `RUNTIME-OFF` UI/API path. The run used a fake
deterministic runtime, not a paid or real-provider quality test. Its database,
processes, and temporary directory were cleaned by the owned runner.

Project-validated, cross-project lessons are: prefer real browser journeys for
UI lifecycle risk; remove brittle cross-language argument serialization;
separate product defects from Harness and local-environment defects; and turn a
reproduced runtime failure into a focused executable regression. Whether to
extract these lessons into the separate Skills repository remains an Owner
decision; that repository was not changed here.
