# Planner Agent — First-principles Development Plan

*Design the travel intelligence first. Choose tools and frameworks to serve it.*

**Date:** 2026-12-12  
**Updated:** 2026-12-16 UTC
**Status:** PA-02D, PA-03A and PA-03B merged. PA-03C is implemented locally for Architect review. No production generation connection or PA-03D implementation.

## PA-03C group planning boundary

The approved decisions remain C01 Hybrid Utility, C02 Coverage-aware Bounded Fairness, C03 Individual Preference Deviation and Whole-trip Coordination, C04 server-side computation with minimal model projection, and C05 Primary Plan plus Key Alternatives.

`capabilities.py` reads current, non-quarantined memberships and joins submitted preferences and structured constraints by membership before creating opaque internal slots. Missing submissions remain unknown. Constraint visibility and budget visibility are retained internally. Private wording is never read. A budget in an unconverted currency remains insufficient evidence for a hard ceiling.

`group_intelligence.py` matches verified tags and categories using exact matches and a small explicit family map. Exact matches contribute 100 and family matches 50. Each interest contributes its best match once. Each member's coverage is normalized by their declared interest count. The bounded objective combines minimum known coverage, mean coverage and the share of members with an available match who are served. Missing profiles are disclosed separately and remain protected by required constraints. These values describe evidence of coverage, not satisfaction.

The heuristic and CP-SAT use the same coverage semantics. Both retain the PA-03B hard constraints, protected commitments and route checks. Individual ideal-budget overspend is averaged across comparable currencies and bounded. Unknown costs and uncertain transport add a penalty. Pace compares daily activity minutes, including protected activities, with the declared intensity targets and penalizes consecutive intense days. Route time is evaluated separately. Supported flexible time, date, tag and dietary preferences remain soft. Multiple constraints from one member share a bounded weight. Walking limits and other unsupported soft facts remain diagnostic only. The daily activity requirement comes from the existing independent Validator.

`tools.py` re-reads authorization before committing optimization and validates the current inputs. The server-only group analysis is tied to the problem fingerprint and rebuilt after validation. Model-facing brief, context and validation projections omit individual profiles and private parameters. Snapshots reauthorize on restore. Outbound query guards and trace redaction provide additional protection. Organizer-only data is never elevated to public visibility.

`group_alternatives.py` considers up to 24 single replacements and returns at most two useful suggestions. Each replacement is checked in the complete trip with the independent Validator. Missing evidence remains provisional. Protected and explicitly selected activities are preserved. Suggestions do not write the primary Draft or the authoritative Plan.

PA-03D can consume the fingerprint-bound coverage, unresolved reasons, flexible alignment, budget bounds, pace, primary activities and validation findings in the server-only analysis. Recompute after input changes. No repair engine or subgroup scheduling is implemented. The current pace proxy excludes in-venue walking and inferred rest needs. Candidate coverage cannot establish destination-wide availability or actual satisfaction.

The [independent group evaluation](../../backend/evals/reports/pa03c_group_v1/summary.json) found equal mean exact-tag coverage of 0.923 across the aggregate, group heuristic and group CP-SAT modes. All 14 drafts per mode passed independent validation. The majority fixture already covered every member in the baseline. The budget fixture improved known cost from 30 to 25 and mean overspend from 5 to 3.33. These observations do not establish a general fairness gain.

The [final frozen offline evaluation](../../backend/evals/reports/pa03c_offline_v5/summary.json) passed 12 of 16 cases. It retained one false completion and two research-goal failures. The [failure analysis](../../backend/evals/reports/pa03c_offline_v5/failure_analysis.md) identifies the cases. The independent oracle and historical reports remain unchanged.
**Priority:** Planner first, Chat second.  
**Resume:** [Living research record](README.md) · [AI engineering index](../README.md) · [Previous optimization evidence](../archive/README.md).

## PA-03B optimization boundary

The approved B01 hierarchical objective, B02 heuristic-seeded CP-SAT, B03 progressive sparse routing, B04 protection-aware anchors and B05 adaptive time granularity are implemented locally. The [living record](README.md) contains the exact source, limits, test evidence and remaining risks. The framework-neutral optimizer proposes a Draft from current Skeleton, candidates, effective facts, hard/flexible constraints, preferences, fixed Plan commitments and cached directional routes. It makes no provider or Plan write. The Agent can use its blocker/route-needs output to research selectively, then must run independent validation. Solver `OPTIMAL` certifies only the bounded model; unknown evidence, budget upper bounds or routes cannot be promoted to business completion by that status. The approved PA-03A state separation and independent finalization gate remain authoritative.

PA-03C receives anonymous member preference and coverage inputs for whole-trip group utility, without an invented satisfaction score. PA-03D receives bounded optimizer diagnostics, source fingerprint and validation findings for adaptive repair, without a repair loop in PA-03B. Production application of a Draft still requires its separate authorized product boundary.

## PA-03A approved direction and implemented boundary

Owner and Architect approved D01–D10 for PA-03: adaptive hybrid planning, interleaved planning/research, progressive heuristics plus solver, whole-trip fairness, shared activities before split suggestions, primary plan plus alternatives, existing preference semantics, pace as planning intensity, honest unknown prices, and local-first adaptive repair. This slice implements the planning foundation only. The [living record](README.md) holds the mechanism and verification checkpoint.

The run has five separate meanings: **Task Plan** is the agent's work list; **Planning Skeleton** is revisable trip structure with objectives, date intentions, unfilled slots, candidate choices, anonymous pace needs and fixed commitments; **Provisional Draft** contains grounded candidate places and explicit cost uncertainty; **Validated Itinerary** has passed independent checks; **Authoritative Plan** is application-owned shared state. Skeleton updates never mutate the authoritative Plan. The model can research before or after revising the skeleton; there is no mandatory day-by-day workflow.

Research gaps follow current decisions. Discovered places alone do not require price investigation. Selected places and explicit user targets retain their relevant unknown facts; discarded places cease blocking unless the user's stated research target still applies. Repeated empty place searches yield a strategy cue while leaving the unfilled need intact. The progress anchor carries concise skeleton, candidate and gap counts; snapshots restore planning state only after trip reauthorization and fresh protected-commitment/pace reads. Model and tool budgets, deadline, context guard and run fence remain in force.

