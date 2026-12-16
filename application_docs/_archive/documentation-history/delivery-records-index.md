# Delivery, QA and Release Records

> Historical archive: superseded index or redirect. For current ownership see the [application index](../../README.md). Original dated claims are retained.

Status: current index of point-in-time evidence
Last reviewed: 2026-12-11

This directory preserves what happened during bounded delivery tasks: pull requests, merges, reviews, QA, artifact publication, migrations, releases and production checks. These reports describe their recorded dates and evidence sources; they are not current operating instructions.

## Records

| Record | What it preserves | Evidence caveat |
| --- | --- | --- |
| [MERGE-PHASE1 — 2026-11-05](../release-history/MERGE-PHASE1_2026-11-05.md) | Merge sequence and audit trail for PR #49 followed by PR #48 | Merged to Main is distinct from production deployment; the record explicitly says neither merge was deployed or independently verified in production at that time |
| [P0 Activation Funnel — 2026-11-22](../../tasks/product-analytics/archive/P0-ACTIVATION-FUNNEL-FINAL-RECORD_2026-11-22.md) | Owner decisions, PR #54/#55 evidence, backend artifact-release incident, migration and production release history | Several details are DD-reported; raw migration log, PR #57 / 3c3ce0f6 team QA, and real-account smoke are marked NOT VERIFIED in the record |
| [P0 Activation Funnel close-out follow-up — 2026-12-08](../../tasks/product-analytics/archive/P0-ACTIVATION-FUNNEL-CLOSEOUT-2026-12-08.md) | What changed since the 2026-11-22 record: PR #59 merge, GitHub evidence for the 2026-11-22 runs, the R9 endpoint observation, and open items | Production persistence of funnel events is still NOT VERIFIED; R9 observation is reported by Cadensy_DD |
| [Option C close-out — 2026-12-08](../../tasks/option-c-invite/archive/OPTION-C-CLOSEOUT-2026-12-08.md) | Release source, release run IDs, Owner-reported Release R0–R8, R9 final production acceptance, deferred items and residual risks | R9 executed by Cadensy_DD, not independent QA; R0–R8 Owner-reported; one R9 check NOT RUN |
| [Frontend Experience Upgrade release — 2026-12-11](../../tasks/product-wide-visual-unification/archive/2026-12-11-frontend-experience-upgrade-release.md) | Frontend-only production release of PR #95 + PR #96 (`738bc9bb...`), artifact run `48848432960`, release run `48849773208`, active `tripsync-frontend:25`, backend unchanged (`tripsync-backend:44`), HTTPS/public E2E smoke (`48853885738`) | Public E2E covers anonymous entry only; authenticated 7-page production visual acceptance is marked NOT RUN |

## Evidence vocabulary

For every future delivery record, distinguish at least:

1. **Merged:** the source change is present on the target branch.
2. **Artifact published:** a build output or immutable image was created/pushed.
3. **Deployed:** the intended production release workflow completed against the stated target.
4. **Independently verified:** a separate QA/observation confirms the expected behavior.

Do not infer one level from another. Record exact source SHA, PR and workflow run IDs, target environment, verifier, timestamps/time zone, test scope, failures and explicit unknowns. A skipped check is not a passing test.

Keep the original point-in-time report intact when new evidence arrives. Add a follow-up record or update this index rather than silently rewriting the historical conclusion.

- [Option C delivery evidence](../../tasks/option-c-invite/archive/DELIVERY-INDEX.md) — original design QA and integrated repository merge; production rollout separate.
- [Option C close-out (2026-12-08)](../../tasks/option-c-invite/archive/OPTION-C-CLOSEOUT-2026-12-08.md) — production release and final acceptance; project COMPLETE.
