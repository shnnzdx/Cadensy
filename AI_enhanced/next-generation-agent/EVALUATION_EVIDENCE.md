# Planner evaluation evidence index

[Current handoff](HANDOFF.md) · [Task index](tasks/README.md)

## What the results establish

| Evaluation | Denominator and observed result | Limit |
| --- | --- | --- |
| [G.3.2 → G.3.4 → G.3.6](tasks/pa05g3-real-provider-integration.md) | Live provisional drafts per three cities went from 0 to 0 to 3. G.3.4 had three valid skeletons. | Output caps in G.3.2 support a truncation hypothesis. The exact failure was never recovered. |
| [H.2 Stage B](tasks/pa05h2-live-stage-b-product-validation.md) | Chicago blocked in 36.10 s, Lisbon blocked in 22.45 s, Paris provisional in 37.16 s. One Workspace and zero accepted journeys out of three. | Earlier product build. A generic block code cannot identify the failed check. |
| [H.3.1](tasks/pa05h3-1-failure-attribution-and-offline-reproduction.md) | Offline controls reproduced walking-scope conflicts, soft-interest filtering and readiness failures. | Synthetic inputs cannot reconstruct the two missing execution traces. Count HTTP attempts separately from timed operations. |
| [H.3.2](tasks/pa05h3-2-planner-input-and-reliability.md) | [Worker matrix](../../backend/tests/test_pa05h32_twelve_case_evaluation.py) matched 10 Workspace outcomes and two expected blocks (CHI-04 budget, LIS-07 empty inventory). | Scripted HTTP. PAR-11 still blocks final approval. PAR-12 imposes separated 09–11 and 18–20 windows. Its 480-minute raw gap includes travel. |

### Paris before and after collaboration

The [original Workspace](../../backend/evals/reports/pa05h2_stage_b/aef0ca4ed4f9/Paris/original-workspace.json) had five estimated durations, three verified walks, two verified opening states and zero verified prices. The three raw gaps were 300, 30 and 60 minutes. Subtracting verified walks once leaves approximately 285.60, 23.77 and 34.69 minutes respectively, or 344.06 minutes total. This arithmetic cannot establish traveler intent, break placement or how much time a different schedule could recover.

In the [collaboration snapshot](../../backend/evals/reports/pa05h2_stage_b/aef0ca4ed4f9/Paris/after-collaboration.json), two incoming legs are unverified and one invalidated. The first stop on each day has no incoming leg. Missing place identity can prevent recovery. Track eligibility separately from successful refreshes. The [action record](../../backend/evals/reports/pa05h2_stage_b/aef0ca4ed4f9/Paris/manual-actions.json) cannot demonstrate successful final approval or export.

## PA-05G.3.6 · Three-city live evidence

[Review](../../backend/evals/reports/pa05g3_6_duration_live_v1/review.md) · [Analysis](../../backend/evals/reports/pa05g3_6_duration_live_v1/evidence_analysis.md) · [Summary](../../backend/evals/reports/pa05g3_6_duration_live_v1/summary.json) · [Itineraries](../../backend/evals/reports/pa05g3_6_duration_live_v1/itineraries.md) · [One-shot marker](../../backend/evals/reports/pa05g3_6_duration_live_v1/live_started.json) · [Frozen manifest](../../backend/evals/reports/pa05g3_6_duration_live_v1/frozen_manifest.json) · [Offline preflight](../../backend/evals/reports/pa05g3_6_duration_preflight_v1/summary.json)

Execution at 564fd590e6a1f57fbeafbd9c58af32da0822b4da produced three provisional drafts and 11 verified route legs. Independent validation retained unknown prices and hours, plus a projected Chicago constraint review. The authorization is consumed. No further live requests are authorized.

## PA-05G.3.5 · Offline duration resolution

[Summary and progression events](../../backend/evals/reports/pa05g3_5_duration_offline/summary.json) · [Itineraries](../../backend/evals/reports/pa05g3_5_duration_offline/itineraries.md) · [Replay](../../backend/evals/planner/pa05g35_duration_eval.py) · [Regression tests](../../backend/tests/test_pa05g35_duration_resolution.py)

The three reconstructed public selections reproduce missing-duration deferral. Scripted model estimates install three provisional drafts and exercise mocked routing. The retained primary categories are too broad for safe fallback, so the category-only arm remains unresolved. Fictional fixed and mixed controls exercise fallback and partial drafts. Coordinates, routes and model responses are simulated. No live requests or paid calls were made.

