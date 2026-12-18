# PA-05C.1 offline provider refinement

The sanitized PA-05C response contained ten candidates and included the intended MoMA candidate alongside similarly named places and a film venue. The production parser rejected the full batch before identity selection. This experiment does not establish that a limit of twenty would return a complete or correct live response.

The evaluation-only adapter makes the exact limit configurable from 1 to 20. The default remains 10. A full response is reported as candidate_saturated, separately from malformed results and invalid JSON. Sync and async lookups each issue one request. The production adapter and strict resolver remain unchanged.

The experiment accepts explicit city, state and country fields from independently established destination context. It never derives country codes from names. Conflicting fields are rejected and matching candidates with incomplete boundary evidence remain ambiguous. Duplicate provider IDs with conflicting identities also remain ambiguous.

Aliases require both provider metadata and a caller-reviewed independent source binding the alias to the canonical name. Named film and other sub-venues cannot inherit the parent identity through an alias. The existing strict resolver still checks geographic identity, provenance, address, coordinates, competing branches and invalidation protections. Confidence alone never establishes identity.

Synthetic fixtures cover saturation, malformed responses, geography, multiple countries, competing branches, official abbreviations, film venues, missing and zero confidence, identity conflicts and single-request behavior. No live requests were made for this workstream. The experiment is not enabled in production or in the frozen PA-05D run.
