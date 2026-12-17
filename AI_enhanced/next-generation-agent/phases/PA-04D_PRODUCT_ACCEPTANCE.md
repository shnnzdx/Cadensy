# PA-04D — Integrated Product Acceptance

## Scope and status

Controlled product acceptance passed for scenarios A–F at the evidence levels below. The local branch awaits Architect Review. No production activation, live evaluation, deployment or merge is authorized.

Main baseline `c46b9f31411aa509da4f984dd8ed6b1642399562` contains [PR #134](https://github.com/shnnzdx/Cadensy/pull/134). [Main CI](https://github.com/shnnzdx/Cadensy/actions/runs/50086162489) passed six jobs. The acceptance code SHA is `bcf39a81525b300e0266d4ca72355fbb3d60f62a`. Later documentation commits do not change the tested product code.

## Contract

PA04D-D01–D07 remain approved. The [frozen acceptance contract](../../../application_docs/tasks/pa04d-product-acceptance.md) defines actors, initial conditions, independent assertions and failure criteria. Initial Planning First, application-owned publication, current authorization, independent validation and human approval remain in force.

The existing disposable PostgreSQL driver runs real Chromium, product pages, FastAPI, PostgreSQL, the generation dispatcher, Next Planner, validation, publication, workspace and export. The model and research, place and route providers are controlled at their dependency boundaries. Test-only composition requires test mode and a loopback disposable database. No live provider or paid calls are made. Chat's fake runtime remains separate.

## Acceptance evidence

| Scenario | Result | Evidence |
| --- | --- | --- |
| A Solo | PASS, L3 | Chicago, real creation and preferences, 202, two activities and time cards, reliable researched range, queried route, verified hours, manual edits, approval and HTML export. |
| B Group | PASS, L3 | New York City, three independent sessions, invite and join, distinct preferences, private budgets, shared generated workspace, current approvals and export. |
| C Incomplete preferences | PASS, L3 | Tokyo, organizer generates with an unsubmitted member. Organizer disclosure survives reload and disappears after submission without rewriting the workspace. |
| D Honest failure | PASS, L3 + L2 + L1 | Browser verifies unverified and exceeded required budgets block publication, explicit retry and optional unknown costs. Real Runner integration covers a required goal; runtime contracts cover unproven infeasibility, and PostgreSQL lifecycle tests cover stale inputs. |
| E Lifecycle | PASS, L3 | Real execution barrier, semantic progress, reload and page reopening, SSE reconnect and polling, duplicate admission, cancel without publication, retry, Trip switching and revoked membership. |
| F Conflict | PASS, L3 | Continues B's actual generated workspace. Independent edits propagate, stale writes fail, overlap remains editable, export blocks, repairs require current approvals and export succeeds. |

[Machine results](../../../application_docs/tasks/pa04d-product-acceptance-evidence/acceptance.json) bind the code SHA and record browser steps, revisions and database counts. [Redacted tool trace](../../../application_docs/tasks/pa04d-product-acceptance-evidence/runtime-trace.jsonl) contains fixed tool names and status codes only. Chromium captures show the [generated workspace](../../../application_docs/tasks/pa04d-product-acceptance-evidence/solo-workspace.png) and [active generation](../../../application_docs/tasks/pa04d-product-acceptance-evidence/active-generation.png). No tokens or private test values are retained in these artifacts.

User actions run in the browser. Supplemental API reads assert authorization, stale writes and current projections. Read-only database checks verify published cards, route and cost evidence, opening hours and membership counts. The research fact is minted through the actual tool contract and persisted during publication. No post-publication price injection is used. Both budget canaries are checked against model input and shared product responses.

## Defects and targeted repairs

| Observed failure | Classification and cause | Repair and evidence |
| --- | --- | --- |
| A new dated Trip showed an empty calendar without a Generate entry. Joining also advanced the workspace revision before initial publication. | Product contract defect. Date placeholders and revisions were treated as publication evidence. | The workspace projects initial eligibility using the same persisted-history check as admission. The UI uses that projection. [Focused tests](../../../backend/tests/test_pa04d_initial_planning.py) and [view contract](../../../trip/tests/pa04d-initial-workspace.test.mjs) cover empty and previously used workspaces. |
| A collaboratively edited overlap prevented approval. | Product contract defect. Publication validation coupled approval to a temporary schedule conflict. | Permit approval for overlap with only associated evidence gaps. Other publication validation failures retain the existing approval gate. Fresh export validation still blocks the overlap. Scenario F exercises repair and reapproval. |

No Planner intelligence, independent Validator, dataset, Oracle or grader changed. The product approval gate and initial eligibility projection changed. Historical evaluation and performance reports remain intact. The approval exception is deliberately limited to overlap and the listed associated evidence gaps.

## Boundaries and PA-05 handoff

This proves the tested controlled journeys, including negative cases, within the synthetic fixtures. It does not establish live model quality, provider reliability, production latency, cost or capacity. The historical frozen baseline remains 10/16, seven full planning successes, zero false completions and infeasibilities, and one historical validator disagreement. PA-04D did not rerun that evaluation because the Planner evaluation path was unchanged.

PA-05 requires separate authorization for real model and provider evaluation. Retain S02, S03, K01, K03, H01 and R02 as quality inputs, including S03's incomplete evidence protection. Measure research quality, constraint satisfaction, group outcomes, repair, latency, tokens and cost per successful plan. Legacy retirement remains gated on PA-05, separately authorized controlled activation and observed reliability. No legacy deletion or activation occurred.
