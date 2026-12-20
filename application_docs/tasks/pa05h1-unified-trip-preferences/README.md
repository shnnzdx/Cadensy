# PA-05H.1-FE — Unified trip setup and preferences

## Decision and journey

The Owner-approved FE-D01 direction keeps shared setup separate from personal preferences. Previously Create Trip displayed several unsaved fields and sent the organizer to Invite. The new flow collects the five supported trip fields, creates the trip once, and opens Preferences V2. The organizer can open Invite from the shared trip summary. Members reach the same preferences page with read-only trip details.

Preferences V2 continues to own interests, pace, availability, budget, structured requirements and visibility. The existing self-scoped preference and constraint requests remain unchanged. No other member's preference values are loaded or shown by the summary.

## Contract limits

- Trip creation accepts name, destination, dates, expected group size and currency. Destination remains free text and the server normalizes supported city names.
- Trip read and list responses omit expected group size and currency. The current workspace retains the submitted size while mounted. On a fresh load it shows “Not available” for size. Currency is read from the existing destination-knowledge response.
- No trip-update endpoint is available in the inspected API. Setup is editable during creation and read-only afterward. An organizer can invite people through the existing flow.
- Trip creation has no server idempotency key. A synchronous client guard prevents double submission. An ambiguous network or server failure blocks resubmission and directs the user to My Trips to check the outcome. A lost response cannot be reconciled automatically.
- The form retains values during recoverable errors. Unsubmitted setup values are not persisted across a reload.

## Browser evidence

Chromium used a local Vite preview and synthetic, intercepted API responses. No live provider or LLM requests were made. Desktop checks used 1440px and 1280px, with 390px mobile checks.

| View | Screenshot |
| --- | --- |
| Previous Create Trip | [1440px](screenshots/01-create-before-1440.png) |
| Organizer setup | [1440px](screenshots/02-organizer-setup-1440.png) |
| Organizer preferences | [1440px](screenshots/03-organizer-preferences-1440.png) |
| Member read-only details | [1280px](screenshots/04-member-details-1280.png) |
| Member preferences | [1280px](screenshots/05-member-preferences-1280.png) |
| Validation | [1440px](screenshots/06-validation-1440.png) |
| Mobile setup | [390px](screenshots/07-create-mobile-390.png) |
| Mobile preferences | [390px](screenshots/08-member-preferences-mobile-390.png) |

Run the browser fixture from the repository root with the Trip Vite server on 127.0.0.1:5178 and run `node frontend/tests/pa05h1-trip-preferences-browser.mjs after`. The fixture checks validation, retry, simultaneous submits, organizer and member saves, and mobile overflow.

## Verification

The focused setup tests, browser fixture, Harness validation, preview integration check, Trip preview build and frontend test suite passed. The frontend suite reported 395 passed and one skipped. The local PostgreSQL runtime was unavailable, so the full disposable-database browser suite was not run.

Standalone frontend TypeScript checking reports existing missing Vite/Cloudflare types in login, signup, database and worker files. Full frontend lint reports existing errors in unrelated app and session test files and warnings from generated assets. The changed frontend test files passed focused lint. The build reports the existing large-chunk warning.

## Architect correction

The pre-correction browser fixture reproduced an unsaved budget disappearing after Invite → Preferences. The Invite link now asks for confirmation when the personal form, custom interest input or constraint editor contains unsaved work. Cancel keeps the editor intact. Explicit discard follows the link without submitting preferences. Clean navigation and successful saves retain their existing behavior.

Run `node frontend/tests/pa05h1-trip-preferences-browser.mjs guard` with the local Vite preview to verify clean, cancelled, confirmed, constraint-editor, save and member cases. The same pass restored the shared date-range predicate used by the limited-availability picker.