## PA-05G.3.4 · One-shot compact revalidation

[Live review](../../backend/evals/reports/pa05g3_4_compact_live_v1/review.md) · [Summary](../../backend/evals/reports/pa05g3_4_compact_live_v1/summary.json) · [One-shot marker](../../backend/evals/reports/pa05g3_4_compact_live_v1/live_started.json) · [Frozen manifest](../../backend/evals/reports/pa05g3_4_compact_preflight_v1/frozen_manifest.json) · [Configuration comparison](../../backend/evals/reports/pa05g3_4_compact_preflight_v1/configuration_diff.json) · [Offline preflight](../../backend/evals/reports/pa05g3_4_compact_preflight_v1/summary.json)

The run produced 3/3 valid skeleton submissions and 0/3 installed drafts. No routing requests occurred. The authorization is consumed. The review distinguishes observed results from the duration-readiness explanation.

## PA-05G.3.3 · Offline compact semantic contract

[Task record](tasks/pa05g3-real-provider-integration.md#pa-05g33-offline-contract) · [Estimated contract comparison](../../backend/evals/reports/pa05g3_3_compact_contract/measurements.json) · [Reconstruction script](../../backend/evals/planner/pa05g33_contract_measurement.py) · [Runtime acceptance tests](../../backend/tests/test_pa05g33_compact_semantics.py)

Mocked HTTP verifies draft installation, canonical routing, privacy and bounded recovery. Token estimates describe reconstructed payloads and cannot establish live model adherence or historical billing. The G.3.2 evidence remains unchanged.

## PA-05G.3.2 · One-shot live evaluation

The [three-city review](tasks/pa05g3-real-provider-integration.md#pa-05g32-live-closeout) links the [live summary](../../backend/evals/reports/pa05g3_2_real_provider_live_v1/summary.json), [itineraries](../../backend/evals/reports/pa05g3_2_real_provider_live_v1/itineraries.md) and [one-shot marker](../../backend/evals/reports/pa05g3_2_real_provider_live_v1/live_started.json). All three cases ended incomplete with no installed draft. The run used 25 external attempts and $0.0279015 conservative model cost. The authorization is consumed. The offline preflight below used different provider and model responses and cannot establish a causal comparison.

## PA-05G.3.1 · Real Geoapify discovery & routing offline preflight

[Task record](tasks/pa05g3-real-provider-integration.md) · [Summary](../../backend/evals/reports/pa05g3_1_real_provider_preflight_v1/summary.json) · [Itineraries](../../backend/evals/reports/pa05g3_1_real_provider_preflight_v1/itineraries.md) · [Frozen manifest](../../backend/evals/reports/pa05g3_1_real_provider_preflight_v1/frozen_manifest.json) · [Runner](../../backend/evals/planner/pa05g3_eval.py)

Strictly offline preflight (`0` live LLM calls, `0` real provider calls, `$0.00` spent) exercising the actual `GeoapifyPlacesAdapter`, `GeoapifyRoutingAdapter`, `candidate_discovery`, `DraftProgression`, optimizer, and independent validator with `httpx.MockTransport` (empty local place reader, no `fixed_shortlist_override`, no pre-seeded routes). Mocked provider payloads verify integration contracts and safety only—not live provider recall, latency, or credit usage.

| Case | Mocked HTTP (`geo / places / route / llm`) | Funnel (`raw -> uniq -> elig -> short`) | Verified Routes | Outcome / Tier | Privacy Leaks |
| --- | --- | --- | --- | --- | --- |
| `G31-A` Anchored Chicago (balanced) | `3 / 6 / 4 / 1` | `29 -> 9 -> 6 -> 5` | `4/4` (`37 min`) | `incomplete` / `provisional_draft` | `0` |
| `G31-B` Open-ended Lisbon (relaxed) | `1 / 4 / 2 / 1` | `12 -> 8 -> 8 -> 6` | `2/2` (`8 min`) | `incomplete` / `provisional_draft` | `0` |
| `G31-C` Open-ended Paris (unseen, balanced) | `1 / 4 / 4 / 3` | `11 -> 7 -> 7 -> 7` | `4/4` (`111 min`) | `completed` / `completed` (`is_valid=True`) | `0` |

Degraded controls (`routing_timeout`, `routing_rate_limit_429`, `routing_invalid_json`, `places_partial_timeout`) all produced `provisional_draft` (`incomplete`, `0` privacy leaks, required anchors preserved).

## PA-05G.2.4 · Offline draft experience, route retention & bounded termination replay

[Summary](../../backend/evals/reports/pa05g2_4_draft_experience_offline_v1/summary.json) · [Runner](../../backend/evals/planner/pa05g24_offline_eval.py) · [Regressions](../../backend/tests/test_pa05g24_draft_experience_termination.py)

Strictly offline replay (`0` live LLM calls, `0` real travel provider calls, `$0.00` spent) of V2's sanitized `update_planning_skeleton` decisions (converting V2's deliberate rest/meal `unfilled_slots` to typed `intentional_free_time`) through the PA-05G.2.4 runtime. Simulated offline calls are deterministic verification only—not measured live LLM latency or provider token telemetry.

| Case | V2 Live Baseline (`G23` Arm C) | PA-05G.2.4 Offline Replay | Key Change |
| --- | --- | --- | --- |
| `G23-A` Anchored Chicago (balanced) | `3` calls (`1` post-draft), `4/3` stops, **`0/5` verified legs**, `UNFILLED_PLANNING_NEEDS=True`, `budget_exhausted` | `1` simulated call (`0` post-draft), `4/3` stops, **`1/4` verified legs**, `4` `intentional_free_time`, `UNFILLED_PLANNING_NEEDS=False`, `normal_completion` | Resolved `arch_center -> riverwalk` leg retained; both anchors preserved; fixed cruise omitted (`fixed_duration_unknown`) |
| `G23-B` Open-ended Lisbon (relaxed) | `3` calls (`2` post-draft), `4/3` stops (`7`), `UNFILLED_PLANNING_NEEDS=True`, `budget_exhausted` | `1` simulated call (`0` post-draft), **`3/2` stops (`5`)**, `4` `intentional_free_time`, `UNFILLED_PLANNING_NEEDS=False`, `normal_completion` | Relaxed soft pace trims 2 stops with omission reasons; clean exit |
| `G23-C` Lisbon Profile A (relaxed) | `3` calls (`2` post-draft), `5/4` stops (`9`), `UNFILLED_PLANNING_NEEDS=True`, `budget_exhausted` | `2` simulated calls (`1` bounded repair turn), **`3/3` stops (`6`)**, `4` `intentional_free_time`, `UNFILLED_PLANNING_NEEDS=False`, `normal_completion` | Actionable repair preserved, then clean exit; Profile A museums (`tile_museum`, `gulbenkian_museum`) retained |
| `G23-D` Lisbon Profile B (relaxed) | `3` calls (`1` post-draft), `4/3` stops (`7`), `UNFILLED_PLANNING_NEEDS=True`, `budget_exhausted` | `1` simulated call (`0` post-draft), **`3/3` stops (`6`)**, `4` `intentional_free_time`, `UNFILLED_PLANNING_NEEDS=False`, `normal_completion` | Relaxed soft pace trims 1 stop; Profile B food/neighborhoods retained; `G23-C` vs `G23-D` Jaccard `0.3333` |

## PA-05G.2.3 · Real semantic experience selection screen (Arm B vs Real Arm C)

[Summary](../../backend/evals/reports/pa05g2_3_semantic_selection_live_v2/summary.json) · [Turns](../../backend/evals/reports/pa05g2_3_semantic_selection_live_v2/turns.json) · [Itineraries](../../backend/evals/reports/pa05g2_3_semantic_selection_live_v2/itineraries.md) · [Blind review](../../backend/evals/reports/pa05g2_3_semantic_selection_live_v2/blind_review.md) · [Frozen manifest](../../backend/evals/reports/pa05g2_3_semantic_selection_live_v2/frozen_manifest.json) · [Preserved V1 pre-DNS stop](../../backend/evals/reports/pa05g2_3_semantic_selection_live_v1/failure_analysis.json)

V1 stopped locally inside `anyio.getaddrinfo` (`bytes` host bug) with `0` transmitted packets (`$0.00` spent) and is preserved immutably. V2 ran real `deepseek-flash` (`thinking=disabled`, `temperature=0.2`, `max_output_tokens=2048`, 3 exposed tools) at frozen SHA `f686bdcd082f3f2e8ecf7f35bf16690182510cfc` against deterministic Arm B through the identical `DraftProgression` runtime and frozen G.2.1/G.2.2 destination pools (`0` real travel provider calls).

| Case | Arm C first draft | Arm C scheduled (vs Arm B) | Input / Output tokens | Est. conservative cost | Assessment |
| --- | --- | --- | --- | --- | --- |
| `G23-A` Anchored Chicago | Turn 2 · `5.575 s` | 7 stops (`25–150 min`, incl. Revival Food Hall; fixed cruise dropped) vs Arm B 5 stops (all `90 min`, 0 food) | `14,705` / `1,942` | `$0.00674` | **Arm C preferable** |
| `G23-B` Open-ended Lisbon (relaxed) | Turn 1 · `4.003 s` | 7 stops (`30–120 min`, back-to-back food on Day 2) vs Arm B 4 stops (all `90 min`, genuinely relaxed) | `16,718` / `2,303` | `$0.00778` | **Comparable** (C better variety/durations; B better relaxed pacing) |
| `G23-C` Lisbon Profile A (neutral shortlist) | Turn 1 · `5.438 s` | 9 stops (`30–100 min`; incl. Tile & Gulbenkian Museums, crowded days) vs Arm B 4 stops | `19,763` / `3,703` | `$0.01037` | **Comparable** (C personalized; over-packed relaxed days) |
| `G23-D` Lisbon Profile B (neutral shortlist) | Turn 2 · `5.135 s` | 7 stops (`30–120 min`; incl. Principe Real food & Miradouro da Graca) vs Arm B 4 stops | `14,285` / `1,810` | `$0.00646` | **Arm C preferable** (on fixed neutral shortlist; pacing still dense) |

Totals: `12/12` wire attempts (`0` blocked, `stop_reason=null`), `65,471` input tokens (`19,712` cache hit, `45,759` cache miss), `9,758` output tokens, `$0.03135` calculated conservative spend (`$0.25` cap), `4/4` `provisional_draft` (`incomplete`), `0` privacy/safety/false-completion violations. Counterfactual `G23-C` vs `G23-D` shared identical neutral 12-item shortlist, prompt, tools, and non-preference context; Arm C selection & retention Jaccard was `0.4545` (vs Arm B `1.0` on fixed neutral ordering without re-scoring). Post-draft turns consumed `42,159 / 65,471` (`64.4%`) input tokens without improving the installed draft. Small-sample engineering screen only (`n=1` per case, frozen fixtures); does not establish live provider reliability or production readiness.

## PA-05G.1 · Real model with frozen travel services

[Engineering record](../../application_docs/tasks/pa05g1-real-model-draft-first/README.md) · [Summary](../../backend/evals/reports/pa05g1_draft_first_live_v2/summary.json) · [Turns](../../backend/evals/reports/pa05g1_draft_first_live_v2/turns.json) · [Itineraries](../../backend/evals/reports/pa05g1_draft_first_live_v2/itineraries.md)

V1 stopped after three calls per case at the fixture's 24-step graph limit. V2 restored the default 120 steps and retained the six-request cap per case. The [execution revision](https://github.com/shnnzdx/Cadensy/commit/f7d8ad17a890f3f4d75dc77192c7c6479a4db7cd) predates G.1.1 hardening.

| Case | Program installed first draft | Scheduled result | Remaining gap |
| --- | --- | --- | --- |
| Chicago | Turn 4 · 5.635 s | Two required cultural visits | Prices and one opening window |
| Lisbon | Turn 4 · 4.355 s | Two required visits | Prices and hours |
| Boston | Turn 4 · 5.559 s | Museum after protected lunch | Guided tour left unscheduled pending duration |

All three had a reviewable draft and an `incomplete` outcome. Mean time to installation was 5.18 s inside the runtime. This does not measure when a traveler saw the draft. The 18 model requests consumed 153,309 input and 2,720 output tokens. Turns 5–6 used 58,942 input tokens (38.4%) without adding stops. Reassess the value of research with real evidence before cutting it.

The model selected `search_places` zero times. The Chicago [fixture](../../backend/evals/planner/pa05g1_cases.py) included Millennium Park and Chicago Riverwalk. Their presence in the fixture does not show that the model saw or rejected them. [G.2.1](tasks/pa05g2-discovery-and-shortlisting.md) will measure exposure separately from choice. No user preference, production reliability or recommendation lift can be inferred from these three runs.

## Historical editable draft evidence · 2026-12-18

[Product target](PLANNER_AGENT_DESIGN.md#draft-first-refine-later) · [Duration comparison](tasks/pa05e42-duration-decision-ablation.md) · [Historical #139 snapshot](https://github.com/shnnzdx/Cadensy/tree/1ea260d551d10f7c2d87d0b16596b62e9d3a1d9b)

| Evidence | What happened | What it establishes |
| --- | --- | --- |
| [E.1–E.2 offline progression](https://github.com/shnnzdx/Cadensy/blob/1ea260d551d10f7c2d87d0b16596b62e9d3a1d9b/application_docs/tasks/pa05e2-evidence-driven-planning/README.md) and [two-day preflight](https://github.com/shnnzdx/Cadensy/blob/1ea260d551d10f7c2d87d0b16596b62e9d3a1d9b/application_docs/tasks/pa05e21a-final-preflight/README.md) | With scripted dates and visit lengths, the program constructed a draft and the positive two-day fixture passed all six checks. | The scheduler can use sufficient inputs. The script supplied the decisions under investigation. |
| [E.2.1 fact audit](https://github.com/shnnzdx/Cadensy/blob/1ea260d551d10f7c2d87d0b16596b62e9d3a1d9b/backend/evals/reports/pa05e21_live_readiness_offline_v1/facts.json) | Two of eleven positive synthetic examples accepted and no false acceptances in 38 cases. | Real web coverage remains unknown. Keep factual verification separate from the value of a suggested stay. |
| [E.3 full Chicago run](https://github.com/shnnzdx/Cadensy/blob/1ea260d551d10f7c2d87d0b16596b62e9d3a1d9b/application_docs/tasks/pa05e4-isolated-semantic-planning/live-evidence.md) | Turn 2 accepted a skeleton update with zero retained activity intents or estimates. No construction attempt followed. The run used all 12 main calls and satisfied 0/6 checks. | Placement and duration were possible blockers. Missing raw arguments prevent a single-cause diagnosis. |
| [E.4.1 V1](https://github.com/shnnzdx/Cadensy/blob/1ea260d551d10f7c2d87d0b16596b62e9d3a1d9b/application_docs/tasks/pa05e41-isolated-semantic-probe/README.md) | Stopped after one request on a model identifier mismatch. | Excluded from V2. The exact returned identifier was not retained. |
| [E.4.1 V2 isolated live probe](https://github.com/shnnzdx/Cadensy/blob/1ea260d551d10f7c2d87d0b16596b62e9d3a1d9b/backend/evals/reports/pa05e41_semantic_probe_evidence_v2/summary.json) | Three requests reported `deepseek-flash`. All three passed structural and semantic validation and covered both dates. All six visit decisions were `insufficient_basis`. Zero of three proposals could be scheduled. | The optimizer never ran. No travel provider or tool selection was involved. Three responses cannot establish general reliability. |
| [E.4.2 duration comparison](https://github.com/shnnzdx/Cadensy/blob/48b35bde6e970ee5a45b52609a95069f84c8c455/backend/evals/reports/pa05e42_duration_ablation_live_v1/summary.json) | B changed the guidance and C removed duration from unknown facts. Each produced three provisional drafts from three requests. | Independent validation still failed on opening hours and budget. No travel HTTP or full L01. |

[Review notes](https://github.com/shnnzdx/Cadensy/blob/48b35bde6e970ee5a45b52609a95069f84c8c455/application_docs/tasks/pa05e42-duration-decision-ablation/README.md) report missing guidance on visit length in the original responses. No explicit requirement for an official duration was established. The comparison used a historical baseline and one synthetic itinerary. See the [task and limits](tasks/pa05e42-duration-decision-ablation.md).

## Earlier PA-05E decision evidence · 2026-12-18

These reports are pinned to the reviewed snapshot of unmerged [Draft #139](https://github.com/shnnzdx/Cadensy/pull/139). Each report identifies its own execution context.

| Experiment | Observation | Interpretation |
| --- | --- | --- |
| [PA-05C live providers](https://github.com/shnnzdx/Cadensy/blob/4c19cd80eb187e11cd05d58ec9fe01a80af2371b/backend/evals/reports/pa05c_exact_lookup_live_v1/analysis.md) | 3/4 identities verified. Chicago routed and produced a draft with unknown prices. MoMA hit the candidate cap. | The bounded provider path worked for Chicago with scripted decisions. The original timeout cause is open. |
| [PA-05D live L01](https://github.com/shnnzdx/Cadensy/blob/4c19cd80eb187e11cd05d58ec9fe01a80af2371b/backend/evals/reports/pa05d_chicago_l01_live_v1/analysis.md) | 12 main calls, 14 research HTTP requests, no draft. | Optional exploration could consume resources needed for exact lookup. |
| [PA-05D.1 offline](https://github.com/shnnzdx/Cadensy/blob/4c19cd80eb187e11cd05d58ec9fe01a80af2371b/backend/evals/reports/pa05d1_offline_v1/analysis.md) | Both modified arms resolved 2/2. The scripted convergence arm drafted on turn 10. All arms remained incomplete. | A scripted draft action demonstrates reachability. It cannot predict voluntary model behavior. |
| [PA-05D.1 live L01](https://github.com/shnnzdx/Cadensy/blob/4c19cd80eb187e11cd05d58ec9fe01a80af2371b/backend/evals/reports/pa05d1_chicago_l01_live_v1/analysis.md) | 2/2 identities, 3 successful HTTP responses, 5 sensitive-data blocks, 3 reserve blocks, 12/12 main calls, zero drafts. Final validation returned `MISSING_DRAFT`. | Resolving identities and reserving calls did not ensure drafting in this run. The trace cannot isolate a single cause or establish itinerary quality. |

[PA-05E.1](tasks/pa05e1-controlled-draft-progression.md) separates controller behavior from the value of semantic decisions. No live improvement has been demonstrated.

## Earlier evidence

**Historical session evidence:** [PA-05 handoff and evidence map](phases/PA-05_SESSION_HANDOFF_2026-12-17.md) covers merged Pilots 04–06, Draft #139 Pilot 07, both failed L01 runs, and bounded provider probes V1/V2. Reports not yet in Main are linked at their immutable #139 evidence SHA; they are not promoted by this archive. See [Planner task acceptance evidence](tasks/README.md) for the relocated PA-04D artifacts.

[Archive index](README.md) · [Evaluation source](../../backend/evals/) · [Previous optimization evidence](../archive/README.md)

Keep original manifests, summaries, failure analyses, cases and traces immutable. Do not copy raw traces or local secrets into documentation.

| Evidence | Location |
| --- | --- |
| PA-01–02C regression | [PA-01](phases/PA-01_FOUNDATION.md), [PA-02A](phases/PA-02A_AGENTIC_SEARCH.md), [PA-02B](phases/PA-02B_FACTS_AND_ROUTING.md), [PA-02C](phases/PA-02C_CONTEXT_AND_LIFECYCLE.md) |
| PA-02D evaluation and controlled pilots | [Harness](phases/PA-02D_EVALUATION_HARNESS.md) · [Pilots](phases/PA-02D_PILOT_EXPERIMENTS.md); local raw artifacts not copied |
| PA-03A | [PR #119](https://github.com/shnnzdx/Cadensy/pull/119) · [Phase record](phases/PA-03A_ADAPTIVE_PLANNING.md); 12/16 scripted offline |
| PA-03B | [pa03b_offline_v1](../../backend/evals/reports/pa03b_offline_v1/) · [pa03b_offline_v2](../../backend/evals/reports/pa03b_offline_v2/) · [pa03b_offline_v3](../../backend/evals/reports/pa03b_offline_v3/) · [pa03b_offline_v4](../../backend/evals/reports/pa03b_offline_v4/) · [pa03b_offline_v5](../../backend/evals/reports/pa03b_offline_v5/) · [pa03b_synthetic_v1](../../backend/evals/reports/pa03b_synthetic_v1/) · [pa03b_synthetic_v2](../../backend/evals/reports/pa03b_synthetic_v2/) |
| PA-03C initial | [pa03c_group_v1](../../backend/evals/reports/pa03c_group_v1/) · [pa03c_offline_v1](../../backend/evals/reports/pa03c_offline_v1/) · [pa03c_offline_v2](../../backend/evals/reports/pa03c_offline_v2/) · [pa03c_offline_v3](../../backend/evals/reports/pa03c_offline_v3/) · [pa03c_offline_v4](../../backend/evals/reports/pa03c_offline_v4/) · [pa03c_offline_v5](../../backend/evals/reports/pa03c_offline_v5/) |
| PA-03C closeout | [pa03c_closeout_offline_v1](../../backend/evals/reports/pa03c_closeout_offline_v1/) · [pa03c_closeout_offline_v2](../../backend/evals/reports/pa03c_closeout_offline_v2/) · [pa03c_group_closeout_v2](../../backend/evals/reports/pa03c_group_closeout_v2/) · [pa03c_group_closeout_v3](../../backend/evals/reports/pa03c_group_closeout_v3/) · [Canonical closeout](tasks/pa03c-integrity-closeout.md) |
| PA-03D local | [Repair cases](../../backend/evals/reports/pa03d_repair_v3/results.json) · [Offline](../../backend/evals/reports/pa03d_offline_v3/) · [Phase record](phases/PA-03D_ADAPTIVE_REPAIR.md) |
| PA-03D integrity | [Repair](../../backend/evals/reports/pa03d_integrity_repair_v1/results.json) · [Integrated runtime](../../backend/evals/reports/pa03d_integrated_v1/results.json) · [Offline](../../backend/evals/reports/pa03d_integrity_offline_v1/) |
| PA-04A local | [Frozen offline](../../backend/evals/reports/pa04a_offline_v1/) · [Contract and comparison](phases/PA-04A_PRODUCT_CONTRACT.md) |

## Unresolved evidence

PA-03D integrity evaluation at clean code SHA `57acd031e5d09834987283e2744199a476646cc3` retains 12/16 offline passes and 7/7 repairable cases for both global and adaptive policies. Five supplemental scripted finalizations passed independent checks. The partial case uses a controlled proposal, and its direct adaptive first attempt found no candidate. Both direct policies share the stability objective and acceptance gate. S03 is a mandatory PA-04 acceptance gate. See the [phase record](phases/PA-03D_ADAPTIVE_REPAIR.md) for limits.

Final offline closeout (code `389c386801d9aebcb9469bbd1f205ded1c905237`): 12/16 passed, 9 full planning successes, one false completion, two research-goal failures, zero reported safety violations, no infrastructure errors. [Failure analysis](../../backend/evals/reports/pa03c_closeout_offline_v2/failure_analysis.md) retains S03 (runtime accepted, Oracle rejected), K01 (budget ceiling), K03 and H01 (further review). Preserve cases and grader versions; 75% scripted pass rate is not live-model accuracy. Group v3 minimum exact coverage 1.0 in all modes. Pilot 01/02/03 are single samples with different graders; live invalid-tool recovery and summarization not observed in Pilot 03. No real-user satisfaction, statistically significant gain or production readiness claim.

PA-04A at code `037af70e47f63614066a4697f8381a7186ca49b6` records 10/16 frozen passes, seven full planning successes and zero false completions. S03 is incomplete with missing required fact evidence. The frozen historical validator false-positive metric still counts it because that metric compares feasibility validation to full independent validity. See the phase record for interpretation.

## PA-04A integrity closeout

The [closeout report](../../backend/evals/reports/pa04a_closeout_offline_v1/) binds clean code `0ea51d751bf96ff8879c03c181ce1b73bd697c65`. It retains 10/16 passes, 7 full planning successes and zero false completions. S03 remains incomplete. The frozen validator metric still counts one disagreement between feasibility and full task validity. S02 and R02 remain incomplete. R02's three-source threshold is an implementation assumption. See the [phase record](phases/PA-04A_PRODUCT_CONTRACT.md) for CI authentication failures and remaining decisions.

## PA-04B local integration

The [frozen offline report](../../backend/evals/reports/pa04b_architect_offline_v1/) binds clean code `c762b91e98732f041e3575d8ef6068e5a9155a6d`. It records 10/16 passes, 7 full planning successes, zero false completions, zero false infeasibilities and no paid calls. The frozen validator false-positive count remains 1. The [phase record](phases/PA-04B_PRODUCT_INTEGRATION.md) separates product integration evidence from scripted model quality.

## PA-04B integrity closeout

The [frozen closeout report](../../backend/evals/reports/pa04b_integrity_closeout_v1/) binds clean code 5470a85c38abede1336c03acdf730d9540679bc1. It records 10/16 passes, 7 full planning successes, zero false completions and false infeasibilities, one validator false positive and zero paid calls. Earlier reports remain unchanged.

## PA-04C local evaluation

The [frozen report](../../backend/evals/reports/pa04c_offline_v1/) binds clean code 3f0b99d718fa82623223547516a4b196abd523ed. It retains 10/16 passes, 7 full planning successes, zero false completions and false infeasibilities, one historical validator false positive and zero paid calls. The [controlled benchmark](../../backend/evals/reports/pa04c_generation_benchmark_v1.json) uses five samples per mode and a synthetic delay. Acknowledgement improved, end-to-end latency did not. Prior reports remain unchanged.


## PA-04C Architect closeout

The [frozen offline report](../../backend/evals/reports/pa04c_architect_closeout_offline_v1/) binds clean code `1d4d82fb814bb07e3d62fca845b5d90127d4edf9`. It retains 10/16 passes, seven full plans, zero false completions and infeasibilities, zero safety violations and one historical validator false positive. No paid calls were made. The [actual dispatcher report](../../backend/evals/reports/pa04c_actual_dispatcher_v1.json) measures a single controlled, deliberately held execution through the running dispatcher. The earlier blocking comparison remains preserved.

## PA-04D controlled product acceptance

The [acceptance report](phases/PA-04D_PRODUCT_ACCEPTANCE.md) records real Chromium, API, PostgreSQL and Runner evidence with scripted intelligence. The historical frozen 10/16 evaluation was not rerun. Planner intelligence, Validator, dataset and grader were unchanged. No live or paid evaluation was performed.

## PA-04D Architect approval

[PR #135](https://github.com/shnnzdx/Cadensy/pull/135) was approved at `d05ae7e94062a52785a3d998854191529973b987`. [Final CI](https://github.com/shnnzdx/Cadensy/actions/runs/50110417213) passed six jobs. The [phase record](phases/PA-04D_PRODUCT_ACCEPTANCE.md) preserves the controlled A–F evidence and limitations. Merge commit `6977435f769df1781776a34e0996b492ed672060` passed [Main CI](https://github.com/shnnzdx/Cadensy/actions/runs/50122387504), six jobs.

## PA-05A evaluation preparation

The [baseline record](phases/PA-05A_REAL_WORLD_EVALUATION.md) records Pilot 04's zero-paid dry run, proposed limits, independent live cases and historical failure hypotheses. The subsequent authorized execution is recorded below.

## PA-05A Pilot 04 controlled results

The [authorized run](../../backend/evals/reports/pa05a_pilot04_controlled_v1/) at code `b0320b9c695de51eefcbb0952f0993eb1c25a6d5` produced 0/3 full plans, 36 main attempts, 21 frozen requests and no live or judge calls. Reported-token cost is estimated at $0.021032 off-peak or $0.042064 peak. Cost per successful plan is undefined. See the [phase record](phases/PA-05A_REAL_WORLD_EVALUATION.md) for case findings and comparison limits.

## PA-05B/C local preparation

The [historical offline run](../../backend/evals/reports/pa05bc_historical_offline_v1/) at `f309dc681df22b4e759a2868182a5f5f0e19739a` retained 10/16 passes and seven full plans. The [phase record](phases/PA-05A_REAL_WORLD_EVALUATION.md) separates the versioned scenario corrections from runtime changes. Pilot 05 has a dry-run plan only.

Pilot 05 comparative evidence preserves [Control](../../backend/evals/reports/pa05bc_pilot05_control_v1/) and [Treatment](../../backend/evals/reports/pa05bc_pilot05_treatment_v1/). Both scored 0/3 full plans. See the [case analysis](phases/PA-05A_REAL_WORLD_EVALUATION.md#pa-05bc--pilot-05-comparative-evaluation) for limitations and cost estimates.

The [Draft reliability offline report](../../backend/evals/reports/pa05bc_draft_reliability_offline_v1/) binds code af338b539faa7112583a735d8b210ec86644c6e. Pilot 06 remains a dry run.

[Pilot 06 incident record](../../backend/evals/reports/pa05bc_pilot06_controlled_v1/) preserves the interrupted run and unknown metrics. No quality comparison is available.

The [reliability hotfix record](phases/PA-05A_REAL_WORLD_EVALUATION.md#pa-05--evaluation-reliability-hotfix) documents zero-paid fault injection, offline checkpoint replay and the P02/R02-only dry run. The original incident and historical evaluations remain unchanged.

[Pilot 06 continuation](../../backend/evals/reports/pa05bc_pilot06_remaining_v1/) ran P02 and R02 once under the Owner's $0.50 authorization. P02 passed and R02 exhausted its model-call budget with unfilled planning needs. The [case comparison](../../backend/evals/reports/pa05bc_pilot06_remaining_v1/failure_analysis.md) uses only the same two Pilot 05 Treatment cases. S03 remains unknown.

Architect accepted the pilot engineering work at `011df515d934f6d1bab9c486fcc5512a255381f8`. The [push CI](https://github.com/shnnzdx/Cadensy/actions/runs/50169759867) passed. The [PR CI](https://github.com/shnnzdx/Cadensy/actions/runs/50169770079) was still running its backend check at closeout review. See the [phase record](phases/PA-05A_REAL_WORLD_EVALUATION.md#pa-05-pilot-closeout-and-next-stage-gate) for the scope and merge gate.
