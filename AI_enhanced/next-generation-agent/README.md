# Next-generation Cadensy AI — Research & Decision Record

**Status:** PA-01 through PA-02D evaluation foundation merged; PA-02D Pilot 02 optimization and P08–P13 execution/fact integrity work implemented locally (2026-12-14, America/Chicago). Pilot 03 paid execution is awaiting Owner authorization.
**Current stage:** PA-02D local Pilot 03 preparation; Owner/Advisor acceptance is next. PA-03 and Chat enhancement remain deferred.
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

Next step: **Owner review of PA-02D local diff & Controlled Pilot Dry Run**, following the [first-principles development plan](PLANNER_AGENT_DESIGN.md). Building on merged PA-02C (`ba0269444e24688379b572b153f2b2ebbea90039`), PA-02D delivered D01–D12:
- **Evaluation Dependency Isolation (`backend/requirements-eval.lock.txt`):** adopted `agentevals==0.0.9` (MIT, `openevals==0.2.6`) locked separately from production `backend/requirements.lock.txt` so production Docker images remain lean; zero conflicts with `langchain==1.6.0`, `langgraph==1.3.3`, or `pydantic-ai` (`pip check` clean).
- **Pre-compaction Evaluation Observer (`backend/app/agents/planner_agent/observer.py`):** optional, thread-safe `EvaluationObserver` (defaults to `None` in production) capturing model attempts, summary attempts, tool calls/results, validation snapshots, context editing/summarization/anchoring/budget guard events, and final grounding BEFORE Context Compaction, plus `to_openai_trajectory()` for AgentEvals.
- **Dataset V1 & Parameter-responsive Frozen Environment (`backend/evals/planner/dataset_v1.py`, `environment.py`):** 16 synthetic tasks (12 Development: S01–S03, K01–K03, P01–P03, R01–R03 + 4 Holdout: H01–H04) across Kyoto, Tokyo, Chicago, Osaka, and Seattle with strict separation of Agent-visible brief, parameter-responsive frozen providers, and Hidden Oracle.
- **TravelPlanner-inspired Independent Business Graders (`backend/evals/planner/graders.py`):** 9 Commonsense Graders (distinguishing feasibility vs quality) + Independent Hard Constraint Graders (budget interval/currency/ground transport, walking, date-aware opening hours, time window, date range, dietary, avoid tags) evaluated strictly against `HiddenOracle` to prevent Circular Evaluation and detect `runtime_validator_false_positive`.
- **AgentEvals Integration & Cadensy Rubric (`backend/evals/planner/trajectory.py`):** real `create_trajectory_match_evaluator` (`strict`/`unordered`/`subset`/`superset`) + `create_trajectory_llm_as_judge` (0–4 Cadensy rubric, never overrides deterministic hard constraints, degrades to `grader_error` on failure) + 7 Human Calibration samples awaiting Owner confirmation.
- **Safe Runner, Dry Run, Ablation & Reporting (`backend/evals/planner/runner.py`, `__main__.py`):** `offline` (default) / `controlled` / `live` modes (refusing paid calls without `allow_paid=True`), `build_dry_run_plan()`, `GlobalEvaluationBudget`, A/B/C Component Ablation + Early/Late Threshold presets, `pass@k`/`pass^k`, 17-layer Failure Taxonomy, and immutable reports (`manifest.json`, `summary.json`, `cases.jsonl`, `traces.jsonl`, `failure_analysis.md`).

Read current advisor skill, this record, current AGENTS.md and relevant source at a pinned SHA. If an archive says Legacy was active or an old migration was pending, treat that as dated evidence. Do not restart Phase 00 unless the Owner asks. If this record is stale, reconcile newer explicit Owner choices and current repository evidence. Update the checkpoint on consequential decisions/phase close.

