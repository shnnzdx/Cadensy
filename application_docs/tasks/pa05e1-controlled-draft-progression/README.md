# PA-05E.1 Controlled draft progression

**Status** · Offline implementation and simulation. Production defaults remain disabled.
The [architecture contract](https://github.com/shnnzdx/Cadensy/blob/178a76fcdf70efc03a17d35a29a6af00e6edc2cb/AI_enhanced/next-generation-agent/PLANNER_AGENT_DESIGN.md#pa-05e-hybrid-planning-contract)
and [task](https://github.com/shnnzdx/Cadensy/blob/178a76fcdf70efc03a17d35a29a6af00e6edc2cb/AI_enhanced/next-generation-agent/tasks/pa05e1-controlled-draft-progression.md)
are pinned to the Architect's document revision. The implementation continues the PA-05D.1 snapshot on [Draft #139](https://github.com/shnnzdx/Cadensy/pull/139).

## Runtime audit

The following are code observations at the PA-05D.1 baseline, with the live result
recorded separately in the pinned architecture evidence.

| Question | Source and finding |
| --- | --- |
| Who creates a draft? | [Runtime](../../../backend/app/agents/planner_agent/runtime.py) invokes the model. [Tools](../../../backend/app/agents/planner_agent/tools.py) expose draft update and optimization. The reliability policy supplies guidance and reserves calls. |
| What if the model stalls? | The final independent validator reports a missing draft. The baseline has no program-triggered construction during the active run. |
| Missing duration | [Optimization](../../../backend/app/agents/planner_agent/optimization.py) skips the place and records a duration gap. The validator's legacy overlap warning can use an assumed duration for diagnosis only. |
| Selection | The optimizer scores eligible candidates, applies time, opening, route and constraint checks, and uses explicit decisions and day intent in scoring. Missing duration prevents an option. |
| Skeleton | Dates, themes, candidate IDs, unresolved slots, objectives and protected commitments are available. The baseline has no per-activity duration estimate or preferred window. |
| Safe provisional placement | Eligible identity, supported day and duration, bounded proposed start and no known hard conflict support a review candidate. Missing price, hours or routes remain unknown. |
| Blocking gaps | Missing duration or day support, invalid identity, hard conflicts, stale authorization and a closed lifecycle block placement or installation. Independent validation can reject a provisional candidate. |
| Trigger | Resolve required entities first, then check before model execution and around tool boundaries. Both runtime paths share the controller. |

The PA-05D.1 live trace showed 2/2 identities and no draft after 12 main calls.
It does not establish a unique cause. The offline hypothesis is that a controller
can remove dependence on voluntary draft calls when inputs support placement.

## Implementation

- The opt-in `controlled_draft_enabled` requires planning reliability and exact lookup.
  Both entry points default to false. The existing skeleton tool exposes dated
  activity intents only in the experiment. It accepts bounded estimates with
  uncertainty and rejects conflicts with known durations.
- The optimizer uses priority and preferred windows and retains estimates as
  estimates. Provider durations and protected commitments retain their authority.
  Proposed starts are explicitly labeled. The independent validator checks
  estimate provenance against current intent.
- The controller limits attempts to changed inputs, checks current authorization
  and revision before installation, respects lifecycle and budget fences, and
  preserves an equal or better existing candidate. No provider calls are added.
- A review-only, allowlisted semantic projection exposes unresolved duration and
  slot gaps. Private free text is suppressed. Completion still requires the
  existing independent checks and normal termination. The completed-only sink and
  authoritative Plan boundary remain unchanged.

## Offline comparison

The [results](../../../backend/evals/reports/pa05e1_controlled_draft_offline_v1/results.json)
are synthetic simulations. All arms use the same fixtures, limits, exact lookup,
reliability policy and two scripted main decisions. No script calls a draft tool.
A uses the baseline, B enables the controller, and C also supplies semantic intents.
The simulated provider responses are HTTP mocks. The supported scenario supplies
durations, hours and directional routes and requires activities. The other two
also require price and hours research, which remains unresolved.

| Scenario | A | B | C |
| --- | --- | --- | --- |
| Supported | No draft, incomplete | Program draft at turn 0, valid, completed | Program draft at turn 0, valid, completed |
| Duration gap | No draft, incomplete | Duration gap, incomplete | Program draft at turn 1, invalid, incomplete |
| Outdoor pace | No draft, incomplete | Duration gap, incomplete | Program draft at turn 1, invalid, incomplete |

All scenarios resolve 2/2 identities. Each arm uses two main calls and two tool
calls, with six mocked HTTP responses and four logical place queries. No real
HTTP, LLM calls or paid usage occurred. Per-arm timing, reasons, duration sources,
schedule and quality observations are in the JSON.

The scripted preferences change the order and start times. Both C gap scenarios
match two interest categories and two preferred windows. Each has 240 minutes
between stops and no verified route leg. This is weak evidence for a relaxed
day and leaves travel and trade-offs open. There is no independent human quality
rating. Supported B and C both meet the requested windows, with C closer to the
window start in this fixture. These results do not predict live model behavior.

## Reproduction and checks

From `backend/` using the local virtual environment:

```powershell
 .\.venv\Scripts\python.exe -m evals.planner.pa05e1_offline
 .\.venv\Scripts\python.exe -m pytest --noconftest tests/test_pa05e1_controlled_draft.py -q
 .\.venv\Scripts\python.exe -m pip check
```

The offline Planner regression ran 472 tests without database fixtures. The
PostgreSQL integration tests were excluded. The focused tests include an actual
LangGraph run with a scripted chat model, sync/async parity, invalid estimates,
hard windows, stale authorization, invalidation, cancellation, budgets, blocked
searches and privacy. Harness map validation and
`verify planner.product-acceptance --run` passed. Browser acceptance was not run.

## Limits and next decision

Model judgments still determine purpose, priority, preferred windows and estimate
quality. The controller uses the existing bounded heuristic and cannot establish
unknown hours, prices or routes. Multi-day fallback requires assigned dates.
The experiments establish reachability with controlled inputs. Recommend
Architect review of this offline slice before any separately authorized live test.
