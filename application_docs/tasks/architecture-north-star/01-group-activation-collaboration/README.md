# Section 01 — Group Activation & Collaboration Delivery Archive

*From activation audit to executable North Star measurement: read-only weekly America/Chicago scoring, privacy blacklist hardening, dual-session protection proof, and generation-milestone verification.*

**Status:** Implemented and verified locally on PostgreSQL 18 in [PR #165](https://github.com/shnnzdx/Cadensy/pull/165) (branch `feat/north-star-section1-group-activation`, base [`ddf5560`](https://github.com/shnnzdx/Cadensy/commit/ddf5560c3529c86d65bba430253256c4c77baf83), commit [`2c1c79b`](https://github.com/shnnzdx/Cadensy/commit/2c1c79b83df5fcba66b69bbb5524d52ba6fc807c), 2026-12-18; pending review/merge). **Live production pilot observation and guest-to-account identity linking remain `NOT RUN`.** This archive preserves audit findings, design decisions, file ledger, executed verification evidence, and honest limitations; it does not authorize merge, deployment, or spend.

[Architecture North Star](../README.md) · [Option C Invite](../../option-c-invite/README.md) · [Activation Funnel Contract](../../../analytics/activation-funnel.md) · [Engineering Harness](../../../../harness/README.md) · [Application index](../../../README.md)

## 1. Context, Scope & Read-Only Audit Findings

[Architecture North Star](../README.md#what-we-want-to-learn) centers Cadensy's pre-launch pilot on one measurable question:

> **Can a group agree on a usable trip together and return to it when plans change?**

Before PR #165 (at `main` `ddf5560`), `activation_event` captured funnel milestones and `plan_change` / `item_approval` / `final_plan_approval` persisted edits and approvals, but there was no read-only evaluator computing the weekly North Star metric, `activation.py` relied only on per-event allowlists without an explicit application-level blacklist for `prompt` / `invite_link`, and Section 1 had no dedicated Harness slice.

### Read-Only Audit of `first_plan_created` Across Generation Paths
- **Legacy / rules path** ([`backend/app/domain/plans/generator.py`](../../../../backend/app/domain/plans/generator.py), `_write_items`, line 1817): calls `record_first_plan_change(db, plan_id=plan.id, origin=origin)` (`ai_generate` or `rule_generate`).
- **Next Planner path** ([`backend/app/domain/plans/initial_publication.py`](../../../../backend/app/domain/plans/initial_publication.py), `publish`, line 221): calls `record_first_plan_change(db, plan_id=plan.id, origin='ai_generate')`.
- **Result:** Both generation paths already record `first_plan_created` via the exact same idempotent `dedup_key = f"first_plan_created:{trip_id}"` (`ON CONFLICT (dedup_key) DO NOTHING`). Zero Planner source edits were needed (keeping parallel Section 2 work untouched).

## 2. Design & Scoring Contract

1. **Read-Only Weekly Evaluator ([`backend/app/domain/analytics/weekly_collaboration.py`](../../../../backend/app/domain/analytics/weekly_collaboration.py))**
   - **Calendar week:** `America/Chicago` Monday 00:00:00 (inclusive) to next Monday 00:00:00 (exclusive) (`week_convention: "monday_sunday_america_chicago"`).
   - **Qualifying trip per week (counted once per week):**
     1. Not excluded as a seed, demo, or test trip.
     2. Usable plan exists by week end (`Plan.status == "active"` with `>= 1` non-removed `PlanItem`, created/published before `week_end`).
     3. `>= 2` distinct human memberships contributed during that week via preference submission (`activation_event` `preferences_submitted`/`preferences_updated` or `Preference.submitted_at`), committed human edit (`PlanChange` with non-null `actor_membership_id` and non-system origin), or explicit approval (`ItemApproval` / `FinalPlanApproval`).
     4. `>= 1` non-organizer membership (`role != "organizer"`) committed a human edit or explicit approval on the shared plan that week.
   - **Exclusions:** System writes (`ai_generate`, `rule_generate`, `preference_update`, null actors), retries (deduplicated per `(week, trip_id)` and distinct `membership_id`), passive views (`invite_opened`, `trip_created`, `member_joined`, share copies), and demo/test trips (reusing `KNOWN_DEMO_TRIP_NAMES`, `FIXED_ACCOUNT_EMAILS`, `DEMO_ONLY_EMAILS` from `purge_demo_data.py`, internal test domains `cadensy.local`/`test.local`/`example.test`/`invalid`, plus optional `excluded_trip_ids` / `excluded_email_domains`).
   - **Return visits:** Trips active in a later Chicago week after an earlier qualifying week are tracked separately (`return_visit_count`, `return_visit_trip_ids`, `is_return_visit`) without double-counting the weekly score.
   - **Honest guest identity continuity:** Distinguishes `account` vs `guest` contributors and explicitly emits `identity_continuity_status: "unknown_guest_to_account_unlinked"` whenever guest contributions exist (never fabricating merged guest-to-account identities).
   - **Zero PII / secrets:** Output omits emails, display names, private preferences, budgets, prompts, and invite links.

2. **Activation Privacy Blacklist Hardening ([`backend/app/domain/analytics/activation.py`](../../../../backend/app/domain/analytics/activation.py))**
   - Added application-level `FORBIDDEN_METADATA_KEYS` defense-in-depth (explicitly blocking `prompt`, `prompts`, `invite_link`, `invite_url`, `original_text`, `private_note`, budgets, and PII) without requiring a DB schema migration.

3. **Harness Registration (`collaboration.group-activation`)**
   - Registered as the 13th slice in [`harness/feature-map.json`](../../../../harness/feature-map.json) (`owner: "Activation & Collaboration"`, `task_home: "application_docs/tasks/architecture-north-star/README.md"`, `evidence_tier: "identity_privacy_or_schema"`), leaving all `planner.*` anchors untouched.

## 3. Delivered File Ledger (PR #165 — `2c1c79b`)

| File | Responsibility |
| --- | --- |
| [`backend/app/domain/analytics/weekly_collaboration.py`](../../../../backend/app/domain/analytics/weekly_collaboration.py) | Read-only `America/Chicago` weekly North Star collaborative trip evaluator. |
| [`backend/app/domain/analytics/activation.py`](../../../../backend/app/domain/analytics/activation.py) | Hardened application-level `FORBIDDEN_METADATA_KEYS` privacy guard. |
| [`backend/tests/test_north_star_section1_group_activation.py`](../../../../backend/tests/test_north_star_section1_group_activation.py) | 6 PostgreSQL 18 acceptance tests covering solo organizer, guest edit + retries + return visits, demo/test exclusion, dual-session protection/conflict, privacy contract, and `first_plan_created` dedup. |
| [`harness/feature-map.json`](../../../../harness/feature-map.json) | Registered `collaboration.group-activation` slice (13 total features). |
| [`harness/README.md`](../../../../harness/README.md) | Updated slice count (13) and Feature Map table. |
| [`application_docs/tasks/architecture-north-star/README.md`](../README.md) | Updated Section 1 status, guest identity caveat, and test anchors. |
| [`application_docs/tasks/option-c-invite/README.md`](../../option-c-invite/README.md) | Linked Section 1 collaboration measurement continuation without altering historical Option C closeout records. |

## 4. Executed Verification Evidence (2026-12-18)

| Command | Status | Executed Result |
| --- | --- | --- |
| `cd backend; .\.venv\Scripts\pytest.exe tests\test_north_star_section1_group_activation.py -v` | `EXECUTED-PASS` | **6 passed** on local PostgreSQL 18 |
| `cd backend; .\.venv\Scripts\pytest.exe tests\test_north_star_section1_group_activation.py tests\test_activation_events.py tests\test_a2_item_approvals.py tests\test_direct_plan_edits.py tests\test_realtime_collaboration.py -q` | `EXECUTED-PASS` | **95 passed** in 39.96s on local PostgreSQL 18 |
| `node harness/cli.mjs validate` | `EXECUTED-PASS` | `Harness feature map valid (13 features).` |
| `node --test harness/harness-lib.test.mjs` | `EXECUTED-PASS` | **14 passed** |
| `node harness/cli.mjs impact backend/app/domain/analytics/weekly_collaboration.py backend/app/domain/analytics/activation.py backend/tests/test_north_star_section1_group_activation.py` | `EXECUTED-PASS` | Matched `collaboration.group-activation`, `highest_evidence_tier: "identity_privacy_or_schema"`, `unmapped: []`, `checks_run: false` |
| Production pilot observation & guest-to-account linking | `NOT RUN` | Deferred by design for initial pilot; requires manual pilot reconciliation and separate authorization |

## 5. Remaining Limitations & Follow-Ups

- **Guest-to-account identity continuity (`unknown_guest_to_account_unlinked`):** `GuestSession` and `TripMembership` intentionally remain unlinked to future account registrations in this slice. Pilot operators must manually reconcile cases where the same person joins as a guest and later creates an account on the same trip.
- **No write-path mutation changes:** `weekly_collaboration.py` is strictly read-only over existing persisted tables; no new `activation_event` write triggers or DB schema migrations were added.
- **Production verification:** Live database event persistence and real-group pilot measurement remain `NOT RUN`.
