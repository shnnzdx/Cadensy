# PA-05G.3 · Provider integration and three-city validation

[Architect handoff](../HANDOFF.md) · [Evaluation evidence](../EVALUATION_EVIDENCE.md) · [Discovery decision](../decisions/05c-discovery.md) · [Preflight summary](../../../backend/evals/reports/pa05g3_1_real_provider_preflight_v1/summary.json)

**G.3.1 merged in [#174](https://github.com/shnnzdx/Cadensy/pull/174).** The offline preflight used real adapters with mocked HTTP responses. It made zero live requests and incurred no provider charges.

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

## PA-05G.3.2 frozen limits

- **Models & providers:** `deepseek-flash` (`thinking=disabled`, `temperature=0.2`, `max_output_tokens=2048`), Geoapify Places v2 / Geocoding v1 (`GEOAPIFY_API_KEY0` or `GEOAPIFY_API_KEY`), Geoapify Routing v1 (`GEOAPIFY_API_KEY1` or `GEOAPIFY_API_KEY`); web search & fetch disabled (`0` calls).
- **Ceilings (per case / total across 3 cases):** main model `3 / 9`, geocoding `4 / 12`, places `7 / 21`, place details `2 / 6`, routing `8 / 24`, combined external `21 / 63` (takes precedence over sum of endpoint ceilings), retries `0`, timeouts `20s` provider / `45s` model / `120s` case deadline, DeepSeek conservative model spend cap `$0.20 USD` (pre-dispatch reservation via `G3CostAndWireGate`; missing telemetry never treated as `$0.00`; the shared ledger counts HTTP attempts across both Geoapify transports and DeepSeek. Geoapify credit consumption requires separate accounting).
- **Runner:** `backend/evals/planner/pa05g3_eval.py` (offline by default; `--live --owner-authorized` validates authorization, non-existent one-shot live directory, full frozen manifest integrity across source digests + `model_config` + `runtime_options` + `live_budget` + `pricing_reference` + `case_fingerprints_sha256` + `config_digest_sha256`, local credentials, and gate construction **before** creating `live_started.json`; captures actual workspace route evidence and discovery funnel via `G3WorkspaceObserver` and persists sanitized partial results after each case).
