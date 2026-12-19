# PA-05G.3.1 · Real Provider Integration & End-to-End Readiness

[Architect handoff](../HANDOFF.md) · [Evaluation evidence](../EVALUATION_EVIDENCE.md) · [Discovery decision](../decisions/05c-discovery.md) · [Preflight summary](../../../backend/evals/reports/pa05g3_1_real_provider_preflight_v1/summary.json)

**PA-05G.3.1 offline integration & preflight complete (`0` live LLM calls, `0` real provider HTTP calls, `$0.00` spent).** PA-05G.3.2 live execution awaits separate Owner authorization.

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

## Proposed PA-05G.3.2 Live Execution Budget (Not Yet Authorized)

- **Models & providers:** `deepseek-flash` (`thinking=disabled`, `temperature=0.2`, `max_output_tokens=2048`), Geoapify Places v2 / Geocoding v1 (`GEOAPIFY_API_KEY0` or `GEOAPIFY_API_KEY`), Geoapify Routing v1 (`GEOAPIFY_API_KEY1` or `GEOAPIFY_API_KEY`); web search & fetch disabled (`0` calls).
- **Ceilings (per case / total across 3 cases):** main model `3 / 9`, geocoding `4 / 12`, places `7 / 21`, place details `2 / 6`, routing `8 / 24`, total external `21 / 63`, retries `0`, timeouts `20s` provider / `45s` model / `120s` case deadline, DeepSeek conservative model spend cap `$0.20 USD` (Geoapify credits tracked separately as HTTP counts).
- **Runner:** `backend/evals/planner/pa05g3_eval.py` (offline by default; `--live --owner-authorized` requires non-existent one-shot live directory, matching frozen manifest SHA, and local credentials).
