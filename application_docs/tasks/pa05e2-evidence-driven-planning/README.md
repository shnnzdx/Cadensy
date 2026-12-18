# PA-05E.2 — Evidence-driven planning

Status · Offline engineering evidence ready for Architect review. No live model or provider evaluation, production enablement, merge, or deployment.

## Scope and baseline

The reviewed development baseline is `8d13e31cb33492ad13555a0b3ad94d664c60ee76` on `codex/pa05-holdout-live`. The architecture was read at `178a76fcdf70efc03a17d35a29a6af00e6edc2cb` without merging PR #155. At review start, main was `d58d3742f2c307b22469b9a7b402c328b6f65cc1`, with 48 main-only and 32 development-only commits. Delivery remains on [Draft PR #139](https://github.com/shnnzdx/Cadensy/pull/139).

## Implementation

- `DraftProgression` records an attempt only after readiness and authorization checks. Installation no longer consumes a second attempt.
- The opt-in `EvidencePlanning` controller separates readiness, deferred states, actual attempts, installation, preservation and revalidation. It caps optimization at eight distinct scheduling states. Unrelated general facts do not trigger optimization.
- `necessary_research` derives gaps from structured requirements, eligible places and adjacent draft activities. It supports opening hours, adult admission prices and walking routes. Priority, reason and status are recorded per run.
- The controller calls the existing ResearchRouter, uses its provider limits and guards, and charges program tool work against the tool budget. Run-local keys suppress repeated requests across model and program entry points. Existing extracted pages are reused when they contain an explicit applicable claim.
- Fact extraction requires an explicit public claim and locality match. EvidenceStore performs semantic verification and retains provenance. Ambiguous names and unsupported claims fail closed. Search snippets never become facts.
- Candidate comparison vetoes new safety findings, then compares mandatory requirements and validation, then preferences, estimates, evidence and travel. Equal candidates are retained. Proposed changes needing a new directional route can be checked while the installed candidate is preserved.
- Optional semantic feedback supplies eligible candidate IDs, preferred windows, constraint kinds and verified fact kinds. The existing agent can update the skeleton. Feedback is limited to two distinct states and uses the existing model budget.
- Validation and completion remain independent. Authorization and revision are checked before research and installation. The authoritative Plan write boundary is unchanged.

Both new runtime flags default to false. Evidence planning requires controlled drafting and reliability. Semantic repair additionally requires evidence planning. The original controlled mode retains its behavior apart from the accounting correction.

## Offline experiment

The [structured report](../../../backend/evals/reports/pa05e2_evidence_driven_planning_offline_v1/results.json) contains 30 runs. A uses the frozen PA-05E.1 controller in `evals/planner/pa05e1_progression.py`. B uses the repaired controller and necessary research. C adds semantic feedback. All arms use the same requirements, initial evidence, provider fixtures, limits and scripted decision policy. The script responds to feedback when present. The historical controller is retained solely for the baseline experiment.

| Scenario | A | B | C |
| --- | --- | --- | --- |
| S1 missing route | Incomplete | Completed | Completed |
| S2 missing public facts | Incomplete | Completed | Completed |
| S3 new hours conflict | Incomplete | Completed after rescheduling | Completed after rescheduling |
| S4 semantic trade-off | Incomplete | Completed with one window miss | Completed with zero misses |
| S5 unavailable evidence | Incomplete | Incomplete | Incomplete |
| S6 readiness exhaustion | No draft | Completed | Completed |
| S7 unsafe extra activity | Incomplete | Rejected | Rejected |
| S8 privacy and authorization | Incomplete | Protected | Protected |
| S9 pace diagnostics | Incomplete | Diagnosed | Diagnosed |
| S10 Chicago-shaped fixture | Incomplete | Completed | Completed |

S10 uses two Chicago names, synthetic public facts and synthetic routes. The script supplies uncertain 60-minute estimates and no draft or research calls. B and C obtain four verified facts and a route, then pass independent validation and completion. This is not a real L01 replay or evidence of real model quality. Other scenarios use a different destination and different constraints.

S4 records one scripted semantic rewrite in C. S7 adds a separately authorized third place to an overlapping candidate and verifies rejection. S8 tests protected text, a private URL, an undiscovered place, revoked access and a changed revision. S9 distinguishes a 180-minute gap containing 15 minutes of verified travel from unknown travel duration. Its explicitly tagged rest probe has no unexplained idle time. The diagnostic does not infer rest from a slow-pace preference alone.

## Verification

Run from `backend/` with the backend virtual environment and mock AI enabled.

```powershell
python -m pytest --noconftest tests/test_pa05e2_evidence_planning.py -q
python -m evals.planner.pa05e2_offline --output evals/reports/pa05e2_evidence_driven_planning_offline_v1/results.json
python -m pip check
```

The original readiness regression failed in both sync and async before the fix. The frozen S6 baseline also records zero actual attempts and no draft after ten unready states. The new tests exercise sync and async, state deduplication, the eight-attempt cap, cancellation, tool budgets, failure handling, safety and privacy. The report includes source hashes, run counters, validation and completion checks, schedule diagnostics and local transport counts.

The fixture replaces the agent factory with a script and all provider transports with HTTPX MockTransport. DNS and socket connections are restricted to loopback during each experiment. External connection attempts are recorded. No real LLM, provider or L01 execution was authorized or performed. The offline suite uses `--noconftest` to avoid loading database configuration. PostgreSQL, browser acceptance and live integrations remain untested.

The final local run passed 509 planner regression tests, including 37 PA-05E.2 tests. Dependency validation passed. The Harness map passed validation and the declared `planner.product-acceptance` targeted check passed its single Node test. The browser runtime was not run.

## Acceptance

| Criterion | Status | Evidence |
| --- | --- | --- |
| AC1 | PASS | S6 and sync/async readiness regression |
| AC2 | PASS | S1, S2 and router-backed fixtures |
| AC3 | PASS | S2 and S10 scripted without draft or research tools |
| AC4 | PASS | S10 retains activity, hours, price and route checks |
| AC5 | PASS | S3 rejects the old opening window and reschedules |
| AC6 | PARTIAL | Preferred-window conflicts support bounded feedback; broader experience substitution and trade-off decisions remain limited |
| AC7 | PASS | S5 and empty, timeout and unsupported evidence tests |
| AC8 | PASS | S7 and candidate comparison tests |
| AC9 | PASS | Scoped authorization, budget, cancellation, deduplication and privacy tests |
| AC10 | PASS | Scripted factory, mock transports and network guard |
| AC11 | PASS | Default-off flags and existing planner regressions |
| AC12 | PASS | Results describe scripted engineering behavior only |

## Limits and next review

The public fact extractor intentionally accepts a narrow English format. It does not resolve arbitrary prose, multi-source requirements, same-name venues or currency conversion. Provider failures and unresolved conflicts remain incomplete. Date-specific queries can require manual follow-up. The route policy currently requests walking routes. Freshness is run-scoped and uses existing evidence timestamps and applicability rules; no new expiration policy is introduced.

Semantic repair currently addresses preferred time windows. Rest and exploration require explicit intent labels. Unknown travel leaves idle time unknown. The optimizer can leave substantial unexplained gaps, as S4 and S10 show. No automatic venue insertion is used to fill them.

A separately authorized real-model test could assess intent quality and the usefulness of feedback. The scripted result supports considering that review after Architect approval. No live test is included in this delivery.
