# Cadensy — Frontend Design Record: Interactive Itinerary Canvas

Recorded: 2026-12-09 (America/Chicago)  
Status: Owner-confirmed interaction direction and visual references; implementation details below are design recommendations unless stated otherwise.  
Scope: Plan Workspace, A1 direct editing and subsequent A2/B visual states.  
Canonical task, product policy, sequencing and delivery evidence: [living README](README.md). This is its companion design record, not a second roadmap, API specification or approval gate. [November decision history](DECISION-HISTORY-2026-11-23.md) remains immutable.

## 1. Product experience and scope

**Edit freely. Approve easily. Sync instantly. Protect consensus.**  
**AI proposes, rules protect, humans decide.**

Turn Current Plan from an AI-generated itinerary that users read into an Interactive Itinerary Canvas that users directly manipulate. Keep one authoritative shared Plan. AI remains available for complex intentions, not a required intermediary for normal edits. Interaction-layer independence does not mean independent persisted Time/Activity entities. Candidate layouts are local previews, never silently published as committed Plans.

Owner-confirmed:
- Preserve the Day accordion/list structure as the primary editing surface and the adjacent map.
- Time and Activity must be independently selectable and draggable; marquee-select both to move them as a unit.
- Remove the ellipsis/More menu; expose remaining meaningful actions directly. Remove the old Edit time and Replace place menu entries in favor of direct interaction, with accessible alternatives and explicit place search/replacement available.
- Approval must feel like commitment to an actual scheduled arrangement, not a casual social-media like. Consensus and actual booking share protection visuals, with truthful distinct reasons.
- Each expanded Day scrolls independently when the pointer is inside its activity area; outside it, scroll the outer page.
- Visual evolution: Airbnb's travel warmth + Wanderlog's itinerary/map relationship + Modern Travel Workspace (Modern Cartographic Workspace). Preserve Cadensy's identity; do not turn it into a generic enterprise dashboard.
- Frontend Section owns visual/interaction design and client integration; backend owns permission, constraint, revision and protection policy. Current development is small-team, pre-launch, no real users; choose the smallest correct implementation.

## 2. Existing visual and source baseline

Owner screenshots in design discussion: full desktop Plan with cover, oversized trip summary and final approval panel, narrow right-side map, folded Day headers; expanded Day with time and place in one activityBlock, travel-distance/Add stop rows, comment/AI/More actions. Design critique: excessive page gutters (roughly 55% occupied in supplied wide screenshot), core itinerary below first fold, weak action contrast, nested bordered/rounded cards, heavy warm beige/sage fills, inconsistent type hierarchy, and underused map space. These are screenshot observations, not browser measurements.

Static source reviewed earlier at main @ 23ebbf9de44114ce6d02b18c8404709efeececb2; recheck local source before editing:
- [PlanFeature.jsx](../../../trip/src/final/plan-feature/PlanFeature.jsx): public feature boundary, Day accordion, activityBlockGroup/activityBlock, activityStartTime, activityMain, activityActions, comments/history/rounds, routeSegment.
- [usePlanInteractionRuntime.js](../../../trip/src/final/plan-feature/usePlanInteractionRuntime.js): selection, focus, open Days, map/list coordination, comments/history, menus and drawer.
- [TripAppState.jsx](../../../trip/src/final/TripAppState.jsx): authoritative data, normalizeItem/normalizePlan, requests, polling, outcome reconciliation.
- [TripMap.jsx](../../../trip/src/final/TripMap.jsx): Leaflet map and sequence markers. Previously cleared layers and fitBounds on updates; avoid refitting on every drag or refresh. Existing lines/straight-line distances are illustrative, not actual travel routing.
- [final.css](../../../trip/src/final/final.css): existing Soft Cartographic Workspace tokens, typography and overrides.
- [FinalApp.jsx](../../../trip/src/final/FinalApp.jsx): mount/composition only; do not move Plan runtime back here.
- [frontend/](../../../frontend/): host/marketing app, distinct package/build from React/Vite Trip. No assumption that host GSAP is available in Trip.
- [shared/session-runtime](../../../shared/session-runtime/) and [shared/trip-navigation-policy](../../../shared/trip-navigation-policy/): frozen ownership. Do not duplicate session headers, localStorage, navigation or role policy.
Read [AGENTS](../../../AGENTS.md), [frontend architecture](../../architecture/frontend-architecture.md), [backend architecture](../../architecture/backend-architecture.md), [PRODUCT](../../product/PRODUCT.md) and [Trip frontend contract](../../../trip/FRONTEND.md). Update actual contracts alongside behavioral changes.

## 3. Day Canvas and direct editing — A1

