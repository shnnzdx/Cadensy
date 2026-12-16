# PA-01 — First-principles foundation

[Archive index](../README.md) · [Architecture](../PLANNER_AGENT_DESIGN.md)

**Status at archive cut (2026-12-16):** Merged development slice; not proof of production deployment.

[PR #106](https://github.com/shnnzdx/Cadensy/pull/106) · [merge `9351dfda`](https://github.com/shnnzdx/Cadensy/commit/9351dfda2cd36cdcdc3bb104f4091b49d6638da7)

Dated records below retain original decisions, implementation and evidence; local, pending and NOT RUN statements describe historical checkpoints. Pinned sources preserve original text and relative paths.

---

*Historical source: [Design record, lines 178–192](https://github.com/shnnzdx/Cadensy/blob/40e83f95ad8fa8a86495b6c3ac25cfb6cc3f7b85/AI_enhanced/next-generation-agent/PLANNER_AGENT_DESIGN.md#L178-L192).*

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
