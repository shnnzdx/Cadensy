# PA-05H.2-FE-B — Frontend integration and product acceptance

## FE-R02 privacy contract resolution

The Owner approved the backend change following Frontend Lead acceptance.
Passive validation now observes the caller's active probing window without
recording events. Existing mutation paths continue to record allowed and blocked
constraint attempts. The same public projection and private self-view remain in
use. During an active window, a read also withholds a passing verdict until the
window expires, preventing a pass/fail read from bypassing mitigation. Approval,
export and authorization retain their existing locked validation paths.

The panel automatically loads safe validation on relevant status and itinerary
changes. The former check action now acknowledges the displayed revision locally
before approval or export. It performs no validation request and never advances
an acknowledged revision automatically. Blocked validation can be refreshed.

The former characterization tests now assert that repeated reads do not add
probes, active mitigation survives both read endpoints, private data stays
redacted, and the window expires. Existing PE-10 mutation probing and finalization
regressions remain in the test suite. See the PR checks for the final commit.

The controlled Chicago and Lisbon browser journeys passed again, including
revision mismatch recovery, independent pointer operations and successful
approval/export. The frontend suite passed with 406 tests and one skipped.
The PostgreSQL runs passed 22 tests across the new behavioral checks, PE-10 and
finalization, plus 82 direct editing and workspace tests. The active-window test
uses real blocked edit requests before reading both endpoints.

See the [new browser evidence](integration-evidence/privacy-contract/)
including the [recording](integration-evidence/privacy-contract/product-journey.webm),
[blocked Chicago](integration-evidence/privacy-contract/09-blocked-approval-1280.png),
[approved Lisbon](integration-evidence/privacy-contract/15-lisbon-approved-desktop.png)
and [revision binding](integration-evidence/privacy-contract/14-lisbon-revision.json).
The existing tracker remains process-local. No infrastructure or endpoint was
added. Final Architect approval is pending and the PR remains in Draft.

## Earlier frontend review and evidence

## Review remediation, 20 December 2026

The original evidence below is retained as historical evidence. This section
records the follow-up review on Draft PR #185.

### Findings and changes

| Finding | Cause and correction |
| --- | --- |
| FE-R01 | Status and validation can arrive at different revisions from the displayed Workspace. The panel now requires an explicit check, matches all three plan IDs and itinerary revisions, and binds approval to the reviewed snapshot. Pending edits block actions. A mismatch requests bounded Workspace recovery and requires a fresh check. Export checks the returned revision-bearing filename before downloading. |
| FE-R02 | `collaborationSeq` previously reloaded both endpoints for comments and other events. Status refresh now follows membership and approval changes, while `/validate` runs on explicit review. Local tests reproduce mitigation after four unchanged validation reads. A completed status read also performs actor-scoped validation. |
| FE-R03 | Removing evidence during a drag changed card height. Evidence stays mounted with hidden visibility during previews and pending writes. Captured hit areas and the current preview target are retained when the source moves under the pointer. The existing independent card operations remain in use. |
| FE-R04 | Route minutes are rounded up for display. Provisional copy no longer implies active verification. Budget findings are labeled as initial Planner findings. |

### Backend decision requested

The Architect and Backend Lead should review the passive-read contract. Both
`GET /final-plan/validate` and `GET /final-plan` after approval completion can
call `validate_current_plan` with the actor membership ID. Repeated blocked
reads can therefore count toward privacy mitigation. The minimal proposed
change is to use actor-independent validation for these read paths and retain
actor-scoped probing checks for meaningful mutation attempts. Preserve public
privacy projection, hard constraint enforcement and edit-probe mitigation.
No backend production code was changed. Explicit checks and completed status
reads can still trigger mitigation until that decision is implemented.

### Changed files

| File | Responsibility |
| --- | --- |
| `trip/src/final/TripAppState.jsx` | Separate status and explicit validation reads, scope status events, check export revision. |
| `trip/src/final/plan-feature/FinalPlanApprovalPanel.jsx` | Bind review and actions to the saved snapshot, recover mismatches. |
| `trip/src/final/plan-feature/finalPlanPanelContract.js` | Match plan and revision across responses. |
| `trip/src/final/plan-feature/ItineraryCanvas.jsx` | Retain evidence space and drag hit areas, stabilize source preview. |
| `trip/src/final/plan-feature/PlannerEvidence.jsx` and `plannerEvidencePresentation.js` | Clarify provisional and budget copy, format route minutes. |
| `trip/tests/final-plan-review.test.mjs` and `frontend/tests/final-plan-approval-panel.test.mjs` | Revision, ordering, pending operation and presentation contracts. |
| `backend/tests/test_pa05h2_passive_validation.py` | Characterize passive-read mitigation on disposable PostgreSQL. |
| `frontend/tests/pa05h2-controlled-runtime.py` and `pa05h2-product-acceptance.mjs` | Controlled two-day fixture, pointer and revision checks. |
| `frontend/public/trip-app/` | Rebuilt embedded application. |

