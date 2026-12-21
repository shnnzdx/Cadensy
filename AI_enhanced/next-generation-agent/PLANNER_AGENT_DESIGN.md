# Planner Agent — First-principles Development Plan

*Design the travel intelligence first. Choose tools and frameworks to serve it.*

**Current direction** · [Planner Beta](#planner-beta) · [Engineering decisions](decisions/README.md) · [Phase records](README.md) · [Handoff](HANDOFF.md)

## Planner Beta

Ship a useful first itinerary that travelers can review, edit and save together. Invest in complexity when it protects a user, improves recommendations or explains a measured failure. Keep costs bounded. Use early feedback to prioritize later tuning. High edit rates and preference for any particular itinerary density remain untested assumptions.

### Decision ownership

| Stage | Owner | Output and boundary |
| --- | --- | --- |
| Discovery | Application and authorized providers | Resolve required places separately. Retrieve optional candidates near anchors or across the destination. Filter and group locally. |
| Experience design | Model | Choose eligible IDs, day themes, purpose, soft windows, reasonable visit estimates and deliberate free time. May decline every optional stop. |
| Scheduling | Application | Check dates, transfers, fixed activities, costs and constraints. Preserve the best reviewable draft and explain missing evidence. |
| Review | Travelers and authorized product services | Edit and save through existing approval and freshness checks. Only independent checks can establish feasibility and completion. |

### From proposal to approval

1. Preserve the Planner outcome. An eligible INCOMPLETE candidate may pass [initial admission](tasks/pa05h1-backend-workspace-admission.md) into an empty Workspace. Keep protected commitments, current authorization, independent checks and atomic persistence. Never replace an existing collaborative plan automatically.
2. Members edit one CW V2 plan directly. There is no separate Publish Draft action. Preserve independent time and activity operations. Treat evidence whose binding no longer matches as unavailable. The [product contract](tasks/pa05h2-planner-product-integration.md) defines the visible uncertainty states.
3. Revalidate the current itinerary for final approval and export. An edit can invalidate prior approvals. Neither a recovered route nor a card vote grants final approval. Keep unresolved required checks blocking and protect private explanations.

Use [D-H31–36](decisions/05f-preference-intelligence-and-reliability.md) for approved direction and the [handoff](HANDOFF.md) for implementation status. The release sequence below records gates across phases.

### Release sequence and gates

| Milestone | Evidence needed to move forward |
| --- | --- |
| G.2 · Discovery and selection | Show useful additions and open-ended planning, explain preference-dependent choices and preserve justified empty space. Compare deterministic and model-assisted selection. |
| G.3 · Live integration | Separately authorized provider runs demonstrate identity checks, bounded calls, informative failure and preservation of useful work during outages. |
| H · Product review | A traveler can generate from city, dates and interests, keep must-sees, move, remove or replace stops, resolve gaps and save. Verify reload, conflict and privacy behavior in the actual UI. |
| I · Limited beta readiness | Exercise cancellation, retries, time and cost ceilings, failure diagnostics and rollback. Check that incomplete drafts cannot silently become approved plans. |
| Limited beta | Review actual traveler feedback, rejected suggestions, edits and cost together. Revisit ranking or infrastructure only against observed problems. |

These are release criteria. Merged code and offline tests alone do not enable the experimental path or authorize paid runs or deployment.

*Original architecture source: [lines 49–177](https://github.com/shnnzdx/Cadensy/blob/40e83f95ad8fa8a86495b6c3ac25cfb6cc3f7b85/AI_enhanced/next-generation-agent/PLANNER_AGENT_DESIGN.md#L49-L177).*

## PA-05E hybrid planning contract

**Owner-approved direction · 2026-12-18** · The initial implementation merged through [#139](https://github.com/shnnzdx/Cadensy/pull/139).

The model designs the travel experience. The application moves work forward, checks evidence and schedules activities. Travelers decide consequential compromises and approve changes. This section governs PA-05E where earlier design notes differ, especially the open-ended loop in section 5. See [evidence](EVALUATION_EVIDENCE.md) and the [isolated duration experiment](tasks/pa05e42-duration-decision-ablation.md).

### Draft first, refine later

**Give travelers a useful itinerary they can edit together.** The first draft should answer “What would we do each day, why would we enjoy it, and what can we change?” Travelers can move a stop, shorten a visit, leave lunch open or replace an activity after discussing it. Aim to reduce the work of getting started. How much people will edit remains a hypothesis. We have no measured edit rate.

A useful draft names eligible places, suggests a day and a workable order, explains the main choices, and makes assumptions visible where they matter. Show a time block only when its placement and length have a defensible basis. If a stop cannot be placed, keep it as an open item with the reason. An outline with no schedulable stops remains an outline.

#### Three meanings of duration

| Question | Source | How to use it |
| --- | --- | --- |
| How long does this booked tour run? | Reservation or verified session details | Preserve fixed times. If the length is missing, flag the gap before relying on it. |
| How long might this group enjoy the museum? | Model recommendation informed by interests, pace and the kind of visit | Offer an editable estimate with uncertainty. A self-paced visit can have a recommendation even when no official length is published. |
| How much time fits in the day? | Scheduler using the recommendation, travel, known hours and protected commitments | Show the proposed allocation. Explain meaningful reductions and let travelers decide material compromises. |

For example, a group interested in art might see “Museum · about two hours suggested · hours and admission still to check.” If a booking leaves only 90 minutes, offer a shorter visit or a different slot. Keep the booking intact. These numbers illustrate a choice, never a default for all museums.

#### What can wait

Unknown admission, hours or travel times can remain visible on a reviewable draft when no known hard conflict prevents placement. Unknown admission is never free. An unpriced stop leaves budget compliance open. A missing route leaves the transfer unverified. Keep required checks outstanding and prioritize evidence that could change the plan.

Check identity, authorization, privacy, current revisions, protected commitments and known hard constraints from the start. Preserve traveler edits when new evidence arrives. Recheck affected assumptions and surface conflicts before applying changes. A provisional draft may be `incomplete`. Only existing completion checks and authorized application services can advance a candidate to the authoritative Plan with user approval. Editing a proposal grants no write authority.

#### How to judge the first draft

Measure time to the first useful draft separately from time to verification. Review how well it reflects the original preferences, how much the group can keep, and whether uncertainties and compromises are understandable. Later, with real usage, examine activity retention, time to an accepted plan and traveler feedback together. A changed start time can be ordinary personalization. Rebuilding every day may signal poor fit. Edit count alone cannot tell the difference.

### Four product decisions

| Decision | Expected behavior | Limit |
| --- | --- | --- |
| Visit duration | The model may propose a duration suited to the group. Label its origin and uncertainty through scheduling, repair and display. | An estimate cannot overwrite a fixed booking or become a verified fact. Missing estimates stay unknown. |
| Partial results | Return useful, group-safe provisional work with unknowns, assumptions and unresolved constraints visible. | Review only. Ordinary completion, handoff, revision and application rules still apply. UI delivery is future work. |
| Experience selection | The model chooses combinations, daily themes, priorities and trade-offs. Code computes feasibility and returns conflicts for bounded revision. | Only authorized inputs can create or relax hard requirements. Escalate material sacrifices, privacy choices and protected changes to humans. |
| Fallback | When the model stalls, attempt a provisional candidate from eligible evidence, explicit needs and existing intent. Identify the origin. | Preserve a better existing draft. If placement lacks support, return a semantic outline or a specific gap. Never fill a day just to count a draft. |

### Control and evidence

```mermaid
flowchart TD
    A["Authorized brief"] --> B["Model proposes intent"]
    B --> C["Program resolves requirements"]
    C --> D["Model selects experiences"]
    D -.->|Targeted evidence gap| C
    D --> E["Program constructs candidate"]
    E -->|Insufficient inputs| F["Safe partial result"]
    E -->|Candidate| G["Independent validation"]
    G -.->|Bounded repair| D
    G -->|Usable with open checks| I["Review and adjust provisional draft"]
    I -->|Traveler edits| D
    G -->|Cannot place safely| F
    G -->|All completion gates pass| H["Human review"]
    classDef model fill:#254963,stroke:#254963,color:#FFFFFF
    classDef program fill:#E8F0F3,stroke:#8FAFB9,color:#254963
    classDef review fill:#FBF1EC,stroke:#C98870,color:#8A4F3D
    class B,D model
    class A,C,E,G program
    class F,H,I review
```

*Decision ownership. Independent work may start early. Model and research loops share the run budget. Traveler edits start a new revision subject to current authorization.*

1. Start with authorized trip facts and public requirements. The initial intent can be sparse. Resolve explicit public activities without waiting for model discovery.
2. Code owns required research, including applicable dates, prices and routes. Reuse scoped templates, the research router and evidence checks. The model prioritizes exploration, interprets exceptions and suggests alternatives. A search hit alone proves no fact. Preserve privacy, URL checks and budget accounting.
3. Revise the semantic plan when evidence changes a decision. Limit each model role to relevant context and actions. A blocked query should lead to another useful action or an explicit gap.
4. The controller owns when to attempt construction and validation. Respect deadlines, cancellation, identity invalidation and stale revisions. Stop re-entering research or repair when no progress is possible. Never bypass a closed lifecycle to salvage a draft.
5. Compare feasible options by experience quality as well as computed constraints. Let the model explain why a detour or rest period matters. Ask travelers when a compromise changes a commitment or requires new authority.

Use one model in bounded roles. Keep LangChain/LangGraph and start with an ordinary Python controller. Borrow conditional transitions and scoped context from [ADK workflows](https://adk.dev/workflows/). Revisit an explicit graph only when branching, concurrent recovery or pause/resume requirements justify it.

### One semantic plan

Keep `PlanningWorkspace` as run state and evolve `PlanningSkeleton` and `PlanningDayIntent` in place. A day already has a date, theme, candidate IDs and unfilled slots. Start with activity purpose, soft priority and preferred time window only where they change a decision. Unresolved ideas remain needs, never invented IDs. Keep flexibility, replacement groups and fairness metadata out until a case requires them.

For example, a group may prefer a river walk at sunset for photography and rest. The model can attach that purpose and window to an eligible place. Code checks actual date, location, travel time and protected stops. If the window conflicts with a booking, present a different time or activity with the lost benefit explained. A preference cannot move the booking.

### Result semantics

| Available result | Minimum support | What remains open |
| --- | --- | --- |
| Semantic plan | Authorized goals and useful intent, with unresolved slots labeled | No claim of scheduling feasibility |
| Provisional draft | Eligible activities, supported day and start proposals, explicit assumptions, no known hard conflict in the proposed placement | Timing, price, hours or routes may need verification |
| Validated candidate | Independent validation against current evidence and constraints | Warnings and unsatisfied task requirements remain visible |
| Completed outcome | Existing independent completion checks, current authorization and revision bindings, valid draft and permitted termination | Product review and application authority remain separate |

These are descriptions of available work. Preserve existing outcome enums. A valid provisional schedule can still be `incomplete`. Invalidate dependent facts, routes, validation and completion when identity changes. Retain historical evidence for diagnosis. Expose only an allowlisted, privacy-checked projection. Never serialize the raw workspace into a traveler-facing response.

---

*Sections 1 onward document the original design. Apply the PA-05E contract above when interpreting control flow and decision ownership.*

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

## Phase implementation records (legacy heading navigation)

## PA-03C group planning boundary

[Read PA-03C — Group Intelligence](phases/PA-03C_GROUP_INTELLIGENCE.md).

## PA-03B optimization boundary

[Read PA-03B — Global itinerary optimization](phases/PA-03B_GLOBAL_OPTIMIZATION.md).

## PA-03A approved direction and implemented boundary

[Read PA-03A — Adaptive planning foundation](phases/PA-03A_ADAPTIVE_PLANNING.md).

## 8. PA-01 Implementation Record & Resume Checkpoint

[Read PA-01 — First-principles foundation](phases/PA-01_FOUNDATION.md).

## 9. PA-02A Implementation Record — Agentic Search & Knowledge Foundation

[Read PA-02A — Agentic Search and knowledge foundation](phases/PA-02A_AGENTIC_SEARCH.md).

## 10. PA-02B Implementation Record — Effective Knowledge, Routing & Fact Verification

[Read PA-02B — Effective facts, routing and verification](phases/PA-02B_FACTS_AND_ROUTING.md).

## PA-02C Implemented Baseline (Local, Pre-PR — Context Engineering & Execution Lifecycle)

[Read PA-02C — Context engineering and execution lifecycle](phases/PA-02C_CONTEXT_AND_LIFECYCLE.md).

## PA-02D Implemented Baseline (Local, Pre-PR — Planner Agent Evaluation & Optimization Harness)

[Read PA-02D — Evaluation and optimization harness](phases/PA-02D_EVALUATION_HARNESS.md).

## PA-02D Pilot 01 Baseline & Pilot-driven Execution Optimization (P01–P07)

[Read PA-02D — Controlled Pilots 01–03 and execution optimization](phases/PA-02D_PILOT_EXPERIMENTS.md).

## P08–P13 engineering decision record — Pilot 03 preparation

[Read PA-02D — Controlled Pilots 01–03 and execution optimization](phases/PA-02D_PILOT_EXPERIMENTS.md).

## PA-02D accepted stage boundary and PA-03 research input — 2026-12-15 UTC

[Read PA-02D — Controlled Pilots 01–03 and execution optimization](phases/PA-02D_PILOT_EXPERIMENTS.md).

## PA-03D local repair boundary

The run-local repair tool diagnoses independent findings, bounds mutations and validates isolated candidates before a fenced commit. The existing optimizer, authorization refresh, group analysis and lifecycle remain authoritative for their respective checks. See the [phase record](phases/PA-03D_ADAPTIVE_REPAIR.md) for limitations and review evidence.

## PA-04A product contract

Caller-owned requirements and a bounded interpretation of explicit goal commands are evaluated independently of Draft feasibility at the common finalization boundary. Unknown or unsupported requirements prevent completion. Fixed disclosure messages protect private constraints. A read-only product preview checks current authorization, input and place fingerprints, both Plan revisions and independent validation. It has no persistence authority. See the [phase record](phases/PA-04A_PRODUCT_CONTRACT.md) for mapping gaps and future publication gates.

## PA-04B publication boundary

The product selects the runtime through trusted server configuration. Initial planning reads authorized facts in a short transaction, executes the read-only Planner outside product locks, then rechecks authorization, facts and revisions before atomic publication. A private candidate handoff supports independent validation. Cost intervals and activity-bound routes are persisted with minimal provenance. See the [phase record](phases/PA-04B_PRODUCT_INTEGRATION.md).

## PA-04C generation lifecycle

The Next path accepts a durable PostgreSQL run, executes through the existing Planner and publishes under the shared product and run fences. The existing SSE stream invalidates authorized status. Legacy remains synchronous and default. See the [phase record](phases/PA-04C_GENERATION_LIFECYCLE.md) for limits and measured results.

## PA-04D product acceptance

The [integrated acceptance record](phases/PA-04D_PRODUCT_ACCEPTANCE.md) exercises the real product journey with controlled external intelligence. Initial workspace eligibility shares the publication history check. Collaborative approval can retain a temporary overlap while fresh export validation blocks it. The Next runtime remains opt-in.

Architect approved PA-04D at `d05ae7e94062a52785a3d998854191529973b987`. [Final CI](https://github.com/shnnzdx/Cadensy/actions/runs/50110417213) passed all six jobs. PA-04 reaches COMPLETE — Controlled Product Engineering & Acceptance after Owner merge. PA-05 and production activation require separate authorization.
