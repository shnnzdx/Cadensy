# Next-generation Cadensy AI

*Planner-first research, design and engineering record.*

[AI engineering index](../README.md) · [Architecture](PLANNER_AGENT_DESIGN.md) · [Previous AI archive](../archive/README.md) · [Repository rules](../../AGENTS.md)

## Planner Beta

Give travelers an editable starting point, including a useful suggestion they might have missed. Protect their commitments and make unresolved facts visible.

**Current baseline.** The Planner can discover candidates, select experiences and schedule an editable draft. [PR #174](https://github.com/shnnzdx/Cadensy/pull/174) integrated Geoapify discovery and routing. The three-city preflight used mocked HTTP responses. The experimental path stays off by default.

**Next decision.** Review one authorized DeepSeek and Geoapify run for itinerary quality, route coverage, time and cost before deciding on frontend integration.

[Engineering decisions 00–05](decisions/README.md) · [Beta delivery criteria](PLANNER_AGENT_DESIGN.md#planner-beta) · [G.3.2 evaluation](tasks/pa05g3-real-provider-integration.md) · [Evidence](EVALUATION_EVIDENCE.md)

## Phase records

| Stage | Archive | Delivery evidence |
| --- | --- | --- |
| Phase 00 — Research and decisions | [Record](phases/00_RESEARCH_AND_DECISIONS.md) | [#103](https://github.com/shnnzdx/Cadensy/pull/103), [#105](https://github.com/shnnzdx/Cadensy/pull/105) |
| PA-01 — First-principles foundation | [Record](phases/PA-01_FOUNDATION.md) | [#106](https://github.com/shnnzdx/Cadensy/pull/106) |
| PA-02A — Agentic Search and knowledge foundation | [Record](phases/PA-02A_AGENTIC_SEARCH.md) | [#107](https://github.com/shnnzdx/Cadensy/pull/107) |
| PA-02B — Effective facts, routing and verification | [Record](phases/PA-02B_FACTS_AND_ROUTING.md) | [#108](https://github.com/shnnzdx/Cadensy/pull/108) |
| PA-02C — Context engineering and execution lifecycle | [Record](phases/PA-02C_CONTEXT_AND_LIFECYCLE.md) | [#109](https://github.com/shnnzdx/Cadensy/pull/109) |
| PA-02D — Evaluation and optimization harness | [Record](phases/PA-02D_EVALUATION_HARNESS.md) | [#111](https://github.com/shnnzdx/Cadensy/pull/111), [#115](https://github.com/shnnzdx/Cadensy/pull/115) |
| PA-02D — Controlled Pilots 01–03 and execution optimization | [Record](phases/PA-02D_PILOT_EXPERIMENTS.md) | [#111](https://github.com/shnnzdx/Cadensy/pull/111), [#115](https://github.com/shnnzdx/Cadensy/pull/115) |
| PA-03A — Adaptive planning foundation | [Record](phases/PA-03A_ADAPTIVE_PLANNING.md) | [#119](https://github.com/shnnzdx/Cadensy/pull/119) |
| PA-03B — Global itinerary optimization | [Record](phases/PA-03B_GLOBAL_OPTIMIZATION.md) | [#122](https://github.com/shnnzdx/Cadensy/pull/122) |
| PA-03C — Group Intelligence | [Record](phases/PA-03C_GROUP_INTELLIGENCE.md) | [#127](https://github.com/shnnzdx/Cadensy/pull/127) |
| PA-03D — Adaptive Repair | [Record](phases/PA-03D_ADAPTIVE_REPAIR.md) | [#130](https://github.com/shnnzdx/Cadensy/pull/130) |
| PA-04A — Product Contract | [Record](phases/PA-04A_PRODUCT_CONTRACT.md) | [#131](https://github.com/shnnzdx/Cadensy/pull/131), merged |
| PA-04B — Product Integration | [Record](phases/PA-04B_PRODUCT_INTEGRATION.md) | [#132](https://github.com/shnnzdx/Cadensy/pull/132), merged at `927e5e8c41e1525303e2e7e66283b4288ef28985` |
| PA-04C — Generation Lifecycle | [Record](phases/PA-04C_GENERATION_LIFECYCLE.md) | [#134](https://github.com/shnnzdx/Cadensy/pull/134), merged at `c46b9f31411aa509da4f984dd8ed6b1642399562` |
| PA-04D — Integrated Product Acceptance | [Record](phases/PA-04D_PRODUCT_ACCEPTANCE.md) | [#135](https://github.com/shnnzdx/Cadensy/pull/135), merged |
| PA-05 — Real-world Evaluation and targeted optimization | [Phase history through Pilot 06](phases/PA-05A_REAL_WORLD_EVALUATION.md) | [#136](https://github.com/shnnzdx/Cadensy/pull/136), merged |
| PA-05 — Holdout and live diagnosis / handoff | [Session closeout](phases/PA-05_SESSION_HANDOFF_2026-12-17.md) | [#139](https://github.com/shnnzdx/Cadensy/pull/139), subsequently merged |
| PA-05E — Editable first drafts | [Decision](PLANNER_AGENT_DESIGN.md#draft-first-refine-later) · [Evidence](EVALUATION_EVIDENCE.md) | [PA-05E.4.2](tasks/pa05e42-duration-decision-ablation.md) screened |
| PA-05F — Controlled drafting | [Draft decision](decisions/05a-editable-drafts.md) | [#139](https://github.com/shnnzdx/Cadensy/pull/139), merged |
| PA-05G.1 and G.1.1 — Real-model evaluation and hardening | [Engineering record](../../application_docs/tasks/pa05g1-real-model-draft-first/README.md) | [#167](https://github.com/shnnzdx/Cadensy/pull/167), merged |
| PA-05G.2 — Discovery and experience design | [Scope](tasks/pa05g2-discovery-and-shortlisting.md) | [#170](https://github.com/shnnzdx/Cadensy/pull/170) through [#173](https://github.com/shnnzdx/Cadensy/pull/173), merged |
| PA-05G.3 — Provider integration and live validation | [Task and limits](tasks/pa05g3-real-provider-integration.md) | [#174](https://github.com/shnnzdx/Cadensy/pull/174) merged · offline preflight complete |

[Planner task records and acceptance evidence](tasks/README.md) · [Evaluation evidence index](EVALUATION_EVIDENCE.md) · [Architect continuation](HANDOFF.md)

## Current boundary

The Planner retains LangChain/LangGraph and its travel-scoped harness. Under the hybrid planning contract the model designs experiences, code controls progression and checks feasibility, and travelers approve consequential choices. A provisional draft remains review-only. Independent validation and authorized services protect the authoritative Plan. Chat remains on PydanticAI. Enhancement stays separate. Offline results cannot establish live quality.

## Archive policy

One record per phase, with separate Pilot history. Keep decision rationale in [decisions/](decisions/README.md), architecture in the design file, Planner task records and their document-level acceptance evidence in [tasks/](tasks/README.md), and raw executable evaluation artifacts at their original backend paths. Append consequential decisions or closeouts to the relevant phase. Dated excerpts retain superseded claims; use latest merged source and closeout evidence for current status. Preserve dataset, grader, raw reports, source pins and failures. Never rewrite old results to imply a newer outcome.

Original documents preserved unchanged in Git at archive cut: [research record](https://github.com/shnnzdx/Cadensy/blob/40e83f95ad8fa8a86495b6c3ac25cfb6cc3f7b85/AI_enhanced/next-generation-agent/README.md) (blob `d3f6463d1fd854b026046709c729ca54b3365692`) and [design record](https://github.com/shnnzdx/Cadensy/blob/40e83f95ad8fa8a86495b6c3ac25cfb6cc3f7b85/AI_enhanced/next-generation-agent/PLANNER_AGENT_DESIGN.md) (blob `d5b714fd1eaf96630b12da5a5abe80441ddf175b`). All original lines allocated once to phase records or architecture; relative links in moved excerpts rebased. Existing code and evaluation artifacts unchanged. This archive does not reconstruct every original chat turn or local-only artifact.
