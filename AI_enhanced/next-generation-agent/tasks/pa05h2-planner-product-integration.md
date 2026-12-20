# PA-05H.2-BE — Planner product integration

## Composition

The existing `CADENSY_PLANNER_RUNTIME` selects `legacy` by default. Explicit
`next` selects the supported Planner composition. Invalid values and missing
DeepSeek configuration fail closed. No fallback follows a Next failure.
No deployment or live verification is included.

| Capability | Previous product Next | G.3.6 and this Next composition |
| --- | --- | --- |
| Discovery and shortlist | Local place reader and tool-driven search | Candidate discovery and ranked shortlist before model invocation |
| Semantic selection | General Planner tools | Compact semantic skeleton with run-local references |
| Reliability, exact lookup | Disabled | Enabled |
| Controlled progression, duration | Disabled | Deterministic draft progression and supported duration resolution |
| Semantic repair, evidence planning | Disabled | Enabled through the existing progression service |
| Routing | Optional Geoapify routing adapter | Same adapter, verified route admission remains mandatory |
| Model and tool limits | 12 main calls, 24 tools, 120 seconds | Product limits unchanged; G.3.6 used 3 main calls, 12 tools, 120 seconds |
| Model configuration | Catalog model and endpoint, 0.2 temperature, 2048 output tokens | Product catalog retained; G.3.6 used deepseek-flash, disabled thinking and 45-second requests |
| Summarization | Enabled by default | Disabled as in G.3.6 |
| External research | Product search and fetch adapters configured | Retained for supported evidence planning; G.3.6 disabled web search and extraction |
| Privacy and handoff | Existing protected projection and independent candidate admission | Same boundaries, including provisional handoff |

G.3.6 also used experiment-only wire, spending and HTTP gates. These are not
product infrastructure. The product retains its existing bounded budgets and
does not inherit experiment authorization. Live quality under the product
configuration remains unverified. The offline test exercises discovery,
compact selection and automatic draft installation through the worker.

## Frontend integration contract

Use the existing generation endpoint and poll the existing generation run.
A succeeded run can contain an incomplete Planner outcome. Refresh the
authorized Workspace after success and after card mutations.

`GET /api/plans/{plan_id}/workspace` adds nullable `planning` and
`projection[].evidence`. Planning metadata describes the original admission.
It does not establish current evidence or approval. Legacy plans have
`planning: null`.

```json
{
  "planning": {"planner_outcome": "incomplete", "admission": "provisional",
               "review_categories": ["required_budget_unverified"]},
  "projection": [{"activity_card_id": "activity-1",
    "evidence": {"duration": {"minutes": 90, "source": "model_estimate"},
      "price": {"state": "unverified", "currency": "USD"},
      "opening_hours": {"state": "unverified"}, "incoming_route": {"state": "none"}}}]
}
```

Duration sources are `user_provided`, `place_fact`, `model_estimate`,
`category_estimate`, and `unknown`. Minutes can be null. Price states are
`verified_exact`, `verified_range`, `estimated`, and `unverified`.
Opening-hours states are `verified_open`, `verified_closed`, and
`unverified`. Route states are `none`, `unverified`, `invalidated`, and
`verified`. A verified route also contains `mode` and
`duration_minutes`. Modes are `walk`, `bicycle`, `drive`, and
`approximated_transit`. Example verified transfer
`{"state":"verified","mode":"walk","duration_minutes":17}`.
No retained lookup history establishes a checked-not-found state. Display
unverified for missing information. Manual prices do not establish verification.
For the presentation helpers in PR #183, map `place_fact` to `factual`,
`verified_open` to `verified_available`, and verified walking routes to
`{state: "verified_walking", walkingMinutes: duration_minutes}`. Map
`invalidated` routes to `stale`. Other route modes retain their API values.