Structure: Trip workspace > Day accordion (header + independently scrollable Day Canvas) > paired Time Block and Activity Block, with route connectors between rows. Time and Activity are visually aligned but separately hit-testable/selectable. Keep item identity stable: comments, history, place, duration and booking attributes belong to the activity, not its visual row. No detached persistent slots or duplicate Plan sources.

Illustration (not final pixel spec):

    DAY 1   Historic New York                          4 stops  –
    ┌──────────────────── Day scroll viewport ──────────────────┐
    │ [10:30 AM]   [⋮ Prospect Park South    Discuss  AI  Remove] │
    │               ↓ Next stop · distance · + Add stop           │
    │ [12:00 PM]   [⋮ Canal Street Market    Discuss  AI  Remove] │
    │               ↓ Next stop · distance · + Add stop           │
    │ [ 2:00 PM]   [⋮ African Burial Ground  Discuss  AI  Remove] │
    └─────────────────────────────────────────────────────────────┘
    DAY 2   Waterfront & Arts                          4 stops  +

### Gesture semantics

| Gesture | Candidate result |
| --- | --- |
| Drag Activity only onto another activity/time position | Exchange activities' scheduled positions while the visible time positions stay fixed; both affected items retain their identity and attributes. Preview all changed assignments. Submit one atomic batch; do not independently write each item. |
| Drag Time only | Change the associated activity's start time; other activity identities do not change. Offer an explicit time scale/snapping (15 minutes proposed) or precise input. Current list spacing is not a proportional timeline, so do not infer time from arbitrary vertical pixels. Re-sort on actual time if needed. |
| Select Time + Activity | Temporary selection/group, move together; across days preserve clock time by default unless the target explicitly specifies a different time. Same-day reordering requires a meaningful time change; do not promise a new order with unchanged schedule. |
| Select multiple blocks | Required combination gestures in A1; richer multi-item shift/relative intervals only where supported and useful. Do not imply unsupported batch semantics. |
| Add / replace | Visible Add stop or search/selection of a new place; drag from available candidates where practical. Swapping existing stops is not the same as replacing with a new place. Preserve access to actual replacement without an AI prompt or More menu. |
| Date / duration / delete | Direct controls; use a small inline editor/popover or accessible move/date/time/duration alternative. Resize edges only if the representation makes duration clear; explicit Remove action with proportionate confirmation/feedback. |

Reorder/insert/reflow across empty positions requires explicit candidate time assignments; do not automatically shift unrelated activities, including meals, without preview and server support. A drop with no meaningful difference is a no-op. New or empty Days and first/last drop positions must be usable. Route connectors, indices, counts and map order are derived from candidate/committed sequence, not independent draggable objects.

### Selection and input

Desktop: visible compact handles or clear draggable hit regions for time and activity; click selects without accidental drag, Shift/Ctrl/Cmd multi-select as appropriate, marquee on blank canvas selects both, Esc cancels. Distinguish selection, hover, drag and protected states; show selection count when helpful. A whole-row move affordance may supplement marquee. Interactive controls, comments, links and text editing must not initiate drag. Keyboard and touch users must have usable direct controls; touch long press/handle must not break normal scrolling. Avoid permanent Figma-like chrome or forcing an edit mode for ordinary browsing. Choose simplest maintained DnD approach compatible with actual Trip package; no mandatory new library, shadcn migration, GSAP or framework rewrite.

### Scroll containment

- Expanded Day header stays outside its internal scroll viewport and is unaffected by its own wheel scroll.
- Content grows naturally until a responsive max height (initial desktop proposal 60–65dvh); shorter Days do not reserve unused height.
- Pointer over expanded Day body: wheel/trackpad scroll only that Day, including at top/bottom boundaries. No scroll chaining to page even when content fits (verify browser behavior; CSS containment may need a narrowly scoped fallback for non-overflow). Pointer outside body: normal outer page scroll; map controls keep their intended semantics.
- Use native scrolling, overflow-y:auto, overscroll-behavior-y:contain, subtle thin scrollbar, no global wheel interception. Keep both outer scroll and keyboard/touch scrolling reachable; do not trap mobile users.
- During drag, auto-scroll near Day top/bottom; explicit cross-Day targets/hover-expand and outer auto-scroll when appropriate. Do not make cross-Day dragging impossible by trapping the drag inside overflow clipping. Use overlay/portal if needed; verify position with real browser.
- Keep scroll offsets, open Days and focus on ordinary updates; do not reset unrelated sections.

### Interaction quality and recovery

