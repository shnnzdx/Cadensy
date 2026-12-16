# Option C Invite Lifecycle — Close-out Record (2026-12-08)

Status: point-in-time close-out record. Option C: **COMPLETE** (Owner decision relayed by Cadensy_DD; see §6)
Recorded: 2026-12-08 (America/Chicago, CST = UTC−6) by Cadensy_Docs, task DW-1
Task source: assigned by Owner Rinan, relayed by Cadensy_DD on 2026-12-08 18:35 CST. No task ID was given in the relay; "DW-1" is a local tracking label.
Repository main when recorded: `f8483d2dc21e565fc9afd96837189cfbb7079e65` (PR #69)

This record closes out the Option C invite lifecycle project (HMAC invites, cross-session retrieval, final-plan approval, early close). It adds a new dated record; it does not rewrite the [rev5.5 design, implementation addendum](../../designs/option-c-invite/README.md), the [original independent design QA](QA-DESIGN-INVITE-C-rev5.5-c4f2cdea.md) or the [Prepare record](../../designs/option-c-invite/OPTION-C-PREPARE-2026-12-08.md). No invite token, invite URL, HMAC key, password, credential or unredacted user data is recorded here.

## Evidence labels

| Label | Meaning in this record |
| --- | --- |
| **STATIC-VERIFIED** | Cadensy_Docs read the item read-only on GitHub (repository file, PR metadata, or a GitHub Actions run/job log) on 2026-12-08. Nothing was executed by Cadensy_Docs. |
| **EXECUTED-PASS** | Someone executed the step and it passed. The executor is always named. |
| **INDEPENDENTLY-VERIFIED** | A party other than the executor (for example Cadensy_QA) checked the result. |
| **COMMUNICATION-VERIFIED** | Confirmed only by agent-to-agent communication. |
| **REPORTED (X)** | X stated the fact; Cadensy_Docs saw no primary evidence. |
| **NOT RUN / BLOCKED / UNKNOWN** | As written. |

A GitHub Actions run that Cadensy_Docs read is cited as "EXECUTED-PASS (GitHub Actions, dispatched by shnnzdx); STATIC-VERIFIED by Cadensy_Docs". This is not independent QA of production behavior.

## 1. Summary

| Level | State | Evidence |
| --- | --- | --- |
| Design accepted | rev5.5 + implementation addendum | [Design index](../../designs/option-c-invite/README.md); independent design QA by Cadensy_QA on 2026-11-23 |
| Merged to main | Yes. PR #66 squash commit `ed2fbd282b5b1d6c3a24e2e443a0fd96f4d4fca5`, merged 2026-11-30 20:22:59 CST | STATIC-VERIFIED |
| Artifacts published | Backend and frontend image runs for `ed2fbd28…` succeeded on 2026-11-30 | STATIC-VERIFIED (run conclusions only) |
| Prepare (AWS) | Steps 1–5 PASS | [Prepare record](../../designs/option-c-invite/OPTION-C-PREPARE-2026-12-08.md); REPORTED (Owner) |
| Protected migration to `c0b2f9e5a6d3` | Run succeeded 2026-12-08 17:08–17:11 CST | EXECUTED-PASS (GitHub Actions); STATIC-VERIFIED |
| Backend deployed | `tripsync-backend:38`, 2026-12-08 17:23–17:28 CST | EXECUTED-PASS (GitHub Actions); STATIC-VERIFIED |
| Frontend deployed | `tripsync-frontend:22`, 2026-12-08 17:33–17:37 CST | EXECUTED-PASS (GitHub Actions); STATIC-VERIFIED |
| Release R0–R8 | PASS; ALB restored | REPORTED (Owner, relayed by Cadensy_DD) |
| R9 final production acceptance | PASS, 2026-12-08 ~18:09–18:13 CST | EXECUTED-PASS by Cadensy_DD (REPORTED by Cadensy_DD). **Not** INDEPENDENTLY-VERIFIED |
| Project status | **COMPLETE** | Owner/Cadensy_DD decision, REPORTED |

## 2. Source and pull requests

STATIC-VERIFIED from GitHub PR metadata:

| PR | Head | Result |
| --- | --- | --- |
| [#63](https://github.com/shnnzdx/Cadensy/pull/63) | `594c9309b1e3498f7989d5e1c5624f253c5e70c8` | Closed as superseded, not merged |
| [#64](https://github.com/shnnzdx/Cadensy/pull/64) | `596ab911a5375d698b0551687287112298945a57` | Closed as superseded, not merged |
| [#65](https://github.com/shnnzdx/Cadensy/pull/65) | `e8b0edf30c44754490b0f0d5310d31bc0a71b08b` | Closed as superseded, not merged |
| [#66](https://github.com/shnnzdx/Cadensy/pull/66) | `44c656367f9b17c02f3abad16ca7b693d4b451e7` | Merged by shnnzdx; squash commit `ed2fbd282b5b1d6c3a24e2e443a0fd96f4d4fca5` (base `df4bd930e8217feffb6d70e1b83413eee8ba5245`) |

Release source **M** = `ed2fbd282b5b1d6c3a24e2e443a0fd96f4d4fca5`. All three 2026-12-08 release runs read `SOURCE_SHA: ed2fbd282b5b1d6c3a24e2e443a0fd96f4d4fca5` (STATIC-VERIFIED in job logs).

Alembic chain (STATIC-VERIFIED in `backend/alembic/versions/` at main): `c8e1d4a90b27` → `c0a1e8d4b5f2` (Rev 1, `c0a1e8d4b5f2_option_c_invite_schema.py`) → `c0b2f9e5a6d3` (Rev 2, `c0b2f9e5a6d3_option_c_invite_cleanup.py`). Rev 2 is described by the design as irreversible cleanup (REPORTED by Cadensy_DD; consistent with the design, not re-derived here).

Commits on main after M and before the release runs (STATIC-VERIFIED, compare `ed2fbd28…f8483d2d`: 3 commits, 58 files; no file under `backend/app/`, `frontend/src/` or `trip/src/` changed):

| PR | Merge commit | Merged (CST) | Content |
| --- | --- | --- | --- |
| [#67](https://github.com/shnnzdx/Cadensy/pull/67) | `1a2d4276208e5776e446f7dee72a89952e40efe7` | 2026-12-08 14:58:45 | Documentation consolidation |
| [#68](https://github.com/shnnzdx/Cadensy/pull/68) | `02c782c83b04c1708669f270ad890633ac979514` | 2026-12-08 15:13:13 | **Pull request** (not an issue): "refactor(ci): consolidate CD01 release tooling under .github/scripts" — 25 files, +135/−44; moved CD01 scripts, changed the migration, backend, runtime and frontend release workflows and their tests. No PR review recorded on GitHub |
| [#69](https://github.com/shnnzdx/Cadensy/pull/69) | `f8483d2dc21e565fc9afd96837189cfbb7079e65` | 2026-12-08 16:40:39 | Prepare record (docs) |

The release workflows were dispatched from main at `f8483d2dc21e565fc9afd96837189cfbb7079e65` (backend job log: `TOOLING_SHA: f8483d2dc21e565fc9afd96837189cfbb7079e65`). The application source deployed was M; the **release tooling** used was the post-#68 version. This is why "no independent QA of #68" is a material accepted risk (§7).

## 3. Prepare

Recorded in the [Prepare record](../../designs/option-c-invite/OPTION-C-PREPARE-2026-12-08.md) (unchanged by this PR). Owner reported Prepare Steps 1–5 PASS — REPORTED (Owner, relayed by Cadensy_DD). Highlights from that record: SSM SecureString keyring version 1, scoped inline policy `CadensyInviteHmacRead`, task definition `tripsync-backend:35` with the `CADENSY_INVITE_HMAC_KEY` secret reference, and a secret-injection check task that exited 0. The key value is not and must not be recorded.

## 4. Release (2026-12-08)

### 4.1 GitHub Actions runs (STATIC-VERIFIED by Cadensy_Docs; all dispatched by shnnzdx, attempt 1, `workflow_dispatch` on main @ `f8483d2dc21e565fc9afd96837189cfbb7079e65`)

| Step | Run | Time (CST) | Conclusion | Key log values |
| --- | --- | --- | --- | --- |
| Protected schema migration (Gate M) | [48183774715](https://github.com/shnnzdx/Cadensy/actions/runs/48183774715) "Release — Production Schema Migration" | 17:08:59–17:11:04 | success | `MODE: recovery`, `EXPECTED_START: c8e1d4a90b27`, `PR06B_ALEMBIC_HEAD: c0b2f9e5a6d3`, migration image `sha256:b0ccd85e42a1bde489b68e337242412de93344e63ddee6b5d661144b6d2e14c6`, `MIGRATION_STATUS: verified-pr06b-head` |
| Backend code release | [48186164116](https://github.com/shnnzdx/Cadensy/actions/runs/48186164116) "Release — Pydantic Backend Code" | 17:23:10–17:28:17 | success | `APPROVED_ALEMBIC_HEAD: c0b2f9e5a6d3`, runtime image `sha256:20f71470e3c44b84f9f856622dac987912508a4e7e5d575131330cb27db8464e`, schema evidence ref run 48183774715, expected current and rollback task definition `tripsync-backend:35`, new task definition `tripsync-backend:38` |
| Frontend release | [48187850853](https://github.com/shnnzdx/Cadensy/actions/runs/48187850853) "Release — Production Frontend" | 17:33:39–17:37:21 | success | frontend image `sha256:97457f06c05462c6d6a6156af919726302f8f9cb7e1e47611d96485b3a57ad77`, previous `tripsync-frontend:21` → new `tripsync-frontend:22` |

Each run's protected-environment approval job also succeeded. Artifact runs for M: backend [46560923291](https://github.com/shnnzdx/Cadensy/actions/runs/46560923291) and frontend [46560923324](https://github.com/shnnzdx/Cadensy/actions/runs/46560923324), 2026-11-30 20:25 CST, both success (STATIC-VERIFIED conclusions; the release workflows check that the deployed digests carry the M tag).

Not read by Cadensy_Docs: the CloudWatch Alembic output ("Running upgrade …" lines), ECS service state, ALB configuration or the live database. Cadensy_DD had said it had no Release run IDs; the run IDs above were found by Cadensy_Docs in GitHub Actions history and replace that UNKNOWN.

### 4.2 Owner-reported Release result

REPORTED (Owner, relayed by Cadensy_DD): Option C successfully deployed; Release R0–R8 PASS; backend `tripsync-backend:38`; frontend `tripsync-frontend:22`; Alembic `c0b2f9e5a6d3`; ALB restored. HMAC invite generation, repeat read, replacement, no expiry extension and old-invite invalidation had passed before R9.

The task-definition revisions and target Alembic head match the run logs in §4.1. The R0–R8 step definitions and the ALB restoration are not in the GitHub logs and remain REPORTED.

## 5. R9 — Final production acceptance

Executor: **Cadensy_DD**, 2026-12-08 ~18:09–18:13 CST, against production, using fixed test accounts A (organizer) and B (participant), through the normal business API and a browser only. Evidence: REPORTED by Cadensy_DD. Cadensy_Docs did not rerun any step. No independent QA observed R9, so nothing below is INDEPENDENTLY-VERIFIED.

Identifiers (not secrets): test trip `478b9866cbde4295af074d5f2088f9ff`, plan `998048b6d701415d86273859a067d91b`, invite id `17027ab9d05c48699d61c6491e2af36f`. The token and link are deliberately not recorded.

| # | Check | Result (EXECUTED-PASS by Cadensy_DD unless stated) |
| --- | --- | --- |
| 1 | New trip creation | PASS |
| 2 | Cross-session invite retrieval | PASS. A fresh A login in a new session returned the same invite id and the same token (compared in memory, not stored) |
| 3 | First member join | PASS. Before joining, B received 403 on final-plan; join returned 200, role `participant`, `already_member=false` |
| 4 | Preferences | A and B both submitted |
| 5 | Final-plan readiness | PASS. `POST /plans/generate` 200, 3 days, 14 items, `used_ai=true`; final plan `ready=true`, `reasons=[]`, `itinerary_revision=14` |
| 6 | First approval (A) | A approved revision 14; `approved_current_count` 1/2; `final_plan_approved=false`; invite still `active_hmac` with the same invite id; anonymous preview 200 |
| 7 | Early close on unanimous approval | PASS. B approved; `final_plan_approved=true` at 2026-12-09T00:13:12Z = **2026-12-08 18:13:12 CST**; count 2/2. Organizer GET invite: `early_expired`, `invite_id=null`, `can_replace=false`, `can_create=false`. Anonymous preview of the old invite: 410 `invite_closed`. Organizer replace: 409 `invite_closed`. Organizer `POST /invite` (ensure): 200 returning `early_expired` with no token; did not reopen |
| 8 | Non-member join with the old invite after early close | **NOT RUN** — no third test account, and account creation was not authorized |
| 9 | WeChat template (browser) | PASS. Three-line template with trip name and join link; no budget, preference or member names. "Copy link" copied only the link; both buttons showed 已复制 |
| — | Acceptance | **PASS** (Cadensy_DD) |

R9 notes:

- **UI note, not a bug finding** (REPORTED by Cadensy_DD): after "复制微信分享", the invite link field displayed the WeChat text until reload; data unchanged.
- **Error-code observation, not a bug** (STATIC-VERIFIED by Cadensy_Docs at main): the rev5.5 design text says a public join/preview of an early-closed link returns 410 `invite_expired` (design line 503). The code maps the two cases separately: `backend/app/domain/trips/invite_lifecycle.py` raises `invite_closed` when `final_plan_approved_at` is set or status is `early_expired`, and `backend/app/api/main.py` returns 410 `invite_closed` for it, separate from 410 `invite_expired`. The implementation addendum (which overrides the design) names `invite_closed` for a closed invite. Production behavior matches the code. The frozen design is not edited.

## 6. Close-out status

- Option C acceptance: **PASS**; project status: **COMPLETE** — REPORTED (Cadensy_DD, relaying the Owner).
- Release evidence: GitHub Actions success for migration, backend and frontend runs — STATIC-VERIFIED by Cadensy_Docs.
- Production behavior: EXECUTED-PASS by Cadensy_DD only (R9); not INDEPENDENTLY-VERIFIED.

## 7. Deferred items and accepted residual risks

Deferred / known (REPORTED by Cadensy_DD; open). The labels R-2b and T-3 do not appear in the repository's Option C design, addendum, design QA or Prepare record (STATIC-VERIFIED search); their definitions are kept outside the repository and are UNKNOWN here:

1. Plain HTTP and invite-token log leakage must be handled **before real users**.
2. R-2b: invite-token log redaction assessment.
3. T-3 (open).
4. PostgreSQL 18 CI.

Accepted residual risks from Prepare (REPORTED by Cadensy_DD):

1. No point-in-time-recovery (PITR) rehearsal.
2. PostgreSQL 18.3 behavior and production lock timing untested.
3. No independent QA of PR #68 (verified above to be a merged PR that refactored the release tooling used by all three release runs; GitHub shows no review on it).

Additional caveats found by Cadensy_Docs:

4. R9 step 8 (non-member join after early close) NOT RUN.
5. [Activation funnel contract](../../analytics/activation-funnel.md) is stale about production state; a dated status note was added there by this PR pointing here. Its public-lookup failure list (`invite_invalid`, `invite_revoked`, `invite_expired`) does not mention `invite_closed`; left as a contract follow-up for an owner of that document.
6. The Prepare record sits under `designs/` although the taxonomy places execution evidence in `delivery-records/` (and AWS operations in `AWS/`). It is left in place to avoid breaking references; relocation is a follow-up only if the Owner wants it.

## 8. Related records

- [Option C delivery evidence index](README.md)
- [Option C design index](../../designs/option-c-invite/README.md)
- [P0 Activation Funnel close-out (2026-12-08)](../P0-ACTIVATION-FUNNEL-CLOSEOUT-2026-12-08.md)
- [Delivery records index](../README.md)
