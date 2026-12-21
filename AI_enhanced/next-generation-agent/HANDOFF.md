# Planner Architect handoff

[Planner home](README.md) · [Decisions](decisions/README.md) · [Evidence](EVALUATION_EVIDENCE.md) · [Task records](tasks/README.md)

## Where to resume

**Merged baseline** · [main at 3755950](https://github.com/shnnzdx/Cadensy/commit/37559501ef19450e2158c036d47689f71768c8ec) includes [#187](https://github.com/shnnzdx/Cadensy/pull/187), [#189](https://github.com/shnnzdx/Cadensy/pull/189), [#190](https://github.com/shnnzdx/Cadensy/pull/190) and [#188](https://github.com/shnnzdx/Cadensy/pull/188). The [last backend checks](https://github.com/shnnzdx/Cadensy/actions/runs/50711982372) ran on PR head `efa0a83`. Legacy remains the default. Next is opt-in. Product acceptance remains open.

**Proposed next PR** · [PA-05H.3.3 — Restore walking evidence after a saved edit](tasks/pa05h3-3-route-recovery.md). Start with a controlled edit to a valid three-stop day. Prove that only affected legs recover, an intervening edit wins, and the independent validator reads the result. Work offline.

## Why progress looked repetitive

| Question | What we learned | When to reopen it |
| --- | --- | --- |
| Can the model express a usable proposal? | G.3.4 accepted three compact skeletons. All 20 activities lacked durations. G.3.6 installed three provisional drafts after duration handling changed. | Capture a new failing payload or readiness transition before changing schemas, prompts or quotas. |
| Can travelers reach a Workspace? | [Stage B](tasks/pa05h2-live-stage-b-product-validation.md) reached one of three. Chicago and Lisbon lack definitive historical cause records. | Use terminal evidence from the current worker. Keep admission, validation and observed journey results separate. |
| Do the fixes cover known mechanisms? | [H.3.1](tasks/pa05h3-1-failure-attribution-and-offline-reproduction.md) isolated failure modes. [H.3.2](tasks/pa05h3-2-planner-input-and-reliability.md) matched 12 expected offline outcomes, including two safe blocks. | A failing control or a new observed mismatch justifies a targeted correction. Live behavior after #188 remains unmeasured. |
| Can travelers finish after editing? | Paris lost all three verified legs after edits. Required hours also remained unresolved. Final approval was unavailable and export untested. | Demonstrate recovery on an otherwise approvable control and retain an independent blocker on a second control. |

## Contracts to preserve

- Keep one Planner, one authoritative worker and one CW V2 Workspace. An independently admitted provisional itinerary remains editable with its original outcome. Preserve protected commitments and human changes. Never regenerate over an existing plan.
- Apply [D-H31–33](decisions/05f-preference-intelligence-and-reliability.md) on the Next path. Sum planned transfer walking by day for the explicit scope. Keep ambiguous and whole-day limits distinct. Preserve missing evidence. Separate must-visits, optional named places, soft interests and bookings.
- Saving a preference grants no external disclosure. Check the initial trusted snapshot and current permissions before outbound work and fence writes. The [snapshot regression](../../backend/tests/test_pa05h32_initial_snapshot.py) covers changes before initialization. A dispatched request cannot be recalled and the check and send are separate operations.
- Approval and export recheck the current revision and required evidence. Keep PE-10 redaction and probing mitigations. No silent approval, inferred prices, invented opening hours or speculative risk exceptions.

## Sequence and stopping rule

1. Close the saved-edit loop under D-H34. Backend owns binding and persistence. Frontend verifies the existing invalidation and reload path with two members. Check combined Preferences → generation → edit behavior on disposable PostgreSQL with mocked external services.
2. Measure schedule quality separately. Freeze selections and time windows, distinguish travel, timed breaks and unexplained gaps, and show a feasible better alternative before tuning. Treat the Paris live journey and PAR-12 as separate cases.
3. Review remaining evidence and approval blockers under D-H35. Keep existing gates until each proposed exception has explicit tests. Evaluate D-H36 quality and latency against a recorded baseline before changing any default.
4. For a future live comparison, obtain fresh Owner authorization for a new manifest. Keep comparable city inputs and report admission, usefulness, edit recovery, approval, export, time and actual requests separately. Prior authorizations are spent.

For this single-developer, pre-launch product, close a task once its stated control passes and protected controls remain intact. If a hypothesis fails, retain the counterexample and stop that change. Record new evidence in the relevant task and replace this checkpoint when the next decision changes.

[Earlier handoffs preserved at the merge snapshot](https://github.com/shnnzdx/Cadensy/blob/37559501ef19450e2158c036d47689f71768c8ec/AI_enhanced/next-generation-agent/HANDOFF.md)