Lift (small elevation), follow pointer immediately, placeholder/insert indication, neighboring blocks make room, preview target date/time, snap on drop. No exaggerated tilt, bounce or decorative animation; fast interruptible transitions, transform/opacity where appropriate, respect reduced motion. No writes during pointer movement. Commit only deliberate drop/submit. Show pending state without representing preview as shared truth. On confirmed success reconcile server snapshot and update map; on blocked/failed drop smoothly restore committed arrangement, keep intent available to review/retry. Cancel leaves Plan unchanged. Avoid whole-page spinners, repeated refits and remounts. Maintain focus and scroll even with long titles, open comments, history and retained legacy pending decisions.

## 4. Visible actions and future approval design

Remove ellipsis. Keep Discuss, Ask Cadensy, Remove, direct place/time/date/duration controls, and any legitimate existing booking operation visible where relevant and permitted. Prefer compact consistent line icons with accessible names/tooltips, adequate hit targets and labels for consequential actions. Do not hide essential actions until hover. Use restrained secondary styling for removal. Do not delete underlying capability simply because its old menu is removed.

**A1:** direct editing and existing truthful protected/booking/pending states only. Keep existing booking capability wherever currently permitted; no fake approval counters or inactive buttons pretending to work. Existing final-plan approval and invite rules must remain intact. No newly implemented A2 approval/majority/request business logic.

**A2 target (visual design only until actual contract):**
- Use labeled Approve activity (or Approve) with check icon, not an unlabeled thumbs-up/heart; microcopy: “Approving means you agree to this activity as scheduled.” The README's thumbs-up is a product concept; visual wording here intentionally communicates commitment rather than casual reaction.
- Inline states: Editable / partially approved (count plus own Approved state) / Protected / change request pending when real request exists. Use calm feedback and stable card layout. Never reveal private constraints or fabricate member identities/votes. Backend supplies counts, own approval, protection, can_edit/can_approve; frontend does not compute authoritative majority.
- Consensus and Booked use same lock, border and editing protection interaction; distinct text “Group approved” / “Booked” and honest reason if both. Do not imply approval is a purchase or modify external bookings. Show actual booking action directly to authorized actor only. Existing A2 defaults (withdrawal, join/leave, solo trips, booking flag management) remain pending where README says so.
- Ordinary member tries protected change: indicate lock, show warm-neutral/amber contextual explanation, preserve committed position, offer lightweight “Request change” / discussion with Organizer when A2 API exists. No routine formal re-vote/legacy Reopened Round. Organizer follows server authorization and actual A2 behavior; preserve booking protection, show changed state and group update after successful material edit, never claim success in advance. Hard conflicts use private-safe actor-only feedback.
- Final Plan Approval is separate from item approval: visually compact progress and explicit review/approve control, preserve member details/readiness and Option C terminal invite semantics. No automatic substitution of item approval for final-plan approval.
- Offline return: quiet “N changes while you were away” with review/dismiss per actual A2 API; no fake summary in A1.

## 5. Visual evolution — Modern Travel Workspace

