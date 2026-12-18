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
