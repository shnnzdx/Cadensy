# PA-05D.1 Planning reliability

## Status

Offline implementation and one Owner-authorized live L01 retest are ready for Architect review. The live run ended incomplete. Production defaults remain unchanged.

## Evidence

The [offline investigation](../../../backend/evals/reports/pa05d1_offline_v1/analysis.md) distinguishes confirmed mechanisms from historical uncertainties. The [comparison](../../../backend/evals/reports/pa05d1_offline_v1/comparison.json) uses synthetic destinations and scripted decisions. The [verification record](../../../backend/evals/reports/pa05d1_offline_v1/verification.json) reports 417 passing offline regression tests, including 27 focused tests.

| Variant | Required identities | Place units | HTTP | First draft | Prevented duplicates | Validation tool calls | Completion |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A, prior behavior | 0/2 | 6 | 12 | None | 0 | 0 | Incomplete |
| B, pre-resolution | 2/2 | 6 | 10 | 12 | 3 | 0 | Incomplete |
| C, pre-resolution and convergence | 2/2 | 6 | 10 | 10 | 3 | 1 | Incomplete |

The scripted model responds to the guidance in C. These results do not establish real-model improvement. Missing hours and prices remain missing in all variants.

## Runtime selection

Both Planner entry points accept planning_reliability_enabled=True together with exact_lookup_enabled=True. Both flags default to False. The existing router, identity resolver and workspace commit boundary own identity verification. Required public activities are processed in caller order. Exhausted allocations defer remaining names unless an eligible workspace match already exists.

The previous PA-05D runner retains its frozen hash and will refuse the changed runtime. A future evaluation requires a newly reviewed configuration and output directory.

## Remaining risk

Model compliance and live provider behavior remain unverified. The final three decisions protect drafting and validation from new research, which can leave facts unresolved. Existing validation and completion requirements still apply.

After Architect acceptance, consider one separately authorized L01 run with unchanged model, budgets and deadline. Verify quotas and cost exposure before any live execution.

## Authorized live retest

The [live evidence](../../../backend/evals/reports/pa05d1_chicago_l01_live_v1/analysis.md)
records one Chicago L01 run. Both required identities resolved, but the
model exhausted its 12 main calls without a draft. Final validation reported
`MISSING_DRAFT`. No retry, failover or production activation occurred.
The [preflight](../../../backend/evals/reports/pa05d1_chicago_l01_preflight_v1/analysis.md)
records the authorized limits and the uncertainty around actual billing.
