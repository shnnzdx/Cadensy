# PA-05E.3 live evidence

The one-time local record remains in `backend/evals/reports/pa05e3_chicago_l01_live_v1/`. It was not rerun or modified. The [safe projection](../../../backend/evals/reports/pa05e3_chicago_l01_evidence_v1/trajectory.json) includes file hashes, codes, counts and tool names only. Raw action, checkpoint and provider records remain local because their contents cannot be assumed safe for publication. The run state is `REVIEW_PENDING`.

## Observable trajectory

The tool column records requests in observed order, and `*` marks the observer's repeated flag. Statuses are controller observations within that turn, with no reliable one-to-one mapping for parallel requests. Remaining calls refer to the main model budget. Per-turn tool budget and evidence deltas are unavailable from this projection.

| Turn | Tool requests | Observed result | New evidence | Semantic update | Draft readiness | Main left |
| ---: | --- | --- | --- | --- | --- | ---: |
| 1 | get_trip_planning_brief | unknown | two entities already resolved before turn 1 | none observed | no draft | 11 |
| 2 | get_place_details, update_planning_skeleton, get_place_details* | found, found | no verified facts observed | skeleton created, 0 intents and 0 estimates retained | deferred | 10 |
| 3 | search_web, search_web* | blocked, ok | unknown | none observed | deferred | 9 |
| 4 | search_web* | blocked | unknown | none observed | deferred | 8 |
| 5 | search_web* | blocked | unknown | none observed | deferred | 7 |
| 6 | search_web* | blocked | unknown | none observed | deferred | 6 |
| 7 | search_web* | blocked | unknown | none observed | deferred | 5 |
| 8 | search_web* | blocked | unknown | none observed | deferred | 4 |
| 9 | search_web* | unknown | unknown | none observed | deferred | 3 |
| 10 | read_research_evidence | unknown | unknown | none observed | deferred | 2 |
| 11 | read_web_page | unknown | unknown | none observed | deferred | 1 |
| 12 | record_research_fact | rejected | no verified facts retained | none observed | no draft | 0 |

The runtime ledger records 7 program research actions and 15 model tool requests, 22 charged in total. Both required entities were resolved before the first model call. Program research includes four searches and three fetches. Transport diagnostics show five searches, three fetches (two timeouts), and two geocoding requests. The model requested eight searches, with repeated flags on seven. The runtime recorded six security blocks, two convergence-reserve blocks and eight program deduplications. These counters describe different layers and must not be added together.

## Findings

The earliest actionable gap is the accepted skeleton update on turn 2 with zero retained activity intents and estimates. The stored semantic plan has no days. Raw arguments are unavailable, so the exact submitted date assignments, candidate IDs, purpose and priority fields cannot be reconstructed. No invalid tool-call count was reported. There is no evidence that a submitted duration was rejected by the schema. Both missing placement and missing duration are plausible contributors, and the controller explicitly reports `duration_or_placement_missing`.

The controller made no construction attempt, produced no repair request and recorded no semantic estimates. The stored evidence has zero verified facts and zero routes. Program research reported timeouts and unsupported evidence, and the final fact recording was rejected. The model stopped at the main-call limit. All six completion checks were insufficient and validation reported `MISSING_DRAFT`.

The code requires supported duration and placement before construction. Semantic repair requires a draft, so this path could not provide repair feedback before one existed. Whether a specific prompt passage caused the omission, whether context truncation contributed, and exactly what feedback the model saw remain unknown. The adapter recorded no invalid tool calls, but that does not prove the output was semantically adequate. No hidden reasoning is inferred.

## Reproduction

Run `python backend/evals/planner/pa05e4_live_evidence.py --source backend/evals/reports/pa05e3_chicago_l01_live_v1 --output <new-directory>`. This reads existing local files only. The output contains source hashes for integrity checks. Never rerun the live experiment to fill missing fields.
