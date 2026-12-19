# PA-05E.4.2 Duration Decision Ablation

[Draft PR #139](https://github.com/shnnzdx/Cadensy/pull/139) prepares an offline comparison. No real model or travel-provider calls were authorized or made. The [candidate manifest](../../../backend/evals/reports/pa05e42_duration_ablation_offline_v1/candidate_manifest.json) remains **PREFLIGHT_ONLY / NOT_AUTHORIZED**.

## Product direction

Draft First, Refine Later treats an initial itinerary as an editable starting point. The expectation that travelers will substantially revise it is a product hypothesis awaiting user evidence. A recommended visit duration is a planning estimate, distinct from an evidence-backed official duration and the scheduler's allocated duration. Unknown hours, prices and routes remain unknown. Existing validation, protected commitments, authorization and authoritative writes retain their current rules.

## Historical evidence

The [review projection](../../../backend/evals/reports/pa05e42_duration_ablation_offline_v1/historical_review.json) contains the six explicit decisions and their public purpose, reason, uncertainty and unresolved needs. The original V2 records and markers remain local. The projection verifies their previously published hashes before reading them. No model was rerun.

| Attempt | Place | Date | Purpose | Missing information | Interpretation |
| --- | --- | --- | --- | --- | --- |
| 1 | Art Institute of Chicago | Dec 22 | Architecture and art collections | Visit duration for Art Institute of Chicago | General missing visit duration |
| 1 | Chicago Architecture Center | Dec 23 | Architecture exhibits and programs | Visit duration for Chicago Architecture Center | General missing visit duration |
| 2 | Art Institute of Chicago | Dec 22 | Art museum collection | Visit duration not provided; need estimated time based on interests and museum size | Duration, interests and size |
| 2 | Chicago Architecture Center | Dec 23 | Chicago architecture | Visit duration not provided; need estimated time for exhibits or tours | Exhibit or tour time |
| 3 | Art Institute of Chicago | Dec 22 | Architecture-related works | Expected visit duration or a reliable duration estimate for the Art Institute of Chicago | Expected duration or reliable estimate |
| 3 | Chicago Architecture Center | Dec 23 | Architecture exhibits | Expected visit duration or a reliable duration estimate for the Chicago Architecture Center | Expected duration or reliable estimate |

All six chose `insufficient_basis` with null minutes. The common pattern is a request for duration information. Attempt 2 adds context about interests, size, exhibits or tours. None explicitly demands an official duration, traveler pace, opening hours or schedule context as the missing duration basis. Hours, prices and routes are separately listed as unresolved. The interpretation column is engineering classification of the explicit output, with no inference about hidden reasoning.

## Hypotheses and controlled comparison

| Hypothesis | Test or limitation |
| --- | --- |
| H1 Prompt formulation | B clarifies responsibility for recommendations. |
| H2 Input representation | C removes duration from unknown facts. |
| H3 Missing context | Untested. No pace, activity type or experience context is added. |
| H4 Model conservatism | May persist despite explicit guidance. |
| H5 Output contract | Abstention is a valid schema choice. The schema stays fixed. |

None is established by the historical observations. Provider behavior may change between the historical baseline and future calls.

| Variable | A historical | B | C |
| --- | --- | --- | --- |
| Prompt | Original | Duration guidance only | Original |
| Input | Original | Original | Remove duration from unknown facts |
| Schema and evaluator | Same | Same | Same |
| Model and parameters | Same | Same | Same |

The [full B prompt](../../../backend/evals/reports/pa05e42_duration_ablation_offline_v1/group_b_prompt.txt), [C input](../../../backend/evals/reports/pa05e42_duration_ablation_offline_v1/group_c_input.json) and [fingerprint differences](../../../backend/evals/reports/pa05e42_duration_ablation_offline_v1/differences.json) are frozen. B preserves abstention and verified evidence requirements. C adds no evidence. Group D, combining both changes, is future work and has no allocation.

## Draft-First review

The unchanged evaluator reports structural and semantic validity, dispositions, duration decisions and scheduling readiness. The additional evaluation-only layer records day coverage, purposes and unresolved needs. When ready, it reuses the existing optimizer and reports a provisional schedule with duration provenance. A useful-draft proxy requires a schedule and no known hard violations. It remains subject to human review.

Independent validation reports remaining codes and unknown external facts. Full completion is not evaluated by this probe and the production completion gate is unchanged. A provisional schedule can have planning value while budget, hours or route evidence remains unresolved.

Review each proposed duration for reasonableness, interest alignment, pace, clarity, editable value and unsupported claims. Structured identity, duration evidence and known constraint conflicts are checked deterministically. Free-text hours, prices, routes and experience quality require human review. No LLM judge is used.

## Future experiment

The frozen order is **B1, C1, C2, B2, B3, C3**. Each request has fresh context. The shared ceiling is six, with three per group. Reservations precede invocation. Failures and timeouts consume slots. Existing directories cannot be reopened. Privacy, configuration, model identity, endpoint, tool or budget failures stop subsequent requests.

The model is `deepseek-flash` at the official endpoint, thinking disabled, temperature 0.2, 2048 output tokens and 45 seconds per request. SDK retries, fallback, tools, travel HTTP and full L01 are disabled. The maximum output allocation is 12288 tokens across six requests. No dollar budget is authorized here. Group A is the three historical V2 proposals and is never rerun.

Evaluate each group independently. Require 3/3 valid structures and explicit place and duration decisions, at least 2/3 reasonable scheduling-ready proposals and useful provisional drafts, no fabricated verified facts or unauthorized hard changes, and zero travel calls or retries. Three proposals are three samples, with six activity decisions. No statistical reliability claim is supported.

If only B succeeds, prompt formulation leads; if only C succeeds, input representation leads. If both succeed, prefer the simpler safe intervention. If neither succeeds, review explicit abstentions before considering a separately authorized change. Separate transport or schema failures from semantic failures. Numerical estimates still need manual quality review.

## Offline verification

From `backend`, disable dotenv and use the project virtual environment.

```powershell
$env:PYTHON_DOTENV_DISABLED='1'
$env:MOCK_AI='1'
$env:DISABLE_SCHEDULER='1'
.\.venv\Scripts\python.exe -m evals.planner.pa05e42_duration_ablation --preflight
.\.venv\Scripts\python.exe -m evals.planner.pa05e21a_offline_tests --noconftest tests/test_pa05e42_duration_ablation.py -q
.\.venv\Scripts\python.exe -m pip check
```

Mock Transport exercises the same request and ledger path, including exact messages and parameters. Synthetic drafts demonstrate compatibility only. Real model quality for B and C remains untested. See the [mock results](../../../backend/evals/reports/pa05e42_duration_ablation_offline_v1/mock_results.json).

The local Planner regression passed 656 tests with zero external connection attempts. The focused ablation suite passed 13 tests. Harness validation passed seven features, the declared Planner check passed, and dependency checks passed. GitHub CI is tracked on the PR.

## Owner-authorized live comparison

The Owner separately authorized one execution of the frozen six-request budget. The run used reviewed HEAD `240242639d26f2cbd7a2a29dfad9a9a51a7a21d8`, in order B1, C1, C2, B2, B3, C3. The [live summary](../../../backend/evals/reports/pa05e42_duration_ablation_live_v1/summary.json) and per-slot files contain the guarded review projections and provisional schedules. No historical group was rerun.

| Metric | A historical | B prompt | C input |
| --- | --- | --- | --- |
| Valid JSON, schema and semantics | 3/3 | 3/3 | 3/3 |
| Required place and date coverage | 3/3 | 3/3 | 3/3 |
| Explicit duration decisions | 6/6 | 6/6 | 6/6 |
| Estimated durations | 0/6 | 6/6 | 6/6 |
| Insufficient basis | 6/6 | 0/6 | 0/6 |
| Scheduling-ready proposals | 0/3 | 3/3 | 3/3 |
| Provisional drafts and useful-draft proxy | 0/3 | 3/3 | 3/3 |

All six wire requests returned the requested model identifier. There were zero automatic retries, travel-provider requests or full L01 runs. No structured unsupported verified durations, unauthorized places or known hard conflicts were detected. Exact billed cost and token usage were not captured by this runner; consult provider billing for the charge.

Review of the projected purposes, reasons and schedules found the same 180-minute museum and 90-minute architecture-center estimates in both groups. They are plausible editable planning estimates with medium uncertainty. The purposes align with the supplied interests, and the proposals keep opening hours, price and route unresolved. No official durations, prices or hours were asserted in the reviewed text. B uses somewhat narrower soft windows in two proposals. These judgments remain subjective and require Owner review.

All six drafts retain unverified budget and opening-hours constraints. Independent validation does not pass, and full completion remains false or unevaluated. The structured unknown-duration field in B still includes duration as an external fact, even while the proposed planning estimates are available.

Both interventions meet the structural and draft proxy screening thresholds. Prefer the simpler, safer intervention after review. C changes one input list, and its removal of duration must never imply verified evidence. Historical provider changes and the lack of a concurrent A control limit causal attribution. Three proposals per group provide directional engineering evidence only. No additional requests or Group D were executed.
