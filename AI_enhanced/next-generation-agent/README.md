# Next-generation Cadensy AI — Research & Decision Record

**Status:** Owner-approved research direction, 2026-12-12; implementation and experiment results pending.
**Current stage:** Phase 00 completed (lessons delivered, not a mastery certification). Next: Phase 01, Agent Harness Engineering.
**Purpose:** Living checkpoint for recovering the AI Agent research advisor's context across sessions. Update this record at consequential decisions or phase closure rather than creating a document per conversation.

[AI engineering index](../README.md) · [Previous optimization archive](../archive/README.md) · [Research advisor skill](https://github.com/shnnzdx/Skills/tree/main/skills/ai-agent-research-advisor) · [Current product architecture](../../application_docs/tasks/lean-architecture-v040/01-architecture-decisions.md)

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
- Planner: independent candidate-based day-planning pipeline using `base.call_model()`, validation/repair and deterministic fallback. Retain as experimental baseline, not an assumption that this is the best final architecture.
- Tool coverage: current trip reads and bounded replacement suggestions; open-ended research, richer travel facts and global planning are research gaps.
- Context: server-owned history with recency/character budget; task-relevant retrieval and broader memory remain candidates.
- Audit identified possible prompt/tool drift: instructions reference `classify_change` while the formal model-visible tool registration does not directly include it. Reconfirm against current code; runtime impact not measured. Also assess independent tool/request budgets and potentially duplicative execution wrappers, without weakening cancellation or privacy.
- Existing deterministic Golden Dataset V2 recorded 8/8 with zero violations in its limited suite; prior release records include three synthetic real-provider smoke submissions. Neither establishes broad live model quality or commercial-agent superiority. See [historical index](../archive/README.md) and [evaluation source](../../backend/evals/).
- Source anchors: [Chat Runtime](https://github.com/shnnzdx/Cadensy/blob/46f215b4a0cf5ec37f8d96373542f860cdb5e1c0/backend/app/agents/pydantic_runtime.py), [Planner](https://github.com/shnnzdx/Cadensy/blob/46f215b4a0cf5ec37f8d96373542f860cdb5e1c0/backend/app/agents/planner.py), [generation pipeline](https://github.com/shnnzdx/Cadensy/blob/46f215b4a0cf5ec37f8d96373542f860cdb5e1c0/backend/app/domain/plans/generator.py), [tools](https://github.com/shnnzdx/Cadensy/blob/46f215b4a0cf5ec37f8d96373542f860cdb5e1c0/backend/app/agents/tools.py), [context](https://github.com/shnnzdx/Cadensy/blob/46f215b4a0cf5ec37f8d96373542f860cdb5e1c0/backend/app/domain/conversations/context.py).

## 3. Decision Record 001 — revised and accepted

The Owner explicitly agreed on 2026-12-12 to the revised direction below. Agreement authorizes research direction, not a blanket implementation, merge, deployment, or spending authorization.

| ID | Decision | Status / unresolved question |
| --- | --- | --- |
| D01 | Retain Python, FastAPI, PostgreSQL, AWS and PydanticAI; DeepSeek as baseline | KEEP; evaluate providers/models against task needs, not loyalty |
| D02 | Unified AI assistant entry; preserve task-specific execution paths and useful direct UI actions | APPROVED direction; routing/controller design open |
| D03 | Agentic Search as shared core capability | APPROVED; provider, tool scope, evidence and retrieval strategy open |
| D04 | Agentic Planner as primary research candidate; preserve current Workflow as control | APPROVED direction, not proven superior; evaluate dynamic planning and replanning |
| D05 | Group Intelligence as core differentiation research | APPROVED; preference model, fairness and coordination mechanisms open |
| D06 | Allow Chat and Planner specialization; no role proliferation | APPROVED; two Agent configurations vs one with delegation, additional subagents only with benefit |
| D07 | Evaluation throughout all phases | APPROVED; baseline before capability changes, lean evidence |
| D08 | Application Agent Harness as explicit target architecture | APPROVED need; exact capability set and Pydantic AI Harness adoption remain open |
| D09 | Deterministic optimization/solver as possible Planner tools | EXPERIMENT; do not prescribe CP-SAT or replace planning logic before evidence |

Keep scoped tool access, structured contracts, authoritative state, independent validation, privacy and confirmation boundaries. Simplify custom timeout/dispatcher/threadpool/telemetry only when equivalence is demonstrated; do not create a second large runtime refactor. Study native event streaming with truthful tool/task events. Defer language rewrite, Redis/vector DB without a real need, microservices, generic shell/filesystem execution, hierarchical multi-agent, fine-tuning and proactive background agents until justified.

### Planner decision — the key Owner correction

The Owner prefers exploring an agentic planner because complex travel planning contains unpredictable requirements and execution branches; it is impractical to hand-code every possible scenario in a fixed workflow. The advisor agrees with the direction, but separates **constraint discovery and interpretation** (LLM, tools, user clarification) from **constraint enforcement** (independent rules/algorithms when formalizable). The Planner Agent dynamically chooses research, scheduling, validation, and repair tools, maintains global task state, and can ask questions or report unresolved facts/infeasibility. A final independent validation and explicit authorized application boundary remain mandatory. A flexible agent is not a reason to remove deterministic workflows for well-defined steps.

Compare A = current Workflow, B = Agentic Planner with bounded feedback and dynamic tool selection, C = B plus deterministic optimization/solver tools. Hold data snapshots, task definitions, model/config, applicable constraints, and independent grading comparable; distinguish end-to-end architecture gains from isolated component gains. No implementation or winner yet.

### Application Agent Harness — scope to be decided

Distinguish application-time Agent Harness from development-time Engineering Harness (`harness/`) and Evaluation Harness (`backend/evals/`). PydanticAI Core does not establish use of Pydantic AI Harness. Study mature systems (Pydantic AI Harness, Claude Agent SDK/Claude Code, Deep Agents) and extract relevant mechanisms; verify current API/version/licensing before adoption.

| Candidate | Initial direction |
| --- | --- |
| Planning/task tracking, working memory, structured intermediate artifacts | Priority research |
| Context and tool management, evidence feedback and execution control | Priority research; reuse existing seams |
| Context compaction, long-term memory, checkpoints/resume | Introduce when task demands justify them |
| Subagents, dynamic workflows | Controlled experiments |
| Generic filesystem, shell and arbitrary code execution | Not part of initial travel agent scope |

A shared Harness may support both Chat and Planner without sharing private context across users. Investigate failure modes, bounded resource use and graceful cancellation. Decide module by module (reuse, adapt, build, defer); not an approval to install an entire framework.

### Agentic Search and Group Intelligence

Search: combine authorized internal trip facts, structured external travel data (existing Geoapify), and unstructured web evidence (Parallel or other services are candidates, not purchased or selected). Track source, retrieval timestamp, factual uncertainty, and conflict resolution; allow iterative query refinement and targeted verification. Do not invent opening hours, prices, availability, or routes. No need for a separate Research Agent until task evidence supports it.

Group Intelligence: study preference elicitation, hard constraints vs soft preferences, conflict detection, group utility/fairness, negotiation and coordination (including possible split activities when appropriate). Do not assume average satisfaction is sufficient or choose a fairness weight yet. Protect private constraints; preserve human authority and current collaborative state. Candidate research includes TravelPlanner (ICML 2024), ATLAS and [GroupTravelBench](https://arxiv.org/abs/2605.25200) (preprint; verify claims). Review papers, methods and evaluation scope before relying on them.

## 4. Candidate architecture (not implemented)

```mermaid
flowchart TD
    U[Unified AI assistant] --> R[Task controller]
    R --> C[Chat capability]
    R --> P[Agentic Planner capability]
    C --> H[Shared application Agent Harness]
    P --> H
    H --> T[Scoped tools and grounded search]
    H --> G[Planning and group intelligence]
    T --> V[Independent domain validation]
    G --> V
    V --> A[Human review and authorized apply]
    A --> D[(Authoritative trip state)]
    D -. Scoped facts and revisions .-> T
    E[Evaluation and observability] -. Evidence .-> H
```

Logical capabilities, not separate services or a mandatory fixed workflow. Chat and Planner may use different Agent configurations; search and optimization may be tools. No LLM receives unrestricted authority to write itinerary state.

## 5. Revised learning and development route

| Phase | Topic | Intent |
| --- | --- | --- |
| 00 | AI Agent Fundamentals | Completed lessons and first decisions |
| 01 | Agent Harness Engineering | Principles, current application harness, mature implementations, capability selection |
| 02 | Tool Engineering & Agentic Search | Tool contracts, MCP/direct APIs, evidence, reliable retrieval |
| 03 | Context & Memory Engineering | Working state, relevant context, compaction, privacy-aware persistence |
| 04 | Agentic Planning & Reasoning | Dynamic task decomposition, global planning, feedback, solver experiments |
| 05 | Group Intelligence | Multi-user preferences, conflict, group utility and coordination |
| 06 | Agent Orchestration | Unified entry, specialization, routing, selective delegation, adaptation |
| 07 | Advanced Agent Optimization | Model selection, quality, efficiency and comparative benchmark |

Evaluation & Model Engineering are cross-phase, not postponed to the end. Each phase: understand prerequisites, audit current implementation, research official docs and credible research, compare alternatives with the Owner, implement a bounded change if warranted, evaluate and explain trade-offs. Adapt order if evidence suggests a different bottleneck.

## 6. Baseline and scientific method

Before the first behavior-changing capability experiment, pin code/data/model configuration and independent graders. Reuse existing evaluation infrastructure. A proposed exploratory baseline is 12 representative tasks x 3 repetitions (36 tasks, not model calls): itinerary facts/time, precise change, clarification, historical reference, candidate selection, indoor replacement, nonexistent place, protected change, overloaded day, three-day budget, and conflicting group needs. Mark unsupported tasks honestly; adjust dataset design with Owner agreement. Separate deterministic/fake/replay/live runs; preserve failure traces and snapshots. Measure task success, hard-constraint violations, grounding, tool selection, preference coverage/fairness, repeated success (pass^k), latency, actual tokens/cost per successful task. Compare like for like. Keep privacy/authorization/false action claims non-compensable. No paid experiment without explicit budget authorization; do not use real private user data or production credentials.

## 7. Resume exactly here

Next step: **Phase 01 — Agent Harness Engineering**, beginning with first principles and an audit of existing application-time capabilities. Study mature harnesses and compare what is genuinely reusable before choosing which components Cadensy needs. Establish/record baseline before behavioral changes; no requirement to install a new library merely to study it. Discuss the proposed harness capability map with the Owner before selecting an experiment.

Read current advisor skill, this record, current AGENTS.md and relevant source at a pinned SHA. If an archive says Legacy was active or an old migration was pending, treat that as dated evidence. Do not restart Phase 00 unless the Owner asks. If this record is stale, reconcile newer explicit Owner choices and current repository evidence. Update the checkpoint on consequential decisions/phase close.

**Evidence status:** Owner-approved direction; static audit and previously reported evidence only. New Harness, Agentic Planner, Group Intelligence, external provider selection, and comparative quality gains are NOT RUN / UNKNOWN. No new code, dependency, live inference, or deployment authorized by this document.