The PA-03A consistency closeout makes Skeleton decisions and Draft membership distinct selection sources. A Draft replacement releases places selected only by the prior Draft. Skeleton revisions invalidate previous validation; an active Draft containing a discarded candidate fails independent validation. Readiness and Progress evaluate effective facts on current Skeleton/Draft activity dates, with an explicit unassigned-date gap when a selected candidate has no date on a multi-day trip. These rules keep planning advice aligned with the latest independent validation without changing hard-budget or protected-commitment semantics.

Unknown ticket prices may appear in a provisional draft with per-activity kind and cost bounds; unknown is never represented as free or an exact amount. The existing cost interval and independent hard-budget tri-state remain authoritative for completion: an unproven maximum budget cannot be reported as satisfied. Unfilled skeleton slots or blockers also prevent a completion claim. Existing protected Plan items are exposed as read-only fixed anchors; until their combined time/cost can be validated, completion is conservatively blocked. This is a PA-03B integration input, not permission to modify bookings or the Plan. PA-03C receives anonymous per-member pace/interests and flexible constraints without a satisfaction score; PA-03D receives candidate, evidence, draft and validation state without a new repair engine. Shared free-text assumptions shown in Create Trip are not persisted by the current product and cannot be read by this Planner.

## 1. The decision and its rationale

The Owner is dissatisfied with the existing fixed, day-by-day Planner Workflow and has decided to build a real Planner Agent, not another standalone demonstration or a disposable feasibility experiment to decide whether to adopt an agent. The current workflow is historical implementation evidence and a useful quality reference where available; it is not the architecture to preserve or a mandatory A/B gate before development.

The latest Owner correction is essential: **start from zero in thinking, not necessarily in code.** Existing tools, prompts, schemas, candidate selection, scoring, constraints, validation, fallback, data suppliers and orchestration are not automatically correct just because they exist. Begin with what an excellent collaborative travel planner should accomplish, then decide how each capability should work. Inspect earlier implementations as evidence, not as the specification of the future agent.

This does not authorize a blind rewrite of the entire product. Preserve the applicable product contracts and safety invariants, including authorization, private requirements, current revisions, explicit user authority, data integrity and valid plan persistence. If an existing contract needs to change for a better product, identify the change and its impact explicitly rather than bypassing it.

The objective is a capable, maintainable vertical agent, with first-principles understanding for the Owner and credible evaluation. No real-user or commercial superiority claims are established.

## 2. Begin with the problem, not the implementation

A Planner Agent should transform a travel goal, authorized member needs and available evidence into a feasible, well-explained candidate itinerary. It should know what is missing, research what matters, make and revise decisions, and report uncertainty or infeasibility rather than invent facts.

Representative target tasks (not current supported behavior):

| User goal | Capability needed |
| --- | --- |
| Plan a multi-day trip with different member interests and a shared budget | Requirement discovery, whole-trip reasoning and preference trade-offs |
| Arrange activities around a fixed event, opening windows and travel time | Temporal and geographic feasibility, evidence and dependencies |
| Avoid exhausting schedules without a precisely defined limit | Clarify ambiguous preferences, propose reasonable options and disclose assumptions |
| Replace an unavailable attraction while preserving important bookings | Adaptive research, local/global repair and protected state |
| Reconcile conflicting preferences without exposing private reasons | Group coordination and scoped evidence |
| No feasible itinerary satisfies all hard constraints | Explicit blocked/clarification outcome, not an invented or silently relaxed plan |

For the first vertical slice, use a bounded existing trip and generate a complete candidate itinerary from a clear set of requirements. More complex research, multi-city travel, long-lived tasks, group negotiation and replanning can be added incrementally. The exact supported scope must be explicit; unsupported tasks must not masquerade as success.

## 3. Capability-first design inventory

For every capability below: explain the fundamental mechanism to the Owner; define the desired behavior, inputs, outputs, authority, failure modes and success criteria; research suitable approaches; then audit existing code and choose **reuse / adapt / replace / build / defer**. A module's existence is not evidence of its adequacy. Do not pre-commit to reusing the current tool list or validation functions.

| Capability | First-principles questions | Candidate approaches (not frozen) |
| --- | --- | --- |
| Goal and requirement understanding | What is the user asking for? What must be clarified? Which preferences are inferred vs confirmed? | Structured requirements, LLM interpretation, targeted questions |
| Group intelligence | Whose interests matter? Which constraints are private or non-negotiable? How are conflicts and trade-offs represented? | Member-scoped preferences, conflict detection, utility/fairness research, negotiated alternatives |
| Constraint representation | How do hard constraints, soft preferences, fixed commitments, budgets and uncertainty differ? | Typed facts and constraints, semantic interpretation, independent numerical/temporal checks |
| External knowledge and research | What facts are required to make a feasible plan? Are they current, complete and trustworthy? | Place data, route/time data, authoritative web research; provider selection by task needs |
| Tool engineering | What actions and information does the model actually need? What is the smallest reliable contract? | Domain-first tool definitions, typed results, provenance, explicit unavailable/unknown states |
| Global planning and reasoning | How can the agent coordinate days, dependencies and resource allocation instead of selecting each day in isolation? | Dynamic task decomposition, adaptive search, heuristics, optional solver tools |
| Working state and artifacts | What must survive a model call? What belongs in context, task state or canonical trip state? | Scoped task workspace, typed requirement/candidate/draft/validation artifacts, selective retrieval |
| Context and memory | Which information is relevant now? How do we avoid losing critical constraints when history grows? | Context assembly, offloading, compaction, structured memory, privacy-aware retrieval |
| Feedback and repair | How does the agent identify and resolve genuine problems? When is repair insufficient? | Independent validation, evidence feedback, bounded adaptive replanning, blocked/clarify outcomes |
| Runtime and Harness | How is progress represented, execution bounded, cancellation handled and tools restricted? | Framework-native loop/middleware, optional checkpoints, event streaming, explicit resource budgets |
| Output and product integration | How can a user review an itinerary and understand its trade-offs? How is it safely applied? | Typed candidate and explanation, existing authorized product seam where suitable, revision revalidation |
| Evaluation | How do we know the itinerary solves the real problem rather than just looking plausible? | Independent graders, synthetic fixtures, task/trajectory evaluation, bounded real-model checks |

A later implementation brief should record the rationale and selected approach for the relevant capability in a few lines; no new mandatory document or gate per tool.

