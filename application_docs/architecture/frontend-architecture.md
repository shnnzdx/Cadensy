# Cadensy Frontend Architecture

Status: current repository architecture map  
Source baseline: `ed2fbd282b5b1d6c3a24e2e443a0fd96f4d4fca5` (Option C merged via PR #66)  
Last reviewed: 2026-12-08

This is the unified architecture entry point for the three existing frontend source directories. It describes repository behavior, not proof that a particular build is running in production.

The [Collaboration V2 task home](../tasks/governed-realtime-collaboration/README.md) owns planned direct-edit, approval/protection and SSE contracts. Frontend visual design can proceed while the backend API is finalized per slice; old decision outcomes below describe current implementation, not mandatory V2 flows.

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
| [TripAppState.jsx](../../trip/src/final/TripAppState.jsx) | Hydration, polling and API/action coordination. |
| [PlanFeature.jsx](../../trip/src/final/plan-feature/PlanFeature.jsx) | Single public Plan feature boundary. |
| [usePlanInteractionRuntime.js](../../trip/src/final/plan-feature/usePlanInteractionRuntime.js) | Selection, focus, comments, map/list coordination, menus, booking and drawer state. |
| [useAssistantChangeRequestFlow.js](../../trip/src/final/plan-feature/useAssistantChangeRequestFlow.js) | Drawer-local assistant conversation, change-request handling and confirm redirect commands. |
| [session-runtime](../../shared/session-runtime/) | Session persistence, bearer-token mechanics, request identity headers, invite adoption and logout. |
| [trip-navigation-policy](../../shared/trip-navigation-policy/) | Destination and restoration policy, invite/join reachability. |
| [trip-navigation-route](../../shared/trip-navigation-route/) | Route serialization. |

Do not duplicate Plan state or move policy back into arbitrary components. The frontend collects intent and renders server outcomes; the backend owns Notice, Round, Reopened Round and Confirm.

## 3. State, API and invite flow

Account and guest sessions use the established shared runtime. Do not manually reconstruct identity and trip headers in arbitrary components. Refresh and deep links preserve authorized destinations according to navigation policy. See [known navigation issues](../known-issues/navigation-known-wrong-behavior.md) and the [pinned trip-context note](trip-independent-x-trip-id.md).

Option C in the merged repository retrieves the same active HMAC invite across devices, separates explicit create and replace from page load, and exposes final-plan readiness and approval. Public preview/join prefer body/header tokens; legacy path fallback is limited to the compatibility conditions in the [Option C specification](../designs/option-c-invite/README.md). No automatic regeneration. The backend is authoritative for authorization, expiry, approval revision and closure. Production rollout remains a separate gate.

## 4. Build and development

- [Frontend local guide](../../frontend/README.md).
- [Standalone workspace and routes](../../trip/README.md).
- [Trip frontend logic](../../trip/FRONTEND.md).
- After workspace changes, run `cd frontend` then `npm run build:trip-preview` to build trip/ and sync the embedded bundle and manifest.
- Generated dist and embedded assets are not primary source. Keep source changes in the owning module.
- Test session, navigation, Plan behavior and embedded integration at their respective seams.

[Backend architecture](backend-architecture.md) · [Repository rules](../../AGENTS.md) · [Product rules](../product/PRODUCT.md) · [Historical frontend handoffs](../frontend/README.md).
