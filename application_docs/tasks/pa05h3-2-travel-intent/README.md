# PA-05H.3.2-FE — Travel intent and walking preferences

**Draft for Frontend Lead and Architect review. Product acceptance remains OPEN.**
Base Main: `f48f5e48c636470e30a846d5aa257d44bfd5874a` (#185).
Dependency: [#188 backend Draft](https://github.com/shnnzdx/Cadensy/pull/188),
[early shared contract at 8aef14b3](https://github.com/shnnzdx/Cadensy/blob/8aef14b3b57af99186a543735c59226ba9fffe95/AI_enhanced/next-generation-agent/tasks/pa05h3-2-preference-contract.md),
which depends on [#187](https://github.com/shnnzdx/Cadensy/pull/187).
Do not merge this independently ahead of the implemented backend.

## UX and implementation

- Keep the shared Organizer/Member Preferences V2 form and existing
  navigation, auth/session and Workspace boundaries. Separate broad interests
  from an optional place list immediately before pace. One experience per
  custom-interest entry. The early contract retains the 3-interest cap;
  places have a separate 6-name cap and 160-character validation.
- A place is either preferred or required. Text entry, explicit consequence
  before choosing required, edit/remove, keyboard Enter/Escape, normalized
  duplicate detection and long-name wrapping. Bookings are not a third intent;
  use the already-authorized existing Workspace booking control.
- Reuse member-scoped Preferences GET/PUT. Map place intents and independent
  explicit permission booleans to actual early contract fields. Local form IDs
  or resolution presentation never go on the wire. Read-back without an
  authoritative resolution verdict is explicitly submitted, match not confirmed.
  There is no direct provider API call and no claimed verification.
- External AI interest disclosure defaults to false per interest. Place model
  and provider permissions are individually explicit and require both for
  external place resolution. Distinct from existing group visibility for
  budget and constraints. No new private storage/logging or public events.
- New walking requirements send scope `planned_transfers`; old missing or
  whole-day scope is marked review required and only changed after explicit
  confirmation. Preserve importance and visibility, use existing PATCH, and
  distinguish blank/invalid input from a true zero. Actual walking may exceed
  the included estimated planned transfers.
- Legacy running/finalizing event may be premature; show neutral working
  copy. Only publishing/succeeded lifecycle shows workspace preparation.
  Existing cancellation/retry and authoritative CW V2 transition unchanged.
- Preserve unsaved form on rejected request; in-flight synchronous guard,
  scope/identity and stale GET fences, and write-after read-back. A confirmed
  constraint mutation returns its acknowledgement even if Workspace refresh
  fails. An unconfirmed constraint write does not permit immediate blind
  re-submission. Draft guard covers Invite and workspace navigation links;
  explicit discard remains available. Browser history/reload is not
  persisted, and an ambiguous preference PUT after refresh failure still
  needs coordinated contract review.
- CSS scoped to the relevant controls; corrected legacy large radio/checkbox
  layout observed in screenshots, no Workspace redesign.

Production source delta: **+426 / −50** across seven files (excludes
regenerated embedded assets, tests and documentation).

## Executed evidence (offline)

- Full local frontend build and Node test suite: **413 passed, 1 skipped**
  (414 total). Embedded Trip build synchronized; existing large bundle warning.
- Harness map 13 features validated. Preview integration and PE-10 frontend
  copy checks passed; PE-10 PostgreSQL check NOT RUN.
- Real Chromium with intercepted self-scoped API: Chicago organizer saved
  architecture/history/museums separately from two required places, exercised
  consent, explicit old walking scope PATCH, 422 preservation/retry, and GET
  read-back. Lisbon saved relaxed interests and an explicit empty place list.
  Paris organizer and participant separately submitted/restored their own
  interests and private ideal budget (maximum null). These are synthetic
  separate browser sessions, not a real two-member server trip.
- Isolated component Chromium at 1440/1280/390: add/edit/remove, duplicate,
  keyboard, long names, unresolved required guidance, empty Lisbon, Paris
  fixtures, zero page errors and no horizontal overflow. The controlled
  resolution response is a component-only fixture, not real API data.
- Existing Invite guard browser regression passed. The existing H.2 browser
  regression reached authoritative CW V2 handoff; its unrelated historical
  evidence fixture failed waiting for “View details”. The generation-only
  rerun **passed** generation, cancellation, retry, neutral premature phase
  and authoritative handoff; it does not claim the unrelated fixture passed.
- Independent QA reviewed early contract matching and flagged stale read /
  unmount / acknowledged mutation vs refresh issues; fixed in the source.
  Final full PostgreSQL/backend/joint review remains open.

## Screenshots

| Scenario | Evidence |
| --- | --- |
| Chicago real mounted UI, mock API | [1440 places](screenshots/actual-chicago-1440.png) · [walking](screenshots/actual-chicago-walking-1440.png) |
| Lisbon no places, mounted UI, mock API | [1280](screenshots/actual-lisbon-1280.png) |
| Paris mounted UI, mock API | [Organizer 390](screenshots/actual-paris-organizer-390.png) · [Member 390](screenshots/actual-paris-participant-390.png) |
| Chicago isolated controlled resolution UI | [1440](screenshots/chicago-1440.png) · [1280](screenshots/chicago-1280.png) · [390](screenshots/chicago-390.png) |
| Empty and separate-role presentation fixtures | [Lisbon 1280](screenshots/lisbon-empty-1280.png) · [Paris organizer 390](screenshots/paris-organizer-390.png) · [Paris member 390](screenshots/paris-member-390.png) |

Run browser suites from root with local Trip Vite on port 5178:
```sh
npm --prefix trip ci
npm --prefix frontend ci
npm --prefix trip run dev -- --host 127.0.0.1 --port 5178
# separate terminal, same local network
node frontend/tests/pa05h3-2-travel-intent-browser.mjs
node frontend/tests/pa05h1-trip-preferences-browser.mjs travel-intent
node frontend/tests/pa05h1-trip-preferences-browser.mjs guard
PA05H2_SCREENSHOT_DIR=/tmp/pa05h32-generation node frontend/tests/pa05h2-generation-workspace-browser.mjs --generation-only
npm --prefix frontend run build:trip-preview
npm --prefix frontend test
```

## Required backend handoff and remaining acceptance

The early contract is not the finished implementation. In particular
GET/PUT place requests currently specify no authoritative per-place matching
state or stable public unresolved-required reason code. Align any real status
projection and privacy-safe fixed codes with #188, preserving actor-scoped
details and no unsupported match claims. Confirm explicit-empty clearing,
consent defaults/withholding, old walking scope, and revision/failure
semantics using #188 actual final HEAD and disposable PostgreSQL, mocked
external boundaries. Chicago two participants, Lisbon generation from saved
preferences, and Paris true multi-member isolation require that real local
integration before final product acceptance. No live provider or AI calls,
paid experiments, deployment, merge, evidence recovery redesign or production
activation. GitHub CI is separate from local evidence.

## Final backend handoff review — 2026-12-20

Original FE #189 and prerequisite #187 are now merged. Review base main
`79fe58c59fa6dbf741c47c6e09ae61d336ac2ee4`; BE #188 remains a draft at
`ba411458b9a67c878c95662ab3d8f1a2b9930653`, targeting the historical #187 branch.
[Final contract](https://github.com/shnnzdx/Cadensy/blob/ba411458b9a67c878c95662ab3d8f1a2b9930653/AI_enhanced/next-generation-agent/tasks/pa05h3-2-preference-contract.md)
and [BE evidence](https://github.com/shnnzdx/Cadensy/actions/runs/50682588962).
The BE reports 203 targeted PostgreSQL tests and 12/12 synthetic matrix cases
matching admission expectations, with all 10 CI jobs successful. This is
separate backend evidence, not a combined browser run.

- Actual BE preferences GET/PUT still returns the submitted self-scoped list,
  separate permissions and no per-place resolution verdict; keep the neutral
  submitted label. Explicit-empty, legacy, walking scope and publication
  semantics match the shared contract by source review.
- Added fixed generation text for `REQUIRED_PLACE_UNRESOLVED`,
  `REQUIRED_PLACE_NOT_SCHEDULED`, `OPTIONAL_PLACE_UNRESOLVED` and the legacy
  `REQUIRED_PLACE_UNVERIFIED` reason. Optional omissions cannot be presented as
  the cause of a blocked itinerary. Unknown text never becomes product copy;
  do not identify an individual member or echo a requested place name.
  Retain the existing organizer-only success disclosure and no new runtime or
  navigation behavior. The optional notice does not alter approval gates.
- Targeted frontend checks: **18 passed**; full frontend build and regression:
  **414 passed, 1 skipped**. Embedded preview regenerated. Added mock-browser
  cases to the existing generation script (`--place-diagnostics-only`), but
  not executed successfully: Playwright's browser is missing and the system
  Chromium wrapper has no executable in this environment.
- Main's squash of #187 (`094908d`) and its original `48bcce0` have identical
  Git trees (`e1cd43bb44e3686e28af5774fd66d99a7752e0a6`). Ordinary merge-tree
  of main and #188 reports six conflicts due to the historical common base.
  Explicit verified merge base `48bcce0` produces a clean hypothetical merged
  tree; backend owner should replay only #188's commits onto current main and
  rerun CI, rather than manually merging duplicate #187 changes. No backend
  branch was changed by the frontend review.
- Product acceptance remains **OPEN**. Real PostgreSQL and the required
  backend dependencies are absent in this environment. After #188 is based
  on main, run disposable PostgreSQL + browser integration including actual
  Chicago, Lisbon and Paris persistence, isolation, unchanged facts fences,
  safe diagnostic projection and authoritative lifecycle. No live model or
  provider requests, production configuration change, merge, or deployment.
