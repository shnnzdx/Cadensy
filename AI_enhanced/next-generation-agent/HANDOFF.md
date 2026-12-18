# Planner Architect — continuation checkpoint

[Archive index](README.md) · [Design](PLANNER_AGENT_DESIGN.md) · [Evaluation](EVALUATION_EVIDENCE.md) · [Planner source](../../backend/app/agents/planner_agent/)

**Cut:** 2026-12-16, Main `40e83f95ad8fa8a86495b6c3ac25cfb6cc3f7b85`. PA-03C [PR #127](https://github.com/shnnzdx/Cadensy/pull/127) merged; [phase record](phases/PA-03C_GROUP_INTELLIGENCE.md) and [canonical integrity closeout](../../application_docs/tasks/pa03c-integrity-closeout.md).

## Role and working rules

Continue Planner Architect: translate Owner choices and research into bounded architecture, implementation review, evaluation and phase closeout. Teacher and Researcher are separate learning/research roles; Owner retains consequential decision and delivery authority. Historical combined advisor role preserved in Phase 00. Distinguish product Agent Harness, coding-agent Engineering Harness and Evaluation Harness. CW and Chat are separate tracks; coordinate shared seams. No deployment, spending, merge or unrelated refactor without separate authorization.

## Historical checkpoint before PA-03D

D01–D10, B01–B05 and C01–C05 remain approved historical decisions. Start from existing Skeleton, Candidate Decisions, effective facts, input fingerprint, current Draft, optimization diagnostics, server-only Group Analysis, protected commitments and Independent Validator findings. Local-first bounded adaptive repair is the direction, not an implemented or approved detailed design. Recheck current Main and open PRs. Preserve authorization, privacy-minimized projection, deadlines/budgets, protected commitments, authoritative Plan boundary, explicit unknown evidence and independent validation. Recompute after changes; reject stale results. Do not lower constraints, change frozen grader or relabel incomplete outcomes.

Research inputs: S03/K01/K03/H01 offline failures; R02 planning-progress gap; no observed live summarization/invalid-tool recovery in Pilot 03; no demonstrated group fairness advantage or satisfaction metric; subgroup scheduling and PA-04 product integration remain future work. Do not restart settled phases or treat dated local checkpoints as current Main.

This handoff does not authorize PA-03D implementation, Pilot 04, paid calls, deployment or merge. The exact original conversation is not fully recoverable from repository documentation; consult the Owner if a consequential decision is not recorded.

## PA-03D architect closeout

The [phase record](phases/PA-03D_ADAPTIVE_REPAIR.md) records integrity fixes and clean-code evaluation at `57acd031e5d09834987283e2744199a476646cc3`. Draft [PR #130](https://github.com/shnnzdx/Cadensy/pull/130) awaits Architect Final Review. S03 is a mandatory PA-04 acceptance gate. Before enabling product success, repair the fact/completion contract or demonstrate reliable blocking of the insufficiently verified result. PA-04 requires Owner authorization. No product integration, merge, deployment or paid experiment has been performed.

## PA-04A local review checkpoint

PA-03D subsequently merged at `de1887d780202765b701dcf0263bdc6b48439d60` through PR #130. PA-04A adds completion checks and a read-only product preview. See the [phase record](phases/PA-04A_PRODUCT_CONTRACT.md) for remaining decisions and evidence. PA-04B publication requires fresh authorization and an atomic revision fence. PA-04C should reuse lifecycle and idempotency seams after authorization. Neither phase is implemented. Await Architect Review.

## PA-04A Architect closeout

FIX-01–03 now bind completion to current effective facts and validated candidate content, and expose safe requirement feedback. The [phase record](phases/PA-04A_PRODUCT_CONTRACT.md) documents the offline result, registry authentication blocker and outstanding product decisions. Await Architect Final Review. PA-04B remains unimplemented and requires separate authorization.

The [final verification](phases/PA-04A_PRODUCT_CONTRACT.md#final-verification) records 1,383 local backend passes and the recurring registry authentication blocker in CI at `9314c5a3dfb3663433e5a6454c4de5adf5caed36`.

## PA-04B completed — continuation checkpoint

PA-04B completed and [PR #132](https://github.com/shnnzdx/Cadensy/pull/132) merged into Main at `927e5e8c41e1525303e2e7e66283b4288ef28985`. The reviewed head was `c62a447fa8124b8f43269496f58c5e7eac4d7e89`. [Final PR CI](https://github.com/shnnzdx/Cadensy/actions/runs/49957550046) passed all six jobs. [Merge CI](https://github.com/shnnzdx/Cadensy/actions/runs/49962472583) passed all six jobs on the Main merge commit, including both image proofs. The [phase record](phases/PA-04B_PRODUCT_INTEGRATION.md) documents publication fencing, persisted evidence, safe disclosures and multi-activity tests. PA-04C may reuse the read, execution and commit boundaries after separate Owner authorization. No PA-04C implementation or deployment is authorized by this closeout.

## PA-04C targeted closeout

Draft [PR #134](https://github.com/shnnzdx/Cadensy/pull/134) contains FIX-01–04 and awaits Architect Final Review. The [phase record](phases/PA-04C_GENERATION_LIFECYCLE.md) records admission and recovery, response fencing, safe disclosures and actual dispatcher evidence. Clean evaluation SHA is 1d4d82fb814bb07e3d62fca845b5d90127d4edf9. Backend 1,448 passed with zero JUnit skips. Frontend 355 passed with one opt-in browser test passed separately. The [PR checks](https://github.com/shnnzdx/Cadensy/pull/134/checks) own the current CI result. PA-04D requires separate Owner authorization. No merge, deployment or paid evaluation was performed.


## PA-04C final disclosure closeout

FIX-05 separates lifecycle versions from current authorization projections. Successful publication rechecks the organizer's current preference-submission disclosure. The workspace notice follows the latest projection. [Draft PR #134](https://github.com/shnnzdx/Cadensy/pull/134) remains open for Architect Final Review. See the [phase record](phases/PA-04C_GENERATION_LIFECYCLE.md) for verification and [PR checks](https://github.com/shnnzdx/Cadensy/pull/134/checks) for final CI. PA-04D remains separately authorized.

## PA-04D local review

PA-04C merged through [#134](https://github.com/shnnzdx/Cadensy/pull/134) at `c46b9f31411aa509da4f984dd8ed6b1642399562`. [Main CI](https://github.com/shnnzdx/Cadensy/actions/runs/50086162489) passed six jobs. The [PA-04D record](phases/PA-04D_PRODUCT_ACCEPTANCE.md) describes controlled product acceptance, targeted repairs and limits. Await Architect Review. PA-05 requires separate authorization. No production activation, live evaluation or Legacy retirement occurred.

## PA-04D Architect final approval

Architect approved [#135](https://github.com/shnnzdx/Cadensy/pull/135) at `d05ae7e94062a52785a3d998854191529973b987`. [Final CI](https://github.com/shnnzdx/Cadensy/actions/runs/50110417213) passed six jobs. The PR is ready for Owner merge. After merge, record the actual merge commit and Main CI in the existing phase records. PA-04 then closes as COMPLETE — Controlled Product Engineering & Acceptance. PA-05 awaits Owner and Architect research and architecture discussion. No paid evaluation, live provider experiment, production activation, deployment or Legacy deletion is authorized.

## PA-05A local evaluation preparation

PA-04D merged at `6977435f769df1781776a34e0996b492ed672060`; [Main CI](https://github.com/shnnzdx/Cadensy/actions/runs/50122387504) passed six jobs. PA-04 is COMPLETE — Controlled Product Engineering & Acceptance. The previous approval checkpoint is retained above.

The [PA-05A record](phases/PA-05A_REAL_WORLD_EVALUATION.md) documents the zero-paid Pilot 04 plan and live evaluation limits. Await Owner authorization before any paid call. Live execution remains disabled pending independent fact review. No production activation or deployment was performed.

## PA-05A Pilot 04 closeout

The Owner authorized one $1.00 controlled pilot. The [report](../../backend/evals/reports/pa05a_pilot04_controlled_v1/) binds code `b0320b9c695de51eefcbb0952f0993eb1c25a6d5`. S03, P02 and R02 all reached the main-call cap with 0/3 full plans. The [phase record](phases/PA-05A_REAL_WORLD_EVALUATION.md) records the evidence, cost estimates and hypotheses for Architect review. No rerun, optimization, Live evaluation, deployment or merge was performed.

## PA-05B/C local closeout

The local branch `codex/pa05bc-targeted-execution` builds on the unmerged #136 head. The [phase record](phases/PA-05A_REAL_WORLD_EVALUATION.md) documents the typed tool protocol, explicit model-note reconciliation, versioned scenarios and Pilot 05 dry run. The original 16-case offline run remains 10/16. No paid Pilot 05, Live run or push is authorized. Wait for Owner authorization and review #136's merge status before future delivery.

Pilot 05 Control and Treatment completed once under Owner's .00 authorization. Both scored 0/3 full plans. See [Pilot 05 comparison](phases/PA-05A_REAL_WORLD_EVALUATION.md#pa-05bc--pilot-05-comparative-evaluation) and the two report directories. No further paid run or Runtime optimization is authorized.

Draft reliability and guarded completion are prepared for Architect Review. Pilot 06 is dry-run only. See the [phase evidence](phases/PA-05A_REAL_WORLD_EVALUATION.md#pa-05bc--draft-reliability-and-completion-efficiency). No paid run is authorized.

Pilot 06 stopped at S03 report assembly after a null activity-count error. P02 and R02 were not launched. See the [incident record](../../backend/evals/reports/pa05bc_pilot06_controlled_v1/). No paid retry was made.

The [evaluation reliability hotfix](phases/PA-05A_REAL_WORLD_EVALUATION.md#pa-05--evaluation-reliability-hotfix) adds null-safe measurement and per-case checkpoints before grading. Scripted fault injection and offline replay passed. S03 evidence remains unavailable. P02/R02 have a zero-paid dry run only and require fresh Owner authorization for any execution.

The authorized [Pilot 06 continuation](../../backend/evals/reports/pa05bc_pilot06_remaining_v1/) completed P02 and R02 once. P02 passed and R02 exhausted its budget with unfilled planning needs. See the [phase record](phases/PA-05A_REAL_WORLD_EVALUATION.md#pilot-06-continuation) for the scoped comparison. S03 remains unknown. Await Architect Review before further experiments.

Architect accepted reviewed HEAD `011df515d934f6d1bab9c486fcc5512a255381f8`. The [push CI](https://github.com/shnnzdx/Cadensy/actions/runs/50169759867) passed, and the [PR CI](https://github.com/shnnzdx/Cadensy/actions/runs/50169770079) backend check was still running at review. Await Owner merge of [#136](https://github.com/shnnzdx/Cadensy/pull/136) before starting Holdout and Live readiness from latest Main.

PR #136 merged at `1e5cedebc6fa6ad47a371ddb651d8ac13f8b3e22` and [Main CI](https://github.com/shnnzdx/Cadensy/actions/runs/50173393792) passed. [Holdout and Live readiness](phases/PA-05A_REAL_WORLD_EVALUATION.md#pa-05--holdout-and-live-readiness) is prepared. H01 needs constraint review in the scripted check, while H02 and H03 passed. L01 requires dated independent source review and separate Owner authorization before any paid calls.

## PA-05 — Holdout and Live final preflight

[Final preflight](phases/PA-05A_REAL_WORLD_EVALUATION.md#pa-05--holdout-and-live-final-preflight) records H01 as blocked by missing runtime transport cost evidence, with H02/H03 selected for a two-case dry run. L01 official-source review and conditional cost estimates are recorded there. All 51 PA-05 tests and pip check passed without paid calls. Separate Owner authorization and date-specific review remain required.

## PA-05 — Pilot 07 controlled Holdout

[Pilot 07](../../backend/evals/reports/pa05_pilot07_holdout_v1/) completed H02 and H03 once each under the Owner's USD 0.50 authorization. Both passed, with 17 main attempts, 12 frozen requests and estimated model cost of USD 0.009185–0.018371. H01 remains blocked and L01 was not run. See the [phase analysis](phases/PA-05A_REAL_WORLD_EVALUATION.md#pa-05--pilot-07-controlled-holdout-results). Await Architect review.

## PA-05 — L01 dual-key preflight

L01's isolated configuration now supports separate Geoapify place and routing keys. The [phase record](phases/PA-05A_REAL_WORLD_EVALUATION.md#pa-05--l01-geoapify-key-configuration) records zero-paid checks and the remaining account-quota blocker. No live evaluation was executed.

## PA-05 — L01 live evaluation complete

[L01](../../backend/evals/reports/pa05_live_l01_chicago_v1/) ran once and returned incomplete without a draft. Independent factual accuracy and budget compliance remain unknown. The [case review](../../backend/evals/reports/pa05_live_l01_chicago_v1/failure_analysis.md) records source checks, usage and limitations. No additional live trial, merge or deployment occurred. Await Architect review.

## PA-05 — L01 live retest

The [authorized retest](../../backend/evals/reports/pa05_live_l01_chicago_v2/) returned incomplete with no draft. The isolated evaluation uses KEY1 for places, KEY2 for routing and KEY0 for bounded fallback. No routes or fallbacks occurred. See the [case review](../../backend/evals/reports/pa05_live_l01_chicago_v2/failure_analysis.md). No further trial was run.

## PA-05 — Research pipeline closeout

Full L01 evaluation is paused. The [phase record](phases/PA-05A_REAL_WORLD_EVALUATION.md#pa-05--research-pipeline-closeout) documents the deterministic fixes, zero-paid regression evidence and proposed minimal live probe. No probe or full live evaluation was executed. Await Architect review and separate Owner authorization for any provider calls.

## PA-05 — Provider probe blocked

The [probe preflight](../../backend/evals/reports/pa05_provider_probe_preflight_v1/) found a public fact-query false positive and unverified Geoapify remaining quota. No live requests were made. Review the finding and obtain redacted quota evidence before the authorized probe can proceed.

## PA-05 — Minimal live provider probe result

The Owner confirmed quota for the authorized probe. The [result](../../backend/evals/reports/pa05_provider_probe_live_v1/analysis.md) records six HTTP requests, no LLM calls, successful geocoding and Search/Fetch, and two Places timeouts. Details did not run. Routing remained blocked, and KEY2 was not verified. The public fact-query filter finding remains open. Await Architect review.

## PA-05 — Provider Probe V2

The [V2 evidence](../../backend/evals/reports/pa05_provider_probe_v2/analysis.md) records four authorized HTTP 200 responses, zero LLM calls, two resolved public entities, five Places features and a valid KEY2 route. The V1 named Places timeout cause remains OPEN. Public fact-template privacy checks and 55 targeted tests passed. No full L01 was run. Await Architect review.

## PA-05B — Exact entity resolution

The [offline implementation record](phases/PA-05B_EXACT_ENTITY_RESOLUTION.md) describes the explicitly selectable forward lookup, strict identity verification and regression evidence. Production remains on the existing path. Await Architect acceptance and separate Owner authorization for any live experiment.


## PA-05C — Live verification

[The bounded run](../../backend/evals/reports/pa05c_exact_lookup_live_v1/analysis.md)
returned PARTIAL. Three identities and the Chicago route passed. MoMA's
saturated response blocked New York routing. No further live execution or
full L01 is authorized. Await Architect review.

## PA-05C.1 and PA-05D

The [current records](../../application_docs/tasks/planner-pa05c1-pa05d/README.md) separate the offline provider experiment from the single authorized Chicago L01 evaluation. The experiment remains isolated. L01 ended incomplete at the main model call limit. Await Architect review.

## PA-05D.1 — Offline planning reliability

The [task record](../../application_docs/tasks/planner-pa05d1/README.md) documents the confirmed budget-starvation mechanism, the synthetic comparison and opt-in runtime selection. Required public entities are resolved before discovery. The final three decisions are protected from new research. Production defaults and completion checks remain unchanged. Await Architect acceptance before any separately authorized live evaluation.