The projection rechecks bindings against the current card identities, dates,
times, duration, place and currency as applicable. A changed card may yield
`{"duration":{"minutes":90,"source":"unknown"},"price":{"state":"unverified","currency":"USD"},"opening_hours":{"state":"unverified"},"incoming_route":{"state":"invalidated"}}`.
Independent Activity and Time cards retain their existing identities and
ordering. Refresh the Workspace after changes.
The response also includes `itinerary_revision` alongside
`workspace_revision`. Planning review categories are
`required_budget_unverified`, `opening_hours_unverified`,
`price_unverified`, and `model_call_limit`.

A verified activity can have
`{"duration":{"minutes":60,"source":"place_fact"},"price":{"state":"verified_exact","amount":32,"currency":"USD"},"opening_hours":{"state":"verified_open"},"incoming_route":{"state":"none"}}`.
Verified ranges use `{"state":"verified_range","minimum":20,"maximum":35,"currency":"USD"}`.
Estimated prices use `estimated` with `amount` or `minimum` and
`maximum` only when retained evidence supplies valid values. Verified zero
uses `amount: 0`. Unverified prices contain only state and currency.
Amounts are normalized per person. Invalid units, scope, currency, bounds
or bindings yield unverified.
After a duration edit the source becomes `unknown`. If a deleted route
binding is no longer retained, the route state is `unverified`.

`GET /api/trips/{trip_id}/final-plan/validate` evaluates the locked current
snapshot before approval. For example

```json
{"plan_id":"plan-1","itinerary_revision":12,"approval_complete":false,
 "validation_status":"blocked","blocking_issues":[{"code":"opening_hours_unverified",
 "severity":"blocking","affected_card_ids":["activity-1"],
 "message":"Required opening hours cannot be verified for this activity."}],
 "warnings":[]}
```

Validation status is `passed` or `blocked` for a plan. Approval progress is
independent. Group constraints retain established group categories and
generic explanations without private values or card IDs. Repeated probing
can set `probing_mitigated`. In that response private issues use
`group_requirement` with the permitted category and safe alternative.
Directional codes and private card IDs are suppressed across all issue
collections. Ordinary responses retain the existing group issue codes.
`self_view` contains the caller's own
constraint explanations. Only current participants can read these endpoints.
Approval and export revalidate current facts. Submit `plan_id` and
`itinerary_revision` to the existing approval endpoint. Refresh after a
conflict. Export requires completed approval and passing validation.

Trip creation, `GET /api/trips/{trip_id}`, and `GET /api/trips` return
stored `expected_group_size` and `currency`. A missing or zero group size
is null. Example `{"expected_group_size":4,"currency":"EUR","member_count":2}`.
Member count remains the actual count. No evidence refresh or trip editing
is introduced.

Malformed evidence is unverified. Incompatible publication metadata blocks
validation and approval. Missing required hours, budget or route evidence
continues to block approval and export. A missing route binding can be
reported as unverified when the original binding was removed.

## Two-participant control

The PostgreSQL integration test creates a trip, joins an invited account,
submits both preferences, runs the existing generation worker with a
scripted model and local places, and checks one materialized Workspace.
Both participants read and validate the same revision, approve it, and
export. A subsequent private budget constraint blocks export and is visible
in the owner's self view alone. No external research is performed.

## Verification scope

Offline synthetic tests cover the enhanced product worker path, approval and
export, privacy, setup reload, evidence bindings, and existing admission and
generation regressions. Synthetic two-visit Chicago, Lisbon and Paris
scenarios exercise estimated durations and a verified walking transfer.
Chicago exercises unknown prices and a blocked budget. Lisbon passes
validation. Paris exercises unknown hours and blocked validation. These
fixtures do not reproduce the original live anchors or exact schedules.
The three-city G.3.6 live results remain historical.
No new live calls or paid experiments were authorized or performed.

The verified control also approves and exports through the API, then edits
an activity through Card Operations. The edit invalidates duration evidence
and the previous approval, and export is blocked until current approval.
The targeted PostgreSQL regression suite and the direct-editing,
finalization and Planner-publication Harness checks passed.
