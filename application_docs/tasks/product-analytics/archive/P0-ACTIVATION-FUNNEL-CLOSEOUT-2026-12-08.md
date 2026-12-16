# P0 Activation Funnel — Close-out Follow-up (2026-12-08)

Status: point-in-time follow-up record. P0 remains **COMPLETED** as recorded on 2026-11-22; production data persistence remains **NOT VERIFIED**
Recorded: 2026-12-08 (America/Chicago, CST = UTC−6) by Cadensy_Docs, task DW-1
Task source: assigned by Owner Rinan, relayed by Cadensy_DD on 2026-12-08 18:35 CST. No task ID was given in the relay; "DW-1" is a local tracking label.
Repository main when recorded: `f8483d2dc21e565fc9afd96837189cfbb7079e65`

This record follows the [P0 final record of 2026-11-22](P0-ACTIVATION-FUNNEL-FINAL-RECORD_2026-11-22.md), which stays unchanged (blob `8ca420f4cbaf4b0fbfe07c4ce90f3e78ca01a6c8`, identical to the copy merged by PR #59 at `66dc3cfa626d4ce211627fe6ae3c5775a1299ba4`; the file was later moved from `application_docs/` into `delivery-records/` without content change, and no copy remains at the old path). It records what changed between 2026-11-22 and 2026-12-08 and what is still open. The [activation funnel contract](../../../analytics/activation-funnel.md) remains the event and metric definition.

Labels follow the [Option C close-out record](../../option-c-invite/archive/OPTION-C-CLOSEOUT-2026-12-08.md#evidence-labels): STATIC-VERIFIED (read-only on GitHub by Cadensy_Docs), EXECUTED-PASS (executor named), INDEPENDENTLY-VERIFIED, COMMUNICATION-VERIFIED, REPORTED (who), NOT RUN, BLOCKED, UNKNOWN.

## 1. Status at a glance

| Item | 2026-11-22 record | 2026-12-08 status |
| --- | --- | --- |
| P0 project | COMPLETED (local record; PR #59) | COMPLETED — unchanged |
| PR #59 (final record) | Opened | Merged 2026-11-22 17:03:39 CST by shnnzdx, merge commit `66dc3cfa626d4ce211627fe6ae3c5775a1299ba4` — STATIC-VERIFIED |
| Real-account manual smoke test | Not done, NOT VERIFIED (§6, §9) | Partially exercised during Option C R9 (see §2); a dedicated P0 smoke test is still **NOT RUN** |
| Funnel data actually written to production | NOT VERIFIED | **Still NOT VERIFIED.** Production `activation_event` rows have not been read |
| 2026-11-22 production runs (45046230145, 45050004725, 45052327129) | Reported by Cadensy_DD, NOT VERIFIED | Run conclusions and key inputs now STATIC-VERIFIED (§3) |
| Migration log raw text | Not read | GitHub job log read; the CloudWatch Alembic output itself is still **not read** |
| `3c3ce0f6` on main | Unknown | Yes: PR #58 squash commit `3c3ce0f694fbbc59b6f851adfafea71acbdd72ea`, merged 2026-11-22 11:48:45 CST — STATIC-VERIFIED |
| Team QA of PR #57 / `3c3ce0f6` | Not done | Still not done: no review on PR #57 or PR #58 on GitHub, no QA record found in the repository |
| PR #54 other 36 files | No QA report | Unchanged; no new QA record found |
| P0-D email reminders | Deferred | Deferred; no change found |
| BACKLOG-P0-JOIN-409 | Open / backlog | Open; no GitHub issue or PR found for it. UNKNOWN whether tracked elsewhere |
| Production schema | `c8e1d4a90b27` | Moved to `c0b2f9e5a6d3` by the Option C release (run 48183774715, 2026-12-08 17:08–17:11 CST, success — STATIC-VERIFIED). Production `activation_event` contents were not read |

## 2. 2026-12-08 observation during Option C R9

REPORTED by Cadensy_DD (executor of R9, 2026-12-08 ~18:09–18:13 CST): in the browser, the "Copy link" and "复制微信分享" clicks on test trip `478b9866cbde4295af074d5f2088f9ff` sent `POST /api/trips/{trip_id}/activation-events` requests that succeeded.

This shows only that the production endpoint accepted those requests. It does **not** show that `invite_link_copied` or `invite_shared_wechat_template` rows were persisted, and it says nothing about server-side events (`trip_created`, `invite_created`, `invite_opened`, `member_joined`, `preferences_submitted`, `first_plan_created`). R9 was not independently verified.

Cadensy_DD offered the Owner a read-only count of `activation_event` rows for the R9 test trip. That read was **not authorized and NOT RUN**.

## 3. 2026-11-22 production runs — now read on GitHub

STATIC-VERIFIED by Cadensy_Docs from GitHub Actions on 2026-12-08 (all dispatched by shnnzdx; times CST):

| Run | Workflow | Time | Conclusion | Run head (tooling) | Key log values |
| --- | --- | --- | --- | --- | --- |
| [45046230145](https://github.com/shnnzdx/Cadensy/actions/runs/45046230145) | Release — Production Schema Migration | 10:52:19–10:54:31 | success | `05d92ca703fccf6b8a40af24957c60469079479b` | `SOURCE_SHA: bb4791fcf17a5678b72fea19c42169bbeb75d732`, `MODE: recovery`, `EXPECTED_START: b7d3a1e9c642`, migration image `sha256:2d55a69208593f15354146c09bbb9fc93828c7d0c5b1b25988474e2aa454802d` |
| [45050004725](https://github.com/shnnzdx/Cadensy/actions/runs/45050004725) | CD-04 — Manually Approved Pydantic Code Release | 11:32:20–11:37:12 | success | `5d3f44eb5f4114faed991d28d9b79e4f4250a32b` | `TOOLING_SHA: 5d3f44eb…`, `SOURCE_SHA: bb4791fcf17a5678b72fea19c42169bbeb75d732`, runtime image `sha256:0de389ecebd85290c58bd61b9fbfa8d5e66b1020662c8ba45ab57dfdf7997fac`, new task definition `tripsync-backend:34` |
| [45052327129](https://github.com/shnnzdx/Cadensy/actions/runs/45052327129) | Release — Production Frontend | 11:57:37–12:01:34 | success | `3c3ce0f694fbbc59b6f851adfafea71acbdd72ea` | `SOURCE_SHA: 1b9e3ff2d35f13d416b33c952138583bf67ac31c`, frontend image `sha256:34ff3bfb1afbfc1f7eb4adb87194b3f234a107fa21caf32fad05e62f8b2eb9b2` |

Clarification against the 2026-11-22 record (which is not edited): that record §5 lists the CD-04 run's "source" as `5d3f44eb` (PR #57). The job log shows `5d3f44eb…` was the workflow/tooling commit and the application `SOURCE_SHA` was `bb4791fcf17a5678b72fea19c42169bbeb75d732` (PR #55 merge). The digests and run IDs match that record.

## 4. Open items carried forward

1. Production persistence of funnel events: **NOT VERIFIED**. Closing it needs an Owner-authorized read-only query (for example an `activation_event` count for the R9 test trip) or a run of `backend/analytics/run_activation_funnel.py` against production. NOT RUN.
2. Dedicated real-account P0 smoke test (repeat copy, join, 60-second preferences): NOT RUN.
3. Team QA of PR #57 (`5d3f44eb5f4114faed991d28d9b79e4f4250a32b`) and PR #58 (`3c3ce0f694fbbc59b6f851adfafea71acbdd72ea`): NOT RUN.
4. CloudWatch Alembic output for run 45046230145 (`Running upgrade b7d3a1e9c642 -> c8e1d4a90b27`): not read by Cadensy_Docs. UNKNOWN beyond the GitHub run conclusion.
5. PR #54's other 36 files: no QA report.
6. P0-D email reminders: deferred.
7. BACKLOG-P0-JOIN-409: open.
8. The [activation funnel contract](../../../analytics/activation-funnel.md) production-state paragraph was stale; this PR adds a dated status note there instead of rewriting it.

## 5. Related records

- [P0 final record (2026-11-22)](P0-ACTIVATION-FUNNEL-FINAL-RECORD_2026-11-22.md)
- [Option C close-out (2026-12-08)](../../option-c-invite/archive/OPTION-C-CLOSEOUT-2026-12-08.md)
- [Activation funnel contract](../../../analytics/activation-funnel.md)
- [Delivery records index](../../../_archive/documentation-history/delivery-records-index.md)
