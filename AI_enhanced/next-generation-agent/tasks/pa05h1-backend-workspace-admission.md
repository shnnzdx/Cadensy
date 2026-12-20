# PA-05H.1-BE — Initial Workspace admission

## Decision and boundaries

An eligible initial itinerary enters the existing CW V2 Workspace in the
generation transaction. Planner completion, Workspace admission and final
approval remain separate. An incomplete Planner result remains incomplete.
No review page, publish action, new tables or production defaults are added.

Previously the runtime handed off only completed candidates and publication
required strict completion. A publication-only overlap exception also
allowed final approval with other blocking issues. The new opt-in provisional
handoff retains the complete server-side snapshot and the existing strict
handoff remains available. Admission revalidates the same evidence and
fingerprints at the locked write boundary. The existing transaction creates
Plan items, Time cards, changes, evidence and Workspace cards. Authorization,
input and revision fencing, idempotency, cancellation and run ownership
remain in the existing publication path.

## Admission

Completed candidates retain strict validation. An incomplete candidate needs
an independently checked, intact draft and clean execution. A main model
call limit may be accepted only with a draft installed before the limit,
completed cleanup, no cancellation or deadline, and no unfinished tool work.
Other interruptions, tool or summary limits, and failures are rejected.

The only deferred blocking findings are unknown opening hours and insufficient
required budget evidence. Unknown optional prices, supported self-paced
duration estimates, sparse days and long gaps do not themselves block
admission. Known violations, missing identities or required activities,
unverified transitions, overlapping or impossible schedules, unresolved
fixed durations, stale or corrupted evidence and unknown errors are rejected.
Unresolved explicit Planner fact requirements are rejected because the
current product contract cannot bind and resolve those named requirements
reliably after edits. Required day coverage and explicit skeleton blockers
remain enforced by the existing validator.

## Evidence and approval

Publication records the original outcome, admission class, safe review
categories and required-hours card IDs alongside the existing fingerprint
and participant count. Activity evidence records allowlisted duration
provenance and bound price and hours states. Current validation rechecks
current cards, route bindings, hours and budgets. Editing or removing a
required-hours card cannot erase the obligation. Losing publication metadata
blocks validation when the durable generation or idempotency record identifies
a Next Planner publication.

All final approvals require a fresh passing validation, including legacy
plans. Overlap remains advisory during editing and blocks approval. Export
continues to validate under the existing revision and membership locks.
Invitation closure remains a historical lifecycle event.

## Proposed H.2 projection

Expose only safe, current values through the authorized Workspace projection.
A minimal proposed shape contains `planner_outcome`, `admission`,
`review_categories`, and per-card `duration_source`, `price_state`,
`opening_hours_state` and `route_state`. Budget review can be represented
as a category without limits or member identities. Derive states from current
bindings and validation. Mark invalidated evidence unverified. Use
`not_checked` or `checked_not_found` only if explicit retained evidence
establishes the history. Existing records cannot reliably distinguish those
two states, so use `unverified` where history is unavailable. Estimates
remain labeled as estimates. No public API is added here.

The current final-plan validation endpoint returns `pending_approval` with
empty issues before approval completes. The strict approval gate requires
current validation to pass first. H.2 must provide authorized users with a
privacy-safe explanation of blocking issues for the current revision before
approval. Reuse existing validation and projection services where possible.
This integration is deferred to H.2.

## Remaining limits

There is no trusted evidence refresh or resolution workflow in this phase.
Manual price edits do not establish verified prices. Required hours for
removed cards fail closed until a later authorized resolution mechanism is
available. Named fact requirements remain non-deferrable. Loss of both
publication metadata and its durable records cannot be detected from
legacy cards alone. H.2 can surface safe uncertainty; H.3 needs a trusted,
revision-bound way to resolve it.

Three-city tests use synthetic places, schedules and routes. Chicago covers
an anchor, budget uncertainty and the main-call limit. Lisbon covers sparse
scheduling, verified transfer and estimated duration. Paris covers a long
gap, verified transfer and unknown hours. These fixtures are not the original
live candidates from PA-05G.3.6. No live model, travel provider or paid
experiment is used.
