# Cadensy Frontend Architecture

Status: current repository architecture map  
Source baseline: `738bc9bb6775a7a2589bc6361a038c7721556671` (PR #95 & PR #96 merged)  
Last reviewed: 2026-12-11

This is the unified architecture entry point for the three existing frontend source directories. It describes repository behavior, not proof that a particular build is running in production.

The [Collaborative Workspace V2 task home](../tasks/collaborative-workspace-v2/README.md) owns current direct-edit, approval/protection, scoped SSE, Presence and editing-runtime contracts. The earlier [governed collaboration record](../tasks/governed-realtime-collaboration/README.md) remains milestone history; old decision outcomes below describe earlier implementation, not the current Plan runtime.

## 1. System ownership

| Source area | Responsibility |
| --- | --- |
| [frontend/](../../frontend/) | Public site, login/signup, host shell at /trip, static workspace embedding; Vinext application. |
| [trip/](../../trip/) | React/Vite Trip workspace: current plan, chat, conflict resolution, updates, preferences, members and invites. |
| [shared/](../../shared/) | Session, navigation, route serialization, preview contract, theme and product content. |

```mermaid
flowchart TD
  A[Public site and auth: frontend] --> B[Embedded /trip workspace: trip]
  C[Shared session and navigation] --> A
  C --> B
  B --> D[FastAPI /api]
  A --> D
  D --> E[(PostgreSQL)]
```

The host embeds the built workspace under frontend/public/trip-app/; it does not directly run trip/src. Maintain the separate package and build boundaries.

## 2. Frozen ownership boundaries

| Source | Owns |
| --- | --- |
| [FinalApp.jsx](../../trip/src/final/FinalApp.jsx) | Route mount, workspace composition and command execution. |
| [TripAppState.jsx](../../trip/src/final/TripAppState.jsx) | Session-fenced API actions, TanStack Query workspace state, scoped SSE refresh coordination, independent Presence reads, and polling/reconnect recovery. |
| [PlanFeature.jsx](../../trip/src/final/plan-feature/PlanFeature.jsx) | Single public Plan feature boundary. |
| [usePlanInteractionRuntime.js](../../trip/src/final/plan-feature/usePlanInteractionRuntime.js) | Selection, focus, comments, map/list coordination, menus, booking and drawer state. |
| [useAssistantChangeRequestFlow.js](../../trip/src/final/plan-feature/useAssistantChangeRequestFlow.js) | Drawer-local assistant conversation, change-request handling and confirm redirect commands. |
| [session-runtime](../../shared/session-runtime/) | Session persistence, bearer-token mechanics, request identity headers, invite adoption and logout. |
| [trip-navigation-policy](../../shared/trip-navigation-policy/) | Destination and restoration policy, invite/join reachability. |
| [trip-navigation-route](../../shared/trip-navigation-route/) | Route serialization. |

Do not duplicate Plan state or move policy back into arbitrary components. The frontend collects intent and renders server outcomes; the backend owns Notice, Round, Reopened Round and Confirm.

## 3. State, API and invite flow

Account and guest sessions use the established shared runtime. Do not manually reconstruct identity and trip headers in arbitrary components. Refresh and deep links preserve authorized destinations according to navigation policy. See [known navigation issues](../known-issues/navigation-known-wrong-behavior.md) and the [pinned trip-context note](trip-independent-x-trip-id.md).

The Trip workspace uses authenticated fetch-based SSE as an invalidation signal only; authoritative card and Presence data are re-read through REST. Workspace and Presence use distinct Query keys. Presence rows are advisory, expire after 30 seconds and renew every ten seconds while a card is being edited or moved. Polling remains the fallback for missed notifications and disconnected listeners; a reconnect fetches current authority rather than replaying a durable event log. The Canvas renders Presence hints without treating them as edit locks.

Option C in the merged repository retrieves the same active HMAC invite across devices, separates explicit create and replace from page load, and exposes final-plan readiness and approval. Public preview/join prefer body/header tokens; legacy path fallback is limited to the compatibility conditions in the [Option C specification](../designs/option-c-invite/README.md). No automatic regeneration. The backend is authoritative for authorization, expiry, approval revision and closure. Production rollout remains a separate gate.

## 4. Build and development

- [Frontend local guide](../../frontend/README.md).
- [Standalone workspace and routes](../../trip/README.md).
- [Trip frontend logic](../../trip/FRONTEND.md).
- After workspace changes, run `cd frontend` then `npm run build:trip-preview` to build trip/ and sync the embedded bundle and manifest.
- Generated dist and embedded assets are not primary source. Keep source changes in the owning module.
- Test session, navigation, Plan behavior and embedded integration at their respective seams.

## 5. Visual foundation, CSS ownership and browser verification

- **Design Tokens:** [`shared/design-tokens.css`](../../shared/design-tokens.css) is the single source of truth for the Urban Cartography V1.1 palette (Glacier Navigation `#39788D`, Harbor Blue `#254963`, Glacier Accent `#8FAFB9`, Terracotta `#C98870`, Canvas `#F1F4F5`, Surface `#FFFFFF`, Ink `#222F3C`, Secondary `#526775`, Border `#D7E0E3`) and typography (`DM Sans` for UI, `Instrument Serif` for display headings only).
- **CSS Import Order & Ownership (`trip/src/App.jsx`):** `tokens.css` → [`final.css`](../../trip/src/final/final.css) → [`product-unification.css`](../../trip/src/final/product-unification.css) → `FinalApp` / [`itinerary-canvas.css`](../../trip/src/final/plan-feature/itinerary-canvas.css). `product-unification.css` owns the global shell, Glacier Navigation, mobile tab scroll cue (`data-scroll-end`), and non-Plan page unification; `itinerary-canvas.css` owns Plan Workspace canvas interactions; legacy `final.css` retains historical `!important` blocks that are intentionally left untouched unless modified in scope.
- **Browser Acceptance Harness:** Reuse the existing local-only disposable PostgreSQL + Chromium Harness features (`node harness/cli.mjs list`):
  - `plan.canvas-browser-acceptance` — Plan Canvas drag/drop, Map sync, Final Plan Approval, Assistant Drawer, and 390px touch drag.
  - `frontend.product-browser-acceptance` — All seven primary workspace pages, auxiliary surfaces, multi-trip Collection + `CartographicPlaceholder`, core product journeys, and 1440px/1280px/390px responsive checks.
  - `assistant.durable-conversation` — Durable private conversation lifecycle, quarantine, and runtime-off behavior.

[Backend architecture](backend-architecture.md) · [Repository rules](../../AGENTS.md) · [Product rules](../product/PRODUCT.md) · [Historical frontend handoffs](../frontend/README.md).
