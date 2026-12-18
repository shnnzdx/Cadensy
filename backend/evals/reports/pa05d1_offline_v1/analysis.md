# PA-05D.1 offline investigation

## Confirmed mechanisms

The sanitized PA-05D trace contains 16 tool requests, including five search_places, two get_place_details and six search_web calls. It contains six geocoding, six Places and two search HTTP requests. Four Places responses were empty. The checkpoint reports the main-model limit and no draft. Five tool results were blocked and both details results were web_only_unlocated.

The router charges one logical place unit for a discovery and another when a relaxed provider fallback is dispatched. A discovery can generate two HTTP requests per logical unit. The synthetic reproduction exhausts all six units before exact lookup. An exhausted exact lookup returns budget_exceeded internally and the details projection can become web_only_unlocated. Existing tool output can carry lookup errors, but the historical action record retained only status. The web cache stores successful searches, so a blocked query can be submitted repeatedly. Public fact template guards admit only exact authorized templates through their special privacy guard.

The historical trace does not retain original arguments or per-operation budget snapshots. It cannot establish which individual calls consumed the six units or why every blocked result occurred. The synthetic reproduction establishes the starvation mechanism. It does not reconstruct unavailable original arguments. The existing state anchor already advised reserving turns but did not enforce a research boundary.

## Implementation

The explicit planning_reliability_enabled flag requires exact_lookup_enabled. Both runtime entry points keep it off by default. After public goal projection, the runtime selects only structured activity requirements also authorized for public display. It deduplicates names and resolves them in caller order through the existing router and shared identity commit boundary. Verified local evidence is reused. Once the place budget is exhausted, remaining names are deferred unless already resolved in workspace evidence. No broad fallback is performed for required identities.

The bounded state anchor retains public resolution status and eligible IDs after context compaction. It shows up to eight entries. Invalidated identities lose their IDs. The async stage runs inside the cancellation-owned task and the existing deadline. The sync stage uses the same resolution and commit rules. Discovery and detail charges now reserve units atomically alongside pending exact requests. Tool wrappers reject repeated failed queries using a run-local keyed fingerprint, expose structured recovery codes, and protect the final three model decisions from new research. Drafting, validation and outcome submission remain model decisions. Validation and completion rules are unchanged.

Opt-in diagnostics contain bounded status codes, budget snapshots, cache counts, model token counters when available and URL-free HTTP stage counts. The observer drops free-form model content and arguments. Verified grounding uses the existing redacted projection with unverified candidate keys removed.

## Comparison

See [comparison](comparison.json). A uses the previous exact-enabled behavior. B adds pre-resolution and blocked-request suppression with convergence disabled in the fixture. C enables convergence guidance and the research boundary. All use the same synthetic destination, provider responses, acceptance rules and scripted decision policy. The scripted policy responds to the guidance in C. These figures are mechanism tests and do not predict real-model performance.

The candidate validator can accept a provisional draft while required hours and prices remain unsupported. All three outcomes remain incomplete. HTTP counts are actual MockTransport invocations. Place units include relaxed fallbacks. The comparison reports repeated tool requests separately from prevented repeats.

## Risks and next experiment

A real model may ignore the guidance, choose other tools or fail to create a draft. The final-three boundary can leave missing facts unresolved. Provider ambiguity and missing evidence still require an incomplete result. HTTP diagnostics are bounded by the existing 256-event collector. Budget deltas around concurrent operations are snapshots and can overlap.

After Architect acceptance, propose a separately authorized single L01 attempt with the same model, 12 main calls, six place units, 24 tools and 120 seconds. Freeze the new implementation and configuration in a new output directory, verify quota and cost exposure first, and preserve partial evidence. No live run, key rotation, production activation, merge or deployment occurred for PA-05D.1.
