# PA-05H.3.2-BE — Preference intelligence, walking and reliable draft formation

**Review target:** dependent [Draft PR #188](https://github.com/shnnzdx/Cadensy/pull/188), base reviewed [#187](https://github.com/shnnzdx/Cadensy/pull/187) `48bcce075ebd8f63c8ae3b79ef6d60aa8692f594` (not merged when work started). [Owner decisions D-H31–36](../decisions/05f-preference-intelligence-and-reliability.md); [early FE integration contract](pa05h3-2-preference-contract.md).

Single developer, pre-launch, zero existing users. No new runtime, agent, database, solver, execution profiles, automatic recovery, or production defaults. All controls below are synthetic and offline; external boundaries are mocked. Historical H.3.1 documents and consumed Stage B evidence remain unchanged. Historical root cause remains unknown.

## P0-A: interest and disclosure boundary

Verified baseline: the product `_generate_next` used the generic goal and did not populate `PlannerRequest.public_planning_interests`; the compact candidate context therefore presented an empty `authorized_interests` list, while ranking still used submitted member profiles. `get_trip_planning_brief` also withheld raw member interests. No inference of disclosure consent from group participation.

The existing Preferences JSON and read-back now distinguish interests from explicitly requested places; only explicit `model_disclosure:true` (missing = false) permits de-identified summary projection, and the protected registry may still redact overlapping private values. Public avoid tags retain their existing visibility; private constraints stay local. A place request's model and provider permissions are separate; both are required for this milestone's external exact-resolution path. Private names must not appear in subsequent tool history or external queries.

Sanitized illustrative boundary diff (same general product goal; synthetic opt-in Culture/control):

```json
{"before":{"authorized_interests":[]},"after":{"authorized_interests":["Culture"]}}
```

Actual historical-path ablation on the identical PG fixture verified initial and brief ToolMessage authorized topic count 0 → 1; public-only 2, private-only 0, mixed two-member 2. Two actual model HTTP turns per control, identical five provider fixture calls, zero private canary disclosures. Fixed broad public provider category batches are identical with/without private or public exclusion constraints; exclusions still enforced locally. Actual wire assertions, not trace interpretation, determine acceptance. The 12-case test captures every model request through HTTP MockTransport and checks two-member private canaries; the focused privacy regressions exercise the separate public/private/mixed paths and provider queries. No real personal inputs retained.

## P0-B: walking limit

`walk_limit.params.scope`: explicit `planned_transfers` or `whole_day`, absent is ambiguous. No automatic downgrade. Shared exact deterministic comparison of distance in meters and daily limit in km; route-specific completeness preserved through the snapshot and published evidence. Use the current direction, endpoints, coordinates, day, local departure/scheduling and mode; stale evidence cannot satisfy the limit. Mixed route partial walking is a lower bound, not complete evidence, and the unknown portion is not zero. Independent no-route and other safety constraints stay active. Manual edits invalidate or retain the relevant current evidence; incomplete new evidence blocks final approval rather than marking an editable edit as verified.

| Applicable evidence | Planned-transfer evaluation |
| --- | --- |
| Complete 500 m with limit 2.37 km | SATISFIED |
| Complete 2,370 m | SATISFIED |
| Complete 2,370.0001 m | VIOLATED |
| Known 3,000 m + another unknown leg | VIOLATED |
| Known 500 m + unknown walking portion | INSUFFICIENT_DATA |
| Mixed transport with trustworthy complete walking breakdown below limit | SATISFIED |
| One activity, no applicable transfer | SATISFIED (no applicable transfer distance, not actual walking = 0) |
| Whole-day or legacy ambiguous, transfer evidence below/equal | INSUFFICIENT_DATA |
| Whole-day or legacy ambiguous, known transfer subtotal over limit | VIOLATED |

Targeted actual PG/worker + validation suite reported **102 passing tests**. Legacy H.3.1 executable characterization now expects final validation to be unverified for ambiguous scope; the historical report is unchanged.

## P0-C: named requests

Existing `Preference.interest_selections` JSON tags detached place requests and API read-back separates them. No migration/new table. Explicit Must Visit produces an identity-verified completion requirement and an authoritative admission check; a similarly named unrelated place does not satisfy it. Preferred places enter the existing candidate eligibility and ranking path, not completion requirements. Duplicate normalized names do not broaden permission. Custom label "Architecture" or even a venue name remains soft. Already booked remains existing protected-commitment semantics.

Example: `{"name":"Synthetic Required Museum","intent":"must_visit","model_disclosure":true,"provider_lookup":true}`; the 12-case fixture resolves its structured Geoapify identity (namespace/provenance/address/coordinates) and publishes it with 1 anchor + 3 optional candidates. Missing/ambiguous/unpermitted mandatory evidence remains unresolved and blocks publication; optional unresolved requests carry a safe disclosure in Next. Legacy generation refuses mandatory requests before provider/model execution (REQUIRED_PLACE_UNVERIFIED); final approval/export requires a current server-owned identity binding (required_place_unverified). Legacy model receives no raw interests; local ranking remains intact. Only privacy-safe diagnostics, not private names or member associations, reach users other than the owner.

## P1-A: bounded candidate alternatives

Same reconstructed Lisbon provider fixtures as H.3.1 (not historical replay):

| Synthetic control | Raw | Unique | Eligible | Strict shortlist (before) | Current shortlist | Potential | Verified | Neutral |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Compound custom / generic museum fixture | 4 | 4 | 4 | 0 | 4 | 4 | 0 | 0 |
| G31 custom counterfactual | 12 | 8 | 8 | 0 | 4 | 4 | 0 | 0 |

Both publish 2 cards in the actual worker path. Neutral alternatives are bounded, distinguish potential recall from certified match coverage, remain nonrequired, and traverse the same eligibility, geographic and hard-exclusion filters. Unknown fixed duration is not usable fallback. A specifically preferred place does not bypass hard exclusion. Empty and sparse insufficient-day controls remain blocked. True negative constraints are not turned into positive match signals.

## P1-B: readiness and progress

The previous worker phase mapper reported finalizing when the model attempted `submit_planner_outcome`, even without a draft. Finalizing now belongs to the authoritative publication state. Existing phase enum unchanged. A recoverable missing skeleton/duration/placement etc. receives structured `DRAFT_NOT_READY` reason, affected references and a bounded next action; the single shared readiness opportunity does not repeat on unchanged state or compete without regard to lifecycle/reserved budget. Existing evidence gaps that cannot be fixed do not manufacture a draft. Clarification, cancellation, safety failure and required unresolved identity are not converted into success.

In the 19-case actual PG Lisbon matrix, first submit → serialized `missing_skeleton` / `submit_skeleton` → valid skeleton produced 2 cards, 3 model attempts, one readiness request. Refusal to repair blocked with no cards. Empty, sparse, unavailable-route, closed and invalid-argument controls stayed blocked; a legitimate clarification remained `needs_clarification` and call-limit with eligible draft remained provisional. **19/19 passed**.

## Reusable 12-case outcome matrix

Run `backend/tests/test_pa05h32_twelve_case_evaluation.py` on disposable PostgreSQL. Uses real Preferences V2, two-member join where applicable, generation worker, scripted model via HTTP MockTransport, typed synthetic provider boundary, independent validation, authoritative publication and final validation. Counts below are synthetic observed requests/operations and cards, not live usage. Plan cases use one fixture day to isolate the behaviors; gap quality and real model choice are not inferred.

| Case | Expected/observed | Shortlist | Anchors | Cards | Model attempts | Route operations | Quality/evidence |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| CHI-01 ordinary 2 members | succeeded | 4 | 0 | 2 | 4 | 1 | Current evidence |
| CHI-02 scoped walking | succeeded | 4 | 0 | 2 | 4 | 1 | 300 m / 1 km, final no walking blocker |
| CHI-03 Must Visit | succeeded | 3 | 1 | 2 | 4 | 1 | Verified anchor scheduled |
| CHI-04 known budget violation | blocked | 0 | 0 | 0 | 1 | 0 | Known 15/visit exceeds 5 ceiling |
| LIS-05 open-ended | succeeded | 4 | 0 | 2 | 4 | 1 | Ordinary control |
| LIS-06 compound custom | succeeded | 2 | 0 | 2 | 4 | 1 | Fallback available, no fabricated coverage |
| LIS-07 empty inventory | blocked | 0 | 0 | 0 | 1 | 0 | No fabricated activities |
| LIS-08 relaxed | succeeded | 4 | 0 | 2 | 4 | 1 | 2 activities/day fixture |
| PAR-09 mixed 2 members | succeeded | 4 | 0 | 2 | 4 | 1 | No private canary in actual model HTTP |
| PAR-10 art-focused | succeeded | 4 | 0 | 2 | 4 | 1 | Synthetic museum/gallery categories |
| PAR-11 unknown opening hours | provisional succeeded | 4 | 0 | 2 | 1 | 1 | Final approval blocked: opening_hours_unverified |
| PAR-12 large gap | succeeded | 4 | 0 | 2 | 4 | 1 | 480 min unexplained gap; quality weakness remains |

**12/12 matched expected admission.** Ten Workspace successes, two safe blocked controls. The PAR-12 gap is not treated as a schedule safety violation or evidence of an acceptable real travel experience; redesign of pacing/idle-time evidence is deferred. Other successful scripted cases have 120 min gaps; route time is included in the gap measurement rather than separately subtracted. No claims on real model personalization or route coverage based on these synthetic cases.

## Remaining boundary and recommendation

Next is the intended feature runtime, not activated by this change. Legacy runtime optional places are not resolved; its pre-existing model context still carries some structured constraint parameters (time/diet/avoid/budget). Next rechecks the authorized brief before model calls and each provider HTTP request. A request already dispatched cannot be withdrawn, and a change can occur between the check and dispatch. Planning-facts drift also fences authoritative publication. Conservative model+provider authorization for exact named retrieval and existing privacy redaction may leave a private requested place unresolved. No semantic PII classifier is introduced.

Do not merge this dependent PR or deploy without Architect review and dependency integration. No live model generation or actual travel HTTP request authorized or executed; paid external usage $0. Future work: consider quality-driven evaluation of selected experiences, durations, gaps and route recovery after committed edits before a separately authorized controlled live run; maintain approval protections and do not activate execution profiles or production defaults.

## Final backend review correction

Soft negative custom interests now lower fallback priority without excluding the only eligible candidate. Such candidates remain neutral or potential, never verified coverage. Explicit preferred places remain eligible subject to hard filters. The focused candidate discovery regression covers a single museum under a soft negative museum interest.

The first final CI run exposed an existing schema-test ordering assumption. PostgreSQL assigns the same transaction timestamp to all three entries; the test now supplies distinct timestamps for its chronological fixture. The isolated schema tests pass. Full CI is rerun on the corrected HEAD.

## Main integration and Architect closeout

The reviewed backend was rebased onto main after #187, #189 and #190 merged. The original #187 and squash commit have identical trees. The reviewed implementation remains recoverable on `codex/pa05h3-2-be-reviewed-ba41145` locally. Frontend serializers are exercised against PostgreSQL in `test_pa05h32_frontend_contract.py`. `test_pa05h32_revocation.py` synchronizes revocation with actual MockTransport requests, verifies no later model or provider HTTP request, and verifies stale publication is rejected. The check and dispatch are not atomic.

The combined PostgreSQL regression run passed 207 tests, including the 12-case evaluation, H.3.1 attribution, walking, PE-10 and final validation. The subsequent projection, revocation and frontend contract run passed 15 tests, including the additional unscheduled-required-place diagnostic. Harness validation and direct-editing, finalization and publication-lifecycle verification passed after restoring the matching local Node dependencies.

The rebase used main `3eb80cb6414fc5b2ddc5ef621e656d5736b10b18`, including #186's offline evaluation evidence. No frontend files were changed by the backend PR. Compared with reviewed HEAD `ba411458b9a67c878c95662ab3d8f1a2b9930653`, the backend changes add current-authorization checks at model and provider boundaries and recheck the run snapshot before reporting blocked outcomes. The [full code CI run](https://github.com/shnnzdx/Cadensy/actions/runs/50686943626) passed before the latest main rebase. The PR runs its change-scoped checks against main.

## Final P1 authorization snapshot correction

The PostgreSQL worker was paused after product projection and before the runtime's initial brief read. The member then changed preferences through the API. With reviewed HEAD `838978ba`, actual MockTransport requests still occurred. The initial guard used the newer brief while the projected request retained the older input. The server now passes the original detached authorized brief directly to the runtime and compares it with the initial read before creating model context or the outbound guard. Mismatch stops with `STALE_INPUT`. No caller fingerprint is accepted and no transaction spans network I/O.

Observed synthetic HTTP counts in the reviewed version, with model and provider counts respectively, were 3/8 for removed Must Visit, 3/8 for removed Preferred Place, 3/6 for revoked provider permission, 3/6 for revoked model permission, 3/8 for removed interest and 3/8 for revoked interest. Removed places appeared in model and provider requests. Removed or revoked interests appeared in model requests. The corrected version sends 0/0 for every changed case and creates no Workspace. The unchanged control publishes successfully. The tests retain the in-flight checks for changes after initialization.