### Acceptance matrix

| Criterion | Result |
| --- | --- |
| R01 Workspace V7 / status V8 / validation V7 | PASS, unit and controlled browser response perturbation. |
| R01 Workspace V7 / status V7 / validation V8 | PASS, unit and controlled browser response perturbation. |
| R01 Out-of-order responses | PASS, request sequence contract tests. |
| R01 Another member edits before approval | PASS for real member edit and server rejection of the stale revision; the UI race is simulated separately. |
| R01 Pending local operations | PASS, pending-state contract tests. |
| R01 Recovery, disabled actions, reviewed revision binding | PASS, browser mismatch recovery and successful Lisbon approval/export. |
| R02 Repeated comments do not request validation | PASS, controlled browser. |
| R02 Repeated passive validation reads do not mitigate | FAIL, reproduced after four reads. |
| R02 Completed status reads do not mitigate | FAIL, reproduced after four reads. |
| R02 Genuine constraint probing remains protected | PASS, existing PE-10 regression. |
| R03 Within-day activity and time moves | PASS, pointer input and authoritative snapshots. |
| R03 Cross-day activity and time moves | PASS, pointer input and authoritative snapshots. |
| R03 Cancellation and invalid targets | PASS, no card writes or snapshot changes. |
| R03 Repeated moves and expanded details | PASS, three activities on the first day, expanded details during pickup. |
| R03 Outdated route evidence and reconciliation | PASS, invalidation after time edit and saved snapshot after moves. |
| R04 Route rounding, provisional copy, initial budget label | PASS, presentation tests and desktop screenshots. |
| R04 Mobile layout | PASS, 390px browser overflow check and screenshot. |
| Chicago creation, preferences, cancellation, retry and provisional rendering | PASS, real local API and worker. |
| Chicago editing, collaboration, permissions, blocked approval/export | PASS, controlled browser and API. |
| Lisbon validation, approval and HTML export | PASS, real local API and worker. |

### Checks and evidence

Frontend build and tests passed with 406 passing and one skipped. PostgreSQL
finalization, direct editing and workspace tests passed with 97 tests. Privacy
characterization and PE-10 tests passed with six tests. The existing large-chunk
build warning remains. The browser used real local API, worker and PostgreSQL
with scripted provider fixtures. Revision perturbations altered only the
responses in the dedicated race checks. No live provider was called.