### Reassessment of the old Planner

The previously inspected source includes [planner.py](https://github.com/shnnzdx/Cadensy/blob/f8c7022be7436071055cf3514bab10628eec2524/backend/app/agents/planner.py), [generator.py](https://github.com/shnnzdx/Cadensy/blob/f8c7022be7436071055cf3514bab10628eec2524/backend/app/domain/plans/generator.py), [tools.py](https://github.com/shnnzdx/Cadensy/blob/f8c7022be7436071055cf3514bab10628eec2524/backend/app/agents/tools.py), the [place service](https://github.com/shnnzdx/Cadensy/blob/f8c7022be7436071055cf3514bab10628eec2524/backend/app/domain/places/service.py) and [constraint engine](https://github.com/shnnzdx/Cadensy/blob/f8c7022be7436071055cf3514bab10628eec2524/backend/app/domain/constraints/engine.py). The Phase 00 audit was at a different SHA; the last Planner source/dependency check was at [f8c7022b](https://github.com/shnnzdx/Cadensy/commit/f8c7022be7436071055cf3514bab10628eec2524).

Reassess the existing candidate schema, ranking/filtering, day-level prompt, meal anchors, availability, budget assumptions, place coverage, validator completeness, deterministic fallback, transaction and revision integration. Do not wrap the old fixed-day loop as a tool and call that a new agent. Do not treat the existing Geoapify provider, data model or constraint coverage as a final choice. Reuse demonstrably sound functions or seams, adapt those with partial value, replace unsuitable behavior, and document any proposed business contract change. This inventory is a review agenda, not a finding that every old component is defective.

## 4. Technology direction

The Owner prefers two different agent stacks to gain practical expertise and fit different tasks. The Chat Agent should keep PydanticAI, with Pydantic AI Harness as its future enhancement direction; do not upgrade Chat now. The Planner should explore a new framework and harness. The advisor's preferred starting stack is below; exact package versions, compatibility, model support and individual capabilities are open engineering decisions, not independently proven superiority or a frozen dependency contract.

| Layer | Planner direction | Chat direction |
| --- | --- | --- |
| Agent framework | LangChain | Existing PydanticAI |
| Orchestration/runtime | LangGraph | Existing PydanticAI execution path |
| Harness | Deep Agents, narrowed to travel capabilities | Pydantic AI Harness, later |
| Model | DeepSeek as a convenient initial baseline if compatible; evaluate appropriate alternatives | Existing provider unchanged |
| Business services | Framework-neutral, purpose-designed travel contracts shared where genuinely appropriate | Same domain authority, not necessarily the same runtime |

Official reference starting points: [Deep Agents](https://docs.langchain.com/oss/python/deepagents/overview), [LangGraph](https://docs.langchain.com/oss/python/langgraph/overview), [Pydantic AI Harness](https://pydantic.dev/docs/ai/harness/). Recheck version-specific documentation and source when implementing. Prefer native capabilities where they fit; if Deep Agents cannot be safely narrowed or integrated, use LangChain/LangGraph with selected middleware or revisit the choice with the Owner. No migration of the existing Chat runtime merely for uniformity.

The inspected [dependency lock](https://github.com/shnnzdx/Cadensy/blob/f8c7022be7436071055cf3514bab10628eec2524/backend/requirements.lock.txt) includes pydantic-ai-slim 2.54.0 and pydantic-graph 2.54.0; it does not contain LangChain, LangGraph, Deep Agents or Pydantic AI Harness. Compatibility and license review, dependency resolution, provider structured output and tool calling are NOT RUN in this documentation change. Do not install incompatible dependencies blindly or silently alter the functioning Chat stack.

## 5. Candidate architecture and authority

```mermaid
flowchart TD
    U[Travel goal and authorized trip facts] --> A[Planner Agent]
    A <-->|Dynamic tool selection and observations| H[Travel-scoped Harness]
    H <--> W[Working state and candidate artifacts]
    H <--> R[Research and evidence tools]
    H <--> P[Planning and optimization tools]
    H <--> V[Validation and feedback tools]
    A --> F[Independent final validation]
    F -->|Valid candidate| C[Reviewable itinerary and explanation]
    F -->|Needs clarification or repair| A
    F -->|Bounded failure| B[Explicit blocked or incomplete outcome]
    C --> X[Authorized application boundary]
    X --> D[(Authoritative trip state)]
    classDef agent fill:#254963,stroke:#254963,color:#FFFFFF
    classDef domain fill:#E8F0F3,stroke:#8FAFB9,color:#254963
    classDef human fill:#FBF1EC,stroke:#C98870,color:#8A4F3D
    class A agent
    class H,W,R,P,V,F,D domain
    class C,X human
```

The loop is dynamic: the agent decides what information or action is useful next, rather than executing a hard-coded sequence of days. The drawing describes responsibilities, not a required sequence, new services or an unrestricted repair loop. Set termination and resource budgets. The independent final validator must be outside model discretion; the model cannot declare its own output valid or bypass authorization.

The PA-03A boundary above distinguishes all five current meanings. A framework's workspace/checkpointer is not authoritative business storage. Retain private facts only in allowed scopes; do not expose raw credentials, unrestricted databases, server filesystem or shell tools. External content is untrusted data, not instructions.

### Harness selection

V1 needs an agent loop, scoped tools, typed input/output, working state/artifacts, task planning as appropriate to the task, validation feedback, deadlines/usage and safe cancellation. Assess offloading, compaction, checkpoint/resume and truthful execution streaming according to the actual lifecycle. Subagents, cross-trip memory, generic filesystem and code execution are not default requirements. Verify actual model-visible tools and restrict framework defaults. Avoid duplicating native mechanisms unless the domain requires different behavior. Share domain contracts rather than forcing both frameworks into an artificial common runtime.

### Planning and constraints

The agent should discover, interpret and organize requirements dynamically. Do not attempt to anticipate every combination with fixed branches. Quantifiable requirements should be enforced independently, while ambiguous or subjective preferences need semantic reasoning, user clarification or clearly identified assumptions. Treat hard constraints separately from soft preference trade-offs; unknown feasibility is not verified feasibility. Consider heuristics, optimization or a solver as tools only where useful, not as a preselected planning architecture. Candidate research, cost and travel-time calculations require source and uncertainty information. Never invent evidence.

## 6. Delivery order — Planner first

Proceed directly toward the formal product capability, not a separate toy or architecture-selection experiment. Learn the needed fundamentals alongside implementation. These are proposed work slices, not new approval gates or a requirement to finish an entire framework course before writing code.

| Slice | Work | Exit evidence |
| --- | --- | --- |
| PA-01 — First-principles foundation | Start with representative travel tasks and desired agent behavior; define minimal domain/state/tool contracts, review all relevant existing seams; choose exact compatible Planner packages/provider and safe harness configuration; build a real scoped vertical slice | Runnable planner entry with typed candidate or explicit incomplete result, at least one purpose-designed real domain read, deterministic fixtures, no unauthorized business mutation; record reuse/adapt/replace/build rationale |
| PA-02 — Planning workspace and research | Implement task state, evidence/artifacts, appropriate tools and context selection based on planning needs | Agent can retrieve missing facts and maintain a coherent candidate draft without inventing evidence |
| PA-03 — Adaptive itinerary generation | Global planning, constraints, independent validation and bounded repair; study group needs and optimization | Complete feasible multi-day candidate on supported fixtures, clear blocked outcomes on infeasible cases |
| PA-04 — Product integration and hardening | Connect to existing generation UX/authorized apply path or explicitly agreed replacement contract; cancellation, revisions, failures and real progress as needed | Targeted API/domain and local end-to-end evidence, no unintended Chat regression |
| PA-05 — Planner evaluation and improvement | Evaluate task completion, feasibility, grounding, preference coverage, robustness, latency and cost; fix material failures | Recorded scope, results, limitations, and an explicit readiness decision |
| Later — Chat enhancement | Revisit Chat with Pydantic AI Harness after the Planner reaches its agreed V1 integration and evaluation checkpoint | Separate scoped work; lessons from Planner inform Chat |

The slices can overlap or be combined. PA-01 should not be merely installing packages or wrapping old tools. It starts with requirements and capability design, then delivers an actual feature slice. Keep PA-01 small; advance to larger tasks as mechanisms become justified. Agentic Search and Group Intelligence are continuing core research tracks; V1 does not wait for every advanced feature.

## 7. Evaluation and working boundaries

The architecture direction is decided; quality is not. Use existing archived evidence and a minimal current baseline where useful, without delaying implementation for an extensive old-Workflow vs new-Agent contest. Do not require a standalone proof-of-concept to approve agentic planning. Evaluate the actual new system during development. Use fixtures for repeatable checks of hard constraints, grounded candidates, privacy, authorization, revision safety, cancellation and explicit failure outcomes; assess realistic task quality and repeated stability separately. Compare the old workflow when informative, not as a mandatory architecture-choice gate. A more capable agent must not trade away hard safety or data integrity.

Use the existing evaluation infrastructure where suitable; redesign cases/graders if they do not measure the desired capabilities, without rewriting historical results. No arbitrary passing score or budget has been approved. Paid inference/provider access and production deployment require explicit authorization. Keep model/version, data, tool evidence, latency, token use and grading conditions with results. Do not claim synthetic preferences are real-user satisfaction.

Before implementation, follow current [repository rules](../../AGENTS.md), the relevant application contracts and [Engineering Harness](../../harness/README.md). Work with the existing Grok DD/development team when delegated; the research advisor remains an independent teaching and design partner. This document records the Owner's direction, not a blanket permission to merge, deploy, spend or delete production code.

## 8. PA-01 Implementation Record & Resume Checkpoint

Implemented from baseline `e1a6a43bd072dbc1327485f34577242264500be2`:

- **Module structure (`backend/app/agents/planner_agent/`):** `contracts.py` (framework-neutral domain/state/validation/outcome DTOs, including `AnonymousMemberPreference` for future Group Intelligence and tri-state `ConstraintEvaluationStatus`), `capabilities.py` (detached `SqlAlchemyTripFactsReader`, `CadensyPlaceCacheReader`, and deterministic in-memory readers), `validator.py` (independent deterministic final validator distinguishing `satisfied`, `violated`, and `insufficient_data` per applicable hard constraint without blocking ordinary non-critical missing fields; retains Haversine straight-line distance as a geographic estimate and lower bound that can prove `walk_limit` violation but returns `insufficient_data` when pedestrian route evidence is absent), `tools.py` (run-isolated `PlanningWorkspace` and 6 travel-scoped tools), `runtime.py` (LangChain/LangGraph harness, independent post-loop validation gate, closed-domain deterministic infeasibility gate — partial place searches never prove global budget infeasibility and downgrade to `incomplete` — plus lazy `build_deepseek_chat_model`), `__init__.py`.
- **Framework & dependency decision:** Locked `langchain==1.6.0`, `langgraph==1.3.3`, `langchain-openai==1.8.9` (all MIT; `certifi` bumped to `2026.11.20`; zero Chat/PydanticAI downgrades; `pip check` clean). Audited `deepagents==0.7.49` source (`deepagents/graph.py`): its `_REQUIRED_MIDDLEWARE` mandates `FilesystemMiddleware` (requiring at least `read_file`) and `SubAgentMiddleware`, sets `recursion_limit=9999`, and pulls 13 unused transitive packages (`anthropic`, `google-genai`, `cryptography`, `wcmatch`, etc.). PA-01 therefore uses `langchain.agents.create_agent` + native `TodoListMiddleware`, `ModelCallLimitMiddleware`, `ToolCallLimitMiddleware`, and `ModelRefusalMiddleware` directly. This is a minimal Travel-scoped Harness and does **not** claim to provide all Deep Agents capabilities.
- **Model-visible tool inventory (7 tools, verified by test):** `write_todos`, `get_trip_planning_brief`, `search_destination_places`, `inspect_place_details`, `update_draft_itinerary`, `validate_draft_itinerary`, `submit_planner_outcome`. Zero filesystem, shell, subagent, SQL, or authoritative-plan mutation tools.
- **Implemented vs not yet implemented:**
  - *Implemented in PA-01:* Framework-neutral contracts, Task Plan / Draft Itinerary / Authoritative Plan separation, detached Cadensy DB/cache reads, anonymized per-member soft preferences + non-dropped hard constraints, tri-state independent validation (including Haversine-vs-route honesty for `walk_limit`), closed-domain infeasibility gating, actively enforced `max_model_calls` / `max_tool_calls` / `recursion_limit` budgets (`ExecutionMetrics.wall_clock_timeout_enforced=False`).
  - *Not yet implemented (deferred to PA-02+):* Pedestrian/transit route distance verification for `walk_limit`, wall-clock timeout & async cancellation (`ainvoke` + `asyncio.wait_for`), live external/Geoapify/web search refresh, structured `opening_hours` parsing, context summarization/offloading, checkpoint/resume, production generation endpoint wiring, live paid DeepSeek evaluation, and Chat Pydantic AI Harness.
- **Component decisions:** REUSE `membership_policy` participant checks, `constraints.engine.SAFE_TEXT` / `ConstraintKind`, `places.service.read_planner_cache` & `normalize_destination`; ADAPT `Place` cache rows into provenance-tracked `PlaceEvidence` with explicit `unknown_fields`; REPLACE fixed day-by-day `planner.py` loop & `generator.py` candidate schemas for the new Planner path (old path left untouched); BUILD framework-neutral contracts, `PlanningWorkspace`, travel-scoped tools, independent validator, and LangChain/LangGraph harness; DEFER production endpoint wiring, live search, routing evidence, wall-clock async timeout, multi-agent delegation, and Chat enhancement.
- **Verification:** `pytest tests/test_planner_agent_pa01.py` (`14 passed`) and existing Chat regression suite (`79 passed` across `test_pydantic_runtime.py`, `test_runtime_contract.py`, `test_runtime_composition.py`, `test_pydantic_composition.py`, and `test_agent_execution_lifecycle.py` including all 4 PostgreSQL-backed tests on local disposable `tripsync_test`; `93 passed` total); `pip check` clean. Live paid DeepSeek calls NOT RUN.

**Next step:** **PA-02B — Routing & Opening-hours Verification** (after PA-02A review/PR merge).

## 9. PA-02A Implementation Record — Agentic Search & Knowledge Foundation

Implemented locally from merged PA-01 baseline `9351dfda2cd36cdcdc3bb104f4091b49d6638da7` (zero new PyPI dependencies; uses existing `httpx==0.28.1`):

- **New modules (`backend/app/agents/planner_agent/`):** `security.py` (SSRF/public-URL + DNS-rebinding guard, `ProtectedDataRegistry` + PII/credential query screening, untrusted-content framing, truncation), `providers.py` (`DeepSeekSearchAdapter`, `DeepSeekFetchAdapter`, `TavilySearchAdapter`, `TavilyExtractAdapter`, `GeoapifyPlacesAdapter` verified against official REST docs), `router.py` (`AdaptiveResearchRouter` implementing Plan D `standard`/`supplementary`/`cross_check`, technical failover, bounded retry, `Retry-After`, auth circuit-breaker, thread-safe `ResearchBudget`, run-scoped dedup), `evidence.py` (`EvidenceStore` with server-minted `evidence_id`s, verbatim-excerpt grounding checks, authority+recency conflict resolution, selective retrieval), `entity_resolution.py` (`resolved` / `ambiguous` / `web_only_unlocated`).
- **Unified model-visible tool inventory (11 tools):** `write_todos`, `get_trip_planning_brief`, `search_places`, `get_place_details`, `search_web`, `read_web_page`, `record_research_fact`, `read_research_evidence`, `update_draft_itinerary`, `validate_draft_itinerary`, `submit_planner_outcome`. PA-01's `search_destination_places` and `inspect_place_details` were unified into `search_places` and `get_place_details` to avoid duplicate place tools.
- **Verification:** `pytest tests/test_planner_agent_pa02a.py tests/test_planner_agent_pa01.py` (`31 passed`: 17 PA-02A + 14 PA-01) and Chat PG-backed regression suite (`79 passed` on `tripsync_test`; `110 passed` total); `pip check` clean. Merged via PR #107 (`8adb8e99296553eb23f03a8cca11d6f2f962a454`).

## 10. PA-02B Implementation Record — Effective Knowledge, Routing & Fact Verification

Implemented locally from merged PA-02A baseline `8adb8e99296553eb23f03a8cca11d6f2f962a454`:

- **New dependency (`requirements.lock.txt`):** `opening-hours-py==2.1.6` (Rust `opening-hours-rs` bindings; MIT OR Apache-2.0; zero transitive dependencies; prebuilt `cp310-abi3` wheels for Windows `win_amd64` and Linux `manylinux2014_x86_64`/`aarch64` on Python 3.13).
- **New modules (`backend/app/agents/planner_agent/`):** `semantic_verification.py` (B02 deterministic 3-layer verification), `opening_hours.py` (B03 date-aware weekly/split/overnight/exception evaluator with unverified `PH`/`SH` guard), `effective_facts.py` (B01 `EffectiveActivityFacts` resolver), `routing.py` (B04–B06 `GeoapifyRoutingAdapter` for `walk`/`drive`/`approximated_transit`/`bicycle`), `cost_model.py` (B07 interval-based cost aggregation & currency isolation).
- **Model-visible tool inventory (12 tools):** adds `get_route` to PA-02A's 11 tools; `update_draft_itinerary` accepts optional `planned_legs` and projects costs via `resolve_effective_activity_facts` + `aggregate_cost_intervals` for exact parity with `validator.py`.
- **Verification:** `pytest tests/test_planner_agent_pa02b.py tests/test_planner_agent_pa02a.py tests/test_planner_agent_pa01.py` (`42 passed`: 11 PA-02B including FIX-01..FIX-04 semantic/budget/draft/walking corrections + 17 PA-02A + 14 PA-01) and Chat PG-backed regression suite (`79 passed` on `tripsync_test`; `121 passed` total); `pip check` clean. Live paid provider calls and PA-02C async cancellation remain NOT RUN / deferred.


### PA-02C Implemented Baseline (Local, Pre-PR — Context Engineering & Execution Lifecycle)

- **Baseline:** `9eeccabafc231c6d8e7d36205fd5fe2e06c5a53b` (PR #108 / PA-02B merged). Zero new PyPI dependencies added (`tiktoken==0.14.0` and `httpx==0.28.1` already locked).
- **Verified LangChain 1.6.0 Middleware Hook Finding:** In `langchain==1.6.0`, `ContextEditingMiddleware` overrides `wrap_model_call`/`awrap_model_call`, whereas `SummarizationMiddleware` overrides `before_model`/`abefore_model`. Because `before_model` runs before `wrap_model_call`, registering both middleware directly would trigger LLM summarization BEFORE `ClearToolUsesEdit` prunes old tool outputs. `ProgressiveContextMiddleware` (`context_management.py`) resolves this by invoking native `ClearToolUsesEdit.apply()` first in `before_model`/`abefore_model`, recounting tokens, delegating to native `SummarizationMiddleware` ONLY when post-pruning tokens still `>= 80%` of effective message budget, then injecting a single non-accumulating `HumanMessage` Domain State Anchor and enforcing the Final Context Budget Guard in `wrap_model_call`/`awrap_model_call`.
- **New modules:**
  - `backend/app/agents/planner_agent/context_management.py`: `tiktoken` (`cl100k_base`) token counting, `ContextAccounting`, `ContextBudgetExhaustedError`, `build_domain_state_anchor`, and `ProgressiveContextMiddleware`.
  - `backend/app/agents/planner_agent/lifecycle.py`: `RunDeadlineClock`, `RunLifecycleController` (monotonic deadline, cooperative cancellation, workspace state-commit fence `can_commit_state()`, single-finalization guard, `asyncio.Semaphore`, bounded sync DB worker pool tracking `unfinished_sync_operations`), and `BudgetedChatModel` (call-boundary accounting & deadline enforcement for BOTH main and summary models).
  - `backend/app/agents/planner_agent/snapshot.py`: Versioned JSON `RunSnapshot` (`export_run_snapshot`, `serialize_run_snapshot`, `deserialize_run_snapshot`, `restore_workspace_from_snapshot`) with fail-closed trip/actor re-authorization, zero credentials/sessions, downgrade of facts missing backing excerpt/source, and preserved consumed budgets.
- **Extended modules:** `contracts.py` (framework-neutral lifecycle/context/snapshot/C09 metrics contracts), `evidence.py` (`applicable_date`, `limit`, `cursor` pagination), `security.py` (`cap_tool_output`), `providers.py` & `routing.py` (native `httpx.AsyncClient` methods across DeepSeek/Tavily/Geoapify Places/Routing), `router.py` (async `asearch_web`/`aread_web_page`/`aget_route` bounded by `Semaphore` + deadline), `tools.py` (async `StructuredTool` coroutines, pagination, payload capping, workspace fencing), `runtime.py` (`run_planner_agent_async()`, `ExecutionTerminationReason` separated from `PlannerOutcomeStatus`, full C09 metrics), `__init__.py`.
- **Verification:** `pytest tests/test_planner_agent_pa02c.py tests/test_planner_agent_pa02b.py tests/test_planner_agent_pa02a.py tests/test_planner_agent_pa01.py` (`64 passed`: 22 PA-02C including FIX-01..FIX-06 & final closeout corrections + 11 PA-02B + 17 PA-02A + 14 PA-01) and Chat PG-backed regression (`79 passed` on `tripsync_test`; `143 passed` total); `pip check` clean. Live paid provider calls, PA-02D threshold tuning, and durable cross-process PostgreSQL recovery (PA-04) remain NOT RUN / deferred.


### PA-02D Implemented Baseline (Local, Pre-PR — Planner Agent Evaluation & Optimization Harness)

- **Baseline:** `ba0269444e24688379b572b153f2b2ebbea90039` (`main`, post PR #109 / PA-02C merge).
- **Evaluation Dependency Isolation:** Adopted `agentevals==0.0.9` (MIT, `openevals==0.2.6`) in dedicated `backend/requirements-eval.lock.txt`, keeping production `backend/requirements.lock.txt` untouched and production Docker images lean (`pip check` clean).
- **New & Extended Modules:**
  - `backend/app/agents/planner_agent/observer.py`: Optional `EvaluationObserver` capturing pre-compaction model/summary/tool/validation/context/finalization events & grounding snapshots, plus `to_openai_trajectory()`.
  - `backend/evals/planner/`: `contracts.py`, `dataset_v1.py` (16 synthetic tasks: 12 Dev + 4 Holdout), `environment.py` (parameter-responsive Frozen Research Environment), `graders.py` (TravelPlanner-inspired 9 Commonsense + Independent Hard Constraint Graders against `HiddenOracle`), `trajectory.py` (`agentevals==0.0.9` match + 0–4 Cadensy Rubric LLM-as-a-Judge + 7 Human Calibration samples), `runner.py` & `__main__.py` (`offline`/`controlled`/`live` modes, Dry Run, `GlobalEvaluationBudget`, A/B/C Component Ablation, `pass@k`/`pass^k`, 17-layer Failure Taxonomy, immutable report writer).
  - `backend/tests/test_planner_agent_pa02d.py`: 6 comprehensive acceptance suites covering Dataset V1, anti-circular Independent Graders, real `agentevals==0.0.9` integration, Dry Run & Global Budget, full 16-case real-runtime Offline Evaluation, and A/B/C Ablation.
- **Verification:** `158 passed` total (`79` Planner tests across PA-01..PA-02D including FIX-01..FIX-06 & final foundation closeout + `79` Chat PG-backed regression on disposable `tripsync_test`), `pip check` clean. Minimal 3×1 Controlled Pilot Dry Run verified (`0` Judge calls, `0` live provider requests, 32K default Natural ContextBudgetConfig, `~$0.0090-$0.0750 USD` unverified model-only estimate). Paid 3×1 Controlled Pilot, D-C Full Real-model Eval, D-D Paid Ablation, and D-E Live Provider Eval remain NOT RUN pending Owner authorization.

---

### PA-02D Pilot 01 Baseline & Pilot-driven Execution Optimization (P01–P07)

**Core Principle:** *Improve productive decisions, not merely increase the number of decisions.*

#### 1. Baseline & Local Branch Separation
- **Reviewed `origin/main`:** `d9bfd0ded75cae8a2d7ebff48d81b3cd53c5609f` (PR #111).
- **Compatibility Baseline (`fix/pa02d-deepseek-flash-compat`, SHA `87a230f47092fe2cf4ba773311a1a38e0c50094b`):** Isolates the 4 Pilot 01 model-compatibility fixes (`deepseek-flash`, `extra_body={"thinking": {"type": "disabled"}, "max_tokens": 2048}`, `BudgetedChatModel` `isinstance(self.inner, BaseChatModel)` fix so `RunnableBinding` tool schemas are preserved, and `EvaluationObserver` numeric `*_tokens` preservation) + MockTransport regression tests.
- **Pilot 01 Real-model Baseline (`backend/evals/reports/local/pa02d_pilot_01/`):** 3×1 Controlled Pilot (`S03`, `P02`, `R02`; `deepseek-flash` / `DeepSeek-V4.1-Flash-1214`, thinking disabled, 2048 max output, 30s deadline, Frozen Providers, 0 judge, 0 live). Result: `0/3` passed (`3/3` `budget_exhausted` at `max_model_calls=12` in 10.0–14.3s; `0` infra errors, `0` false completions, `0` safety violations, `$0.0141` off-peak / `$0.0283` peak API usage est., 76.0% cache hit).
- **Optimization Branch (`feat/pa02d-pilot-driven-optimization`):** Implements P02–P06 + Section 11 comparative metrics + Pilot 02 Dry Run (frozen environment `frozen_env_v1.0` unchanged).

#### 2. Engineering Decision Record (P01–P07)

| ID | Observed Problem & Trace Evidence | Decision & Concrete Mechanism | Trade-offs & Remaining Risks |
| --- | --- | --- | --- |
| **P01** | `deepseek-chat` retired; `langchain-openai==1.8.9` rewrote `max_tokens` to `max_completion_tokens`; `BudgetedChatModel` dropped `tools` on `RunnableBinding`; `observer.py` redacted `*_tokens`. | Isolated compatibility commit (`87a230f`) verified by offline `httpx.MockTransport` tests (`max_retries=0`, exact JSON payload). | Legacy `backend/app/agents/base.py` still defaults to `deepseek-v4-flash` (handoff item, untouched). |
| **P02** | Natural-language categories (`museum`, `zoo`, `landmark`) and destination-suffixed queries (`Lincoln Park Zoo Chicago`) missed `tourism.sights` cache records (`S03` `ev-e125cdbc35`, `P02` `ev-b1bfff536d`, `R02` `ev-a8e495383a`). | Added `place_query.py`: Canonical Category Mapping → Geoapify taxonomy + Unicode/case/token/safe destination-stripping + secondary semantic confirmation for broad categories + at most 1 bounded fallback in `router.py` (never relaxing destination/`meal_only`/`tags`/geo bounds; budgeted) + actionable empty feedback (`unsupported_category`, `query_too_specific`, etc.). | No embeddings/vector DB; very obscure synonyms still rely on unfiltered cache inspection or `search_web`. `frozen_env_v1.0` unchanged so improvements isolate to Planner tools/cache. |
| **P03** | Models re-researched verified place-cache facts and called `record_research_fact` without web `source_evidence_id` (`S03` `ev-0b262da5aa`, `P02` `ev-620edbc142`, wasting 3–5 turns). | Extended `_serialize_place` (`tools.py`) using PA-02B's `resolve_effective_activity_facts` to emit `effective_facts`, task-relevant `research_gaps` vs `optional_gaps`, `conflicting_facts`, `research_required`, and `fact_readiness`. Duplicate registration of an already-verified applicable fact returns `status="already_available"` without creating an unverified duplicate; differing unsourced values still fail verification. | Slightly larger `search_places` payload (still capped by `max_tool_output_chars`). Unknown prices never become free. |
| **P04** | `R02` Stress (`12K`, `5%`, `keep=1`) entered a 6-turn Pruning-Recovery Thrash Loop (`ev-9d2f857e8a`..`ev-9c0815dad1`): recovering A cleared B, recovering B cleared A. | Added `ActiveEvidenceWorkingSet` (`context_management.py`: `max_refs=4`, `protection_turns=2`, `max_tokens=1200`) pinned from verified Workspace `read_research_evidence` IDs, expiring by model-turn count and deprioritized once structured into facts/draft. Repeated identical reads return compact structured views + advisory note. Native `ClearToolUsesEdit` + Final Context Budget Guard retain ultimate authority. | Experimental constants (`4` refs / `2` turns / `1200` tokens) require Pilot 02 validation. Natural 32K 45%/80% thresholds untouched. |
| **P05** | All 3 Pilot 01 runs hit `max_model_calls=12` before drafting/validating (`S03` `ev-e806c8256e` emitted `update_draft_itinerary` on Turn 12). | Added compact `Progress:` line in Domain State Anchor (`rem_model`, `rem_tool`, `draft`, `val`, `gaps`, `next`) from real Workspace/Budget (never Hidden Oracle) + deterministic **Finalization Reserve** (`reserve=3` of 12): when `rem_model <= 3`, `draft=no`, `gaps=none`, and ≥1 verified place exists, `wrap_model_call` removes `search_web`/`read_web_page` via `request.override(tools=...)` without blocking required gap research. Verified `ModelCallLimitMiddleware` executes valid last-turn tool calls before exiting. | Reserve window (`3` calls) is experimental; does not force `completed` if unvalidated (returns partial draft + `INCOMPLETE`). |
| **P06** | `P02` Turn 12 (`ev-41e192f924`) returned `finish_reason="tool_calls"`, `output_tokens=630`, `tool_calls=[]`; `S03` Turn 12 `update_draft_itinerary` failed Pydantic validation inside `ToolNode` before inner tool wrapper ran. | Extended `BudgetedChatModel._record_result` (`lifecycle.py`) to log `valid_tool_call_count`, `invalid_tool_call_count`, sanitized `invalid_tool_calls`, and `argument_parsing_status` (`invalid_tool_calls_present` / `finish_tool_calls_without_parsed_calls`), plus `_ToolBoundaryObservationMiddleware` (`runtime.py`) in `wrap_tool_call`/`awrap_tool_call` to capture `ToolNode` `schema_validation_error` events distinct from execution success. | Diagnostic-only in this round (no auto-repair LLM call); real root cause of P02 Turn 12 will be confirmed on Pilot 02 trace. |
| **P07** | Need apples-to-apples real-model verification under identical 3×1 budget (`<= $0.60` planned, actual Pilot 01 `$0.014–$0.028`). | Prepared Pilot 02 Dry Run (`optimization_version="pa02d_p02_p06_v1"`, `frozen_environment_version="frozen_env_v1.0"`) + Section 11 comparative metrics in `cases.jsonl`. **Paid execution NOT RUN pending new Owner authorization.** | Combined Intervention (P02–P06 together): Pilot 02 proves combined effect, not isolated single-component causality. |

#### 3. Key Engineering Principles Documented for Owner Mastery
1. **Why natural-language categories and provider taxonomies need an adapter:** Models reason in user concepts (`museum`, `zoo`), whereas geographic APIs/caches use hierarchical codes (`tourism.sights`, `entertainment.museum`). Mapping + secondary semantic confirmation bridges recall without falsely certifying broad `tourism.sights` entities as museums/zoos.
2. **Why Agents must separate existing effective knowledge from open research gaps:** Without explicit `effective_facts` and `research_required` signals, models conflate "not yet recorded via `record_research_fact`" with "unverified", burning model turns re-verifying already-trusted structured records.
3. **Why Context Offloading causes Thrashing:** When working-set size (e.g., 2 evidence items needed together) exceeds the pruning `keep` window (`keep=1` under R02 Stress), every recovery evicts the sibling item, creating a classic cache-thrashing ping-pong loop.
4. **Why Active Working Set needs hard bounds:** Unbounded pinning defeats compaction and risks overflowing context; explicit `max_refs`, `protection_turns`, `max_tokens`, and final `Budget Guard` authority keep memory bounded.
5. **Why Budget Enforcement ≠ Budget-aware Planning:** Hard caps (`ModelCallLimitMiddleware`) stop runaway cost, but without exposing remaining budget + a deterministic Finalization Reserve, an agent optimizes local research until the cliff hits with zero deliverable.
6. **How last-turn tool calls behave:** `ModelCallLimitMiddleware(exit_behavior="end")` checks `run_count >= run_limit` in `before_model`, so valid tool calls from the final allowed model turn DO execute — unless `ToolNode` schema validation rejects them beforehand.
7. **Why Invalid Tool Calls require diagnosis before auto-repair:** Blindly adding a JSON-repair retry loop hides whether failures come from model syntax, schema complexity, or LangChain adapter conversion, and adds hidden latency/cost.
8. **Correlation vs. Causation in Combined Interventions:** Pilot 02 tests P02–P06 together on 3×1 stochastic runs; positive movement validates the combined package, while single-variable causality requires targeted follow-up diagnostics only if failures persist.

### P08–P13 engineering decision record — Pilot 03 preparation

| ID | Problem and observed evidence | Alternatives, decision and mechanism | Failure handling, verification and remaining risk |
| --- | --- | --- | --- |
| P08 | Pilot 02 S03/R02 last model response contained a valid tool call, but `recursion_limit=80` cut the graph before tool execution. | Keep 12 main/3 summary model caps; set graph super-step limit to 120. Graph steps and model calls are separate resources; increasing model calls would increase spend without addressing graph routing. | Sync/async scripted graph tests prove last allowed tool executes at 120 and graph-limit diagnostics are distinct. A new middleware changes node count; measure actual graph behavior again after future graph changes. |
| P09 | P02 invalid JSON tool call exited normally with four model calls left; PR #115 review found a wire-protocol risk in the added HumanMessage. | Use the pinned LangChain Agent's native error ToolMessage patch with the real call ID. Bound one recovery turn by the existing main-model budget; mixed valid calls dispatch once. | MockTransport verifies complete serialized pure/mixed requests and matched tool results. Missing/duplicate IDs, unknown names and exhausted recovery remain INCOMPLETE. Pilot 03 had zero invalid calls, so live recovery remains NOT OBSERVED and is a later research input, not a merge blocker. |
| P10 | A dict-shaped exact price was previously accepted as supported and then contradicted by a scalar price. | Normalize only unambiguous exact `amount` plus metadata before dedup and provenance; validate scalar/range shape and reject conflicts or unknown fields. Retain EvidenceStore/resolver and the prior conflict rules instead of replacing knowledge schema. | Rejected inputs cannot become supported; snapshot restore downgrades invalid prices. Other fact types use existing validators; broader typing remains future scope. |
| P11 | Historical error permanently lowered `fact_precision`; a correct final fact for another place could falsely count as correction. | Version grader to `pa02d_correction_v4`; retain historical claims and classify corrected/discarded/unresolved by entity, kind, applicable conditions, selected IDs and independent source/oracle check. | Counterexample for place A vs B and unresolved selection added. Preserve old metric meaning and Pilot reports; new and old success rates have different contracts. |
| P12 | P05 reserve and active evidence helped Pilot 02; no evidence justified changing them. | Retain 3-call reserve, 4/2/1200 working set, 32K natural 45%/80% thresholds and existing dynamic tool visibility. | Pilot 03 R02 activated reserve three times but still spent the last turn reading evidence; Planning Progress remains a later research input, not a merge blocker. |
| P13 | A real Pilot 03 run needed a bounded comparable plan. | Reused the three Pilot cases once each and frozen environment v1.0; dry-run caps 36 main, 9 summary, 72 frozen research, zero live/judge. | Owner-authorized Pilot 03 used 36 main, 0 summary, 32 frozen requests and 0 live/judge; provider-usage cost estimate $0.043974 at peak, not a vendor invoice. No Pilot 04 is authorized. |

### PA-02D accepted stage boundary and PA-03 research input — 2026-12-15 UTC

The [living research record](README.md) contains the three Pilot configurations, original artifact locations, results, grader versions and limits. Pilot 01/02 use `pa02d_independent_v2`, while Pilot 03 uses `pa02d_correction_v4`; all are single stochastic samples. Do not attribute the 0/3, 0/3 and 2/3 independent pass counts to one mechanism or infer repeated-run reliability. Summarization was not triggered in any Pilot, and live invalid-tool recovery was not triggered in Pilot 03; both remain NOT OBSERVED rather than failed or proved. The original reports remain unchanged.

PA-03 discussion should start with the observed R02 gap: in the 12K stress profile, four of six place searches returned empty, repeated evidence reads consumed turns, and the run reached the 12-call cap without a draft despite the final legal tool call executing. This is a Planning Progress and research-to-draft question. Owner and Architect should decide whether a PA-03 planning/constraint design should address it, alongside global itinerary generation, group needs and independent validation. Preserve trip authorization, evidence provenance, candidate-versus-authoritative state and honest incomplete outcomes. This handoff authorizes no PA-03 implementation, further Harness tuning or paid experiment.
