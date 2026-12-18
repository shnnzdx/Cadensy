# PA-05B — Production-equivalent exact entity resolution

The implementation is available through the router's explicit `exact_lookup_enabled` option. Runtime composition leaves it disabled. Architect acceptance is required before changing the default or running a live experiment.

## Architecture findings

The legacy exact-name path in the router reads the place cache, then still calls Places when configured. Without coordinates, the Geoapify adapter first geocodes the city and then searches 14 category families. Sync and async use separate request implementations. Discovery retains its existing category and spatial behavior.

The existing `PlaceEvidence` and `PlaceEntityMatch` contracts now support strict identity verification through the existing resolver. Forward Geocoding supplies provider identity, address, city, country, result type, coordinates and optional confidence and aliases. The strict path requires a compatible name and destination, street and city in the address, valid coordinates and a provider ID with matching provenance. It accepts named buildings as well as amenities and POIs. Multiple branches, conflicting IDs and incomplete competing records block resolution. Confidence never breaks ties. Web-only candidates remain non-navigable.

The router reuses verified target-specific evidence and isolates its run-scoped cache by name and destination. Concurrent requests for the same target share an in-flight result. Unrelated cache entries do not suppress lookup. Ambiguous results cannot seed routes, and duplicate or invalid endpoints are rejected before routing. Place Details remains optional enrichment. The existing HTTP clients, status classification, diagnostics, request budget, lifecycle deadline and cancellation boundaries are reused.

The public-name exception uses the scoped guard created from explicitly public requirements. Credentials, protected identifiers and constraints remain checked. Arbitrary suffixes and unauthorized names are rejected. Existing fact templates and URL validation remain in place.

## Request comparison

| Synthetic scenario | Legacy | Proposed |
| --- | --- | --- |
| Uncached name without coordinates | City geocode, then named Places across 14 categories | One forward geocode with name and destination |
| Verified target in local cache | Places path still runs when configured | Zero provider requests |
| Unrelated cached place | Provider lookup still runs | One forward geocode |
| Scoped discovery with coordinates | One Places request | One Places request |
| Timeout or HTTP error | Existing behavior | One attempt, no fallback or retry |

The forward request allows up to ten results and rejects a full result page as potentially truncated. No type filter is sent. Destination text disambiguates the query and returned geographic fields are checked independently. No latency improvement is established by mocked timings. The provider's [Forward Geocoding](https://apidocs.geoapify.com/docs/geocoding/forward-geocoding/) and [Places](https://apidocs.geoapify.com/docs/places/) documentation describes the separate request controls.

## Changed responsibilities and verification

- `contracts.py` carries geographic identity fields and geocoding provenance.
- `providers.py` implements the bounded sync and async forward requests and parses responses.
- `entity_resolution.py` verifies identity and preserves ambiguity. `router.py` owns selection, cache, accounting and endpoint checks.
- `security.py` and `goal_visibility.py` retain the scoped public-name guard. `tools.py` commits only resolved evidence on the selected path.
- `test_pa05_exact_entity_resolution.py` covers unique names and aliases, branches and ID conflicts, city and country mismatch, missing and invalid evidence, empty and malformed responses, 401/403/429/500, timeout variants, cancellation and deadlines, cache isolation, sync/async parity, privacy, provenance, request bounds, discovery and routing rejection.

The offline test run uses MockTransport and blocks external HTTP and DNS. The targeted Planner and PA-05 regression selection passed 141 tests. `pip check`, Harness map validation and the declared Planner workspace check passed. No live provider, LLM or complete L01 execution occurred.

## Remaining risks and decision

Provider response coverage, naming conventions, street availability and result ranking remain unverified in a live setting. Conservative matching can reject legitimate locations. Existing persisted cache records without sufficient identity metadata cannot establish a strict match. The V1 named Places timeout cause remains open.

Keep production activation disabled pending Architect review. A separately authorized experiment could check a small set of independently reviewed public names and destinations with one forward request each, recording only redacted identity and request diagnostics. Review date-specific facts independently before considering any full L01 run. No live experiment, budget change or deployment is authorized by this record.

## PA-05B.1 — Architect remediation

The Architect conditionally accepted the architecture and reproduced two identity defects. Runtime selection also required integration. The earlier implementation and verification above remain the PA-05B checkpoint.

### Reproduction and fixes