The [review evidence](integration-evidence/review-remediation/) includes desktop
and mobile screenshots, the pointer journey recording, sanitized before/after
Workspace projections and the runtime outcome trace. The earlier evidence
remains in place. See [PR #185](https://github.com/shnnzdx/Cadensy/pull/185) for
the current HEAD and CI checks. The passive-read backend decision remains open
for the Architect and Backend Lead before merge.

| Evidence | Contents |
| --- | --- |
| [Desktop workspace](integration-evidence/review-remediation/05-workspace-1440.png) | Initial provisional workspace. |
| [Activity evidence](integration-evidence/review-remediation/07-evidence-1280.png) | Expanded evidence. |
| [Pointer preview](integration-evidence/review-remediation/13-pointer-preview.png) | Time-card drag preview. |
| [Browser recording](integration-evidence/review-remediation/product-journey.webm) | Desktop journey, including pointer pickup, preview and placement. |
| [Before](integration-evidence/review-remediation/11-before-pointer.json), [activity moves](integration-evidence/review-remediation/11a-after-activity-moves.json), [time move](integration-evidence/review-remediation/11b-after-time-move.json) | Independent lane changes. |
| [Cross-day activity](integration-evidence/review-remediation/11c-after-cross-day-activity.json), [cross-day time](integration-evidence/review-remediation/11d-after-cross-day-time.json), [after](integration-evidence/review-remediation/12-after-pointer.json) | Saved Workspace projections. |
| [Lisbon revisions](integration-evidence/review-remediation/14-lisbon-revision.json), [approval](integration-evidence/review-remediation/15-lisbon-approved-desktop.png) | Matching Workspace, status and validation. |

## Result

The integrated local browser journey passed on 20 December 2026. The Next
Planner ran through the real application API, worker, PostgreSQL and Workspace
publication with scripted model and place/route intelligence. No live model or
paid provider was called. Live quality, latency and cost remain unmeasured.

Chicago covered organizer creation and preferences, invitation and member
preferences, cancellation and retry, provisional publication, independent
time and activity edits, comments, booking permissions and blocked approval
and export. The saved itinerary revision advanced from 6 to 8 after the time
edit. Duration and incoming route evidence were invalidated. A separate
Lisbon control passed validation, approval and HTML export.

## Contract and changes

The existing Workspace query supplies `planning`, `projection[].evidence`,
`workspace_revision` and `itinerary_revision`. The presentation maps typed
duration, price, hours and incoming-route evidence for each activity. Unknown
prices remain unverified. Review categories from initial admission are labeled
as initial findings. Current card evidence is refreshed through the existing
Workspace flow and hidden during pending edits.

The approval panel reads the authorized `final-plan/validate` response with
the existing final-plan status request. Approval and export require an explicit
passing validation for the same plan and itinerary revision. Personal
`self_view` is excluded from panel state. Issue labels use an allowlist and
existing card focus. The change history also hides internal patch keys.

The API does not provide a per-card required-place marker, a current standalone
budget verdict, or a reliable distinction between never checked and checked
without a result. Protected card state is shown from existing permissions.
Budget blockers come from validation. Initial budget findings do not establish
current budget status. No evidence refresh endpoint is assumed.

## Product review

| Priority | Finding and disposition |
| --- | --- |
| P0 | No authorization or data-integrity failure observed in the controlled journey. Approval remains server-gated. |
| P1 | Missing current validation and stale evidence could mislead users. Bound validation to the current revision and mapped evidence from the saved Workspace. Internal history keys are hidden. |
| P2 | Offline screenshots omit remote cover imagery and map tiles. Markers and route sequence remain visible. Small-screen navigation uses the existing horizontal layout. |
| P3 | Evidence refresh and explicit required-place or budget projections would need a future backend contract. |

The provisional plan remains editable. The controlled Chicago places are
synthetic, so real destination usefulness and live map coverage need separate
evaluation. No production behavior or provider configuration was changed on the
backend.

## Evidence and checks

The [screenshots and recording](integration-evidence/) show the real local
application. The recording hides the invite field. External browser requests
were blocked. The [runtime trace](integration-evidence/runtime-trace.jsonl)
contains only outcome categories.

| Evidence | View |
| --- | --- |
| [01](integration-evidence/01-trip-creation-1440.png) | Trip creation |
| [02](integration-evidence/02-organizer-preferences-1440.png) | Organizer preferences |
| [03](integration-evidence/03-member-preferences-1440.png) | Member preferences |
| [04](integration-evidence/04-generation-1440.png) | Generation |
| [05](integration-evidence/05-workspace-1440.png) | Collaborative Workspace |
| [06](integration-evidence/06-attention-1280.png) | Attention summary |
| [07](integration-evidence/07-evidence-1280.png) | Activity evidence |
| [08](integration-evidence/08-manual-edit-1280.png) | Manual time edit |
| [09](integration-evidence/09-blocked-approval-1280.png) | Blocked approval |
| [10](integration-evidence/10-mobile-workspace-390.png) | Mobile Workspace |
| [Recording](integration-evidence/product-journey.webm) | Browser journey |

Frontend tests passed with 403 passing and one skipped. Harness validation,
direct editing, finalization, Planner publication and frontend product
contracts passed. The PostgreSQL checks passed with 82 direct-editing,
15 finalization and 37 publication-contract tests. The production frontend
build and embedded Trip synchronization passed with the existing chunk-size
warning.

Run the browser driver against an owned loopback PostgreSQL instance using
`powershell -ExecutionPolicy Bypass -File frontend/tests/pa05h2-local-acceptance.ps1 -DatabasePort <port>`.
It creates and removes its own uniquely named test database. The existing
backend virtual environment, frontend and Trip dependencies, and Playwright
Chromium and video tooling are required.

## Recommendation

Ready for architectural review of the frontend integration. Live provider
acceptance remains a separate Owner-authorized decision.
