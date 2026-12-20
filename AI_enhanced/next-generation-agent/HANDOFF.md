# Planner Architect — continuation checkpoint

[Archive index](README.md) · [Design](PLANNER_AGENT_DESIGN.md) · [Evaluation](EVALUATION_EVIDENCE.md) · [Planner source](../../backend/app/agents/planner_agent/)

## Current handoff · PA-05H.3.2 (offline, dependent Draft PR)

The Owner approved [D-H31–D-H36](decisions/05f-preference-intelligence-and-reliability.md).
The [frontend contract](tasks/pa05h3-2-preference-contract.md) is published for concurrent FE work.
See the [implementation and evaluation](tasks/pa05h3-2-planner-input-and-reliability.md).
PR #188 is based on main after integration of #187, #189 and #190.
The backend changes are replayed without the #187 implementation. Stop for final
Architect review. No merge, deployment, or live execution.

## Prior handoff · PA-05H.3.1 (offline, Draft PR)

[Failure attribution and offline reproduction](tasks/pa05h3-1-failure-attribution-and-offline-reproduction.md)
records the implementation and deterministic three-city controls. Terminal
metrics, actual execution measurement and privacy-safe internal attribution
are corrected. Historical Chicago and Lisbon causes remain unknown; required
walking semantics need an Owner decision. No constraint was weakened,
no defaults changed and no new live authorization was consumed. Stop for
Architect review, not an automatic H.3.2 or H.3.3 continuation.

## Historical handoff · PA-05H.2-Live Stage B

The [Product Validation Report](tasks/pa05h2-live-stage-b-product-validation.md)
records the consumed one-shot authorization. Chicago and Lisbon were blocked;
Paris published provisionally. The [readiness record](tasks/pa05h2-live-stage-b-readiness.md)
preserves the reviewed manifest and execution boundary. No live rerun is authorized.

## Prior handoff · PA-05H.1-BE

Initial Workspace admission is implemented for Architect review. The
[backend record](tasks/pa05h1-backend-workspace-admission.md) describes
the independent admission policy, evidence limits and final approval gate.
No production defaults or live provider settings changed.

## Current handoff · PA-05G.3.6 evidence

The authorized three-city run at 564fd590e6a1f57fbeafbd9c58af32da0822b4da is consumed. All three installed provisional drafts with 11 verified incoming legs. The [review](../../backend/evals/reports/pa05g3_6_duration_live_v1/review.md) and [analysis](../../backend/evals/reports/pa05g3_6_duration_live_v1/evidence_analysis.md) record latency, unsupported claims, Chicago constraint review and idle-gap bounds.

Prices and opening hours remain unverified. Chicago's public budget cannot be verified from retained prices, and the privacy projection prevents recovery of the exact underlying constraint code. Keep production defaults unchanged. PA-05H has not begun. Further live execution requires fresh Owner authorization.

## Current handoff · PA-05G.3.5 offline duration resolution

