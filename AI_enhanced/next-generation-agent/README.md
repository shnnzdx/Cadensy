# Next-generation Cadensy AI

*Planner-first research, design and engineering record.*

[AI engineering index](../README.md) · [Architecture](PLANNER_AGENT_DESIGN.md) · [Previous AI archive](../archive/README.md) · [Repository rules](../../AGENTS.md)

**Checkpoint — 2026-12-16:** PA-01 through PA-03D merged. PA-03D merged in [#130](https://github.com/shnnzdx/Cadensy/pull/130) at `de1887d780202765b701dcf0263bdc6b48439d60`. PA-04A is on unmerged PR #131. Owner directed PA-04B to proceed on its reviewed branch. No deployment or paid run is authorized.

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
| PA-04A — Product Contract | [Record](phases/PA-04A_PRODUCT_CONTRACT.md) | [#131](https://github.com/shnnzdx/Cadensy/pull/131), unmerged |
| PA-04B — Product Integration | [Record](phases/PA-04B_PRODUCT_INTEGRATION.md) | Local implementation, Architect Review pending |

[Evaluation evidence index](EVALUATION_EVIDENCE.md) · [Architect continuation](HANDOFF.md)

## Current boundary

Planner uses LangChain/LangGraph with a minimal travel-scoped native Harness, not the Deep Agents package. Chat remains on PydanticAI; enhancement is separate. Agentic Search and Group Intelligence remain central. The Agent proposes a Draft; independent validation and authorized application services protect the authoritative Plan. Coverage is not satisfaction; synthetic tests are not live quality or release evidence.

## Archive policy

One record per phase, with separate Pilot history. Keep architecture in the design file and frozen artifacts in their original homes. Append consequential decisions or closeouts to the relevant phase. Dated excerpts retain superseded claims; use latest merged source and closeout evidence for current status. Preserve dataset, grader, raw reports, source pins and failures. Never rewrite old results to imply a newer outcome.

Original documents preserved unchanged in Git at archive cut: [research record](https://github.com/shnnzdx/Cadensy/blob/40e83f95ad8fa8a86495b6c3ac25cfb6cc3f7b85/AI_enhanced/next-generation-agent/README.md) (blob `d3f6463d1fd854b026046709c729ca54b3365692`) and [design record](https://github.com/shnnzdx/Cadensy/blob/40e83f95ad8fa8a86495b6c3ac25cfb6cc3f7b85/AI_enhanced/next-generation-agent/PLANNER_AGENT_DESIGN.md) (blob `d5b714fd1eaf96630b12da5a5abe80441ddf175b`). All original lines allocated once to phase records or architecture; relative links in moved excerpts rebased. Existing code and evaluation artifacts unchanged. This archive does not reconstruct every original chat turn or local-only artifact.
