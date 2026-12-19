# Option C — Invite Lifecycle and Final Plan Approval

Historical design and delivery cycle; production closeout recorded 2026-12-08. Newer CW finalization rules supersede older approval semantics.

Current contracts: [Product](../../product/PRODUCT.md), [Final Plan](../../architecture/final-plan-finalization.md), [CW V2](../collaborative-workspace-v2/README.md). [AWS cleanup runbook](../../../AWS/runbooks/option-c-invite/CLEANUP-RUNBOOK.md).

- [Design rev5.5](archive/DESIGN-INVITE-RETRIEVE-C-rev5.5.md) and [addendum](archive/IMPLEMENTATION-ADDENDUM-rev5.5.md) — addendum overrides original.
- [Design QA](archive/QA-DESIGN-INVITE-C-rev5.5-c4f2cdea.md)
- [Prepare](archive/OPTION-C-PREPARE-2026-12-08.md) and [closeout](archive/OPTION-C-CLOSEOUT-2026-12-08.md)
- [Original design index](archive/DESIGN-INDEX.md) and [delivery index](archive/DELIVERY-INDEX.md)

PR #66 integrated PRs #63–65 and security work. Historical evidence does not authorize operations or establish fresh production state.

## North Star Section 1 Continuation (2026-12-18)

Group activation and weekly collaboration measurement building on the Option C invite and approval lifecycle is recorded in the [Section 01 — Group Activation & Collaboration Delivery Archive](../architecture-north-star/01-group-activation-collaboration/README.md) ([PR #165](https://github.com/shnnzdx/Cadensy/pull/165), Harness slice `collaboration.group-activation`):

- Read-only `America/Chicago` weekly collaborative trip evaluator ([`weekly_collaboration.py`](../../../backend/app/domain/analytics/weekly_collaboration.py)) and `activation.py` `FORBIDDEN_METADATA_KEYS` privacy hardening.
- Guest-to-account identity linking remains unimplemented (`unknown_guest_to_account_unlinked`); live production pilot observation remains `NOT RUN`.