- Strict resolution ignored address and coordinate hints. Six new regression cases failed before the fixes, including contradictory addresses, distant coordinates, partial coordinates and warm-cache conflicts in both execution modes.
- Strict resolution now compares address tokens after common street abbreviation normalization and checks complete, finite coordinate hints. The 350 m tolerance follows the existing resolver's proximity threshold and allows entrance or centroid variation. Contradictions and incomplete hints block navigation. Legacy matching remains unchanged.
- Warm cache returned before considering newly read local evidence. The router now combines current, cached and previously observed records before deciding. Conflicts persist for the run, invalidate cached authorization and block affected routes. Destination scope is preserved. Concurrent requests share the pending result and include evidence observed while waiting.
- An additional regression reproduced a queued cancellation being counted as a request. Reservations now protect the budget while waiting, and the request counter advances at the adapter invocation boundary. Cancellation releases the reservation.

### Runtime selection

Both `run_planner_agent` and `run_planner_agent_async` accept the keyword `exact_lookup_enabled=True`. The default remains false. The option passes directly to the existing research router and requires no environment setting. A separately authorized isolated evaluation can select it through the same argument.

The evaluation-only Geoapify failover wrapper delegates exact lookup to its primary adapter without key rotation or fallback. Missing exact capabilities return a controlled error. Legacy discovery and its existing failover behavior remain available.

### Offline evidence

The new regression suite exercises two synthetic destinations with building and amenity records. A deterministic agent stub invokes the actual Planner tools through both runtime entry points. Public requirements authorize the names and fact templates, protected suffixes remain blocked, and the tools register verified evidence, request a route and construct a draft. Contradictory hints prevent subsequent routing. The selected path issues two forward requests and one routing request in this scenario. The default path retains the city geocode and named Places request.

The targeted PA-05 and Planner regression selection passed 162 tests with zero skips. Tests blocked external HTTP and DNS and used MockTransport. `pip check`, Harness validation and the declared Planner workspace check passed. No live probe, real provider request, real LLM call or full L01 ran.

### Remaining risks

Conservative address matching and the 350 m threshold can reject valid hints. Live provider coverage and ranking remain unverified. The V1 timeout cause remains open. Keep production selection disabled and await Architect acceptance. A separately authorized bounded experiment can verify a small independently reviewed set of public names, address hints and coordinates using one forward request per uncached identity. Review redacted evidence before considering any full evaluation.

### CI compatibility correction

The first CI run reported one failure in the protected-anchor routing test. Its injected legacy router lacked the new selection attribute. Tool composition now treats an absent attribute as disabled. The failing test and 52 focused tests passed after the correction.

## PA-05B.2 — Entity invalidation consistency

The Architect accepted the PA-05B.1 identity and routing remediation and identified a downstream eligibility gap. Historical verified places could still satisfy draft and completion checks after their identity was blocked.

### Responsibilities and evidence

- The run-scoped EvidenceStore retains historical evidence and records invalidated place IDs separately. The router updates this set under its exact-resolution lock. Repeated invalidation is idempotent and separate runs have independent stores.
- Draft updates reject invalidated stops and route endpoints with structured IDs. Identity conflicts clear cached validation and completion bindings while preserving the draft for repair.
- Completion checks, effective facts, independent validation and optimization use current eligibility. Invalidated activities retain their position in the draft and project as unverified with unknown costs. Existing route evidence cannot authorize an invalidated endpoint.
- Snapshot recovery preserves invalidations. Optimization and handoff fingerprints include invalidations when present. Repair diagnoses the new validation finding as requiring evidence review.
- The original runtime reproduction failed in all four sync/async and destination combinations before the fix. The same matrix now passes, including cached lookups, unrelated entities, snapshot isolation, stale routes and forced completion proposals.

### Verification and limits

The selected offline Planner, PA-05 and privacy suites passed 363 tests. The focused regression and projection checks passed 32 tests. External HTTP and DNS were blocked for the full offline selection. Pip check, Harness validation and the mapped Planner workspace check passed. Database integration is covered by GitHub CI.

No real provider or LLM calls, live probes, full L01, production activation, key rotation, model, timeout or budget changes, merge or deployment occurred. Live provider behavior remains unverified. Await Architect acceptance before live execution.


## PA-05C — Bounded live verification

The [single authorized live run](../../../backend/evals/reports/pa05c_exact_lookup_live_v1/analysis.md)
returned PARTIAL. Three of four identities passed independent review and
Chicago produced a valid walking route and draft. MoMA returned a full
ten-result batch, which the production parser rejected. New York routing
was blocked. Five HTTP requests returned 200, with zero real model calls.

The implementation and strict acceptance rules remain unchanged after the
live run. A sanitized offline regression preserves the saturated-response
rejection. Await Architect review before PA-05D or any further live requests.