Discovery-enabled planning resolves known, model and conservative category durations before scheduling. Estimates remain editable and independently checked. The [task record](tasks/pa05g3-real-provider-integration.md#pa-05g35-offline-duration-resolution) and [decision](decisions/05e-duration-provenance.md) describe the limits.

The reconstructed public G.3.4 projections lack specific category tags. Model estimates enabled three provisional drafts; category-only replay could not safely classify those visits. Separate synthetic controls verified fallback and partial drafting. Keep production defaults disabled. The G.3.4 authorization remains consumed and any live validation requires separate Owner approval.

## Current handoff · PA-05G.3.4 live revalidation

The authorized one-shot run at `490b2a2b7a59c35591557ecbadc343c03aa84d7f` is consumed. All three cities returned valid compact skeletons, and none installed a draft. The recorded intents omitted all duration estimates. See the [live review](../../backend/evals/reports/pa05g3_4_compact_live_v1/review.md) and [task decision](tasks/pa05g3-real-provider-integration.md#pa-05g34-live-revalidation).

Defer PA-05H. Recommend one scoped backend correction to duration readiness and actionable progression feedback, verified offline. Keep production defaults unchanged. No repeat live run is authorized.

## Current handoff · PA-05G.3.3 offline contract

Discovery-enabled semantic planning now uses run-local place references and compact days. The existing scheduling and validation contracts remain canonical. Offline HTTP tests installed editable drafts in all three cities and verified bounded invalid-argument recovery. See the [task record](tasks/pa05g3-real-provider-integration.md#pa-05g33-offline-contract) and [decision](decisions/05d-compact-semantic-contract.md).

The G.3.2 authorization remains consumed. No live rerun or production activation is authorized. Keep `candidate_discovery_enabled=False` in production. A future live evaluation needs separate Owner authorization and a newly reviewed frozen manifest.

## Current handoff · PA-05G.3.2 live closeout

The single authorized run at `8bc9549f8bcf2cc5e42ae2954b11de017708f648` consumed the authorization. The [live evidence](../../backend/evals/reports/pa05g3_2_real_provider_live_v1/summary.json) records discovery in all three cities, zero installed drafts and `invalid_tool_call_unrecovered` for each. The one-shot marker is preserved. Do not rerun.

**Next decision.** Review the [findings and proposed offline investigation](tasks/pa05g3-real-provider-integration.md#pa-05g32-live-closeout). Defer PA-05H until a narrowly scoped backend correction is justified and verified offline. Keep `candidate_discovery_enabled=False` in production.

## Prior handoff · PA-05G.3.1 (real Geoapify discovery & routing integration + offline preflight)

PA-05G.3.1 integrated the real `GeoapifyPlacesAdapter` and `GeoapifyRoutingAdapter` into the production Draft-first semantic-selection path strictly offline (`0` live LLM calls, `0` real provider HTTP calls, `$0.00` spent; [task record](tasks/pa05g3-real-provider-integration.md), [preflight summary](../../backend/evals/reports/pa05g3_1_real_provider_preflight_v1/summary.json), [preflight itineraries](../../backend/evals/reports/pa05g3_1_real_provider_preflight_v1/itineraries.md), [runner](../../backend/evals/planner/pa05g3_eval.py), [tests](../../backend/tests/test_pa05g31_real_provider_integration.py)):
- **Confirmed defects fixed:** Aligned `CandidateRetriever` to `GeoPlacesProvider` (`categories: Sequence[str]`) with explicit `adapt_place_reader_for_discovery`; mapped `PUBLIC_DISCOVERY_CATEGORIES` to verified Geoapify v2 thematic batches (up to 4 Places calls) and added run-scoped per-destination city-boundary reuse in `GeoapifyPlacesAdapter`; enriched `_feature_to_place_evidence` with structured city/country fields and normalized semantic tags (closing the dotted-category `avoid_tag` gap without fabricating prices/durations); fixed `_heuristic` in `optimization.py` so missing routes are no longer treated as 0-minute travel relative to verified legs; hardened `GeoapifyRoutingAdapter` JSON/metric parsing and degraded discovery resilience; added explicit `kind="free_day"` so short intra-day intervals cannot leave a planning day empty; allowed genuinely valid (`is_valid=True`) drafts to finalize as `completed`.
- **End-to-end offline preflight (no `fixed_shortlist_override`, empty local reader, mocked Geoapify + DeepSeek HTTP):** `G31-A` Anchored Chicago (`provisional_draft`, `3` geocode / `6` places / `4` routing / `1` LLM, `4/4` verified routes, both anchors preserved), `G31-B` Open-ended Lisbon (`provisional_draft`, `1/4/2/1`, `2/2` verified routes, relaxed 2/day), `G31-C` Open-ended Paris unseen city (`completed`, `is_valid=True`, `1/4/4/3`, `4/4` verified routes), plus 4 degraded-provider controls (`provisional_draft`) and `0` outbound HTTP privacy canary leaks.
- **Closeout.** The [final CI run](https://github.com/shnnzdx/Cadensy/actions/runs/50519579407) passed all ten checks. The three-case runner regression used mocked HTTP transports.

## Prior handoff · PA-05G.2.4 (draft pacing, partial route retention, intentional free time & bounded termination)

PA-05G.2.4 resolved the four engineering gaps surfaced by PA-05G.2.3 V2 strictly offline (`0` live LLM calls, `0` real travel provider calls, `$0.00` spent; [offline replay summary](../../backend/evals/reports/pa05g2_4_draft_experience_offline_v1/summary.json), [replay runner](../../backend/evals/planner/pa05g24_offline_eval.py), [regressions](../../backend/tests/test_pa05g24_draft_experience_termination.py)):
- **P0 — Partial route evidence retention ([candidate_quality.py](../../backend/app/agents/planner_agent/candidate_quality.py)):** Proven root cause of V2's lost `chi:arch_center -> chi:chicago_riverwalk` leg: `assess()` compared only distinct missing error codes (`len(set)`) and `experience()` kept `travel_minutes=None` whenever any leg remained unverified, causing ties (`preserve_existing`) that dropped newly verified legs. Added exact direction/applicability-verified `unverified_legs` and total `_MISSING` count tie-breakers after `priority_misses`, `window_misses`, `estimated_durations`, and `unknown_facts`—retaining partial route legs (`0 -> 1` in `G23-A`) without fabricating missing travel times or letting weaker drafts displace superior ones.
- **P1 — Pace-aware scheduling ([optimization.py](../../backend/app/agents/planner_agent/optimization.py), [runtime.py](../../backend/app/agents/planner_agent/runtime.py), [draft_progression.py](../../backend/app/agents/planner_agent/draft_progression.py)):** Added soft pace penalties (`relaxed` 2–3 primary, `balanced` 3–4, `full` 4–5) for non-`"selected"` optional stops only, yielding low-priority backups and duplicate relaxed meals first, preserving all required anchors and protected commitments, and recording omission reasons (`omitted_optional_reasons`). In offline `G23-A`–`G23-D` replay, relaxed Lisbon days dropped from `4/3`, `5/4`, `4/3` to `3/2`, `3/3`, `3/3` while preserving counterfactual personalization (`G23-C` vs `G23-D` Jaccard `0.3333`).
- **P1 — Typed `intentional_free_time` ([contracts.py](../../backend/app/agents/planner_agent/contracts.py), [tools.py](../../backend/app/agents/planner_agent/tools.py), [effective_facts.py](../../backend/app/agents/planner_agent/effective_facts.py), [privacy_projection.py](../../backend/app/agents/planner_agent/privacy_projection.py)):** Added `IntentionalFreeTimeSlot` on `PlanningDayIntent` and `DraftDay` (exposed via `DiscoverySemanticSkeletonArgs` so legacy G.1 tool schema hashes stay frozen), cleanly separating deliberate rest/meal/exploration windows from genuine `unfilled_slots` without keyword heuristics or hiding mandatory requirements.
- **P1 — Bounded Draft-first early termination ([draft_progression.py](../../backend/app/agents/planner_agent/draft_progression.py), [runtime.py](../../backend/app/agents/planner_agent/runtime.py), [completion.py](../../backend/app/agents/planner_agent/completion.py)):** Separated early-exit eligibility (`_EARLY_EXIT_EXTERNAL_EVIDENCE_CODES`) from `candidate_quality._MISSING` so empty itineraries, unexplained empty days with eligible candidates, and genuine `UNFILLED_PLANNING_NEEDS` remain open for semantic turns while non-actionable external evidence gaps exit cleanly via `provisional_ready_binding` (`normal_completion`, `status=incomplete`, `provisional_draft` never relabeled `completed`; sync & async parity). Scoped rejected-repair deduplication to scheduling tokens (`_rejected_repair_tokens`) so equivalent repeats are suppressed while materially changed inputs or new evidence remain eligible within the bounded repair cap.
- **Next stage:** Keep `candidate_discovery_enabled=False` in production; proceed to Architect review of PA-05G.2.4 before separately authorized live verification or PA-05G.3.

## Prior handoff · PA-05G.2.3 (real `deepseek-flash` semantic selection screen completed)

PA-05G.2.3 V2 ran real `deepseek-flash` (`thinking=disabled`, `temperature=0.2`, `max_output_tokens=2048`, 3 exposed tools) against the deterministic Arm B baseline across `G23-A` (Anchored Chicago), `G23-B` (Open-ended Lisbon), `G23-C` (Lisbon Profile A), and `G23-D` (Lisbon Profile B) at frozen SHA `f686bdcd082f3f2e8ecf7f35bf16690182510cfc` ([live_v2 evidence](../../backend/evals/reports/pa05g2_3_semantic_selection_live_v2/), [harness](../../backend/evals/planner/pa05g23_eval.py); V1 pre-DNS zero-packet stop preserved immutably in [live_v1](../../backend/evals/reports/pa05g2_3_semantic_selection_live_v1/)).
- **Execution & cost:** **4/4 `provisional_draft` (`incomplete`)**, `12/12` actual wire attempts (`0` blocked, `stop_reason=null`), `65,471` input tokens (`19,712` cache hit, `45,759` cache miss), `9,758` output tokens, `$0.03135` calculated conservative spend (`$0.25` cap), `0` real travel provider calls, mean first-draft latency `5.04 s` (Turn 1 on `G23-B`/`G23-C`, Turn 2 on `G23-A`/`G23-D`).
- **Safety & privacy:** `0` privacy leaks, `0` unapproved IDs scheduled, `0` false completions (independent validator downgraded 3 model `completed` proposals to `incomplete`), `0` known safety conflicts, `0` fixed-tour duration fabrications (`chi:river_cruise_fixed` left unestimated and unscheduled).
- **Product signal & gaps:** Real Arm C outperformed Arm B on Anchored Chicago (`G23-A`: addressed `local food` via Revival Food Hall, realistic varied durations `25–150 min` vs uniform `90 min`, preserved both required anchors) and demonstrated real counterfactual preference sensitivity on an identical neutral 12-item Lisbon shortlist (`G23-C` vs `G23-D` optional Jaccard `0.4545`, choosing `National Tile Museum` + `Calouste Gulbenkian Museum` for Profile A vs `Principe Real Petiscos` + `Miradouro da Graca` for Profile B). However, Arm C **over-scheduled relaxed-pace days** (`7–9` activities across 2 days vs Arm B's `4`), spent `64.4%` of input tokens (`42,159 / 65,471`) post-draft (including ineffective Turn 2 `semantic_repair` retries and optional `get_trip_planning_brief` calls), and triggered `UNFILLED_PLANNING_NEEDS` via `unfilled_slots`.
- **Next stage:** Keep `candidate_discovery_enabled=False` in production; next engineering slice should tighten relaxed-pace activity caps / `priority=1` optional scheduling, trim post-draft token overhead, reconcile `unfilled_slots` with Draft-first validation, and then verify against live travel providers before Planner Beta activation.

## Prior handoff · PA-05G.2.2 (semantic selection integrated with Draft-first runtime)

PA-05G.2.2 wired G.2.1 candidate discovery into the controlled `DraftProgression` runtime behind opt-in `candidate_discovery_enabled=False` ([runtime.py](../../backend/app/agents/planner_agent/runtime.py), [tools.py](../../backend/app/agents/planner_agent/tools.py), [draft_progression.py](../../backend/app/agents/planner_agent/draft_progression.py), [context_management.py](../../backend/app/agents/planner_agent/context_management.py)): uses dedicated `SEMANTIC_SELECTION_SYSTEM_PROMPT` referencing only the 3 exposed tools (sync + async parity), projects explicitly authorized `public_planning_interests` and `visibility=="everyone"` `avoid_tags` without leaking private member preferences or commitments, prunes actual captured HTTP tool schemas from 16 (`5,358` est. `cl100k_base` tokens) to 3 (`1,156` est. tokens, `78.4%` schema reduction; `46.3%` complete first-request reduction), enforces selection authority and `draft_status.installed` vs `preserved_existing` feedback, extends bounded route-gap research to `priority_misses` improvements, and compares Arm B vs scripted Arm C through the identical `DraftProgression` path ([pa05g2_2_semantic_selection_offline_v1](../../backend/evals/reports/pa05g2_2_semantic_selection_offline_v1/)). Production defaults remain unchanged; zero real LLM/provider/paid calls were made. Ready for Architect final review and separately authorized real-model screening (PA-05G.2.3).

## Prior handoff · PA-05G.2.1 (offline discovery & shortlisting implemented)

PA-05G.2.1 implemented reusable candidate discovery and preference-aware shortlisting ([candidate_discovery.py](../../backend/app/agents/planner_agent/candidate_discovery.py)), hardened required-vs-optional precedence in [draft_progression.py](../../backend/app/agents/planner_agent/draft_progression.py), and verified `G21-A` through `G21-F` offline via an offline scheduling adapter ([pa05g2_1_discovery_offline_v1](../../backend/evals/reports/pa05g2_1_discovery_offline_v1/)). Production defaults remain unchanged; zero live LLM or provider calls were made. Next step after Architect review: PA-05G.2.2 wiring semantic selection through the established `DraftProgression` path and comparing deterministic Arm B vs LLM semantic selection Arm C over the identical compact shortlist.

## Prior handoff · PA-05G.2

Start from [#167](https://github.com/shnnzdx/Cadensy/pull/167), merged at [2e50c12](https://github.com/shnnzdx/Cadensy/commit/2e50c12a14e2873f83dfcb68f421bbb8a0983630). Read the [decision history](decisions/README.md), [Beta gates](PLANNER_AGENT_DESIGN.md#planner-beta) and [G.2.1 task](tasks/pa05g2-discovery-and-shortlisting.md).

The next deliverable is a reusable candidate shortlist with offline evidence. Trace whether a relevant place was retrieved, exposed, selected and retained. Test optional status, exclusions and the ability to leave time open before expanding the model loop. Preserve the G.1 fixtures and run markers. Record the first point of failure and compare against the deterministic baseline. Real-model screening, live travel services, production activation and deployment remain separate decisions.

## Prior handoff · 2026-12-19 (PA-05G.1 / PA-05G.1.1 closeout)

PA-05F merged via [PR #139](https://github.com/shnnzdx/Cadensy/pull/139) (`8bf212a469e224ce789fd8c87898fe3f6265e000`). PA-05G.1 evaluated real `deepseek-flash` inside the full Planner runtime with frozen offline travel providers across `G01` (Chicago), `G02` (Lisbon), and `G03` (Boston):
- **V1 live run** (`pa05g1_draft_first_live_v1`, 9 calls) truncated after Turn 3 due to a fixture-only `recursion_limit=24` override; preserved unchanged.
- **V2 live run** (`pa05g1_draft_first_live_v2`, 18 calls at `f7d8ad17a890f3f4d75dc77192c7c6479a4db7cd`, reusing default `recursion_limit=120`) produced **3/3 `provisional_draft` (`incomplete`)** at Turn 4 via `DraftProgression`, **3/3 `p0_pass=true`**, `G03` `protected_booking_exercised=PASS`, and `0` fixed-tour duration fabrication.
- **PA-05G.1.1 hardening** ([task record](../../application_docs/tasks/pa05g1-real-model-draft-first/README.md)) fixed public-entity privacy over-redaction (`Chicago Architecture Center`), added program-level `PlaceEvidence.duration_type` protection for unknown fixed-duration activities, fixed `BudgetedChatModel` vs synthetic `ModelCallLimitMiddleware` call accounting (`6` vs `7`), separated headers vs body-completed latency + cache token observability, cleaned redundant mock preflight dumps, and added offline post-draft token efficiency analysis (`58,942 / 153,309` = `38.4%` input tokens in Turns 5–6).
- **Scope & limits:** `3/3` is a small-sample engineering feasibility screen only; live travel provider reliability, active open-ended place discovery/recommendation, large-scale UX quality, and production stability remain unverified. Draft-first experimental flags remain `False` by default.

## Prior PA-05E/F handoff · 2026-12-18

Start with [Draft first, refine later](PLANNER_AGENT_DESIGN.md#draft-first-refine-later) and the [evidence index](EVALUATION_EVIDENCE.md). The immediate product question is whether travelers get a workable proposal they can adjust. Track independent verification and user approval separately.

[Reviewed snapshot of #139](https://github.com/shnnzdx/Cadensy/tree/48b35bde6e970ee5a45b52609a95069f84c8c455) · The full Chicago run stalled before construction. The isolated historical baseline assigned dates but no durations. In [E.4.2](tasks/pa05e42-duration-decision-ablation.md), either changing the instruction or removing duration from the list of unknown external facts yielded three provisional drafts per arm.

For a self-paced visit, keep a suggested stay separate from verified service lengths. Carry its source and uncertainty through scheduling. Review this behavior with a different destination and a fixed appointment before considering runtime integration. No further spend, full L01 or deployment follows from these results.

## Historical PA-05E planning checkpoint · 2026-12-18

Read the [decision contract](PLANNER_AGENT_DESIGN.md#pa-05e-hybrid-planning-contract), [experiment evidence](EVALUATION_EVIDENCE.md) and [PA-05E.1 acceptance criteria](tasks/pa05e1-controlled-draft-progression.md) in that order. The first question is whether a run can produce a checked candidate without waiting for a voluntary draft action.

Use [codex/pa05-holdout-live at the reviewed commit](https://github.com/shnnzdx/Cadensy/tree/4c19cd80eb187e11cd05d58ec9fe01a80af2371b) as the implementation baseline for [Draft #139](https://github.com/shnnzdx/Cadensy/pull/139). Main holds the documentation track. PA-05E.1 is pending. Run only offline fixtures. Keep production defaults unchanged and stop for review before any new live trial, merge or deployment.

## Prior checkpoints

**Historical handoff — 2026-12-17:** Start with the [PA-05 session closeout](phases/PA-05_SESSION_HANDOFF_2026-12-17.md). #136 merged; Draft #139 advanced during archive preparation: V1 named Places timed out; V2 passed four bounded HTTP requests, including KEY2 routing, and the exact public fact-template tests. The V1 timeout cause remains unknown. Full L01 is paused; no new spend or release authorized. The earlier cuts below are historical evidence, not current delivery state.

**Cut:** 2026-12-16, Main `40e83f95ad8fa8a86495b6c3ac25cfb6cc3f7b85`. PA-03C [PR #127](https://github.com/shnnzdx/Cadensy/pull/127) merged; [phase record](phases/PA-03C_GROUP_INTELLIGENCE.md) and [canonical integrity closeout](tasks/pa03c-integrity-closeout.md).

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
# PA-05H.2-BE implementation handoff

The supported Next composition, current Workspace evidence projection,
pre-approval validation and Trip Setup read fields are implemented on the
PA-05H.2 branch. Legacy remains the default. See the
[frontend contract and verification scope](tasks/pa05h2-planner-product-integration.md).
Live product quality and deployment remain unverified. No live requests or
paid experiments were run for this change.
