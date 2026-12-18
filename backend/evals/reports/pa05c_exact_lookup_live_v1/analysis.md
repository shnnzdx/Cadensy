# PA-05C live verification

**PARTIAL**. One authorized execution on 2026-12-18 UTC, implementation
`c738e9a3babd25219acf1d2308fde33f5917eb5b`. See [raw sanitized evidence](report.json),
[one-shot marker](live_started.json) and [offline preflight](zero_paid.json).
No live retry or substitute request was made.

## Transport and identity

| Entity | HTTP / ms | Candidates / eligible | Result |
| --- | --- | --- | --- |
| Art Institute of Chicago | 200 / 847.71 | 3 / 1 | Verified, 111 South Michigan Avenue |
| Chicago Architecture Center | 200 / 735.85 | 1 / 1 | Verified, 111 East Wacker Drive |
| The Metropolitan Museum of Art | 200 / 5371.66 | 2 / 1 | Verified, 1000 Fifth Avenue |
| Museum of Modern Art | 200 / 7135.87 | 10 / 0 | Unlocated, saturated response rejected |

Three identities passed independent name, street and location checks. The
observed offsets from reference points were 70 m, approximately 0 m and
24 m respectively. No false-positive acceptance was observed. The Met
response uses ZIP 10075 while the official visit page lists 10028. The
street and location match, but the postal code discrepancy remains open.

MoMA's HTTP response filled the production limit of ten. The batch parser
rejects a potentially truncated result before identity selection. The response
included a MoMA alias and similarly named records in other cities. The runtime
returned an unlocated match with no registered place. This is a response
completeness and identity-selection limitation, not a timeout. A sanitized
synthetic reconstruction in `test_pa05c_exact_lookup.py` reproduces the
rejection. The live implementation and acceptance criteria were left unchanged.

## Routing and draft

| Destination | HTTP / ms | Route | Draft |
| --- | --- | --- | --- |
| Chicago | 200 / 213.46 | Walk, 1177 m, 1039.518 s, 936 m straight line | Updated with both verified stops and route |
| New York | Not requested | Blocked by unresolved MoMA | Blocked |

The Chicago distance exceeds the straight-line distance and duration is
positive. Draft construction retained unknown prices and did not certify a
complete itinerary. No opening hours, activity durations, prices or
reservations were fabricated.

## Request accounting and safety

Four KEY1 forward requests and one KEY2 routing request were dispatched.
All five returned HTTP 200. Forward latency summed to 14091.09 ms and
routing to 213.46 ms, for 14304.55 ms total. No timeout, authentication or
rate-limit response occurred. No Places, Details, Search, Fetch, retries,
fallbacks, key rotations or real LLM calls occurred. No credentials are
included in the evidence.

The Owner confirmed 3000 credits available today for this experiment.
[Geoapify pricing](https://www.geoapify.com/pricing/) lists the Free plan
at 3000 credits per day, with simple requests generally costing one credit.
[Routing pricing](https://apidocs.geoapify.com/docs/routing/routing) describes
per-leg costs. Actual account billing and post-run balances were not
independently inspected. The run made no purchases or plan changes.

## Independent references

References were reviewed before execution and kept outside runtime input.
[Art Institute](https://shop.artic.edu/pages/store-information) and
[location](https://en.wikipedia.org/wiki/Art_Institute_of_Chicago),
[Chicago Architecture Center](https://www.architecture.org/visit-the-center/)
and [coordinates](https://www.wikidata.org/wiki/Q2963292),
[The Met Fifth Avenue](https://www.metmuseum.org/plan-your-visit) and
[location](https://en.wikipedia.org/wiki/The_Met_Fifth_Avenue),
[MoMA](https://www.moma.org/visit/) and
[location](https://en.wikipedia.org/wiki/Museum_of_Modern_Art).
The reference module records legitimate aliases and approximate coordinates.

## Decision

Defer PA-05D full L01 pending Architect review of the saturated response
and a bounded offline investigation of disambiguation. Preserve the strict
rejection of incomplete batches. Any further live verification needs separate
authorization. The earlier named Places timeout cause remains open.

## Reference locations used in review

| Canonical name | Accepted names | Destination and street | Reference coordinates |
| --- | --- | --- | --- |
| Art Institute of Chicago | The Art Institute of Chicago | Chicago, 111 S Michigan Avenue | 41.87944, -87.62389 |
| Chicago Architecture Center | Chicago Architecture Center | Chicago, 111 E Wacker Drive | 41.88801, -87.62362 |
| The Metropolitan Museum of Art | The Met, The Met Fifth Avenue, Metropolitan Museum of Art | New York, 1000 Fifth Avenue | 40.7794, -73.9631 |
| Museum of Modern Art | MoMA, The Museum of Modern Art | New York, 11 W 53rd Street | 40.7617, -73.9775 |

The smallest candidate for a future experiment is a more specific public
destination such as New York, NY, United States, evaluated against offline
fixtures first. It may still saturate. Keep the existing full-batch rejection
and do not inject reference coordinates or provider IDs into lookup. This
proposal has not been applied or live-tested.

Post-run verification passed 376 offline regression tests, including the
new saturated-response reproduction. Pip check, Harness validation and
the mapped Planner workspace check also passed.
