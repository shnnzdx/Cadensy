# Option C — Invite Lifecycle and Final Plan Approval

Status: accepted design baseline and merged repository implementation  
Last reviewed: 2026-12-08

Read the [rev5.5 design](DESIGN-INVITE-RETRIEVE-C-rev5.5.md) together with the [implementation addendum](IMPLEMENTATION-ADDENDUM-rev5.5.md); the addendum overrides the design where they differ. Both are retained byte-for-byte as design evidence. Original code pins and historical paths remain unchanged.

- [Independent design QA](../../delivery-records/option-c-invite/QA-DESIGN-INVITE-C-rev5.5-c4f2cdea.md)
- [Delivery record](../../delivery-records/option-c-invite/README.md)
- [Option C Phase C Prepare record (2026-12-08)](OPTION-C-PREPARE-2026-12-08.md)
- [Option C close-out record (2026-12-08)](../../delivery-records/option-c-invite/OPTION-C-CLOSEOUT-2026-12-08.md)
- [Current product contract](../../product/PRODUCT.md)
- [Operational cleanup runbook](../../../AWS/runbooks/option-c-invite/CLEANUP-RUNBOOK.md)

PR #66 integrated PRs #63–#65 and Gate M security work. Design and merge are not migration or deployment permission. Historical operational instructions in the design/addendum are not execution authority; in particular, do not scale the backend to zero for Gate M.
