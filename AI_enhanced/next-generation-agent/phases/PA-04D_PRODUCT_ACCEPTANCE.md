# PA-04D — Integrated Product Acceptance

## Scope and status

Controlled product acceptance passed for scenarios A–F at the evidence levels below. Architect approved [PR #135](https://github.com/shnnzdx/Cadensy/pull/135) at `d05ae7e94062a52785a3d998854191529973b987`. [Final CI](https://github.com/shnnzdx/Cadensy/actions/runs/50110417213) passed all six jobs. Owner merge is pending. No production activation, live evaluation or deployment is authorized.

Main baseline `c46b9f31411aa509da4f984dd8ed6b1642399562` contains [PR #134](https://github.com/shnnzdx/Cadensy/pull/134). [Main CI](https://github.com/shnnzdx/Cadensy/actions/runs/50086162489) passed six jobs. The acceptance code SHA is `5e294f3b4c6c5e17e13336e5459d2bcf62af6704`. Later documentation commits do not change the tested product code.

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
| Export omitted applicable price evidence. | Product disclosure defect. The HTML renderer showed titles and times without persisted cost bounds. | Render current verified ranges and exact prices, explicitly label estimates and unknown costs, and suppress stale or mismatched evidence. [Cost tests](../../../backend/tests/test_pa04d_export_cost.py) and browser export assertions cover the change. |
| A new dated Trip showed an empty calendar without a Generate entry. Joining also advanced the workspace revision before initial publication. | Product contract defect. Date placeholders and revisions were treated as publication evidence. | The workspace projects initial eligibility using the same persisted-history check as admission. The UI uses that projection. [Focused tests](../../../backend/tests/test_pa04d_initial_planning.py) and [view contract](../../../trip/tests/pa04d-initial-workspace.test.mjs) cover empty and previously used workspaces. |
| A collaboratively edited overlap prevented approval. | Product contract defect. Publication validation coupled approval to a temporary schedule conflict. | Permit approval for overlap with only associated evidence gaps. Other publication validation failures retain the existing approval gate. Fresh export validation still blocks the overlap. Scenario F exercises repair and reapproval. |

No Planner intelligence, independent Validator, dataset, Oracle or grader changed. The product approval gate and initial eligibility projection changed. Historical evaluation and performance reports remain intact. The export now includes current public cost evidence without private budget thresholds. The approval exception is deliberately limited to overlap and the listed associated evidence gaps.

## Boundaries and PA-05 handoff

This proves the tested controlled journeys, including negative cases, within the synthetic fixtures. It does not establish live model quality, provider reliability, production latency, cost or capacity. The historical frozen baseline remains 10/16, seven full planning successes, zero false completions and infeasibilities, and one historical validator disagreement. PA-04D did not rerun that evaluation because the Planner evaluation path was unchanged.

PA-05 requires separate authorization for real model and provider evaluation. Retain S02, S03, K01, K03, H01 and R02 as quality inputs, including S03's incomplete evidence protection. Measure research quality, constraint satisfaction, group outcomes, repair, latency, tokens and cost per successful plan. Legacy retirement remains gated on PA-05, separately authorized controlled activation and observed reliability. No legacy deletion or activation occurred.

## Verification

- Full PostgreSQL-backed backend regression at `cbdf57b7b3ce97950d0b130b505de79945f88e65`: 1,452 passed, 10 warnings, zero skips or failures, 361.97 seconds. The only subsequent code change before the browser run removed preference inputs from test logging.
- Frontend and Trip regression at `5e294f3b4c6c5e17e13336e5459d2bcf62af6704`: 359 passed, one opt-in browser test skipped, zero failures. The frontend build and Trip preview build passed. The opt-in generation browser check passed separately.
- The full Harness browser run at `5e294f3b4c6c5e17e13336e5459d2bcf62af6704` passed A–F. The generated embedded preview was rebuilt for the run and restored afterward. The disposable database was migrated from empty to head.
- The existing Canvas, durable Chat and product-wide Chromium Harness flows passed separately. The generation browser contract also passed separately with its opt-in flag. Canvas synchronization used the existing polling fallback where SSE attribution was unavailable. The mapped targeted check passed. The PostgreSQL suite includes migration, product, authorization, privacy, lifecycle and finalization tests.
- [Final PR CI](https://github.com/shnnzdx/Cadensy/actions/runs/50110417213) passed all six jobs at the approved HEAD. The documentation update after approval triggers a fresh CI run.
- Earlier browser attempts exposed stale participant views and timing-sensitive keyboard interaction. The harness now reloads before approval, retries a failed time edit once, and checks the persisted result. An existing source characterization was updated for the eligibility condition. An earlier parallel backend run had two timing failures. The serial full runs passed.

## Merge record

[PR #135](https://github.com/shnnzdx/Cadensy/pull/135) merged at `6977435f769df1781776a34e0996b492ed672060`. [Main CI](https://github.com/shnnzdx/Cadensy/actions/runs/50122387504) passed six jobs. PA-04 is COMPLETE — Controlled Product Engineering & Acceptance. Production readiness and live agent quality remain unverified.

## Remaining limitations

Scenario D uses L1–L3 evidence, with some negative cases covered by runtime or contract tests. The model and providers are controlled. Collaboration uses SSE and polling fallback. Price export covers the supported current evidence, and approval exceptions cover only the implemented conflict combinations. Privacy canaries establish the tested scope only. The historical frozen baseline is 10/16 with one Validator false positive. Live quality, execution speed, cost and production capacity remain unverified. Legacy remains the default and the production Next runtime is not activated.