Owner selected references: [Airbnb](https://www.airbnb.com/) for friendly travel typography, real photography and warmth; [Wanderlog](https://wanderlog.com/) for itinerary/map layout and linked navigation; Modern Travel Workspace (previous concept C) as the synthesis. Not a pixel copy, no imported proprietary assets. Earlier Linear/Things/Notion/Figma references are interaction/structure inspiration, not the chosen overall aesthetic. Retain Cadensy brand and recognizable travel feel.

Design direction (future broader polish, not a gate for A1; A1 can adopt necessary local styling):
- Use more desktop width; responsive split approximately 65% itinerary / 35% map, with accessible narrow layout; map should feel part of workspace, not an undersized auxiliary card.
- Day 1 should appear on first screen at normal desktop viewport where practical. Reduce cover height and trip summary whitespace; merge/reorganize cover/title/date/stops/collaborators; compress final approval to a concise strip with expandable details, without losing meaning/actions. No arbitrary fixed desktop dimension.
- Warm near-white canvas, white surfaces, ocean-blue brand accent, ink text, muted sage for appropriate semantic state, restrained meal distinction. Limit large beige/green fills and decorative gradients, excessive pills, shadows, nested cards, heavy borders and all-caps text. Use spacing/alignment, one consistent icon set, clear contrast, intentional type hierarchy. Shadows mostly for floating overlays/drag.
- Candidate palette (not locked tokens): Canvas #F7F7F4, Surface #FFFFFF, Ink #202F35, Ocean #28566A, Border #E1E5DF, Sage #DCE6DE, Meal #F5EFE3. Validate contrast including text, icons, focus and disabled/locked states; do not rely on color alone.
- Candidate type: DM Sans for workspace (Inter/Manrope acceptable if actual product fit), Instrument Serif only selective Trip/brand headline; evaluate actual local fonts before adding dependency, use tabular numbers for time. Suggested sizes Trip 36–44px, page 24px, Day 18–20px, activity 15–16px, time 14px, supporting 12–13px, buttons 13–14px; 400/500/600 weights. Responsive, legible, not tiny. Fonts are suggestions not measured specimen results.
- Candidate radius: large 8–12px, activity 4–6px, button ~6px; 1px subtle borders, no generic dashboard restyle. Test actual screenshot against current identity. Preserve cover attribution and use real licensed assets. No redesign of unrelated pages.

## 6. Design skills and quality bar

Use [Impeccable](https://github.com/pbakaus/impeccable) as product design/audit guidance (Operate/workspace first; shape, critique, layout, distill, clarify, adapt, harden, audit, polish as needed). Use [Emil Skills](https://github.com/emilkowalski/skills) for interaction and motion (drag feel, gestures, interruption, mobile-native, break-ui, layout-shift, reduced motion/performance). Read applicable installed/local or upstream skill instructions, not every subskill and not a separate approval process. Project rules and Owner decisions take precedence; do not create duplicate PRODUCT/DESIGN sources or install skill dependencies in product runtime. No unnecessary animation library or component migration.

## 7. A1 Backend handoff — REPORTED, not independently verified

Owner supplied on 2026-12-09: Backend A1 implemented locally on `codex/a1-direct-editing`, not pushed at handoff; Codex reported 29 relevant PostgreSQL tests passed. Backend Section continues batch swap/constraint input validation. Actual local [backend README](../../../backend/README.md) and implementation are authoritative for exact request/response/error schemas; remote main may not contain them. Do not guess missing fields.

Reported interface:
- POST /api/plans/{plan_id}/direct-edits
- GET Current Plan includes plan_revision.
- Writes include Idempotency-Key and X-Expected-Plan-Revision via existing authenticated request seam; one stable key per logical submission and identical retry payload/revision, not per render or transport retry.
- Atomic batch for coupled swaps/moves; do not emulate with independent writes or fallback to a legacy bypass.
- Successful result/refresh updates authoritative plan revision; reject older polling results, late errors/404s or previous Trip responses; maintain identity scope. Distinguish plan revision from Option C itinerary revision.
- 409 stale revision: refresh latest authoritative Plan, retain candidate intent, show review/reapply; no blind automatic retry against new revision. Deliberately revalidated submission is a new logical attempt per contract. Uncertain network result: retry same logical request/key or reconcile using server contract, not duplicate edit. Protected/pending, hard constraint, invalid request and permission errors have clear contextual UI; no client-side policy or leaked private reasons.
- A1 continues polling; no SSE. A2 approval/protection changes, Organizer override/request/offline summary and B realtime are not A1 implementation scope.

Coordinate local working tree with Backend Codex. Inspect branch/status/diff and read actual local API contract, preserve all uncommitted work; use coordinated shared workspace with disjoint ownership or isolated worktree based on an agreed backend commit when appropriate. Do not switch/reset/stash/clean someone else's workspace or overwrite backend files. If local backend source cannot be accessed, implement only safe independent UI work, report real API integration blocked, never substitute a guessed mock as completed integration.

## 8. Frontend acceptance and later realtime

A1 focused checks: actual browser direct time edit without AI, atomic activity swap, combination/cross-Day move, date/duration/add/replace/delete, no-op/cancel, denied protected/hard-conflict edit, stale/retry and stale-poll response, preservation of draft/focus/scroll/selected map, Day scroll containment including edges and short content, accessible controls/keyboard and touch/responsive behavior. Check comment/history/AI/booking/final approval regressions within affected scope. Test real local backend with disposable test data and record actual evidence. Run relevant Trip tests/build and applicable embedded host build (`cd frontend && npm run build:trip-preview`) as required by repo rules; never edit generated assets as primary source.

B later: SSE invalidates then REST revalidates; UI should update affected items without whole-page reset, show quiet reconnecting/delayed/up-to-date states, preserve active drafts and scroll, distinguish committed remote changes from local preview; no live cursors/presence/CRDT by default.

C later: focused two-client integration and visual acceptance, desktop/mobile checks, required CI, Owner-authorized release. No broad redesign, extra committee, separate mandatory design packet or speculative infrastructure. Record meaningful implementation evidence in living README (VERIFIED / REPORTED / EXECUTED-PASS / NOT RUN / UNKNOWN / DEFERRED). Design record is not implementation or production evidence.

## 9. Open design details for Codex

Routine choices (exact spacing, breakpoint, gesture library, snap interval, time picker shape, local animation timings) may be resolved with the simplest actual implementation and browser evidence. Keep complex automatic rescheduling, full calendar alternative view, advanced batch multi-selection, broad visual restyle, and new A2/B policy out of A1 unless explicitly included and supported. Escalate only real material contract gaps or conflicting user decisions. Do not delay a usable direct-time slice while resolving every polish detail.
