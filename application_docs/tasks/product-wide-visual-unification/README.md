# Increment 02 — Product-wide Visual Unification

Status: Completed & Merged (Closed)  
Last reviewed: 2026-12-11  
Accepted baseline: `main` at `7d13064e6154aceb9f8e6db634b488873611a3fa` (PR [#95](https://github.com/shnnzdx/Cadensy/pull/95) merged; accepted HEAD `48ab5b35f187aec7b768ab59b7e4dd9101cc5159`, CI [48831532169](https://github.com/shnnzdx/Cadensy/actions/runs/48831532169))  
Branch: `codex/product-wide-visual-unification`  
PR: [#96](https://github.com/shnnzdx/Cadensy/pull/96) (`MERGED` 2026-12-11T18:07:57Z)  
Final accepted HEAD: `65c43208855adbf83dfac54cf89d80452affaf65`  
Merge SHA: `738bc9bb6775a7a2589bc6361a038c7721556671`  
CI evidence: Pre-merge [48841926824](https://github.com/shnnzdx/Cadensy/actions/runs/48841926824) (6/6 passed); Post-merge `main` [48843917429](https://github.com/shnnzdx/Cadensy/actions/runs/48843917429) (passed)  
Final engineering acceptance: Approved by Frontend Lead & merged under Product Owner authorization (code merge only; production deployment NOT authorized and NOT triggered)

## 1. Scope & Architecture Boundaries

Applies the confirmed **Urban Cartography V1.1** design language (reusing [`shared/design-tokens.css`](../../../shared/design-tokens.css) and PR #95's accepted visual foundation) across the Cadensy web product without altering Plan Workspace interaction semantics, frozen session/navigation seams (`shared/trip-navigation-policy/`, `shared/session-runtime/`, `PlanFeature.jsx`), Option C Invite rules, or backend/domain contracts.

### Final Product QA & Closeout Corrections

1. **Updates Filter Semantics (Contract-Truthful):**
   - Verified `GET /api/trips/{trip_id}/updates` filters visibility server-side (`recipient_membership_id IS NULL OR == me.id`) and returns `{ id, kind, title, body, plan_item_id }` without exposing recipient identity or an action-required flag.
   - Replaced inferred `All / For you / Actions` tabs in [`trip/src/final/FinalApp.jsx`](../../../trip/src/final/FinalApp.jsx) with truthful contract-backed views: `All`, `Change requests` (`OrganizerChangeRequests`), and `Activity (${updates.length})` (`UpdateNotice` feed). `OrganizerChangeRequests` remains immediately discoverable in `All` and dedicated in `Change requests`, with role-accurate `Mark handled` visibility (Organizer only; Participant sees own request without `Mark handled`).
2. **CSS Ownership & Maintainability Audit:**
   - Audited `tokens.css`, `shared/design-tokens.css`, `final.css`, `product-unification.css`, `itinerary-canvas.css`, and `App.jsx` import order (`tokens.css` → `final.css` → `product-unification.css` → `FinalApp` / `itinerary-canvas.css`).
   - Reduced `!important` usage in [`trip/src/final/product-unification.css`](../../../trip/src/final/product-unification.css) from **599** to **137** (77% reduction), keeping `!important` strictly where legacy [`trip/src/final/final.css`](../../../trip/src/final/final.css) declares `!important` on matching selectors (e.g., `.editorialNav`/`.tripUnifiedHeader`/`.inviteGlass`, `.invitePhoto h1`, `.dashboardGrid`, `.preferenceCard`, `.memberList`).
   - Removed duplicated mobile `.tripUnifiedHeader` / `.tripUnifiedTabsWrap` / `.tripUnifiedTabs` rules from [`trip/src/final/plan-feature/itinerary-canvas.css`](../../../trip/src/final/plan-feature/itinerary-canvas.css) so `product-unification.css` is the single owner across all workspace pages.
   - Added `data-scroll-end` detection on `.tripUnifiedTabsWrap` in `LoadedTripShell` so the right-edge scroll fade hides cleanly once the final tab (`Invite`) is in view on 390px mobile.
   - **Retained Legacy Limitation:** Legacy `final.css` still contains historical high-specificity `!important` blocks from prior design iterations; full removal of `final.css` is intentionally deferred out of Increment 02 to avoid high-risk global regressions.
3. **My Trips Multi-Trip Collection & Image Fallback:**
   - Added `onError` fallback to `CartographicPlaceholder` (with attribution suppression) on `DashboardCard` and `TripCoverHero`.
   - Extended disposable E2E fixture ([`backend/scripts/pr06b4_e2e_fixture.py`](../../../backend/scripts/pr06b4_e2e_fixture.py)) with 3 additional trips for the organizer: Kyoto (real Unsplash cover + attribution, `upcoming`), Reykjavik (no cover + negative-cached fetch timestamp → deterministic `CartographicPlaceholder`, `planning`), and Big Sur (no cover + long title → `CartographicPlaceholder`, `completed`), plus 2 real `UpdateNotice` records (`plan` with item link + private `reminder`) and 1 open member `PlanItemChangeRequest`.
4. **Harness Integration:**
   - Registered `frontend.product-browser-acceptance` in [`harness/feature-map.json`](../../../harness/feature-map.json) and documented it in [`harness/README.md`](../../../harness/README.md), reusing `run_pr06b4_local_e2e.ps1 -ProductWideAcceptance` with the identical local-only disposable PostgreSQL safety contract.

## 2. Verification Evidence

### Real Browser Verification (`EXECUTED-PASS`)

Executed against an isolated local disposable PostgreSQL 18 cluster + FastAPI backend + Vinext frontend + Playwright Chromium (`chromium-1234`) via [`backend/scripts/run_pr06b4_local_e2e.ps1`](../../../backend/scripts/run_pr06b4_local_e2e.ps1) and [`frontend/tests/pr06b4-local-browser-e2e.mjs`](../../../frontend/tests/pr06b4-local-browser-e2e.mjs):

- **`frontend.product-browser-acceptance` (`-ProductWideAcceptance`):** **`EXECUTED-PASS`**
  - **My Trips (1440px, 1280px, 390px):** Verified multi-trip Collection grid (`>= 3` cards in Other trips), real Unsplash cover + attribution (Chicago, Kyoto), deterministic `CartographicPlaceholder` (`>= 2` cards: Reykjavik, Big Sur), long title wrapping, and workspace navigation.
  - **New Trip (1440px, 1280px, 390px):** Verified disabled-until-valid button state, title/destination input, inline `DateRangePicker` selection, real `POST /api/trips` (HTTP 200/201), post-create Invite transition, and new trip persistence on My Trips.
  - **Chat (1440px, 1280px, 390px):** Verified long-message send, deterministic assistant reply, header `Delete chat` enabled state, and zero layout clipping.
  - **Updates (1440px, 1280px, 390px):** Verified real `Itinerary stop updated` + `Preference reminder` notices, real open `PlanItemChangeRequest`, truthful `All` / `Change requests` / `Activity` tab switching, Organizer `Mark handled` visibility, `View activity →` navigation to Plan, and isolated Participant session confirming own request visibility without `Mark handled`.
  - **Preferences (1440px, 1280px, 390px):** Verified invalid budget validation error (`Ideal budget must be less than or equal to the maximum budget.`), `Yes, all dates` availability selection, valid `PUT /api/trips/{trip_id}/preferences/me` (HTTP 200), reload/re-entry persistence (`450` / `750`), expanded `laterFields`, and `Private by default` box.
  - **Members (1440px, 1280px, 390px):** Verified real 7-member roster, submission stats, `Remind` control, and `What you cannot do here` Organizer permission boundary.
  - **Invite & Join Invite (1440px, 1280px, 390px):** Verified real `/join/` invite link generation, Glacier Navigation header on standalone `/join/:token`, and isolated anonymous Guest Join flow entering workspace with zero page errors.
  - **Auxiliary & Accessibility Checks:** Verified Account / Profile page (Glacier Navigation, zero overflow), loaded `DM Sans` font, Glacier Navigation `rgb(57, 120, 141)`, zero unlabeled visible icon buttons, and mobile 390px `data-scroll-end="true"` hiding the right-edge scroll fade on `Invite`.
- **`plan.canvas-browser-acceptance` (`-CanvasAcceptance`):** **`EXECUTED-PASS`** — Full 12-scenario Canvas, Map, Final Plan Approval, Assistant Drawer, and Mobile 390px Touch Drag regression suite passed with zero regressions (11 screenshots captured).
- **`assistant.durable-conversation` (default mode):** **`EXECUTED-PASS`** — Full J11 + J01–J10 + RUNTIME-OFF durable conversation, lifecycle, and quarantine suite passed.

### Static, Contract & Build Verification (`EXECUTED-PASS`)

- `node harness/cli.mjs validate` — **`EXECUTED-PASS`** (5 features valid)
- `node --test harness/harness-lib.test.mjs` — **`EXECUTED-PASS`** (4/4 pass)
- All `frontend/tests/*.test.mjs` (plan canvas, direct editing, A2 collaboration, final plan approval, session runtime, navigation policy, preview integration) — **`EXECUTED-PASS`** (290/290 pass)
- `cd trip && npm run build` — **`EXECUTED-PASS`**
- `cd frontend && npm run build:trip-preview` — **`EXECUTED-PASS`**
- `cd frontend && npm run build` — **`EXECUTED-PASS`**

### Local Visual Evidence Directories (`VERIFIED`)

Screenshots generated and visually inspected locally (gitignored under `frontend/test-results/`):
- Latest Product-Wide 7-page + Join Invite + 1440/1280/390 set (23 PNGs): `frontend/test-results/canvas-browser-acceptance/f3a7383582ca/`
- Latest Plan Workspace regression set (11 PNGs): `frontend/test-results/canvas-browser-acceptance/b38b72e6f426/`

### Remaining Known Limitations (`NOT RUN` / Non-blocking)

- Legacy [`trip/src/final/final.css`](../../../trip/src/final/final.css) retains historical high-specificity `!important` blocks from prior design iterations (deferred to avoid high-risk global CSS rewrites).
- Production environment browser acceptance was **NOT RUN** (merge is not a production deployment).
- Live paid AI provider calls were **NOT RUN** (deterministic local assistant runtime used for acceptance).
- Public marketing landing pages (`/`, `/product`, `/how-it-works`, `/faq`, `/privacy`) were intentionally excluded from Increment 02.
- Some low-frequency and exceptional business paths do not yet have standalone browser acceptance coverage.
- AWS infrastructure changes, database migrations, and production deployment were **NOT RUN** (not authorized).

Long-term visual foundation, CSS ownership, and browser acceptance entrypoints have been distilled into [`application_docs/architecture/frontend-architecture.md`](../../architecture/frontend-architecture.md). PR #95 historical evidence remains preserved in place.


## 3. Post-release historical archive (2026-12-11)

This task is closed; do not treat the archive as a new development or release authorization. The original acceptance record above is preserved at its historical scope. After merge, the separately authorized **frontend-only production release succeeded**; see [canonical production delivery record](../../delivery-records/2026-12-11-frontend-experience-upgrade-release.md) (PR #98 merged). Authenticated production acceptance and live paid AI remain NOT RUN.

Owner requested a detailed conversation reconstruction and study archive, spanning the initial Visual Design Lead assignment through V1/V1.1, PR #95, PR #96, merge closeout and production deployment. Start with [Archive reading map](archive/README.md). Original recoverable source text and prototypes are retained separately from the retrospective, with scope and missing original binary assets explicitly recorded. Historical instructions do not replace AGENTS.md, current architecture, product rules or Harness.
