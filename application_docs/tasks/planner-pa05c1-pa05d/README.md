# PA-05C.1 and PA-05D

## Provider refinement

The [offline experiment](../../../backend/evals/reports/pa05c1_provider_refinement_v1/analysis.md) evaluates configurable exact candidate limits, explicit geographic boundaries and independently supported aliases. Production remains unchanged. No paid calls were made for PA-05C.1. A larger limit has not been verified against live Geoapify.

## Chicago model evaluation

The [preflight](../../../backend/evals/reports/pa05d_chicago_l01_preflight_v1/analysis.md) and [single authorized run](../../../backend/evals/reports/pa05d_chicago_l01_live_v1/analysis.md) use the frozen PA-05C runtime. L01 ended incomplete at the main model call limit without a draft. No retry or additional case was run. The provider-reported model label differed from the configured model name. Actual billing remains unknown.

Both workstreams await Architect review. Production activation, merge and deployment remain outside this work.

## Verification

The network-blocked offline selection passed 389 tests on the final full run. The first run had one solver status failure under its two-second deadline. The isolated test and the full rerun passed. Pip check, Harness validation and the declared Planner workspace check passed. No production activation or additional paid calls were made.