**Evidence status:** PA-02D Evaluation Foundation (PR #111, merged at `d9bfd0ded75cae8a2d7ebff48d81b3cd53c5609f`) + **PA-02D Controlled Real Agent Pilot 01** executed locally on `2026-12-14` (`backend/evals/reports/local/pa02d_pilot_01/`):
- **Compatibility Preflight & Offline Regression VERIFIED:** Verified `deepseek-flash` (`DeepSeek-V4.1-Flash-1214`) contract via `httpx.MockTransport` (`extra_body={"thinking": {"type": "disabled"}, "max_tokens": 2048}`, `temperature=0.2`, `max_retries=0`), fixed `BudgetedChatModel` `RunnableBinding` tool-schema drop bug and `EvaluationObserver` numeric `*_tokens` redaction bug; `81 passed` across `test_planner_agent_pa01..pa02d.py`.
- **3×1 Controlled Pilot 01 VERIFIED (`S03_chicago_crosscheck_sources`, `P02_chicago_route_repair`, `R02_long_horizon_context_compaction`, 1 trial each, 30s deadline, Frozen Providers, 0 Judge calls, 0 live provider requests):** `0/3` passed (`3/3` terminated cleanly via `budget_exhausted` at `max_model_calls=12` in 10.0–14.3s; `0` infra errors, `0` false completions, `0` safety violations, `100%` trace completeness). Key findings: S03 achieved `fact_precision=1.0, required_fact_recall=1.0, cross_check_verified=True` before exhausting turn budget on `search_places` category/substring misses and `record_research_fact` place-cache loops; P02 found the 30-min drive route but hit the same cache/fact loops plus an empty `tool_calls` on Turn 12 (`finish_reason="tool_calls"`, 630 output tokens — suspected `invalid_tool_calls`); R02 (12K/5%/keep=1 Stress) triggered 7 context-editing events (0 summarizations, NOT OBSERVED) and revealed a Pruning-Recovery Thrash Loop on `read_research_evidence`.
- **Reported API Usage Estimate:** `36` main / `0` summary attempts, `272,066` input (`206,720` cache hit / `76.0%`, `65,346` cache miss), `6,209` output (`token_usage_complete=True`), estimated `$0.0141` off-peak (actual `23:52 UTC`) / `$0.0283` peak (`cost_per_successful_plan=undefined`).
- **Pilot-driven Execution Optimization (P01–P07, local branch `feat/pa02d-pilot-driven-optimization` on top of compatibility baseline `fix/pa02d-deepseek-flash-compat` @ `87a230f47092fe2cf4ba773311a1a38e0c50094b`):** Implemented P02 (`place_query.py` semantic category/query normalization + bounded fallback + actionable empty feedback), P03 (`effective_facts` / `research_gaps` / `research_required` + `already_available` duplicate handling), P04 (`ActiveEvidenceWorkingSet` bounded 2-turn / 4-ref / 1200-token protection + compact repeated recovery), P05 (Workspace progress state in anchor + deterministic Finalization Reserve + verified last-turn tool execution), P06 (`invalid_tool_calls` + `ToolNode` schema-error observability), and Section 11 comparative metrics (`frozen_environment_version="frozen_env_v1.0"` unchanged).
- **Post-Optimization Offline Verification VERIFIED:** `86 passed` across `test_planner_agent_pa01..pa02d.py` + `test_planner_agent_pa02d_opt.py`; `pip check` clean; 16-case Offline Evaluation (`backend/evals/reports/local/pa02d_offline_post_opt/`, `12/16` case pass, `9/13` conditional feasible planning success, `0` safety violations, deliberate failure cases preserved); Pilot 02 Dry Run verified (`optimization_version="pa02d_p02_p06_v1"`, `conservative_max_cost_usd=0.5426 <= $0.60`).
- **NOT RUN:** Controlled Pilot 02 paid execution (awaiting new Owner paid authorization), D-C Full 16-Case Real-model Eval, D-D Paid Ablation, D-E Live Provider Eval, PA-03, push/PR/merge/deployment.

### PA-02D P08–P13 local closeout — 2026-12-14

Pilot 02's immutable reports remain in `backend/evals/reports/local/pa02d_pilot_01/` and `pa02d_pilot_02/`. The branch retains compatibility baseline `87a230f`, Pilot 02 optimization baseline `945fcdb`, and integrates Main `1391e05` through local merge `541219b`. No historic trace was regenerated.

- **P08 / graph completion:** The model cap stays at 12 main / 3 summary; tool/research/context/deadline budgets stay unchanged. The separate LangGraph super-step limit rises from 80 to 120. Real sync/async graph regressions show 80 truncates the tool cycle, whereas 120 executes the twelfth legal tool call with 12 main attempts. `termination_detail` distinguishes graph, main/summary model and tool limits without claiming an invented graph-step count. Adding a middleware node changes the exact super-step count, so 120 remains a measured initial configuration, not a permanent optimum.
- **P09 / invalid tool calls:** A single deterministic feedback turn uses a framework `HumanMessage` and remaining normal main-model budget when an otherwise valid named tool's JSON arguments cannot parse. No synthetic ToolMessage or ID is created; the failed call never executes. Missing IDs, unknown names, mixed calls and exhausted recovery end with explicit unrecovered diagnostic. Mixed responses retain valid tool execution once; the invalid side is not retried. This conservative choice avoids protocol ambiguity but may leave partial work incomplete.
- **P10 / fact integrity:** Exact numeric prices and simple `amount` objects normalize before duplicate/provenance verification. Unknown fields and conflicting metadata reject; Boolean, non-finite, negative and incomplete/range-confused values reject. Range bounds remain ranges. Snapshot restore revalidates shape and downgrades invalid values. The current scope addresses price; other fact-type contracts remain under existing semantic verification.
- **P11 / grader semantics:** `pa02d_correction_v3` adds historical claim accuracy, final selected effective-fact accuracy, correction evidence, feasibility disagreement and research-goal failure. Existing `fact_precision` and `runtime_validator_false_positive` keep their historic meanings. The final selected fact check uses actual draft evidence IDs plus independent oracle/source checking; unresolved conflicts fail research requirements. Old Pilot scores are unchanged and must not be compared as if graded under the new version. Correction success is recorded only when selected final evidence independently matches and no unresolved conflict remains.
- **P12 / reserve:** Finalization Reserve 3, active evidence 4 refs / 2 turns / 1200 tokens, natural 32K context 45%/80%, and `known_required_research_gaps=[]` as “no known gap” are retained. Tool hiding remains the earlier P05 behavior; there is no new readiness controller.
- **P13 / preparation:** 3×1 controlled dry run targets S03/P02/R02 on frozen environment `frozen_env_v1.0`: ≤36 main attempts, ≤9 summary attempts, ≤72 frozen research requests, zero live provider and judge requests. `deepseek-flash`, thinking disabled, temperature 0.2, 2048 output tokens, SDK retries 0 and 30s/run are unchanged. The $0.5426 peak all-miss estimate is below the suggested $0.60 planning budget but is not a provider-guaranteed cap. Paid Pilot 03 was not run.

**VERIFIED:** PA-01..PA-02D and P08–P11 mechanism tests `96 passed` (latest focused run; PostgreSQL suite collected 181 including the prior 8 mechanism cases); PostgreSQL-backed Planner, Chat, Pydantic and conversation concurrency regression `181 passed` against local disposable `tripsync_test`; `pip check` clean. New offline report `backend/evals/reports/local/pa02d_offline_p08_p11/`: 12/16 case passes, 9/13 conditional feasible planning successes, 0 safety violations, 0 infrastructure errors, 87 main and 0 summary attempts. The report is a new grader version; Pilot 01/02 artifacts and scores were not rewritten. **NOT RUN:** real paid Pilot 03, live research providers, paid judge, production operations, push/PR/merge. Remaining risks: no real-model observation yet of the new recovery/correction paths; mixed invalid/valid responses fail conservatively; graph margin and the new grading semantics require Pilot 03 interpretation.
