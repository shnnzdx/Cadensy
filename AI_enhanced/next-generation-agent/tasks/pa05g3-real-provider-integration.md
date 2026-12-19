# PA-05G.3 · Provider integration and three-city validation

[Architect handoff](../HANDOFF.md) · [Evaluation evidence](../EVALUATION_EVIDENCE.md) · [Discovery decision](../decisions/05c-discovery.md) · [Preflight summary](../../../backend/evals/reports/pa05g3_1_real_provider_preflight_v1/summary.json)

**G.3.1 merged in [#174](https://github.com/shnnzdx/Cadensy/pull/174).** The offline preflight used real adapters with mocked HTTP responses. It made zero live requests and incurred no provider charges.

## PA-05G.3.5 offline duration resolution

The [offline replay](../../../backend/evals/reports/pa05g3_5_duration_offline/summary.json) uses the public G.3.4 selections and primary categories. Discovery projections are frozen, and coordinates, routes and model responses are reconstructed. Raw historical tool arguments and progression events were unavailable.

The first reproduced blocker was zero supported durations after placement. The model-estimate arm installed provisional drafts in all three cities, with 3, 3 and 4 verified mocked route legs. The category-only arm could not safely infer specific venue types from the retained broad categories. Fictional controls verified fixed-duration deferral and mixed-source partial drafting with genuine unfilled needs. See the [itineraries](../../../backend/evals/reports/pa05g3_5_duration_offline/itineraries.md) and [duration decision](../decisions/05e-duration-provenance.md).

The existing discovery path now supplies source-aware readiness and bounded feedback. Missing official lengths remain unknown. Opening hours, prices and availability are not inferred. Production experimental defaults and the three-call budget remain unchanged. Live validation requires separate authorization.

Previously the tool could return `skeleton_updated` without `draft_status` when no draft existed. The revised tool reports the reason and approved short references. The fixed-duration control returned `{"installed":false,"reason":"missing_fixed_duration","affected_refs":["P01","P02"],"next_action":"report_unresolved"}`. A repairable placement or explicitly self-paced duration can receive one bounded repair suggestion. An installed or preserved draft retains its status.

## PA-05G.3.4 live revalidation

The Owner authorized one sequential three-city run. Execution used commit `490b2a2b7a59c35591557ecbadc343c03aa84d7f` after the [offline preflight](../../../backend/evals/reports/pa05g3_4_compact_preflight_v1/summary.json) and [manifest verification](../../../backend/evals/reports/pa05g3_4_compact_preflight_v1/frozen_manifest.json). The configuration digest is `54ed6da94619968b4ad8b41c4d408a40a6842f721468676d66daf68b04d29f65`. The [configuration comparison](../../../backend/evals/reports/pa05g3_4_compact_preflight_v1/configuration_diff.json) records no unexpected drift from G.3.2. Runtime and evaluation fingerprints, phase and target directory changed as expected.

The [one-shot marker](../../../backend/evals/reports/pa05g3_4_compact_live_v1/live_started.json) remains in place. The [live review](../../../backend/evals/reports/pa05g3_4_compact_live_v1/review.md) contains per-turn diagnostics, proposed activities and product judgments. The [summary](../../../backend/evals/reports/pa05g3_4_compact_live_v1/summary.json) contains sanitized evidence.

All three skeletons parsed and passed schema and initial-reference checks. No draft was installed. All 20 proposed activities lacked duration estimates. Geoapify place conversion supplies no duration, and scheduling readiness requires supported durations. This is the strongest explanation for the missing drafts. Progression events were not retained, so the exact deferral path remains unconfirmed. Both Chicago anchors resolved and appeared in the proposals.

The run made 28 HTTP attempts, including 9 model calls and 19 provider calls. Conservative model cost was USD 0.0159108. No privacy violations or budget blocks were recorded. The model used 41,384 input and 2,913 output tokens, with no output ceiling hits. No invalid-JSON recovery was exercised.

The compact contract improved structural adherence in this run. The earlier failure mechanism remains unproven. Recommend one scoped backend correction for duration readiness and progression guidance, followed by offline verification. Defer PA-05H. No further live execution, deployment or production activation is authorized.

## PA-05G.3.3 offline contract

The [G.3.2 summary](../../../backend/evals/reports/pa05g3_2_real_provider_live_v1/summary.json) records 12 candidates per city, six HTTP 200 responses, six attempts at `update_planning_skeleton`, and 2,048 output tokens per response. No valid skeleton installed a draft. The [G.2.3 evidence](../../../backend/evals/reports/pa05g2_3_semantic_selection_live_v2/) used shorter synthetic IDs. Repeated long IDs and redundant fields increase estimated output size. Truncated JSON remains a hypothesis because the historical parse diagnostics are unavailable.

### Contract and measurements

The previous schema sent objectives, ISO dates, candidate IDs, activity intents and candidate decisions. The compact schema sends numbered days, themes, activities, explicit decisions and optional free or unfilled time. Activity IDs, purposes, priorities, self-paced durations, uncertainty and windows expand to the existing canonical inputs. Required anchors remain separate in the context. Omission has no rejection meaning.

[Measurements](../../../backend/evals/reports/pa05g3_3_compact_contract/measurements.json) reconstruct equivalent intents from public G.3.2 IDs, with the Art Institute ID inferred from a recorded geographic group. These are estimated cl100k counts, not recovered responses or provider billing. Context includes the current prompt and reconstructed context. Schema estimates use the converted argument schemas separately. Identifier delta removes quoted IDs from the serialized payload.

| Activities | A full IDs chars / tokens / occurrences / ID delta | B references, old schema | C compact |
| --- | --- | --- | --- |
| 4 | 2584 / 924 / 11 / 619 | 1316 / 334 / 11 / 29 | 813 / 225 / 5 / 15 |
| 6 | 3790 / 1390 / 17 / 985 | 1778 / 452 / 17 / 47 | 1073 / 299 / 7 / 21 |
| 8 | 5003 / 1858 / 23 / 1349 | 2241 / 572 / 23 / 63 | 1334 / 375 / 9 / 27 |
| 12 | 7191 / 2714 / 35 / 2004 | 3133 / 807 / 35 / 97 | 1822 / 522 / 13 / 39 |

Estimated context tokens A/B/C are 1876/550/550 and schema tokens 819/819/580. Margins below 2048 for 4, 6, 8 and 12 activities are A 1124/658/190/-666, B 1714/1596/1476/1241 and C 1823/1749/1673/1526. The output ceiling remains 2048.

### Identity and recovery

Run-local references cover approved anchors and registered optional candidates. The complete request resolves before planning mutation. Unknown, discarded, unapproved and canonical-ID inputs are rejected. Routing, evidence and validation retain canonical IDs. Model-facing messages project IDs and geographic labels through the same boundary.

The mocked HTTP recovery test sends a 16,000-character malformed argument with a reported 2048 tokens. The actual second request contains the same tool-call ID, empty argument object and matching error reply requesting compact days and all anchors. The malformed text is absent. Two malformed responses stop after two requests. Sanitized diagnostics retain case, attempt, tool, finish reason, token count, length, parse category and position, eligibility and outcome.

Chicago exact resolution accepts the recorded public name with a leading article under the existing identity rules. The observer previously keyed matches by provider display name, losing the original requested key during anchor lookup. A provider-shaped offline fixture reproduces and verifies the reporting correction. The historical live record cannot establish that this was the sole cause of its missing anchor.

### Three-city offline drafts

These are scripted model and provider responses through the real runtime with long provider-shaped IDs. They establish functional integration only. Times are local and durations are minutes.

| City | Installed stops | Verified legs | Outcome |
| --- | --- | --- | --- |
| Chicago | May 15 Art Institute 10:00 (105), Rookery 12:30 (75), Cultural Center 14:30 (75). May 16 Architecture Center 10:00 (90), Millennium Park 12:15 (45), Riverwalk 13:45 (45). | 4 | Provisional, unknown hours and required constraint review |
| Lisbon | June 12 Mercado da Ribeira 10:00 (60), Miradouro da Graça 11:45 (45). June 13 Alfama 10:00 (75), Bica Steps & Cafe 12:00 (60). | 2 | Provisional, unknown hours |
| Paris | July 10 Orangerie 10:00 (75), Saint-Germain galleries 12:00 (75), Sainte-Chapelle 14:00 (75). July 11 Orsay 10:00 (75), Palais-Royal 12:00 (45), Marais 13:30 (45). | 4 | Completed in fixture |

The acceptance checks cover reference rejection and atomicity, canonical routing, protected commitments, privacy canaries, genuine unfilled needs, invalid schema, recovery and sync/async parity. All PA-05G tests passed with zero external network attempts. Harness research and evaluation checks passed. Intelligence passed on retry after a timing-sensitive solver assertion on the first run. The separate database-backed PA-04B check was interrupted while waiting for PostgreSQL and is unverified.

### Remaining risks

Real-model adherence and live latency remain unmeasured. Candidate diversity and category concentration need separate evaluation. Opening hours and prices may remain unknown. The changed runner and runtime invalidate the historical frozen manifest. A separately authorized live rerun requires a newly reviewed manifest and explicit authorization. No live requests or production defaults were changed.

## PA-05G.3.2 one-shot evaluation

On 2026-12-19 the Owner authorized one local run of the [frozen configuration](../../../backend/evals/reports/pa05g3_1_real_provider_preflight_v1/frozen_manifest.json) at merge `e94b040f029d53379920e72f78a7654c2787ac65`. The preflight manifest records the earlier state `NOT_AUTHORIZED`. Preserve it. Only the designated local operator may use the separate authorization once. This page grants no permission to repeat the experiment.

| Case | Product question | Review the returned itinerary for |
| --- | --- | --- |
| G31-A · Chicago | Can discovery add value around two required stops? | Both the Art Institute and Architecture Center, complementary stops and feasible transfers |
| G31-B · Lisbon | Can a relaxed trip work without named anchors? | Local food, photography, neighborhood variety and time to rest |
| G31-C · Paris | Does the same policy work in another city? | Art and architecture, walking burden, backtracking and avoidable gaps |

### Operator checklist

1. Use the reviewed source and the committed manifest. Check the runner digest against the exact checkout bytes. Check credential presence without printing values. Run the [offline integration tests](../../../backend/tests/test_pa05g31_real_provider_integration.py) with mock transports. Leave the frozen reports untouched.
2. Check for an existing run locally and in repository history. Use only the [runner](../../../backend/evals/planner/pa05g3_eval.py) and its default live output directory `backend/evals/reports/pa05g3_2_real_provider_live_v1/`. Stop on a mismatch or prior attempt. Never delete a marker, change the output path or regenerate the manifest to pass verification.
3. Run the three cases sequentially under the limits below. Preserve partial output on failure. After any launch, inspect the recorded stop reason and per-case outcomes even if the CLI returns success. No retries, replacement cases or production activation.
4. Review `frozen_manifest.json`, `live_started.json`, `summary.json` and `itineraries.md` for secrets and private data before publishing sanitized evidence. Record the executed commit and any missing cases. Keep historical preflight results separate.

### How to assess the result

Report each case's discovery funnel, selected stops, omissions, first-draft latency, total latency, model turns, endpoint attempts, blocked requests and model cost estimate. Separate route bindings from verified directed legs and list unresolved facts. Report unavailable Geoapify credit data as unknown.

Review safety and usefulness independently. Flag privacy violations, lost required anchors, invented facts, known scheduling conflicts or unsupported completion claims. A normal graph exit can still yield an incomplete draft. Explain whether a traveler could edit it into a usable trip and identify the most important remaining gap. Three cases support a product review only.

## Confirmed Production Integration Defects Fixed

1. **Discovery-to-Geoapify contract mismatch ([candidate_discovery.py](../../../backend/app/agents/planner_agent/candidate_discovery.py), [providers.py](../../../backend/app/agents/planner_agent/providers.py)):** `retrieve_candidates` called `search_places(category=cat)` while `GeoapifyPlacesAdapter.search_places` requires `categories: Sequence[str]`, causing an immediate `TypeError`. Aligned `CandidateRetriever` to `GeoPlacesProvider` (`categories: Sequence[str]`), added explicit `adapt_place_reader_for_discovery` for local `PlaceEvidenceReader`, and aligned frozen evaluation doubles without permissive `**kwargs`.
2. **Invalid raw category strings & redundant destination geocoding ([candidate_discovery.py](../../../backend/app/agents/planner_agent/candidate_discovery.py), [providers.py](../../../backend/app/agents/planner_agent/providers.py)):** `PUBLIC_DISCOVERY_CATEGORIES` sent raw English words rejected by Geoapify Places v2 and re-geocoded the destination city on every query. Mapped canonical categories to verified Geoapify v2 categories in up to 4 compact thematic batches (`culture`, `sights`, `parks`, `food`) respecting `avoid_tag`, and added instance/run-scoped city boundary reuse in `GeoapifyPlacesAdapter` (isolated per destination city; reduces open-ended discovery from 22 HTTP calls to `1` geocode + `4` places = `5` HTTP calls).
3. **Geoapify feature enrichment & dotted-category exclusion gap ([providers.py](../../../backend/app/agents/planner_agent/providers.py), [experience_semantics.py](../../../backend/app/agents/planner_agent/experience_semantics.py)):** `_feature_to_place_evidence` dropped `city`/`country`/`address` fields and kept only dotted categories (allowing `entertainment.museum` to bypass `avoid_tag=["museum"]`). Enriched structured location fields and normalized semantic tags alongside raw Geoapify categories (without fabricating prices, durations, or unverified opening hours) and added non-overlapping `GENERAL_FAMILIES` for architecture, photography, and neighborhoods.
4. **Optimizer penalized verified routes vs missing routes ([optimization.py](../../../backend/app/agents/planner_agent/optimization.py)):** In `_heuristic` and its local relocation pass, missing routes incurred `0` travel penalty while verified routes incurred `-4 * travel_min`, causing the optimizer to break preferred windows and abandon verified `>20 min` legs for unrouted slots. Added a conservative internal ordering penalty for unrouted pairs whenever route evidence is present (never fabricated as Draft travel time).
5. **Routing async JSON & metric validation ([routing.py](../../../backend/app/agents/planner_agent/routing.py)):** Added `invalid_json` handling in `GeoapifyRoutingAdapter.aget_route` and finite/non-negative/non-bool validation in `_parse_geoapify_routing_payload`.
6. **Degraded discovery resilience ([candidate_discovery.py](../../../backend/app/agents/planner_agent/candidate_discovery.py), [runtime.py](../../../backend/app/agents/planner_agent/runtime.py)):** Handled `ProviderError` / `ProviderAuthError` cleanly inside `retrieve_candidates` so partial provider failures preserve anchors and already-retrieved candidates instead of crashing.
7. **Intentional free interval vs explicit free day ([tools.py](../../../backend/app/agents/planner_agent/tools.py), [draft_progression.py](../../../backend/app/agents/planner_agent/draft_progression.py)):** Added explicit `kind="free_day"` on `IntentionalFreeTimeInput`; intra-day intervals (`rest`, `meal_open`, `flexible_exploration`, `buffer`) no longer justify leaving an entire day empty. Also ensured fully valid drafts (`last_validation.is_valid=True`) are not cut off as `incomplete` before `submit_planner_outcome(status="completed")`.

## Offline Preflight Evidence (`pa05g3_1_real_provider_preflight_v1`)

| Case | Simulated HTTP (`geo / places / route / llm`) | Discovery Funnel (`raw -> uniq -> elig -> short`) | Verified Routes | Tier (`status`) | Privacy Leaks |
| --- | --- | --- | --- | --- | --- |
| `G31-A` Anchored Chicago | `3 / 6 / 4 / 1` | `29 -> 9 -> 6 -> 5` (`1` dup alias, `1` out-of-radius) | `4/4` (`37 min`) | `provisional_draft` (`incomplete`) | `0` |
| `G31-B` Open-ended Lisbon | `1 / 4 / 2 / 1` | `12 -> 8 -> 8 -> 6` | `2/2` (`8 min`) | `provisional_draft` (`incomplete`) | `0` |
| `G31-C` Open-ended Paris (unseen) | `1 / 4 / 4 / 3` | `11 -> 7 -> 7 -> 7` | `4/4` (`111 min`) | `completed` (`completed`, `is_valid=True`) | `0` |

All four degraded controls (`routing_timeout`, `routing_rate_limit_429`, `routing_invalid_json`, `places_partial_timeout`) degraded honestly to `provisional_draft` (`incomplete`, `0` privacy violations, required anchors preserved).

## PA-05G.3.2 live closeout

The one-shot run on 2026-12-19 used implementation SHA `8bc9549f8bcf2cc5e42ae2954b11de017708f648`. The [marker](../../../backend/evals/reports/pa05g3_2_real_provider_live_v1/live_started.json) records the execution SHA and start time. The [frozen manifest](../../../backend/evals/reports/pa05g3_2_real_provider_live_v1/frozen_manifest.json) has configuration digest `7db97083ef20b52627ca118f3d4a15647ddf578ba6de560be7ac2b8d607ce447`. Its historical authorization fields remain unchanged. The [summary](../../../backend/evals/reports/pa05g3_2_real_provider_live_v1/summary.json) and [itinerary output](../../../backend/evals/reports/pa05g3_2_real_provider_live_v1/itineraries.md) preserve the actual results. No itinerary was installed in any city. There are no day schedules to display.

### Preflight and accounting

The branch started at origin/main after #174 and #175. No prior G.3.2 live directory or marker was found in local reports or Git history. The unrelated untracked smoke document was left alone. Windows CRLF conversion changed the runner's raw digest. Restoring the exact Git blob produced the required runner SHA `b4a8f92b9cb035bdb2aa8fc6396bf36d384a3ce86ad5f42ade3b2611a102149d` with no Git content change. The runtime digest matched `df365e92aefe0355927398745278c165b170a18f455fd79063ae5e85cb3ee684`. Existing credential loading reported both providers configured without exposing values. The committed manifest passed `verify_frozen_manifest`.

The focused integration suite passed 9 tests, including the full temporary-output MockTransport success path and one-shot/partial-evidence checks. The network fence recorded zero external attempts. Harness validation and doctor passed, as did the research check (28 tests) and evaluation check (33 tests). The first evaluation check failed because local dotenv supplied credentials to a test expecting none. It passed with dotenv disabled and provider variables isolated for that check. No separate credential probe was performed.

| Case | Live HTTP geo / places / details / routing / model | Input / output tokens | Cache hit / miss | Conservative USD | Elapsed |
| --- | --- | --- | --- | --- | --- |
| Chicago | 3 / 6 / 0 / 0 / 2 | 16,436 / 4,096 | 4,864 / 11,572 | 0.009846 | 56.315 s |
| Lisbon | 1 / 4 / 0 / 0 / 2 | 13,618 / 4,096 | 4,608 / 9,010 | 0.0090006 | 23.909 s |
| Paris | 1 / 4 / 0 / 0 / 2 | 13,799 / 4,096 | 4,352 / 9,447 | 0.0090549 | 40.453 s |
| Total | 5 / 14 / 0 / 0 / 6 | 43,853 / 12,288 | 13,824 / 30,029 | 0.0279015 | 120.677 s summed |

There were 25 actual external attempts, including 19 provider HTTP calls, and zero blocked attempts. The six recorded model responses had HTTP 200. The summary does not report provider HTTP failure statuses or Geoapify credits. Discovery recorded provider error counts of 1, 0 and 2 respectively. No post-draft calls or time to first draft were recorded. No planning tool executed according to the recorded tool-name lists. The model cost is a conservative estimate at the frozen peak rates, below the $0.20 cap.

### Discovery and actual product results

| City | Raw / unique / eligible / shortlist | Recorded category distribution | Geographic groups | Result |
| --- | --- | --- | --- | --- |
| Chicago | 75 / 59 / 34 / 12 | heritage 1, entertainment 4, building 4, accommodation 2, natural 1 | near Art Institute 7, near Architecture Center 2, other areas 3 | incomplete, tier none |
| Lisbon | 60 / 57 / 54 / 12 | highway 1, catering 7, access 1, entertainment 1, fee 1, leisure 1 | areas 2 / 1 / 4 contain 10 / 1 / 1 | incomplete, tier none |
| Paris | 30 / 29 / 24 / 12 | entertainment 10, building 2 | areas 1 / 2 contain 7 / 5 | incomplete, tier none |

Chicago resolved the Chicago Architecture Center in the recorded required-anchor list. The Art Institute appears in geographic group labels, but the required-anchor list does not show it as resolved. Neither anchor was scheduled. Chicago recorded 36 rejections, including 11 below relevance threshold, 2 duplicate anchors and radius exclusions. Lisbon recorded 28, including 25 below threshold, 1 duplicate alias and 2 radius exclusions. Paris recorded 16, including 11 below threshold and 5 radius exclusions. Counts are the observer's values and need not form a simple partition of unique candidates.

The public shortlists were as follows. These are candidates shown to the model, with no selected experiences.

- Chicago — Grant Park, Art of Imagination, Chicago Theatre, Residence Inn Chicago Downtown/Loop, South Side Community Art Center (SSCAC), Field Museum, Iarca, Crown Fountain, Pritzker Military Museum & Library, The Drake Hotel, Chicago Union Station, Bridgeport Art Center.
- Lisbon — Miradouro Sophia de Mello Breyner Andresen, Verso Coffee, Jardim do Caracol da Penha, Museu Miguel Bombarda, Ola Nepal House, Farol, Martinho da Arcada, Jardim Botânico de Lisboa, Pepe & Oliva, Favela Lx, Tapada das Necessidades, O germano.
- Paris — Centre Paris Animé Musidora, Centre Paris Anim' Bessie Smith (ex Reuilly), Maison des ensembles, Espace Louise Michel, La Manufacture 111, La Fab., 2.13pm, L'aiguillage, Ateliers d'Artistes de Belleville, Galerie Keller, Ellia art gallery, L Galerie.

Each case records empty semantic intents, no omitted-selection reasons, `MISSING_DRAFT`, `validation_is_valid=false` and `invalid_tool_call_unrecovered`. Both model turns named `update_planning_skeleton` and reported 2,048 output tokens each. All shortlist entries remain unscheduled. There are no recorded visit durations, priorities, free intervals, meal breaks, start or end times, preference-aligned selections or claims to assess. No route legs were required by an installed schedule, bound or verified. The zero recorded walking minutes cannot establish walking burden or route coverage. No routing calls were made. Unknown price and hours counts are zero on empty drafts and do not establish factual coverage.

The privacy audit recorded zero provider or model outbound violations. No unexposed selected IDs or false completions were recorded. Chicago's required anchors were not preserved. Independent validation rejected all three missing drafts. Protected commitments, fixed durations, scheduling conflicts and practical opening hours cannot be assessed from absent schedules. No Geoapify credit telemetry was reported.

### Offline comparison

| City | Offline attempts / model | Offline shortlist / verified legs / walk | Offline result | Live attempts / model | Live shortlist / verified legs | Live result |
| --- | --- | --- | --- | --- | --- | --- |
| Chicago | 14 / 1 | 5 / 4 of 4 / 37 min | provisional draft | 11 / 2 | 12 / none scheduled | missing draft |
| Lisbon | 8 / 1 | 6 / 2 of 2 / 8 min | provisional draft | 7 / 2 | 12 / none scheduled | missing draft |
| Paris | 12 / 3 | 7 / 4 of 4 / 111 min | completed | 7 / 2 | 12 / none scheduled | missing draft |

The [offline preflight](../../../backend/evals/reports/pa05g3_1_real_provider_preflight_v1/summary.json) used mocked provider and model responses. Live discovery produced larger shortlists, with accommodation and transport entries in Chicago, food-heavy Lisbon results and entertainment-heavy Paris results. No live semantic selection or scheduling occurred, so schedule density and route quality cannot be compared. The live run used more model calls in Chicago and Lisbon, fewer in Paris, and no routing requests. The offline validator had drafts to evaluate. This comparison cannot isolate causal effects of provider data or model behavior.

### Product review and causes

Engineering judgment classifies all three as **weak starting point**. The lists contain plausible public places, but a traveler received no usable schedule. These are qualitative judgments from the recorded shortlist, with no measured satisfaction or verified visit details.

| City | Strongest candidate | Weakest candidate | Most important missing experience | Most important unresolved fact | Suggested improvement |
| --- | --- | --- | --- | --- | --- |
| Chicago | Grant Park complements the requested art visit | The Drake Hotel is weakly aligned with the stated interests | Both required visits in a usable two-day plan | Art Institute anchor resolution | Check anchor resolution and compact draft installation offline |
| Lisbon | Miradouro Sophia de Mello Breyner Andresen suggests a photography stop | A food-heavy list offers limited historic neighborhood variety | A paced neighborhood walk with a local meal and rest | Whether candidates fit a coherent walking route | Verify diversity and relaxed scheduling after draft installation |
| Paris | Ateliers d'Artistes de Belleville suggests local art discovery | Generic gallery entries provide weak differentiation | An architecture visit and neighborhood exploration | Whether the shortlisted buildings are relevant public visits | Check category ranking and public-visit relevance offline |

No scheduling decision was installed in any city, so the most inconvenient outcome is the missing schedule itself. Visit lengths, meal timing, walking burden, backtracking and editing effort remain unmeasured. The listed candidates are suggestions from provider labels, without verified hours, prices or suitability.

The confirmed failure is runtime progression after unrecovered invalid tool calls (I). Both model turns hit the output-token ceiling while naming the planning-skeleton tool, with no tool execution or draft. Truncated JSON is a plausible model or tool-argument size explanation (E/I), but the live summary does not record finish reasons or argument diagnostics, so the precise cause is unresolved. Provider coverage and ranking (A/D) warrant review given category concentration and recorded provider errors. Chicago anchor resolution (B) is incomplete in the observer. There is no evidence of a scheduling, routing or validation defect after draft creation (F/G/H), since those stages were not reached. No quota, latency deadline or runner defect is established (J/K).

Priorities are to reproduce invalid tool arguments offline using the existing schema and token limit, verify bounded recovery and compact draft progression offline, then inspect anchor resolution and candidate diversity using controlled tests. Defer PA-05H pending a narrowly justified backend correction and offline evidence. No further live attempt or production activation is authorized.

## PA-05G.3.2 frozen limits

- **Models & providers:** `deepseek-flash` (`thinking=disabled`, `temperature=0.2`, `max_output_tokens=2048`), Geoapify Places v2 / Geocoding v1 (`GEOAPIFY_API_KEY0` or `GEOAPIFY_API_KEY`), Geoapify Routing v1 (`GEOAPIFY_API_KEY1` or `GEOAPIFY_API_KEY`); web search & fetch disabled (`0` calls).
- **Ceilings (per case / total across 3 cases):** main model `3 / 9`, geocoding `4 / 12`, places `7 / 21`, place details `2 / 6`, routing `8 / 24`, combined external `21 / 63` (takes precedence over sum of endpoint ceilings), retries `0`, timeouts `20s` provider / `45s` model / `120s` case deadline, DeepSeek conservative model spend cap `$0.20 USD` (pre-dispatch reservation via `G3CostAndWireGate`; missing telemetry never treated as `$0.00`; the shared ledger counts HTTP attempts across both Geoapify transports and DeepSeek. Geoapify credit consumption requires separate accounting).
- **Runner:** `backend/evals/planner/pa05g3_eval.py` (offline by default; `--live --owner-authorized` validates authorization, non-existent one-shot live directory, full frozen manifest integrity across source digests + `model_config` + `runtime_options` + `live_budget` + `pricing_reference` + `case_fingerprints_sha256` + `config_digest_sha256`, local credentials, and gate construction **before** creating `live_started.json`; captures actual workspace route evidence and discovery funnel via `G3WorkspaceObserver` and persists sanitized partial results after each case).
## PA-05G.3.5 final-turn hardening

The offline graph reproduced a missing draft after the third authorized model response. The skeleton revision was accepted while the lifecycle remained active, but progression stopped at the model-call limit. The accepted skeleton tool response now scopes permission to finish deterministic processing. Model reservations, tool charges, research budgets, lifecycle checks and the eight-attempt construction bound remain enforced.

The Geoapify conversion retains structured categories in tags. Supported subtypes can supply conservative category estimates. A castle can receive one editable recommendation without a deterministic duration. Broad or conflicting categories remain unresolved, and timed activities and confirmed commitments remain protected. The model prompt, compact tool schema and repair feedback use the same duration guidance.

The [before trace](../../../backend/evals/reports/pa05g35_final_turn_before.json) and [offline hardening evidence](../../../backend/evals/reports/pa05g35_final_turn_after.json) capture the three-turn progression, category matrix and serialized guidance. Run `python -m evals.planner.pa05g35_final_turn` from the backend directory to regenerate the latter with mocked HTTP. The shared observer now records allowlisted subtypes, duration sources, readiness and repair events.

The simulated estimates demonstrate progression only. Repeated 09:00, 14:00 and 18:30 starts and apparent idle gaps remain a future product-quality observation. No scheduling objective was changed. No live experiment was run or authorized.
## PA-05G.3.6 live duration revalidation

The Owner authorized one sequential three-city run on 2026-12-19. The [frozen preflight](../../../backend/evals/reports/pa05g3_6_duration_preflight_v1/frozen_manifest.json) retained the G.3.4 model, budgets, cases and runtime options. Execution used commit `564fd590e6a1f57fbeafbd9c58af32da0822b4da`. The [live review](../../../backend/evals/reports/pa05g3_6_duration_live_v1/review.md) links the retained one-shot marker, sanitized summary and itineraries.

All three cases installed provisional drafts. The model supplied 21 duration recommendations and 17 activities were scheduled. All 11 scheduled route legs were verified. Independent validation retained unknown opening hours and a Chicago constraint review. The duration repair opportunity was not needed in this run.

The run used 7 model calls and 31 provider requests. Conservative model cost was USD 0.0135894. No privacy violations or blocked requests were recorded. Provider credit charges remain unmeasured. Further live execution requires separate authorization.

### G.3.6 evidence delivery

The [full daily itineraries](../../../backend/evals/reports/pa05g3_6_duration_live_v1/itineraries.md) and [evidence analysis](../../../backend/evals/reports/pa05g3_6_duration_live_v1/evidence_analysis.md) retain the observed durations, incoming walks, unknown facts, latency and gap bounds. Chicago's projected required-constraint review includes an unverified public budget ceiling. The original constraint code was not retained.

The frozen manifest and one-shot marker remain unchanged. All three drafts are provisional. Model claims about prices and proximity need independent verification. Production behavior is unchanged, the live authorization is consumed, and PA-05H remains deferred.
