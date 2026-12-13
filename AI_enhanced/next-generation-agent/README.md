# Next-generation Cadensy AI — Research & Decision Record

**Status:** PA-01 (`9351dfd`), PA-02A (`8adb8e9`), and PA-02B (`9eeccab`) merged; PA-02C Context Engineering & Execution Lifecycle implemented and verified locally (2026-12-13); not yet committed, pushed, or wired into production generation entry.
**Current stage:** Phase 00, Phase 01, PA-01 (merged), PA-02A (merged), PA-02B (merged), and **PA-02C local implementation** delivered. Next: Owner review/PR authorization for PA-02C, then **PA-02D** (evaluation & threshold calibration). Chat enhancement remains deferred until after Planner V1.
**Purpose:** Living checkpoint for recovering the AI Agent research advisor's context across sessions. Update this record at consequential decisions or phase closure rather than creating a document per conversation.

[Planner Agent first-principles development plan](PLANNER_AGENT_DESIGN.md) · [AI engineering index](../README.md) · [Previous optimization archive](../archive/README.md) · [Research advisor skill](https://github.com/shnnzdx/Skills/tree/main/skills/ai-agent-research-advisor) · [Current product architecture](../../application_docs/tasks/lean-architecture-v040/01-architecture-decisions.md)

## 1. Owner intent and role

Cadensy is an independent, personal, pre-launch project without real users, as reported by the Owner. The goal is to learn to design, build, evaluate and explain excellent agents independently, and to pursue differentiated capabilities in collaborative travel—not a superficial demo, enterprise process imitation, or unverified market superiority. Teach foundational concepts before each development stage; do not mistake previously implemented code for the Owner's mastery. The advisor is Teacher + Researcher + Architect, independent of daily delivery coordination. The Owner makes consequential choices; existing coding agents and Grok DD may implement bounded tasks when authorized.

Principle: **AI proposes. Rules protect. Humans decide.** Prefer lean, evidence-driven engineering; avoid framework migration and infrastructure work without a demonstrated reason.

## 2. Phase 00 checkpoint

| Lesson | Delivered topic |
| --- | --- |
| 00.01 | Languages: Python, Go, Rust, TypeScript; runtime and I/O vs CPU bottlenecks |
| 00.02 | LLM fundamentals: tokens, embeddings, attention, inference, context, reasoning |
| 00.03 | Agent fundamentals: model, tools, state, feedback loop, chatbot vs workflow |
| 00.04 | Runtime: model adapter, tool dispatch, structured output, state, budgets, timeouts, concurrency, traces |
| 00.05 | Frameworks: PydanticAI, LangChain/LangGraph, OpenAI Agents SDK, Google ADK, CrewAI; reuse vs custom |
| 00.06 | Architectures: single agent, routing, ReAct, plan-and-execute, evaluator-optimizer, parallel work, selective multi-agent, hybrid planning |
| 00.07 | Cadensy source review and capability gaps |
| 00.08 | Initial technology decisions, then Owner-led revision and agreement |

The read-only architecture audit was pinned to [46f215b4](https://github.com/shnnzdx/Cadensy/commit/46f215b4a0cf5ec37f8d96373542f860cdb5e1c0). The documentation archive was prepared against [c3d30b1c](https://github.com/shnnzdx/Cadensy/commit/c3d30b1c30d7ccbb3d72b3769ec2443d61d3511b); these are different checkpoints. Re-read current source before making implementation claims. No live experiment, code change, paid call, or deployment was performed as part of Phase 00 decision work.

### Observed baseline and research gaps

- Chat: PydanticAI Core + DeepSeek, typed outcomes, scoped read tools, tool evidence, durable server-owned conversation, application-level preview/authorization/revision checks.
- Planner: independent candidate-based day-planning pipeline using `base.call_model()`, validation/repair and deterministic fallback. Historical quality reference and source of possible reusable code, not the target architecture or a mandatory comparison gate.
- Tool coverage: current trip reads and bounded replacement suggestions; open-ended research, richer travel facts and global planning are research gaps.
- Context: server-owned history with recency/character budget; task-relevant retrieval and broader memory remain candidates.
- Audit identified possible prompt/tool drift: instructions reference `classify_change` while the formal model-visible tool registration does not directly include it. Reconfirm against current code; runtime impact not measured. Also assess independent tool/request budgets and potentially duplicative execution wrappers, without weakening cancellation or privacy.
- Existing deterministic Golden Dataset V2 recorded 8/8 with zero violations in its limited suite; prior release records include three synthetic real-provider smoke submissions. Neither establishes broad live model quality or commercial-agent superiority. See [historical index](../archive/README.md) and [evaluation source](../../backend/evals/).
- Source anchors: [Chat Runtime](https://github.com/shnnzdx/Cadensy/blob/46f215b4a0cf5ec37f8d96373542f860cdb5e1c0/backend/app/agents/pydantic_runtime.py), [Planner](https://github.com/shnnzdx/Cadensy/blob/46f215b4a0cf5ec37f8d96373542f860cdb5e1c0/backend/app/agents/planner.py), [generation pipeline](https://github.com/shnnzdx/Cadensy/blob/46f215b4a0cf5ec37f8d96373542f860cdb5e1c0/backend/app/domain/plans/generator.py), [tools](https://github.com/shnnzdx/Cadensy/blob/46f215b4a0cf5ec37f8d96373542f860cdb5e1c0/backend/app/agents/tools.py), [context](https://github.com/shnnzdx/Cadensy/blob/46f215b4a0cf5ec37f8d96373542f860cdb5e1c0/backend/app/domain/conversations/context.py).

## 3. Decision Record 002 — superseding updates

The Owner approved the original research direction on 2026-12-12, then clarified that the Planner Agent is the chosen development direction, not a disposable experiment; Planner comes first, with Chat on PydanticAI plus its Harness later; and the new Planner must be designed from zero in thinking. This updated record supersedes conflicting earlier choices. [Decision Record 001 at the previous checkpoint](https://github.com/shnnzdx/Cadensy/blob/f8c7022be7436071055cf3514bab10628eec2524/AI_enhanced/next-generation-agent/README.md) remains historical evidence. Specific implementation choices remain subject to practical review; no blanket authorization to merge, deploy or spend.

| ID | Decision | Status / unresolved question |
| --- | --- | --- |
| D01 | Keep Python, FastAPI, PostgreSQL, AWS and current Chat PydanticAI; Planner may use a distinct framework | KEEP platform; Planner model/provider open, DeepSeek initial candidate |
| D02 | Unified AI assistant entry; preserve task-specific execution paths and useful direct UI actions | APPROVED direction; routing/controller design open |
| D03 | Agentic Search as shared core capability | APPROVED; provider, tool scope, evidence and retrieval strategy open |
| D04 | Build a formal adaptive Planner Agent; supersede fixed Workflow | OWNER DECISION; no separate architecture-selection experiment. Existing Workflow is a reference, quality still to be measured |
| D05 | Group Intelligence as core differentiation research | APPROVED; preference model, fairness and coordination mechanisms open |
| D06 | Specialized Chat and Planner; different frameworks permitted | OWNER DIRECTION; shared domain authority; additional subagents only when useful |
| D07 | Evaluation throughout development | APPROVED; use relevant baseline evidence, no mandatory standalone old-vs-new architecture contest |
| D08 | Application Harness for each agent's needs | Chat: Pydantic AI Harness later; Planner PA-01: `langchain==1.6.0` + `langgraph==1.3.3` + native middleware (`TodoListMiddleware`, `ModelCallLimitMiddleware`, `ToolCallLimitMiddleware`, `ModelRefusalMiddleware`). `deepagents==0.7.49` audited and deferred (see design plan) |
| D09 | Deterministic optimization/solver as possible Planner tools | RESEARCH AS NEEDED; no preselected solver |
| D10 | First-principles Planner design | OWNER DECISION; reassess all relevant capabilities before reuse/adapt/replace/build/defer |
| D11 | Planner first, Chat second | OWNER DECISION; start formal Planner development now, defer Chat optimization until Planner V1 integration/evaluation |

Keep scoped tool access, structured contracts, authoritative state, independent validation, privacy and confirmation boundaries. Simplify custom timeout/dispatcher/threadpool/telemetry only when equivalence is demonstrated; do not create a second large runtime refactor. Study native event streaming with truthful tool/task events. Defer language rewrite, Redis/vector DB without a real need, microservices, generic shell/filesystem execution, hierarchical multi-agent, fine-tuning and proactive background agents until justified.

### Planner and Harness decision — first principles, Planner first

The Owner is dissatisfied with the existing fixed Workflow and has selected Agentic Planner as the development direction. We will not build a disposable Minimal Planning Harness or require a separate architecture-selection experiment. Learn while developing the formal Planner. The old system is a quality/reference baseline where useful, not the specification or a gate.

The new Planner starts from zero in thinking: define desired travel behavior and capability contracts before reviewing tools, providers, prompts, data models, planning, constraints, state, memory, validation and fallback. Assess each old component on its merits; reuse only if it fits the redesigned problem. Preserve applicable product authority, privacy and data-integrity invariants; propose changes explicitly when needed. Constraint discovery/interpretation may be model-directed, but formal hard constraints and authorized application need independent enforcement.

The Owner favors PydanticAI + Pydantic AI Harness for Chat later, and a different framework/harness for Planner now. The advisor recommends LangChain/LangGraph + Deep Agents as the initial Planner stack, subject to practical compatibility and safe capability selection. This is not a proven framework ranking. Keep shared domain logic framework-neutral without assuming every current domain tool must be retained.

Harness scope, state/artifact contracts, candidate tools, planning mechanism, validation, and delivery slices are in the [Planner Agent first-principles development plan](PLANNER_AGENT_DESIGN.md). Distinguish application-time Harness from Engineering Harness and Evaluation Harness. PydanticAI Core is not Pydantic AI Harness. Do not enable generic shell/filesystem execution or unrestricted database access. Recheck framework-native behavior and defaults before integrating.

### Agentic Search and Group Intelligence

Search: combine authorized internal trip facts, structured external travel data (existing Geoapify), and unstructured web evidence (Parallel or other services are candidates, not purchased or selected). Track source, retrieval timestamp, factual uncertainty, and conflict resolution; allow iterative query refinement and targeted verification. Do not invent opening hours, prices, availability, or routes. No need for a separate Research Agent until task evidence supports it.

Group Intelligence: study preference elicitation, hard constraints vs soft preferences, conflict detection, group utility/fairness, negotiation and coordination (including possible split activities when appropriate). Do not assume average satisfaction is sufficient or choose a fairness weight yet. Protect private constraints; preserve human authority and current collaborative state. Candidate research includes TravelPlanner (ICML 2024), ATLAS and [GroupTravelBench](https://arxiv.org/abs/2605.25200) (preprint; verify claims). Review papers, methods and evaluation scope before relying on them.

## 4. Candidate architecture (not implemented)

Unified assistant experience, separate Planner and Chat execution stacks where beneficial, common domain authority and independent validation. Planner receives priority, while the existing Chat runtime remains unchanged. See the [Planner design and architecture](PLANNER_AGENT_DESIGN.md) for the current logical diagram, task workspace, candidate versus authoritative state, and open design choices. No new service, framework dependency or production behavior is implied by this document.

## 5. Revised learning and development route

| Phase | Topic | Intent |
| --- | --- | --- |
| 00 | AI Agent Fundamentals | Completed lessons and first decisions |
| 01 | Agent Harness Engineering | 01.01 fundamentals, 01.02 industry review and 01.03 design delivered; 01.04 / PA-01 starts formal Planner development |
| 02 | Tool Engineering & Agentic Search | Tool contracts, MCP/direct APIs, evidence, reliable retrieval |
| 03 | Context & Memory Engineering | Working state, relevant context, compaction, privacy-aware persistence |
| 04 | Agentic Planning & Reasoning | Dynamic task decomposition, global planning, feedback, solver experiments |
| 05 | Group Intelligence | Multi-user preferences, conflict, group utility and coordination |
| 06 | Agent Orchestration | Unified entry, specialization, routing, selective delegation, adaptation |
| 07 | Advanced Agent Optimization | Model selection, quality, efficiency and comparative benchmark |

Evaluation & Model Engineering are cross-phase, not postponed to the end. The remaining phases are learning topics developed in parallel with the formal Planner rather than prerequisites to complete before building. Start PA-01 with first-principles problem/capability design, then research, assess current implementation, choose appropriate mechanisms, build, evaluate and explain trade-offs. The concrete Planner-first delivery order is in the [development plan](PLANNER_AGENT_DESIGN.md); Chat enhancement follows Planner V1.

## 6. Baseline and scientific method

For meaningful capability evaluations, pin code/data/model configuration and independent graders. Reuse or adapt existing evaluation infrastructure if it measures the desired behavior. The earlier proposed 12-task x 3-repetition baseline (36 tasks, not model calls) is an optional starting point, not an approved paid run or mandatory pre-development gate: itinerary facts/time, precise change, clarification, historical reference, candidate selection, indoor replacement, nonexistent place, protected change, overloaded day, three-day budget, and conflicting group needs. Prioritize Planner tasks now, defer Chat-specific tasks where appropriate, mark unsupported tasks honestly and redesign graders for new capabilities. Preserve existing evidence; do not tune historical scores. Compare against the previous Workflow when useful, not to reopen the Owner's architecture decision. Separate deterministic/fake/replay/live runs; preserve failure traces and snapshots. Measure task success, hard-constraint violations, grounding, tool selection, preference coverage/fairness, repeated success (pass^k), latency, actual tokens/cost per successful task. Compare like for like. Keep privacy/authorization/false action claims non-compensable. No paid experiment without explicit budget authorization; do not use real private user data or production credentials.

## 7. Resume exactly here

Next step: **Owner review of PA-02C local diff**, then **PA-02D** (evaluation & threshold tuning after PA-02C PR approval/merge), following the [first-principles development plan](PLANNER_AGENT_DESIGN.md). Building on merged PA-02B (`9eeccabafc231c6d8e7d36205fd5fe2e06c5a53b`), PA-02C delivered C01–C10 with zero new PyPI dependencies (`tiktoken==0.14.0` and `httpx==0.28.1` already locked):
- **C01–C02 Selective Retrieval & Whole-Payload Capping (`evidence.py`, `security.py`, `tools.py`):** paginated `read_research_evidence` (`applicable_date`, `limit`, `cursor`, `has_more`, `next_cursor`) + `cap_tool_output` bounding entire JSON tool payloads (wrapper + fields) with recoverable offloading to `PlanningWorkspace`.
- **C03–C05 Progressive 3-Layer Context Compression & Token Budget (`context_management.py`, `contracts.py`):** verified LangChain 1.6.0 middleware hook semantics (`SummarizationMiddleware` uses `before_model`/`abefore_model`, whereas `ContextEditingMiddleware` uses `wrap_model_call`/`awrap_model_call`, so naive registration would summarize BEFORE pruning). `ProgressiveContextMiddleware` coordinates the exact required order: (1) native `ClearToolUsesEdit` at 45% effective message budget preserving recoverable `ev-*` refs, (2) token recount → native `SummarizationMiddleware` ONLY if post-pruning tokens still `>= 80%` (graceful fallback on failure; never fabricates summary), (3) non-accumulating `HumanMessage` Domain State Anchor from real `PlanningWorkspace`, (4) Final Context Budget Guard raising `ContextBudgetExhaustedError` before issuing any oversized request. Token counting uses `tiktoken` (`cl100k_base`) with explicit output/schema/state/safety reserves.
- **C06–C07 Native Async Runtime, Overall Deadline & Cooperative Cancellation (`lifecycle.py`, `providers.py`, `routing.py`, `router.py`, `runtime.py`):** added `run_planner_agent_async()` (`await agent.ainvoke()`), native `httpx.AsyncClient` methods across DeepSeek/Tavily/Geoapify Places/Geoapify Routing, monotonic `RunDeadlineClock` propagating remaining budget to main model, summary model, tools, and HTTP requests, `BudgetedChatModel` for call-boundary accounting & deadline enforcement across main + summary models, `RunLifecycleController` with workspace state-commit fencing (`can_commit_state`), idempotent single-finalization guard, bounded sync DB worker pool tracking `unfinished_sync_operations`, and `ExecutionTerminationReason` separated from `PlannerOutcomeStatus`.
- **C08–C10 Application-level Snapshot, Call-boundary Metrics & Bounded Concurrency (`snapshot.py`, `contracts.py`, `router.py`):** versioned JSON `RunSnapshot` (`export_run_snapshot` / `serialize_run_snapshot` / `deserialize_run_snapshot` / `restore_workspace_from_snapshot`) with fail-closed trip/actor re-authorization, zero credentials/sessions, downgrade of facts lacking backing excerpt/source, and preserved consumed budget; full C09 `ExecutionMetrics` surviving compaction; `asyncio.Semaphore` bounded external I/O concurrency with atomic `ResearchBudget` reservation.

Read current advisor skill, this record, current AGENTS.md and relevant source at a pinned SHA. If an archive says Legacy was active or an old migration was pending, treat that as dated evidence. Do not restart Phase 00 unless the Owner asks. If this record is stale, reconcile newer explicit Owner choices and current repository evidence. Update the checkpoint on consequential decisions/phase close.

**Evidence status:** PA-02C implementation (C01–C10 + FIX-01..FIX-06: full async places chain & atomic workspace commit fencing, structured task cleanup & global bounded sync DB pool, async adaptive search `cross_check`/`supplementary`/retry parity, priority-tiered Domain State Anchor & actual tool-schema measurement & pagination-safe payload capping, atomic pre-call model budget & partial-usage completeness tracking with `max_retries=0`, and snapshot raw-source/stale-revision re-verification with automatic validator rerun), PA-02B, PA-02A, PA-01, and Chat PG-backed regression VERIFIED (`19 passed` in `test_planner_agent_pa02c.py`, `11 passed` in `test_planner_agent_pa02b.py`, `17 passed` in `test_planner_agent_pa02a.py`, `14 passed` in `test_planner_agent_pa01.py`, `79 passed` in Chat suite on local disposable `tripsync_test`; `140 passed` total; `pip check` clean). Live paid DeepSeek/Tavily/Geoapify API calls, PA-02D live evaluation/threshold calibration, merge, and deployment NOT RUN.
