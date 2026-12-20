# PA-05H.2-FE-B — Frontend integration and product acceptance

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
