# PA-05H.3.2 — Product semantics and reliability decisions

Owner-approved D-H31–D-H36; these decisions supersede the open questions in
[H.3.1](../tasks/pa05h3-1-failure-attribution-and-offline-reproduction.md).
Cadensy remains a pre-launch single-developer application with zero existing
users. Simplicity, privacy and useful schedules outrank speculative infrastructure.
The approved direction is Adaptive Hybrid Architecture: one existing Planner,
deterministic scheduling and independent validation, authoritative worker,
evidence and CW V2. No new agent/runtime, solver or database.

| Decision | Approved direction | Scope in H.3.2 |
| --- | --- | --- |
| D-H31 | Ordinary walking ceiling is planned transfer walking per day, not total actual walking. | Explicit scope; shared deterministic evaluation, preserving unknowns and legacy meaning. |
| D-H32 | Specific must-visit and optional preferred places are distinct from general/custom interests. | Separate existing preference payload extension; use existing verified entity and completion/protection paths. |
| D-H33 | Authorized de-identified interest summary, with local constraints independent of external disclosure and provider-query approval. | Explicit conservative per-selection/request permissions; verify actual HTTP bodies. |
| D-H34 | Automatically recover affected routes after committed collaborative edits. | Future; preserve evidence invalidation and recovery seams, no automatic enrichment. |
| D-H35 | Risk-based final approval. | Future; existing evidence and export gates stay intact, apart from D-H31 consistency. |
| D-H36 | Standard quality planning is the future default experience; value over minimizing API calls. | Future; no new profiles, production activation or live requests in H.3.2. |

## Rationale and trade-offs

Whole-day walking includes venue interiors and spontaneous movement which the
system cannot verify. Explicit planned-transfer semantics is meaningful and
testable; an old ambiguous or explicit whole-day constraint cannot be silently
treated as satisfied. A known partial lower bound above a ceiling is a genuine
violation even if additional evidence is missing.

A custom interest is a soft signal even when its wording names a venue. An
explicit must-visit is an independently checked planning requirement; a
preferred venue remains optional. Bookings still use protected commitments.
The external model's semantic selection benefits from authorized summaries,
but neither saving preferences nor group-visible constraints authorizes
arbitrary private-text query or disclosure. When authorization or evidence
cannot safely resolve a requirement, clarify rather than fabricate or omit it.

Strict lexical filtering conflates lack of a verified interest match with
lack of a viable nearby candidate. Retain bounded neutral/potential alternatives
subject to the existing hard filters and distinguish match coverage.
An outcome tool call is not authoritative persistence; recover boundedly when
a missing prerequisite is correctable and keep actual publication authoritative.

See the [frontend contract](../tasks/pa05h3-2-preference-contract.md) and
[implementation and offline evidence](../tasks/pa05h3-2-planner-input-and-reliability.md).
Historic Stage B Chicago and Lisbon causal attribution remains unknown;
reconstructed controls are not historical replays. Any new live run requires
fresh Owner authorization.
