# PA-05H.2-FE-A — Generation experience and Workspace evidence

Owner-approved journey: Create Trip → Preferences → Generate itinerary → existing collaborative Plan Workspace → ongoing adjustments → existing Final Plan Approval. No separate draft, Publish action, local candidate editor, new global state, API, provider, dependency, or Planner change.

## Implementation boundary

Base: main at `46ae1299e4eefbb4e19db5d97c35317b47f5efbc` (merged PR #181). PR #182 was independently in review at start. Its admission/validation and proposed evidence projection are **not** treated as live API capabilities.

- **Real API path:** `PlanFeature` / `NewTripPlan` now renders `GenerationExperience` for an actual generation request/status. It consumes the existing queued/running/publishing lifecycle; uses the server's current semantic phase without percentages, inferred place names, fabricated stage completion, or timers. Destination/title/dates use existing trip cover metadata and URL/attribution sanitization. A failed/missing cover has a neutral Cadensy cartographic fallback; reduced motion stops the decorative indicator.
- Cancellation, retry, authorization, idempotency, response/version/epoch fencing, SSE invalidation, polling and success refresh stay in `TripAppState` and `useGenerationRun`. An explicit user-operated Check workspace action uses existing `refreshPlanRecovery` only after success. A generation result alone cannot mount a candidate editor; wait for the authoritative, non-initial Workspace. No new poller.
- **Fixtures only:** `PlannerEvidence.jsx` and `plannerEvidencePresentation.js` provide reusable display components, not an API adapter. They are imported exclusively from `trip/tests/fixtures/planner-evidence.jsx`, outside the production bundle. They neither authorize nor submit changes. The fixture uses simplified layout representative of existing CW V2 slots; it is not a second editor. Its mock preapproval examples are deliberately synthetic, and no private values or unsupported model descriptions are included.
- Existing TimeCard/ActivityCard lanes, Pragmatic DnD, TanStack Query, Zustand, Leaflet, comments, collaboration, manual edits, existing approval controls and server publication semantics are unchanged.

## Minimum H.2 contract for Backend Agent (proposed, not implemented)

Use the authorized current Workspace response; all fields bound to the existing workspace revision and stable card/day IDs. The generation endpoint remains unchanged. No additional evidence lookup endpoint is assumed for this phase.

| Scope | Minimum projection |
| --- | --- |
| Workspace | existing `workspace_revision`, `planner_outcome`, `admission`, allowlisted `review_categories`; safe counts and authorized target day/activity IDs where available |
| Duration | `duration_min` plus `duration_source`: user-provided, factual, model estimate, category estimate, unknown |
| Price | `price_state`: verified exact/range, estimated, not_checked, checked_not_found, unverified; optional numeric amount/range and ISO currency only when appropriate |
| Hours | `opening_hours_state`: verified available/closed **for the scheduled visit**, not_checked, checked_not_found, unverified |
| Route | `route_state`: verified walking, unverified, stale; verified leg duration and ordered card IDs for current route binding |
| Budget | safe status/category: verified within, exceeded, unverified, insufficient price data; do not expose private limits or member identities |
| Gaps | explicitly time-bound planned free time/break or verified travel; otherwise unscheduled time; optional duration/IDs |
| Commitments | safe required/protected indication scoped to authorized card, not the original private constraint |
| Preapproval | authorized explicit current-revision status (passed/blocked/unavailable), safe allowlisted issues and targets before group approval; distinguish empty pending_approval from passed |

Names/enum strings in the fixture presentation model are illustrative, not accepted production field definitions. The API should project current evidence and invalidate stale route/time bindings after edits. A price of zero is shown as zero only when explicitly supplied by the verified price state. Use `not_checked` / `checked_not_found` only when retained lookup history supports the distinction. Unknown history is unverified. A passing approval result requires an explicit current-revision status; the frontend never computes authoritative eligibility or displays raw reason codes. Existing server final approval and export gates remain the authority.

## Evidence examples

Public G.3.6 evaluation: Chicago 7 scheduled / 5 verified walking legs / 53.286s end-to-end; Lisbon 4 / 2 / 20.399s; Paris 6 / 4 / 34.238s. All provisional; durations model-estimated. Chicago sample shows a required anchor and missing prices/budget; Lisbon shows a sparse day and a planned break without inventing activities; Paris shows 285 minutes between scheduled activities after verified walk, but free-time note boundaries are not known, so label as unscheduled rather than entirely unexplained or planned free time. No private information was reconstructed. The sample cards are excerpts of the published evaluation rows, not complete itineraries. Preapproval examples of overlap, stale route and blocked budget are synthetic, not a claim about the original live cases.

## Verification and review

Local source was retrieved at the pinned commit via GitHub connector (full Git clone unavailable due TLS/network restrictions). Existing relevant frontend Node tests: 126 passed, one optional existing browser case skipped in that run. That opt-in lifecycle browser test was then run separately and passed (reload recovery, SSE loss, trip switching and authorization loss). Trip Vite build and embedded preview sync succeeded (existing large-chunk warning). Local Harness validation cannot complete because the source-only checkout lacks unrelated backend/host files; CI must validate the full repository. No live backend, provider, LLM, photos or map tile requests were sent. Browser used existing Playwright API and a temporary Chromium binary outside the repository, fetched from the package registry when the normal browser-download CDN was blocked. No repository dependency changes.

Reproduce the browser scenario from repository root with the existing frontend Playwright dependency and Trip Vite server (port 5178):
```sh
npm --prefix trip ci
npm --prefix frontend ci
npm --prefix trip run dev -- --host 127.0.0.1 --port 5178
# separate terminal, same local network:
node frontend/tests/pa05h2-generation-workspace-browser.mjs
# --before is intended only for the base source before the change.
```

The test intercepts synthetic API calls, asserts generation/cancel/retry and idempotency headers, waits for the authoritative snapshot after a succeeded status, checks independent time/activity card rendering, exercises the three evidence fixtures and navigation, and verifies mobile overflow. External requests are blocked. Screenshots below omit real cover imagery/map tiles by design; the production cover path reuses existing attributed destination assets. Physical devices, real backend integration, H.2 evidence projection and evidence refresh/resolution are not verified.

| Screenshot | Evidence |
| --- | --- |
| [01 before](screenshots/01-before-1440.png) | Base generation surface, 1440px |
| [02 after](screenshots/02-generation-1440.png) | Queued, destination fallback, 1440px |
| [03 active](screenshots/03-mid-generation-1440.png) | True research phase, 1440px |
| [04 recovery](screenshots/04-recovery-1440.png) | Cancelled and retry, 1440px |
| [05 workspace](screenshots/05-workspace-1440.png) | Actual CW V2 after synthetic authoritative handoff |
| [06 attention](screenshots/06-attention-1280.png) | Chicago fixture, 1280px |
| [07 details](screenshots/07-activity-evidence-1280.png) | Expanded evidence, 1280px |
| [08 validation](screenshots/08-preapproval-1280.png) | Synthetic approval blockers, 1280px crop |
| [09 mobile generation](screenshots/09-generation-390.png) | 390px |
| [10 mobile evidence](screenshots/10-evidence-390.png) | Lisbon fixture, 390px |

## Deferred

H.2-FE-B: integrate the actual authorized H.2 projection after contract review, use existing runtime selection/focus for issue links, and bind to existing final approval UI without a parallel approval authority. Future: specific destination discovery only when actual events support it; semantic changes, trusted evidence refresh, and schedule quality improvement remain outside this task. Do not infer that provisional plans can currently be published by latest main.
## FE-B integration

The [integration and product acceptance report](integration-report.md) records
the authorized API mapping, controlled browser journey, evidence and remaining
contract gaps.
